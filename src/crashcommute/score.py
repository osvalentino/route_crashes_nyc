"""Phase 5: route scoring.

* The output schema (dataclasses below) is the contract with the Panel app (Phase 6)
  and the website (Phase 7). It is documented field by field in ``docs/interfaces.md``.
* :func:`score_route_stub` returns a realistic, schema-complete example without any
  network calls (``tests/fixtures/score_route_example.json``).
* :func:`score_line` is the ONE function that computes route scores (user routes now,
  Phase 4 reference routes later). :func:`score_route` = geocode -> route -> score_line.

All counts are *recorded* crashes (NYPD, 2021-2025). Nothing here measures personal risk.
"""

from __future__ import annotations

import dataclasses
import json
import typing
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional

from . import config, route_types

SCHEMA_VERSION = "1.0"
MODES = ("walk", "bike", "drive")
PRIMARY_METRIC = {"walk": "walk_crashes_per_km", "bike": "bike_crashes_per_km", "drive": "all_crashes_per_km"}
ORS_PROFILE = {"walk": "foot-walking", "bike": "cycling-regular", "drive": "driving-car"}
FIXTURE_PATH = config.ROOT / "tests" / "fixtures" / "score_route_example.json"

ErrorCode = Literal[
    "invalid_input", "no_geocode_match", "outside_nyc", "geocoder_unavailable",
    "unroutable", "ors_quota_exhausted", "ors_unavailable", "missing_api_key", "internal_error",
]


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #
@dataclass
class Place:
    """A geocoded (or user-supplied) point."""
    label: str                      # display label, e.g. "Union Square, Manhattan, New York, NY, USA"
    lon: float                      # EPSG:4326
    lat: float                      # EPSG:4326
    source: str                     # "geosearch" | "coordinates"
    confidence: Optional[float]     # GeoSearch confidence 0-1; None for raw coordinates
    borough: Optional[str] = None


@dataclass
class ErrorInfo:
    code: str                       # one of ErrorCode
    message: str                    # plain-language message the app can show
    detail: Optional[str] = None    # technical detail for logs (never contains secrets)


@dataclass
class CrashCounts:
    """Recorded crashes on the covered part of the route, 2021-2025 (5 calendar years).

    Surface streets are exact counts on matched elements; limited-access corridors add
    expected counts (rate x km x carriageways x 5 years), so values can be fractional.
    """
    total: float                    # primary-mode crashes (walk / bike / all for drive)
    injury: float                   # of which someone injured, nobody killed
    fatal: float                    # of which someone killed
    all_crashes: float              # every recorded crash on the covered part (drive_all)


@dataclass
class PeopleCounts:
    """People injured/killed in ALL recorded crashes on the covered part (2021-2025)."""
    ped_injured: float
    ped_killed: float
    cyc_injured: float              # cyclists incl. e-bike/e-scooter riders (bike definition)
    cyc_killed: float
    mot_injured: float
    mot_killed: float
    persons_injured: float
    persons_killed: float


@dataclass
class Metrics:
    primary_metric: str             # "walk_crashes_per_km" | "bike_crashes_per_km" | "all_crashes_per_km"
    crashes_per_km: Optional[float]           # primary-mode crashes / covered km (5-year total)
    crashes_per_km_year: Optional[float]      # crashes_per_km / 5
    injury_fatal_per_km: Optional[float]      # primary-mode injury+fatal crashes / covered km
    persons_injured_per_km: Optional[float]   # all people injured / covered km
    persons_killed_per_km: Optional[float]    # all people killed / covered km


@dataclass
class Coverage:
    route_km: float                 # total route length
    covered_km: float               # length with usable crash data
    coverage_share: float           # covered_km / route_km (0-1)
    surface_km: float               # route length matched to surface streets
    limited_access_km: float        # route length on limited-access roads (covered or not)
    not_covered_km: dict[str, float]  # reason -> km: off_street, no_usable_rate, port_authority, expressway_not_scored_for_mode


@dataclass
class HourlyProfile:
    """24-hour profile of primary-mode crashes on matched surface elements (excludes time_unknown)."""
    counts: list[int]               # 24 values, hour 0..23 (local recorded time)
    total: int
    worst_hours: list[dict[str, int]]   # up to 3 {"hour": h, "count": n}; empty if too few crashes
    rule: str                       # the ranking rule used (see docs/interfaces.md)


@dataclass
class HotspotHit:
    hotspot_id: str                 # Phase 3 ID (run-specific)
    name: str                       # "Near X & Y"
    injury_crashes: int             # injury/fatal crashes in the whole cluster (Phase 3)
    distance_m: float               # distance from the route line to the cluster footprint
    parameter_sensitive: bool       # Phase 3 flag: cluster changes under other HDBSCAN settings
    diffuse_extent: bool            # Phase 3 flag: a member site is >1 km from the anchor
    lon: float                      # cluster anchor (EPSG:4326)
    lat: float


@dataclass
class CorridorUse:
    """One limited-access corridor the route uses."""
    corridor: str                   # canonical corridor name (Phase 2b)
    route_km: float
    carriageways: int               # 2 for a divided road (one-way edges), else 1
    status: str                     # "scored" | "no_usable_rate" | "port_authority" | "expressway_not_scored_for_mode"
    rate_per_km_year: Optional[float]   # primary-mode crashes per road-edge km per year (2b)
    expected_crashes: Optional[float]   # rate x route_km x carriageways x 5 years


@dataclass
class Matched:
    segment_ids: list[int]          # data/published/segments.parquet segment_id
    intersection_ids: list[int]     # data/published/intersections.parquet node_id
    corridors: list[CorridorUse]


@dataclass
class RouteScore:
    route_index: int                # 0 = ORS recommended route, 1.. = alternatives
    mode: str                       # walk | bike | drive
    ors_profile: Optional[str]      # foot-walking | cycling-regular | driving-car
    distance_km: float              # ORS route length
    duration_min: Optional[float]   # ORS travel-time estimate
    geometry: dict[str, Any]        # GeoJSON LineString, EPSG:4326 [lon, lat]
    metrics: Metrics
    crashes: CrashCounts
    people: PeopleCounts
    coverage: Coverage
    hourly: HourlyProfile
    hotspots: list[HotspotHit]
    matched: Matched
    low_data: bool
    low_data_reasons: list[str]
    percentile: Optional[float]     # mid-rank percentile (0-100) of crashes_per_km vs reference routes; None if not eligible
    percentile_bin: Optional[str]   # reference length bin used, e.g. "1-3 km" (merged bins span several)
    data_notes: list[str]           # plain-language caveats for display
    percentile_injury_fatal: Optional[float] = None   # same, for injury_fatal_per_km
    percentile_reference_n: Optional[int] = None      # eligible reference routes in that bin
    percentile_provisional: Optional[bool] = None     # True while the reference sample is below target
    crash_points: Optional[list[dict[str, Any]]] = None  # individual crashes (needs crash-level data; None until published)
    sections: Optional[list[dict[str, Any]]] = None   # where the route is covered / not covered (see interfaces.md)


@dataclass
class Query:
    origin: Optional[Place]
    destination: Optional[Place]
    mode: str
    alternatives: bool


@dataclass
class ScoreResult:
    """Top-level object returned by score_route() (and the stub)."""
    schema_version: str
    status: str                     # "ok" | "error"
    error: Optional[ErrorInfo]      # set when status == "error"
    query: Query
    routes: list[RouteScore]        # empty when status == "error"
    generated_at: str               # ISO-8601 UTC
    data_version: dict[str, str]    # published-data commit, OSM download date, etc.
    is_stub: bool = False


# --------------------------------------------------------------------------- #
# Schema helpers
# --------------------------------------------------------------------------- #
def to_dict(obj) -> dict:
    """Dataclass -> plain JSON-serializable dict."""
    return asdict(obj)


def _build(tp, value):
    """Recursively build dataclass ``tp`` from plain data, validating types."""
    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if tp is Any:
        return value
    if origin is typing.Union:  # Optional[...]
        if value is None:
            if type(None) in args:
                return None
            raise TypeError("None not allowed")
        inner = [a for a in args if a is not type(None)]
        return _build(inner[0], value)
    if origin is Literal:
        if value not in args:
            raise ValueError(f"{value!r} not in {args}")
        return value
    if origin is list:
        if not isinstance(value, list):
            raise TypeError(f"expected list, got {type(value).__name__}")
        return [_build(args[0], v) for v in value]
    if origin is dict:
        if not isinstance(value, dict):
            raise TypeError(f"expected dict, got {type(value).__name__}")
        return {_build(args[0], k): _build(args[1], v) for k, v in value.items()}
    if dataclasses.is_dataclass(tp):
        if not isinstance(value, dict):
            raise TypeError(f"{tp.__name__}: expected object, got {type(value).__name__}")
        hints = typing.get_type_hints(tp)
        names = {f.name for f in dataclasses.fields(tp)}
        extra = set(value) - names
        if extra:
            raise ValueError(f"{tp.__name__}: unexpected fields {sorted(extra)}")
        kwargs = {}
        for f in dataclasses.fields(tp):
            if f.name not in value:
                if f.default is not dataclasses.MISSING or f.default_factory is not dataclasses.MISSING:
                    continue
                raise ValueError(f"{tp.__name__}: missing field {f.name!r}")
            try:
                kwargs[f.name] = _build(hints[f.name], value[f.name])
            except (TypeError, ValueError) as exc:
                raise type(exc)(f"{tp.__name__}.{f.name}: {exc}") from None
        return tp(**kwargs)
    if tp is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"expected number, got {type(value).__name__}")
        return float(value)
    if tp is int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"expected int, got {type(value).__name__}")
        return value
    if tp in (str, bool):
        if not isinstance(value, tp):
            raise TypeError(f"expected {tp.__name__}, got {type(value).__name__}")
        return value
    return value


def from_dict(data: dict) -> ScoreResult:
    """Validate a plain dict against the schema and return a ScoreResult (raises on mismatch)."""
    result = _build(ScoreResult, data)
    _check_semantics(result)
    return result


def _check_semantics(r: ScoreResult) -> None:
    if r.status not in ("ok", "error"):
        raise ValueError("status must be 'ok' or 'error'")
    if r.status == "error" and (r.error is None or r.routes):
        raise ValueError("error results need an error and no routes")
    if r.status == "ok" and (r.error is not None or not r.routes):
        raise ValueError("ok results need routes and no error")
    if r.status == "ok" and r.query.mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    for rt in r.routes:
        if rt.mode != r.query.mode:
            raise ValueError("route mode differs from query mode")
        if rt.geometry.get("type") != "LineString" or len(rt.geometry.get("coordinates", [])) < 2:
            raise ValueError("geometry must be a GeoJSON LineString")
        if len(rt.hourly.counts) != 24:
            raise ValueError("hourly.counts must have 24 values")
        if not 0 <= rt.coverage.coverage_share <= 1:
            raise ValueError("coverage_share must be within [0, 1]")
        if rt.low_data and not rt.low_data_reasons:
            raise ValueError("low_data routes need at least one reason")


def to_json(result: ScoreResult, **kwargs) -> str:
    return json.dumps(to_dict(result), **kwargs)


# --------------------------------------------------------------------------- #
# Stub (no network calls)
# --------------------------------------------------------------------------- #
def score_route_stub(origin=None, destination=None, mode: str = "walk", alternatives: bool = True) -> dict:
    """Schema-complete example result for building the app before the real scorer exists.

    Always returns the same two example routes (one with a hotspot, one flagged
    low_data) from ``tests/fixtures/score_route_example.json``; ``mode`` only relabels
    the query and routes. Returns a plain JSON-serializable dict.
    """
    data = json.loads(Path(FIXTURE_PATH).read_text())
    if mode not in MODES:
        return to_dict(ScoreResult(
            schema_version=SCHEMA_VERSION, status="error",
            error=ErrorInfo("invalid_input", f"Mode must be one of: {', '.join(MODES)}."),
            query=Query(None, None, str(mode), alternatives), routes=[],
            generated_at=data["generated_at"], data_version=data["data_version"], is_stub=True))
    data["query"]["mode"] = mode
    for r in data["routes"]:
        r["mode"] = mode
        r["ors_profile"] = ORS_PROFILE[mode]
        r["metrics"]["primary_metric"] = PRIMARY_METRIC[mode]
    if not alternatives:
        data["routes"] = data["routes"][:1]
    data["is_stub"] = True
    from_dict(data)  # validate before handing it out
    return data


# --------------------------------------------------------------------------- #
# score_line: the ONE route-scoring function
# --------------------------------------------------------------------------- #
import functools  # noqa: E402

import geopandas as gpd  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import shapely  # noqa: E402
from shapely.geometry import LineString, MultiLineString, Point, mapping, shape  # noqa: E402

LAYERS_DIR = config.PUBLISHED_DIR  # the single data-directory constant for Phase 5 inputs

PIECE_M = 10.0                 # route pieces are at most this long
MATCH_M = 20.0                 # buffer / nearest-element distance
SEGMENT_SHARE = 0.5            # a surface segment needs >= 50% of its length in the buffer
HOTSPOT_M = 25.0
YEARS = 5                      # 2021-2025
LOW_DATA_COVERAGE = 0.5
MIN_REFERENCE_ROUTES = 50      # enforce the existing Phase 4 minimum even after all bins merge
LOW_DATA_MIN_CRASHES = 5       # Phase 4: fewer primary-mode crashes than this -> low_data (see interfaces.md)
WORST_HOURS_MIN_TOTAL = 20
WORST_HOURS_MIN_HOUR = 3
WORST_HOURS_RULE = (f"rank hours with >= {WORST_HOURS_MIN_HOUR} crashes; needs >= {WORST_HOURS_MIN_TOTAL} "
                    "crashes in the profile; ties broken by earlier hour")
PORT_AUTHORITY = frozenset({
    "LINCOLN TUNNEL", "HOLLAND TUNNEL", "GEORGE WASHINGTON BRIDGE",
    "GOETHALS BRIDGE", "OUTERBRIDGE CROSSING", "BAYONNE BRIDGE",
})
MODE_COLS = {  # mode -> (total, injury, fatal) columns in the element aggregates
    "walk": ("walk", "walk_injury", "walk_fatal"),
    "bike": ("bike", "bike_injury", "bike_fatal"),
    "drive": ("drive_all", "drive_injury", "drive_fatal"),
}
HOURLY_MODE = {"walk": "walk", "bike": "bike", "drive": "drive_all"}
RATE_MODE = {"walk": "walk", "bike": "bike", "drive": "drive_all"}
PEOPLE = ["ped_injured", "ped_killed", "cyc_injured", "cyc_killed",
          "mot_injured", "mot_killed", "persons_injured", "persons_killed"]
NOT_COVERED_REASONS = ("off_street", "no_usable_rate", "port_authority", "expressway_not_scored_for_mode", "independent_path", "unverified_path_type")
BASE_NOTE = ("Counts are crashes recorded by NYPD in 2021-2025. They describe how common recorded "
             "crashes were along this route, not your personal risk.")


def _truthy(v) -> bool:
    if isinstance(v, (list, tuple, np.ndarray)):
        return any(_truthy(x) for x in v)
    return str(v).strip().lower() in ("true", "yes", "1", "-1", "reverse")


@dataclass
class Layers:
    surface: gpd.GeoDataFrame        # non-limited-access segments with crash aggregates
    la: gpd.GeoDataFrame             # limited-access segments: corridor, kind, carriageways
    nodes: gpd.GeoDataFrame          # intersections with aggregates (excluding all-limited-access nodes)
    hourly: dict                     # (element_type, mode) -> DataFrame[id x 24]
    rates: dict                      # corridor -> {mode: row dict}
    hotspots: gpd.GeoDataFrame
    data_version: dict
    footways: gpd.GeoDataFrame | None = None
    hotspot_elements: pd.DataFrame | None = None
    crash_points: pd.DataFrame | None = None   # data/published/crashes_snapped.parquet (surface elements)


def load_layers(layers_dir: Path | None = None) -> Layers:
    """Read the published layers once and build spatial indexes."""
    from . import phase2b, snap

    d = Path(layers_dir) if layers_dir is not None else LAYERS_DIR
    seg = gpd.read_parquet(d / "segments_crashes.parquet")
    nodes = gpd.read_parquet(d / "intersections_crashes.parquet")
    hourly = pd.read_parquet(d / "hourly_crashes.parquet")
    rates = pd.read_parquet(d / "limited_access_rates.parquet")
    hot = gpd.read_parquet(d / "hotspots.parquet")
    result = build_layers(seg, nodes, hourly, rates, hot, d, kinds={n: k for n, k, _ in snap.LIMITED_ACCESS_ROADS},
                        canonical=phase2b.canonical)
    from .footway_links import load_context
    load_context(result, d)
    result.crash_points = load_crash_points(d)
    return result


CRASH_POINT_COLS = ["collision_id", "element_type", "element_id", "latitude", "longitude", "crash_date", "hour",
                    "time_unknown", "severity", "walk", "bike", "persons_injured", "persons_killed"]


def load_crash_points(layers_dir: Path | None = None) -> pd.DataFrame | None:
    """Published crash points (None if not published). Checked against the manifest checksum."""
    import hashlib
    d = Path(layers_dir) if layers_dir is not None else LAYERS_DIR
    path = d / "crashes_snapped.parquet"
    if not path.exists():
        return None
    try:
        man = json.loads((d / "manifest.json").read_text())
        entry = next(e for e in man["files"] if e["path"].endswith("/crashes_snapped.parquet"))
    except (OSError, ValueError, StopIteration):
        return None
    if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
        raise ValueError("crashes_snapped.parquet does not match its manifest checksum")
    cp = pd.read_parquet(path, columns=CRASH_POINT_COLS)
    cp["element_type"] = cp["element_type"].astype(str)
    return cp


def crash_points_for(cp: pd.DataFrame | None, mode: str, seg_ids, node_ids) -> list[dict] | None:
    """Crashes counting toward the route's primary metric on its matched surface elements."""
    if cp is None:
        return None
    sel = ((cp["element_type"].to_numpy() == "segment") & cp["element_id"].isin(seg_ids).to_numpy()) | \
          ((cp["element_type"].to_numpy() == "intersection") & cp["element_id"].isin(node_ids).to_numpy())
    if mode in ("walk", "bike"):
        sel &= cp[mode].to_numpy()
    sub = cp[sel].sort_values(["crash_date", "collision_id"])
    out = []
    for r in sub.itertuples(index=False):
        modes_ = [m for m, on in (("walk", r.walk), ("bike", r.bike), ("drive", True)) if on]
        out.append({"collision_id": r.collision_id, "lon": round(float(r.longitude), 6),
                    "lat": round(float(r.latitude), 6), "date": str(r.crash_date)[:10],
                    "hour": None if r.time_unknown else int(r.hour), "severity": str(r.severity),
                    "persons_injured": int(r.persons_injured), "persons_killed": int(r.persons_killed),
                    "modes": modes_})
    return out


def build_layers(seg, nodes, hourly, rates, hot, layers_dir=None, kinds=None, canonical=None) -> Layers:
    """Assemble :class:`Layers` from in-memory tables (also used by tests)."""
    kinds = kinds or {}
    canonical = canonical or (lambda x: x)
    count_cols = sorted({c for cols in MODE_COLS.values() for c in cols} | set(PEOPLE))
    seg = seg.copy()
    la_mask = seg["is_limited_access"].astype(bool)
    surface = seg.loc[~la_mask].copy()
    surface[count_cols] = surface[count_cols].astype("float64").fillna(0.0)
    la = seg.loc[la_mask, ["segment_id", "la_corridor", "length_m", "geometry"]
                 + (["oneway_list"] if "oneway_list" in seg else [])].copy()
    la["corridor"] = la["la_corridor"].map(lambda c: canonical(c) if isinstance(c, str) else None)
    la["kind"] = la["corridor"].map(lambda c: kinds.get(c) if c else None)
    la["carriageways"] = (la["oneway_list"].map(_truthy) if "oneway_list" in la else False).map({True: 2, False: 1})
    nodes = nodes.loc[~nodes["all_limited_access"].astype(bool)].copy()
    nodes[count_cols] = nodes[count_cols].astype("float64").fillna(0.0)
    hourly_idx = {}
    for (etype, mode), g in hourly.groupby(["element_type", "mode"]):
        hourly_idx[(etype, mode)] = g.pivot_table(index="element_id", columns="hour", values="count",
                                                  aggfunc="sum", fill_value=0).reindex(columns=range(24), fill_value=0)
    rate_map: dict = {}
    for row in rates.to_dict("records"):
        rate_map.setdefault(row["la_corridor"], {})[row["mode"]] = row
    for g in (surface, la, nodes, hot):
        g.sindex  # build spatial indexes now
    version = {"crash_years": "2021-2025", "scoring_policy": route_types.POLICY_VERSION, "matching_context": "none"}
    try:
        man = json.loads((Path(layers_dir) / "manifest.json").read_text()) if layers_dir else {}
        version["published_source_commit"] = man.get("source_commit", "")
        net = json.loads((config.REPORTS_DIR / "phase2a_manifest.json").read_text()).get("network", {})
        version["osm_downloaded_at"] = net.get("downloaded_at", "")
    except (OSError, ValueError):
        pass
    return Layers(surface=surface, la=la, nodes=nodes, hourly=hourly_idx, rates=rate_map,
                  hotspots=hot, data_version=version)


@functools.lru_cache(maxsize=1)
def get_layers() -> Layers:
    return load_layers()


_TO_UTM = None
_TO_LL = None


def _transformers():
    global _TO_UTM, _TO_LL
    if _TO_UTM is None:
        from pyproj import Transformer
        _TO_UTM = Transformer.from_crs(config.CRS_LATLON, config.CRS_ANALYSIS, always_xy=True)
        _TO_LL = Transformer.from_crs(config.CRS_ANALYSIS, config.CRS_LATLON, always_xy=True)
    return _TO_UTM, _TO_LL


def _as_lonlat_line(route_geometry) -> LineString:
    if isinstance(route_geometry, dict):
        geom = shape(route_geometry.get("geometry", route_geometry))
    elif isinstance(route_geometry, (list, tuple)):
        geom = LineString(route_geometry)
    else:
        geom = route_geometry
    if geom.geom_type == "MultiLineString":
        geom = shapely.line_merge(geom)
        if geom.geom_type == "MultiLineString":
            geom = LineString([c for part in geom.geoms for c in part.coords])
    if geom.geom_type != "LineString" or len(geom.coords) < 2:
        raise ValueError("route_geometry must be a LineString with at least 2 points (lon, lat)")
    return geom


def _nearest(gdf: gpd.GeoDataFrame, pts: np.ndarray, max_dist: float):
    """(index into gdf or -1, distance or inf) for each point."""
    idx = np.full(len(pts), -1, dtype=np.int64)
    dist = np.full(len(pts), np.inf)
    if len(gdf) == 0 or len(pts) == 0:
        return idx, dist
    (pi, gi), d = gdf.sindex.nearest(pts, max_distance=max_dist, return_all=False, return_distance=True)
    idx[pi] = gi
    dist[pi] = d
    return idx, dist


def _pieces(line_utm: LineString):
    dense = shapely.segmentize(line_utm, PIECE_M)
    xy = np.asarray(dense.coords)[:, :2]
    a, b = xy[:-1], xy[1:]
    length = np.hypot(*(b - a).T)
    keep = length > 1e-6
    a, b, length = a[keep], b[keep], length[keep]
    mids = shapely.points((a + b) / 2)
    return a, b, length, mids


def score_line(route_geometry, mode: str, layers: Layers | None = None, *, route_index: int = 0,
               waytypes=None) -> RouteScore:
    """Score one route line (GeoJSON / shapely / [[lon, lat], ...] in EPSG:4326) for a mode.

    This is the only function that computes route scores (Phase 5 user routes and Phase 4
    reference routes). Rules: docs/interfaces.md, "Phase 5 ... scoring rules".
    """
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    L = layers or get_layers()
    to_utm, _ = _transformers()
    line_ll = _as_lonlat_line(route_geometry)
    line = shapely.transform(line_ll, lambda xy: np.column_stack(to_utm.transform(xy[:, 0], xy[:, 1])))
    route_km = line.length / 1000

    # 1. Classify route pieces by the nearest network element within MATCH_M.
    original_types = route_types.edge_types(len(line.coords), waytypes, unassigned=-1)
    # Segmentize each ORIGINAL edge separately so metadata boundaries cannot move.
    parts = [_pieces(LineString([start, end])) for start, end in zip(line.coords[:-1], line.coords[1:])]
    a, b, plen, mids = [np.concatenate([part[i] for part in parts]) for i in range(4)]
    piece_types = np.concatenate([np.full(len(part[2]), code) for part, code in zip(parts, original_types)])
    is_path = np.isin(piece_types, list(route_types.PATH_TYPES))
    is_unverified = ~np.isin(piece_types, list(route_types.ROAD_TYPES | route_types.PATH_TYPES))
    # Footway includes sidewalks, pedestrian streets AND crossings. Type 7 alone
    # cannot distinguish these; conservatively withhold rather than borrow a road.
    forced_segments=np.full(len(plen),-1,dtype=int)
    forced_nodes=np.full(len(plen),-1,dtype=int)
    # Policy v4: walking footways (type 7) and bike cycleways (type 6) use the street-beside rule.
    fallback_code = {'walk': 7, 'bike': 6}.get(mode)
    if fallback_code is not None and L.footways is not None:
        from .footway_links import resolve
        subset=np.flatnonzero(piece_types == fallback_code)
        edges=[LineString([a[i],b[i]]) for i in subset]
        fs,fn=resolve(edges,L.footways,L.surface)
        forced_segments[subset]=fs;forced_nodes[subset]=fn
    verified_footway=(forced_segments>=0)|(forced_nodes>=0)
    # Policy v3: geometric sidewalk/crossing fallback for walking type-7 pieces that the explicit
    # links leave unresolved (explicit links take precedence). Pieces on limited-access bridges or
    # tunnels keep the existing bridge rules.
    fallback_segments: dict[int, tuple[int, ...]] = {}
    fallback_nodes: dict[int, int] = {}
    if fallback_code is not None:
        from . import sidewalk_fallback
        todo = np.flatnonzero((piece_types == fallback_code) & ~verified_footway)
        if len(todo):
            structures = L.la[L.la["kind"].isin(["bridge", "tunnel"])]
            _, sd = _nearest(structures, mids[todo], sidewalk_fallback.SIDEWALK_M)
            todo = todo[~np.isfinite(sd)]
        if len(todo):
            edge_of_piece = np.concatenate([np.full(len(part[2]), e) for e, part in enumerate(parts)])
            edge_len = np.hypot(*(np.diff(np.asarray(line.coords)[:, :2], axis=0)).T)
            fallback_segments, fallback_nodes = sidewalk_fallback.resolve(
                a, b, todo, edge_of_piece, edge_len, L.surface, L.nodes)
    fallback_sidewalk = np.zeros(len(plen), dtype=bool)
    fallback_sidewalk[list(fallback_segments)] = True
    fallback_crossing = np.zeros(len(plen), dtype=bool)
    fallback_crossing[list(fallback_nodes)] = True
    # Element -> route pieces that selected it (explicit links and fallback, deduplicated later).
    seg_pieces: dict[int, list[int]] = {}
    node_pieces: dict[int, list[int]] = {}
    for i in np.flatnonzero(forced_segments >= 0):
        seg_pieces.setdefault(int(forced_segments[i]), []).append(int(i))
    for i in np.flatnonzero(forced_nodes >= 0):
        node_pieces.setdefault(int(forced_nodes[i]), []).append(int(i))
    for i, targets in fallback_segments.items():
        for t in targets:
            seg_pieces.setdefault(int(t), []).append(int(i))
    for i, t in fallback_nodes.items():
        node_pieces.setdefault(int(t), []).append(int(i))
    verified_footway = verified_footway | fallback_sidewalk | fallback_crossing
    is_unverified &= ~verified_footway
    is_path &= ~verified_footway   # bike lanes beside a street (v4) are covered, not independent paths
    # Supported footways NEVER enter the generic nearest-road path.
    allowed = np.isin(piece_types,list(route_types.ROAD_TYPES))
    s_idx, s_d = _nearest(L.surface, mids, MATCH_M)
    if mode == "drive":
        la_cand = L.la
        x_idx, x_d = np.full(len(mids), -1), np.full(len(mids), np.inf)
    else:  # walk / bike: bridges only (decision 6); expressways tracked separately
        la_cand = L.la[L.la["kind"].eq("bridge")]
        expwy = L.la[~L.la["kind"].eq("bridge")]
        x_idx, x_d = _nearest(expwy, mids, MATCH_M)
    l_idx, l_d = _nearest(la_cand, mids, MATCH_M)
    is_la = allowed & (l_d <= MATCH_M) & (l_d < s_d)
    is_surface = allowed & ~is_la & (s_d <= MATCH_M)
    is_expwy = allowed & ~is_la & ~is_surface & (x_d <= MATCH_M)
    is_off = allowed & ~is_la & ~is_surface & ~is_expwy

    not_cov = {r: 0.0 for r in NOT_COVERED_REASONS}
    not_cov["independent_path"] = float(plen[is_path].sum() / 1000)
    not_cov["unverified_path_type"] = float(plen[is_unverified].sum() / 1000)
    not_cov["off_street"] = float(plen[is_off].sum() / 1000)
    not_cov["expressway_not_scored_for_mode"] = float(plen[is_expwy].sum() / 1000)
    surface_km = float(plen[is_surface | verified_footway].sum() / 1000)

    # 2. Limited-access pieces: corridor rates x km x carriageways x years (decisions 3-6).
    corridors: list[CorridorUse] = []
    la_tot = {"total": 0.0, "injury": 0.0, "fatal": 0.0, "all": 0.0}
    la_people = {p: 0.0 for p in PEOPLE}
    la_scored_km = 0.0
    notes: list[str] = [BASE_NOTE]
    if mode == "bike" and (fallback_sidewalk | fallback_crossing).any():
        notes.append(sidewalk_fallback.BIKE_LANE_NOTE)
    elif fallback_sidewalk.any():
        notes.append(sidewalk_fallback.SIDEWALK_NOTE)
    if mode == "walk" and fallback_crossing.any():
        notes.append(sidewalk_fallback.CROSSING_NOTE)
    if ((forced_segments >= 0) | (forced_nodes >= 0)).any():
        notes.append("Verified sidewalk links use explicit parent-segment records; verified crossings use explicit junction records. These are street/junction context, not proof that crashes occurred on the footway.")
    if is_path.any():
        notes.append("Independent paths, tracks, cycleways, steps, ferries or construction sections are outside this road-based crash layer; nearby road counts are not assigned to them.")
    if is_unverified.any():
        notes.append("Some route sections have absent/unknown road types or ambiguous footway tags (including sidewalks/crossings). Their crash coverage is unverified; they are not treated as zero-crash streets.")
    if is_la.any():
        rows = la_cand.iloc[l_idx[is_la]]
        piece = pd.DataFrame({"corridor": rows["corridor"].fillna("(unnamed ramp or link)").to_numpy(),
                              "km": plen[is_la] / 1000, "carr": rows["carriageways"].to_numpy()})
        piece["km_carr"] = piece["km"] * piece["carr"]
        for corr, g in piece.groupby("corridor", sort=False):
            km, km_carr = float(g["km"].sum()), float(g["km_carr"].sum())
            carr = int(round(km_carr / km)) if km > 0 else 1
            rate_rows = L.rates.get(corr, {})
            main = rate_rows.get(RATE_MODE[mode])
            usable = bool(main and main.get("rate_available"))
            if corr in PORT_AUTHORITY:
                status, rate, exp = "port_authority", None, None
                not_cov["port_authority"] += km
            elif not usable:
                status, rate, exp = "no_usable_rate", None, None
                not_cov["no_usable_rate"] += km
            else:
                status = "scored"
                rate = float(main["crashes_per_road_edge_km_year"])
                exp = rate * km_carr * YEARS
                la_scored_km += km
                la_tot["total"] += exp
                allrow = rate_rows.get("drive_all")
                la_tot["all"] += float(allrow["crashes_per_road_edge_km_year"]) * km_carr * YEARS if allrow else exp
                if mode == "drive":
                    inj, fat = rate_rows.get("drive_injury"), rate_rows.get("fatal")
                    la_tot["injury"] += float(inj["crashes_per_road_edge_km_year"]) * km_carr * YEARS if inj else 0.0
                    la_tot["fatal"] += float(fat["crashes_per_road_edge_km_year"]) * km_carr * YEARS if fat else 0.0
                else:
                    la_tot["injury"] += exp
                if allrow and allrow.get("road_edge_km"):
                    for p in PEOPLE:
                        la_people[p] += float(allrow.get(p, 0) or 0) / float(allrow["road_edge_km"]) * km_carr
            corridors.append(CorridorUse(corridor=corr, route_km=round(km, 3), carriageways=carr, status=status,
                                         rate_per_km_year=None if rate is None else round(rate, 4),
                                         expected_crashes=None if exp is None else round(exp, 2)))
    la_km = float(plen[is_la].sum() / 1000)
    # Per-piece status for drawing (display only; the counts above are unchanged by this).
    piece_status = np.full(len(plen), "unverified_path_type", dtype=object)
    piece_status[is_path] = "independent_path"
    piece_status[is_off] = "off_street"
    piece_status[is_expwy] = "expressway_not_scored_for_mode"
    piece_status[is_surface | verified_footway] = "covered_street"
    if is_la.any():
        status_of = {c.corridor: c.status for c in corridors}
        names = la_cand.iloc[l_idx[is_la]]["corridor"].fillna("(unnamed ramp or link)").to_numpy()
        piece_status[is_la] = ["covered_highway" if status_of.get(n) == "scored" else status_of.get(n, "no_usable_rate")
                               for n in names]

    # 3. Surface streets: >= 50% of segment length inside a 20 m buffer of the surface pieces.
    seg_ids: list[int] = []
    node_ids: list[int] = []
    counts = {"total": 0.0, "injury": 0.0, "fatal": 0.0, "all": 0.0}
    people = dict(la_people)
    hourly_counts = np.zeros(24, dtype=np.int64)
    msegs=L.surface.iloc[[]]
    mnodes=L.nodes.iloc[[]]
    surf_lines=None
    if is_surface.any():
        surf_lines = MultiLineString([[(x0,y0),(x1,y1)] for (x0,y0),(x1,y1) in zip(a[is_surface],b[is_surface])])
        buf=surf_lines.buffer(MATCH_M)
        cand=L.surface.sindex.query(buf,predicate='intersects')
        if len(cand):
            sub=L.surface.iloc[cand]
            ratio=shapely.length(shapely.intersection(sub.geometry.values,buf))/np.maximum(sub.geometry.length.to_numpy(),1e-9)
            msegs=sub[ratio>=SEGMENT_SHARE]
        nidx=L.nodes.sindex.query(surf_lines,predicate='dwithin',distance=MATCH_M)
        mnodes=L.nodes.iloc[np.unique(nidx)] if len(nidx) else L.nodes.iloc[[]]
    # Only each authorized parent can use its projected footway coverage.
    from shapely.ops import substring, unary_union
    selected=set(int(v) for v in msegs.segment_id)
    surf_buf=buf if surf_lines is not None else None
    for target in sorted(seg_pieces):
        row=L.surface[L.surface.segment_id.eq(target)].iloc[0]
        pieces=[]
        for i in seg_pieces[target]:
            start,end=(row.geometry.project(Point(p)) for p in (a[i],b[i]))
            projected=substring(row.geometry,min(start,end),max(start,end))
            if projected.geom_type=='LineString':pieces.append(projected)
        # buffer(projected ∪ road pieces) = buffer(projected) ∪ (the route's road-piece buffer, computed once)
        zones=[unary_union(pieces).buffer(MATCH_M)] if pieces else []
        if surf_buf is not None:zones.append(surf_buf)
        if zones:
            covered=unary_union([row.geometry.intersection(z) for z in zones]).length
            if covered/row.geometry.length>=SEGMENT_SHARE:
                selected.add(int(target))
    msegs=L.surface[L.surface.segment_id.isin(selected)]
    junctions=set(int(v) for v in mnodes.node_id)| set(node_pieces)
    mnodes=L.nodes[L.nodes.node_id.isin(junctions)]
    tc,ic,fc=MODE_COLS[mode]
    for g in (msegs,mnodes):
        counts['total']+=float(g[tc].sum());counts['injury']+=float(g[ic].sum())
        counts['fatal']+=float(g[fc].sum());counts['all']+=float(g.drive_all.sum())
        for p in PEOPLE:people[p]+=float(g[p].sum())
    seg_ids=sorted(int(v) for v in msegs.segment_id)
    node_ids=sorted(int(v) for v in mnodes.node_id)
    for etype,ids in (('segment',seg_ids),('intersection',node_ids)):
        tab=L.hourly.get((etype,HOURLY_MODE[mode]))
        if tab is not None and ids:
            hourly_counts+=tab.reindex(ids,fill_value=0).to_numpy().sum(axis=0).astype(np.int64)

    points = crash_points_for(L.crash_points, mode, seg_ids, node_ids)

    # 4. Coverage and metrics (per covered km).
    covered_km = surface_km + la_scored_km
    share = min(1.0, covered_km / route_km) if route_km > 0 else 0.0
    total = counts["total"] + la_tot["total"]
    injury = counts["injury"] + la_tot["injury"]
    fatal = counts["fatal"] + la_tot["fatal"]
    all_cr = counts["all"] + la_tot["all"]

    def per_km(x):
        return round(x / covered_km, 3) if covered_km > 0 else None

    metrics = Metrics(primary_metric=PRIMARY_METRIC[mode], crashes_per_km=per_km(total),
                      crashes_per_km_year=round(total / covered_km / YEARS, 3) if covered_km > 0 else None,
                      injury_fatal_per_km=per_km(injury + fatal),
                      persons_injured_per_km=per_km(people["persons_injured"]),
                      persons_killed_per_km=per_km(people["persons_killed"]))

    # 5. Hourly profile and worst hours.
    hourly_total = int(hourly_counts.sum())
    worst: list[dict[str, int]] = []
    if hourly_total >= WORST_HOURS_MIN_TOTAL:
        order = sorted(range(24), key=lambda h: (-hourly_counts[h], h))
        worst = [{"hour": int(h), "count": int(hourly_counts[h])} for h in order
                 if hourly_counts[h] >= WORST_HOURS_MIN_HOUR][:3]

    # 6. Hotspots within 25 m of the route's surface-street pieces. Hotspots are built only from
    #    surface-street crashes, so a route on an elevated expressway does not pick up the
    #    clusters on the streets beneath it.
    hits: list[HotspotHit] = []
    hit_distances={}
    if surf_lines is not None:
        hidx=L.hotspots.sindex.query(surf_lines,predicate='dwithin',distance=HOTSPOT_M)
        for h in L.hotspots.iloc[np.unique(hidx)].itertuples():
            hit_distances[str(h.hotspot_id)]=float(h.geometry.distance(surf_lines))
    if verified_footway.any() and L.hotspot_elements is None:
        notes.append('Hotspot membership evidence is unavailable for verified footway contexts; no hotspot hits are inferred for them.')
    if L.hotspot_elements is not None:
        for kind,targets,accepted in (('segment',seg_pieces,set(seg_ids)),('node',node_pieces,set(node_ids))):
            for target in set(targets) & accepted:
                member=L.hotspot_elements
                ids=set(member.loc[member.element_type.eq(kind)&member.element_id.eq(target),'hotspot_id'])
                if not ids:continue
                indexes=targets[target]
                context=MultiLineString([[a[i],b[i]] for i in indexes])
                for h in L.hotspots[L.hotspots.hotspot_id.isin(ids)].itertuples():
                    distance=float(h.geometry.distance(context))
                    if distance<=HOTSPOT_M:
                        hit_distances[str(h.hotspot_id)]=min(distance,hit_distances.get(str(h.hotspot_id),float('inf')))
    selected_hotspots=L.hotspots[L.hotspots.hotspot_id.isin(hit_distances)]
    for h in sorted(selected_hotspots.itertuples(),key=lambda h:(hit_distances[str(h.hotspot_id)],str(h.hotspot_id))):
        hits.append(HotspotHit(hotspot_id=str(h.hotspot_id),name=str(h.name),injury_crashes=int(h.injury_crashes),
             distance_m=round(hit_distances[str(h.hotspot_id)],1),parameter_sensitive=bool(h.parameter_sensitive),
             diffuse_extent=bool(h.diffuse_extent),lon=float(h.longitude),lat=float(h.latitude)))

    # 7. low_data and plain-language notes.
    reasons = []
    if (piece_types < 0).any():
        reasons.append("Road-type metadata is incomplete or invalid; reference comparisons are withheld.")
    if share < LOW_DATA_COVERAGE:
        reasons.append(f"Only {share:.0%} of this route has crash data (needs at least {LOW_DATA_COVERAGE:.0%}).")
    if total < LOW_DATA_MIN_CRASHES:
        what = {"walk": "pedestrian", "bike": "bike", "drive": ""}[mode]
        reasons.append(f"Only {total:.0f} {what + ' ' if what else ''}crashes were recorded on the covered part "
                       f"(at least {LOW_DATA_MIN_CRASHES} are needed for a fair comparison).")
    if reasons:
        notes.append("This route can't be fairly compared with other routes, but the crashes recorded on it are "
                     "shown.")
    notes += _data_notes(mode, not_cov, corridors, hits, hourly_total, worst, la_km)
    if points is not None and la_tot["total"] > 0:
        notes.append(f"About {la_tot['total']:.1f} estimated crashes on highways and bridges are counted but not "
                     "shown as points: their exact locations are often missing.")

    def r3(x):
        return round(float(x), 3)

    return RouteScore(
        route_index=route_index, mode=mode, ors_profile=None, distance_km=r3(route_km), duration_min=None,
        geometry=mapping(line_ll) | {"coordinates": [list(c[:2]) for c in line_ll.coords]},
        metrics=metrics,
        crashes=CrashCounts(total=round(total, 2), injury=round(injury, 2), fatal=round(fatal, 2),
                            all_crashes=round(all_cr, 2)),
        people=PeopleCounts(**{p: round(people[p], 2) for p in PEOPLE}),
        coverage=Coverage(route_km=r3(route_km), covered_km=r3(covered_km), coverage_share=round(share, 3),
                          surface_km=r3(surface_km), limited_access_km=r3(la_km),
                          not_covered_km={k: r3(v) for k, v in not_cov.items()}),
        hourly=HourlyProfile(counts=[int(x) for x in hourly_counts], total=hourly_total, worst_hours=worst,
                             rule=WORST_HOURS_RULE),
        hotspots=hits,
        matched=Matched(segment_ids=seg_ids, intersection_ids=node_ids, corridors=corridors),
        low_data=bool(reasons), low_data_reasons=reasons,
        percentile=None, percentile_bin=None, data_notes=notes, crash_points=points,
        sections=_sections(a, b, plen, piece_status),
    )


SECTION_COVERED = ("covered_street", "covered_highway")


def _sections(a, b, plen, status) -> list[dict]:
    """Consecutive route pieces with the same status, as lon/lat LineStrings (simplified to ~1 m)."""
    if len(plen) == 0:
        return []
    _, to_ll = _transformers()
    out, start = [], 0
    for i in range(1, len(plen) + 1):
        if i == len(plen) or status[i] != status[start]:
            pts = np.vstack([a[start:i], b[i - 1:i]])
            line = shapely.simplify(LineString(pts), 1.0)
            xy = np.asarray(line.coords)
            lon, lat = to_ll.transform(xy[:, 0], xy[:, 1])
            out.append({"status": str(status[start]), "covered": status[start] in SECTION_COVERED,
                        "km": round(float(plen[start:i].sum()) / 1000, 3),
                        "geometry": {"type": "LineString",
                                     "coordinates": [[round(float(x), 6), round(float(y), 6)] for x, y in zip(lon, lat)]}})
            start = i
    return out


def route_sections(route_geometry, mode: str, waytypes=None, layers: Layers | None = None) -> list[dict]:
    """``sections`` for a stored route (e.g. a preset), via the one scorer."""
    return score_line(route_geometry, mode, layers or get_layers(), waytypes=waytypes).sections


def _data_notes(mode, not_cov, corridors, hits, hourly_total, worst, la_km) -> list[str]:
    out = []
    if not_cov["off_street"] >= 0.05:
        out.append(f"{not_cov['off_street']:.2f} km of this route is on paths away from streets (for example greenways "
                   "or park paths). The data only records crashes involving motor vehicles on streets, so that part "
                   "is not scored. It is not the same as zero crashes.")
    pa = [c.corridor.title() for c in corridors if c.status == "port_authority"]
    if pa:
        out.append(f"This route uses the {', '.join(pa)}. NYPD records almost none of the crashes there (the Port "
                   "Authority polices it), so that part is not scored.")
    if not_cov["no_usable_rate"] >= 0.05:
        out.append(f"{not_cov['no_usable_rate']:.2f} km is on highway ramps or highway sections without a reliable "
                   "crash rate, so that part is not scored.")
    if not_cov["expressway_not_scored_for_mode"] >= 0.05:
        out.append(f"{not_cov['expressway_not_scored_for_mode']:.2f} km runs beside an expressway with no city street "
                   "nearby; expressway crashes are not counted for walking or cycling.")
    scored = [c for c in corridors if c.status == "scored"]
    if scored:
        names = ", ".join(sorted({c.corridor.title() for c in scored}))
        out.append(f"On {names}, crashes are estimated from the road's average recorded crash rate in both directions, "
                   "because exact crash locations on highways and bridges are often missing.")
        if mode in ("walk", "bike"):
            out.append("Bridge estimates for walking and cycling have no injury/fatal split, so they are all counted "
                       "as injury crashes. Bridge paths may be separated from traffic.")
    for h in hits:
        if h.parameter_sensitive:
            out.append(f"The route passes a cluster of injury crashes ({h.name}). Its shape changes with clustering "
                       "settings, so treat its boundary as approximate.")
        if h.diffuse_extent:
            out.append(f"The {h.name} cluster is spread out (parts are more than 1 km apart).")
    if hourly_total:
        out.append("The hour-of-day profile leaves out crashes recorded at exactly midnight, which often means the "
                   "time was unknown.")
    if la_km > 0:
        out.append("The hour-of-day profile covers city streets only, not highways or bridges.")
    if not worst:
        out.append("Too few crashes to rank the worst hours of the day.")
    if mode == "bike":
        out.append("Bike counts include crashes involving cyclists, e-bikes, e-scooters and pedicabs.")
    return out


# --------------------------------------------------------------------------- #
# score_route: geocode -> route -> score_line -> schema
# --------------------------------------------------------------------------- #
NETWORK_PROXIMITY_M = 500  # a place farther than this from the street network is "outside NYC"


def _percentile_table():
    """Published reference percentile table (None if not published yet)."""
    global _PCT_TABLE
    if _PCT_TABLE is None:
        path = LAYERS_DIR / "reference_percentiles.parquet"
        _PCT_TABLE = pd.read_parquet(path) if path.exists() else pd.DataFrame()
    return _PCT_TABLE


_PCT_TABLE = None


def percentile_row(mode: str, length_km: float, metric: str = "primary", table: pd.DataFrame | None = None, *, matching_context=None):
    """The reference row (merged length bin) for ``mode``/``length_km``/``metric``, or None."""
    t = _percentile_table() if table is None else table
    if t is None or t.empty or length_km is None:
        return None
    if "scoring_policy" not in t or not t["scoring_policy"].eq(route_types.POLICY_VERSION).any():
        return None
    if matching_context is None and table is None:
        matching_context=get_layers().data_version.get('matching_context','none')
    if matching_context is not None:
        if 'matching_context' not in t:return None
        t=t[t.matching_context.eq(matching_context)]
    m = t[t["mode"].eq(mode) & t["metric"].eq(metric) & t["scoring_policy"].eq(route_types.POLICY_VERSION)]
    hit = m[(m["bin_lo"] <= length_km) & ((length_km < m["bin_hi"]) | (m["bin_hi"].eq(m["bin_hi"].max())
                                                                       & (length_km <= m["bin_hi"])))]
    if hit.empty or int(hit.iloc[0]["n_eligible"]) < MIN_REFERENCE_ROUTES:
        return None
    return hit.iloc[0]


def percentile_of(value, mode: str, length_km: float, metric: str = "primary", table: pd.DataFrame | None = None, *, matching_context=None):
    """Mid-rank percentile (0-100) of ``value`` among eligible reference routes of the same mode and
    length bin (Phase 4). ``metric`` is "primary" (crashes per covered km) or "injury_fatal".
    Returns None when there is no reference bin for this length or no eligible routes in it.
    """
    from .reference import midrank_percentile

    row = percentile_row(mode, length_km, metric, table, matching_context=matching_context)
    if row is None or value is None:
        return None
    return midrank_percentile(float(value), row["quantiles"])


def _fill_percentiles(s: "RouteScore", mode: str, table: pd.DataFrame | None = None, *, matching_context=None) -> None:
    """Fill percentile fields for eligible routes (coverage >= 0.5 and not low_data)."""
    if s.low_data or s.coverage.coverage_share < LOW_DATA_COVERAGE:
        return
    row = percentile_row(mode, s.distance_km, "primary", table, matching_context=matching_context)
    if row is None:
        s.data_notes.append("No reference routes with a compatible scoring policy and length are available, so no percentile is shown.")
        return
    s.percentile = percentile_of(s.metrics.crashes_per_km, mode, s.distance_km, "primary", table, matching_context=matching_context)
    s.percentile_injury_fatal = percentile_of(s.metrics.injury_fatal_per_km, mode, s.distance_km, "injury_fatal", table, matching_context=matching_context)
    s.percentile_bin = str(row["bin"])
    s.percentile_reference_n = int(row["n_eligible"])
    s.percentile_provisional = bool(row["provisional"])
    if s.percentile_provisional:
        s.data_notes.append(f"The percentile is provisional: it compares this route with {int(row['n_eligible'])} "
                            f"reference {mode} routes of {row['bin']}, and more reference routes are being added.")


def _error(code: str, message: str, mode, alternatives, detail=None, origin=None, destination=None,
           data_version=None) -> dict:
    from datetime import datetime, timezone
    res = ScoreResult(schema_version=SCHEMA_VERSION, status="error", error=ErrorInfo(code, message, detail),
                      query=Query(origin, destination, str(mode), bool(alternatives)), routes=[],
                      generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      data_version=data_version or {})
    return to_dict(res)


def _place(g) -> Place:
    return Place(label=g.label, lon=g.lon, lat=g.lat, source=g.source, confidence=g.confidence, borough=g.borough)


def _near_network(place: Place, L: Layers) -> bool:
    to_utm, _ = _transformers()
    x, y = to_utm.transform(place.lon, place.lat)
    _, d = _nearest(L.nodes, np.array([shapely.Point(x, y)]), NETWORK_PROXIMITY_M)
    return bool(np.isfinite(d[0]))


def resolve_places(origin, destination, mode: str, alternatives: bool, L: Layers, geocode_fn=None):
    """Step 1 of score_route: geocode both ends and check they are on the network.
    Returns (origin Place, destination Place, None) or (None, None, error dict)."""
    from . import geocode as gc
    geocode_fn = geocode_fn or gc.geocode
    dv = L.data_version
    places = []
    for label, q in (("origin", origin), ("destination", destination)):
        try:
            places.append(_place(geocode_fn(q)))
        except gc.GeocodeError as exc:
            msg = exc.message if label == "origin" else exc.message.replace("That point", "The destination")
            return None, None, _error(exc.code, f"{label.title()}: {msg}", mode, alternatives, detail=exc.detail,
                                      data_version=dv)
    o, d = places
    for label, p in (("Origin", o), ("Destination", d)):
        if not _near_network(p, L):
            return o, d, _error("outside_nyc", f"{label} is not on New York City's street network.", mode,
                                alternatives, detail=f"lon={p.lon}, lat={p.lat}", origin=o, destination=d,
                                data_version=dv)
    return o, d, None


def fetch_routes(o: Place, d: Place, mode: str, alternatives: bool, L: Layers, routes_fn=None):
    """Step 2: ORS routes (cached). Returns (routes, None) or (None, error dict)."""
    from . import routing as rt
    routes_fn = routes_fn or rt.get_routes
    try:
        return routes_fn((o.lon, o.lat), (d.lon, d.lat), mode, alternatives), None
    except rt.RoutingError as exc:
        return None, _error(exc.code, exc.message, mode, alternatives, detail=exc.detail, origin=o, destination=d,
                            data_version=L.data_version)


def score_ors_route(r, mode: str, L: Layers) -> "RouteScore":
    """Step 3: score one ORS route with score_line and fill its ORS fields and percentiles."""
    s = score_line(r.geometry, mode, L, route_index=r.route_index, waytypes=r.waytypes)
    s.ors_profile = r.profile
    s.distance_km = round(r.distance_km, 3)
    s.duration_min = None if r.duration_min is None else round(r.duration_min, 1)
    s.geometry = r.geometry
    _fill_percentiles(s, mode, matching_context=L.data_version.get("matching_context", "none"))
    return s


def assemble(o: Place, d: Place, mode: str, alternatives: bool, scored: list, L: Layers) -> dict:
    """Step 4: the validated ScoreResult dict."""
    from datetime import datetime, timezone
    result = ScoreResult(schema_version=SCHEMA_VERSION, status="ok", error=None,
                         query=Query(o, d, mode, bool(alternatives)), routes=scored,
                         generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         data_version=L.data_version)
    out = to_dict(result)
    from_dict(out)
    return out


def score_route(origin, destination, mode: str, alternatives: bool = True, *, layers: Layers | None = None,
                geocode_fn=None, routes_fn=None) -> dict:
    """Geocode, route and score. Returns a JSON-serializable dict in the ScoreResult schema.

    ``origin``/``destination``: text or (lon, lat). Errors are returned as
    ``{"status": "error", "error": {code, message, detail}, ...}``, never raised:
    invalid_input, no_geocode_match, outside_nyc, geocoder_unavailable, unroutable,
    ors_quota_exhausted, ors_unavailable, missing_api_key, internal_error.
    ``geocode_fn`` / ``routes_fn`` let tests inject fakes. The steps are also public
    (``resolve_places``, ``fetch_routes``, ``score_ors_route``, ``assemble``) so the app can show
    the main route before its alternatives are scored.
    """
    if mode not in MODES:
        return _error("invalid_input", f"Mode must be one of: {', '.join(MODES)}.", mode, alternatives)
    try:
        L = layers or get_layers()
    except Exception as exc:  # noqa: BLE001
        return _error("internal_error", "Crash data could not be loaded.", mode, alternatives,
                      detail=f"{type(exc).__name__}: {exc}")
    o, d, err = resolve_places(origin, destination, mode, alternatives, L, geocode_fn)
    if err:
        return err
    routes, err = fetch_routes(o, d, mode, alternatives, L, routes_fn)
    if err:
        return err
    try:
        scored = [score_ors_route(r, mode, L) for r in routes]
    except Exception as exc:  # noqa: BLE001
        return _error("internal_error", "The route could not be scored.", mode, alternatives,
                      detail=f"{type(exc).__name__}: {exc}", origin=o, destination=d, data_version=L.data_version)
    return assemble(o, d, mode, alternatives, scored, L)
