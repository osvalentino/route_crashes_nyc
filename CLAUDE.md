# CLAUDE.md: How Crash-Prone Is My Commute?

MUSA 5500 (Penn) final project, by Osvaldo Aceves and Youni Chen.

## Project context

A public tool for NYC. A user enters an origin and a destination, picks walking,
cycling, or driving, and sees how many reported crashes happened along that route:
crashes per km for that mode, injuries and deaths, and the worst hours. The tool
also shows the route's percentile against ~1,000 reference routes of similar
length. It reports how common recorded crashes are on a route. **It never
claims to measure personal risk.** Keep this framing in all copy, labels, and the
report.

- **Study area:** all five boroughs.
- **Years:** 2021 to 2025 (full years, subject to coverage).
- **Planned stack:** pandas, GeoPandas, OSMnx, scikit-learn (HDBSCAN), a Panel
  app on Hugging Face Spaces, a Quarto site on GitHub Pages.

### Phases

0. Repo setup
1. Crash data collection and cleaning
2. Snap crashes to OSM street segments and aggregate
3. HDBSCAN injury hotspots
4. Reference routes (~1,000, binned by length)
5. Route scoring (OpenRouteService + NYC GeoSearch)
6. Panel app
7. Quarto site
8. (Optional) DOT traffic counts for exposure
9. Report
10. QA

## Folder layout

```
src/crashcommute/   importable package; all reusable logic lives here
  config.py         paths, CRS, study period, bbox, env-var secrets
  collect.py        SODA API download with paging, retry, and raw-page cache
  clean.py          dedupe, datetime, coordinate filter, severity/road-user/bike flags, GeoDataFrame
  report.py         cleaning report (Markdown + JSON)
  pipeline.py       `python -m crashcommute.pipeline`: Phase 1 end to end
  diagnostics.py    read-only pre-Phase-2 checks (stacked coords, missing coords, hour 0)
notebooks/          thin notebooks that call src functions and show results
data/raw/           API page cache + metadata (gitignored)
data/processed/     GeoParquet outputs (gitignored)
data/reports/       cleaning reports (committed)
app/                Panel app (Phase 6)
site/               Quarto site (Phase 7)
tests/              pytest
```

## Conventions

- Reusable code goes in `src/crashcommute/`. Notebooks stay thin: call functions,
  show tables and plots, and contain no core logic.
- Secrets come only from environment variables (`.env` is loaded by
  `crashcommute.config`; see `.env.example`). Never hardcode keys. The Socrata
  token is optional: code works without it and sends it as `X-App-Token` when present.
- Don't commit data or `.env`. Reports in `data/reports/` are small and committed.
- Use field names exactly as the dataset metadata gives them (see Decisions).
- Run `pytest` before committing.

## Decisions

- **Analysis CRS: EPSG:32618** (UTM 18N, meters), so buffers and lengths are in
  meters. Raw `latitude`/`longitude` (EPSG:4326) are stored alongside the geometry.
- **Data files:** GeoParquet in `data/processed/`.
- **Every cleaning step that drops rows logs a count and a reason**
  (`clean.CleaningLog`), and these feed `data/reports/cleaning_report.md`/`.json`.
- **Dataset:** `h9gi-nx95`, confirmed from `/api/views/h9gi-nx95.json`. Field quirks:
  - `collision_id` is a **text** column. For 2021–2025 every value is a 32-char
    hex hash (not the old integers). Keep it as a string; it's the dedupe key.
    Paging uses `$order=collision_id`, which sorts lexicographically but is
    still a stable total order.
  - Vehicle-type fields: `vehicle_type_code1`, `vehicle_type_code2`,
    `vehicle_type_code_3`, `vehicle_type_code_4`, `vehicle_type_code_5` (the
    underscore is inconsistent).
  - Metadata *labels* for `off_street_name`/`cross_street_name` are swapped
    ("CROSS STREET NAME" vs "OFF STREET NAME"). Use the field names.
  - `crash_date` is a floating timestamp (always midnight). `crash_time` is "HH:MM" text.
  - `location` duplicates lat/lon and isn't downloaded.
- **Date filter:** `crash_date` between 2021-01-01T00:00:00 and 2025-12-31T23:59:59.
- **Coordinate filter:** drop, in this order and counted separately: missing
  lat/lon, lat or lon exactly 0, outside bbox lat 40.49–40.92 / lon −74.27 to −73.68
  (inclusive). The bbox is a coarse filter: points in NJ/Westchester inside the
  box survive it (a borough-polygon check can follow in Phase 2).
- **Counts:** null injury/death counts become 0 and are cast to int64; null
  counts are noted in the report.
- **Severity:** `fatal` if any `*_killed` column > 0 (persons total *or* any
  road-user column), else `injury` if any `*_injured` > 0, else `pdo`.
- **Road-user flags:** `ped_injured_or_killed`, `cyclist_injured_or_killed`,
  `motorist_injured_or_killed` come from the matching injured/killed columns.
  Also `number_of_other_injured`/`_killed` = persons total − (ped + cyclist +
  motorist), floored at 0, plus `other_injured_or_killed`. About 10.7k crashes
  (2.4%) have people counted only in the totals, mostly e-bike, e-scooter and moped
  crashes, so **`cyclist_*` undercounts e-bike riders**. Phase 2+ cycling metrics
  should consider `bike_vehicle_involved` and/or `other_*`.
- **`bike_vehicle_involved`:** true if any of the 5 vehicle-type fields matches a
  bicycle/e-bike pattern (`clean.is_bike_type`). Values are lowercased, punctuation is
  removed, then a bike stem (bike/bicycle and observed misspellings or truncations)
  is matched with optional prefixes (e-, electric, pedal, citi...). Motorized
  look-alikes (motorbike, minibike, dirt bike, pocket bike, moped, scooters) are
  excluded. E-bikes count as bikes. Matched values are listed in the cleaning report.
  **Pedicabs are not matched** (157 rows; open question for review). "BK" (1 row) is
  too ambiguous and isn't matched. Vehicle-type text is often cut at 10 characters
  ("GAS SCOOTE"), which the matcher allows for.
- **Times:** exactly 00:00 is a partial placeholder for unknown time (1.77% of crashes vs
  0.48%/0.33% at exactly 23:00/01:00; ~6.1k excess). **Plan:** keep these crashes for location
  counts, but exclude exactly-00:00 from hour-of-day / "worst hours" stats (pending team OK).
  17% of times are exactly on the hour (rounding).
- **Coordinate coverage is uneven by road type (see `data/reports/diagnostics.md`).**
  In 2021–2023, 92–97% of bridge/tunnel crashes and ~18–19% of limited-access crashes
  have no coordinates (5–8% on other streets). This was fixed in 2025. Pooled rates will
  undercount bridges and expressways. Phase 2 must handle this (name-based recovery
  and/or 2025-based rates for those classes, or a visible caveat).
- **Geocoder change in 2025:** the same intersection gets a slightly different exact
  coordinate before and after 2025. Never group by exact lat/lon across years; snap
  to segments instead.
- **Stack types:** no real placeholder geocodes (2 small multi-approach sites flagged).
  ~1,300 highway/bridge "reference points" hold ~33k crashes (position along the highway
  is approximate). 29% of crashes are address-only (`off_street_name`), and the biggest
  address stacks are malls, parking and venue sites. Use a max snap distance.
- **Incomplete-month flag:** a month is flagged if it's below 80% of the median of
  the 6 surrounding months or of the same calendar month in other years.

## Phase log

(Update at the end of each session.)

### Session 1 (2026-11-10): Phases 0 and 1 complete
- Repo scaffold, `environment.yml`, editable package, `.env.example`, docs.
- Cloud environment note: NYC Open Data (`data.cityofnewyork.us`) needed adding to
  the session's network allowlist.
- Confirmed dataset `h9gi-nx95` and its field names (see Decisions). Downloaded
  487,929 rows (2021–2025), matching the server count, in 10 × 50k pages (~8 min;
  cached in `data/raw/`).
- Cleaning: 0 duplicate IDs; dropped 32,829 missing coords (6.73%), 5,491 zero
  coords (1.12%), 0 outside bbox → **449,609 final rows** (92.15%).
  1 null `number_of_persons_injured` was set to 0.
- Valid-coordinate share by year: 91.3 / 89.6 / 92.1 / 91.7 / 96.9% (2021–2025).
  It jumps around Nov 2024, and `borough` missingness drops (31% → 8%), which
  suggests an upstream geocoding change. No month flagged incomplete; 2025-12 looks
  complete (dataset updated 2026-11-09).
- Outputs: `data/processed/crashes_2021_2025.parquet` (EPSG:32618, 43 cols),
  `data/reports/cleaning_report.{md,json}`, `notebooks/01_collect_and_clean.ipynb`.
- 49 pytest tests pass; notebook runs end to end (~20 s with cache).
- Open questions: include pedicabs as bikes? How to treat `other_*` (e-scooter/moped)
  injuries for the cycling mode? Should hour 0 be excluded from "worst hours"?
- Next (Phase 2): see Session 2. Use borough polygons (`collect.fetch_borough_boundaries`, `gthc-hcne`)
  for a land check (0.28% of points fall outside them, mostly on bridges);
  ~38% of crashes share a coordinate with ≥10 others (intersection stacking).

### Session 2 (2026-11-10): pre-Phase-2 diagnostics
- Added `crashcommute.diagnostics`, `notebooks/01b_diagnostics.ipynb` and
  `data/reports/diagnostics.md`. Cleaned data was not changed. Added
  `collect.fetch_police_precincts` (`y76i-bdw7`) and a generic `fetch_geojson_layer`.
  67 tests pass.
- Stacks: 24% of crashes sit alone, 38% in stacks of 2–9, 32% in 10–49, 6% in 50+.
  Of the 8,773 locations with 10+ crashes: 6,924 surface intersections, 1,250 highway
  mainline points, 320 interchanges, 225 address points, 54 bridge/over-water points.
  Only 2 placeholder suspects (Queens Plaza 2025, a Triborough approach 2021). The 79
  stacks near centroids are ordinary intersections.
- Missing coordinates: the drop rate is even by borough (3–4%) and severity (fatal 11.7%
  vs about 7.8%), but heavily concentrated on bridges and highways in 2021–2024 (see
  Decisions). 41% of dropped crashes have on + cross street (geocodable later), and 41%
  have only an on-street name (72% of those are bridge or highway names).
- Hour 0: excess at exactly 00:00 ≈ 1.4% of crashes each year (1.7% in 2025).
- Phase 2 to-dos from diagnostics: (1) snap highway reference points by road name,
  not nearest segment; (2) max snap distance ~25–30 m, and log unsnapped crashes
  (address/parking-lot stacks); (3) decide how to correct the bridge/highway
  undercount; (4) exclude exactly-00:00 from hour-of-day stats.
