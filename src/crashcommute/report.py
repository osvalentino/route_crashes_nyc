"""Build the Phase 1 cleaning report (Markdown + JSON)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import config

INCOMPLETE_RATIO = 0.80  # flag a month below 80% of its neighbourhood median


def per_year_coverage(pre: pd.DataFrame) -> pd.DataFrame:
    """Crashes per year (after dedupe) and % with valid coordinates."""
    g = pre.groupby("year", dropna=False)
    out = pd.DataFrame(
        {
            "crashes": g.size(),
            "valid_coords": g["coord_problem"].apply(lambda s: int(s.isna().sum())),
        }
    )
    out["pct_valid_coords"] = (100 * out["valid_coords"] / out["crashes"]).round(2)
    for r in ["missing_coordinates", "zero_coordinates", "outside_nyc_bbox"]:
        out[r] = g["coord_problem"].apply(lambda s, r=r: int((s == r).sum()))
    out.index = out.index.astype("Int64")
    return out.reset_index()


def monthly_counts(pre: pd.DataFrame, ratio: float = INCOMPLETE_RATIO) -> pd.DataFrame:
    """Monthly counts (all deduped rows and valid-coordinate rows) with an
    ``possibly_incomplete`` flag.

    A month is flagged when its count is below ``ratio`` x the median of the
    six surrounding months (3 before, 3 after, edges use what exists) **or**
    below ``ratio`` x the median of the same calendar month in other years.
    """
    m = (
        pre.assign(valid=pre["coord_problem"].isna())
        .groupby(["year", "month"])
        .agg(crashes=("collision_id", "size"), valid_coords=("valid", "sum"))
        .reset_index()
        .sort_values(["year", "month"])
        .reset_index(drop=True)
    )
    m["period"] = m["year"].astype(int).astype(str) + "-" + m["month"].astype(int).astype(str).str.zfill(2)
    n = m["crashes"].to_numpy()
    neigh = []
    for i in range(len(m)):
        window = [n[j] for j in range(max(0, i - 3), min(len(m), i + 4)) if j != i]
        neigh.append(float(pd.Series(window).median()) if window else float("nan"))
    m["neighbour_median"] = neigh
    same_month = m.groupby("month")["crashes"].transform(
        lambda s: pd.Series([s.drop(idx).median() for idx in s.index], index=s.index)
    )
    m["same_month_median"] = same_month
    m["ratio_to_neighbours"] = (m["crashes"] / m["neighbour_median"]).round(3)
    m["ratio_to_same_month"] = (m["crashes"] / m["same_month_median"]).round(3)
    m["possibly_incomplete"] = (m["ratio_to_neighbours"] < ratio) | (m["ratio_to_same_month"] < ratio)
    m["pct_valid_coords"] = (100 * m["valid_coords"] / m["crashes"]).round(2)
    return m[
        [
            "period",
            "year",
            "month",
            "crashes",
            "valid_coords",
            "pct_valid_coords",
            "ratio_to_neighbours",
            "ratio_to_same_month",
            "possibly_incomplete",
        ]
    ]


def severity_counts(gdf: pd.DataFrame) -> pd.DataFrame:
    s = gdf["severity"].value_counts().reindex(["pdo", "injury", "fatal"]).rename_axis("severity")
    out = s.reset_index(name="crashes")
    out["pct"] = (100 * out["crashes"] / len(gdf)).round(2)
    return out


def road_user_counts(gdf: pd.DataFrame) -> pd.DataFrame:
    flags = [
        "ped_injured_or_killed",
        "cyclist_injured_or_killed",
        "motorist_injured_or_killed",
        "other_injured_or_killed",
        "bike_vehicle_involved",
    ]
    rows = [{"flag": f, "crashes": int(gdf[f].sum()), "pct": round(100 * gdf[f].mean(), 2)} for f in flags]
    return pd.DataFrame(rows)


def people_totals(gdf: pd.DataFrame) -> pd.DataFrame:
    cols = [c for c in gdf.columns if c.startswith("number_of_")]
    return gdf[cols].sum().rename_axis("column").reset_index(name="total")


def time_quality(gdf: pd.DataFrame) -> dict:
    """Signs of placeholder / rounded crash times."""
    t = gdf["crash_time"].astype("string").str.strip()
    hourly = gdf["hour"].value_counts().sort_index()
    return {
        "pct_exactly_midnight": round(100 * t.isin(["0:00", "00:00"]).mean(), 2),
        "pct_on_the_hour": round(100 * t.str.endswith(":00").mean(), 2),
        "crashes_hour_0": int(hourly.get(0, 0)),
        "crashes_hour_1": int(hourly.get(1, 0)),
        "hourly": {int(k): int(v) for k, v in hourly.items()},
    }


def coordinate_stacking(gdf: pd.DataFrame) -> dict:
    """How many crashes share exact coordinates (useful context for snapping)."""
    key = gdf["latitude"].round(6).astype(str) + "," + gdf["longitude"].round(6).astype(str)
    vc = key.value_counts()
    return {
        "unique_locations": int(len(vc)),
        "crashes_at_locations_with_10plus": int(vc[vc >= 10].sum()),
        "pct_at_locations_with_10plus": round(100 * vc[vc >= 10].sum() / len(gdf), 2),
        "max_crashes_single_location": int(vc.iloc[0]),
        "top_locations": [{"lat_lon": k, "crashes": int(v)} for k, v in vc.head(5).items()],
    }


def build_report(result: dict, raw_rows: int, manifest: dict | None = None, metadata: dict | None = None) -> dict:
    gdf = result["gdf"]
    clog = result["log"]
    pre = result["pre_filter"]
    drops = clog.to_frame()
    monthly = monthly_counts(pre)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_id": config.CRASHES_DATASET_ID,
        "dataset_rows_updated_at": (metadata or {}).get("rows_updated_at"),
        "download": manifest or {},
        "study_period": [config.START_DATE, config.END_DATE],
        "bbox": config.NYC_BBOX,
        "rows_downloaded": int(raw_rows),
        "rows_after_dedupe": int(result["rows_after_dedupe"]),
        "final_rows": int(len(gdf)),
        "drops": drops.to_dict(orient="records"),
        "notes": clog.notes,
        "per_year": per_year_coverage(pre).to_dict(orient="records"),
        "monthly": monthly.to_dict(orient="records"),
        "flagged_months": monthly.loc[monthly["possibly_incomplete"], "period"].tolist(),
        "severity": severity_counts(gdf).to_dict(orient="records"),
        "road_user_flags": road_user_counts(gdf).to_dict(orient="records"),
        "people_totals": people_totals(gdf).to_dict(orient="records"),
        "bike_values_matched": result["bike_values"].to_dict(orient="records"),
        "coordinate_stacking": coordinate_stacking(gdf),
        "time_quality": time_quality(gdf),
        "missing_borough_pct": round(100 * gdf["borough"].isna().mean(), 2),
    }


def _md(df: pd.DataFrame) -> str:
    """Markdown table without requiring the optional ``tabulate`` package."""
    cols = list(df.columns)

    def fmt(v):
        if isinstance(v, bool):
            return "**yes**" if v else ""
        if isinstance(v, float):
            return f"{v:,.2f}" if abs(v) < 1000 else f"{v:,.0f}"
        if isinstance(v, int):
            return f"{v:,}"
        return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v)

    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for row in df.itertuples(index=False):
        cells = []
        for col, v in zip(cols, row):
            v = v.item() if hasattr(v, "item") else v
            cells.append(str(v) if col in ("year", "month", "hour") and v is not None else fmt(v))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def report_markdown(rep: dict) -> str:
    dl = rep["download"]
    drops = pd.DataFrame(rep["drops"])[["step", "reason", "dropped", "pct_of_downloaded", "rows_after"]]
    monthly = pd.DataFrame(rep["monthly"])
    flagged = rep["flagged_months"]
    stack = rep["coordinate_stacking"]
    tq = rep["time_quality"]
    parts = [
        "# Phase 1 cleaning report: NYC Motor Vehicle Collisions, Crashes",
        "",
        f"- Dataset: `{rep['dataset_id']}` (NYC Open Data, SODA API); data last updated "
        f"{rep['dataset_rows_updated_at']}",
        f"- Study period: {rep['study_period'][0]} to {rep['study_period'][1]} (by `crash_date`)",
        f"- Downloaded: {dl.get('finished_at', 'n/a')} ({dl.get('pages', '?')} pages of {dl.get('page_size', '?'):,} rows; "
        f"server count at download time {dl.get('server_count', 0):,})",
        f"- Report generated: {rep['generated_at']}",
        "",
        "## Row counts",
        "",
        _md(
            pd.DataFrame(
                [
                    {"stage": "rows downloaded", "rows": rep["rows_downloaded"]},
                    {"stage": "after dedupe on collision_id", "rows": rep["rows_after_dedupe"]},
                    {"stage": "final (valid NYC coordinates)", "rows": rep["final_rows"]},
                ]
            )
        ),
        "",
        f"Final rows are {100 * rep['final_rows'] / rep['rows_downloaded']:.2f}% of rows downloaded.",
        "",
        "## Rows dropped, by reason",
        "",
        "Coordinate reasons are mutually exclusive, applied in the order missing, then zero, then outside the bounding box "
        f"(lat {rep['bbox']['lat_min']} to {rep['bbox']['lat_max']}, lon {rep['bbox']['lon_min']} to {rep['bbox']['lon_max']}).",
        "",
        _md(drops),
        "",
    ]
    if rep["notes"]:
        parts += ["Notes (no rows dropped):", ""] + [f"- {n}" for n in rep["notes"]] + [""]
    parts += [
        "## Crashes per year and coordinate coverage",
        "",
        "Counts are after dedupe and before the coordinate filter.",
        "",
        _md(pd.DataFrame(rep["per_year"])),
        "",
        "## Monthly counts",
        "",
        f"A month is flagged *possibly incomplete* if it falls below {INCOMPLETE_RATIO:.0%} of the median of the six "
        "surrounding months or of the same calendar month in the other years.",
        "",
        ("**Flagged months:** " + ", ".join(flagged)) if flagged else "**No months flagged.**",
        "",
        _md(monthly.drop(columns=["year", "month"])),
        "",
        "## Severity (final rows)",
        "",
        "`fatal` = anyone killed; `injury` = anyone injured, no deaths; `pdo` = property damage only (no reported injuries).",
        "",
        _md(pd.DataFrame(rep["severity"])),
        "",
        "## Road-user flags (final rows)",
        "",
        "`other_injured_or_killed`: the persons totals exceed pedestrian + cyclist + motorist (mostly e-bike, e-scooter "
        "and moped crashes, whose riders aren't counted as cyclists). `bike_vehicle_involved` comes from vehicle types, "
        "not from injuries.",
        "",
        _md(pd.DataFrame(rep["road_user_flags"])),
        "",
        "People injured/killed (final rows):",
        "",
        _md(pd.DataFrame(rep["people_totals"])),
        "",
        "## Bike vehicle-type values matched",
        "",
        "Values from `vehicle_type_code1`, `vehicle_type_code2` and `vehicle_type_code_3` to `_5` that set "
        "`bike_vehicle_involved` (counts are across all five fields, final rows). Please review.",
        "",
        _md(pd.DataFrame(rep["bike_values_matched"])),
        "",
        "## Other observations",
        "",
        f"- `borough` is missing on {rep['missing_borough_pct']}% of final rows (location is still known from lat/lon).",
        f"- {stack['unique_locations']:,} unique coordinate pairs; {stack['pct_at_locations_with_10plus']}% of crashes sit at a "
        f"coordinate shared by 10 or more crashes (max {stack['max_crashes_single_location']:,} at one point). Geocoding "
        "stacks crashes on intersections, which matters for snapping in Phase 2.",
        f"- {tq['pct_exactly_midnight']}% of crashes have `crash_time` exactly 00:00 (hour 0: {tq['crashes_hour_0']:,} vs "
        f"hour 1: {tq['crashes_hour_1']:,}), so 00:00 likely stands in for an unknown time. {tq['pct_on_the_hour']}% are "
        "exactly on the hour (rounding). Treat hour 0 with care in 'worst hours'.",
        "",
    ]
    return "\n".join(parts)


def write_report(rep: dict, reports_dir: Path = config.REPORTS_DIR) -> tuple[Path, Path]:
    reports_dir.mkdir(parents=True, exist_ok=True)
    md_path = reports_dir / "cleaning_report.md"
    json_path = reports_dir / "cleaning_report.json"
    md_path.write_text(report_markdown(rep))
    json_path.write_text(json.dumps(rep, indent=2, default=_json_default))
    return md_path, json_path


def _json_default(o):
    if hasattr(o, "item"):
        return o.item()
    if pd.isna(o):
        return None
    return str(o)
