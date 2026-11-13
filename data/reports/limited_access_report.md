# Phase 2b: named limited-access corridor crash densities

Generated 2026-11-13T18:01:07.145446+00:00. **61,720 unique named incidents**: 47,770 with usable coordinates and 13,950 recovered without them.

The outputs contain 63 geometry/name entries and 378 mode rows. 55 observed corridors have usable densities, covering 61,613 incidents (99.827% of this named input cohort). The 107 incidents in withheld entries are retained with reasons. 4 geometry-only entries have no named records; they are not assigned zero densities.

## Method and denominator

Combine the two Phase 2a inputs by unique collision ID, retaining source, original corridor name, year, modes and people counts. Laurelton Parkway merges into Belt Parkway because the cached OSM explicitly uses it as a mainline alt_name. Do not recover a generic interstate label by guessing which road it represents.

Lengths come from original cached OSM way geometries and structural bridge/tunnel names, clipped to the water-inclusive NYC boundary. Each distinct way/carriageway is counted once per corridor. Opposite carriageways are intentionally separate. The primary unit is **recorded crashes / mapped road-edge km / calendar year**, not centreline or route km and not traffic exposure. Named ramp incidents and named ramp ways are included; unnamed ramps have no invented corridor attribution. This is a reproducible named-road density, not a complete physical-corridor crash census.

A secondary `mainline_equivalent_km_proxy` counts one-way mainline lengths at half weight and two-way mainlines at full weight, excluding link ways. It is an approximate direction adjustment, not a measured centreline, and is **not** the default rate denominator. Bridge names may share mapped ways with their parent road; do not add corridor lengths or densities across such overlapping definitions.

## Calendar years and coverage

The study uses all five complete calendar years, 2021–2025, including zero-record years. The Phase 1 report has all 60 months and no flagged incomplete month. After restoring named coordinate-rejected records, low coordinate coverage is a diagnostic, not grounds to discard years. Divide observed counts by five calendar years, never by the number of years with positive counts; that would inflate sparse corridors. Completeness flags are screening heuristics, not proof that police reporting or road names are complete.

![Coordinate recovery](figures/phase2b_coverage.png)

## Largest densities among corridors with 100+ named incidents

| la_corridor | crashes | without_coords | road_edge_km | crashes_per_road_edge_km_year |
|---|---|---|---|---|
| VERRAZZANO NARROWS BRIDGE | 1,964 | 1,580 | 9.01 | 43.60 |
| BRONX WHITESTONE BRIDGE | 692 | 644 | 4.22 | 32.81 |
| CROSS BRONX EXPY | 3,188 | 396 | 22.72 | 28.06 |
| BROOKLYN BRIDGE | 446 | 344 | 3.54 | 25.19 |
| FDR DR | 3,784 | 363 | 30.33 | 24.95 |
| RFK TRIBOROUGH BRIDGE | 1,351 | 1,091 | 10.95 | 24.68 |
| BROOKLYN QUEENS EXPY | 4,937 | 554 | 40.02 | 24.67 |
| MAJOR DEEGAN EXPY | 3,244 | 423 | 26.80 | 24.21 |
| MACOMBS DAM BRIDGE | 172 | 83 | 1.53 | 22.55 |
| LONG ISLAND EXPY | 4,826 | 469 | 43.13 | 22.38 |
| WILLIS AVE BRIDGE | 159 | 120 | 1.46 | 21.78 |
| BELT PKWY | 7,906 | 742 | 80.15 | 19.73 |

The 100-record display filter improves readability and is not a statistical confidence threshold. No low-data scoring threshold is imposed here; Phase 4 owns that policy.

## Incidents retained without a usable rate

| la_corridor | crashes | rate_status |
|---|---|---|
| INTERSTATE (UNNAMED) | 7 | ambiguous_interstate |
| KOSCIUSZKO BRIDGE | 1 | no_mapped_geometry |
| SHERIDAN EXPY | 86 | surface_replacement_name_incomplete |
| SOUTHERN STATE PKWY | 13 | boundary_fragment |

A missing geometry or ambiguous label produces a null rate, never a zero. Sheridan Expressway is withheld because the current road is a surface boulevard and this input does not contain all boulevard-named incidents. A boundary-fragment guard also withholds a corridor when less than 100 m of road edges survive NYC clipping and that is less than 10% of its cached source-way length; this explicit screening rule prevents tiny city-edge slivers from generating extreme rates. Geometry-only corridors have no named-record rate rather than a misleading zero. Zero counts for a particular mode on an otherwise observed corridor remain observed zeros, not claims of safety.

## Validation and handoff

41/41 input/aggregation checks passed, including unique IDs, source accounting, complete annual grids, per-mode people totals and annual/period conservation. Exports were reopened and revalidated.

`data/processed/limited_access_rates.parquet`: one row per `(la_corridor, mode)`; `limited_access_yearly.parquet`: `(la_corridor, mode, year)`; `limited_access_corridors.parquet`: mapped corridor geometry and length diagnostics; `limited_access_crashes.parquet`: combined unique incident provenance. Detailed source-way and corridor review tables stay in gitignored `data/reports/audit/phase2b/`. `phase2b_manifest.json` records input/output hashes. See [interfaces](../../docs/interfaces.md).

Run `python -m crashcommute.phase2b` after Phase 2a. It uses local caches and makes no API requests. Counts and densities cannot establish personal risk. Walking/cycling counts refer to involved road users under the shared mode rules; drive-road geometry is not a mode-specific walking/cycling route length. Do not substitute these road-edge densities directly for route-km metrics or exposure-adjusted rates.

