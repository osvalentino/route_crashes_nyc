# Path-aware reference rebuild

> Historical November 18 evidence (v1/v2, 150-route cohort; sidewalk audit: 50 walking routes). The finalized November 28 snapshot uses v4 with 600 references. These saved counts and coverage values are not current results. See the [current reference report](reference_routes_report.md) and [v4 contract](../../docs/interfaces.md).

Scoring policy: `waytype-parent-links-v2`. Same 150 OD reference cohort; 149 routes have complete type metadata.

| Mode | Routes | Complete types | Eligible |
|---|---:|---:|---:|
| bike | 50 | 49 | 37 |
| drive | 50 | 50 | 50 |
| walk | 50 | 50 | 6 |

## Percentile availability

| Mode | Eligible references | Minimum required | Comparison available |
|---|---:|---:|---|
| walk | 6 | 50 | False |
| bike | 37 | 50 | False |
| drive | 50 | 50 | True |

Bin merging cannot manufacture more independent routes. Below 50 eligible references the quantile array is empty and the scorer withholds the percentile. All modes remain provisional against the target of 200 routes per mode.

## Before/after on the same OD cohort

| Mode | Eligible before | Eligible after |
|---|---:|---:|
| bike | 43 | 37 |
| drive | 50 | 50 |
| walk | 36 | 6 |

## Hudson River Greenway control

The same live ORS geometry is scored twice: a road-only assumption control reproduces the distance-only match; the correction uses actual waytypes. This comparison does not conflate the fix with a different route geometry.

| Matching | Covered share | Attributed crashes | Hotspot hits | Low data |
|---|---:|---:|---:|---|
| Road-only control | 95.5% | 11 | 1 | False |
| Path-aware | 5.8% | 1 | 0 | True |

Live requests in this cached rebuild: 0. This run replaced published files: True. Published snapshot matches these outputs: True.

Missing road types do not authorize nearest-road matching. Such routes are retained, marked unverified and excluded from comparison; their empty percentile distributions do not mean zero risk. No road types were inferred from old route geometry.

Run `python -m crashcommute.reference_rebuild --max-requests 150 --publish` with an ORS key configured in the local environment to refill the versioned cache and rebuild. It honors the 25-request reserve; reruns reuse refreshed responses. Publication requires refreshed responses for the entire cohort; incomplete intervals remain excluded from eligibility. Percentiles require at least 50 eligible references in the final merged bin. Old percentile tables have no compatible scoring-policy marker and are refused by the scorer.

The original cohort is preserved in ignored `data/reports/audit/matching/reference_routes_before.parquet`. Detailed before/after comparisons and run hashes are in that same directory.

Conservative limitation: ORS footway type includes sidewalks, pedestrian streets and crossings. Walking type-7 pieces gain context only through explicit published parent-segment or unique ground-junction links; they never enter generic nearest-road matching. Unresolved footways, bridge paths and independent path types remain outside coverage. Ordinary ORS road sections retain the existing mode/corridor rules. Reference tables must match both scoring policy and the evidence/base-data context hash. See [footway integration](footway_integration.md).
