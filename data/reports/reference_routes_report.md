# Phase 4: reference routes, percentiles and the low-data threshold

Generated 2026-11-18T05:05:54+00:00 (notebook 06). Reference routes: ORS primary routes between random intersections (seed 5500), scored with `score.score_line`. Counts are recorded crashes, not personal risk.

**Status: provisional.** Target 200 routes per mode while the ORS key allows 200 requests/day; top up daily with `python -m crashcommute.reference` (resumable, cached).

## Sampling

| attempts | live_requests | cached_routes | unroutable | known_failures | outside_bins | no_destination | stop_reason | ors_remaining_after_sampling |
|---|---|---|---|---|---|---|---|---|
| 158 | 160 | 0 | 0 | 0 | 7 | 0 | request budget (160) reached | 31 |

## Routes and eligible routes per mode and length bin

Eligible = `coverage_share >= 0.5` and not `low_data` (which includes the crash-count rule below).

| mode | bin | routes | coverage_ok | eligible |
|---|---|---|---|---|
| bike | 1-3 km | 10 | 10 | 7 |
| bike | 3-5 km | 10 | 10 | 9 |
| bike | 5-8 km | 11 | 11 | 10 |
| bike | 8-12 km | 10 | 9 | 9 |
| bike | 12-20 km | 9 | 8 | 8 |
| drive | 2-5 km | 10 | 10 | 10 |
| drive | 5-10 km | 10 | 10 | 10 |
| drive | 10-15 km | 9 | 9 | 9 |
| drive | 15-25 km | 12 | 12 | 12 |
| drive | 25-40 km | 9 | 9 | 9 |
| walk | 0.5-1 km | 12 | 12 | 6 |
| walk | 1-2 km | 14 | 13 | 9 |
| walk | 2-3 km | 12 | 12 | 10 |
| walk | 3-5 km | 12 | 12 | 11 |

## Low-data crash-count threshold

Share of reference routes with coverage >= 0.5 that each candidate minimum primary-mode crash count would flag (Poisson relative error of a count n is about 1/sqrt(n)):

| mode | min_crashes | routes_with_coverage | flagged | flagged_pct | rel_error_at_threshold |
|---|---|---|---|---|---|
| bike | 1 | 48 | 0 | 0.00 | 1.00 |
| bike | 3 | 48 | 4 | 8.30 | 0.58 |
| bike | 5 | 48 | 5 | 10.40 | 0.45 |
| bike | 10 | 48 | 10 | 20.80 | 0.32 |
| drive | 1 | 50 | 0 | 0.00 | 1.00 |
| drive | 3 | 50 | 0 | 0.00 | 0.58 |
| drive | 5 | 50 | 0 | 0.00 | 0.45 |
| drive | 10 | 50 | 0 | 0.00 | 0.32 |
| walk | 1 | 49 | 1 | 2.00 | 1.00 |
| walk | 3 | 49 | 6 | 12.20 | 0.58 |
| walk | 5 | 49 | 13 | 26.50 | 0.45 |
| walk | 10 | 49 | 20 | 40.80 | 0.32 |

Chosen: **5 crashes** (Poisson relative error ~45%). Fewer than 5 recorded crashes leaves the per-km rate mostly noise; 5 flags about a quarter of covered walk routes, a tenth of bike routes and no drive routes.

## Percentile table (merged bins)

| mode | bin | source_bins | merged | n_eligible | n_routes_mode | provisional |
|---|---|---|---|---|---|---|
| walk | 0.5-5 km | 0.5-1 km,1-2 km,2-3 km,3-5 km | **yes** | 36 | 50 | **yes** |
| bike | 1-20 km | 1-3 km,3-5 km,5-8 km,8-12 km,12-20 km | **yes** | 43 | 50 | **yes** |
| drive | 2-40 km | 2-5 km,5-10 km,10-15 km,15-25 km,25-40 km | **yes** | 50 | 50 | **yes** |

All bins merged into one per mode because each mode has fewer than 50 eligible routes so far (walk 36, bike 43, drive 50); the merge rule takes the smallest bin and merges it into its smaller neighbour.

## Sanity routes (live `score_route`)

| case | mode | path | km | coverage | crashes_per_km | low_data | percentile | pct_injury_fatal | pct_bin | error |
|---|---|---|---|---|---|---|---|---|---|---|
| Walk along Queens Blvd (Sunnyside, 39th-48th St) | walk | score_route (ORS) | 0.74 | 1.00 | 36.62 |  | 99.00 | 99.00 | 0.5-5 km |  |
| Walk along 47th Ave (parallel residential, 39th-48th St) | walk | score_route (ORS) | 0.77 | 1.00 | 19.58 |  | 86.10 | 86.10 | 0.5-5 km |  |
| Bike on the Hudson River Greenway (Chambers St to W 14th St) | bike | score_route (ORS) | 3.05 | 0.95 | 3.78 |  | 17.80 | 17.80 | 1-20 km |  |
| Drive on the BQE (Williamsburg to Astoria) | drive | score_route (ORS) | 9.66 | 0.93 | 203.46 |  | 81.20 | 66.30 | 2-40 km |  |
| Walk across the Brooklyn Bridge | walk | score_route (ORS) | 2.12 | 0.95 | 2.87 |  | 0.00 | 0.00 | 0.5-5 km |  |
| Drive through the Lincoln Tunnel approach | drive | hand-built geometry (a live route through the tunnel ends in NJ) | 1.50 | 0.00 | nan | **yes** | nan | nan | nan |  |
| Walk from Staten Island to Manhattan | walk | score_route (ORS) | 8.83 | 0.01 | 0.00 | **yes** | nan | nan | nan |  |

## Popular places (GeoSearch)

| place | search_label | km_from_expected | correct |
|---|---|---|---|
| Barclays Center | BARCLAY'S CENTER, Brooklyn, NY, USA | 0.01 | **yes** |
| Penn Station | PENN STATION, New York, NY, USA | 0.13 | **yes** |
| Grand Central Terminal | GRAND CENTRAL TERMINAL, New York, NY, USA | 0.00 | **yes** |
| Yankee Stadium | YANKEE STADIUM, Bronx, NY, USA | 0.09 | **yes** |
| Columbia University | COLUMBIA UNIVERSITY, New York, NY, USA | 0.16 | **yes** |
| JFK Airport | JFK AIRPORT, John F. Kennedy International Airport District, NY, USA | 1.16 | **yes** |
| Central Park | 6601 CENTRAL PARK NEAR CENTRAL PARK W, New York, NY, USA | 1.59 | **yes** |
| Brooklyn Museum | BROOKLYN MUSEUM, Brooklyn, NY, USA | 0.04 | **yes** |
| Flushing Meadows Corona Park | FLUSHING MEADOWS CORONA PARK, Flushing Meadows, NY, USA | 0.82 | **yes** |
| St. George Ferry Terminal | SAINT GEORGE FERRY TERMINAL, Staten Island, NY, USA | 0.01 | **yes** |

## Findings and caveats

- Off-street paths next to a street are scored as the street. The Hudson River Greenway runs within 20 m of West Street, so the live ORS bike route along it was 96% 'covered' by West Street's crashes and got a percentile. Proposed fix (needs a decision and re-requesting reference routes): request ORS `extra_info: ['waytype']` and treat cycleway/footway/path/ferry pieces as off-street.
- Walking across the Brooklyn Bridge scores in the 0th percentile: the bridge's walk crash rate (rate x km x 2 carriageways) is far below typical city streets. The promenade is separated from traffic, so this is plausible, but bridge walks are only comparable with street walks in a loose sense.
- ORS foot-walking routes Staten Island to Manhattan over the ferry (8.8 km) instead of failing; it is returned with 0.7% coverage and flagged low_data.
- Conditioning on at least 5 crashes means short walk percentiles compare routes that already have several recorded crashes; quiet short routes get no percentile rather than a low one.
- With ~50 routes per mode every mode is one merged length bin, so percentiles do not yet adjust for length within a mode. They are marked provisional until 200 routes per mode.
