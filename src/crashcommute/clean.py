"""Cleaning and feature derivation for the NYC crashes table.

Every step that drops rows records the count and reason in a
:class:`CleaningLog` (and the Python logger), which feeds the cleaning report.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

import geopandas as gpd
import numpy as np
import pandas as pd

from . import config
from .collect import COUNT_FIELDS, VEHICLE_TYPE_FIELDS

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Drop log
# --------------------------------------------------------------------------- #
@dataclass
class CleaningLog:
    rows_downloaded: int | None = None
    steps: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def record(self, step: str, reason: str, rows_before: int, dropped: int) -> None:
        entry = {
            "step": step,
            "reason": reason,
            "rows_before": int(rows_before),
            "dropped": int(dropped),
            "rows_after": int(rows_before - dropped),
            "pct_of_downloaded": (
                round(100 * dropped / self.rows_downloaded, 3) if self.rows_downloaded else None
            ),
        }
        self.steps.append(entry)
        log.info("[%s] dropped %s rows: %s", step, f"{dropped:,}", reason)

    def note(self, message: str) -> None:
        self.notes.append(message)
        log.info(message)

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.steps)


# --------------------------------------------------------------------------- #
# Dedupe
# --------------------------------------------------------------------------- #
def dedupe(df: pd.DataFrame, clog: CleaningLog | None = None) -> pd.DataFrame:
    """Drop repeated ``collision_id`` (keep first) and rows with no ID."""
    before = len(df)
    no_id = df["collision_id"].isna()
    if clog and no_id.any():
        clog.record("dedupe", "missing collision_id", before, int(no_id.sum()))
    out = df.loc[~no_id]
    before2 = len(out)
    out = out.drop_duplicates(subset="collision_id", keep="first")
    if clog:
        clog.record("dedupe", "duplicate collision_id", before2, before2 - len(out))
    return out.reset_index(drop=True)


# --------------------------------------------------------------------------- #
# Date / time
# --------------------------------------------------------------------------- #
def parse_datetimes(df: pd.DataFrame, clog: CleaningLog | None = None) -> pd.DataFrame:
    """Combine ``crash_date`` (floating timestamp) and ``crash_time`` ("H:MM").

    Adds ``crash_datetime``, ``year``, ``month``, ``day_of_week`` (0=Mon),
    ``day_name`` and ``hour``. Does not drop rows; unparseable values become
    NaT/NA and are counted in the log notes.
    """
    out = df.copy()
    date = pd.to_datetime(out["crash_date"], errors="coerce").dt.normalize()
    hm = out["crash_time"].astype("string").str.extract(r"^\s*(\d{1,2}):(\d{2})")
    hours = pd.to_numeric(hm[0], errors="coerce")
    minutes = pd.to_numeric(hm[1], errors="coerce")
    valid_time = hours.between(0, 23) & minutes.between(0, 59)
    offset = pd.to_timedelta(hours.where(valid_time) * 60 + minutes.where(valid_time), unit="min")
    out["crash_datetime"] = date + offset
    out["year"] = date.dt.year.astype("Int16")
    out["month"] = date.dt.month.astype("Int8")
    out["day_of_week"] = date.dt.day_of_week.astype("Int8")
    out["day_name"] = date.dt.day_name()
    out["hour"] = out["crash_datetime"].dt.hour.astype("Int8")
    if clog:
        n_bad_date = int(date.isna().sum())
        n_bad_time = int((~valid_time).sum())
        clog.note(f"parse_datetimes: {n_bad_date:,} unparseable crash_date, {n_bad_time:,} unparseable crash_time (kept, as NA)")
    return out


# --------------------------------------------------------------------------- #
# Coordinates
# --------------------------------------------------------------------------- #
COORD_REASONS = ("missing_coordinates", "zero_coordinates", "outside_nyc_bbox")


def coordinate_problem(df: pd.DataFrame, bbox: dict = config.NYC_BBOX) -> pd.Series:
    """Per-row reason a location is unusable, or <NA> if it is fine.

    Reasons are mutually exclusive and assigned in this order:
    ``missing_coordinates`` (lat or lon null/non-numeric), ``zero_coordinates``
    (lat or lon exactly 0), ``outside_nyc_bbox``.
    """
    lat = pd.to_numeric(df["latitude"], errors="coerce")
    lon = pd.to_numeric(df["longitude"], errors="coerce")
    missing = lat.isna() | lon.isna()
    zero = ~missing & ((lat == 0) | (lon == 0))
    inside = lat.between(bbox["lat_min"], bbox["lat_max"]) & lon.between(bbox["lon_min"], bbox["lon_max"])
    outside = ~missing & ~zero & ~inside
    reason = pd.Series(pd.NA, index=df.index, dtype="string")
    reason[missing] = "missing_coordinates"
    reason[zero] = "zero_coordinates"
    reason[outside] = "outside_nyc_bbox"
    return reason


def filter_coordinates(
    df: pd.DataFrame, clog: CleaningLog | None = None, bbox: dict = config.NYC_BBOX
) -> pd.DataFrame:
    """Drop rows with missing, zero, or out-of-NYC coordinates; cast lat/lon to float."""
    reason = coordinate_problem(df, bbox)
    before = len(df)
    for r in COORD_REASONS:
        n = int((reason == r).sum())
        if clog:
            clog.record("filter_coordinates", r, before, n)
        before -= n
    out = df.loc[reason.isna()].copy()
    out["latitude"] = pd.to_numeric(out["latitude"])
    out["longitude"] = pd.to_numeric(out["longitude"])
    return out.reset_index(drop=True)


# --------------------------------------------------------------------------- #
# Counts and severity
# --------------------------------------------------------------------------- #
def cast_counts(df: pd.DataFrame, clog: CleaningLog | None = None) -> pd.DataFrame:
    """Cast injury/death columns to int64; nulls become 0 (counted in notes)."""
    out = df.copy()
    for col in COUNT_FIELDS:
        vals = pd.to_numeric(out[col], errors="coerce")
        n_null = int(vals.isna().sum())
        n_neg = int((vals < 0).sum())
        n_frac = int((vals.dropna() % 1 != 0).sum())
        if clog and (n_null or n_neg or n_frac):
            clog.note(f"cast_counts: {col}: {n_null:,} null -> 0, {n_neg:,} negative, {n_frac:,} non-integer")
        out[col] = vals.fillna(0).astype("int64")
    return out


def derive_severity(df: pd.DataFrame) -> pd.DataFrame:
    """Add ``severity`` and road-user flags.

    ``severity`` is "fatal" if anyone was killed, else "injury" if anyone was
    injured, else "pdo" (property damage only). "Anyone" uses the persons total
    *or* any road-user-specific column, since they occasionally disagree.

    Also adds ``number_of_other_injured``/``_killed`` (persons total minus the
    pedestrian + cyclist + motorist columns, floored at 0) and
    ``other_injured_or_killed``.
    """
    out = df.copy()
    killed = out[[c for c in COUNT_FIELDS if c.endswith("_killed")]].sum(axis=1) > 0
    injured = out[[c for c in COUNT_FIELDS if c.endswith("_injured")]].sum(axis=1) > 0
    out["severity"] = pd.Categorical(
        np.select([killed, injured], ["fatal", "injury"], default="pdo"),
        categories=["pdo", "injury", "fatal"],
        ordered=True,
    )
    for user, prefix in [("ped", "pedestrians"), ("cyclist", "cyclist"), ("motorist", "motorist")]:
        out[f"{user}_injured_or_killed"] = (
            (out[f"number_of_{prefix}_injured"] > 0) | (out[f"number_of_{prefix}_killed"] > 0)
        )
    # People counted in the persons totals but in none of the three road-user
    # columns. In 2021-2025 these are mostly e-bike / e-scooter / moped crashes.
    for outcome in ("injured", "killed"):
        sub = sum(out[f"number_of_{p}_{outcome}"] for p in ("pedestrians", "cyclist", "motorist"))
        out[f"number_of_other_{outcome}"] = (out[f"number_of_persons_{outcome}"] - sub).clip(lower=0)
    out["other_injured_or_killed"] = (out["number_of_other_injured"] > 0) | (out["number_of_other_killed"] > 0)
    return out


# --------------------------------------------------------------------------- #
# Vehicle types / bikes
# --------------------------------------------------------------------------- #
def normalize_vehicle_type(value) -> str | None:
    """Lowercase, turn punctuation into spaces, collapse whitespace."""
    if value is None or (isinstance(value, float) and np.isnan(value)) or value is pd.NA:
        return None
    s = re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()
    return s or None


# Matched on the normalized value with spaces removed ("E-Bike" -> "ebike").
# The stem covers bike/bicycle and the truncations/misspellings seen in the data
# (bik, bicyc, bycicle, bicyle, bicylce, ...).
_BIKE_STEM = r"(?:pedicab|pedicabs|bike?s?|bikr|bke|bic|bicy|bicyc|bicycl|bicycles?|bicycel|bicyle|bicylce|bicylc|bicyclr|bycicle|bycicl|bycycle|bycyc|bycle|bisycle|biycle|bicicle|bicicleta)"
_BIKE_PREFIX = r"(?:e|ele|elec|elect|electric|electr|pedal|pedalassist|push|citi|city|road|mountain|delivery|regular|manual|kids?|motorassisted)?"
# Trailing qualifiers seen in the data: "E Bike w p" (with pedals), "E-BIKE NO PEDALS", "Bicyclist".
_BIKE_SUFFIX = r"(?:ist|wp|withpedals?|nopedals?|pedals?)?"
BIKE_PATTERN = re.compile(rf"^{_BIKE_PREFIX}{_BIKE_STEM}{_BIKE_SUFFIX}$")
# Things that contain "bike" but are motorcycles or scooters, not bicycles.
# Pedicabs ARE bikes (Phase 2a decision). "BK" is too ambiguous and is not matched.
NOT_BIKE_PATTERN = re.compile(r"motor|mini|dirt|pocket|moped|scoot|gas|quad|atv|pit")


def is_bike_type(value) -> bool:
    """True if a raw vehicle-type value denotes a bicycle or e-bike."""
    norm = normalize_vehicle_type(value)
    if norm is None:
        return False
    compact = norm.replace(" ", "")
    if NOT_BIKE_PATTERN.search(compact):
        return False
    return bool(BIKE_PATTERN.match(compact))


# E-scooters: any "scoo" stem (scooter, scoot, scoo, scootor; standing/kick/push/Lime/Razor),
# excluding motorized look-alikes (motor scooter, gas scooter, moped, 50cc, Revel mopeds) and
# mobility/handicap scooters. Unicycles, Segways and hoverboards are not included.
SCOOTER_PATTERN = re.compile(r"scoo")
NOT_ESCOOTER_PATTERN = re.compile(r"motor|moto|gas|mope|moped|50cc|revel|handicap|mobility")


def is_escooter_type(value) -> bool:
    """True if a raw vehicle-type value denotes an e-scooter / kick scooter (not a moped)."""
    norm = normalize_vehicle_type(value)
    if norm is None:
        return False
    compact = norm.replace(" ", "")
    return bool(SCOOTER_PATTERN.search(compact)) and not NOT_ESCOOTER_PATTERN.search(compact)


def is_micromobility_type(value) -> bool:
    """Bike, e-bike, pedicab or e-scooter (the vehicles in the bike-mode "other" rule)."""
    return is_bike_type(value) or is_escooter_type(value)


def _any_vehicle_matches(df: pd.DataFrame, predicate) -> np.ndarray:
    cols = [c for c in VEHICLE_TYPE_FIELDS if c in df.columns]
    uniques = pd.unique(df[cols].to_numpy().ravel())
    lookup = {v: predicate(v) for v in uniques if isinstance(v, str)}
    flags = np.zeros(len(df), dtype=bool)
    for c in cols:
        flags |= df[c].map(lookup).fillna(False).to_numpy(dtype=bool)
    return flags


def derive_micromobility_involved(df: pd.DataFrame) -> pd.DataFrame:
    """Add ``micromobility_involved``: a bike, e-bike, pedicab or e-scooter is among the vehicles."""
    out = df.copy()
    out["micromobility_involved"] = _any_vehicle_matches(out, is_micromobility_type)
    return out


def flag_time_unknown(df: pd.DataFrame) -> pd.DataFrame:
    """Add ``time_unknown``: crash_time is exactly 00:00 (placeholder for an unknown time).

    These crashes stay in every location count; they are excluded from hour-of-day stats only.
    """
    out = df.copy()
    t = out["crash_time"].astype("string").str.strip()
    out["time_unknown"] = t.isin(["0:00", "00:00"]).fillna(False).astype(bool)
    return out


def vehicle_type_value_counts(df: pd.DataFrame) -> pd.DataFrame:
    """Raw vehicle-type values across all 5 fields with counts and bike match."""
    stacked = pd.concat([df[c] for c in VEHICLE_TYPE_FIELDS if c in df.columns], ignore_index=True).dropna()
    counts = stacked.value_counts().rename_axis("raw_value").reset_index(name="n")
    counts["normalized"] = counts["raw_value"].map(normalize_vehicle_type)
    counts["is_bike"] = counts["raw_value"].map(is_bike_type)
    return counts


def derive_bike_involved(df: pd.DataFrame, verbose: bool = True) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Add ``bike_vehicle_involved``; return (df, table of matched raw values)."""
    out = df.copy()
    out["bike_vehicle_involved"] = _any_vehicle_matches(out, is_bike_type)

    counts = vehicle_type_value_counts(out)
    matched = counts.loc[counts["is_bike"]].reset_index(drop=True)
    if verbose:
        print(f"Bike vehicle-type values matched ({len(matched)} distinct):")
        print(matched.to_string(index=False))
    return out, matched


# --------------------------------------------------------------------------- #
# Geometry
# --------------------------------------------------------------------------- #
def to_geodataframe(df: pd.DataFrame) -> gpd.GeoDataFrame:
    """Points from lon/lat in EPSG:4326, projected to the analysis CRS (EPSG:32618).

    The original ``latitude``/``longitude`` columns are kept.
    """
    gdf = gpd.GeoDataFrame(
        df.copy(),
        geometry=gpd.points_from_xy(df["longitude"], df["latitude"]),
        crs=config.CRS_LATLON,
    )
    return gdf.to_crs(config.CRS_ANALYSIS)


# --------------------------------------------------------------------------- #
# Full pipeline
# --------------------------------------------------------------------------- #
def clean_crashes(raw: pd.DataFrame, verbose: bool = True) -> dict:
    """Run every cleaning step. Returns a dict with the GeoDataFrame and audit info.

    Keys: ``gdf``, ``log`` (CleaningLog), ``pre_filter`` (deduped, parsed table
    with a ``coord_problem`` column, used for coverage stats), ``bike_values``.
    """
    clog = CleaningLog(rows_downloaded=len(raw))
    df = dedupe(raw, clog)
    rows_after_dedupe = len(df)
    df = parse_datetimes(df, clog)
    df = cast_counts(df, clog)

    pre = df[["collision_id", "year", "month", "borough"]].copy()
    pre["coord_problem"] = coordinate_problem(df)

    df = filter_coordinates(df, clog)
    df = derive_severity(df)
    df, bike_values = derive_bike_involved(df, verbose=verbose)
    df = derive_micromobility_involved(df)
    df = flag_time_unknown(df)
    for c in ["crash_date"]:
        df[c] = pd.to_datetime(df[c]).dt.normalize()
    gdf = to_geodataframe(df)
    return {
        "gdf": gdf,
        "log": clog,
        "rows_after_dedupe": rows_after_dedupe,
        "pre_filter": pre,
        "bike_values": bike_values,
    }
