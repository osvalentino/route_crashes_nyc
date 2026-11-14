"""Download NYC "Motor Vehicle Collisions - Crashes" (h9gi-nx95) via the SODA API.

Field names below were confirmed against the dataset's column metadata
(``/api/views/h9gi-nx95.json``). Quirks worth knowing:

* ``collision_id`` is a *text* column. For 2021-2025 every value is a 32-char
  hex hash (not the old integer IDs), so it must be kept as a string.
* Vehicle-type fields are inconsistently named: ``vehicle_type_code1``,
  ``vehicle_type_code2`` but ``vehicle_type_code_3`` .. ``vehicle_type_code_5``.
* The human-readable labels of ``off_street_name`` and ``cross_street_name`` are
  swapped in the metadata ("CROSS STREET NAME" vs "OFF STREET NAME").
* ``location`` is a nested duplicate of latitude/longitude and is not selected.

Pages are cached as gzipped JSON under ``data/raw/<run>/`` so re-running does
not re-download.
"""

from __future__ import annotations

import gzip
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

from . import config

log = logging.getLogger(__name__)

BASE_URL = f"https://{config.SOCRATA_DOMAIN}"
RESOURCE_URL = f"{BASE_URL}/resource/{config.CRASHES_DATASET_ID}.json"
METADATA_URL = f"{BASE_URL}/api/views/{config.CRASHES_DATASET_ID}.json"

VEHICLE_TYPE_FIELDS = [
    "vehicle_type_code1",
    "vehicle_type_code2",
    "vehicle_type_code_3",
    "vehicle_type_code_4",
    "vehicle_type_code_5",
]
CONTRIBUTING_FACTOR_FIELDS = [f"contributing_factor_vehicle_{i}" for i in range(1, 6)]
COUNT_FIELDS = [
    "number_of_persons_injured",
    "number_of_persons_killed",
    "number_of_pedestrians_injured",
    "number_of_pedestrians_killed",
    "number_of_cyclist_injured",
    "number_of_cyclist_killed",
    "number_of_motorist_injured",
    "number_of_motorist_killed",
]
SELECT_FIELDS = [
    "collision_id",
    "crash_date",
    "crash_time",
    "borough",
    "zip_code",
    "latitude",
    "longitude",
    "on_street_name",
    "cross_street_name",
    "off_street_name",
    *COUNT_FIELDS,
    *CONTRIBUTING_FACTOR_FIELDS,
    *VEHICLE_TYPE_FIELDS,
]

RETRY_STATUS = {429, 500, 502, 503, 504}


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #
def _headers() -> dict[str, str]:
    headers = {"Accept": "application/json"}
    token = config.socrata_app_token()
    if token:
        headers["X-App-Token"] = token
    return headers


def _get_json(
    url: str,
    params: dict | None = None,
    *,
    max_retries: int = 6,
    backoff: float = 2.0,
    timeout: float = 300.0,
    session: requests.Session | None = None,
):
    """GET with exponential backoff on network errors and 429/5xx responses."""
    sess = session or requests
    for attempt in range(max_retries + 1):
        try:
            resp = sess.get(url, params=params, headers=_headers(), timeout=timeout)
            if resp.status_code in RETRY_STATUS:
                raise requests.HTTPError(f"retryable HTTP {resp.status_code}", response=resp)
            resp.raise_for_status()
            return resp.json()
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError,
                requests.exceptions.ChunkedEncodingError, ValueError) as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            retryable = status is None or status in RETRY_STATUS
            if not retryable or attempt == max_retries:
                raise
            wait = backoff * (2**attempt)
            log.warning("Request failed (%s); retry %d/%d in %.0fs", exc, attempt + 1, max_retries, wait)
            time.sleep(wait)
    raise RuntimeError("unreachable")


# --------------------------------------------------------------------------- #
# Metadata
# --------------------------------------------------------------------------- #
def fetch_metadata(save_to: Path | None = None) -> dict:
    """Fetch dataset metadata (name, update time, columns). Optionally save JSON."""
    meta = _get_json(METADATA_URL)
    slim = {
        "id": meta.get("id"),
        "name": meta.get("name"),
        "rows_updated_at": _epoch_to_iso(meta.get("rowsUpdatedAt")),
        "columns": [
            {"field_name": c["fieldName"], "label": c.get("name"), "type": c.get("dataTypeName")}
            for c in meta.get("columns", [])
        ],
    }
    if save_to is not None:
        save_to.parent.mkdir(parents=True, exist_ok=True)
        save_to.write_text(json.dumps(slim, indent=2))
    return slim


def metadata_columns_table(meta: dict) -> pd.DataFrame:
    return pd.DataFrame(meta["columns"])


def _epoch_to_iso(value) -> str | None:
    if value is None:
        return None
    return datetime.fromtimestamp(int(value), tz=timezone.utc).isoformat()


# --------------------------------------------------------------------------- #
# Download
# --------------------------------------------------------------------------- #
def _date_where(start: str, end: str) -> str:
    return f"crash_date between '{start}T00:00:00' and '{end}T23:59:59'"


def count_crashes(start: str = config.START_DATE, end: str = config.END_DATE) -> int:
    rows = _get_json(RESOURCE_URL, {"$select": "count(*) as n", "$where": _date_where(start, end)})
    return int(rows[0]["n"])


def _page_path(cache_dir: Path, page_no: int) -> Path:
    return cache_dir / f"page_{page_no:04d}.json.gz"


def _read_page(path: Path) -> list[dict]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def _write_page(path: Path, rows: list[dict]) -> None:
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(rows, fh)
    tmp.replace(path)  # atomic: a half-written page is never mistaken for a cached one


def download_crashes(
    start: str = config.START_DATE,
    end: str = config.END_DATE,
    *,
    page_size: int = 50_000,
    raw_dir: Path = config.RAW_DIR,
    force: bool = False,
    expected_range: tuple[int, int] | None = (400_000, 600_000),
) -> pd.DataFrame:
    """Download every crash with ``start <= crash_date <= end``.

    Pages with ``$limit``/``$offset`` ordered by ``collision_id`` (a stable
    total order), retries with backoff, and caches each page to
    ``raw_dir/crashes_<start>_<end>/``. Cached pages are reused unless
    ``force=True``. A ``manifest.json`` records the server row count and
    download time. Raises ``ValueError`` if the row count falls outside
    ``expected_range`` (pass ``None`` to disable the check).

    Returns the raw rows as a DataFrame of strings (cleaning happens in
    :mod:`crashcommute.clean`).
    """
    cache_dir = raw_dir / f"crashes_{start}_{end}"
    cache_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = cache_dir / "manifest.json"

    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    if force or manifest.get("page_size") != page_size:
        for p in cache_dir.glob("page_*.json.gz"):
            p.unlink()
        manifest = {}

    if manifest.get("complete"):
        log.info("Using cached download in %s (%s rows)", cache_dir, manifest["rows_downloaded"])
        server_count = manifest["server_count"]
    else:
        server_count = count_crashes(start, end)
        log.info("Server reports %s crashes between %s and %s", f"{server_count:,}", start, end)
        manifest.update(
            {
                "dataset_id": config.CRASHES_DATASET_ID,
                "start": start,
                "end": end,
                "page_size": page_size,
                "server_count": server_count,
                "started_at": manifest.get("started_at") or datetime.now(timezone.utc).isoformat(),
                "select": SELECT_FIELDS,
            }
        )
        manifest_path.write_text(json.dumps(manifest, indent=2))

    _check_range(server_count, expected_range, "server count")

    frames: list[pd.DataFrame] = []
    page_no = 0
    with requests.Session() as session:
        while True:
            path = _page_path(cache_dir, page_no)
            if path.exists():
                rows = _read_page(path)
            else:
                params = {
                    "$select": ",".join(SELECT_FIELDS),
                    "$where": _date_where(start, end),
                    "$order": "collision_id",
                    "$limit": page_size,
                    "$offset": page_no * page_size,
                }
                log.info("Downloading page %d (offset %s)", page_no, f"{page_no * page_size:,}")
                rows = _get_json(RESOURCE_URL, params, session=session)
                _write_page(path, rows)
            if rows:
                frames.append(pd.DataFrame.from_records(rows))
            if len(rows) < page_size:
                break
            page_no += 1

    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=SELECT_FIELDS)
    for col in SELECT_FIELDS:  # fields that are null on every row are absent from JSON
        if col not in df.columns:
            df[col] = pd.NA
    df = df[SELECT_FIELDS]

    if not manifest.get("complete"):
        manifest.update(
            {
                "complete": True,
                "pages": page_no + 1,
                "rows_downloaded": len(df),
                "finished_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        manifest_path.write_text(json.dumps(manifest, indent=2))

    if len(df) != server_count:
        log.warning(
            "Downloaded %s rows but server count was %s (dataset may have changed mid-download)",
            f"{len(df):,}",
            f"{server_count:,}",
        )
    _check_range(len(df), expected_range, "rows downloaded")
    log.info("Loaded %s raw rows from %d page(s)", f"{len(df):,}", page_no + 1)
    return df


def load_manifest(start: str = config.START_DATE, end: str = config.END_DATE, raw_dir: Path = config.RAW_DIR) -> dict:
    path = raw_dir / f"crashes_{start}_{end}" / "manifest.json"
    return json.loads(path.read_text()) if path.exists() else {}


def _check_range(n: int, expected_range: tuple[int, int] | None, what: str) -> None:
    if expected_range is None:
        return
    lo, hi = expected_range
    if not lo <= n <= hi:
        raise ValueError(
            f"{what} = {n:,} is outside the expected range {lo:,}-{hi:,}. "
            "Stopping so a human can check the query / dataset before continuing."
        )


# --------------------------------------------------------------------------- #
# Context layers
# --------------------------------------------------------------------------- #
BOROUGH_BOUNDARIES_ID = "gthc-hcne"  # NYC Borough Boundaries (clipped to shoreline)
POLICE_PRECINCTS_ID = "y76i-bdw7"  # NYPD Police Precincts


def fetch_geojson_layer(dataset_id: str, filename: str, raw_dir: Path = config.RAW_DIR, force: bool = False):
    """A NYC Open Data polygon layer (EPSG:4326) as a GeoDataFrame, cached to ``raw_dir/filename``."""
    import geopandas as gpd

    path = raw_dir / filename
    if force or not path.exists():
        url = f"{BASE_URL}/resource/{dataset_id}.geojson"
        layer = _get_json(url, {"$limit": 50_000}, timeout=120)  # retries 429/5xx with backoff
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(layer))
    return gpd.read_file(path)


BOROUGH_BOUNDARIES_WATER_ID = "wh2p-dxnf"  # Borough Boundaries (water areas included)


def fetch_borough_boundaries(raw_dir: Path = config.RAW_DIR, force: bool = False, water: bool = False):
    """Borough polygons, cached to ``raw_dir``.

    ``water=False`` (default): shoreline-clipped (``gthc-hcne``), for land checks and maps.
    ``water=True``: the legal city boundary including water (``wh2p-dxnf``), so bridge
    spans fall inside it; used for the OSM network download.
    """
    if water:
        return fetch_geojson_layer(BOROUGH_BOUNDARIES_WATER_ID, "borough_boundaries_water.geojson", raw_dir, force)
    return fetch_geojson_layer(BOROUGH_BOUNDARIES_ID, "borough_boundaries.geojson", raw_dir, force)


def fetch_police_precincts(raw_dir: Path = config.RAW_DIR, force: bool = False):
    """NYPD precinct polygons, cached to ``raw_dir``."""
    return fetch_geojson_layer(POLICE_PRECINCTS_ID, "police_precincts.geojson", raw_dir, force)
