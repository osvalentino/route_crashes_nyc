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

from . import config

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
    percentile: Optional[float]     # None until Phase 4 (reference-route percentile, 0-100)
    percentile_bin: Optional[str]   # None until Phase 4 (length bin label)
    data_notes: list[str]           # plain-language caveats for display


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
