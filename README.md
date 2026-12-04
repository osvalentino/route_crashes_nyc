# How Crash-Prone Is My Commute?

**Explore what five years of recorded crashes reveal about a New York City journey.**

A MUSA 5500 project at the University of Pennsylvania, by **Osvaldo Aceves and Youni Chen**.

[Explore the website](https://osvalentino.github.io/route_crashes_nyc/) ·
[Try your own route](https://ovaceves-nyc-crashes.hf.space/app) ·
[Browse published examples](https://osvalentino.github.io/route_crashes_nyc/commute.html)

Choose walking, cycling or driving to see recorded crashes along a route, data
coverage, injuries and deaths, hourly patterns, and a comparison with similar-length
routes. These are descriptions of the crash record—not estimates of your personal
injury probability or recommendations for the safest route.

## Start here

| What you want to do | Where to go |
|---|---|
| Understand the project and its findings | [Website overview](https://osvalentino.github.io/route_crashes_nyc/) → [Findings](https://osvalentino.github.io/route_crashes_nyc/findings.html) → [Data and methods](https://osvalentino.github.io/route_crashes_nyc/methods.html) |
| Explore a journey | [Interactive app](https://ovaceves-nyc-crashes.hf.space/app); enter endpoints or choose a preset |
| See results without a live app or API key | [Twelve published commutes](https://osvalentino.github.io/route_crashes_nyc/commute.html), with 29 route alternatives |
| Use our data | [Published-data guide](data/published/README.md), including schemas, provenance and checksums |
| Follow the analysis | [Notebook guide](notebooks/README.md) and [reports index](data/reports/README.md) |
| Run or rebuild the project | [Quick start below](#run-locally) and [reproduction guide](docs/reproduce.md) |

The website explains the research and keeps its examples available independently
of the app. The app lets you explore your own origin and destination; its free
hosting may need time to wake up.

## Follow the project

The project follows the evidence from source records to a route a person can
explore. Corridor estimates and hotspots are complementary analyses; the website
and app are two ways to use the same published results.

```mermaid
flowchart LR
    A[Crash records] --> B[Cleaning and quality checks]
    B --> C[Street and junction matching]
    B --> D[Named-corridor estimates]
    C --> E[Injury-location hotspots]
    C --> F[Route summaries]
    D --> F
    E --> F
    F --> G[Mode and length comparisons]
    G --> H[Published data and presets]
    H --> I[Research website]
    H --> J[Interactive route app]
```

### Prepare the data

**Implemented and documented.** Collect NYC police-reported crashes for
2021–2025, clean fields and road-user categories, and examine missing/stacked
coordinates and ambiguous times. Of 487,929 source records, **449,609 have usable
coordinates**. Records excluded from point mapping can still contribute to
named-corridor analysis when their road names are usable.

Follow [collection and quality checks](notebooks/README.md#prepare-the-data) and
inspect the [cleaning report](data/reports/cleaning_report.md) and
[data diagnostics](data/reports/diagnostics.md).

### Build spatial evidence

**Implemented; outputs and validation evidence are published.** Assign
surface-street incidents to OSM streets and junctions, then develop two
complementary views:

- **Named corridors:** include bridges, tunnels and expressways, recovering
  **13,950 coordinate-rejected records** through road names.
- **Injury locations:** identify **478 hotspot clusters**, of which **433 are
  sensitive to parameter choices**. Keep that uncertainty visible.

Follow [the spatial analysis notebooks](notebooks/README.md#build-spatial-evidence)
and read the [street-matching](data/reports/snapping_report.md),
[corridor](data/reports/limited_access_report.md) and
[hotspot](data/reports/hotspots_report.md) reports.

### Score and compare journeys

**Implemented with a finalized November 28, 2026 analytical snapshot.** Match a
walking, cycling or driving route to the published layers. Summarize recorded
crashes, injuries/deaths, hourly patterns and covered length; mark uncovered
sections explicitly. Compare density with routes of the same mode and similar
length.

The comparison cohort contains **600 reference routes, 200 per mode**. Eligible
references number **191 walking, 193 cycling and 198 driving**. Twelve published
commutes include **29 route alternatives**. The versioned data contains **15 files**
(14 Parquets and one preset JSON, about 52 MB).

Use [the scoring/comparison guide](notebooks/README.md#score-and-compare-journeys),
[current comparison report](data/reports/reference_routes_report.md) and
[published-data guide](data/published/README.md). Historical experiments are
separated in the notebook guide because their saved outputs predate this snapshot.

### Publish the experience

**Website and app are deployed.** The six-page
[research website](https://osvalentino.github.io/route_crashes_nyc/) explains the
findings and methods, and provides static examples that work independently of
live routing. The [interactive app](https://ovaceves-nyc-crashes.hf.space/app)
accepts a user's own endpoints and travel mode.

As checked **December 3, 2026**, the Space is running and its deployed interface
source matches the repository, including the units toggle and search-box fix.
This source/availability check was not a new live-routing test. See
[website maintenance](site/README.md) and [app setup](app/README.md).

### Validate the release and identify what remains

**Available:** offline tests, published-data checksums, generated-site verification
and recorded analysis checks. **Still to verify:** completion of the partner
cross-review, a final end-to-end live-route check and course submission checks.
The [reports index](data/reports/README.md), [reproduction guide](docs/reproduce.md)
and [submission text](docs/submission.md) support that review.

The citywide year/mode explorer and compatible traffic/exposure data are
**future extensions**, separate from the current delivered scope. Interface and
documentation updates do not change the frozen analytical snapshot.

## Run locally

From the repository root, create the environment once:

```bash
conda env create -f environment.yml
conda activate crashcommute
```

The environment installs `crashcommute` as an editable package. Published data is
already in the repository; downloading raw crashes or rebuilding the network is
not required to explore the results.

**Run the app:**

```bash
panel serve app/app.py --show
```

Without an `ORS_API_KEY`, the twelve presets remain available. To enable live
routing, copy `.env.example` to `.env` and configure your own OpenRouteService key
locally. See [app setup and deployment](app/README.md).

**Preview the website** ([Quarto](https://quarto.org/docs/get-started/) is installed separately):

```bash
quarto preview site --port 8765
```

**Check the repository:**

```bash
pytest -q
python src/crashcommute/site_verify.py
```

These checks use local data and need no API keys. For asset generation, a complete
site build, Python usage and pipeline rebuilds, follow [the reproduction guide](docs/reproduce.md).

## Find your way around the repository

| Directory | Purpose |
|---|---|
| [`src/crashcommute/`](src/crashcommute/) | Reusable data preparation, spatial matching, scoring and site-asset code |
| [`notebooks/`](notebooks/README.md) | A guided analysis sequence, with historical scoring experiments identified |
| [`data/published/`](data/published/README.md) | Versioned inputs consumed by the app and website |
| [`data/reports/`](data/reports/README.md) | Results, validation evidence, manifests and figures |
| [`app/`](app/README.md) | Panel interface and Hugging Face deployment packaging |
| [`site/`](site/README.md) | Quarto pages, local map/data assets and Pages build configuration |
| [`docs/`](docs/) | [Reproduction](docs/reproduce.md), [technical contracts](docs/interfaces.md) and [submission checklist/text](docs/submission.md) |
| [`tests/`](tests/) | Offline automated tests |

`data/raw/`, `data/processed/` and detailed local audits are ignored working
folders. They are distinct from the versioned data in `data/published/`.
[PROJECT_GUIDE.md](PROJECT_GUIDE.md) retains the team's development decisions and historical log.
Development uses `youni` and `valentino`; changes reach `main` through pull requests.

## Read the results with their limits

- **No travel-exposure denominator.** Counts and crashes per covered kilometre
  describe recorded incidents, not risk per person or trip.
- **Coverage matters.** Uncovered sections are unavailable, not zero-crash streets.
  Sidewalks and nearby cycleways may inherit adjacent-street context; that is not
  evidence of incidents on that specific path or lane.
- **Comparisons are conditional.** Percentiles use sampled routes of the same mode
  and similar length. They are not probabilities of injury.
- **Locations are approximate.** Hotspot sensitivity flags and named-corridor
  estimates remain part of the result rather than being hidden.

## Sources and licences

- **NYPD / NYC Open Data:** [Motor Vehicle Collisions – Crashes](https://data.cityofnewyork.us/d/h9gi-nx95)
  (`h9gi-nx95`) and borough boundaries (`gthc-hcne`), under the
  [NYC Open Data terms of use](https://opendata.cityofnewyork.us/overview/#termsofuse).
- **OpenStreetMap:** street network and path tags, downloaded via OSMnx/Overpass.
  © OpenStreetMap contributors; derived network layers are subject to the
  [Open Database License](https://www.openstreetmap.org/copyright).
- **[OpenRouteService / HeiGIT](https://openrouteservice.org/):** walking, cycling
  and driving directions based on OSM data.
- **[NYC GeoSearch](https://geosearch.planninglabs.nyc/):** geocoding and address suggestions.
- **Esri World Gray Canvas:** app basemap tiles.

Code is released under the [MIT License](LICENSE). Dataset terms are separate
from the code licence; see the [published-data guide](data/published/README.md).
