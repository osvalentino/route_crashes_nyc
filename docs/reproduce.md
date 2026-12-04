# Run and reproduce the project

Start with the [root README](../README.md) for the project story, current progress
and live links. Run the commands below from the repository root.

## Choose the level of reproduction

| Goal | Required inputs | Network / credentials |
|---|---|---|
| Read published data, run tests, explore app presets | Tracked `data/published/` | None after dependencies are installed |
| Render the research website | Tracked site assets and Quarto 1.8.25 | No API key or live app |
| Regenerate website assets or re-score existing reference routes | Published data and Python environment | No live routing calls |
| Score a new origin/destination | Published data | NYC GeoSearch and an `ORS_API_KEY` |
| Rebuild crash cleaning, street matching, corridors or hotspots | Raw downloads, graph/query caches and intermediate pipeline outputs | Downloads or shared original inputs; see below |

The published snapshot is ready to consume. It is not a complete archive of all
raw inputs needed to recreate every historical fit byte for byte.

## Install the environment

```bash
conda env create -f environment.yml
conda activate crashcommute
```

`environment.yml` installs the package with `pip install -e .`, so notebooks and
scripts can import `crashcommute`. Quarto is a separate installation; CI uses
**1.8.25**. On the original development Mac it is also available at
`/Applications/RStudio.app/Contents/Resources/app/quarto/bin/quarto`.

If using Jupyter, register the kernel once and select **Python (crashcommute)**:

```bash
python -m ipykernel install --user --name crashcommute --display-name "Python (crashcommute)"
```

For live services only:

```bash
cp .env.example .env
```

Configure `ORS_API_KEY` locally. `SOCRATA_APP_TOKEN` is optional for crash-data
downloads. `.env` and its variants are ignored; never commit keys or API caches.

## Explore and verify the published snapshot

```bash
pytest -q
python src/crashcommute/site_verify.py
panel serve app/app.py --show
```

The app needs no routing key for presets. The verifier checks published-file and
site-asset hashes and matches the twelve preset summaries to their source.

```python
import geopandas as gpd
import pandas as pd
from crashcommute import config, presets, score

hotspots = gpd.read_parquet(config.PUBLISHED_DIR / "hotspots.parquet")
references = pd.read_parquet(config.PUBLISHED_DIR / "reference_routes.parquet")
example = presets.load_preset("walk-penn-grand-central")

# No geocoding or routing call: score a supplied WGS84 line against published layers.
result = score.score_line(
    {"type": "LineString", "coordinates": [[-73.99, 40.73], [-73.98, 40.74]]},
    "bike",
)

# Live services required: use your own local ORS key.
# result = score.score_route("350 5th Ave", "Battery Park", "walk")
```

Full result fields, matching rules and comparison eligibility are documented in
[the interface contract](interfaces.md). Mode groups overlap; do not sum them as
disjoint crash totals.

## Website assets and local preview

To preview the committed website, run `quarto preview site --port 8765`.
After deliberately changing published inputs or asset-generation code:

```bash
python -m crashcommute.site_assets
python src/crashcommute/site_verify.py
quarto render site
```

Rendering writes ignored `site/_site/`; Quarto metadata is also ignored. Keep the
small generated maps, JSON and include in Git: the website builds from those
assets without Python analysis, network tiles or external API calls. Input/asset
hashes prevent silently mixing snapshots. See [the website guide](../site/README.md).

## Rebuild the underlying analysis

These commands write working data and reports. Preserve the finalized November
28 snapshot unless the team deliberately agrees to publish a new analysis.

### Collect and clean crashes

```bash
python -m crashcommute.pipeline
```

Downloads NYC Open Data crash records for 2021–2025, caches API pages in
`data/raw/`, and writes `data/processed/crashes_2021_2025.parquet` plus cleaning
reports. Subsequent runs reuse cached pages; `--force` refreshes them.

### Build the network and assign crashes

```bash
python -m crashcommute.phase2a
python -m crashcommute.phase2a_qa
```

Requires cleaned crashes and a working Overpass service or the team's cached NYC
OSM drive graph. `OVERPASS_URL` selects another API base; `--force-download`
replaces the cached network. Default snapping radius is 25 metres. The offline QA
command reopens exports, checks conservation/checksums, compares radii and renders
map windows. Detailed review tables go to ignored `data/reports/audit/`.

If OSM is temporarily unavailable, `python -m crashcommute.phase2a --prepare-inputs`
creates limited-access inputs and name-review tables only. It does not certify a
network or completed street matching.

### Estimate named-corridor densities

```bash
python -m crashcommute.phase2b
```

Requires the preceding outputs and their raw Overpass JSON cache. It combines
coordinate-accepted and coordinate-rejected incidents by corridor name. The
primary denominator is NYC-clipped **mapped road-edge kilometres per calendar
year**, not centreline length or traffic exposure. Null lengths/rates remain
explicit. See [the corridor report](../data/reports/limited_access_report.md).

### Find injury-crash hotspots

```bash
python -m crashcommute.phase3
```

Requires the original street-matching outputs. It prepares distinct surface-street
injury sites, excludes highway reference points/uncertain matches, fits HDBSCAN,
compares parameters and validates exports. **Exact historical reproduction needs
inputs matching `phase3_manifest.json` hashes.** The later reconciled published
crash-point file reproduces aggregate totals, but cannot replace the original
incident assignment byte for byte. See [the data guide](../data/published/README.md)
and [hotspot report](../data/reports/hotspots_report.md).

### Reconstruct crash points and refresh comparisons

```bash
python -m crashcommute.crashes_snapped --publish
```

Requires cleaned crashes and the published network. It reconciles exact-distance
ties against the published street/junction/hour totals and publishes only after
verification. This changes the published crash-point file and manifest.

For an offline reference check that does not publish new tables:

```bash
python -m crashcommute.reference rebuild --no-publish
```

For an intentional refresh, `python -m crashcommute.reference rebuild` publishes
tables and refreshes presets. To collect additional routes, use
`python -m crashcommute.reference topup --max-requests 150`; it calls ORS and keeps
a request reserve. The 200-routes-per-mode target has already been reached.
Reference eligibility depends on coverage, type metadata and length; displaying a
user-route percentile additionally requires at least five primary-mode crashes.
See [the current comparison report](../data/reports/reference_routes_report.md).

## What belongs in Git

- **Keep:** source, tests, notebooks, reports/manifests, selected figures,
  `data/published/` and its checksum manifest, and generated static site assets.
- **Ignore:** `.env`, raw downloads, API/graph caches, `data/processed/`, detailed
  audits, Python caches, rendered `site/_site/` and local Space clones.
- **Retain as history:** dated matching reports and notebooks 07–09. Their older
  cohorts are evidence of development, not the current analytical snapshot.

Follow [the notebooks](../notebooks/README.md) and [reports index](../data/reports/README.md)
to navigate this evidence. App packaging/deployment is documented in
[app/README.md](../app/README.md); website deployment is in
[site/README.md](../site/README.md).
