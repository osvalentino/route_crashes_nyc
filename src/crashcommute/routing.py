"""OpenRouteService directions client (Phase 5; reused by Phase 4 reference routes).

* POST https://api.heigit.org/openrouteservice/v2/directions/{profile}/geojson
  (HeiGIT retired api.openrouteservice.org on 2026-11-24; it now answers HTTP 410.)
* Profiles: foot-walking (walk), cycling-regular (bike), driving-car (drive).
* The key (``ORS_API_KEY`` from ``.env`` / environment) is sent ONLY in the
  ``Authorization`` header, never in the URL, and never appears in errors or logs.
* Every response is cached under ``data/raw/ors_cache/<profile>/`` keyed by profile,
  coordinates rounded to 5 decimals (~1 m) and the alternatives setting; a cached route
  is never re-requested.
* Requests are throttled to the free plan's directions limit (40/minute) and transient
  errors (429 rate limit, 5xx, network) are retried with exponential backoff.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import requests

from . import config

log = logging.getLogger(__name__)

BASE_URL = "https://api.heigit.org/openrouteservice/v2/directions"
PROFILES = {"walk": "foot-walking", "bike": "cycling-regular", "drive": "driving-car"}
CACHE_DIR = config.RAW_DIR / "ors_cache"
REQUESTS_PER_MINUTE = 40          # ORS free plan, directions endpoint
MAX_RETRIES = 4
TIMEOUT_S = 60
# Up to 2 alternatives = 3 routes in total. ORS defaults: share 0.6, weight 1.4.
ALTERNATIVES = {"target_count": 3, "share_factor": 0.6, "weight_factor": 1.4}
# ORS error codes (response body "error.code") that mean "no route between these points".
UNROUTABLE_CODES = {2004, 2009, 2010}  # distance limit exceeded / route not found / point not found


class RoutingError(Exception):
    """Routing failure with a code the app can map to a message (no secrets inside)."""

    def __init__(self, code: str, message: str, detail: str | None = None):
        super().__init__(message)
        self.code = code   # unroutable | ors_quota_exhausted | ors_unavailable | missing_api_key | invalid_input
        self.message = message
        self.detail = detail


@dataclass
class Route:
    route_index: int
    profile: str
    geometry: dict          # GeoJSON LineString, EPSG:4326
    distance_km: float
    duration_min: float | None
    from_cache: bool
    waytypes: list | None = None  # original geometry index intervals


class _Throttle:
    def __init__(self, per_minute: int):
        self.interval = 60.0 / per_minute
        self.last = 0.0
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            delay = self.last + self.interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self.last = time.monotonic()


_throttle = _Throttle(REQUESTS_PER_MINUTE)
request_count = 0  # live (non-cached) requests made by this process
# Last X-Ratelimit-* values ORS returned: {"limit": int, "remaining": int, "reset": epoch seconds}.
# The key used in Phase 4 has a DAILY directions limit of 200 (not the 2,000 documented for
# the standard plan); callers that spend many requests should watch quota["remaining"].
quota: dict = {}


def _record_quota(resp) -> None:
    headers = getattr(resp, "headers", None) or {}
    out = {}
    for k in ("limit", "remaining", "reset"):
        v = headers.get(f"x-ratelimit-{k}") or headers.get(f"X-Ratelimit-{k.title()}")
        if v is not None:
            try:
                out[k] = int(float(v))
            except ValueError:
                pass
    if out:
        quota.update(out)


def save_quota(cache_dir: Path | None = None) -> None:
    """Persist the last ORS quota headers to ``<cache_dir>/quota.json`` (no secrets)."""
    if not quota:
        return
    cache_dir = CACHE_DIR if cache_dir is None else cache_dir
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / "quota.json").write_text(json.dumps(quota | {"recorded_at": int(time.time())}))


def saved_quota(cache_dir: Path | None = None, now: float | None = None) -> dict:
    """Last persisted quota, or {} if none was saved or its daily window has reset."""
    cache_dir = CACHE_DIR if cache_dir is None else cache_dir
    path = cache_dir / "quota.json"
    if not path.exists():
        return {}
    try:
        q = json.loads(path.read_text())
    except ValueError:
        return {}
    now = time.time() if now is None else now
    if q.get("reset") is not None and now >= q["reset"]:
        return {}
    return q


def cache_key(profile: str, origin: tuple[float, float], dest: tuple[float, float], alternatives: bool) -> str:
    o = f"{origin[0]:.5f},{origin[1]:.5f}"
    d = f"{dest[0]:.5f},{dest[1]:.5f}"
    return f"{profile}|{o}|{d}|alt={int(bool(alternatives))}|extras=waytype-v1"


def cache_path(key: str, cache_dir: Path | None = None) -> Path:
    cache_dir = CACHE_DIR if cache_dir is None else cache_dir
    profile = key.split("|", 1)[0]
    return cache_dir / profile / (hashlib.sha256(key.encode()).hexdigest()[:24] + ".json")


def _parse(data: dict, profile: str, from_cache: bool) -> list[Route]:
    routes = []
    for i, f in enumerate(data.get("features") or []):
        summ = (f.get("properties") or {}).get("summary") or {}
        routes.append(Route(route_index=i, profile=profile, geometry=f["geometry"],
                            distance_km=float(summ.get("distance", 0.0)) / 1000,
                            duration_min=(float(summ["duration"]) / 60) if "duration" in summ else None,
                            from_cache=from_cache,
                            waytypes=(f.get("properties", {}).get("extras", {}).get("waytype", {}).get("values"))))
    return routes


def _ors_error(resp) -> tuple[int | None, str]:
    try:
        body = resp.json()
    except ValueError:
        return None, resp.text[:300]
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        return err.get("code"), str(err.get("message", ""))[:300]
    return None, str(err or body)[:300]


def get_routes(origin_lonlat, dest_lonlat, mode: str, alternatives: bool = True, *,
               api_key: str | None = None, session=None, cache_dir: Path | None = None) -> list[Route]:
    """Routes from ORS (cached). ``origin_lonlat`` / ``dest_lonlat`` are (lon, lat) in EPSG:4326.

    Returns 1-3 :class:`Route` objects (index 0 = recommended). Raises
    :class:`RoutingError` (``invalid_input``, ``missing_api_key``, ``unroutable``,
    ``ors_quota_exhausted``, ``ors_unavailable``).
    """
    global request_count
    cache_dir = CACHE_DIR if cache_dir is None else cache_dir
    if mode not in PROFILES:
        raise RoutingError("invalid_input", f"Mode must be one of: {', '.join(PROFILES)}.")
    profile = PROFILES[mode]
    origin = (float(origin_lonlat[0]), float(origin_lonlat[1]))
    dest = (float(dest_lonlat[0]), float(dest_lonlat[1]))
    key = cache_key(profile, origin, dest, alternatives)
    path = cache_path(key, cache_dir)
    if path.exists():
        return _parse(json.loads(path.read_text()), profile, from_cache=True)

    api_key = api_key or config.ors_api_key()
    if not api_key:
        raise RoutingError("missing_api_key", "Routing is not configured (missing OpenRouteService key).",
                           detail="Set ORS_API_KEY in .env")
    body = {"coordinates": [list(origin), list(dest)], "instructions": False, "extra_info": ["waytype"]}
    if alternatives:
        body["alternative_routes"] = dict(ALTERNATIVES)
    headers = {"Authorization": api_key, "Content-Type": "application/json",
               "Accept": "application/geo+json, application/json"}
    url = f"{BASE_URL}/{profile}/geojson"
    sess = session or requests
    last = None
    for attempt in range(MAX_RETRIES + 1):
        _throttle.wait()
        try:
            request_count += 1
            resp = sess.post(url, json=body, headers=headers, timeout=TIMEOUT_S)
        except (requests.ConnectionError, requests.Timeout) as exc:
            last = f"{type(exc).__name__}"
            time.sleep(2 * 2 ** attempt)
            continue
        _record_quota(resp)
        save_quota(cache_dir)
        status = resp.status_code
        if status == 200:
            data = resp.json()
            if not data.get("features"):
                raise RoutingError("unroutable", "No route was found between these places.", detail="empty response")
            path.parent.mkdir(parents=True, exist_ok=True)
            data.setdefault("metadata", {})["cache_key"] = key
            path.write_text(json.dumps(data))
            return _parse(data, profile, from_cache=False)
        code, msg = _ors_error(resp)
        if status in (401, 403):
            if "quota" in msg.lower():
                raise RoutingError("ors_quota_exhausted", "The routing service's daily limit has been reached. Try again tomorrow.",
                                   detail=f"HTTP {status}: {msg}")
            raise RoutingError("missing_api_key", "Routing is not configured correctly (the routing key was rejected).",
                               detail=f"HTTP {status}: {msg}")
        if code in UNROUTABLE_CODES or (status in (400, 404) and code is not None):
            raise RoutingError("unroutable", "No route was found between these places for this travel mode.",
                               detail=f"ORS {code}: {msg}")
        if status == 429:
            if "quota" in msg.lower() or "daily" in msg.lower() or quota.get("remaining") == 0:
                raise RoutingError("ors_quota_exhausted", "The routing service's daily limit has been reached. Try again tomorrow.",
                                   detail=f"HTTP 429: {msg}")
            last = "HTTP 429 rate limit"
            time.sleep(15 * 2 ** attempt)
            continue
        if status >= 500:
            last = f"HTTP {status}: {msg}"
            time.sleep(2 * 2 ** attempt)
            continue
        raise RoutingError("ors_unavailable", "The routing service returned an error.", detail=f"HTTP {status}: {msg}")
    if last and "429" in last:
        raise RoutingError("ors_quota_exhausted", "The routing service is busy or its limit was reached. Try again later.",
                           detail=last)
    raise RoutingError("ors_unavailable", "The routing service is not responding. Please try again.", detail=last)
