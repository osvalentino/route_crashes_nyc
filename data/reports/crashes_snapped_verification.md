# Recreated crash assignment (`crashes_snapped`)

Generated 2026-11-20T01:24:19+00:00 by `python -m crashcommute.crashes_snapped`.

The Phase 2a assignment (`snap.assign_crashes`, 25 m radius) was re-run on the Phase 1 crashes with the published `segments.parquet` and `intersections.parquet`, then re-aggregated with the Phase 2a aggregation code and compared exactly with the published aggregates.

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

**Result: NOT verified** (449,609 crashes).

Nothing was published. Differences:

```
{
 "segments_crashes": [
  79,
  82,
  290,
  301,
  988,
  1691,
  2139,
  2144,
  2174,
  2266,
  2268,
  2355,
  2358,
  2394,
  2401,
  2447,
  2451,
  2480,
  2713,
  2718,
  2721,
  2723,
  2728,
  2928,
  2978,
  2984,
  3428,
  3433,
  3815,
  3816,
  3818,
  3821,
  5040,
  5045,
  5095,
  5099,
  5372,
  6297,
  6429,
  6484,
  6507,
  6941,
  6999,
  7001,
  9525,
  9531,
  9963,
  9965,
  10065,
  10068
 ],
 "hourly_crashes": [
  {
   "element_type": "segment",
   "element_id": 79,
   "mode": "walk",
   "hour": 17,
   "mine": 2.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 10716,
   "mode": "walk",
   "hour": 13,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 10733,
   "mode": "walk",
   "hour": 15,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 10733,
   "mode": "walk",
   "hour": 18,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 25027,
   "mode": "walk",
   "hour": 19,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 45050,
   "mode": "walk",
   "hour": 15,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 46259,
   "mode": "walk",
   "hour": 11,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 53860,
   "mode": "walk",
   "hour": 14,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 55058,
   "mode": "walk",
   "hour": 11,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 58663,
   "mode": "walk",
   "hour": 12,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 61563,
   "mode": "walk",
   "hour": 20,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 67563,
   "mode": "walk",
   "hour": 17,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 2266,
   "mode": "bike",
   "hour": 13,
   "mine": 2.0,
   "published": 1.0
  },
  {
   "element_type": "segment",
   "element_id": 2266,
   "mode": "bike",
   "hour": 15,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 2266,
   "mode": "bike",
   "hour": 18,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 2266,
   "mode": "bike",
   "hour": 21,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 2451,
   "mode": "bike",
   "hour": 14,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 2451,
   "mode": "bike",
   "hour": 16,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 2451,
   "mode": "bike",
   "hour": 21,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 2480,
   "mode": "bike",
   "hour": 22,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 2713,
   "mode": "bike",
   "hour": 12,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 2713,
   "mode": "bike",
   "hour": 14,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 6507,
   "mode": "bike",
   "hour": 19,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 10414,
   "mode": "bike",
   "hour": 15,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 45050,
   "mode": "bike",
   "hour": 17,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 2266,
   "mode": "bike_vehicle_any",
   "hour": 15,
   "mine": 1.0,
   "published": 0.0
  },
  {
   "element_type": "segment",
   "element_id": 2266,
   "mode": "bike_vehicle_any",
   "hour": 18
```

## Diagnosis (Nov 20)

- Intersections (47,223), the four outcome totals and all limited-access/unsnapped assignments match exactly.
- 120 surface segments differ; every column's deltas sum to zero, so **128 crashes moved between
  neighbouring segments** (for example adjacent Broadway blocks). No limited-access segment differs.
- The 488 crashes now on those segments include 243 that are **exactly equidistant (< 1e-6 m) from two
  same-named segments** (crash points sitting on a shared segment endpoint). The tie-break in
  `snap.snap_to_segments` (distance, then `segment_id`) is the same code that built Phase 2a
  (introduced in commit 5be7c76, before the final build fcc27aa). The likely cause is floating-point
  noise in the distance computation on the original machine, which decided some of these ties by distance
  instead of by `segment_id`.
- The 416 differing hourly rows are the same 128 crashes.

Options (not decided here): (a) Youni publishes the original `crashes_snapped.parquet` from the Phase 2a
build (its checksum is in `data/reports/phase2a_manifest.json`); (b) adopt this deterministic
re-assignment and republish the segment aggregates and hourly table from it (changes 120 segments by
128 crashes, and every downstream table that reads them); (c) round distances before the tie-break
(still a change to Phase 2a). Until then `RouteScore.crash_points` stays null.
