# Phase 2a snapping report: street network, crash snapping, crash layers

Generated 2026-11-13T17:03:58+00:00 by `python -m crashcommute.phase2a`.

## OSM network (reproducibility)

- OSM download: **2026-11-13T16:50:59+00:00**, OSMnx **2.1.1**, `network_type="drive"`, polygon = union of NYC borough boundaries, water areas included (wh2p-dxnf).
- `segment_id` / `node_id` are stable only for this download (cached at `data/raw/osm_drive_nyc.graphml`). Re-downloading changes them.

| graph | nodes | edges | length_km |
|---|---|---|---|
| raw (directed, projected) | 55,508 | 139,634 | 16,192 |
| consolidated (15 m, dead_ends=True) | 47,223 | 125,983 | 16,348 |
| undirected (final) | 47,223 | 83,133 | 11,374 |

Total edge length change from consolidation: **0.958%** (guard: stop if it drops by more than 1%).

Layers: 83,133 segments (2,817 limited-access, 1188 km), 47,223 intersections.

## Limited-access crashes (set aside for Phase 2b)

47,770 kept crashes have a limited-access on-street name and were not snapped (`crashes_limited_access.parquet`). Another 13,950 raw rows without coordinates are limited-access (`crashes_limited_access_nocoords.parquet`).

| la_corridor | with_coords | without_coords | total | pct_without_coords |
|---|---|---|---|---|
| BELT PKWY | 6,723 | 727 | 7,450 | 9.80 |
| BROOKLYN QUEENS EXPY | 4,383 | 554 | 4,937 | 11.20 |
| LONG ISLAND EXPY | 4,357 | 469 | 4,826 | 9.70 |
| GRAND CENTRAL PKWY | 3,801 | 650 | 4,451 | 14.60 |
| FDR DR | 3,421 | 363 | 3,784 | 9.60 |
| MAJOR DEEGAN EXPY | 2,821 | 423 | 3,244 | 13.00 |
| CROSS BRONX EXPY | 2,792 | 396 | 3,188 | 12.40 |
| VAN WYCK EXPY | 2,625 | 517 | 3,142 | 16.50 |
| CROSS ISLAND PKWY | 2,776 | 293 | 3,069 | 9.50 |
| HENRY HUDSON PKWY | 1,889 | 260 | 2,149 | 12.10 |
| VERRAZZANO NARROWS BRIDGE | 384 | 1,580 | 1,964 | 80.40 |
| STATEN ISLAND EXPY | 1,467 | 440 | 1,907 | 23.10 |
| BRUCKNER EXPY | 1,577 | 249 | 1,826 | 13.60 |
| BRONX RIVER PKWY | 1,411 | 216 | 1,627 | 13.30 |
| RFK TRIBOROUGH BRIDGE | 260 | 1,091 | 1,351 | 80.80 |
| JACKIE ROBINSON PKWY | 1,168 | 82 | 1,250 | 6.60 |
| GOWANUS EXPY | 874 | 339 | 1,213 | 27.90 |
| HARLEM RIVER DR | 815 | 172 | 987 | 17.40 |
| HUTCHINSON RIVER PKWY | 553 | 433 | 986 | 43.90 |
| WHITESTONE EXPY | 651 | 202 | 853 | 23.70 |
| CLEARVIEW EXPY | 698 | 100 | 798 | 12.50 |
| BRONX WHITESTONE BRIDGE | 48 | 644 | 692 | 93.10 |
| WEST SHORE EXPY | 343 | 205 | 548 | 37.40 |
| THROGS NECK BRIDGE | 29 | 488 | 517 | 94.40 |
| WILLIAMSBURG BRIDGE | 100 | 409 | 509 | 80.40 |

Full name-classification review tables: `limited_access_names.csv`, `surface_names_review.csv`, and `trunk_names_review.csv` in `data/reports/audit/` (gitignored). These are classification inventories, not evidence of joint owner approval. Confirm corridor aliases and unmatched names before Phase 2b rates are finalized.

## Choosing R (intersection crash → node)

Distance from each intersection crash to the nearest candidate node:

| year_group | crashes | p50 | p75 | p90 | p95 | p97.5 | p99 | within_10m_pct | within_15m_pct | within_20m_pct | within_25m_pct | within_30m_pct | within_40m_pct | within_50m_pct |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| all | 224,536 | 1.10 | 2.50 | 11.20 | 16.70 | 23.90 | 40.90 | 88.60 | 93.90 | 96.50 | 97.60 | 98.30 | 99.00 | 99.20 |
| 2021-2024 | 175,747 | 1.10 | 2.50 | 11.00 | 16.60 | 23.10 | 39.00 | 88.70 | 94.00 | 96.60 | 97.80 | 98.50 | 99.00 | 99.30 |
| 2025 | 48,789 | 0.90 | 2.50 | 11.80 | 17.50 | 28.10 | 49.50 | 87.90 | 93.40 | 96.00 | 97.20 | 97.80 | 98.70 | 99.00 |

**R = 25 m.** Median distance from a node to its nearest neighbouring node is 76 m (10th percentile 37 m; 22.3% of nodes have a neighbour closer than 2R). The default 25 m is a conservative spatial tolerance, not a positional-accuracy estimate. Compare the 15/20/25/30/40/50 m coverage columns above separately for 2021–2024 and 2025. Nearby candidate nodes can overlap; matching on/cross names takes priority over distance. Unmatched intersections fall back to a named segment within 50 m, then a nearest segment within 25 m. Neither larger radii nor a name match establish that a parking-lot crash occurred on the public street. Inspect dense intersections and address stacks before changing the tolerance. This network and these counts describe recorded crashes, not personal risk or traffic-volume-adjusted rates.

## Export validation

| check | passed |
|---|---|
| one row per input collision | **yes** |
| segments: unique non-null IDs | **yes** |
| segments: valid projected geometry | **yes** |
| intersections: unique non-null IDs | **yes** |
| intersections: valid projected geometry | **yes** |
| positive segment lengths | **yes** |
| segment endpoints exist | **yes** |
| assigned IDs and distances present | **yes** |
| unassigned collisions have no element ID | **yes** |
| node: distances within tolerance | **yes** |
| segment_name_match: distances within tolerance | **yes** |
| segment_nearest: distances within tolerance | **yes** |
| node: assigned IDs exist | **yes** |
| segment: assigned IDs exist | **yes** |
| segments: aggregate keys match base layer | **yes** |
| intersections: aggregate keys match base layer | **yes** |
| no surface assignments to limited-access segments | **yes** |
| limited-access inputs unique and disjoint | **yes** |
| limited-access set-aside conserved | **yes** |
| limited-access counts are unknown, not zero | **yes** |
| walk: aggregate total conserved | **yes** |
| walk_injury: aggregate total conserved | **yes** |
| walk_fatal: aggregate total conserved | **yes** |
| bike: aggregate total conserved | **yes** |
| bike_injury: aggregate total conserved | **yes** |
| bike_fatal: aggregate total conserved | **yes** |
| bike_vehicle_any: aggregate total conserved | **yes** |
| drive_all: aggregate total conserved | **yes** |
| drive_injury: aggregate total conserved | **yes** |
| drive_fatal: aggregate total conserved | **yes** |
| fatal: aggregate total conserved | **yes** |
| ped_injured: people total conserved | **yes** |
| ped_killed: people total conserved | **yes** |
| cyc_injured: people total conserved | **yes** |
| cyc_killed: people total conserved | **yes** |
| mot_injured: people total conserved | **yes** |
| mot_killed: people total conserved | **yes** |
| persons_injured: people total conserved | **yes** |
| persons_killed: people total conserved | **yes** |
| node: counts agree for every element | **yes** |
| segment: counts agree for every element | **yes** |
| hourly values in range | **yes** |
| hourly keys unique | **yes** |
| hourly modes and types valid | **yes** |
| hourly IDs exist | **yes** |
| walk: hourly total excludes unknown times | **yes** |
| walk: hourly cells agree | **yes** |
| bike: hourly total excludes unknown times | **yes** |
| bike: hourly cells agree | **yes** |
| bike_vehicle_any: hourly total excludes unknown times | **yes** |
| bike_vehicle_any: hourly cells agree | **yes** |
| drive_all: hourly total excludes unknown times | **yes** |
| drive_all: hourly cells agree | **yes** |
| drive_injury: hourly total excludes unknown times | **yes** |
| drive_injury: hourly cells agree | **yes** |
| fatal: hourly total excludes unknown times | **yes** |
| fatal: hourly cells agree | **yes** |

Checksums and network provenance: `phase2a_manifest.json`. See `docs/interfaces.md` for keys, units and downstream joins.

## Outcomes

Counts:

| location_type | node | segment_name_match | segment_nearest | unsnapped | limited_access | total |
|---|---|---|---|---|---|---|
| address | 0 | 171,385 | 3,734 | 2,184 | 0 | 177,303 |
| intersection | 219,222 | 5,078 | 79 | 157 | 0 | 224,536 |
| limited_access | 0 | 0 | 0 | 0 | 47,770 | 47,770 |
| total | 219,222 | 176,463 | 3,813 | 2,341 | 47,770 | 449,609 |

Row %:

| location_type | node | segment_name_match | segment_nearest | unsnapped | limited_access | total |
|---|---|---|---|---|---|---|
| address | 0.00 | 96.70 | 2.10 | 1.20 | 0.00 | 100.00 |
| intersection | 97.60 | 2.30 | 0.00 | 0.10 | 0.00 | 100.00 |
| limited_access | 0.00 | 0.00 | 0.00 | 0.00 | 100.00 | 100.00 |
| total | 48.80 | 39.20 | 0.80 | 0.50 | 10.60 | 100.00 |

Accounting check (every kept crash counted exactly once): **passed**

| element_type | crashes | pct |
|---|---|---|
| node | 219,222 | 48.76 |
| segment | 180,276 | 40.10 |
| limited_access | 47,770 | 10.62 |
| unsnapped | 2,341 | 0.52 |
| total | 449,609 | 100.00 |

Name-match rates among assigned crashes:

| location_type | assigned | name_match_pct |
|---|---|---|
| address | 175,119 | 97.90 |
| intersection | 224,379 | 99.80 |
| intersection (node only) | 219,222 | 99.90 |

Unsnapped rates by type and year group:

| location_type | year_group | crashes | unsnapped | unsnapped_pct |
|---|---|---|---|---|
| address | 2021-2024 | 152,881 | 1,141 | 0.70 |
| address | 2025 | 24,422 | 1,043 | 4.30 |
| intersection | 2021-2024 | 175,747 | 122 | 0.10 |
| intersection | 2025 | 48,789 | 35 | 0.10 |

| address subtype | crashes | unsnapped_pct |
|---|---|---|
| on-street name only | 46,979 | 0.40 |
| building address only (off_street_name) | 130,324 | 1.50 |

Snap distance by outcome and year group (m):

| outcome | year_group | count | mean | 50% | 90% | max |
|---|---|---|---|---|---|---|
| node | 2021-2024 | 171,823 | 2.80 | 1.10 | 9.20 | 25.00 |
| node | 2025 | 47,399 | 2.70 | 0.90 | 9.60 | 25.00 |
| segment_name_match | 2021-2024 | 152,076 | 2.20 | 0.90 | 4.40 | 49.90 |
| segment_name_match | 2025 | 24,387 | 15.30 | 14.10 | 22.50 | 50.00 |
| segment_nearest | 2021-2024 | 3,466 | 3.50 | 1.30 | 12.60 | 24.90 |
| segment_nearest | 2025 | 347.00 | 14.80 | 14.60 | 22.40 | 24.90 |

## Top 10 intersections by mode

**walk**

| node_id | street_names | walk | drive_all | persons_injured | persons_killed |
|---|---|---|---|---|---|
| 17,265 | East Fordham Road & Webster Avenue | 26 | 83 | 64 | 0 |
| 34,660 | 108th Street & Horace Harding Expressway | 21 | 120 | 60 | 0 |
| 14,725 | University Avenue & West Fordham Road | 20 | 97 | 59 | 0 |
| 7,812 | Linden Boulevard & Pennsylvania Avenue | 20 | 180 | 144 | 2 |
| 15,153 | East 161st Street & Melrose Avenue | 19 | 62 | 61 | 1 |
| 1,137 | Delancey Street & Essex Street | 18 | 81 | 49 | 0 |
| 218 | 2nd Avenue & East 58th Street | 18 | 63 | 49 | 0 |
| 14,718 | East Fordham Road & Jerome Avenue & West Fordham Road | 18 | 73 | 58 | 2 |
| 5,237 | Broadway & Jefferson Street & Myrtle Avenue | 18 | 60 | 40 | 1 |
| 15,295 | East 149th Street & Morris Avenue | 18 | 71 | 45 | 1 |

**bike**

| node_id | street_names | bike | drive_all | persons_injured | persons_killed |
|---|---|---|---|---|---|
| 25,282 | 34th Avenue & 48th Street & Northern Boulevard | 24 | 60 | 50 | 1 |
| 1,131 | Chrystie Street & Delancey Street | 24 | 76 | 55 | 1 |
| 31,233 | Jackson Avenue & Northern Boulevard & Queens Boulevard & Queens Plaza South & Queensboro Plaza | 22 | 139 | 76 | 1 |
| 1,657 | Chrystie Street & Grand Street | 22 | 53 | 35 | 1 |
| 218 | 2nd Avenue & East 58th Street | 21 | 63 | 49 | 0 |
| 5,566 | Roebling Street & South 4th Street | 18 | 30 | 21 | 0 |
| 2,498 | 2nd Avenue & East 60th Street | 17 | 76 | 32 | 0 |
| 2,212 | 65th Street Transverse & Central Park West & West 65th Street | 16 | 36 | 32 | 0 |
| 9,582 | Borinquen Place & Grand Street & Hooper Street & Union Avenue | 16 | 49 | 35 | 1 |
| 30,450 | 33rd Street & Northern Boulevard | 16 | 34 | 31 | 0 |

**drive_injury**

| node_id | street_names | drive_injury | drive_all | persons_injured | persons_killed |
|---|---|---|---|---|---|
| 4,293 | Atlantic Avenue & Pennsylvania Avenue | 96 | 216 | 144 | 0 |
| 18,171 | Bruckner Boulevard & Leggett Avenue | 95 | 178 | 165 | 1 |
| 7,812 | Linden Boulevard & Pennsylvania Avenue | 88 | 180 | 144 | 2 |
| 14,737 | Exterior Street & West Fordham Road | 77 | 183 | 117 | 0 |
| 18,553 | Bruckner Boulevard & Longwood Avenue | 75 | 156 | 138 | 0 |
| 14,331 | Bruckner Boulevard & East 138th Street | 74 | 161 | 109 | 0 |
| 4,115 | Atlantic Avenue & Logan Street | 74 | 150 | 99 | 0 |
| 14,051 | Bruckner Boulevard & Hunts Point Avenue | 66 | 195 | 101 | 0 |
| 4,292 | Bushwick Avenue & Jackie Robinson Parkway & Jamaica Avenue & Marginal Street West & Pennsylvania Avenue | 64 | 174 | 97 | 0 |
| 31,233 | Jackson Avenue & Northern Boulevard & Queens Boulevard & Queens Plaza South & Queensboro Plaza | 63 | 139 | 76 | 1 |

## Top 10 segments by mode

**walk**

| segment_id | name | walk | drive_all | persons_injured | persons_killed | length_m |
|---|---|---|---|---|---|---|
| 82,032 | Gateway Drive | 19 | 106 | 41 | 0 | 793.00 |
| 4,456 | West 125th Street | 17 | 101 | 56 | 0 | 275.00 |
| 17,977 | Eastern Parkway | 14 | 51 | 26 | 1 | 236.00 |
| 4,898 | West 125th Street | 14 | 100 | 63 | 0 | 311.00 |
| 4,331 | West 145th Street | 13 | 75 | 44 | 0 | 275.00 |
| 4,272 | East 42nd Street | 13 | 49 | 33 | 1 | 313.00 |
| 30,912 | East 149th Street | 12 | 70 | 54 | 1 | 286.00 |
| 10,756 | 3rd Avenue | 12 | 47 | 22 | 0 | 75.00 |
| 12,338 | Flushing Avenue | 12 | 78 | 45 | 1 | 248.00 |
| 12,267 | Eastern Parkway | 12 | 49 | 23 | 0 | 237.00 |

**bike**

| segment_id | name | bike | drive_all | persons_injured | persons_killed | length_m |
|---|---|---|---|---|---|---|
| 4,898 | West 125th Street | 17 | 100 | 63 | 0 | 311.00 |
| 4,456 | West 125th Street | 16 | 101 | 56 | 0 | 275.00 |
| 4,416 | West 116th Street | 14 | 61 | 34 | 0 | 283.00 |
| 5,520 | West 125th Street | 14 | 69 | 39 | 0 | 273.00 |
| 9,568 | Fulton Street | 14 | 61 | 39 | 0 | 138.00 |
| 528 | Central Park South | 12 | 39 | 23 | 0 | 165.00 |
| 12,338 | Flushing Avenue | 12 | 78 | 45 | 1 | 248.00 |
| 5,132 | West 34th Street | 12 | 60 | 32 | 0 | 276.00 |
| 3,296 | West 14th Street | 11 | 20 | 23 | 0 | 272.00 |
| 4,324 | West 145th Street | 11 | 58 | 34 | 0 | 272.00 |

**drive_injury**

| segment_id | name | drive_injury | drive_all | persons_injured | persons_killed | length_m |
|---|---|---|---|---|---|---|
| 4,898 | West 125th Street | 53 | 100 | 63 | 0 | 311.00 |
| 32,650 | Jerome Avenue | 53 | 115 | 74 | 1 | 60.00 |
| 27,747 | East Gun Hill Road | 51 | 91 | 82 | 0 | 57.00 |
| 4,456 | West 125th Street | 47 | 101 | 56 | 0 | 275.00 |
| 34,858 | Southern Boulevard | 46 | 90 | 58 | 0 | 97.00 |
| 17,982 | Eastern Parkway | 43 | 77 | 68 | 0 | 238.00 |
| 30,912 | East 149th Street | 40 | 70 | 54 | 1 | 286.00 |
| 12,338 | Flushing Avenue | 37 | 78 | 45 | 1 | 248.00 |
| 28,643 | Webster Avenue | 37 | 80 | 48 | 0 | 1,988 |
| 17,996 | Buffalo Avenue | 36 | 76 | 46 | 0 | 111.00 |

## QA evidence and limitations

Independent read-back: 11 artifact checksums and 57 data invariants passed.

### Actual radius sensitivity

| radius_m | intersection_to_node_pct | changed_from_25m | different_node_from_25m | unsnapped |
|---|---|---|---|---|
| 15 | 93.90 | 8,634 | 246 | 2,341 |
| 20 | 96.50 | 2,626 | 88 | 2,341 |
| 25 | 97.63 | 0 | 0 | 2,341 |
| 30 | 98.32 | 1,793 | 250 | 2,341 |
| 40 | 98.96 | 3,609 | 628 | 2,339 |

Retain 25 m: compared with 20 m it recovers additional intersection assignments; 30 m adds less coverage, changes existing node IDs, and does not reduce unmatched incidents in this run. A larger radius is not proof of a more accurate assignment.

### Visual checks

Eight paired map windows inspected on 2026-11-13; regenerated figures are byte-identical to the reviewed versions. No gross cross-block jumps observed in these spot-checks.

| site | crashes | unsnapped |
|---|---|---|
| Times Square — dense streets | 721 | 1 |
| Queens Plaza — bridge approaches | 444 | 0 |
| Atlantic / Flatbush — complex junction | 879 | 0 |
| Fordham / Webster — Bronx junction | 667 | 0 |
| Belt / Ocean — service road and motorway | 182 | 0 |
| St George — Staten Island | 182 | 24 |
| Food Center Drive — off-street addresses | 33 | 33 |
| Brooklyn Bridge Blvd — surface approach | 494 | 0 |

![Snapping checks](figures/phase2a_snap_checks.png)

![Consolidation checks](figures/phase2a_consolidation_checks.png)

Food Center Drive and ferry-site points can reasonably remain unmatched because the drive graph excludes private/service roads and pedestrian-only facilities. All unmatched incidents are retained, not silently dropped. These eight windows are spot-checks rather than ground-truth validation of the entire city.

### Name review and downstream limits

Henry Hudson Parkway East/West and Brooklyn Bridge Boulevard remain surface roads despite nearby motorway/bridge aliases. In the downloaded OSM snapshot, named Shore Parkway ways are surface roads while the motorway is Belt Parkway. Mosholu Parkway has both primary and motorway sections: do not combine them solely by name.

This run has 1,613 unmapped limited-access segments (426.222 road-edge km), predominantly ramps. Unmapped motorway links and mainlines are explicitly inventoried in `data/reports/audit/`; do not silently allocate them to a named corridor or treat missing counts as zero. Phase 2b must choose its length denominator explicitly: road-edge km can include separate carriageways and are not centreline km.

The graph represents current OSM rather than historical 2021–2025 roads. Geocoding changes, non-random missing coordinates on bridges/highways, off-street locations and micromobility injury proxies remain limitations. Counts describe recorded crashes, not personal risk or exposure-adjusted rates.

### Reproduce and share

Run `python -m crashcommute.phase2a`, then `python -m crashcommute.phase2a_qa`. The latter recreates the ignored audit tables/JSON and the two figures without API requests. The saved notebook reads these results. Keep `phase2a_manifest.json` with the matching data/graph; see [interfaces](../../docs/interfaces.md) for joins, units and handoff requirements. Large datasets and the local tar.gz handoff package are shared separately, not committed to Git. Team PR review/merge is separate from technical validation.
