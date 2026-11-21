# How Crash-Prone Is My Commute?

*MUSA 5500 (Penn) final project by Osvaldo Aceves and Youni Chen.*

A public tool for New York City. Enter an origin and a destination, pick walking,
cycling, or driving, and see how many reported crashes happened along that route
from 2021 to 2025: crashes per km for that mode, injuries and deaths, and the
worst hours. The tool also shows how the route ranks against a growing set of
reference routes of similar length. It describes how common *recorded* crashes
are on a route. It does not measure anyone's personal risk.

Data: NYC Open Data, [Motor Vehicle Collisions – Crashes](https://data.cityofnewyork.us/d/h9gi-nx95) (`h9gi-nx95`).

## Website

[Commute NYC — recorded crashes in context](https://osvalentino.github.io/route_crashes_nyc/)

The Quarto site includes 12 actual preset commutes with route alternatives,
coverage, recorded crashes/corridor estimates and provisional percentiles.
The static examples need no API key or live Panel app. The Pages URL is the
configured deployment target; first activation requires the repository owner to
select **Settings → Pages → Source: GitHub Actions**. The build/deploy workflow
publishes subsequent `main` updates automatically when Pages is enabled.
Until activation, the rendered site is available as the workflow's
`commute-nyc-site` artifact. See [website setup](site/README.md).

## Setup

```bash
conda env create -f environment.yml
```

```bash
conda activate crashcommute
```

```bash
cp .env.example .env   # optional: add SOCRATA_APP_TOKEN, later ORS_API_KEY
```

`environment.yml` installs this repo as an editable package (`pip install -e .`),
so `import crashcommute` works from notebooks and scripts.

Register the environment's Jupyter kernel once, then choose **Python
(crashcommute)** for the Phase 2a notebook:

```bash
python -m ipykernel install --user --name crashcommute --display-name "Python (crashcommute)"
```

## Phase 1: crash data

Download, clean, and write `data/processed/crashes_2021_2025.parquet` plus
`data/reports/cleaning_report.md`:

```bash
python -m crashcommute.pipeline
```

Raw API pages are cached in `data/raw/`, so later runs don't download again
(pass `--force` to refresh). `notebooks/01_collect_and_clean.ipynb` runs the same
steps and plots the results.

```bash
pytest
```

## Phase 2a: network and crash layers

After Phase 1:

```bash
python -m crashcommute.phase2a
python -m crashcommute.phase2a_qa
```

The first run downloads the NYC OSM drive network; later runs reuse its local
cache. `--force-download` intentionally replaces it; `--radius` changes the
intersection snapping tolerance (default 25 metres). If Overpass is unavailable,
select another API base URL with `OVERPASS_URL` and retry. Downloads use an
identifiable project User-Agent. The graph metadata records the selected node.

Outputs include segments, intersections, assigned crashes, mode/count layers,
hourly counts, and the two limited-access crash inputs for Phase 2b. A snapping
report and checksummed manifest are written to `data/reports/` after export
validation succeeds; detailed name-review CSVs go into its ignored `audit/` folder. See
[the handoff contract](docs/interfaces.md) for filenames, keys, units and caveats.
Full-city downloads require a working public Overpass service or a shared cached
graph; unit/integration tests use synthetic data and do not require network access.
The QA command reopens the exported files, verifies checksums and conservation,
compares five snapping radii, and renders eight map windows. It makes no API
requests. See [the Phase 2a notebook](notebooks/02_network_and_snapping.ipynb)
and [the main Phase 2a report](data/reports/snapping_report.md) for the results.
Git keeps this report, the data manifest, notebook and two QA figures. Detailed
CSV review tables and run/package JSON live in `data/reports/audit/` (gitignored)
and can be regenerated or shared with the data package.

To prepare only the crash inputs and name-review tables while OSM is unavailable:

```bash
python -m crashcommute.phase2a --prepare-inputs
```

This writes the two limited-access inputs and ignored name-review tables. It
does **not** create or certify the network, snapped layers, or final manifest.

## Phase 2b: named corridor densities

After Phase 2a, retain its raw Overpass JSON cache and run offline:

```bash
python -m crashcommute.phase2b
```

This combines incidents with and without usable coordinates, reconstructs named
road/bridge/tunnel geometry from the cached snapshot, clips it to NYC and exports
`data/processed/limited_access_rates.parquet`, annual counts, corridor geometry
and incident provenance. The primary density uses **mapped road-edge kilometres**,
not route/centreline kilometres or traffic exposure. Missing/ambiguous lengths
produce null rates with explicit reasons. Calendar-year annualization includes
zero-count years; it does not divide by years with positive records.

See [the Phase 2b report](data/reports/limited_access_report.md),
[notebook](notebooks/03_limited_access_rates.ipynb), and
[output contract](docs/interfaces.md#phase-2b-output-contract).
Only the report, small manifest, one coverage figure and notebook are public
analysis artifacts. Detailed source tables stay in ignored
`data/reports/audit/phase2b/`; generated datasets remain gitignored.

## Layout

See [CLAUDE.md](CLAUDE.md) for the folder layout, conventions, and decisions log.

### Phase 3: injury-crash hotspots

Run `python -m crashcommute.phase3` after Phase 2a in the `crashcommute` environment.
It writes ignored `data/processed/hotspots.parquet`, incident assignments and fit sites,
compares HDBSCAN parameters and 25/50 m site bins, and validates reopened exports.
See the [hotspot report](data/reports/hotspots_report.md),
[thin notebook](notebooks/04_hotspots.ipynb) and [data contract](docs/interfaces.md).
Hotspots describe distinct recorded injury locations on surface streets; highway reference
points and uncertain matches are excluded. They are not exposure-adjusted risk.

### Ready-to-use data for collaborators

Nine selected Phase 2a/2b/3 Parquets are committed in
[`data/published/`](data/published/README.md), approximately 33.6 MB total.
Pull this branch to use the network, crash aggregates, hourly counts, corridor
summaries/geometry and hotspots without regenerating them. The directory includes
a checksum manifest and reading instructions. Working outputs in `data/processed/`
and raw data/caches remain ignored; full regeneration still needs the documented
pipeline inputs.

## Phase 7 website

The [Quarto website](site/README.md) now has an editorial homepage, data/methods,
an interactive hotspot explorer, corridor comparisons and 12 real preset commutes
with 29 route choices.
Preview locally with `quarto preview site --port 8765`; build with `quarto render site`.
The build uses committed lightweight map/data assets and needs no API keys.
Planned Pages URL: <https://osvalentino.github.io/route_crashes_nyc/> (not yet deployed).
The GitHub workflow builds a downloadable review artifact and deploys main to Pages
after the owner enables its Actions source. The Panel app deployment remains separate.

### Phase 5: route scoring (`score_route`)

```python
from crashcommute import score
score.score_route_stub("Union Square", "Times Square", "walk")      # fixed example, no network
score.score_route("350 5th Ave", "Battery Park", "walk")             # GeoSearch + OpenRouteService + scoring
score.score_line({"type": "LineString", "coordinates": [[-73.99, 40.73], [-73.98, 40.74]]}, "bike")
```

Inputs are read only from `data/published/`. `score_route` needs `ORS_API_KEY` in `.env`
(sent in the `Authorization` header); GeoSearch needs no key. Errors are returned as
`{"status": "error", "error": {...}}`. Schema and scoring rules: [interfaces](docs/interfaces.md);
validation: [notebook 05](notebooks/05_score_route.ipynb). Counts are recorded crashes, not risk.

### Phase 4: reference routes and percentiles

Daily top-up toward 200 reference routes per mode (the ORS key allows 200 requests/day; 25 are always
kept in reserve):

```bash
python -m crashcommute.reference topup --max-requests 150
```

It samples new origin-destination pairs (most under-filled length bins first), stops after N requests or
when ORS reports 25 or fewer left (and refuses to start below that), then re-scores every reference route
offline with `score_line`, rebuilds and republishes `reference_percentiles.parquet` and
`reference_routes.parquet`, re-scores the preset commutes, and prints routes per mode and bin, eligible
counts, requests left and the estimated days to finish. After a scoring change, rebuild without ORS:

```bash
python -m crashcommute.reference rebuild
```

Bins: walk 0.5-1.5 / 1.5-3 / 3-5 km, bike 1-4 / 4-8 / 8-20 km, drive 2-8 / 8-15 / 15-40 km. Reference
routes count when at least half their length has crash data (crash count is not used). See
[notebook 06](notebooks/06_reference_routes.ipynb), [notebook 08](notebooks/08_phase5_part2.ipynb) and
[the interface contract](docs/interfaces.md).

### Phase 5 part 2: preset commutes, sidewalks, crash points

```python
from crashcommute import presets
presets.list_presets()                        # 12 fixed commutes, no network
presets.load_preset("walk-penn-grand-central")  # full score_route result (all ORS alternatives)
```

`data/published/preset_commutes.json` holds the presets' routes, scores, hotspots, notes, percentiles and
crash points, so the website and app never need live routing. Walking routes on sidewalks and bike routes on
protected bike lanes take the crashes of the street beside them, across all its carriageways (scoring policy
`waytype-parent-links-v4`, `crashcommute.sidewalk_fallback`).

```bash
python -m crashcommute.crashes_snapped --publish
```

recreates the crash-to-street assignment on the published network, reconciles crashes that sit exactly on a
shared segment endpoint (equal distance to two segments) so the counts reproduce the published Phase 2a tables
exactly, and publishes `data/published/crashes_snapped.parquet`, which fills each route's `crash_points`. See
[notebook 09](notebooks/09_phase5_part3.ipynb) and `data/reports/crashes_snapped_verification.md`.


### Rebuild reference scores after the path-matching correction

The scorer now requires original-geometry ORS waytype intervals before borrowing
nearby road counts. Independent paths and unresolved footways are explicitly
uncovered; verified walking sidewalks/crossings use explicit parent-element links. Old distance-only percentile tables are not compatible.

```bash
python -m crashcommute.reference_rebuild --max-requests 150 --publish
```

Configure `ORS_API_KEY` locally to refresh the same 150-reference OD cohort; the
metadata-bearing cache is resumable and the 25-request daily reserve is respected.
With no key/cache, the default zero-request run audits missing types and withholds
publication. See the [matching review](data/reports/route_matching_review.md),
[rebuild report](data/reports/route_matching_rebuild.md) and updated data contract.

The Nov 18 corrected snapshot retains 150 reference OD pairs (50 per mode).
Eligible under `waytype-parent-links-v2`: walk 6, bike 37, drive 50. Percentile lookup now enforces at least 50
eligible references: walk/bike comparisons are withheld, not fabricated from tiny
samples. Their recorded covered-road counts remain available with explicit
coverage/footway limitations. Driving comparisons are provisional (50/200 target).
See [the executed correction notebook](notebooks/07_matching_correction.ipynb).

### Audit unresolved walking sidewalks

`python -m crashcommute.sidewalk_audit --download` queries OSM around the 50
walking reference routes; later omit `--download` to reuse the cache offline.
The audit distinguishes rule-supported parent-street candidates, explicit
independent paths and ambiguity using semantic tags, side-specific sidewalk
labels, shared crossing nodes and bridge/tunnel/layer checks. It does not change
scores or published data. See [the evidence and limitations](data/reports/sidewalk_audit.md).
Detailed GeoParquet/CSV review files remain under ignored
`data/reports/audit/sidewalks/`; the report includes three map examples.

### Apply verified sidewalk and crossing links

The walking scorer can recover type-7 coverage through explicit OSM evidence:
unique parent street segments for sidewalks, unique ground-level junctions for
crossings. It does not assign arbitrary nearby roads to paths. The reusable
`footway_links.parquet` and incident-free `hotspot_elements.parquet` are published
with base-layer checksums; ordinary user routes and references use the same links.
The layer covers the queried reference-route corridors, not all NYC sidewalks.
See [integration results and reproduction](data/reports/footway_integration.md).


### Phase 6: the route app (Panel, Hugging Face Spaces)

**App:** <https://huggingface.co/spaces/YOUR-HF-USERNAME/how-crash-prone-is-my-commute> (placeholder until the
Space is created).

```bash
panel serve app/app.py --show
```

Type a start and an end (or click the map), pick walk, bike or drive, and press **Score route**; or pick
one of the twelve preset commutes, which need no network. Live routing reads `ORS_API_KEY` from the
environment; without it, or with fewer than 20 ORS requests left today, the app shows presets only.
Deployment steps (Docker Space, `ORS_API_KEY` secret, `app/build_space.sh`) are in
[app/README.md](app/README.md); screenshots are in `app/screenshots/`.

