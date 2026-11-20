"""Sidewalk / bike-lane / crossing geometric fallback (scoring policy ``waytype-parent-links-v4``).

Used only by :func:`crashcommute.score.score_line`: for WALK routes on ORS waytype 7 (footway) pieces
(v3), and for BIKE routes on ORS waytype 6 (cycleway) pieces (v4, protected bike lanes), that
Youni's explicit links (``footway_links``) do not resolve. The rules below are identical for both. Explicit links
always take precedence. Unknown type 0, paths, cycleways, steps, ferries and pieces on
limited-access bridges/tunnels are never handled here.

Rules (decided Nov 20, option B; see docs/interfaces.md):

* **Crossing**: an original ORS edge of type 7 shorter than 30 m that runs roughly perpendicular
  (>= 60 degrees) to the nearest eligible street within 15 m takes the nearest surface
  intersection within 15 m of the edge. No intersection -> left to the sidewalk rule (a
  perpendicular edge normally fails it and stays unverified).
* **Sidewalk**: candidates are non-limited-access, non-bridge/tunnel surface segments within
  15 m of the 10 m piece whose direction is within 20 degrees of the piece's.
  - All candidates share a normalized street name -> the piece takes that street: every
    same-named segment within 40 m that is also within 20 degrees (both sides of the street,
    both carriageways of a divided road). Wide boulevards (Queens Blvd with service roads is
    ~60 m across) continue across the street's cross-section: a same-named parallel segment
    crossed by the perpendicular through the piece joins when it lies within 40 m (laterally) of
    a carriageway already taken, so both sidewalks report the same street.
  - Different names -> the nearest candidate's street is taken only if the nearest
    differently-named candidate is at least 2x farther away; otherwise unverified.
  - No candidate -> unverified (park paths, esplanades, plazas).

The caller still applies the 50%-of-segment-length rule and deduplicates elements before
counting crashes, people, hourly totals and hotspots.
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np
import shapely

SIDEWALK_M = 15.0          # candidate street distance
SIDEWALK_ANGLE = 20.0      # max angle between piece and street (degrees)
STREET_M = 40.0            # same-named parallel segments within this distance join the street
CROSS_SECTION_M = 120.0    # first search half-width for chaining; widened as needed (no total width cap)
CROSS_SECTION_ALONG_M = 15.0  # a chained carriageway must be crossed by the piece's perpendicular
NAME_RATIO = 2.0           # nearest differently-named street must be >= 2x farther
CROSSING_MAX_M = 30.0      # crossings are short footway edges
CROSSING_ANGLE = 60.0      # "roughly perpendicular": >= 60 degrees to the street
CROSSING_NODE_M = 15.0     # nearest surface intersection within this distance
TANGENT_M = 3.0            # half-window for a street's local direction

SIDEWALK_NOTE = "Sidewalk sections take the crashes recorded on the street beside them (both sides of the street)."
CROSSING_NOTE = "Street crossings take the crashes recorded at the intersection they cross."
BIKE_LANE_NOTE = "Bike lanes beside a street take the cyclist crashes recorded on that street, including at crossings."


def _truthy(v) -> bool:
    if isinstance(v, (list, tuple, np.ndarray)):
        return any(_truthy(x) for x in v)
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return False
    return str(v).strip().lower() not in ("", "false", "no", "0", "none", "nan")


def name_set(v) -> frozenset:
    """Normalized street names of a segment (``name_norm`` may join several with '|')."""
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return frozenset()
    return frozenset(p.strip() for p in str(v).split("|") if p.strip())


_PREPARED: dict[int, tuple] = {}


def prepare(surface):
    """Per-layer cache: eligible street mask and name sets (positional, aligned with ``surface``).

    Kept in a module dict keyed by the frame's identity (not ``DataFrame.attrs``, which pandas
    deep-copies on every operation)."""
    cache = _PREPARED.get(id(surface))
    if cache is not None and cache[0] is surface:
        return cache[1], cache[2]
    n = len(surface)
    ok = np.ones(n, dtype=bool)
    for col in ("bridge", "tunnel"):
        if col in surface:
            ok &= ~np.array([_truthy(v) for v in surface[col]], dtype=bool)
    if "is_limited_access" in surface:
        ok &= ~surface["is_limited_access"].astype(bool).to_numpy()
    names = [name_set(v) for v in surface["name_norm"]] if "name_norm" in surface else [frozenset()] * n
    if len(_PREPARED) > 8:
        _PREPARED.clear()
    _PREPARED[id(surface)] = (surface, ok, names)
    return ok, names


def _unit(v: np.ndarray) -> np.ndarray:
    norm = np.hypot(v[:, 0], v[:, 1])
    return v / np.maximum(norm, 1e-9)[:, None]


def _street_dirs(geoms: np.ndarray, pts: np.ndarray) -> np.ndarray:
    """Unit direction of each street geometry at the point nearest to each query point."""
    t = shapely.line_locate_point(geoms, pts)
    length = shapely.length(geoms)
    p0 = shapely.get_coordinates(shapely.line_interpolate_point(geoms, np.clip(t - TANGENT_M, 0, length)))
    p1 = shapely.get_coordinates(shapely.line_interpolate_point(geoms, np.clip(t + TANGENT_M, 0, length)))
    return _unit(p1 - p0)


def _angles(u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Acute angle (degrees) between undirected directions."""
    return np.degrees(np.arccos(np.clip(np.abs((u * v).sum(axis=1)), 0, 1)))


def _chain(street, taken: set, lo: float, hi: float) -> tuple[float, float]:
    """Add same-named parallel carriageways crossed by the perpendicular (``along`` <= 15 m) whose
    lateral offset is within 40 m of the band already taken; repeat until nothing joins."""
    grew = True
    while grew:
        grew = False
        for _d, s, lat, al in street:
            if s in taken or al > CROSS_SECTION_ALONG_M:
                continue
            if lo - STREET_M <= lat <= hi + STREET_M:
                taken.add(s)
                lo, hi = min(lo, lat), max(hi, lat)
                grew = True
    return lo, hi


def _cross_section(surface, ok, names, shared, mid, direction, radius):
    """(dist, positional index, lateral, along) of same-named parallel streets within ``radius``."""
    pt = shapely.points(mid)
    si = surface.sindex.query(pt, predicate="dwithin", distance=radius)
    si = np.array([s for s in si if ok[s] and names[s] & shared], dtype=int)
    if len(si) == 0:
        return []
    g = surface.geometry.values[si]
    pts = np.full(len(si), pt)
    ang = _angles(np.repeat(direction[None, :], len(si), axis=0), _street_dirs(g, pts))
    foot = shapely.get_coordinates(shapely.line_interpolate_point(g, shapely.line_locate_point(g, pts)))
    rel = foot - mid
    along = np.abs(rel @ direction)
    lateral = rel[:, 0] * -direction[1] + rel[:, 1] * direction[0]
    dist = shapely.distance(g, pt)
    return [(float(d), int(s), float(l), float(a)) for d, s, l, a, par in
            zip(dist, si, lateral, along, ang <= SIDEWALK_ANGLE) if par]


def resolve(a: np.ndarray, b: np.ndarray, pieces: np.ndarray, edge_of_piece: np.ndarray,
            edge_len: np.ndarray, surface, nodes) -> tuple[dict[int, tuple[int, ...]], dict[int, int]]:
    """Fallback elements for unresolved walking footway pieces.

    ``a``/``b``: piece endpoints (EPSG:32618, all route pieces); ``pieces``: indexes to resolve;
    ``edge_of_piece``: original ORS edge index of every piece; ``edge_len``: original edge lengths (m).
    Returns ({piece -> segment_ids}, {piece -> node_id}).
    """
    seg_out: dict[int, tuple[int, ...]] = {}
    node_out: dict[int, int] = {}
    pieces = np.asarray(pieces, dtype=int)
    if len(pieces) == 0 or len(surface) == 0:
        return seg_out, node_out
    ok, names = prepare(surface)
    sgeom = surface.geometry.values
    seg_ids = surface["segment_id"].to_numpy()
    dirs = _unit(b - a)
    mids = (a + b) / 2

    # 1. Crossings, per original edge.
    remaining = []
    by_edge = defaultdict(list)
    for i in pieces:
        by_edge[int(edge_of_piece[i])].append(int(i))
    for e, idx in by_edge.items():
        if edge_len[e] >= CROSSING_MAX_M or len(nodes) == 0:
            remaining += idx
            continue
        ea, eb = a[idx[0]], b[idx[-1]]
        edge = shapely.linestrings([ea, eb])
        mid = shapely.points((ea + eb) / 2)
        cand = surface.sindex.query(mid, predicate="dwithin", distance=SIDEWALK_M)
        cand = cand[ok[cand]]
        node_hit = None
        if len(cand):
            d = shapely.distance(sgeom[cand], mid)
            s = cand[int(np.argmin(d))]
            ang = _angles(_unit((eb - ea)[None, :]), _street_dirs(sgeom[[s]], np.array([mid])))[0]
            if ang >= CROSSING_ANGLE:
                nidx = nodes.sindex.query(edge, predicate="dwithin", distance=CROSSING_NODE_M)
                if len(nidx):
                    nd = shapely.distance(nodes.geometry.values[nidx], edge)
                    node_hit = int(nodes["node_id"].to_numpy()[nidx[int(np.argmin(nd))]])
        if node_hit is None:
            remaining += idx
        else:
            for i in idx:
                node_out[i] = node_hit
    if not remaining:
        return seg_out, node_out

    # 2. Sidewalks, per 10 m piece.
    rem = np.array(remaining, dtype=int)
    lines = shapely.linestrings(np.stack([a[rem], b[rem]], axis=1))
    pi, si = surface.sindex.query(lines, predicate="dwithin", distance=CROSS_SECTION_M)
    keep = ok[si]
    pi, si = pi[keep], si[keep]
    if len(pi) == 0:
        return seg_out, node_out
    dist = shapely.distance(sgeom[si], lines[pi])
    mpts = shapely.points(mids[rem[pi]])
    ang = _angles(dirs[rem[pi]], _street_dirs(sgeom[si], mpts))
    parallel = ang <= SIDEWALK_ANGLE
    # Position of each candidate's closest point relative to the piece midpoint.
    foot = shapely.get_coordinates(shapely.line_interpolate_point(sgeom[si], shapely.line_locate_point(sgeom[si], mpts)))
    rel = foot - mids[rem[pi]]
    d_ = dirs[rem[pi]]
    along = np.abs((rel * d_).sum(axis=1))
    lateral = rel[:, 0] * -d_[:, 1] + rel[:, 1] * d_[:, 0]
    order = np.lexsort((si, dist, pi))
    groups = defaultdict(list)
    for k in order:
        if parallel[k]:
            groups[int(pi[k])].append((float(dist[k]), int(si[k]), float(lateral[k]), float(along[k])))
    for p, cands in groups.items():
        near = [(d, s) for d, s, _, _ in cands if d <= SIDEWALK_M]
        if not near:
            continue
        d1, s1 = near[0]
        n1 = names[s1]
        shared = frozenset.intersection(*(names[s] for _, s in near))
        if not shared:
            other = [d for d, s in near if not (names[s] & n1)] if n1 else [d for d, s in near if s != s1]
            if other and not (min(other) >= NAME_RATIO * d1 and min(other) > d1):
                continue  # competing streets at similar distance: unverified
            shared = n1
        if shared:
            street = [(d, s, lat, al) for d, s, lat, al in cands if names[s] & shared]
            taken = {s for d, s, _, _ in street if d <= STREET_M}
            lats = [lat for d, s, lat, _ in street if d <= STREET_M]
            lo, hi = min(lats), max(lats)
            lo, hi = _chain(street, taken, lo, hi)
            radius = CROSS_SECTION_M
            while hi + STREET_M > radius or -lo + STREET_M > radius:
                # The chain may continue beyond the search window: widen it and chain again.
                radius *= 2
                more = _cross_section(surface, ok, names, shared, mids[rem[p]], dirs[rem[p]], radius)
                before = len(taken)
                lo, hi = _chain(more, taken, lo, hi)
                if len(taken) == before:
                    break
            chosen = sorted({int(seg_ids[s]) for s in taken})
        else:  # a single unnamed street
            chosen = [seg_ids[s1]]
        seg_out[int(rem[p])] = tuple(int(x) for x in chosen)
    return seg_out, node_out
