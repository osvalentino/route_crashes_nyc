# Recreated crash assignment (`crashes_snapped`)

Generated 2026-11-20T03:44:27+00:00 by `python -m crashcommute.crashes_snapped`.

The Phase 2a assignment (`snap.assign_crashes`, 25 m radius) was re-run on the Phase 1 crashes with the published `segments.parquet` and `intersections.parquet`, then re-aggregated with the Phase 2a aggregation code and compared exactly with the published aggregates.

### Before tie reconciliation

| check | ok | detail |
|---|---|---|
| segments_crashes: element ids | **yes** | 83,133 elements |
| segments_crashes: 34 count columns |  | 120 elements differ in ['walk', 'walk_injury', 'walk_fatal', 'bike', 'bike_injury'] |
| intersections_crashes: element ids | **yes** | 47,223 elements |
| intersections_crashes: 34 count columns | **yes** | all equal |
| hourly_crashes |  | 416 rows differ |
| outcome node | **yes** | 219,222 (Phase 2a log 219,222) |
| outcome segment | **yes** | 180,276 (Phase 2a log 180,276) |
| outcome limited_access | **yes** | 47,770 (Phase 2a log 47,770) |
| outcome unsnapped | **yes** | 2,341 (Phase 2a log 2,341) |

### After tie reconciliation

4,681 segment-assigned crashes are exact distance ties (< 1e-06 m) between two or more segments. Only these may move. A 0/1 integer program per group of tied segments chose the split that reproduces the published counts exactly with the fewest moves: **128 crashes moved** (57 groups, 120 segments). Where several tied crashes are identical in every published count, which of them sits on which segment is not identifiable; the counts are exact.

| check | ok | detail |
|---|---|---|
| segments_crashes: element ids | **yes** | 83,133 elements |
| segments_crashes: 34 count columns | **yes** | all equal |
| intersections_crashes: element ids | **yes** | 47,223 elements |
| intersections_crashes: 34 count columns | **yes** | all equal |
| hourly_crashes | **yes** | 536,855 rows |
| outcome node | **yes** | 219,222 (Phase 2a log 219,222) |
| outcome segment | **yes** | 180,276 (Phase 2a log 180,276) |
| outcome limited_access | **yes** | 47,770 (Phase 2a log 47,770) |
| outcome unsnapped | **yes** | 2,341 (Phase 2a log 2,341) |

**Result: verified** (449,609 crashes).

Published `data/published/crashes_snapped.parquet`: 399,498 crash points on surface elements (intersections and segments), 10.6 MB, sha256 `440af49de1c0e852...`. Limited-access and unsnapped crashes are not included: they are not on matched route elements.
