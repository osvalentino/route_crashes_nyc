# Phase 4: corrected reference routes and percentiles

Updated Nov 18, 2026. Current scoring policy: `waytype-parent-links-v2`. This replaces the earlier distance-only results; the original report is preserved locally under ignored `data/reports/audit/matching/`. Historical notebook outputs are labelled as superseded.

## Current cohort

The same 150 origin/destination pairs were refreshed with primary ORS routes and original-coordinate waytype intervals. Each mode retains 50 routes; the eventual target remains 200 per mode. Geometry may change when ORS is refreshed. No new OD sampling was used for this correction.

| Mode | Previously eligible | Corrected eligible | Percentile available |
|---|---:|---:|---|
| walk | 36 | 6 | No: fewer than 50 eligible references |
| bike | 43 | 37 | No: fewer than 50 eligible references |
| drive | 50 | 50 | Yes, provisional |

149 responses have complete type intervals. One bike response has a gap; its row is retained, marked low-data and excluded. ORS explicitly unknown type 0 is unavailable coverage, not permission to borrow a road. Types 4/5/6/8/9/10 are outside this road-based layer; footway type 7 is authorized for walking only when explicit sidewalk-parent or crossing-junction links resolve it. Other footways remain unverified.

## Genuine Greenway check

Same live ORS bicycle route from Chambers Street to West 14th Street area, scored with two assumptions. The distance-only control labels every edge as a road; it reproduces the old assumption, not a separate observed crash record.

| Method | Covered share | Assigned incidents | Hotspots | low_data |
|---|---:|---:|---:|---|
| Distance-only control | 95.5% | 11 | 1 | false |
| Path-aware | 5.8% | 1 | 0 | true |

Lower assignment is not evidence that the route is safer: most of the independent path is outside the available crash layer. Missing per-covered-km metrics stay null when no road section is covered.

## Percentile rules

Eligibility still requires at least 50% route coverage and at least 5 primary-mode incidents. Missing or malformed type intervals also suppress comparison. Existing adjacent-bin merging is retained. The final 50-eligible-route minimum is now enforced even if every bin merges. Walking/cycling distributions are empty and lookup returns null; they are not zero percentiles. Driving has 50 eligible routes and 101-point quantile vectors, marked provisional relative to the 200-route target. Values remain descriptive mid-rank approximations against stored quantiles, not personal risk.

## Reproduction and limits

Use `python -m crashcommute.reference_rebuild --max-requests 150 --publish` to refresh the same cohort with a locally configured ORS key, or rerun fully offline when the versioned cache is present. The 25-request reserve is respected; caches are capability-versioned and reused. This session used 151 requests to refresh the 150 OD pairs (including one retry) plus one Greenway probe. No credential is stored in the repository or raw responses.

The original nine Phase 2a/2b/3 published files are unchanged. Updated reference Parquets, their manifest checksums, scoring-policy fields and source fingerprints are in `data/published/`. A new user score refuses old or incompatible percentile tables, including mismatched evidence/base-data context hashes.

This is a conservative protection against road-data leakage, not a new pedestrian crash census. Explicitly linked sidewalks/crossings provide parent-street or junction context, not sidewalk-specific crash observations. Remaining footways and bridge paths stay unverified. Adding more OD pairs alone does not resolve that mapping gap. Route aggregation still counts complete matched elements and includes explicitly labelled corridor estimates; no exposure-adjusted risk is inferred.

Evidence and run status: [rebuild report](route_matching_rebuild.md). Offline read-back and Greenway replay: [notebook 07](../../notebooks/07_matching_correction.ipynb). Detailed incident-free comparisons and pre-correction snapshots remain under ignored `data/reports/audit/matching/`.

## Explicit walking-link overlay

On the same cached routes, 47 of 50 walking references gain coverage; mean
coverage rises from 24.1% under v1 to 32.8% under v2. Eligible walking references
rise from 3 to 6. Bike and drive scores are unchanged. Walk/bike comparisons
remain withheld. No new ORS or Overpass calls were required for this integration.
See [evidence, scope and tests](footway_integration.md).
