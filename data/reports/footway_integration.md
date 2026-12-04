# Explicit sidewalk and crossing context — 2026-11-18

> Historical November 18 evidence (v1/v2, 150-route cohort; sidewalk audit: 50 walking routes). The finalized November 28 snapshot uses v4 with 600 references. These saved counts and coverage values are not current results. See the [current reference report](reference_routes_report.md) and [v4 contract](../../docs/interfaces.md).

Current policy: `waytype-parent-links-v2`. Walking ORS type-7 pieces can now use
explicit parent-street or junction evidence, rather than remaining entirely
unverified. This supplies street/junction context; it does not establish that
recorded crashes happened on a sidewalk or measure personal risk.

## Same-route result

All 150 cached ORS routes and OD identities are retained. This integration used
zero new ORS or Overpass requests. The comparison is against `waytype-gated-v1`,
not against a different route geometry.

| Mode | Eligible before | Eligible now | Mean coverage before | Mean coverage now | Routes gaining coverage |
|---|---:|---:|---:|---:|---:|
| Walking | 3 | 6 | 24.1% | 32.8% | 47 / 50 |
| Cycling | 37 | 37 | 81.1% | 81.1% | 0 / 50 |
| Driving | 50 | 50 | 93.9% | 93.9% | 0 / 50 |

Walking gains approximately 9.16 route-km of covered traversal across the cohort,
not unique sidewalk length. Coverage never decreases versus v1. Cycling/driving
coverage, counts, hourly totals and eligibility are unchanged. Walking and cycling
still have **no percentile** because fewer than 50 eligible references remain.
Driving comparisons remain provisional relative to the target of 200 per mode.
One bike response still has incomplete type intervals and remains ineligible.

The Hudson River Greenway bike control remains 5.8% covered, 1 attributed
incident, 0 hotspots and low-data, compared with the distance-only control's
95.5%, 11 incidents and 1 hotspot. Restoring sidewalk context has not restored
independent-path leakage.

## Reusable published evidence

| Lookup role | Geometry rows | Distinct OSM source ways |
|---|---:|---:|
| Approved sidewalk-to-segment links | 250 | 216 |
| Approved crossing-to-junction links | 2,934 | 2,934 |
| Source identity guards, without scoring permission | 14,893 | 14,893 |

`data/published/footway_links.parquet` includes all three roles, approximately
1.7 MB. `hotspot_elements.parquet` adds 20,168 distinct hotspot/element membership
rows (approximately 0.12 MB), without incident identifiers. Together they add
about 1.8 MB; raw responses and detailed audit tables remain ignored. The original
nine published Phase 2a/2b/3 files are unchanged.

These are candidate permissions across five cached 60 m OSM query corridors,
not counts of links actually traversed and not a citywide inventory. The earlier
[audit](sidewalk_audit.md) screened original type-7/unknown reference edges and
found 39 street-name candidates; its totals are not the size of this reusable
layer. This layer also resolves crossings and uses all source ways in the query
corridors, so it can serve a new route there without recognizing its reference ID.
Current OSM evidence does not reconstruct sidewalks throughout 2021–2025.

## Attribution rules

- A sidewalk needs explicit semantic/parent evidence, a unique named parallel
  street and compatible grade. Published parent-segment binding additionally
  requires both endpoint groups to contain original nodes of that OSM road,
  centreline agreement within 3 m and parallel alignment. Competing carriageways
  or any viable unresolved parent withhold the piece; choosing the closest is
  insufficient. Bridge/tunnel sidewalks are excluded.
- A crossing needs `footway=crossing`, ground-level structure and actual shared
  OSM road nodes. Trace those nodes along ground-road edges for at most 25 m and
  require exactly one consolidated surface junction. Expressways are excluded.
  Proximity to a visually intersecting road does not establish connectivity.
- At scoring time, small route pieces must first match a unique original source
  way, then its approved link. All queried source ways remain identity guards,
  including unsupported bridges and paths. Ambiguous overlapping source ways
  stay unverified. Only walking type 7 can use the overlay; unknown/missing types,
  cycleways and other independent paths cannot.
- Supported sidewalks never enter generic nearby-road matching. Their projected
  coverage can authorize only their explicit segment under the existing 50%
  segment-overlap rule. They do not select every nearby junction. Crossings add
  only their explicit junction. Normal-road and footway element sets deduplicate
  before crash, casualty and hourly aggregation, including repeated crossings.
- Footway hotspot hits require membership of an accepted element **and** the
  existing 25 m footprint proximity. A coincident unrelated hotspot is excluded.
  Ordinary-road scoring retains its existing rules.

Detailed schema and thresholds: [interface contract](../../docs/interfaces.md).
Unresolved pieces remain unavailable coverage, not observed zero-crash paths.

## Versioning and verification

The lookup loader validates file checksums, target roles/IDs and binding to the
exact network, crash aggregates, hourly table and hotspot base. User-route results
and both reference tables share `matching_context`; incompatible policy or context
withholds comparison. Rebuilding only one side cannot silently reuse stale
percentiles.

Regression tests cover exclusive parent authorization, absent junction leakage,
repeated-crossing deduplication, coincident unrelated hotspot exclusion, source-way
ambiguity, bike/independent-path exclusions, unique ground-junction tracing,
original-endpoint binding, competing carriageways and stale context rejection.
The complete suite passes **340 tests**. The executed
[notebook 07](../../notebooks/07_matching_correction.ipynb) verifies manifest/source
fingerprints, the 150-route cohort, shared context, length accounting, percentile
eligibility and the cached Greenway control.

## Reproduce

With the ignored OSM caches and Phase 3 assignments present:

```bash
python -m crashcommute.sidewalk_audit
python -m crashcommute.footway_links
python -m crashcommute.reference_rebuild --publish
python -m crashcommute.site_assets
pytest -q
```

The default rebuild permits zero live requests and reuses cached ORS responses.
A fresh clone can consume both published lookups and reference tables without
raw data or a key; rebuilding evidence requires the caches described in the audit
and the matching Phase 3 assignments. Detailed run/source/query hashes and the
v1/v2 route comparison are under ignored `data/reports/audit/footway_links/`.

OSM geometry/tags: © OpenStreetMap contributors, ODbL. This is conservative
street-context attribution with incomplete geographic and structural coverage.
