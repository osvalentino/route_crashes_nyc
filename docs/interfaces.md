# Phase 2a handoff interfaces

Implementation contract for the `youni` branch. Changes to the shared analytical
decisions and final acceptance require review by both owners in the PR.

## Reproduce and identify a run

Activate `crashcommute`, generate Phase 1, then run:

```bash
python -m crashcommute.phase2a
```

The first run downloads the NYC drive network. Later runs reuse
`data/raw/osm_drive_nyc.graphml`. Use `--force-download` only when intentionally
replacing the graph. If a public Overpass node is unavailable, set `OVERPASS_URL`
to an alternative instance's API base URL (for example `/api` or `/api-na`) before running.
The selected endpoint and download time are recorded in the graph metadata.
`python -m crashcommute.phase2a --prepare-inputs` exports the two crash-only
inputs and review tables without OSM. This does not create a full-run manifest
or certify the network or snapping outputs.

Share the graph, its metadata, and the entire processed output set together.
`segment_id` and `node_id` only identify elements within that graph/build: never
join files from separate downloads. `data/reports/phase2a_manifest.json` records
file sizes and SHA-256 checksums, so recipients can check they have the same copy.
Keep large files in the team drive, with a date-stamped folder; add its location
to the phase log when uploaded. Raw and processed files remain gitignored.

## Output files

All spatial tables are GeoParquet in **EPSG:32618**, with distances and lengths in
metres. Latitude/longitude columns, when present, retain EPSG:4326 coordinates.

| File in `data/processed/` | Key / join | Contents |
| --- | --- | --- |
| `segments.parquet` | unique `segment_id`; `u`, `v` → `node_id` | Undirected consolidated road edges, `length_m`, OSM names/refs/classes, `name_norm`, `is_limited_access`, `la_corridor`, line geometry. Parallel carriageways can remain separate edges. |
| `intersections.parquet` | unique `node_id` | Consolidated graph nodes (including dead ends), incident `street_names`/`street_names_norm`, degree, `all_limited_access`, point geometry. Not every node is a multi-road intersection. |
| `crashes_snapped.parquet` | unique `collision_id` | Every Phase 1 retained crash, original point geometry, mode/people fields, `element_type`, nullable `element_id`, `outcome`, `distance_m`, `name_match`, `fallback_from_intersection`, `snap_x`, `snap_y`. |
| `segments_crashes.parquet` | unique `segment_id` | Segment attributes plus crash and people totals. |
| `intersections_crashes.parquet` | unique `node_id` | Node attributes plus crash and people totals. |
| `hourly_crashes.parquet` | `(element_type, element_id, mode, hour)` | Plain Parquet, long format, `count`; `element_type` is **`intersection` or `segment`**. Missing combinations mean zero. |
| `crashes_limited_access.parquet` | unique `collision_id` | Retained coordinate-bearing accidents set aside by on-street name, with `la_corridor`, `la_kind`, mode/people fields and point geometry. |
| `crashes_limited_access_nocoords.parquet` | unique `collision_id` | Plain Parquet: set-aside raw crashes rejected by coordinate filtering, with the same analytical fields and `coord_status`; no geometry. Disjoint from the previous file. |

In `crashes_snapped`, `element_type` is **`node`, `segment`, `limited_access`, or
`unsnapped`**. Join `node` to `intersections.node_id` and `segment` to
`segments.segment_id`. The latter two types have no element ID; never join these
null IDs or treat them as zero-count locations. `snap_x`/`snap_y` locate the assigned
element, not a corrected incident location.

## Counts and meaning

- Counts cover 2021–2025 and are **crashes**, not rates. They are not divided by
  traffic, time, population, or route length. Never label them personal risk.
- Modes: `walk`, `bike`, `bike_vehicle_any`, `drive_all`, `drive_injury`, `fatal`;
  walk/bike also have `_injury` and `_fatal`. `drive_fatal` aliases `fatal` in
  aggregate tables. Mode groups overlap; do not sum them.
- `drive_injury` means injury without a death. Injury-or-fatal driving crashes
  require `drive_injury + drive_fatal`. A walk/bike fatal crash means that the
  crash involved that mode and someone died, not necessarily that road user.
- People totals: `ped_*`, `cyc_*`, `mot_*`, `persons_*` for injured/killed.
  Cycling includes unattributed people when a micromobility vehicle was present;
  this is a proxy, not individual-level proof of vehicle assignment.
- `drive_all_YYYY`, `walk_YYYY`, `bike_YYYY` are annual counts, 2021 through 2025.
- Limited-access segment counts are **null**, not zero: corridor rates belong to
  Phase 2b. Ordinary elements with no assigned crashes have zero counts.
- Exactly-00:00 crashes have `time_unknown=True`. They remain in spatial totals
  but are excluded from hourly tables. Hourly totals therefore differ from
  spatial totals. `hour` is local recorded time, 0–23.

## Phase 2b and Phase 3 use

Phase 2b should combine both limited-access crash files by `la_corridor` and
report year/coordinate coverage. The shared classifier includes named bridges
used by pedestrians/cyclists as well as motorways: "limited access" here denotes
the analysis set-aside, not a claim that walking/cycling is forbidden.

Review `limited_access_names.csv`, `surface_names_review.csv`, and
`trunk_names_review.csv` under `data/reports/audit/` before finalizing corridor mappings.
An OSM motorway can have `is_limited_access=True` but a null `la_corridor` when no
alias matches; do not silently discard it. Summing both carriageways produces
road-edge kilometres, not necessarily corridor centreline kilometres. Phase 2b
must state and validate its denominator rather than assume this sum is correct.

Phase 3 may cluster Phase 1 injury/fatal points independently. Use the consistent
intersections file for names; account for the 2025 coordinate change and highway
reference-point stacks. Do not treat unsnapped crashes as nonexistent.

## Acceptance evidence

After the main pipeline, run `python -m crashcommute.phase2a_qa`. This reads the
saved files without API requests, verifies checksums and conservation again,
exports actual reassignment sensitivity for 15/20/25/30/40 metres, and generates
eight paired consolidation/snapping map windows. The thin notebook
`notebooks/02_network_and_snapping.ipynb` reads the saved evidence.

The detailed CSV and QA JSON outputs below are regenerated under the gitignored
`data/reports/audit/` folder and shared with the data package. The primary tracked
report is `data/reports/snapping_report.md`; there is no separate readiness report.

`network_corridor_inventory.csv` explicitly includes the null-corridor group;
`unmapped_limited_access_segments.csv` lists its individual IDs and lengths.
Unmapped ramp/mainline lengths must not silently enter a named-corridor rate.
Phase 2a supplies these exceptions for Phase 2b to choose a denominator policy;
it does not claim every ramp or mixed surface/freeway name has been resolved.
`crashes_unsnapped_audit.csv` is exported in the gitignored processed folder for
review; these incidents remain in `crashes_snapped.parquet` as `unsnapped`.

`snapping_report.md` reports node distances by year group, radius coverage,
outcomes, unmatched shares, and export validation. `phase2a_manifest.json` is
written only after validation passes. Automated checks cover one row per retained
collision, valid layer keys and geometry, assignment joins, disjoint set-asides,
and aggregate/hourly conservation. Passing them does not replace classification
review and visual checks at dense intersections, bridge approaches, service
roads, and off-street address stacks.
