# Data and scoring contracts

Implementation contract for the `youni` branch. Changes to the shared analytical
decisions and final acceptance require review by both owners in the PR.

## Find the relevant contract

This is a technical reference with dated amendments, not a project progress list.
Follow the [root README](../README.md#follow-the-project) for the logical workflow.
Legacy phase labels below identify existing contracts and preserve linked anchors.
Later amendments override earlier definitions where explicitly stated.

| Topic | Read |
|---|---|
| Network elements and crash counts | [Output files](#output-files) and [counts](#counts-and-meaning) |
| Named-corridor evidence | [Corridor contract](#phase-2b-output-contract) |
| Injury-location evidence | [Hotspot contract](#phase-3--injury-location-hotspots) |
| Route results | [Result schema and scoring](#phase-5--score_route-output-schema-and-scoring-rules) |
| Current matching behavior | [Wide-street chaining](#chaining-across-wide-streets-confirmed-decision) and [cycleway context](#bike-lanes-beside-a-street-policy-v4) |
| Current reference rules | [Bins and eligibility amendment](#reference-bins-eligibility-and-the-top-up-cli) and [final cohort report](../data/reports/reference_routes_report.md) |
| App integration | [App support](#phase-6--app-support-nov-20-osvaldo) |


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

## Phase 2b output contract

Run `python -m crashcommute.phase2b` after Phase 2a. It verifies both incident
input hashes against `phase2a_manifest.json`, uses the matching cached original
Overpass response plus `borough_boundaries_water.geojson`, and makes no API
requests. It does not change the Phase 2a layers or their assignment IDs.
Definitions here are implemented on `youni` and await the usual team PR review.

| File in `data/processed/` | Unique key | Contents |
| --- | --- | --- |
| `limited_access_rates.parquet` | `(la_corridor, mode)` | Whole-period counts, source-coordinate coverage, people totals, length diagnostics, explicit rate/status and annualized named-road densities. Plain Parquet. |
| `limited_access_yearly.parquet` | `(la_corridor, mode, year)` | Complete 2021–2025 grid including zero-count years; corresponding annual counts and densities. Plain Parquet. |
| `limited_access_corridors.parquet` | `la_corridor` | GeoParquet, EPSG:32618, unioned NYC-clipped source-way geometry and denominator diagnostics. The map union can collapse coincident geometry: calculate lengths from stored source-way totals, not the union's length. |
| `limited_access_crashes.parquet` | `collision_id` | Plain Parquet combining both inputs with `source_file`, `source_corridor`, `has_usable_coords`, `coord_status`, canonical corridor, year, shared mode flags and people counts. Coordinates alone must not be used to decide usability. |
| `limited_access_osm_ways.parquet` | `(way_id, la_corridor)` | GeoParquet source-way audit, clipped and original lengths, link/one-way/structure flags. `way_id` is an original OSM ID, **not** a Phase 2a `segment_id`. |

### Length and time units

- **Primary denominator `road_edge_km`:** sum of clipped lengths of distinct
  named OSM way IDs per corridor. Opposite carriageways are separate edges;
  named link ways are included. This is explicitly not corridor centreline km,
  route km, traffic volume or person exposure. Unnamed ramps are not guessed.
- `mainline_road_edge_km` excludes highway classes ending in `_link`.
  `mainline_equivalent_km_proxy` halves one-way mainline lengths and retains
  two-way lengths; it is an approximate diagnostic, not a measured centreline
  and is not used in the primary rates.
- A bridge span can also belong to a named parent road. `shared_structure_way_count`
  identifies this; corridor geometries/lengths must not be summed as disjoint
  regions. Incidents themselves remain unique and assigned to one canonical name.
- `crashes_per_road_edge_km_year = crashes / calendar_years / road_edge_km`
  in the summary; the annual table has a one-year denominator. Companion fields
  give coordinate-only densities and all-person injury/death densities within
  each mode's matching crash subset. Mode groups overlap and are never summed.
- All five calendar years are included after checking the Phase 1 report has
  twelve months per year and no incomplete-month flags. Zero-record years
  remain in the denominator. `years_with_mode_records` is diagnostic and is
  **not** the annualization denominator. A month-screening pass does not prove
  all police reporting or road names are complete.
- Laurelton Parkway maps to Belt Parkway based on an explicit cached OSM
  alt_name. Use `crashcommute.phase2b.canonical` for the same alias in consumers;
  the original incident label remains in `source_corridor`.

### Missing rates and downstream scoring

Use `rate_available` and `rate_status`; **never fill null rates with zero**.

| Status | Meaning |
| --- | --- |
| `mapped_named_road_edges` | Named geometry and observed corridor records exist; densities available, including zero for a mode with no matching records. |
| `no_named_records` | Geometry exists but this named input has no incidents; no inferred zero density. |
| `no_mapped_geometry` | Incidents retained but no trustworthy source-way extent found. |
| `ambiguous_interstate` | Generic interstate label cannot be placed on a single named corridor. |
| `surface_replacement_name_incomplete` | Sheridan's old expressway label does not cover all current boulevard records; density withheld. |
| `boundary_fragment` | Less than 100 m remains inside NYC and less than 10% of cached source-way length; a screening guard withholds a misleading extreme rate. |

These are name-associated recorded crash densities, including explicitly named
ramps, not a complete physical-corridor census. `ramp_name_hints` and
`coordinate_coverage_pct` are diagnostics. Missing route-name attribution,
current rather than historical OSM, jurisdiction and boundary differences remain
limitations. Walking/cycling counts use the shared crash definitions, but a
drive-road denominator is not a walking/cycling route length.

Phase 4/5 consumers must select and label the length basis consistently before
combining these values with surface-street or route-km metrics. No ambiguous
generic `rate`/`crashes_per_km` alias is exported. Low-data thresholds and scoring
policy remain Phase 4's responsibility. Retain the explicit incident counts and
availability flags in the app/site even if a scoring layer later adds a proxy.

The tracked evidence is one `limited_access_report.md`, one coverage figure,
`phase2b_manifest.json` and a thin notebook. Detailed source-way/corridor CSVs
live in ignored `data/reports/audit/phase2b/`. All generated datasets are ignored;
the final committed aggregates are selected in Phase 10.

## Phase 3 — injury-location hotspots

Run `python -m crashcommute.phase3` using the checksummed Phase 2a inputs.
The implementation and `notebooks/04_hotspots.ipynb` belong to Youni on `youni`.

- `data/processed/hotspots.parquet`: one row per HDBSCAN cluster, EPSG:32618 Polygon/MultiPolygon; `hotspot_id` is run-specific (`H0001` ranked by incident count), `cluster_label` is internal. `geometry` is a union of 40 m member-site buffers, not a risk/confidence boundary.
- `name`, nullable `name_node_id`, `name_distance_m`, `name_basis`: nearest non-limited-access multistreet intersection within 150 m of the busiest member site, otherwise explicit road-name fallback. Fallback distance may record the nearest candidate outside the naming radius. `anchor_x/y` are metres; `longitude/latitude` are EPSG:4326. Names describe the anchor vicinity, not the entire cluster.
- `fit_locations` counts distinct rounded network coordinates; `network_sites` counts underlying node/segment-bin keys. HDBSCAN uses the former without incident weights. Node geometry is fixed; segments use 25 m bins. Quantization is along stored line direction. Raw geocodes are not jittered.
- `crashes`, `injury_crashes`, `fatal_crashes`, `crashes_2021`…`crashes_2025`, eight shared person counts, overlapping `walk_crashes`/`bike_crashes`, and `years_with_records` summarize assigned incidents. These are counts, not exposure rates.
- `mean_membership_probability` is a site-weighted HDBSCAN membership strength, not confidence or crash probability. `min_parameter_jaccard`/`mean_parameter_jaccard` use best non-noise site-set matches across five alternative parameter settings. `parameter_sensitive` means minimum <0.5; `diffuse_extent` means a member is >1 km from its anchor. `area_m2` is buffered display area.
- `hotspot_assignments.parquet`: all eligible name-matched surface injury/fatal incidents, original Phase 2a columns plus site keys/coordinates/fit ID, cluster label, membership strength and nullable hotspot ID. Noise is label -1 with null hotspot ID; exclusion is distinct from noise.
- `hotspot_sites.parquet`: all fitted unique site points, count/coordinate fields, labels, strength and nullable hotspot IDs. CRS EPSG:32618. Every eligible incident maps to one fit ID. IDs/site catalogue are specific to the input snapshot and bin width.

Property-damage-only, limited-access reference, unsnapped and nearest-only uncertain records are excluded with mutually exclusive reasons under ignored `data/reports/audit/phase3/`. Coordinate-rejected Phase 1 records are outside the usable-coordinate input. Midnight records remain spatially included. No highway reference point is treated as a measured accident location. Historical interpretations are conditional on the 2026 OSM snapshot and usable geocodes.

Default HDBSCAN: 20 distinct sites minimum, 10 samples, EOM, maximum 200 sites, Euclidean metres. Compare sizes 20/40/60 × samples 5/10. The 50 m bin perturbation compares identical incidents and is event-weighted, unlike the main site-level comparisons. ARI treating noise as one group must be read with membership Jaccard. `hotspots_report.md` summarizes results; `phase3_manifest.json` holds source/input/output hashes. Processed Parquets and detailed audits are ignored; distribute separately with their matching manifest. Regenerate audits with the CLI before executing the notebook.

## Published collaborator handoff (Nov 15)

At Youni's explicit request, nine selected outputs are now committed under
`data/published/`: segments, intersections, both element-crash aggregates, hourly
counts, limited-access rates/yearly/corridors, and hotspots. Earlier references
above to ignored generated datasets describe `data/processed/`, which remains
ignored. `data/published/README.md` explains consumption; its `manifest.json`
checksums the byte-identical selected copies against their generation manifests.
Use these matching files together. Pipelines continue to target `data/processed/`;
the published subset does not include incident records or raw regeneration caches.

## Phase 5 — `score_route()` output schema and scoring rules

Owner: Osvaldo. Code: `src/crashcommute/score.py` (schema, `score_line`, `score_route`,
`score_route_stub`), `geocode.py`, `routing.py`. Inputs are read **only** from
`data/published/` through `config.PUBLISHED_DIR`. Changes here are announced to the other
owner (review policy in PROJECT_GUIDE.md).

### Calling it (Phase 6)

```python
from crashcommute import score
result = score.score_route_stub(origin, destination, mode)        # no network; fixed example
result = score.score_route(origin, destination, mode, alternatives=True)   # real scorer
```

`origin` / `destination` are free text ("Union Square") or `(lon, lat)` tuples (EPSG:4326),
which skip geocoding. `mode` is `"walk"`, `"bike"` or `"drive"`. Both functions return a
plain JSON-serializable `dict` that validates with `score.from_dict()`. Errors are
**returned**, not raised: `status == "error"` with an `error` object and no routes.

### Top level (`ScoreResult`)

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | str | `"1.0"` |
| `status` | str | `"ok"` or `"error"` |
| `error` | object or null | `{code, message, detail}`; `message` is plain language for display; `detail` is technical (never contains secrets). Codes: `invalid_input`, `no_geocode_match`, `outside_nyc`, `geocoder_unavailable`, `unroutable`, `ors_quota_exhausted`, `ors_unavailable`, `missing_api_key`, `internal_error` |
| `query` | object | `origin`, `destination` (Place or null), `mode`, `alternatives` |
| `routes` | list | One `RouteScore` per route; index 0 is ORS's recommended route. Empty on error |
| `generated_at` | str | ISO-8601 UTC |
| `data_version` | object | `published_source_commit`, `osm_downloaded_at`, `crash_years` |
| `is_stub` | bool | `true` only for `score_route_stub()` |

`Place`: `label`, `lon`, `lat` (EPSG:4326), `source` (`geosearch` or `coordinates`),
`confidence` (GeoSearch 0–1, null for coordinates), `borough` (nullable).

### Per route (`RouteScore`)

| Field | Type / unit | Meaning |
|---|---|---|
| `route_index` | int | 0 = recommended, 1.. = ORS alternatives |
| `mode`, `ors_profile` | str | `walk`/`foot-walking`, `bike`/`cycling-regular`, `drive`/`driving-car` |
| `distance_km`, `duration_min` | float | ORS length and travel time |
| `geometry` | GeoJSON | `{"type": "LineString", "coordinates": [[lon, lat], ...]}`, **EPSG:4326** |
| `metrics.primary_metric` | str | `walk_crashes_per_km`, `bike_crashes_per_km` or `all_crashes_per_km` |
| `metrics.crashes_per_km` | float or null | Primary-mode recorded crashes (2021–2025 total) per **covered** km. Null if nothing is covered |
| `metrics.crashes_per_km_year` | float or null | `crashes_per_km / 5` |
| `metrics.injury_fatal_per_km` | float or null | Primary-mode crashes with an injury or death, per covered km |
| `metrics.persons_injured_per_km`, `persons_killed_per_km` | float or null | All people hurt in all crashes, per covered km |
| `crashes.total / injury / fatal` | float | Primary-mode crashes on the covered part (`injury` = injured, nobody killed). Fractional when limited-access expectations are included |
| `crashes.all_crashes` | float | Every recorded crash on the covered part (all modes) |
| `people.*` | float | `ped_`, `cyc_`, `mot_`, `persons_` × `injured`/`killed` for all crashes on the covered part. Cyclists include e-bike/e-scooter riders per the bike definition |
| `coverage.route_km`, `covered_km`, `coverage_share` | float | `coverage_share = covered_km / route_km` (0–1) |
| `coverage.surface_km`, `limited_access_km` | float | Route km on surface streets / on limited-access roads |
| `coverage.not_covered_km` | object | km by reason: `off_street`, `no_usable_rate`, `port_authority`, `expressway_not_scored_for_mode` |
| `hourly.counts` | 24 ints | Primary-mode crashes by recorded hour on matched surface elements, **excluding `time_unknown`** (exactly 00:00) |
| `hourly.total`, `hourly.worst_hours`, `hourly.rule` | | Up to 3 `{hour, count}`; see ranking rule below |
| `hotspots[]` | list | `hotspot_id`, `name`, `injury_crashes` (whole cluster, Phase 3), `distance_m`, `parameter_sensitive`, `diffuse_extent`, anchor `lon`/`lat` |
| `matched.segment_ids`, `intersection_ids` | int lists | IDs in `data/published/segments.parquet` / `intersections.parquet` (this OSM build only) |
| `matched.corridors[]` | list | `corridor`, `route_km`, `carriageways`, `status`, `rate_per_km_year`, `expected_crashes` |
| `low_data`, `low_data_reasons` | bool, list | See rule below |
| `percentile`, `percentile_bin` | float or null, str or null | Mid-rank percentile (0–100) of `crashes_per_km` among eligible reference routes of the same mode and length bin, and that bin's label (merged bins span several, e.g. `"0.5-5 km"`). Null unless the route is eligible (see Phase 4) |
| `percentile_injury_fatal` | float or null | Same for `injury_fatal_per_km` |
| `percentile_reference_n` | int or null | Eligible reference routes in that bin |
| `percentile_provisional` | bool or null | True while the reference sample is below target or the bin has < 50 eligible routes |
| `crash_points` | list of objects or null | Crashes counting toward the route's primary metric on its matched surface elements (see Phase 5 part 3); null only if `crashes_snapped.parquet` is not published |
| `data_notes` | list of str | Plain-language caveats the app should display |

### Scoring rules (`score_line(route_geometry, mode)`)

One function scores every route (user routes now, Phase 4 reference routes later).

1. **Route pieces.** The route (EPSG:4326 input) is projected to EPSG:32618 and cut into
   pieces of at most 10 m. Each piece is classified by the nearest network element within
   20 m of its midpoint:
   - **drive:** nearest limited-access segment if it is closer than the nearest surface
     segment, else the nearest surface segment, else off-street.
   - **walk / bike:** limited-access segments count only if their corridor is a **bridge**
     (decision 6). If the only segment within 20 m is an expressway, the piece is
     `expressway_not_scored_for_mode`; if nothing is within 20 m it is `off_street`.
2. **Surface streets** (pieces on surface streets): a non-limited-access segment is matched
   if at least 50% of its length lies inside a 20 m buffer of those pieces. Intersections
   are matched if within 20 m of them (nodes whose segments are all limited-access are
   excluded). Matching uses only the surface pieces, so a route on an elevated expressway
   never collects the streets underneath. Crash and people counts are exact sums of the
   Phase 2a element aggregates (each crash belongs to one element, so no double counting).
3. **Limited-access pieces.** The corridor is the matched segment's `la_corridor`
   (canonicalized with `phase2b.canonical`).
   - **Port Authority** corridors (Lincoln Tunnel, Holland Tunnel, George Washington Bridge,
     Goethals Bridge, Outerbridge Crossing, Bayonne Bridge) are not covered, whatever their
     rate, with a data note.
   - Pieces with no corridor (most ramps) or a corridor whose 2b `rate_available` is false
     are not covered (`no_usable_rate`); they never count as zero crashes.
   - Otherwise expected crashes = `rate × piece km × carriageways × 5 years`, with the 2b
     rate for the route's mode (`walk`, `bike`, `drive_all`; injury = `drive_injury`,
     fatal = `fatal` rows for drive). **Carriageways** = 2 if the matched segment is a
     one-way edge (a divided road whose other direction is a separate edge), else 1. People
     use the corridor's `drive_all` people counts per road-edge km, scaled the same way.
   - For walk/bike bridge contributions the 2b tables have no injury/fatal split, so those
     expected crashes are counted as injury (fatal 0) and a data note says so.
4. **Coverage.** `covered_km` = surface pieces + scored limited-access pieces. Per-km metrics
   divide by `covered_km`, not route length, so uncovered parts neither dilute nor inflate them.
5. **Hourly profile and worst hours.** Hourly counts come from `hourly_crashes.parquet` for
   the matched surface elements and the primary mode (`walk`, `bike`, `drive_all`); limited-
   access corridors have no hourly data. Worst hours are ranked only if the profile has at
   least **20** crashes; an hour needs at least **3** crashes to be ranked; top 3 by count,
   ties broken by the earlier hour.
6. **Hotspots.** A Phase 3 hotspot is on the route if its footprint is within **25 m** of the
   route's surface-street pieces (hotspots are built from surface-street crashes only, so a
   route on an elevated expressway does not pick up clusters beneath it). Hotspot member
   elements are not published, so element-sharing is not used.
7. **low_data** is true when `coverage_share < 0.5` **or** fewer than **5** primary-mode crashes were
   recorded on the covered part (`score.LOW_DATA_MIN_CRASHES`, Phase 4), each with a reason string.
   Low-data routes still return their full crash record; only the percentile is withheld, with the
   note "This route can't be fairly compared with other routes, but the crashes recorded on it are shown."
8. **People** on surface streets are the element totals for all crashes; on limited-access
   corridors they are the corridor's `drive_all` people per road-edge km × km × carriageways.
9. **Units:** all crash and people counts are 2021–2025 totals (5 years); `*_per_km_year` divides by 5.

### Geocoding, routing and errors (`geocode.py`, `routing.py`)

- **GeoSearch** (`https://geosearch.planninglabs.nyc/v2/search` and `/v2/autocomplete`, no key):
  the best match's `label`, lon/lat and `confidence` are returned and cached in
  `data/raw/geosearch_cache/`. `(lon, lat)` tuples skip geocoding.
  - **GeoSearch cannot geocode intersections.** "Chambers St & West St" returns an unrelated venue
    (a park on W 87th St) with the same 0.8 confidence as good matches. Queries that look like
    "street & street" (also "and", "/", " at ") are rejected with `no_geocode_match` and a message
    asking for an address or place name. Confidence does not separate good from bad matches,
    so the app should always show the matched `label` back to the user.
- **Outside NYC:** the coarse NYC bounding box first, then the point must lie within
  **500 m** of the published street network (rejects Hoboken/Jersey City across the Hudson).
  Consequence: a route whose destination is in NJ (e.g. through the Lincoln Tunnel) is rejected.
- **ORS directions:** `POST https://api.heigit.org/openrouteservice/v2/directions/{profile}/geojson`
  (was `api.openrouteservice.org`, retired by HeiGIT on 2026-11-24 with HTTP 410; same key, same body),
  profiles `foot-walking`, `cycling-regular`, `driving-car`; key `ORS_API_KEY` sent only in the
  `Authorization` header (never in a URL, log or error). Alternatives are requested for every
  profile with `alternative_routes = {target_count: 3, share_factor: 0.6, weight_factor: 1.4}`
  (up to 2 alternatives). **Verified live Nov 18:** all three profiles (`foot-walking`,
  `cycling-regular`, `driving-car`) return alternatives (3 routes each on test pairs of 1.8,
  3.8 and ~10 km); walking alternatives can be near-duplicates (all 1.79 km on the test pair).
- **ORS quota (verified Nov 18):** the project key's response headers report a **daily** limit of
  200 directions requests (`X-Ratelimit-Limit: 200`), not the 2,000/day of the standard plan.
  `routing.quota` records the last `limit/remaining/reset` values; a 429 with nothing remaining
  is reported as `ors_quota_exhausted` immediately.
- **Ferries:** ORS `foot-walking` routes Staten Island → Manhattan over the Staten Island Ferry
  (8.8 km, 42 min) instead of returning "unroutable". `score_route` returns it as an ok route
  with ~1% coverage (8.5 km off-street), flagged `low_data`. Responses are cached in `data/raw/ors_cache/<profile>/` keyed by
  profile, coordinates rounded to 5 decimals and the alternatives flag; cached routes are never
  re-requested. Throttle: 40 requests/minute (free plan); 429/5xx/network errors retried with
  backoff. ORS codes 2004/2009/2010 → `unroutable`; 401/403 → `missing_api_key` (or
  `ors_quota_exhausted` when the message mentions a quota); persistent 429 → `ors_quota_exhausted`.
- **Phase 4 reuse:** call `routing.get_routes(...)` for reference routes and
  `score.score_line(geometry, mode)` to score them; fill `percentile_of(value, mode, length_km)`.

### Validation

`notebooks/05_score_route.ipynb` runs the sanity cases in `crashcommute.sanity`. Each case uses
`score_route` when ORS is usable; otherwise it scores a hand-built geometry along the same road
(from the published segments) with `score_line`, and its `path` column says so.

### App requirements: choosing origin and destination (Phase 6, recorded Nov 18)

For whoever builds the app:

1. **Type an address or a popular place.** Call `geocode.autocomplete(text)` while the user types
   (it returns nothing for fewer than 3 characters; throttle keystrokes) and show the suggestions'
   labels. When a suggestion is picked or the text is submitted, `score_route` geocodes it with
   `geocode.geocode(text)`. **Always show the matched name back** (`query.origin.label`,
   `query.destination.label`), because GeoSearch confidence does not separate good from bad matches.
2. **Or click the map.** Pass the clicked point as a `(lon, lat)` tuple. `score_route` labels it with
   `geocode.reverse_geocode(lon, lat)` (GeoSearch `/v2/reverse`, cached): the nearest address/place
   within 250 m, otherwise **"Dropped pin (lat, lon)"**. A failed reverse lookup is never an error.
3. **Intersections stay refused** ("X St & Y Ave", "and", "/", " at "): GeoSearch cannot resolve them
   and returns unrelated places, so the user gets the existing `no_geocode_match` message asking for
   an address or a place name.
4. Points must be in NYC (bbox, then within 500 m of the street network); otherwise `outside_nyc`.

Popular-place check (GeoSearch search, Nov 18): Barclays Center, Penn Station, Grand Central Terminal,
Yankee Stadium, Columbia University, JFK Airport, Brooklyn Museum, Flushing Meadows Corona Park and
St. George Ferry Terminal resolve to the right place. "Central Park" resolves to a point inside the
park with an odd label ("6601 CENTRAL PARK NEAR CENTRAL PARK W"); its top autocomplete suggestion is
the zoo's garden. With at least 9/10 correct, no ORS geocoding fallback was added.

### `crash_points` (superseded: published Nov 20, see Phase 5 part 3)

`RouteScore.crash_points` is `null` until a crash-level assignment file is published. To build it,
publish Phase 2a's `crashes_snapped.parquet` from the same build as the published layers (its
checksum is in `data/reports/phase2a_manifest.json`) to `data/published/`, at least with:
`collision_id`, `element_type`, `element_id`, `outcome`, `latitude`, `longitude`, `crash_date`, `hour`,
`time_unknown`, `severity`, `walk`, `bike`, `bike_vehicle_any`, `drive_injury`, `fatal`,
`persons_injured`, `persons_killed`, `ped_injured`, `ped_killed`, `cyc_injured`, `cyc_killed`,
`mot_injured`, `mot_killed`. Each point will then carry `collision_id`, `lon`/`lat`, `date`, `hour`
(null when `time_unknown`), `severity`, `persons_injured`/`killed` and the modes it counts for.
Limited-access crashes without coordinates can't be drawn; they would be reported as a count in
`data_notes`.


## Phase 4 — reference routes and percentiles

Owner: Osvaldo. Code: `src/crashcommute/reference.py` (sampling, scoring, tables, publishing),
`score.percentile_of`, notebook `06_reference_routes.ipynb`, report `data/reports/reference_routes_report.md`.

- **Sampling:** random intersections from `data/published/intersections.parquet` (excluding nodes that
  touch only limited-access roads), seed 5500. Each attempt aims at the least-filled mode and length bin
  (destination at straight-line distance = uniform bin length / 1.3, ±15%), requests the **ORS primary
  route** (`alternatives=False`, cached) and bins it by actual ORS length. Unroutable pairs go to a negative
  cache (`data/raw/reference_failures.json`); routes outside all bins are discarded. Re-running replays
  from the caches and only requests new pairs: `python -m crashcommute.reference --max-requests N`.
  It stops at the request budget, when ORS reports ≤ 25 requests left today, or at the target.
- **Length bins (ORS km):** *superseded Nov 20, see Phase 5 part 2 below* (now three per mode).
  **Target: 200 routes per mode** (ORS key: 200 requests/day).
- **Eligibility:** *superseded Nov 20*: reference routes no longer need 5 crashes (see Phase 5 part 2).
- **Bin merging:** while a bin has < 50 eligible routes, merge the bin with the fewest eligible routes into
  its adjacent bin with fewer eligible routes (ties: the shorter one). With ~50 routes per mode (Nov 18)
  every mode collapses to one bin.
- **Percentile:** mid-rank against the bin's 101 stored quantiles (`100 × (n_below + n_equal/2) / 101`),
  so ties (e.g. many zero values) count half.

| File in `data/published/` | Key | Contents |
| --- | --- | --- |
| `reference_percentiles.parquet` | `(mode, bin, metric)` | `bin_lo`, `bin_hi`, `source_bins`, `merged`, `metric` (`primary` = crashes per covered km, `injury_fatal`), `n_eligible`, `n_routes_mode`, `target_per_mode`, `provisional`, `quantiles` (101 floats, 0..100%) |
| `reference_routes.parquet` | `route_id` | Every reference route: mode, bin, origin/destination node IDs and lon/lat, ORS `length_km`/`duration_min`, geometry (EPSG:32618), `coverage_share`, per-km metrics, crash/people counts, `low_data` + reasons, `eligible`, matched counts, hotspot IDs, corridor uses (JSON), `cache_key` |

## Path-aware matching correction — Nov 18

This section supersedes distance-only route-piece eligibility in Phase 5 and
applies identically to user and reference routes. The initial policy was
`waytype-gated-v1`; its type-7 exclusion is superseded by the explicit-link v2
contract below. `ScoreResult.data_version.scoring_policy` identifies the active version.

- Directions requests include `extra_info: ["waytype"]`. Internal `routing.Route`
  retains `waytypes`, the original coordinate-index intervals, for each alternative.
  The metadata-bearing cache key ends in `|extras=waytype-v1`; legacy responses
  are not silently reused. Raw caches remain ignored and contain no request headers.
- `score_line(..., waytypes=...)` subdivides each original coordinate edge into
  at-most-10 m pieces, preserving its metadata boundaries. Intervals use the
  original geometry's start/end vertex indices; adjacent sections share vertices,
  not edges. Missing, malformed or conflicting intervals cannot authorize matching.
- ORS types 1/2/3 (road classes) may enter the existing street/corridor matcher.
  Types 4/5/6/8/9/10 are unavailable to this road-based layer and contribute only
  to `coverage.not_covered_km.independent_path`. The label includes paths, tracks,
  cycleways, steps, ferry/shuttle and construction; it is not a claim about access.
- Explicit type 0 (unknown) and type 7 (footway/pedestrian/crossing) contribute
  only to `coverage.not_covered_km.unverified_path_type`. Type 7 does not establish
  sidewalk or bridge-path correspondence. Those locations need additional mapping
  evidence before they can receive a street or bridge estimate. No broad proximity
  exception is used for bridges. This deliberately reduces coverage for separately
  mapped footways; ordinary road-tagged sidewalk routes retain the existing matcher.
- Coverage, people/crash totals, hourly profiles and hotspot hits all use the same
  permitted-piece mask. A fully unavailable route has null per-covered-km metrics,
  a low-data warning and no percentile, not a claim of zero risk. Raw nearby street
  counts are not attributed to excluded paths.
- Missing/invalid interval coverage triggers `low_data` and suppresses comparison.
  ORS may explicitly report unknown type 0 in an otherwise complete interval
  catalogue: that length is excluded, with the ordinary coverage/count rules
  applied to the remainder. This differs from an absent metadata catalogue.
- Reference Parquets persist `waytypes_json` and `scoring_policy`. Percentile
  tables must have the matching policy marker; old or mismatched tables are refused.
  `reference_rebuild` refreshes the same OD cohort, not a new random sample. New ORS
  geometries/lengths may differ; their bins are recalculated, out-of-range routes
  remain audited but ineligible, and original cache keys/OD IDs are retained.

Rebuild with `python -m crashcommute.reference_rebuild --max-requests 150 --publish`.
This respects the live-request budget and daily reserve, reuses new-capability
caches, checks all route metadata and retains before/after evidence. Without a key
or cached types, it performs an offline audit and does not replace published data.
Publishing is withheld until the entire cohort has refreshed responses; malformed
intervals remain explicitly ineligible;
explicit unknown type 0 is valid provenance but never covered road data.

Primary type definitions and interval format:
[ORS extra info](https://giscience.github.io/openrouteservice/api-reference/endpoints/directions/extra-info/)
and [waytype](https://giscience.github.io/openrouteservice/api-reference/endpoints/directions/extra-info/waytype).

### Initial v1 snapshot and comparison minimum (superseded by v2 below)

The Nov 18 rebuild retains all 150 OD pairs (50 per mode), refreshes their primary
ORS geometries with waytype provenance, and re-bins by actual refreshed length.
`type_metadata_complete` requires valid intervals over all original edges; explicit
unknown type 0 is valid provenance but does not authorize matching. One bike
route's interval gap is retained, flagged low-data and excluded. Refreshed geometry
may differ from the earlier ORS response; the cohort is fixed, not the route shape.
`original_cache_key` preserves the legacy identity.

Initial v1 eligible references: walk 3, bike 37, drive 50. The final merged-bin minimum of 50
eligible references is now enforced by `percentile_row` as well as table creation.
`reference_percentiles` adds `comparison_available` and `min_reference_routes`;
quantiles are empty when below the minimum. Walk/bike percentiles are unavailable,
not zero. Drive still has `provisional=true` because 50 is below the 200-route target.
The permissive old fallback after merging every bin is superseded. The 50-route
minimum is an analytical screening rule, not proof of statistical certainty.

`reference_rebuild --max-requests N --publish` updates the same OD cohort; its
cache uses the same capability key as regular sampling. Every OD must have been
refreshed/cached for publication, but a malformed route may remain explicitly
ineligible. `reference_routes` stores `scoring_policy`, `waytypes_json`,
`type_metadata_complete`, `type_metadata_refreshed`, `in_reference_length_range`,
and `original_cache_key`. Published manifest entries record scoring policy and
hashes of the generating source. Full raw responses remain ignored.


### Explicit footway links — policy `waytype-parent-links-v2` (superseded by v3 and v4 below)

This supersedes `waytype-gated-v1`. Only walking ORS type 7 can use the new
lookups; types 0/missing and known independent-path types cannot. No type is
relabelled as generic road type 3. Missing lookup evidence leaves footways
unverified; bike/drive rules are unchanged.

`footway_links.parquet` (EPSG:32618) contains `link_id`, `source_way_id`, `kind`,
nullable `segment_id`, nullable `node_id`, nullable `parent_osm_id`, `evidence`,
and geometry. `source` rows identify every queried OSM way and authorize no
counts; `sidewalk` rows authorize only a parent segment; `crossing` rows authorize
only a junction. All three row types are required to avoid choosing an eligible
surface way when an overlapping unsupported way exists. It is a corridor-scoped
lookup, not a citywide footway inventory or a list of reference route IDs.

Sidewalks require the audit's explicit semantics, unique parent street, matching
grade and connection/name evidence. Binding to a published segment additionally
requires both consolidated endpoints to contain original nodes of that parent
OSM way, centreline distance ≤3 m and parallel cosine ≥0.95. Any viable competing
parent that is unresolved or points to a different segment withholds the piece.
Bridge/tunnel sidewalks are excluded. Crossings require explicit `footway=crossing`
and ground-level tags, actual shared road nodes, and exactly one consolidated
surface junction reachable within 25 m along ground-road edges; expressways are
excluded. The route must uniquely match the source way (≥90% in its 2 m buffer,
≤3 m distance, cosine ≥0.9; near-ties remain unresolved). Sidewalk pieces must
progress along their authorized segment; only that segment can use projected
coverage toward the existing 50% element-overlap requirement. Sidewalks never
activate the generic nearby-junction query. Crossings add only their explicit
junction. Segment/node sets deduplicate ordinary roads and repeated crossings
before incident, casualty and hourly aggregation. Counts describe parent-street/
junction context, not proven incidents on the footway.

`hotspot_elements.parquet` contains unique `hotspot_id`, `element_type`
(`node`/`segment`), `element_id` rows from the validated Phase 3 assignments.
Footway hotspot hits require actual membership of an accepted authorized element
plus the existing 25 m footprint proximity. No incident identifiers are published.

Both lookup manifest entries bind hashes of the network, crash aggregates,
hourly table and hotspots. `load_layers` checks them before enabling the overlay.
`data_version.matching_context`, reference rows and percentile rows contain the
hash of this base/evidence combination. User/API comparisons require both
matching policy and matching context; a stale distribution is refused. Explicit
in-memory test tables may be checked with an explicit context argument.

Current cohort: eligible walk/bike/drive = **6/37/50**. The 50-eligible-reference
minimum remains enforced, so walking and cycling have null percentiles. Coverage
is deliberately incomplete beyond the queried corridors and for ambiguous or
unsupported structures. No NYC-wide sidewalk completeness is claimed.


## Phase 5 part 2 — Nov 20 (Osvaldo): top-ups, walking sidewalk fallback, crash points, presets

Scoring policy introduced here: **`waytype-parent-links-v3`**, superseded by **`waytype-parent-links-v4`** in part 3
(the current `route_types.POLICY_VERSION`). Tables built with
v2 or older are refused by `percentile_row`.

### Reference bins, eligibility and the top-up CLI

- **Bins (ORS km, lower bound inclusive, last bin's upper bound inclusive):** walk 0.5–1.5, 1.5–3, 3–5;
  bike 1–4, 4–8, 8–20; drive 2–8, 8–15, 15–40. Target 200 routes per mode (≈67 per bin).
- **Reference eligibility** (`reference.reference_eligible`): `coverage_share >= 0.5`, complete ORS waytype
  intervals, and a length inside the mode's bins. **The crash count is not used**: filtering references by
  count would let short routes in only when their rates are high. The 5-crash rule
  (`LOW_DATA_MIN_CRASHES`) now only decides whether a *user* route's percentile is shown. The
  50-eligible-reference minimum after bin merging is unchanged.
- **Top-up:** `python -m crashcommute.reference topup --max-requests N [--reserve 25] [--no-publish]`
  loads the published cohort, samples new OD pairs toward 200 per mode (the most under-filled mode × bin
  first; random stream seeded with `5500 + cohort size`, so an interrupted run replays from the cache),
  stops at N requests or when ORS reports ≤ 25 left, and refuses to start when the saved quota
  (`data/raw/ors_cache/quota.json`, valid until ORS's reset time) is ≤ 25. It then re-scores every route
  offline, rebuilds both tables, checks one scoring policy and one matching context equal to the current
  layers, publishes, re-scores the preset commutes offline and prints routes per mode × bin, eligible
  counts, requests left and the estimated days to the target.
  `python -m crashcommute.reference rebuild` does the same with no ORS requests.
- ORS requests always ask for `extra_info: ["waytype"]` and use the versioned cache key
  (`...|extras=waytype-v1`). Routes without complete intervals stay ineligible.
- `reference_routes.parquet` adds `type_metadata_complete` and `in_reference_length_range`; routes outside
  the bins keep null `bin`.

### Walking sidewalk / crossing fallback (`sidewalk_fallback.py`, policy v3)

Applies only to **walk** routes, to ORS waytype **7** pieces that the explicit links (`footway_links`,
v2) leave unresolved. **Explicit links always take precedence.** Unknown type 0, paths, cycleways,
steps, ferries are unchanged; type-7 pieces within 15 m of a limited-access bridge or tunnel keep the
existing bridge rules (unverified). Candidate streets are non-limited-access surface segments that are
not tagged bridge/tunnel.

1. **Crossings** (per original ORS edge): a type-7 edge shorter than 30 m whose nearest street within
   15 m (of the edge midpoint) is at ≥ 60° to it takes the nearest surface intersection within 15 m of the
   edge. Edges without such an intersection fall through to the sidewalk rule.
2. **Sidewalks** (per 10 m piece): candidates are streets within 15 m running within 20° of the piece.
   - All candidates share a normalized street name (`name_norm`, split on `|`) → the piece takes that
     street: every same-named segment within 20° and within 40 m of the piece, **plus** same-named
     parallel carriageways crossed by the piece's perpendicular (within 15 m along it) that lie within 40 m
     laterally of a carriageway already taken (chained). On ordinary streets this equals the 40 m rule;
     on wide boulevards (Queens Blvd with service roads is ~60 m across) it reaches the far side, so both
     sidewalks report the same street.
   - Different names → the nearest candidate's street is taken only if the nearest differently-named
     candidate is at least 2× farther (and strictly farther); otherwise the piece stays unverified.
   - No candidate within 15 m → unverified (park paths, plazas, esplanades away from streets).
3. Matched elements join the route's element set and are **deduplicated** before crashes, people,
   hourly totals and hotspots. Segments still need ≥ 50% of their length within 20 m of the route's road
   pieces plus the sidewalk pieces that selected them, projected onto the segment (as for explicit
   sidewalks). Sidewalk pieces do not add nearby intersections; only crossings add intersections.
   Hotspots for fallback elements need `hotspot_elements` membership **and** the 25 m footprint
   proximity to the pieces that selected the element (Youni's footway rule).
4. Data notes: "Sidewalk sections take the crashes recorded on the street beside them (both sides of the
   street)." and, for crossings, "Street crossings take the crashes recorded at the intersection they
   cross."

A park walkway that runs within 15 m of a parallel street (e.g. the Hudson River Park walkway beside West
St) is treated as that street's sidewalk; confirmed as intended behaviour on Nov 20 (Phase 5 part 3).

### `crashes_snapped` recreation (`crashes_snapped.py`)

`python -m crashcommute.crashes_snapped [--publish]` re-runs `snap.assign_crashes` (25 m) on the Phase 1
crashes with the published `segments.parquet`/`intersections.parquet`, re-aggregates with the Phase 2a code
and compares exactly with the published aggregates and the Phase 2a outcome totals. It publishes a slim
file only if every check passes. **Nov 20: not verified** — intersections and outcome totals match, but 128
crashes at exact distance ties between same-named neighbouring segments land on the other segment (120
segments, 416 hourly rows); see `data/reports/crashes_snapped_verification.md`. Nothing was published and
`RouteScore.crash_points` remains null. Planned slim columns (≤ 45 MB, surface elements only):
`collision_id`, `element_type` (`intersection`/`segment`), `element_id`, `outcome`, `latitude`, `longitude`,
`crash_date`, `hour`, `time_unknown`, `severity`, `walk`, `bike`, `bike_vehicle_any`, `drive_injury`, `fatal`,
`persons_injured`, `persons_killed`, `ped_*`, `cyc_*`, `mot_*`.

### Preset commutes (`presets.py`, `data/published/preset_commutes.json`)

Twelve fixed commutes (4 per mode) so the website and app never depend on live routing. Top level:
`generated_at`, `scoring_policy`, `matching_context`, `note`, `presets`. Each preset: `id`, `mode`, `title`,
`description` (one sentence), `origin`/`destination` (`label`, `lon`, `lat`, `confidence`, `borough`,
`source`), `geocode_notes` (when fixed coordinates replaced a wrong GeoSearch match), `ors_routes`
(geometry, length, duration and **waytype intervals** of every ORS route, so presets can be re-scored
offline) and `result` (the full `score_route` result: all alternatives with scores, hotspots, notes,
percentiles; `crash_points` null for now).

```python
from crashcommute import presets
presets.list_presets()                 # id, mode, title, description, endpoints, main-route figures
presets.load_preset("bike-williamsburg-union-square")["result"]   # ScoreResult dict
```

Both read only the published file. `presets.build()` (≈12 ORS requests, cached) creates it;
`presets.refresh_offline()` re-scores it from the stored routes and runs after every reference rebuild.


## Phase 5 part 3 — Nov 20 (Osvaldo): chaining, bike lanes (v4), crash points

Current scoring policy: **`waytype-parent-links-v4`**. Tables built with v3 or older are refused.

### Chaining across wide streets (confirmed decision)

The street a sidewalk (or, from v4, a bike lane) piece takes is every same-named parallel carriageway chained
across the cross-section, **each within 40 m of the last, with no total width cap** (the search window grows
until no further carriageway is within 40 m). Both sides of the road count, including every carriageway and
service road of wide roads. City-wide, the widest chains are Queens Blvd (67 m, 5 carriageways), East Fordham
Rd (66 m, 4), Shore Pkwy (63 m, 3), Bruckner Blvd (62 m, 4) and Hillside Ave (58 m, 4); the 20 widest are in
notebook 09. **Park walkways beside a street** (within 15 m and parallel) count as that street's sidewalk:
intended behaviour.

### Bike lanes beside a street (policy v4)

The same rule applies to **bike** routes on ORS waytype **6** (cycleway) pieces: a cycleway within 15 m of, and
within 20° of, a non-limited-access surface street takes that street (same naming, chaining, crossing,
deduplication, 50%-segment and hotspot rules as sidewalks), so it counts that street's bike crashes. Explicit
links (`footway_links`) are tried first and win. Cycleway pieces within 15 m of a limited-access bridge or tunnel
keep the bridge rules (they stay uncovered, as before); cycleways with no street within 15 m stay uncovered
(`independent_path`). Data note: "Bike lanes beside a street take the cyclist crashes recorded on that street,
including at crossings."

Also fixed in this release: the segment check for sidewalk/bike-lane-matched segments used
`buffer(unary_union(projected pieces + road pieces))`, which on long routes could lose the road-piece area
(GEOS robustness). It now uses the identical set `buffer(projected) ∪ buffer(road pieces)`; 4 of 299
reference routes (walking) gained one matched segment.

### Crash points (`data/published/crashes_snapped.parquet`)

Recreated with `python -m crashcommute.crashes_snapped --publish`: the Phase 2a assignment on the published
layers, then **tie reconciliation**: only crashes exactly equidistant (< 1e-6 m) from two or more segments
under the Phase 2a rule (4,681 crashes, sitting on shared segment endpoints) may move, and a 0/1 integer program
per group of tied segments chooses the split that reproduces `segments_crashes`, `intersections_crashes` and
`hourly_crashes` exactly with the fewest moves (128 moved). Where tied crashes are identical in every published
count, which of them sits on which segment is not identifiable. The manifest entry records the tie note.

| Column | Type | Meaning |
| --- | --- | --- |
| `collision_id` | str | Crash ID (`h9gi-nx95`) |
| `element_type`, `element_id` | str, int | `intersection` (node_id) or `segment` (segment_id) |
| `outcome` | category | Phase 2a outcome (`node`, `segment_name_match`, `segment_nearest`) |
| `latitude`, `longitude` | float | Recorded crash location (EPSG:4326) |
| `crash_date`, `hour`, `time_unknown` | date, int8, bool | `hour` is meaningless when `time_unknown` |
| `severity` | category | `fatal` / `injury` / `pdo` |
| `walk`, `bike`, `bike_vehicle_any`, `drive_injury`, `fatal` | bool | Mode flags (Phase 2a definitions) |
| `persons_*`, `ped_*`, `cyc_*`, `mot_*` | int16 | People injured/killed |

399,498 rows (surface elements only), 10.6 MB. `score.load_layers` reads it after checking the manifest
checksum. **`RouteScore.crash_points`** lists the crashes that count toward the route's primary metric (walk:
`walk`; bike: `bike`; drive: all) on its matched segments and intersections, including sidewalk- and
bike-lane-matched ones, sorted by date: `collision_id`, `lon`, `lat`, `date` (YYYY-MM-DD), `hour` (null if
`time_unknown`), `severity`, `persons_injured`, `persons_killed`, `modes` (subset of `walk`, `bike`, `drive`).
The count equals the route's surface-street primary crashes. Limited-access expected crashes (corridor rates)
are not drawn; a data note gives their number. Sizes: longest drive reference route (39.6 km) 315 points, 90 KB
of JSON; longest bike reference route (19.7 km) 695 points, 184 KB; largest preset result (St. George → Brooklyn
Borough Hall, 3 routes) 2,708 points, 608 KB.

### Presets

`walk-jackson-heights-elmhurst` (0.49 km, below the shortest bin) was replaced by
`walk-jackson-heights-queens-center` (Jackson Heights–Roosevelt Av station coordinates → Queens Center Mall,
2.3 km). All presets carry `crash_points`; `preset_commutes.json` is 3.8 MB.


## Phase 6 — app support (Nov 20, Osvaldo)

No scoring rule changed. Two additions to `score.py`:

* **`RouteScore.sections`** (list, optional): consecutive stretches of the route with one status, for
  drawing. Each item: `status` (`covered_street`, `covered_highway`, or a not-covered reason:
  `off_street`, `no_usable_rate`, `port_authority`, `expressway_not_scored_for_mode`, `independent_path`,
  `unverified_path_type`), `covered` (bool), `km`, `geometry` (GeoJSON LineString, EPSG:4326, simplified to
  ~1 m). The not-covered km by status equal `coverage.not_covered_km`. Presets published before this field
  have no `sections`; `score.route_sections(geometry, mode, waytypes)` computes them from the stored ORS route.
* **`score_route` steps** are public so a UI can show the main route first: `resolve_places` (geocode +
  network check), `fetch_routes` (ORS, cached), `score_ors_route` (score_line + ORS fields + percentiles),
  `assemble` (validated `ScoreResult`). `score_route` is these four steps; its output is unchanged.

App (`app/app.py`, `src/crashcommute/app_logic.py`): results are cached per (policy, matching context,
mode, endpoints rounded to 5 decimals) in memory and in `APP_CACHE_DIR` (gzip JSON). Presets-only mode when
`ORS_API_KEY` is missing or ORS reports fewer than 20 requests left today (`app_logic.PRESET_RESERVE`).

