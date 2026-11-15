# Phase 3: injury-crash hotspots

2021–2025: 449,609 usable-coordinate inputs; 158,110 eligible injury/fatal incidents at 59,182 distinct network locations. 478 clusters contain 75,376 incidents; 82,734 eligible incidents remain noise.

## Method and exclusions

Only name-matched surface-road node/segment injury or fatal crashes are eligible. Limited-access reference points, unsnapped and nearest-only uncertain matches are excluded; coordinate-rejected Phase 1 rows cannot enter this spatial analysis. Midnight records remain included. These counts are conditional on available coordinates and assignment quality, not all NYC casualties.

| Input category | Incidents |
|---|---:|
| property_damage_only | 268,684 |
| eligible | 158,110 |
| limited_access_reference | 20,857 |
| nearest_only_uncertain | 1,262 |
| unsnapped_location | 696 |

Repeated geocodes are collapsed onto stable network locations: intersections use node coordinates; segments use 25 m along-line bins (midpoints). Derived sites within a 1 cm rounded coordinate cell are deduplicated. HDBSCAN fits these distinct locations without incident weights or jitter; real incident/casualty counts are added afterwards. This prevents stacked geocodes from creating independent observations but also removes frequency information from the fit. Isolated high-count sites may remain noise. The 2026 OSM snapshot does not reconstruct historical road layouts.

Defaults fixed before final run: min_cluster_size=20 sites, min_samples=10, max_cluster_size=200, Euclidean metres in EPSG:32618, EOM selection. The size cap limits sites, not physical extent. [Implementation: scikit-learn HDBSCAN](https://scikit-learn.org/stable/modules/generated/sklearn.cluster.HDBSCAN.html).

Footprints are unions of 40 m buffers around member sites, potentially multipart; they are display footprints, not significance or confidence boundaries. The busiest member location is the anchor. Naming uses the nearest non-limited-access node with at least two street names within 150 m; otherwise a member-road fallback is explicit. Names describe the anchor vicinity, not every street in a cluster. IDs rank total member incidents and are snapshot/run-specific.

## Sensitivity

| Setting | Sites | Clusters | Noise sites (%) | ARI | Membership Jaccard |
|---|---:|---:|---:|---:|---:|
| sites20_samples5 | 59,182 | 758 | 42.4 | 0.366 | 0.574 |
| sites20_samples10 | 59,182 | 478 | 56.5 | 1.000 | 1.000 |
| sites40_samples5 | 59,182 | 356 | 52.1 | 0.379 | 0.542 |
| sites40_samples10 | 59,182 | 264 | 62.3 | 0.764 | 0.794 |
| sites60_samples5 | 59,182 | 205 | 63.7 | 0.303 | 0.444 |
| sites60_samples10 | 59,182 | 164 | 69.7 | 0.570 | 0.619 |
| 50m_bins_event_comparison | 55,829 | 450 | 57.6 | 0.683 | 0.761 |

433 clusters have minimum best-match site Jaccard <0.5 across the other five parameter settings; 94 have a member >1 km from the anchor. These are review flags, not pass/fail significance tests. The 50 m bin perturbation compares identical incident IDs (event-weighted); the six main settings compare sites. ARI includes noise as one group and can conceal noise changes; membership Jaccard is also reported. Per-cluster stability excludes noise matches and does not include the differently binned catalogue.

## Largest clusters by member incident count

| ID | Anchor vicinity | Incidents | Sites | Min parameter Jaccard |
|---|---|---:|---:|---:|
| H0001 | Near Avenue P & Ocean Parkway | 629 | 184 | 0.39 |
| H0002 | Near 34th Avenue & 48th Street & Northern Boulevard | 592 | 148 | 0.28 |
| H0003 | Near 2nd Avenue & East 58th Street | 554 | 124 | 0.13 |
| H0004 | Near Ocean Avenue & Parkside Avenue | 536 | 152 | 0.45 |
| H0005 | Near Church Avenue & Utica Avenue | 535 | 154 | 0.00 |
| H0006 | Near Cedar Street & Central Avenue & DeKalb Avenue | 519 | 177 | 0.10 |
| H0007 | Near Atlantic Avenue & Bedford Avenue | 506 | 105 | 0.39 |
| H0008 | Near 248th Street & Hook Creek Boulevard & South Conduit Avenue | 490 | 138 | 0.60 |
| H0009 | Near Linden Boulevard & Nostrand Avenue | 478 | 134 | 0.36 |
| H0010 | Near Flatbush Avenue & Flatbush Avenue Extension & Fulton Mall | 471 | 115 | 0.41 |

![Hotspots and sensitivity](figures/phase3_hotspots.png)

## Reproduction and delivery

Run `python -m crashcommute.phase3` after Phase 2a, using the crashcommute environment. `notebooks/04_hotspots.ipynb` reads the outputs and displays this review. `phase3_manifest.json` checksums input/output data and source. Detailed exclusions, per-input audit and sensitivity CSVs live in ignored `data/reports/audit/phase3/`. All three processed Parquet files remain ignored; share them separately with the matching manifest. No network download is needed.

Reopened all three exports; 25 validation invariants passed, including casualty/year totals, noise accounting, footprints, naming distances and unique IDs.

Hotspots describe the spatial density of recorded injury locations. They are not exposure-adjusted risk, causal effects, statistical significance, or a recommendation to divert traffic. Mode counts overlap. HDBSCAN membership values express model membership strength, not crash probability or confidence. Parameter-sensitive clusters require inspection before downstream policy claims.
