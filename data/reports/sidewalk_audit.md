# Walking-sidewalk attribution audit — 2026-11-18

> Historical November 18 evidence (v1/v2, 150-route cohort; sidewalk audit: 50 walking routes). The finalized November 28 snapshot uses v4 with 600 references. These saved counts and coverage values are not current results. See the [current reference report](reference_routes_report.md) and [v4 contract](../../docs/interfaces.md).

All 50 walking reference routes were checked. This screening audit itself changes no scores, published Parquets, percentile tables or ORS responses. No ORS quota was used. Five Overpass queries cover the routes and nearby roads; raw responses and detailed tables remain ignored.

| Category | Route-edge records | Route km | Routes touched |
|---|---:|---:|---:|
| ambiguous | 3555 | 79.245 | 49 |
| confirmed_attribution | 39 | 2.302 | 15 |
| independent_path | 0 | 0.000 | 0 |

Lengths sum traversal across reference routes, not unique physical sidewalk length. A route may contain all three categories. Only original ORS type 7/0/missing intervals were audited; known road/path portions are outside this table. These raw screening lengths include pieces subsequently resolved by the explicit link overlay, so they need not equal the current scorer’s remaining unverified length.

## Evidence rule

A source OSM way must align with at least 90% of the route edge inside a 2 m buffer, within 3 m and with tangent cosine ≥0.9. Near-equal alternatives within 1 m stay ambiguous. For a sidewalk/sidepath attribution candidate, require explicit semantic tags, matching bridge/tunnel/layer, ≥80% overlap within 20 m of a parallel parent (cosine ≥0.95), and either explicit `street:name`/`is_sidepath:of:name` or a parent `sidewalk*=separate` tag plus a crossing way sharing nodes with both paths. Only a unique parent street name can qualify. It must also exist within 30 m in the published build. These are declared screening rules, not statistical confidence.

The parent-road candidate is computed over the full OSM sidewalk way, not extrapolated from one close midpoint. The separate-sidewalk tag must apply to the correct left/right side in the road way direction; explicit side-specific no/yes overrides a generic both/separate tag. Shared crossing nodes provide evidence of physical connection, not merely intersecting lines. Conflicting cached OSM objects are excluded. Untagged layer defaults to zero for ordinary ground streets; bridge/tunnel candidates require an explicit finite layer. Missing tags remain a limitation.

## What the categories mean

- `confirmed_attribution`: rule-supported parent **street** candidate; not proof that all listed segment IDs are traversed or that crashes occurred on the sidewalk. Parallel carriageways with the same street name can remain unresolved at segment level.
- `independent_path`: explicit `is_sidepath=no` without contradictory sidewalk tags; proximity does not authorize road counts.
- `ambiguous`: absent/conflicting tags, competing source ways/streets, unsupported grade/connection, crossings needing node attribution, or a parent missing in the published graph. No inferred zero crash count.

## Reasons

| Category | Reason | Edges | Route km |
|---|---|---:|---:|
| ambiguous | crossing_requires_intersection_attribution | 1221 | 8.164 |
| ambiguous | multiple_matching_osm_ways | 309 | 0.634 |
| ambiguous | no_explicit_sidewalk_or_sidepath_tag | 221 | 5.440 |
| ambiguous | no_matching_osm_way | 34 | 0.083 |
| ambiguous | no_supported_parent_street | 1437 | 52.638 |
| ambiguous | ors_osm_type_disagreement | 330 | 12.186 |
| ambiguous | parent_absent_from_published_build | 3 | 0.100 |
| confirmed_attribution | separate_sidewalk_and_shared_crossing | 39 | 2.302 |

Zero explicit-independent findings does not establish absence of independent paths: known path types were excluded from this audit, and untagged/uncertain paths remain ambiguous.

## Street-attribution examples

| Source OSM way | Parent street candidate | Reference route | Segment candidates |
|---|---|---|---:|
| 1081579760 | HUGUENOT AVE | dc999acb3227 | 3 |
| 1071973732 | WASHINGTON AVE | f7430a03936a | 2 |
| 937746190 | WATCHOGUE RD | 80ec79a8929d | 3 |
| 935157024 | JEWETT AVE | 80ec79a8929d | 3 |
| 1160966708 | ASTORIA BLVD | 2d2a65383a2a | 3 |
| 1419075886 | 166 ST | ec0dd9c87971 | 2 |
| 893099582 | 162 ST | ec0dd9c87971 | 4 |
| 1050892446 | JEFFERSON AVE | 004a8d8c59ca | 2 |
| 837008470 | E 109 ST | 0ee4fb9e8653 | 3 |
| 833533118 | E 109 ST | 0ee4fb9e8653 | 2 |

![Attribution evidence examples](figures/sidewalk_audit.png)

Examples use current OSM geometry; a named street candidate is distinct from an approved accident assignment. Each window is 150 × 150 m. Detailed candidates, side-specific road tags and crossing way IDs are recorded in `attribution_candidates.csv` under the ignored audit directory.

## Integration

Do not flip every confirmed candidate back to road type 3: that would reopen the generic proximity matcher and could select a different road. The v2 scorer now consumes explicit per-piece parent IDs, resolves carriageway/segment ambiguity conservatively, and applies the approved assignments to counts, coverage, hours and hotspots. Crossings use unique junction IDs with deduplication. See [the integration and re-scoring results](footway_integration.md); these street-candidate totals remain a separate screening result, not the number of authorized links.

Reproduce: `python -m crashcommute.sidewalk_audit --download` once; later omit `--download` for fully offline reuse. Detailed files: `data/reports/audit/sidewalks/edge_audit.parquet`, `route_summary.csv`, `reason_summary.csv`, `manifest.json`. Current OSM evidence does not reconstruct 2021–2025 sidewalks.

Tagging references: [OSM sidewalks](https://wiki.openstreetmap.org/wiki/Sidewalk), [pedestrian navigation](https://wiki.openstreetmap.org/wiki/Guidelines_for_pedestrian_navigation), [sidepath association](https://wiki.openstreetmap.org/wiki/Key:is_sidepath:of:name). © OpenStreetMap contributors, ODbL.
