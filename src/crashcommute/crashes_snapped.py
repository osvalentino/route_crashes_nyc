"""Phase 5 part 2: recreate the Phase 2a crash assignment and publish a slim crash-point file.

The original ``crashes_snapped.parquet`` needs the OSM graph build, which is not available
everywhere. The assignment itself only needs the crashes and the two network layers, so it is
re-run here with the *published* ``segments.parquet`` / ``intersections.parquet`` and the same
25 m radius (``snap.assign_crashes``). It is published only if it reproduces the published
Phase 2a aggregates exactly (``verify``):

* every segment / intersection count column equals ``segments_crashes`` /
  ``intersections_crashes``;
* the hourly table equals ``hourly_crashes``;
* outcome totals equal the Phase 2a log (219,222 node; 180,276 segment; 47,770 limited-access;
  2,341 unsnapped).

Run: ``python -m crashcommute.crashes_snapped [--publish]``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone

import geopandas as gpd
import numpy as np
import pandas as pd

from . import aggregate, config, modes, snap

NAME = "crashes_snapped.parquet"
PHASE2A_OUTCOMES = {"node": 219_222, "segment": 180_276, "limited_access": 47_770, "unsnapped": 2_341}
SLIM_COLS = ["collision_id", "element_type", "element_id", "outcome", "latitude", "longitude", "crash_date", "hour",
             "time_unknown", "severity", "walk", "bike", "bike_vehicle_any", "drive_injury", "fatal",
             "persons_injured", "persons_killed", "ped_injured", "ped_killed", "cyc_injured", "cyc_killed",
             "mot_injured", "mot_killed"]
PEOPLE_INT = ["persons_injured", "persons_killed", "ped_injured", "ped_killed", "cyc_injured", "cyc_killed",
              "mot_injured", "mot_killed"]
SIZE_LIMIT_MB = 45


def recreate(radius: float = snap.INTERSECTION_RADIUS_M, crashes_path=None) -> gpd.GeoDataFrame:
    """Re-run the Phase 2a assignment on the published network layers (no OSM graph needed)."""
    crashes = snap.prepare_crashes(crashes_path or snap.CRASHES_PATH)
    segments = gpd.read_parquet(config.PUBLISHED_DIR / "segments.parquet")
    nodes = gpd.read_parquet(config.PUBLISHED_DIR / "intersections.parquet")
    return snap.assign_crashes(crashes, nodes, segments, radius=radius)


def _outcome_group(outcome: pd.Series) -> pd.Series:
    return outcome.replace({"segment_name_match": "segment", "segment_nearest": "segment"})


def verify(snapped: pd.DataFrame) -> dict:
    """Compare a re-created assignment with the published Phase 2a aggregates (exact)."""
    pub = config.PUBLISHED_DIR
    segments = gpd.read_parquet(pub / "segments.parquet")
    nodes = gpd.read_parquet(pub / "intersections.parquet")
    seg_layer, node_layer = aggregate.build_layers(snapped, segments, nodes)
    hourly = aggregate.hourly(snapped)
    rows, diffs = [], {}
    count_cols = aggregate.COUNT_MODES + [f"{m}_{y}" for m in aggregate.YEAR_MODES for y in aggregate.YEARS] \
        + modes.PERSON_COLS
    for name, mine, key in (("segments_crashes", seg_layer, "segment_id"),
                            ("intersections_crashes", node_layer, "node_id")):
        ref = gpd.read_parquet(pub / f"{name}.parquet").set_index(key).sort_index()
        m = mine.set_index(key).sort_index()
        same_ids = m.index.equals(ref.index)
        bad_cols, bad_elems = [], set()
        for c in count_cols:
            a = m[c].reindex(ref.index).astype("Int64")
            b = ref[c].astype("Int64")
            neq = ~((a == b).fillna(False) | (a.isna() & b.isna()))
            if neq.any():
                bad_cols.append(c)
                bad_elems |= set(ref.index[neq.to_numpy()])
        rows.append({"check": f"{name}: element ids", "ok": bool(same_ids), "detail": f"{len(ref):,} elements"})
        rows.append({"check": f"{name}: {len(count_cols)} count columns", "ok": not bad_cols,
                     "detail": "all equal" if not bad_cols else f"{len(bad_elems)} elements differ in {bad_cols[:5]}"})
        if bad_cols:
            diffs[name] = sorted(bad_elems)[:50]
    ref_h = pd.read_parquet(pub / "hourly_crashes.parquet")
    keys = ["element_type", "element_id", "mode", "hour"]
    mh = hourly.astype({"hour": "int64", "count": "int64"}).set_index(keys)["count"]
    rh = ref_h.astype({"hour": "int64", "count": "int64"}).set_index(keys)["count"]
    joined = pd.concat([mh.rename("mine"), rh.rename("published")], axis=1).fillna(0)
    bad_h = joined[joined["mine"].ne(joined["published"])]
    rows.append({"check": "hourly_crashes", "ok": bad_h.empty,
                 "detail": f"{len(rh):,} rows" if bad_h.empty else f"{len(bad_h)} rows differ"})
    if not bad_h.empty:
        diffs["hourly_crashes"] = bad_h.head(50).reset_index().to_dict("records")
    got = _outcome_group(snapped["outcome"]).value_counts().to_dict()
    for k, v in PHASE2A_OUTCOMES.items():
        rows.append({"check": f"outcome {k}", "ok": int(got.get(k, 0)) == v,
                     "detail": f"{int(got.get(k, 0)):,} (Phase 2a log {v:,})"})
    table = pd.DataFrame(rows)
    return {"ok": bool(table["ok"].all()), "table": table, "diffs": diffs, "total": len(snapped)}


def slim(snapped: pd.DataFrame) -> pd.DataFrame:
    """Crash points on surface elements (node/segment), compact dtypes, no geometry column."""
    df = snapped[snapped["element_type"].isin(["node", "segment"])].copy()
    df = aggregate._with_flags(df)
    out = pd.DataFrame({
        "collision_id": df["collision_id"].astype(str),
        "element_type": df["element_type"].map({"node": "intersection", "segment": "segment"}).astype("category"),
        "element_id": df["element_id"].astype("int64"),
        "outcome": df["outcome"].astype("category"),
        "latitude": df["latitude"].astype("float64"),
        "longitude": df["longitude"].astype("float64"),
        "crash_date": pd.to_datetime(df["crash_date"]).dt.date,
        "hour": df["hour"].astype("int8"),
        "time_unknown": df["time_unknown"].astype(bool),
        "severity": df["severity"].astype("category"),
    })
    for c in ("walk", "bike", "bike_vehicle_any", "drive_injury", "fatal"):
        out[c] = df[c].astype(bool)
    for c in PEOPLE_INT:
        out[c] = df[c].astype("int16")
    return out.sort_values(["element_type", "element_id", "collision_id"], ignore_index=True)[SLIM_COLS]


def publish(points: pd.DataFrame, verification: dict) -> dict:
    """Write data/published/crashes_snapped.parquet and its manifest entry (only if verified)."""
    if not verification["ok"]:
        raise ValueError("crashes_snapped did not reproduce the published Phase 2a aggregates; not published")
    pub = config.PUBLISHED_DIR
    dst = pub / NAME
    points.to_parquet(dst, index=False, compression="zstd")
    size = dst.stat().st_size
    if size > SIZE_LIMIT_MB * 1024 * 1024:
        dst.unlink()
        raise ValueError(f"{NAME} is {size / 1e6:.1f} MB (> {SIZE_LIMIT_MB} MB); not published")
    man_path = pub / "manifest.json"
    man = json.loads(man_path.read_text())
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()  # noqa: E731
    entry = {"path": f"data/published/{NAME}", "source_path": "recreated by crashcommute.crashes_snapped",
             "source_manifest": "data/reports/crashes_snapped_verification.md", "bytes": size, "rows": len(points),
             "sha256": sha(dst), "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "phase": "5", "radius_m": snap.INTERSECTION_RADIUS_M,
             "base_inputs": {n: sha(pub / n) for n in ("segments.parquet", "intersections.parquet",
                                                       "segments_crashes.parquet", "intersections_crashes.parquet",
                                                       "hourly_crashes.parquet")},
             "verified": verification["table"].to_dict("records")}
    man["files"] = [f for f in man["files"] if f["path"] != entry["path"]] + [entry]
    man_path.write_text(json.dumps(man, indent=2) + "\n")
    return entry


REPORT = config.REPORTS_DIR / "crashes_snapped_verification.md"


def write_report(verification: dict, points: pd.DataFrame | None, entry: dict | None) -> None:
    from .report import _md
    lines = ["# Recreated crash assignment (`crashes_snapped`)", "",
             f"Generated {datetime.now(timezone.utc).isoformat(timespec='seconds')} by `python -m crashcommute.crashes_snapped`.",
             "", "The Phase 2a assignment (`snap.assign_crashes`, 25 m radius) was re-run on the Phase 1 crashes with "
             "the published `segments.parquet` and `intersections.parquet`, then re-aggregated with the Phase 2a "
             "aggregation code and compared exactly with the published aggregates.", "",
             _md(verification["table"]), "",
             f"**Result: {'verified' if verification['ok'] else 'NOT verified'}** "
             f"({verification['total']:,} crashes)."]
    if entry:
        lines += ["", f"Published `{entry['path']}`: {entry['rows']:,} crash points on surface elements "
                  f"(intersections and segments), {entry['bytes'] / 1e6:.1f} MB, sha256 `{entry['sha256'][:16]}...`. "
                  "Limited-access and unsnapped crashes are not included: they are not on matched route elements."]
    elif not verification["ok"]:
        lines += ["", "Nothing was published. Differences:", "", "```", json.dumps(verification["diffs"], indent=1,
                                                                                  default=str)[:4000], "```"]
    REPORT.write_text("\n".join(lines) + "\n")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--publish", action="store_true")
    a = p.parse_args(argv)
    snapped = recreate()
    v = verify(snapped)
    print(v["table"].to_string(index=False))
    entry, pts = None, None
    if a.publish and v["ok"]:
        pts = slim(snapped)
        entry = publish(pts, v)
        print(f"Published {entry['path']}: {entry['rows']:,} rows, {entry['bytes'] / 1e6:.1f} MB")
    write_report(v, pts, entry)
    if not v["ok"]:
        raise SystemExit("Verification failed: not published (see data/reports/crashes_snapped_verification.md)")


if __name__ == "__main__":
    main()
