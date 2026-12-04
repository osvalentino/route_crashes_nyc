# Published analytical data

Current snapshot: November 28, 2026; interpretation reviewed November 24.
The manifest lists **15 files: 14 Parquets and one preset JSON**, approximately
52.0 MB in total. They support consuming results and rendering the website after
cloning; working outputs in `data/processed/` and raw caches remain ignored.

| File | Use |
|---|---|
| `segments.parquet` | Published road geometry and network element IDs |
| `intersections.parquet` | Consolidated node geometry and street names |
| `segments_crashes.parquet` | Road attributes with incident/casualty totals |
| `intersections_crashes.parquet` | Node attributes with incident/casualty totals |
| `hourly_crashes.parquet` | Mode/hour counts; exact-midnight placeholders excluded |
| `limited_access_rates.parquet` | Named-corridor densities and availability flags |
| `limited_access_yearly.parquet` | Corridor/year/mode counts and densities |
| `limited_access_corridors.parquet` | Named-corridor geometry and length diagnostics |
| `hotspots.parquet` | Injury-location cluster footprints, names and sensitivity flags |
| `reference_routes.parquet` | 600 routes and scores with mode, coverage, eligibility and waytypes |
| `reference_percentiles.parquet` | Current mode/length comparison groups and quantiles |
| `footway_links.parquet` | Explicit OSM source guards, sidewalk→segment and crossing→node links |
| `hotspot_elements.parquet` | Distinct hotspot/element membership; no incident IDs |
| `crashes_snapped.parquet` | 399,498 surface crash-point records with reconciled endpoint ties |
| `preset_commutes.json` | 12 real commutes, 29 routes, full results and cached ORS geometry/types |

Spatial Parquets use EPSG:32618 (metres); read them with GeoPandas. Plain count,
rate and membership tables use pandas. Preset GeoJSON and the crash-point
latitude/longitude columns use EPSG:4326. The static website exports compact
summaries and local maps without the individual incident IDs present in the app’s
crash-point source.

## Current scoring and comparisons

Policy: **`waytype-parent-links-v4`**. Walk/bike/drive reference counts are
200/200/200, with 191/193/198 eligible. All modes now have comparison groups,
with at least 50 eligible references per final bin (no bins need merging); the
target of 200 sampled routes per mode is met. A reference needs ≥50%
coverage, complete type intervals and an in-range length. Crash count does not
filter the reference distribution. A displayed user-route percentile additionally
needs at least five primary-mode crashes under the current low-data rule.

Explicit walking links are corridor-scoped evidence from the earlier 50-route
OSM audit. They are not the whole v4 matching policy: unresolved walking footways
and qualifying bicycle cycleways can also use geometric adjacent-street fallback.
Neither mechanism establishes that crashes occurred on that specific footway or
lane. Unknown/unsupported pieces remain uncovered. User/reference comparisons
require compatible policy and matching-context hashes. See the
[current reference report](../reports/reference_routes_report.md) and
[interface contract](../../docs/interfaces.md).

## Integrity and rebuilding

`manifest.json` records each file’s size, rows, checksum and source provenance.
Do not mix network builds: all element IDs refer to the specific published graph.
The original nine street, corridor and hotspot outputs remain byte-identical to their matching
analysis-manifest entries; later reference and crash-point files have their own
provenance. Read and verify the relevant entry rather than treating the original
publication commit as the source of every later file.

This set supports consuming results, not fully regenerating every historical fit.
Raw graph/query caches, original pipeline inputs and detailed hotspot assignments
remain outside Git. `crashes_snapped.parquet` is a later reconstruction: tie
reconciliation reproduces published segment/node/hourly totals, while the exact
assignment of otherwise indistinguishable tied incidents is not unique. It is
not a byte-identical replacement for the original hotspot input. Strict historical
hotspot reproduction needs inputs matching `phase3_manifest.json` hashes.

For current consumption:

```python
import geopandas as gpd
import pandas as pd
from crashcommute import config, presets
hotspots = gpd.read_parquet(config.PUBLISHED_DIR / "hotspots.parquet")
references = pd.read_parquet(config.PUBLISHED_DIR / "reference_routes.parquet")
example = presets.load_preset("walk-penn-grand-central")
```

Follow the [reproduction guide](../../docs/reproduce.md) for deliberate pipeline rebuilds; publish selected results
and their manifest together. After updating the published snapshot, run
`python -m crashcommute.site_assets` and `python src/crashcommute/site_verify.py`
before rendering. The checks reject stale website assets.

## Interpretation and historical snapshots

Mode groups overlap and cannot be added as disjoint totals. Corridor densities
use mapped road-edge km per calendar year, not traffic exposure; bridge/parent
extents can overlap. Missing rates are null, not zero. Hotspot footprints are
approximate and sensitivity/extent flags remain available to consumers.

[Hotspot methods](../reports/hotspots_report.md),
[corridor methods](../reports/limited_access_report.md),
[crash-point reconciliation](../reports/crashes_snapped_verification.md) and
[website findings](../../site/findings.qmd) describe the scope and limits.
The Nov 18 v1/v2 reports and notebooks 07–09 retain dated 150/291/299-route
results; their old eligibility and coverage figures are not current v4 results.
