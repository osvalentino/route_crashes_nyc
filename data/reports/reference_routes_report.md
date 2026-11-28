# Phase 4: current reference routes and comparison rules

Editorial review: November 24, 2026. Published route/preset snapshot: November 28, 2026. Current policy: **`waytype-parent-links-v4`**. This report replaces the earlier v2/150-route status. No route scores or analytical files were changed for this editorial update.

## Current cohort

The sampler draws primary ORS routes between network intersections in mode-specific length bands. Sampling is reproducible and cached, with daily top-ups; this is not a representative sample of actual NYC journeys. All user/reference scoring uses `score.score_line`.

| Mode | Sampled | Complete type intervals | Eligible for reference distribution |
|---|---:|---:|---:|
| walk | 200 | 200 | 191 |
| bike | 200 | 199 | 193 |
| drive | 200 | 200 | 198 |

Total: 600 reference routes. Target: 200 sampled routes per mode (600 total), now met. One bicycle response has incomplete type intervals and is retained but excluded.

## Eligibility: reference routes and displayed user percentiles differ

- A reference row needs at least 50% coverage, complete original-geometry road-type metadata and length within its mode’s bands. Crash count is deliberately not used; excluding quiet routes would bias the comparison distribution upward.
- A user-route percentile additionally requires the current low-data screen of at least five primary-mode crashes. A reference can be distribution-eligible while its own user-facing percentile is suppressed.
- Adjacent length bins merge as needed. Every displayed comparison requires at least 50 eligible references in the final bin; stored 101-point quantiles support approximate mid-rank percentile lookup.
- Policy and matching-context hashes must agree between the scoring layers and comparison table. Null is unavailable; an available zero percentile is not null.

## Published comparison groups

| Mode | Length group | Eligible references | Comparison available | Provisional |
|---|---|---:|---|---|
| walk | 0.5-1.5 km | 64 | True | False |
| walk | 1.5-3 km | 64 | True | False |
| walk | 3-5 km | 63 | True | False |
| bike | 1-4 km | 66 | True | False |
| bike | 4-8 km | 65 | True | False |
| bike | 8-20 km | 62 | True | False |
| drive | 2-8 km | 67 | True | False |
| drive | 8-15 km | 66 | True | False |
| drive | 15-40 km | 65 | True | False |

Primary densities count walking injury/fatal pedestrian crashes, cycling/micromobility-involved crashes, or all crashes for driving, per **covered route km** over 2021–2025. The injury/fatal metric has separate table rows. Do not compare raw densities or percentile values across mode definitions as personal risk.

## What policy v4 assigns

ORS waytype intervals stay attached to original route edges. Explicit sidewalk/crossing links take precedence. For unresolved walking footways and bicycle cycleways, geometric fallback can use a nearby parallel surface street (15 m, 20°), subject to name ambiguity checks. Same-named carriageways chain in steps of up to 40 m without a total cross-section width cap. Short crossing edges use the separate junction rule. Full thresholds and structural exceptions are in [the interface contract](../../docs/interfaces.md).

These rules intentionally supply adjacent-street context. They do not establish that an incident occurred on a particular sidewalk or protected lane. Park walkways or cycleways beside roads can inherit street records. Unsupported or ambiguous pieces retain unavailable coverage rather than an observed zero. Whole matched network elements are deduplicated before aggregation; their counts can extend beyond the exact route trace.

Named limited-access contributions are corridor-density estimates, with route distance, carriageway factor and five-year duration. They are not individually located crashes. Hourly profiles exclude those estimates and exact-midnight placeholders.

## Real examples and interpretation

The published preset file contains 12 commutes and 29 route choices. They were refreshed against this cohort. The [static commute page](../../site/commute.qmd) reads their recorded geometry and results without making live routing requests.

A high percentile describes a larger primary-mode density within the relevant reference group. Endpoint sampling, covered-km denominators, whole-element attribution and bin merging shape that comparison. There is no travel/exposure denominator, causal treatment evaluation or validated safest-route recommendation. Adding reference routes does not fix reporting gaps or prove lane-level correspondence.

## Reproduction and provenance

Read `data/published/reference_routes.parquet`, `reference_percentiles.parquet` and `preset_commutes.json` with their manifest entries. Their scoring policy and matching context agree. To rebuild from stored reference geometry/metadata under an authorized analytical change:

```bash
python -m crashcommute.reference rebuild
```

To extend the cohort, use the quota-aware `reference topup --max-requests N` command with a local ORS key; honor the 25-request reserve. Those commands change published analytical results and are not required to render this website. After any deliberate update, refresh site assets with `python -m crashcommute.site_assets`.

## Historical evidence

The Nov 18 reports and executed notebook 07 record the conservative v1/v2 matching correction on 150 routes; notebook 08 records the v3 stage, and notebook 09 the Nov 20 v4/299-route stage. Their saved results are dated evidence, not the current cohort. In particular, the old Greenway bicycle result of 5.8% coverage does not describe v4: the documented v4 check assigns adjacent West Street context (90.7% coverage, 12 bicycle crashes). This is a methodology change, not evidence that the Greenway’s true crash experience changed.

Historical analyses: [matching review](route_matching_review.md), [rebuild](route_matching_rebuild.md), [explicit-link integration](footway_integration.md). Current consumer rules: [interfaces](../../docs/interfaces.md).
