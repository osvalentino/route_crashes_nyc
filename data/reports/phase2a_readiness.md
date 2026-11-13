# Phase 2a readiness — 2026-11-13

**Status: code fixes and offline integration verified; citywide acceptance incomplete.**

## Verified changes

- Fixed address parsing before normalization, preserving numbered streets and
  Queens hyphenated house numbers. Examples: `350 5 AVENUE` → `5 AVE` and
  `110-00 37 AVENUE` → `37 AVE`. On the local retained Phase 1 table, 26,240
  addresses previously reduced to a bare street type; the corrected parser
  reduces zero addresses to a bare street type. This verifies parsing, not
  citywide assignment accuracy.
- Added a regression where the correct numbered street within 50 m must be
  preferred over a nearer differently named segment.
- Read-only runs now compute the complete limited-access handoff without writing.
- Equal name/distance candidates resolve by element ID for reproducible ties.
- Export validation fails on missing/duplicate IDs, out-of-network assignments,
  invalid layer geometry, out-of-tolerance assignments, lost crash/people totals,
  overlapping limited-access inputs, and hourly conservation failures.
- Added an offline integration test using actual OSMnx consolidation and graph
  conversion, then real snapping, aggregation, Parquet round-trip and export.
- Added retry coverage for interrupted HTTP response bodies. Removed the pandas
  `dayofweek` deprecation. Overpass requests now identify the project and allow a
  configured endpoint. Failures provide a resumable next step.

## Actual crash-only outputs

From 487,929 raw rows and 449,609 retained crashes:

| Input | Rows |
| --- | ---: |
| `crashes_limited_access.parquet` | 47,772 |
| `crashes_limited_access_nocoords.parquet` | 13,954 |

The files cover 54 named corridors. Their collision IDs are unique and disjoint.
They are prepared inputs, not corridor rates. The classified-name inventory has
472 distinct raw names; the surface review inventory has 157 names. Both include
coordinate-bearing and rejected raw records.

Reproduce these inputs:

```bash
conda activate crashcommute
python -m crashcommute.phase2a --prepare-inputs
```

## Remaining acceptance work

The default public Overpass service returned HTTP 406/502 during this session.
The alternative `overpass.private.coffee` service waited on its status endpoint
and ultimately timed out at 180 seconds. No complete citywide graph was received.
No shared graph was found in the connected Drive searches, and Youni confirmed
that no team cache had been provided. No full-city snapping result, radius
selection from actual node distances, or visual acceptance is claimed.

When the service is available:

```bash
python -m crashcommute.phase2a
```

Or set `OVERPASS_URL=https://overpass.private.coffee/api` for an alternative.
Successful export creates `snapping_report.md` and `phase2a_manifest.json`.
Review the 15–50 m distance coverage by year group, node spacing, unmatched
rates, conservation checks, and top elements before accepting the default 25 m.
Use the existing `plot_consolidation_check` and `plot_snap_map` helpers at dense
intersections, bridge approaches, service roads, and off-street address stacks.

The classification review is also still open. In particular, `SHORE PARKWAY`
(424 raw records) and `SHORE PKWY` (90) are currently surface/unmatched; review
whether these refer to the Belt corridor or its service roads. `MOSHOLU PARKWAY`
(269) and `MOSHOLU PKWY` (43) need segment-specific review because the corridor
has different road contexts. Do not reclassify every such name automatically.
Confirm aliases with both owners before finalizing Phase 2b denominators/rates.

See [interfaces](../../docs/interfaces.md) for the handoff schema. Share the
same cached graph and processed set together; do not mix node/segment IDs across
downloads. The code and documentation are ready for review; this phase is not
yet certified as fully delivered.
