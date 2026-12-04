# Follow the evidence

The reading order follows the data dependencies, rather than the team's original
phase numbers. The same logic is implemented in [`src/crashcommute/`](../src/crashcommute/).
Notebook filenames are retained for provenance and existing source references.

## Prepare the data

| Read | What it explains | Inputs needed to rerun |
|---|---|---|
| [Collect and clean crashes](01_collect_and_clean.ipynb) | Source fields, cleaning and usable-coordinate records | NYC Open Data access or cached source pages |
| [Diagnose data quality](01b_diagnostics.ipynb) | Missing/stacked coordinates and uncertain times | Cleaned crashes and cached/raw source records |

## Build spatial evidence

Street matching creates the common network elements. Corridor estimates and
hotspots then address different questions; one is not a replacement for the other.

| Read | What it explains | Inputs needed to rerun |
|---|---|---|
| [Build the network and match crashes](02_network_and_snapping.ipynb) | Street/junction counts and assignment validation | Cleaned crashes and OSM graph/query caches |
| [Estimate named-corridor densities](03_limited_access_rates.ipynb) | Include bridges and expressways with missing coordinates | Matching outputs and original Overpass cache |
| [Identify injury-location hotspots](04_hotspots.ipynb) | Distinct-site clustering and parameter sensitivity | Original matching outputs; exact reproduction needs manifest-matching inputs |

## Score and compare journeys

The scorer consumes street/corridor evidence and hotspot membership. Reference
routes use the same scorer, creating comparisons within travel mode and length.

| Read | What it explains | Status of saved outputs |
|---|---|---|
| [Validate route scoring](05_score_route.ipynb) | Route summaries, service calls and sanity cases | Historical distance-only matching; saved numbers are superseded |
| [Build reference comparisons](06_reference_routes.ipynb) | Sampling, percentiles and low-data checks | Historical cohort and eligibility; saved numbers are superseded |

For the **current result**, read the [published-data guide](../data/published/README.md),
[comparison report](../data/reports/reference_routes_report.md) and
[scoring contract](../docs/interfaces.md). The finalized November 28 snapshot uses
v4 matching and 600 reference routes. Reopening a saved notebook does not update
its outputs. Do not present the older executed numbers as the current result.

## Publish and validate

Presentation lives outside notebooks: [the website](../site/README.md) explains
the evidence, and [the app](../app/README.md) applies it to a user's journey.
Both use versioned [`data/published/`](../data/published/README.md). Use
[the reproduction guide](../docs/reproduce.md) for asset generation, tests,
checksum verification and the inputs required for a full rebuild.

## Historical matching experiments

These are development evidence, not additional steps after publishing. Their
saved code/outputs belong to earlier data and source snapshots.

| Read | Question investigated |
|---|---|
| [Path-aware matching correction](07_matching_correction.ipynb) | How should road types and explicit parent-street links restrict attribution? |
| [Walking fallback and scoring integration](08_phase5_part2.ipynb) | How do walking context, crash points and presets fit together? |
| [Cycleway context and crash-point reconciliation](09_phase5_part3.ipynb) | How do wide streets, cycleways and exact-distance ties affect attribution? |

The [reports index](../data/reports/README.md) separates final evidence from these
historical investigations. Use the `crashcommute` environment to run notebooks;
source logic uses the configured project paths rather than relying on the notebook
filename as a pipeline stage.
