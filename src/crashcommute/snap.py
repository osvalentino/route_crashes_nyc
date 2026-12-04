"""Crash location types and name-aware snapping to the street network (Phase 2a).

Contents
--------
* :func:`normalize_name` - one street-name normalizer for NYPD *and* OSM names.
* :func:`classify_limited_access` - the single limited-access classifier, shared
  by the network (OSM edge names), crash location types and the diagnostics.
* :func:`location_type` - "limited_access" / "intersection" / "address".
* Snapping: intersection crashes to consolidated nodes within R metres (name
  preference), address crashes to non-limited-access segments (name match within
  50 m, else nearest within 25 m), everything else "unsnapped".
"""

from __future__ import annotations

import re

import geopandas as gpd
import numpy as np
import pandas as pd

from . import config

# --------------------------------------------------------------------------- #
# Name normalizer
# --------------------------------------------------------------------------- #
# Canonical forms are the short abbreviations (AVE, ST, BLVD, ...), applied token by token.
_TOKEN_MAP = {
    # street types
    "AVENUE": "AVE", "AVE": "AVE", "AV": "AVE", "AVEN": "AVE", "AVENU": "AVE", "AVN": "AVE",
    "STREET": "ST", "STR": "ST", "STRT": "ST", "ST": "ST",
    "BOULEVARD": "BLVD", "BLVD": "BLVD", "BL": "BLVD", "BOULV": "BLVD", "BLV": "BLVD",
    "PLACE": "PL", "PL": "PL",
    "ROAD": "RD", "RD": "RD",
    "PARKWAY": "PKWY", "PKWY": "PKWY", "PKY": "PKWY", "PRKWY": "PKWY", "PWKY": "PKWY", "PKWAY": "PKWY",
    "EXPRESSWAY": "EXPY", "EXPWY": "EXPY", "EXPY": "EXPY", "EXWY": "EXPY", "EXPRESSWY": "EXPY",
    "EXPRESWAY": "EXPY", "EXPRESS": "EXPY", "EXP": "EXPY", "EXPWAY": "EXPY",
    "DRIVE": "DR", "DR": "DR",
    "LANE": "LN", "LN": "LN",
    "COURT": "CT", "CT": "CT",
    "TERRACE": "TER", "TERR": "TER", "TER": "TER",
    "HIGHWAY": "HWY", "HWY": "HWY", "HGWY": "HWY",
    "TURNPIKE": "TPKE", "TPKE": "TPKE", "TPK": "TPKE",
    "FREEWAY": "FWY", "FWY": "FWY",
    "BRIDGE": "BRIDGE", "BR": "BRIDGE", "BRG": "BRIDGE", "BRDG": "BRIDGE",
    "TUNNEL": "TUNNEL", "TUNL": "TUNNEL", "TUNN": "TUNNEL",
    "PLAZA": "PLZ", "PLZ": "PLZ",
    "SQUARE": "SQ", "SQ": "SQ",
    "EXTENSION": "EXT", "EXTENTION": "EXT", "EXTN": "EXT", "EXT": "EXT",
    "CONCOURSE": "CONC", "CONC": "CONC",
    "CRESCENT": "CRES", "CRES": "CRES",
    "CIRCLE": "CIR", "CIR": "CIR",
    "THRUWAY": "THWY", "THWY": "THWY",
    # directions
    "EAST": "E", "WEST": "W", "NORTH": "N", "SOUTH": "S",
    # others
    "SAINT": "ST", "MOUNT": "MT", "FORT": "FT", "JUNIOR": "JR",
    "BROOKLYN": "BROOKLYN", "BKLYN": "BROOKLYN", "QUEENS": "QUEENS", "QNS": "QUEENS",
}
_WORD_ORDINALS = {
    "FIRST": "1", "SECOND": "2", "THIRD": "3", "FOURTH": "4", "FIFTH": "5", "SIXTH": "6",
    "SEVENTH": "7", "EIGHTH": "8", "NINTH": "9", "TENTH": "10", "ELEVENTH": "11", "TWELFTH": "12",
}
_STREET_TYPES = {"AVE", "ST", "PL", "RD", "BLVD", "DR", "TER", "LN", "CT"}


def _is_missing(value) -> bool:
    return value is None or value is pd.NA or (isinstance(value, float) and np.isnan(value))


def normalize_name(value) -> str | None:
    """Normalize a street name from NYPD or OSM to a canonical, comparable string.

    Uppercase; drop periods and apostrophes ("L.I.E." -> "LIE"); other punctuation
    becomes a space; ordinals lose their suffix ("14TH" -> "14", "THIRD AVE" -> "3 AVE");
    street types, directions and common words map to one abbreviation
    ("AVENUE"/"AVE" -> "AVE", "EAST" -> "E", "EXPRESSWAY"/"EXPWY"/"EXPY" -> "EXPY").

    >>> normalize_name("East 125th Street")
    'E 125 ST'
    >>> normalize_name("E 125 ST")
    'E 125 ST'
    """
    if _is_missing(value):
        return None
    s = str(value).upper()
    s = re.sub(r"[.'’]", "", s)
    s = re.sub(r"[^A-Z0-9]+", " ", s)
    s = re.sub(r"\b(\d+)(ST|ND|RD|TH)\b", r"\1", s)
    tokens = s.split()
    if not tokens:
        return None
    out: list[str] = []
    for i, tok in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        if tok in _WORD_ORDINALS and nxt is not None and _TOKEN_MAP.get(nxt, nxt) in _STREET_TYPES:
            out.append(_WORD_ORDINALS[tok])
        else:
            out.append(_TOKEN_MAP.get(tok, tok))
    return " ".join(out)


def street_from_address(value) -> str | None:
    """Street part of an NYPD off-street address ("110-00 ROCKAWAY BLVD" -> "ROCKAWAY BLVD")."""
    if _is_missing(value):
        return None
    # Remove the house number BEFORE normalization: normalization erases the
    # hyphen in Queens house numbers and converts Fifth to 5. Greedily stripping
    # numeric tokens afterwards also removes the numbered street itself.
    street = re.sub(r"^\s*\d+[A-Za-z]?(?:\s*-\s*\d+[A-Za-z]?)?\s+", "", str(value), count=1)
    norm = normalize_name(street)
    # A street-only value such as '5 AVENUE' has no house number to remove.
    return normalize_name(value) if norm in _STREET_TYPES else norm


# --------------------------------------------------------------------------- #
# Limited-access classifier (shared: network edges, crashes, diagnostics)
# --------------------------------------------------------------------------- #
# (canonical corridor, kind, regex on the *normalized* name). Order matters only for
# which corridor label wins when a name mentions two roads (first match wins).
# Kinds: expressway, parkway, bridge, tunnel.
LIMITED_ACCESS_ROADS: list[tuple[str, str, str]] = [
    # --- bridges (named water crossings) ---
    ("VERRAZZANO NARROWS BRIDGE", "bridge", r"\bVERRAZ+ANO\b"),
    ("BROOKLYN BRIDGE", "bridge", r"\bBROOKLYN BRIDGE\b"),
    ("MANHATTAN BRIDGE", "bridge", r"\bMANHATTAN BRIDGE\b"),
    ("WILLIAMSBURG BRIDGE", "bridge", r"\bWILLIAMSBURG BRIDGE\b"),
    ("QUEENSBORO BRIDGE", "bridge", r"\bQUEENSBORO BRIDGE\b|\bED KOCH\b|\b59 ST BRIDGE\b"),
    ("RFK TRIBOROUGH BRIDGE", "bridge", r"\bTRIBORO(UGH)? BRIDGE\b|\bRFK BRIDGE\b|\bROBERT F KENNEDY BRIDGE\b"),
    ("BRONX WHITESTONE BRIDGE", "bridge", r"\bWHITESTONE BRIDGE\b"),
    ("THROGS NECK BRIDGE", "bridge", r"\bTHROGS? NECK BRIDGE\b"),
    ("GEORGE WASHINGTON BRIDGE", "bridge", r"\bGEORGE WASHINGTON BRIDGE\b|\bGWB\b"),
    ("ALEXANDER HAMILTON BRIDGE", "bridge", r"\bALEXANDER HAMILTON BRIDGE\b"),
    ("KOSCIUSZKO BRIDGE", "bridge", r"\bKOSCIUSZKO BRIDGE\b"),
    ("GOETHALS BRIDGE", "bridge", r"\bGOETHALS BRIDGE\b"),
    ("BAYONNE BRIDGE", "bridge", r"\bBAYONNE BRIDGE\b"),
    ("OUTERBRIDGE CROSSING", "bridge", r"\bOUTERBRIDGE\b"),
    ("MARINE PKWY BRIDGE", "bridge", r"\bMARINE PKWY\b.*\bBRIDGE\b|\bGIL HODGES\b"),
    ("CROSS BAY BRIDGE", "bridge", r"\bCROSS BAY\b.*\bBRIDGE\b"),
    ("HENRY HUDSON BRIDGE", "bridge", r"\bHENRY HUDSON BRIDGE\b"),
    ("WILLIS AVE BRIDGE", "bridge", r"\bWILLIS AVE BRIDGE\b"),
    ("3 AVE BRIDGE", "bridge", r"\b3 AVE BRIDGE\b"),
    ("MADISON AVE BRIDGE", "bridge", r"\bMADISON AVE BRIDGE\b"),
    ("MACOMBS DAM BRIDGE", "bridge", r"\bMACOMBS DAM BRIDGE\b"),
    ("145 ST BRIDGE", "bridge", r"\b145 ST BRIDGE\b"),
    ("WASHINGTON BRIDGE", "bridge", r"(?<!GEORGE )\bWASHINGTON BRIDGE\b"),
    ("UNIVERSITY HEIGHTS BRIDGE", "bridge", r"\bUNIVERSITY HEIGHTS BRIDGE\b"),
    ("BROADWAY BRIDGE", "bridge", r"^BROADWAY BRIDGE\b"),
    ("PULASKI BRIDGE", "bridge", r"\bPULASKI BRIDGE\b"),
    ("ROOSEVELT ISLAND BRIDGE", "bridge", r"\bROOSEVELT ISLAND BRIDGE\b"),
    # --- tunnels ---
    ("HUGH L CAREY TUNNEL", "tunnel", r"\bBROOKLYN BATTERY TUNNEL\b|\bHUGH L CAREY\b|\bBATTERY TUNNEL\b"),
    ("QUEENS MIDTOWN TUNNEL", "tunnel", r"\bQUEENS MIDTOWN TUNNEL\b"),
    ("HOLLAND TUNNEL", "tunnel", r"\bHOLLAND TUNNEL\b"),
    ("LINCOLN TUNNEL", "tunnel", r"\bLINCOLN TUNNEL\b"),
    # --- expressways ---
    ("JFK EXPY", "expressway", r"\bJFK EXPY\b|\bJOHN F KENNEDY EXPY\b"),
    ("DR MARTIN LUTHER KING JR EXPY", "expressway", r"\bMARTIN LUTHER KING JR (EXPY|HWY)\b"),
    ("TRANS MANHATTAN EXPY", "expressway", r"\bTRANS MANHATTAN EXPY\b"),
    ("HUTCHINSON RIVER EXPY", "expressway", r"\bHUTCHINSON RIVER EXPY\b"),
    ("GOWANUS EXPY", "expressway", r"\bGOWANUS\b(?! CANAL)"),
    ("BROOKLYN QUEENS EXPY", "expressway", r"\bBQE\b|\bBROOKLYN QUEENS EXPY\b|\bBROOKLYN QUEENS\b$"),
    ("LONG ISLAND EXPY", "expressway", r"\bLIE\b|\bL I E\b|\bLONG ISLAND EXPY\b|\bQUEENS MIDTOWN EXPY\b"),
    ("VAN WYCK EXPY", "expressway", r"\bVAN ?WYCK\b"),
    ("MAJOR DEEGAN EXPY", "expressway", r"\bDEEGAN\b"),
    ("CROSS BRONX EXPY", "expressway", r"\bCROSS BRONX\b"),
    ("BRUCKNER EXPY", "expressway", r"\bBRUCKNER EXPY\b"),
    ("STATEN ISLAND EXPY", "expressway", r"\bSTATEN ISLAND EXPY\b|\bSIE\b"),
    ("PROSPECT EXPY", "expressway", r"\bPROSPECT EXPY\b"),
    ("CLEARVIEW EXPY", "expressway", r"\bCLEARVIEW EXPY\b"),
    ("WHITESTONE EXPY", "expressway", r"\bWHITESTONE EXPY\b"),
    ("THROGS NECK EXPY", "expressway", r"\bTHROGS? NECK EXPY\b"),
    ("NASSAU EXPY", "expressway", r"\bNASSAU EXPY\b"),
    ("SHERIDAN EXPY", "expressway", r"\bSHERIDAN EXPY\b"),
    ("WEST SHORE EXPY", "expressway", r"\bW SHORE EXPY\b"),
    ("NEW ENGLAND THRUWAY", "expressway", r"\bNEW ENGLAND THWY\b"),
    ("FDR DR", "expressway", r"\bFDR\b|\bF D R\b|\bFRANKLIN D ROOSEVELT\b|\bE RIVER DR\b"),
    ("HARLEM RIVER DR", "expressway", r"\bHARLEM RIVER DR(IVEWAY)?\b"),
    ("INTERSTATE (UNNAMED)", "expressway", r"\bI ?(78|87|95|278|295|478|495|678|695|895)\b|\bINTERSTATE\b"),
    # --- limited-access parkways ---
    ("BELT PKWY", "parkway", r"\bBELT PKWY\b|\bBELT\b$"),
    ("GRAND CENTRAL PKWY", "parkway", r"\bGRAND CENTRAL PKWY\b|\bGCP\b"),
    ("CROSS ISLAND PKWY", "parkway", r"\bCROSS ISLAND PKWY\b|\bCIP\b"),
    ("JACKIE ROBINSON PKWY", "parkway", r"\bJACKIE ROBI?N?SON PKWY\b|\bINTERBORO PKWY\b"),
    ("HENRY HUDSON PKWY", "parkway", r"\bHENRY HUDSON PKWY\b"),
    ("HUTCHINSON RIVER PKWY", "parkway", r"\bHUTCHINSON RIVER PKWY\b|\bHUTCH\b"),
    ("BRONX RIVER PKWY", "parkway", r"\bBRONX RIVER PKWY\b"),
    ("LAURELTON PKWY", "parkway", r"\bLAURELTON PKWY\b"),
    ("SOUTHERN STATE PKWY", "parkway", r"\bSOUTHERN STATE PKWY\b"),
    ("KOREAN WAR VETERANS PKWY", "parkway", r"\bKOREAN WAR\b|\bRICHMOND PKWY\b"),
]
_LA_COMPILED = [(name, kind, re.compile(rx)) for name, kind, rx in LIMITED_ACCESS_ROADS]

# Surface overrides: service roads and the named service roads of limited-access roads.
_SURFACE_OVERRIDE = re.compile(
    r"\bSERVICE\b|\bSVC\b|\bSERVICEROAD\b|\bS R\b|\bSR\b|\bSV RD\b"
    r"|\b(?:HUTCHINSON RIVER|HENRY HUDSON) PKWY (E|W)\b"
    r"|\bBRIDGE (ST|PLZ|PARK|BLVD)\b|\bBRIDGE PL\b"
)


def is_surface_override(value) -> bool:
    """Explicit service-road/approach names that must not inherit a highway alias."""
    norm = normalize_name(value)
    return bool(norm and _SURFACE_OVERRIDE.search(norm))


def classify_limited_access(value, normalized: bool = False) -> tuple[str, str] | None:
    """(corridor, kind) if a street name is a limited-access road, else None.

    Explicit list of NYC expressways, limited-access parkways and named bridges and
    tunnels (and their common NYPD spellings), matched on :func:`normalize_name`
    output. No bare keyword matching: "Eastern Pkwy", "Ocean Pkwy", "Bridge St",
    "Kings Hwy" and "Horace Harding Expy" (the LIE service road) are surface streets,
    and any name with "SERVICE RD" is a surface street.
    """
    norm = value if normalized else normalize_name(value)
    if not isinstance(norm, str) or not norm:
        return None
    if _SURFACE_OVERRIDE.search(norm):
        return None
    for name, kind, rx in _LA_COMPILED:
        if rx.search(norm):
            return name, kind
    return None


def is_limited_access_name(value) -> bool:
    return classify_limited_access(value) is not None


def limited_access_corridor(value) -> str | None:
    hit = classify_limited_access(value)
    return hit[0] if hit else None


# --------------------------------------------------------------------------- #
# Location type
# --------------------------------------------------------------------------- #
LOCATION_TYPES = ["limited_access", "intersection", "address"]


def location_type(on_street, cross_street) -> str:
    """'limited_access' if the on-street name is a limited-access road, else
    'intersection' if both on and cross street are present, else 'address'.

    Only the on-street name decides limited-access: a surface crash whose *cross*
    street is a highway (e.g. at a ramp terminal) is an intersection crash.
    """
    if is_limited_access_name(on_street):
        return "limited_access"
    if normalize_name(on_street) and normalize_name(cross_street):
        return "intersection"
    return "address"


def add_location_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Add normalized names, the limited-access corridor and ``location_type``."""
    out = df.copy()
    cache: dict = {}

    def norm(v):
        if _is_missing(v):
            return None
        if v not in cache:
            cache[v] = normalize_name(v)
        return cache[v]

    out["on_norm"] = out["on_street_name"].map(norm)
    out["cross_norm"] = out["cross_street_name"].map(norm)
    out["off_street_norm"] = out["off_street_name"].map(street_from_address)
    corridor_cache: dict = {}

    def corridor(n):
        if not isinstance(n, str):
            return None
        if n not in corridor_cache:
            hit = classify_limited_access(n, normalized=True)
            corridor_cache[n] = hit
        return corridor_cache[n]

    hits = out["on_norm"].map(corridor)
    out["la_corridor"] = hits.map(lambda h: h[0] if h else None)
    out["la_kind"] = hits.map(lambda h: h[1] if h else None)
    out["location_type"] = np.select(
        [out["la_corridor"].notna(), out["on_norm"].notna() & out["cross_norm"].notna()],
        ["limited_access", "intersection"],
        default="address",
    )
    # Street name used for segment name matching: on-street, else the address's street.
    out["match_street"] = out["on_norm"].where(out["on_norm"].notna(), out["off_street_norm"])
    return out


# --------------------------------------------------------------------------- #
# Snapping
# --------------------------------------------------------------------------- #
INTERSECTION_RADIUS_M = 25  # R, chosen from the data in Phase 2a (see PROJECT_GUIDE.md / snapping report)
SEGMENT_NAME_RADIUS_M = 50
SEGMENT_NEAREST_RADIUS_M = 25
OUTCOMES = ["node", "segment_name_match", "segment_nearest", "unsnapped", "limited_access"]


def _name_sets(series: pd.Series) -> pd.Series:
    """'A|B' strings -> frozensets (empty set for missing)."""
    return series.map(lambda s: frozenset(s.split("|")) if isinstance(s, str) and s else frozenset())


def nearest_node_distance(points: gpd.GeoSeries, nodes: gpd.GeoDataFrame) -> np.ndarray:
    """Distance (m) from each point to the nearest node (for choosing R)."""
    idx = nodes.sindex.nearest(points, return_all=False, return_distance=True)
    (pairs, dist) = idx
    out = np.full(len(points), np.nan)
    out[pairs[0]] = dist
    return out


def snap_intersections(crashes: gpd.GeoDataFrame, nodes: gpd.GeoDataFrame, radius: float) -> pd.DataFrame:
    """Assign intersection crashes to the best node within ``radius`` metres.

    Candidates are nodes within ``radius``; the best has the most name matches with the
    crash's on/cross street (0, 1 or 2), then the shortest distance. Crashes without a
    candidate get NA (they fall back to segment snapping).
    Returns columns node_id, distance_m, name_matches (indexed like ``crashes``).
    """
    res = pd.DataFrame({"node_id": pd.array([pd.NA] * len(crashes), dtype="Int64"),
                        "distance_m": np.nan, "name_matches": pd.array([pd.NA] * len(crashes), dtype="Int64")},
                       index=crashes.index)
    if len(crashes) == 0 or len(nodes) == 0:
        return res
    ci, ni = nodes.sindex.query(crashes.geometry, predicate="dwithin", distance=radius)
    if len(ci) == 0:
        return res
    cg = crashes.geometry.values[ci]
    ng = nodes.geometry.values[ni]
    dist = np.asarray(cg.distance(ng))
    node_sets = _name_sets(nodes["street_names_norm"]).to_numpy()[ni]
    on = crashes["on_norm"].to_numpy()[ci]
    cross = crashes["cross_norm"].to_numpy()[ci]
    matches = np.array([(o in s) + (c in s) for o, c, s in zip(on, cross, node_sets)], dtype=int)
    cand = pd.DataFrame({"ci": ci, "node_id": nodes["node_id"].to_numpy()[ni], "dist": dist, "m": matches})
    best = cand.sort_values(["ci", "m", "dist", "node_id"], ascending=[True, False, True, True]).drop_duplicates("ci")
    idx = crashes.index[best["ci"].to_numpy()]
    res.loc[idx, "node_id"] = best["node_id"].to_numpy()
    res.loc[idx, "distance_m"] = best["dist"].to_numpy()
    res.loc[idx, "name_matches"] = best["m"].to_numpy()
    return res


def snap_to_segments(
    crashes: gpd.GeoDataFrame,
    segments: gpd.GeoDataFrame,
    name_radius: float = SEGMENT_NAME_RADIUS_M,
    nearest_radius: float = SEGMENT_NEAREST_RADIUS_M,
) -> pd.DataFrame:
    """Assign crashes to a (non-limited-access) segment.

    1. Name match: the nearest segment within ``name_radius`` whose normalized names
       contain one of the crash's street names (``match_street``; for intersection
       crashes that fell back, also the cross street) -> "segment_name_match".
    2. Otherwise the nearest segment within ``nearest_radius`` -> "segment_nearest".
    3. Otherwise "unsnapped".
    Returns columns segment_id, distance_m, outcome (indexed like ``crashes``).
    """
    segs = segments[~segments["is_limited_access"].astype(bool)].reset_index(drop=True)
    res = pd.DataFrame({"segment_id": pd.array([pd.NA] * len(crashes), dtype="Int64"),
                        "distance_m": np.nan, "outcome": "unsnapped"}, index=crashes.index)
    if len(crashes) == 0 or len(segs) == 0:
        return res
    ci, si = segs.sindex.query(crashes.geometry, predicate="dwithin", distance=name_radius)
    if len(ci) == 0:
        return res
    dist = np.asarray(crashes.geometry.values[ci].distance(segs.geometry.values[si]))
    seg_sets = _name_sets(segs["name_norm"]).to_numpy()[si]
    street = crashes["match_street"].to_numpy()[ci]
    alt = crashes["cross_norm"].to_numpy()[ci] if "cross_norm" in crashes else np.full(len(ci), None)
    use_alt = crashes["fallback_from_intersection"].to_numpy()[ci] if "fallback_from_intersection" in crashes \
        else np.zeros(len(ci), dtype=bool)
    match = np.array([(st in s) or (ua and (a in s)) for st, a, ua, s in zip(street, alt, use_alt, seg_sets)])
    cand = pd.DataFrame({"ci": ci, "segment_id": segs["segment_id"].to_numpy()[si], "dist": dist, "match": match})
    named = cand[cand["match"]].sort_values(["ci", "dist", "segment_id"]).drop_duplicates("ci")
    near = cand[(cand["dist"] <= nearest_radius) & ~cand["ci"].isin(named["ci"])].sort_values(["ci", "dist", "segment_id"])
    near = near.drop_duplicates("ci")
    for part, outcome in [(named, "segment_name_match"), (near, "segment_nearest")]:
        idx = crashes.index[part["ci"].to_numpy()]
        res.loc[idx, "segment_id"] = part["segment_id"].to_numpy()
        res.loc[idx, "distance_m"] = part["dist"].to_numpy()
        res.loc[idx, "outcome"] = outcome
    return res


def assign_crashes(
    crashes: gpd.GeoDataFrame,
    nodes: gpd.GeoDataFrame,
    segments: gpd.GeoDataFrame,
    radius: float = INTERSECTION_RADIUS_M,
) -> gpd.GeoDataFrame:
    """Assign every crash to exactly one of: node, segment, limited_access, unsnapped.

    ``crashes`` must carry the columns from :func:`add_location_columns`. Nodes whose
    incident segments are all limited-access are not candidates.
    Adds: element_type, element_id, outcome, distance_m, name_match,
    fallback_from_intersection, snap_x, snap_y.
    """
    out = crashes.copy()
    out["element_type"] = "unsnapped"
    out["element_id"] = pd.array([pd.NA] * len(out), dtype="Int64")
    out["outcome"] = "unsnapped"
    out["distance_m"] = np.nan
    out["name_match"] = False
    out["fallback_from_intersection"] = False

    la = out["location_type"].eq("limited_access")
    out.loc[la, ["element_type", "outcome"]] = "limited_access"

    cand_nodes = nodes[~nodes["all_limited_access"].astype(bool)].reset_index(drop=True)
    inter = out["location_type"].eq("intersection")
    r = snap_intersections(out[inter], cand_nodes, radius)
    hit = r["node_id"].notna()
    hit_idx = r.index[hit]
    out.loc[hit_idx, "element_type"] = "node"
    out.loc[hit_idx, "element_id"] = r.loc[hit, "node_id"]
    out.loc[hit_idx, "outcome"] = "node"
    out.loc[hit_idx, "distance_m"] = r.loc[hit, "distance_m"]
    out.loc[hit_idx, "name_match"] = (r.loc[hit, "name_matches"] > 0).to_numpy()
    out.loc[r.index[~hit], "fallback_from_intersection"] = True

    to_seg = out["location_type"].eq("address") | out["fallback_from_intersection"]
    s = snap_to_segments(out[to_seg], segments)
    got = s["outcome"].ne("unsnapped")
    out.loc[s.index[got], "element_type"] = "segment"
    out.loc[s.index[got], "element_id"] = s.loc[got, "segment_id"]
    out.loc[s.index, "outcome"] = s["outcome"]
    out.loc[s.index[got], "distance_m"] = s.loc[got, "distance_m"]
    out.loc[s.index, "name_match"] = s["outcome"].eq("segment_name_match").to_numpy()

    # Point on the assigned element, for drawing crash -> element lines.
    out["snap_x"] = np.nan
    out["snap_y"] = np.nan
    on_node = out["element_type"].eq("node")
    if on_node.any():
        npos = cand_nodes.set_index("node_id").geometry
        pts = npos.loc[out.loc[on_node, "element_id"].astype("int64").to_numpy()]
        out.loc[on_node, "snap_x"] = pts.x.to_numpy()
        out.loc[on_node, "snap_y"] = pts.y.to_numpy()
    on_seg = out["element_type"].eq("segment")
    if on_seg.any():
        lines = segments.set_index("segment_id").geometry.loc[out.loc[on_seg, "element_id"].astype("int64").to_numpy()]
        proj = lines.values.interpolate(lines.values.project(out.loc[on_seg].geometry.values))
        out.loc[on_seg, "snap_x"] = proj.x
        out.loc[on_seg, "snap_y"] = proj.y
    return out


def outcome_table(snapped: pd.DataFrame) -> pd.DataFrame:
    """Counts and % by location_type x outcome."""
    t = pd.crosstab(snapped["location_type"], snapped["outcome"], margins=True, margins_name="total")
    t = t.reindex(columns=[c for c in OUTCOMES if c in t.columns] + ["total"])
    pct = t.div(t["total"], axis=0).mul(100).round(1)
    return t, pct


def year_group(year) -> pd.Series:
    return np.where(pd.Series(year).astype(float) >= 2025, "2025", "2021-2024")


# --------------------------------------------------------------------------- #
# Inputs / limited-access outputs
# --------------------------------------------------------------------------- #
CRASHES_PATH = config.PROCESSED_DIR / "crashes_2021_2025.parquet"
LA_PATH = config.PROCESSED_DIR / "crashes_limited_access.parquet"
LA_NOCOORDS_PATH = config.PROCESSED_DIR / "crashes_limited_access_nocoords.parquet"
SNAPPED_PATH = config.PROCESSED_DIR / "crashes_snapped.parquet"

KEEP_COLS = [
    "collision_id", "crash_date", "crash_time", "year", "month", "day_of_week", "hour", "time_unknown",
    "borough", "zip_code", "on_street_name", "cross_street_name", "off_street_name",
    "on_norm", "cross_norm", "off_street_norm", "match_street", "location_type", "la_corridor", "la_kind",
    "severity", "walk", "walk_injury", "walk_fatal", "bike", "bike_injury", "bike_fatal", "bike_vehicle_any",
    "drive_all", "drive_injury", "fatal", "ped_injured", "ped_killed", "cyc_injured", "cyc_killed",
    "mot_injured", "mot_killed", "persons_injured", "persons_killed", "micromobility_involved",
    "latitude", "longitude",
]


def prepare_crashes(path=CRASHES_PATH) -> gpd.GeoDataFrame:
    """Read the cleaned crashes (read-only) and add mode flags and location columns."""
    from . import modes

    gdf = gpd.read_parquet(path)
    gdf = modes.add_mode_columns(gdf)
    gdf = add_location_columns(gdf)
    return gpd.GeoDataFrame(gdf, geometry="geometry", crs=gdf.crs)


def limited_access_without_coords(raw: pd.DataFrame) -> pd.DataFrame:
    """Raw rows dropped for missing/zero coordinates whose on-street is limited-access."""
    from . import clean, diagnostics, modes

    audit = diagnostics.build_audit_table(raw)
    dropped = audit[audit["dropped"]].copy()
    dropped = modes.add_mode_columns(dropped)
    dropped = add_location_columns(dropped)
    out = dropped[dropped["location_type"].eq("limited_access")].copy()
    out["coord_status"] = dropped.loc[out.index, "coord_status"]
    return out


def split_limited_access(crashes: gpd.GeoDataFrame, raw: pd.DataFrame) -> tuple[gpd.GeoDataFrame, pd.DataFrame]:
    """Prepare both Phase 2b inputs without writing files."""
    la = crashes[crashes["location_type"].eq("limited_access")]
    la = la[[c for c in KEEP_COLS if c in la.columns] + ["geometry"]]
    nc = limited_access_without_coords(raw)
    nc = nc[[c for c in KEEP_COLS if c in nc.columns] + ["coord_status"]].reset_index(drop=True)
    nc["crash_date"] = pd.to_datetime(nc["crash_date"]).dt.normalize()
    return la, nc


def write_limited_access(crashes: gpd.GeoDataFrame, raw: pd.DataFrame) -> tuple[gpd.GeoDataFrame, pd.DataFrame]:
    """Save limited-access crashes with coordinates and without coordinates."""
    la, nc = split_limited_access(crashes, raw)
    LA_PATH.parent.mkdir(parents=True, exist_ok=True)
    la.to_parquet(LA_PATH, index=False)
    nc.to_parquet(LA_NOCOORDS_PATH, index=False)
    return la, nc


def la_name_review(crashes: pd.DataFrame, n: int = 50) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(top-n on_street_name values classified limited-access,
        top-n 'parkway'/'bridge' names classified surface) for human review."""
    vc = crashes["on_street_name"].dropna().value_counts().rename_axis("on_street_name").reset_index(name="crashes")
    vc["norm"] = vc["on_street_name"].map(normalize_name)
    hit = vc["norm"].map(lambda x: classify_limited_access(x, normalized=True))
    vc["corridor"] = hit.map(lambda h: h[0] if h else None)
    la = vc[vc["corridor"].notna()].head(n)[["on_street_name", "crashes", "corridor"]]
    surf = vc[vc["corridor"].isna() & vc["norm"].fillna("").str.contains(r"\bPKWY\b|\bBRIDGE\b")]
    return la.reset_index(drop=True), surf.head(n)[["on_street_name", "crashes", "norm"]].reset_index(drop=True)
