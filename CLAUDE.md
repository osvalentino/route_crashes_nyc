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
- **`bike_vehicle_involved`:** true if any of the 5 vehicle-type fields matches a
  bicycle/e-bike pattern (`clean.is_bike_type`). Values are lowercased, punctuation is
  removed, then a bike stem (bike/bicycle and observed misspellings or truncations)
  is matched with optional prefixes (e-, electric, pedal, citi...). Motorized
  look-alikes (motorbike, minibike, dirt bike, pocket bike, moped, scooters) are
  excluded. E-bikes count as bikes. Matched values are listed in the cleaning report.
- **Incomplete-month flag:** a month is flagged if it's below 80% of the median of
  the 6 surrounding months or of the same calendar month in other years.

## Phase log

(Update at the end of each session.)
