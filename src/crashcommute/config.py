"""Project-wide paths and constants.

Secrets are read from environment variables (optionally loaded from a local
``.env`` file); nothing secret is ever hardcoded here.
"""

from __future__ import annotations

import os
from pathlib import Path

try:  # python-dotenv is optional at import time
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None


def _find_root() -> Path:
    """Repo root: $CRASHCOMMUTE_ROOT, else the folder holding pyproject.toml."""
    env_root = os.environ.get("CRASHCOMMUTE_ROOT")
    if env_root:
        return Path(env_root).resolve()
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "pyproject.toml").exists():
            return parent
    return Path.cwd()


ROOT = _find_root()
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
REPORTS_DIR = DATA_DIR / "reports"
PUBLISHED_DIR = DATA_DIR / "published"  # tracked Phase 2a/2b/3 outputs; Phase 5 reads only these

if load_dotenv is not None:
    load_dotenv(ROOT / ".env", override=False)

# --- Coordinate reference systems -------------------------------------------
CRS_LATLON = "EPSG:4326"
CRS_ANALYSIS = "EPSG:32618"  # UTM 18N, meters

# --- Study period -------------------------------------------------------------
START_DATE = "2021-01-01"
END_DATE = "2025-12-31"

# --- NYC bounding box (approximate, generous) ---------------------------------
NYC_BBOX = {
    "lat_min": 40.49,
    "lat_max": 40.92,
    "lon_min": -74.27,
    "lon_max": -73.68,
}

# --- NYC Open Data / Socrata --------------------------------------------------
SOCRATA_DOMAIN = "data.cityofnewyork.us"
CRASHES_DATASET_ID = "h9gi-nx95"  # Motor Vehicle Collisions - Crashes (confirmed)


def socrata_app_token() -> str | None:
    """Optional Socrata app token from the environment (None if unset/blank)."""
    token = os.environ.get("SOCRATA_APP_TOKEN", "").strip()
    return token or None


def ors_api_key() -> str | None:
    """OpenRouteService key from the environment (used in Phase 5)."""
    key = os.environ.get("ORS_API_KEY", "").strip()
    return key or None
