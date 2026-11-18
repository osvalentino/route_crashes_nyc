# Published analytical data

Selected, versioned Phase 2a/2b/3 outputs for Osvaldo's reference-route/scoring work
and the app/site. These nine Parquets are available after cloning or pulling this
branch; no raw-data download is needed to read them. Total size: approximately
33.6 MB. Generation outputs under `data/processed/` remain ignored.

| File | Use |
| --- | --- |
| `segments.parquet` | Road geometry and network element IDs |
| `intersections.parquet` | Node geometry and street names |
| `segments_crashes.parquet` | Road attributes with crash/casualty totals |
| `intersections_crashes.parquet` | Node attributes with crash/casualty totals |
| `hourly_crashes.parquet` | Mode/hour crash counts; unknown midnight times excluded |
| `limited_access_rates.parquet` | Named-corridor densities and availability flags |
| `limited_access_yearly.parquet` | Corridor/year/mode counts and densities |
| `limited_access_corridors.parquet` | Named-corridor geometry and length diagnostics |
| `hotspots.parquet` | Injury-location cluster footprints, names, counts and sensitivity flags |

Read spatial layers with `geopandas.read_parquet`; read hourly/rate/yearly tables
with `pandas.read_parquet`. All spatial geometries use EPSG:32618 (metres).

```python
import geopandas as gpd
from crashcommute import config
segments = gpd.read_parquet(config.DATA_DIR / "published/segments_crashes.parquet")
hotspots = gpd.read_parquet(config.DATA_DIR / "published/hotspots.parquet")
```

## Integrity and regeneration

`manifest.json` records each published file's byte size, row count, SHA-256,
original generated path and generation manifest. The source commit identifies
the analytical code used before this publication. All copies are byte-identical
to their corresponding Phase 2a/2b/3 manifest entries in `data/reports/`.

Do not mix network builds: segment/node IDs refer to this specific graph.
The analytical pipelines still read/write `data/processed/`, not this directory.
If existing downstream code expects that directory, copy the required published
files there. This set supports consuming results, not rebuilding the entire
pipeline: snapped incident records, raw graph/cache and detailed hotspot audits
are deliberately not included. Rebuilding Phase 3 requires its three Phase 2a
inputs, including the unpublished `crashes_snapped.parquet`.

Regenerate outputs using the commands in the root README, validate against the
phase manifests, then deliberately refresh selected published copies and this
manifest together. Do not automatically publish every generated intermediate.

See [the data contract](../../docs/interfaces.md) for keys, units and exclusions,
and the [snapping](../reports/snapping_report.md),
[corridor](../reports/limited_access_report.md) and
[hotspot](../reports/hotspots_report.md) reports for methods and limitations.
Counts are not personal risk. Mode groups overlap; missing corridor rates are
not zeros. Hotspot buffers are display footprints, and parameter/diffuse flags
must remain available to consumers.

## Reference-route correction (Nov 18)

`reference_routes.parquet` and `reference_percentiles.parquet` are additional
Phase 4 outputs, rebuilt under `waytype-parent-links-v2`. They preserve the 150-pair OD
cohort, original-coordinate waytype intervals (`waytypes_json`), completeness and
eligibility flags. One bike route has an incomplete type-interval catalogue and
is retained but excluded from comparison. Eligible counts: walk 6, bike 37,
drive 50. Percentiles require 50 eligible references; unsupported distributions
have empty quantiles and `comparison_available=false`. Drive remains provisional
until the 200-per-mode target. Do not mix these tables with the old scorer.
The original nine Phase 2a/2b/3 files are unchanged. Method/evidence:
[matching correction](../reports/route_matching_rebuild.md).

## Explicit walking context (Nov 18)

Two additional lookups support v2, bringing this directory to 13 Parquets:

| File | Use |
|---|---|
| `footway_links.parquet` | EPSG:32618 OSM source identity guards, approved sidewalk→segment and crossing→node geometry |
| `hotspot_elements.parquet` | Distinct hotspot→node/segment membership; no incident IDs or individual records |

Together these add approximately 1.8 MB. Links cover only cached OSM queries
around the 50 walking-reference corridors. Outside that scope, unsupported
footways remain unverified. The loader verifies hashes and the exact network,
crash aggregates, hourly table and hotspot base; a new matching-context hash binds
these lookups to reference distributions. Raw OSM responses and detailed audits
remain ignored. Consuming the two files requires no API key; rebuilding them
requires the ignored OSM caches and Phase 3 assignments. See
[footway integration](../reports/footway_integration.md).
