"""Segment / intersection crash layers (Phase 2a).

Every count is grouped by the network element a crash was assigned to (never by
exact coordinates). Limited-access segments carry <NA> counts: their crashes were
set aside for corridor-level rates in Phase 2b, so "0" would be misleading.
"""

from __future__ import annotations

import geopandas as gpd
import pandas as pd

from . import config, modes

SEGMENTS_CRASHES_PATH = config.PROCESSED_DIR / "segments_crashes.parquet"
INTERSECTIONS_CRASHES_PATH = config.PROCESSED_DIR / "intersections_crashes.parquet"
HOURLY_PATH = config.PROCESSED_DIR / "hourly_crashes.parquet"

COUNT_MODES = [
    "walk", "walk_injury", "walk_fatal",
    "bike", "bike_injury", "bike_fatal",
    "bike_vehicle_any",
    "drive_all", "drive_injury", "drive_fatal", "fatal",
]
YEAR_MODES = ["drive_all", "walk", "bike"]
YEARS = list(range(2021, 2026))
HOURLY_MODES = ["walk", "bike", "bike_vehicle_any", "drive_all", "drive_injury", "fatal"]


def _with_flags(snapped: pd.DataFrame) -> pd.DataFrame:
    df = snapped if "walk" in snapped.columns else modes.add_mode_columns(snapped)
    df = df.copy()
    df["drive_fatal"] = df["fatal"]
    return df


def element_counts(snapped: pd.DataFrame, element_type: str) -> pd.DataFrame:
    """Crash counts by mode/severity and year, plus people injured/killed by road user."""
    df = _with_flags(snapped)
    df = df[df["element_type"] == element_type]
    g = df.groupby("element_id")
    out = g[COUNT_MODES].sum().astype("int64")
    for m in YEAR_MODES:
        for y in YEARS:
            out[f"{m}_{y}"] = df[m].where(df["year"].astype(int) == y, False).groupby(df["element_id"]).sum()
    out[modes.PERSON_COLS] = g[modes.PERSON_COLS].sum().astype("int64")
    out.index = out.index.astype("int64")
    return out


def _attach(layer: gpd.GeoDataFrame, id_col: str, counts: pd.DataFrame, na_mask=None) -> gpd.GeoDataFrame:
    out = layer.merge(counts, left_on=id_col, right_index=True, how="left")
    cols = list(counts.columns)
    out[cols] = out[cols].fillna(0).astype("Int64")
    if na_mask is not None:
        out.loc[na_mask.to_numpy(), cols] = pd.NA
    return out


def build_layers(snapped: pd.DataFrame, segments: gpd.GeoDataFrame, intersections: gpd.GeoDataFrame):
    """(segments_crashes, intersections_crashes) GeoDataFrames."""
    seg = _attach(segments, "segment_id", element_counts(snapped, "segment"),
                  na_mask=segments["is_limited_access"].astype(bool))
    node = _attach(intersections, "node_id", element_counts(snapped, "node"))
    return seg, node


def hourly(snapped: pd.DataFrame) -> pd.DataFrame:
    """Long table (element_type, element_id, mode, hour, count); time_unknown crashes excluded."""
    df = _with_flags(snapped)
    df = df[df["element_type"].isin(["node", "segment"]) & ~df["time_unknown"].astype(bool)]
    parts = []
    for m in HOURLY_MODES:
        sub = df[df[m].astype(bool)]
        c = sub.groupby(["element_type", "element_id", "hour"]).size().rename("count").reset_index()
        c["mode"] = m
        parts.append(c)
    out = pd.concat(parts, ignore_index=True)
    out["element_type"] = out["element_type"].map({"node": "intersection", "segment": "segment"})
    out["element_id"] = out["element_id"].astype("int64")
    out["hour"] = out["hour"].astype("int8")
    out["count"] = out["count"].astype("int32")
    return out[["element_type", "element_id", "mode", "hour", "count"]]


def write_layers(seg: gpd.GeoDataFrame, node: gpd.GeoDataFrame, hourly_df: pd.DataFrame) -> None:
    seg.to_parquet(SEGMENTS_CRASHES_PATH, index=False)
    node.to_parquet(INTERSECTIONS_CRASHES_PATH, index=False)
    hourly_df.to_parquet(HOURLY_PATH, index=False)
