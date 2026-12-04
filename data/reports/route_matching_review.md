# Route matching review — 2026-11-18

> Historical November 18 evidence (v1/v2, 150-route cohort; sidewalk audit: 50 walking routes). The finalized November 28 snapshot uses v4 with 600 references. These saved counts and coverage values are not current results. See the [current reference report](reference_routes_report.md) and [v4 contract](../../docs/interfaces.md).

Scope: baseline diagnosis and implementation design. The subsequent implementation and re-scoring evidence are recorded in [the rebuild report](route_matching_rebuild.md). This review describes the pre-fix baseline.
Reviewed main baseline `5be6ab9`, synchronized into local `youni`.
No live API calls, quota consumption, scoring edits or published-data edits.

## Reproduced failure

The synthetic network in `tests/test_score_line.py` isolates the distance rule.
Score the 400 m line from `(0, offset)` to `(400, offset)` (fixture-local UTM
coordinates) in walking mode with `run(layers, 'walk', ...)`:

| Parallel offset | Covered share | Matched street incidents | Hourly incidents | Hotspots | low_data |
| --- | --- | --- | --- | --- | --- |
| 0 m | 100% | 12 | 8 | H0001 | false |
| 8 m | 100% | 12 | 8 | H0001 | false |
| 19 m | 100% | 12 | 8 | H0001 | false |

This is a controlled geometry example, not an observation of the actual Hudson
River Greenway. It establishes that a distinct parallel path inside the distance
threshold inherits the street's counts and can pass the low-data checks.

`score_line` classifies each piece by nearest drive-network element within 20 m,
then buffers those surface pieces to select aggregate elements and hotspots.
The published network does not represent all independent walk/cycle paths.
`routing._parse` currently discards response `properties.extras`; requests do not
ask for waytype metadata. Geometry alone cannot distinguish a sidewalk, a
protected cycleway and a close parallel carriageway reliably.

## Recommended implementation sequence

1. Request `extra_info: ["waytype"]` with directions. Preserve its per-coordinate
   index intervals on `routing.Route`, including each alternative separately.
   ORS extra values describe contiguous geometry sections, not distances or
   index ranges on a newly simplified/densified line.
2. Map original coordinate edges to their waytype before 10 m subdivision. Split
   at type boundaries; attach the original edge's type to every subdivided piece.
   Validate interval bounds, coverage and contradictory overlaps. Never apply
   original indices to a different geometry.
3. Add a path-aware eligibility gate before nearest-element matching. Explicit
   cycleway/path/steps/ferry sections must not acquire nearby street records
   merely because of proximity. Exclude their lengths as unavailable and retain
   null per-km metrics when nothing is covered. Do not equate missing data with
   zero crash risk.
4. Handle footways and bridges as separate acceptance cases. ORS type 7 includes
   footway, pedestrian AND crossing: it cannot prove that a path is independent.
   Bridge paths may have a legitimate corridor-level estimate. A blanket ban on
   every footway or a blanket bridge proximity exemption is not defensible.
   Resolve ambiguous matches using additional path/network evidence or retain
   an explicit unverified status and withhold comparative claims.
5. Share the same eligible-piece mask across coverage, incident/people totals,
   hourly counts and hotspot hits. Tightening only the headline count leaves
   misleading secondary results. Ordinary street sidewalks must remain a
   regression control; lowering the global 20 m threshold alone is not a fix.
6. Introduce a cache capability/version for metadata-bearing routes. Preserve
   legacy caches without pretending they include types; do not silently reuse
   them as validated input or overwrite them with unlabelled variants. Route
   sampling's budget accounting must use the same capability-aware cache check.
7. Persist the route-type provenance in reference routes, re-score with the same
   policy, reselect eligible routes, and rebuild quantile/percentile tables.
   Version the scoring policy and refuse incompatible tables. Current published
   reference files contain geometry but no waytype/scoring-version columns;
   existing percentiles cannot simply be retained under a new matching policy.
8. Run live ORS checks only after offline regression coverage, with a small
   explicit request budget and matching cache metadata. The existing 150 routes
   are stored outputs; cloud caches are not available on this local machine.

## Regression/acceptance cases

- Ordinary road and nearby sidewalk: retain expected street matches.
- Parallel independent path at 8/19 m: no inherited street incidents, hourly
  counts or hotspots; coverage records unavailable path length.
- A route switching street → cycleway → street: only genuine street pieces
  contribute; piece lengths conserve the original route length.
- Crossings, protected paths on bridges, ramps and elevated highways: explicit
  policy and evidence, not one global distance exception.
- Ferry segments: no water-crossing street match or manufactured zero-risk score.
- Missing/partial/malformed metadata: visible uncertainty; no confident percentile.
- Alternatives and cached routes: independent correct masks and capability checks.
- Reference/user scoring: identical policy version and eligibility criteria.

## Primary documentation

- [ORS extra info request and interval semantics](https://giscience.github.io/openrouteservice/api-reference/endpoints/directions/extra-info/)
- [ORS waytype definitions](https://giscience.github.io/openrouteservice/api-reference/endpoints/directions/extra-info/waytype)

In particular, type 6 is cycleway, type 7 groups footway/pedestrian/crossing and
type 9 denotes ferry/shuttle-train routes. These categories inform the guard;
the project's treatment of missing crash coverage remains an analytical choice.
