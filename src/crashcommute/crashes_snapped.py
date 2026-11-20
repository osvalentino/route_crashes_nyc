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


# --------------------------------------------------------------------------- #
# Tie reconciliation (Phase 5 part 3)
# --------------------------------------------------------------------------- #
TIE_TOL_M = 1e-6   # "exact" tie: candidate distances equal to within a micrometre


class ReconcileError(ValueError):
    """No assignment of the exact-tie crashes reproduces the published aggregates."""


def find_ties(snapped: pd.DataFrame, segments: gpd.GeoDataFrame) -> pd.DataFrame:
    """Segment-assigned crashes whose best candidates under the Phase 2a rule are exact distance ties.

    Same stages as ``snap.snap_to_segments``: crashes assigned by name match compare only name-matching
    segments within the name radius; crashes assigned as nearest compare all segments within 25 m.
    Returns one row per crash with ``options`` (tuple of tied segment_ids, current one included).
    """
    on_seg = snapped[snapped["element_type"].eq("segment")]
    segs = segments[~segments["is_limited_access"].astype(bool)].reset_index(drop=True)
    ci, si = segs.sindex.query(on_seg.geometry, predicate="dwithin", distance=snap.SEGMENT_NAME_RADIUS_M)
    dist = np.asarray(on_seg.geometry.values[ci].distance(segs.geometry.values[si]))
    sets = snap._name_sets(segs["name_norm"]).to_numpy()[si]
    street = on_seg["match_street"].to_numpy()[ci]
    alt = on_seg["cross_norm"].to_numpy()[ci]
    use_alt = on_seg["fallback_from_intersection"].to_numpy()[ci].astype(bool)
    match = np.array([(st in ss) or (ua and (a in ss)) for st, a, ua, ss in zip(street, alt, use_alt, sets)])
    named_stage = on_seg["outcome"].to_numpy()[ci] == "segment_name_match"
    keep = np.where(named_stage, match, dist <= snap.SEGMENT_NEAREST_RADIUS_M)
    cand = pd.DataFrame({"ci": ci[keep], "segment_id": segs["segment_id"].to_numpy()[si][keep], "dist": dist[keep]})
    cand["dmin"] = cand.groupby("ci")["dist"].transform("min")
    tied = cand[cand["dist"] <= cand["dmin"] + TIE_TOL_M]
    opts = tied.groupby("ci")["segment_id"].apply(lambda x: tuple(sorted(int(v) for v in x)))
    opts = opts[opts.map(len) > 1]
    out = pd.DataFrame({"row": on_seg.index[opts.index.to_numpy()], "options": opts.to_numpy()})
    out["current"] = on_seg.loc[out["row"], "element_id"].astype("int64").to_numpy()
    assert all(c in o for c, o in zip(out["current"], out["options"]))
    return out.set_index("row")


def _crash_vectors(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Per-crash contribution to every published segment count column and hourly cell."""
    f = aggregate._with_flags(df)
    cols = {}
    for c in aggregate.COUNT_MODES:
        cols[c] = f[c].astype(int)
    for m in aggregate.YEAR_MODES:
        for y in aggregate.YEARS:
            cols[f"{m}_{y}"] = (f[m].astype(bool) & f["year"].astype(int).eq(y)).astype(int)
    for c in modes.PERSON_COLS:
        cols[c] = f[c].astype(int)
    known = ~f["time_unknown"].astype(bool)
    for m in aggregate.HOURLY_MODES:
        for h in range(24):
            cols[f"h_{m}_{h}"] = (f[m].astype(bool) & known & f["hour"].astype(int).eq(h)).astype(int)
    v = pd.DataFrame(cols, index=df.index)
    return v, list(v.columns)


def _targets(seg_ids, published_segments: pd.DataFrame, published_hourly: pd.DataFrame, cols) -> pd.DataFrame:
    t = published_segments.set_index("segment_id").reindex(seg_ids)
    out = pd.DataFrame(index=seg_ids, columns=cols, dtype="float64")
    for c in cols:
        if not c.startswith("h_"):
            out[c] = t[c].astype("float64").fillna(0).to_numpy()
    h = published_hourly[published_hourly["element_type"].eq("segment") & published_hourly["element_id"].isin(seg_ids)]
    piv = h.pivot_table(index="element_id", columns=["mode", "hour"], values="count", aggfunc="sum", fill_value=0)
    for m in aggregate.HOURLY_MODES:
        for hr in range(24):
            key = (m, hr)
            out[f"h_{m}_{hr}"] = piv[key].reindex(seg_ids).fillna(0).to_numpy() if key in piv.columns else 0.0
    return out


def reconcile(snapped: pd.DataFrame, segments: gpd.GeoDataFrame | None = None,
              published_segments: pd.DataFrame | None = None,
              published_hourly: pd.DataFrame | None = None) -> tuple[pd.DataFrame, dict]:
    """Reassign exact-tie crashes so per-segment and hourly counts equal the published tables.

    Only crashes that are exact distance ties (``find_ties``) may move, and only to one of their tied
    segments. The split is found with a 0/1 integer program per connected group of tied segments,
    minimising the number of moved crashes. Raises :class:`ReconcileError` if no exact match exists.
    """
    from scipy.optimize import Bounds, LinearConstraint, milp

    pub = config.PUBLISHED_DIR
    segments = segments if segments is not None else gpd.read_parquet(pub / "segments.parquet")
    published_segments = (published_segments if published_segments is not None
                          else gpd.read_parquet(pub / "segments_crashes.parquet"))
    published_hourly = published_hourly if published_hourly is not None else pd.read_parquet(pub / "hourly_crashes.parquet")
    ties = find_ties(snapped, segments)
    on_seg = snapped[snapped["element_type"].eq("segment")]
    vec, cols = _crash_vectors(on_seg)
    cur = on_seg["element_id"].astype("int64")
    mine = vec.groupby(cur.to_numpy()).sum()
    tgt_all = _targets(sorted(set(cur) | set(published_segments["segment_id"])), published_segments,
                       published_hourly, cols)
    diff = mine.reindex(tgt_all.index, fill_value=0).sub(tgt_all, fill_value=0)
    bad = set(diff.index[(diff != 0).any(axis=1)])
    # Connected groups of segments linked by tie crashes.
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for opts in ties["options"]:
        for o in opts[1:]:
            parent[find(o)] = find(opts[0])
    groups = {}
    for row, opts in ties["options"].items():
        groups.setdefault(find(opts[0]), []).append(row)
    out = snapped.copy()
    moved, used_groups = [], 0
    unresolved = set(bad)
    for root, rows in groups.items():
        segs_g = sorted({s for r in rows for s in ties.at[r, "options"]})
        if not set(segs_g) & bad:
            continue
        used_groups += 1
        unresolved -= set(segs_g)
        movable = set(rows)
        fixed = vec.loc[cur.index.isin(cur.index[cur.isin(segs_g)]) & ~vec.index.isin(movable)]
        base = fixed.groupby(cur.loc[fixed.index].to_numpy()).sum().reindex(segs_g, fill_value=0)
        need = tgt_all.loc[segs_g] - base
        var = [(r, s) for r in rows for s in ties.at[r, "options"]]
        n = len(var)
        A, lb, ub = [], [], []
        for r in rows:  # each crash on exactly one of its tied segments
            A.append([1.0 if v[0] == r else 0.0 for v in var]); lb.append(1); ub.append(1)
        V = vec.loc[[v[0] for v in var], cols].to_numpy(dtype=float)
        for s in segs_g:
            on_s = np.array([v[1] == s for v in var], dtype=float)
            for k, c in enumerate(cols):
                A.append(list(on_s * V[:, k])); lb.append(need.at[s, c]); ub.append(need.at[s, c])
        cost = np.array([0.0 if s == ties.at[r, "current"] else 1.0 for r, s in var])
        res = milp(cost, constraints=LinearConstraint(np.array(A), lb, ub), integrality=np.ones(n),
                   bounds=Bounds(0, 1))
        if not res.success:
            raise ReconcileError(f"No exact split for tie group with segments {segs_g}: {res.message}")
        x = np.round(res.x).astype(int)
        for (r, s), on in zip(var, x):
            if on and s != ties.at[r, "current"]:
                moved.append({"row": r, "collision_id": out.at[r, "collision_id"], "from": int(ties.at[r, "current"]),
                              "to": int(s)})
                out.at[r, "element_id"] = s
    if unresolved:
        raise ReconcileError(f"{len(unresolved)} mismatched segments are not linked by exact ties: "
                             f"{sorted(unresolved)[:20]}")
    # Keep the drawn snap point on the new segment.
    if moved:
        idx = [m["row"] for m in moved]
        lines = segments.set_index("segment_id").geometry.loc[out.loc[idx, "element_id"].astype("int64").to_numpy()]
        proj = lines.values.interpolate(lines.values.project(out.loc[idx].geometry.values))
        out.loc[idx, "snap_x"] = proj.x
        out.loc[idx, "snap_y"] = proj.y
    info = {"exact_ties": int(len(ties)), "tie_groups_used": used_groups, "mismatched_segments": len(bad),
            "moved": len(moved), "moves": moved, "tolerance_m": TIE_TOL_M}
    return out, info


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


def publish(points: pd.DataFrame, verification: dict, ties: dict | None = None) -> dict:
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
             "verified": verification["table"].to_dict("records"),
             "ties": None if ties is None else {
                 "note": ("Crashes exactly equidistant (< 1e-6 m) from two or more segments under the Phase 2a rule "
                          "(sitting on a shared segment endpoint) were assigned to the tied segment that reproduces "
                          "the published segment and hourly counts exactly (0/1 integer program, fewest moves). "
                          "No other crash was moved."),
                 "exact_ties": ties["exact_ties"], "moved": ties["moved"], "tolerance_m": ties["tolerance_m"]}}
    man["files"] = [f for f in man["files"] if f["path"] != entry["path"]] + [entry]
    man_path.write_text(json.dumps(man, indent=2) + "\n")
    return entry


REPORT = config.REPORTS_DIR / "crashes_snapped_verification.md"


def write_report(verification: dict, points: pd.DataFrame | None, entry: dict | None,
                 raw_verification: dict | None = None, ties: dict | None = None) -> None:
    from .report import _md
    lines = ["# Recreated crash assignment (`crashes_snapped`)", "",
             f"Generated {datetime.now(timezone.utc).isoformat(timespec='seconds')} by `python -m crashcommute.crashes_snapped`.",
             "", "The Phase 2a assignment (`snap.assign_crashes`, 25 m radius) was re-run on the Phase 1 crashes with "
             "the published `segments.parquet` and `intersections.parquet`, then re-aggregated with the Phase 2a "
             "aggregation code and compared exactly with the published aggregates.", "",
             *(["### Before tie reconciliation", "", _md(raw_verification["table"]), "",
                "### After tie reconciliation", "",
                f"{ties['exact_ties']:,} segment-assigned crashes are exact distance ties (< {ties['tolerance_m']:g} m) "
                f"between two or more segments. Only these may move. A 0/1 integer program per group of tied segments "
                f"chose the split that reproduces the published counts exactly with the fewest moves: "
                f"**{ties['moved']} crashes moved** ({ties['tie_groups_used']} groups, "
                f"{ties['mismatched_segments']} segments). Where several tied crashes are identical in every "
                "published count, which of them sits on which segment is not identifiable; the counts are exact.", ""]
               if ties else []),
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
    raw = verify(snapped)
    v, ties = raw, None
    if not raw["ok"]:
        try:
            snapped, ties = reconcile(snapped)
        except ReconcileError as exc:
            write_report(raw, None, None)
            raise SystemExit(f"Tie reconciliation failed: {exc}")
        v = verify(snapped)
    print(v["table"].to_string(index=False))
    entry, pts = None, None
    if a.publish and v["ok"]:
        pts = slim(snapped)
        entry = publish(pts, v, ties)
        print(f"Published {entry['path']}: {entry['rows']:,} rows, {entry['bytes'] / 1e6:.1f} MB")
    write_report(v, pts, entry, raw_verification=raw if ties else None, ties=ties)
    if not v["ok"]:
        raise SystemExit("Verification failed: not published (see data/reports/crashes_snapped_verification.md)")


if __name__ == "__main__":
    main()
