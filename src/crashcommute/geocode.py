"""NYC GeoSearch geocoding (Phase 5).

Endpoints (Pelias-based, no API key; docs: https://labs-geosearch-docs.netlify.app/docs):
  search:        https://geosearch.planninglabs.nyc/v2/search?text=...&size=N
  autocomplete:  https://geosearch.planninglabs.nyc/v2/autocomplete?text=...
  reverse:       https://geosearch.planninglabs.nyc/v2/reverse?point.lat=...&point.lon=...&size=1
                 (confirmed live Nov 18; ``properties.distance`` is in km)

Responses are GeoJSON FeatureCollections; ``properties.label`` / ``confidence`` /
``borough`` and ``geometry.coordinates`` = [lon, lat] (EPSG:4326).
Results are cached in memory and on disk (``data/raw/geosearch_cache/``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path

import requests

from . import config

log = logging.getLogger(__name__)

BASE_URL = "https://geosearch.planninglabs.nyc/v2"
CACHE_DIR = config.RAW_DIR / "geosearch_cache"
TIMEOUT_S = 15
USER_AGENT = "crashcommute/0.1 (MUSA 5500 student project)"


class GeocodeError(Exception):
    """Geocoding failure with a code the app can map to a message."""

    def __init__(self, code: str, message: str, detail: str | None = None):
        super().__init__(message)
        self.code = code            # no_geocode_match | outside_nyc | geocoder_unavailable | invalid_input
        self.message = message
        self.detail = detail


@dataclass
class GeocodeResult:
    label: str
    lon: float
    lat: float
    confidence: float | None
    borough: str | None
    source: str  # "geosearch" | "coordinates"


def in_nyc(lon: float, lat: float) -> bool:
    """Coarse NYC check using the project bounding box (same box as the crash filter)."""
    b = config.NYC_BBOX
    return b["lon_min"] <= lon <= b["lon_max"] and b["lat_min"] <= lat <= b["lat_max"]


def _is_lonlat(value) -> bool:
    return (isinstance(value, (tuple, list)) and len(value) == 2
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value))


def _cache_path(kind: str, text: str, size: int) -> Path:
    key = hashlib.sha256(f"{kind}|{size}|{text.strip().lower()}".encode()).hexdigest()[:24]
    return CACHE_DIR / kind / f"{key}.json"


_memory: dict[Path, dict] = {}
REVERSE_MAX_KM = 0.25   # a reverse match farther than this is not used as a label


def _get(kind: str, text: str, size: int, session=None, params: dict | None = None) -> dict:
    """GET a GeoSearch endpoint with memory + disk cache and simple retries."""
    path = _cache_path(kind, text, size)
    if path in _memory:
        return _memory[path]
    if path.exists():
        data = json.loads(path.read_text())
        _memory[path] = data
        return data
    sess = session or requests
    last_exc = None
    for attempt in range(3):
        try:
            resp = sess.get(f"{BASE_URL}/{kind}", params=params or {"text": text, "size": size},
                            headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT_S)
            if resp.status_code >= 500 or resp.status_code == 429:
                raise requests.HTTPError(f"HTTP {resp.status_code}", response=resp)
            resp.raise_for_status()
            data = resp.json()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data))
            _memory[path] = data
            return data
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError, ValueError) as exc:
            last_exc = exc
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status is not None and 400 <= status < 500 and status != 429:
                break
            time.sleep(1.5 * (2 ** attempt))
    raise GeocodeError("geocoder_unavailable", "The address search service is not responding. Please try again.",
                       detail=f"{type(last_exc).__name__}: {last_exc}")


def _feature_to_result(f: dict) -> GeocodeResult:
    lon, lat = f["geometry"]["coordinates"][:2]
    p = f.get("properties", {})
    return GeocodeResult(label=p.get("label") or p.get("name") or "", lon=float(lon), lat=float(lat),
                         confidence=p.get("confidence"), borough=p.get("borough"), source="geosearch")


_STREET_WORD = (r"(street|st|avenue|ave|av|boulevard|blvd|road|rd|place|pl|drive|dr|parkway|pkwy|lane|ln|"
                r"court|ct|terrace|ter|way|broadway|square|sq|highway|hwy|expressway|expy|bowery|concourse)")
_INTERSECTION = re.compile(rf"\b{_STREET_WORD}\b.*(\s(&|and|at)\s|/|&).*\b{_STREET_WORD}\b", re.IGNORECASE)


def looks_like_intersection(text: str) -> bool:
    """True for "X Street & Y Avenue" style queries, which GeoSearch cannot resolve.

    GeoSearch has no intersection lookup: such queries return nothing or, worse, an
    unrelated venue with normal confidence (e.g. "Chambers St & West St" -> a park on
    W 87th St). They are rejected with a clear message instead.
    """
    return bool(_INTERSECTION.search(text or ""))


def dropped_pin_label(lon: float, lat: float) -> str:
    return f"Dropped pin ({lat:.5f}, {lon:.5f})"


def reverse_geocode(lon: float, lat: float, session=None) -> GeocodeResult:
    """Nearest GeoSearch address/place for a clicked point (cached).

    Never raises for lookup problems: if the service fails or the nearest match is more than
    250 m away, the point is labelled "Dropped pin (lat, lon)" and ``source`` is "coordinates".
    """
    lon, lat = float(lon), float(lat)
    pin = GeocodeResult(label=dropped_pin_label(lon, lat), lon=lon, lat=lat, confidence=None, borough=None,
                        source="coordinates")
    key = f"{lat:.5f},{lon:.5f}"
    try:
        data = _get("reverse", key, 1, session,
                    params={"point.lat": round(lat, 5), "point.lon": round(lon, 5), "size": 1})
    except GeocodeError:
        return pin
    feats = data.get("features") or []
    if not feats:
        return pin
    props = feats[0].get("properties", {})
    dist = props.get("distance")
    if dist is None or float(dist) > REVERSE_MAX_KM:
        return pin
    return GeocodeResult(label=props.get("label") or pin.label, lon=lon, lat=lat, confidence=props.get("confidence"),
                         borough=props.get("borough"), source="coordinates")


def geocode(query, session=None) -> GeocodeResult:
    """Best GeoSearch match for ``query`` (text), or a (lon, lat) tuple passed through.

    Raises :class:`GeocodeError` with code ``invalid_input``, ``no_geocode_match``,
    ``outside_nyc`` or ``geocoder_unavailable``.
    """
    if _is_lonlat(query):
        lon, lat = float(query[0]), float(query[1])
        if not in_nyc(lon, lat):
            raise GeocodeError("outside_nyc", "That point is outside New York City. Pick a place in the five boroughs.",
                               detail=f"lon={lon}, lat={lat}")
        return reverse_geocode(lon, lat, session=session)  # label from GeoSearch, else "Dropped pin"
    if not isinstance(query, str) or not query.strip():
        raise GeocodeError("invalid_input", "Enter an address or place name.")
    if looks_like_intersection(query):
        raise GeocodeError("no_geocode_match", "Street intersections can't be looked up. Enter an address "
                           "(for example 350 5th Ave) or a place name.", detail=f"intersection query: {query!r}")
    data = _get("search", query, 1, session)
    feats = data.get("features") or []
    if not feats:
        raise GeocodeError("no_geocode_match", f'No NYC address or place matched "{query}".')
    res = _feature_to_result(feats[0])
    if not in_nyc(res.lon, res.lat):
        raise GeocodeError("outside_nyc", f'"{res.label}" is outside New York City.',
                           detail=f"lon={res.lon}, lat={res.lat}")
    return res


def autocomplete(text: str, size: int = 5, session=None) -> list[GeocodeResult]:
    """Suggestions for a search box (empty list for blank or very short input)."""
    if not isinstance(text, str) or len(text.strip()) < 3:
        return []
    data = _get("autocomplete", text, size, session)
    out = [_feature_to_result(f) for f in (data.get("features") or [])[:size]]
    return [r for r in out if in_nyc(r.lon, r.lat)]
