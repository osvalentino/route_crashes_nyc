# Results and validation evidence

Start with the [website findings](https://osvalentino.github.io/route_crashes_nyc/findings.html)
for the narrative, or use this index to inspect the evidence behind it. Published
analytical data is in [`../published/`](../published/README.md), not this folder.

## Core results

| Report | What it establishes |
|---|---|
| [Cleaning report](cleaning_report.md) · [machine-readable counts](cleaning_report.json) | Source exclusions, coordinate coverage and road-user definitions |
| [Data diagnostics](diagnostics.md) | Missing/stacked coordinates and time-quality problems |
| [Street matching](snapping_report.md) | Network construction, assignment rules and conservation checks |
| [Named-corridor densities](limited_access_report.md) | Coordinate recovery, corridor lengths and density denominators |
| [Injury-crash hotspots](hotspots_report.md) | HDBSCAN preparation, parameter sensitivity and interpretation |
| [Current reference comparisons](reference_routes_report.md) | Final November 28 cohort: 600 routes, eligibility and mode/length bins |
| [Crash-point reconstruction](crashes_snapped_verification.md) | Reconciliation against published street, junction and hourly totals |

The original validation manifests are retained with their pipeline filenames:
[street matching](phase2a_manifest.json), [corridors](phase2b_manifest.json) and
[hotspots](phase3_manifest.json). They record input/output hashes and are
reproduction evidence, not disposable run logs. Selected report figures live in
[`figures/`](figures/).

## Historical matching investigations

| Dated report | Purpose |
|---|---|
| [Matching review](route_matching_review.md) | Diagnose the original nearest-road assumptions |
| [Path-aware rebuild](route_matching_rebuild.md) | Record the initial correction and reference re-score |
| [Sidewalk audit](sidewalk_audit.md) | Evaluate corridor-scoped OSM path evidence |
| [Explicit-link integration](footway_integration.md) | Document authorized links and their integration |

These reports preserve November 18 policies and earlier reference cohorts. Their
numbers do not supersede the current reference report or the published snapshot.
The current v4 policy also uses geometric adjacent-street context; this does not
establish lane-level crash locations or individual travel risk.

Detailed review tables, local QA screenshots and temporary run/package metadata
belong in ignored `audit/`. See [reproduction instructions](../../docs/reproduce.md)
for which commands regenerate each family of outputs.
