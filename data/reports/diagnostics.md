# Pre-Phase-2 diagnostics

Generated 2026-11-10T06:15:05+00:00 by `crashcommute.diagnostics` (see `notebooks/01b_diagnostics.ipynb`). Inputs: `data/processed/crashes_2021_2025.parquet` (449,609 kept crashes) and the 38,320 raw rows dropped for missing or zero coordinates. The cleaned data was **not** changed.

## 1. Stacked coordinates

A *location* is an exact latitude/longitude pair (6 decimals). Street names are normalized ("E 125 ST" and "EAST 125 STREET" become the same name) before counting.

### Stack-size distribution (all kept crashes)

| stack_size | locations | crashes | pct_locations | pct_crashes |
|---|---|---|---|---|
| 1 | 107,111 | 107,111 | 65.53 | 23.82 |
| 2-9 | 47,575 | 170,037 | 29.11 | 37.82 |
| 10-49 | 8,402 | 145,988 | 5.14 | 32.47 |
| 50+ | 371 | 26,473 | 0.23 | 5.89 |

Share of each year's crashes by stack size (stacks counted over all five years), plus the share in stacks of 10 or more counted *within* the year:

| year | pct_in_1 | pct_in_2-9 | pct_in_10-49 | pct_in_50+ | pct_in_10plus_within_year |
|---|---|---|---|---|---|
| 2021 | 24.45 | 35.62 | 33.94 | 5.98 | 12.11 |
| 2022 | 19.25 | 35.33 | 38.24 | 7.19 | 14.59 |
| 2023 | 19.84 | 34.90 | 38.07 | 7.19 | 13.54 |
| 2024 | 23.38 | 37.12 | 33.38 | 6.12 | 7.88 |
| 2025 | 32.92 | 47.13 | 17.27 | 2.69 | 11.96 |

Stacking across years collapses in 2025, while stacking within 2025 stays normal. **The 2025 geocoder puts the same intersection at a slightly different coordinate than 2021–2024 did** (most of the top intersection stacks below have no 2025 crashes). This is harmless once crashes are snapped to segments, but exact-coordinate grouping shouldn't be used across that boundary.

### What the stacked locations (10 or more crashes) are

Location type comes from the most-mentioned street name. *Highway mainline* means a limited-access road with a cross street on fewer than 20% of crashes. *Highway interchange* means a limited-access road among the top two names, with cross streets. *Bridge / over water* means a bridge or tunnel name, or a highway point outside the shoreline polygons. *Address point* means at least 50% of crashes carry only an `off_street_name` address. On land = inside the shoreline-clipped borough polygons (`gthc-hcne`).

| location_type | locations | crashes | pct_of_stacked_crashes |
|---|---|---|---|
| surface intersection / street | 6,924 | 128,431 | 74.47 |
| highway mainline | 1,250 | 32,034 | 18.57 |
| highway interchange | 320 | 6,946 | 4.03 |
| address point (off-street) | 225 | 3,739 | 2.17 |
| bridge / over water | 54 | 1,311 | 0.76 |

Flags (a location can have several). A *placeholder* flag needs either 6 or more distinct street names with the top two under 60% of mentions, no location text at all, or proximity to a borough/precinct centroid together with mixed or missing names:

| flag | locations | crashes |
|---|---|---|
| PLACEHOLDER? many unrelated names | 2 | 35 |
| PLACEHOLDER? no location text | 0 | 0 |
| PLACEHOLDER? centroid + mixed names | 0 | 0 |
| highway/bridge reference point | 1,295 | 33,186 |
| address stack (off-street) | 225 | 3,739 |
| near a borough (<300 m) or precinct (<100 m) centroid | 79 | 1,428 |

### Top 30 stacked coordinates

`years` lists crashes per year (`21:44` means 44 crashes in 2021). Street-name counts are per crash.

| rank | lat_lon | crashes | top_on_street | top_cross_street | top_address | borough | location_type | on_land | years | flags |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 40.861862,-73.912750 | 227 | WEST FORDHAM ROAD (148); MAJOR DEEGAN EXPRESSWAY (79) | MAJOR DEEGAN EXPRESSWAY (119); WEST FORDHAM ROAD (67); (blank) (41) |  | BRONX (18% blank) | highway interchange | **yes** | 21:44,22:73,23:61,24:49 |  |
| 2 | 40.608757,-74.038086 | 195 | VERRAZANO BRIDGE UPPER (155); VERRAZANO BRIDGE LOWER (40) | (blank) (195) |  | BROOKLYN (35% blank) | bridge / over water |  | 23:1,24:25,25:169 | highway/bridge reference point |
| 3 | 40.675735,-73.896860 | 193 | PENNSYLVANIA AVENUE (108); ATLANTIC AVENUE (83); (blank) (2) | ATLANTIC AVENUE (91); PENNSYLVANIA AVENUE (75); (blank) (27) | PENNSYLVANIA AVENUE (2) | BROOKLYN (14% blank) | surface intersection / street | **yes** | 21:64,22:57,23:39,24:33 |  |
| 4 | 40.668507,-73.925610 | 171 | EASTERN PARKWAY (89); BUFFALO AVENUE (82) | (blank) (114); BUFFALO AVENUE (31); EASTERN PARKWAY (26) |  | BROOKLYN (67% blank) | surface intersection / street | **yes** | 21:26,22:50,23:53,24:42 |  |
| 5 | 40.642540,-73.876520 | 171 | BELT PARKWAY (171) | (blank) (171) |  | BROOKLYN (87% blank) | highway mainline | **yes** | 21:36,22:33,23:34,24:35,25:33 | highway/bridge reference point |
| 6 | 40.658577,-73.890630 | 161 | PENNSYLVANIA AVENUE (88); LINDEN BOULEVARD (73) | LINDEN BOULEVARD (76); PENNSYLVANIA AVENUE (61); (blank) (24) |  | BROOKLYN (15% blank) | surface intersection / street | **yes** | 21:46,22:50,23:38,24:27 |  |
| 7 | 40.605670,-74.030945 | 146 | BELT PARKWAY (146) | (blank) (146) |  | BROOKLYN (89% blank) | highway mainline | **yes** | 21:21,22:50,23:24,24:27,25:24 | highway/bridge reference point |
| 8 | 40.804585,-73.912130 | 142 | BRUCKNER BOULEVARD (87); EAST 138 STREET (55) | EAST 138 STREET (74); BRUCKNER BOULEVARD (53); (blank) (15) |  |  (100% blank) | surface intersection / street | **yes** | 21:19,22:52,23:39,24:32 |  |
| 9 | 40.820187,-73.890686 | 142 | HUNTS POINT AVENUE (72); BRUCKNER BOULEVARD (70) | BRUCKNER BOULEVARD (66); HUNTS POINT AVENUE (63); (blank) (13) |  | BRONX (9% blank) | surface intersection / street | **yes** | 21:26,22:50,23:45,24:21 |  |
| 10 | 40.651974,-73.865420 | 139 | BELT PARKWAY (139) | (blank) (139) |  | BROOKLYN (87% blank) | highway mainline | **yes** | 21:25,22:26,23:31,24:29,25:28 | highway/bridge reference point |
| 11 | 40.704494,-73.817430 | 137 | VAN WYCK EXPRESSWAY (137) | (blank) (137) |  | QUEENS (85% blank) | highway mainline | **yes** | 21:17,22:36,23:24,24:29,25:31 | highway/bridge reference point |
| 12 | 40.651863,-73.865360 | 137 | BELT PARKWAY (137) | (blank) (137) |  | BROOKLYN (90% blank) | highway mainline | **yes** | 21:35,22:30,23:24,24:27,25:21 | highway/bridge reference point |
| 13 | 40.696033,-73.984535 | 137 | TILLARY STREET (76); FLATBUSH AVENUE EXTENSION (54); (blank) (7) | FLATBUSH AVENUE EXTENSION (49); (blank) (47); TILLARY STREET (41) | FLATBUSH AVENUE EXTENSION (5) | BROOKLYN (34% blank) | surface intersection / street | **yes** | 21:16,22:50,23:43,24:28 |  |
| 14 | 40.815754,-73.895290 | 137 | BRUCKNER BOULEVARD (86); LONGWOOD AVENUE (51) | LONGWOOD AVENUE (74); BRUCKNER BOULEVARD (47); (blank) (16) |  | BRONX (12% blank) | surface intersection / street | **yes** | 21:16,22:24,23:30,24:67 |  |
| 15 | 40.719760,-73.944760 | 132 | BROOKLYN QUEENS EXPRESSWAY (132) | (blank) (132) |  | BROOKLYN (88% blank) | highway mainline | **yes** | 21:16,22:33,23:26,24:36,25:21 | highway/bridge reference point |
| 16 | 40.678160,-73.897484 | 128 | PENNSYLVANIA AVENUE (68); JAMAICA AVENUE (59); (blank) (1) | JAMAICA AVENUE (62); PENNSYLVANIA AVENUE (56); (blank) (10) | PENNSYLVANIA AVENUE (1) | BROOKLYN (8% blank) | surface intersection / street | **yes** | 21:41,22:30,23:32,24:25 |  |
| 17 | 40.813095,-73.898270 | 124 | BRUCKNER BOULEVARD (101); LEGGETT AVENUE (23) | LEGGETT AVENUE (98); BRUCKNER BOULEVARD (21); (blank) (5) |  | BRONX (4% blank) | surface intersection / street | **yes** | 21:8,22:33,23:52,24:31 |  |
| 18 | 40.737682,-73.852060 | 124 | 108 STREET (65); HORACE HARDING EXPRESSWAY (42); LONG ISLAND EXPRESSWAY (16) | 108 STREET (54); HORACE HARDING EXPRESSWAY (54); (blank) (7) | LONG ISLAND EXPRESSWAY (1) |  (100% blank) | highway interchange | **yes** | 21:31,22:27,23:40,24:26 |  |
| 19 | 40.680016,-73.877430 | 123 | ATLANTIC AVENUE (103); LOGAN STREET (20) | LOGAN STREET (95); ATLANTIC AVENUE (20); (blank) (8) |  | BROOKLYN (6% blank) | surface intersection / street | **yes** | 21:31,22:32,23:35,24:25 |  |
| 20 | 40.845190,-73.911200 | 123 | CROSS BRONX EXPRESSWAY (122); CROSS BRONX EXPRESSWAY RAMP (1) | (blank) (123) |  | BRONX (85% blank) | highway mainline | **yes** | 21:48,22:24,23:20,24:10,25:21 | highway/bridge reference point |
| 21 | 40.691680,-73.999344 | 122 | BROOKLYN QUEENS EXPRESSWAY (122) | (blank) (122) |  | BROOKLYN (88% blank) | highway mainline | **yes** | 21:38,22:27,23:23,24:16,25:18 | highway/bridge reference point |
| 22 | 40.700836,-73.994950 | 119 | BROOKLYN QUEENS EXPRESSWAY (119) | (blank) (119) |  | BROOKLYN (82% blank) | highway mainline | **yes** | 21:20,22:20,23:31,24:19,25:29 | highway/bridge reference point |
| 23 | 40.711220,-73.728270 | 117 | CROSS ISLAND PARKWAY (81); HEMPSTEAD AVENUE (36) | HEMPSTEAD AVENUE (76); CROSS ISLAND PARKWAY (34); (blank) (6) |  |  (100% blank) | highway interchange | **yes** | 21:17,22:41,23:29,24:30 |  |
| 24 | 40.748913,-73.937400 | 116 | QUEENS BOULEVARD (64); JACKSON AVENUE (27); QUEENS PLAZA SOUTH (18) | JACKSON AVENUE (72); QUEENS BOULEVARD (23); (blank) (14) |  | QUEENS (30% blank) | surface intersection / street | **yes** | 21:24,22:26,23:44,24:22 |  |
| 25 | 40.749283,-73.756645 | 116 | LONG ISLAND EXPRESSWAY (116) | (blank) (116) |  | QUEENS (82% blank) | highway mainline | **yes** | 21:10,22:31,23:24,24:21,25:30 | highway/bridge reference point |
| 26 | 40.838010,-73.873290 | 115 | BRONX RIVER PARKWAY (114); BRONX RIVER PARKWAY RAMP (1) | (blank) (115) |  | BRONX (90% blank) | highway mainline | **yes** | 21:30,22:25,23:27,24:20,25:13 | highway/bridge reference point |
| 27 | 40.667236,-73.770004 | 114 | BELT PARKWAY (114) | (blank) (114) |  | QUEENS (89% blank) | highway mainline | **yes** | 21:27,22:27,23:24,24:20,25:16 | highway/bridge reference point |
| 28 | 40.848118,-73.930890 | 112 | WEST 181 STREET (71); AMSTERDAM AVENUE (30); WASHINGTON BRIDGE (10) | (blank) (57); AMSTERDAM AVENUE (32); WEST 181 STREET (23) | AMSTERDAM AVENUE (1) | MANHATTAN (51% blank) | surface intersection / street | **yes** | 21:25,22:24,23:40,24:23 |  |
| 29 | 40.802750,-73.933580 | 110 | EAST 125 STREET (99); 2 AVENUE (10); RFK BRIDGE EXIT 125 STREET 2 AVENUE (1) | 2 AVENUE (89); (blank) (13); EAST 125 STREET (8) |  | MANHATTAN (12% blank) | surface intersection / street | **yes** | 21:15,22:23,23:21,24:27,25:24 |  |
| 30 | 40.826275,-73.859710 | 109 | WHITE PLAINS ROAD (66); BRUCKNER BOULEVARD (43) | BRUCKNER BOULEVARD (65); WHITE PLAINS ROAD (39); (blank) (5) |  |  (100% blank) | surface intersection / street | **yes** | 21:33,22:26,23:30,24:20 |  |

### Placeholder suspects (all locations with 10 or more crashes)

| lat_lon | crashes | dominant_name | distinct_names | top2_name_share | location_type | years |
|---|---|---|---|---|---|---|
| 40.748917,-73.937390 | 24 | JACKSON AVENUE | 7 | 0.58 | surface intersection / street | 24:3,25:21 |
| 40.769306,-73.915508 | 11 | TRIBOROUGH BRIDGE | 14 | 0.25 | bridge / over water | 21:11 |

79 stacked locations lie near a borough centroid (<300 m) or a precinct centroid (<100 m) (1,428 crashes). Every one of them has 1 to 3 consistent street names (median top-two name share 1.00), so they are real intersections that happen to be near a centroid, not centroid placeholders.

### Largest address stacks (off-street points)

28.99% of all kept crashes are located only by a building address (`off_street_name`, no on/cross street). Their severity mix: pdo 74.19%, injury 25.77%, fatal 0.04%. Overall it is 60% pdo. The biggest address stacks are large retail, parking and venue sites, so many of these crashes likely happened in parking lots or driveways, not on the street:

| lat_lon | crashes | top_address | borough | pct_injury_or_fatal | years |
|---|---|---|---|---|---|
| 40.677654,-73.828660 | 76 | 110 00 ROCKAWAY BOULEVARD (76) | QUEENS | 22.40 | 21:14,22:26,23:16,24:20 |
| 40.817116,-73.883070 | 69 | 772 EDGEWATER ROAD (69) | BRONX | 14.50 | 21:8,22:26,23:24,24:11 |
| 40.665726,-73.964250 | 62 | 450 FLATBUSH AVENUE (62) | BROOKLYN | 43.50 | 21:9,22:25,23:14,24:14 |
| 40.788982,-73.930390 | 58 | 600 EAST 125 STREET (58) | MANHATTAN | 24.10 | 21:6,22:17,23:14,24:21 |
| 40.683420,-73.975450 | 58 | 625 ATLANTIC AVENUE (58) | BROOKLYN | 20.70 | 21:12,22:23,23:14,24:9 |
| 40.582233,-74.169070 | 51 | 2655 RICHMOND AVENUE (51) | (blank) | 19.60 | 21:7,22:17,23:9,24:18 |
| 40.623070,-74.149315 | 47 | 985 RICHMOND AVENUE (47) | (blank) | 4.30 | 21:2,22:14,23:17,24:14 |
| 40.608852,-74.153340 | 41 | 2800 VICTORY BOULEVARD (41) | (blank) | 39.00 | 21:13,22:10,23:10,24:8 |
| 40.755066,-73.844190 | 40 | 123 01 ROOSEVELT AVENUE (39) | QUEENS | 40.00 | 21:10,22:10,23:9,24:11 |
| 40.654760,-74.007240 | 35 | 976 3 AVENUE (35) | BROOKLYN | 37.10 | 21:4,22:8,23:14,24:9 |
| 40.572548,-74.169970 | 34 | 2975 RICHMOND AVENUE (34) | (blank) | 20.60 | 21:6,22:8,23:12,24:8 |
| 40.567192,-74.113045 | 32 | 2656 HYLAN BOULEVARD (32) | STATEN ISLAND | 21.90 | 21:1,22:7,23:11,24:13 |

## 2. Missing coordinates (dropped vs kept)

`dropped` = missing coordinates + zero coordinates (no rows fell outside the bbox). `drop_rate_pct` = dropped ÷ (kept + dropped) within the row.

### By year

| year | kept | dropped_missing | dropped_zero | dropped | drop_rate_pct | pct_of_kept | pct_of_dropped |
|---|---|---|---|---|---|---|---|
| 2021 | 100,896 | 8,788 | 874 | 9,662 | 8.74 | 22.44 | 25.21 |
| 2022 | 93,081 | 8,942 | 1,865 | 10,807 | 10.40 | 20.70 | 28.20 |
| 2023 | 89,017 | 7,282 | 309 | 7,591 | 7.86 | 19.80 | 19.81 |
| 2024 | 83,697 | 7,091 | 528 | 7,619 | 8.34 | 18.62 | 19.88 |
| 2025 | 82,918 | 726 | 1,915 | 2,641 | 3.09 | 18.44 | 6.89 |

### By borough (where filled)

| borough_filled | kept | dropped_missing | dropped_zero | dropped | drop_rate_pct | pct_of_kept | pct_of_dropped |
|---|---|---|---|---|---|---|---|
| BRONX | 56,289 | 1,451 | 777 | 2,228 | 3.81 | 12.52 | 5.81 |
| BROOKLYN | 117,509 | 1,919 | 1,513 | 3,432 | 2.84 | 26.14 | 8.96 |
| MANHATTAN | 59,324 | 1,356 | 971 | 2,327 | 3.77 | 13.19 | 6.07 |
| QUEENS | 92,615 | 1,687 | 1,140 | 2,827 | 2.96 | 20.60 | 7.38 |
| STATEN ISLAND | 13,461 | 311 | 161 | 472 | 3.39 | 2.99 | 1.23 |
| (missing) | 110,411 | 26,105 | 929 | 27,034 | 19.67 | 24.56 | 70.55 |

### By severity

| severity | kept | dropped_missing | dropped_zero | dropped | drop_rate_pct | pct_of_kept | pct_of_dropped |
|---|---|---|---|---|---|---|---|
| pdo | 268,684 | 19,443 | 3,528 | 22,971 | 7.88 | 59.76 | 59.95 |
| injury | 179,774 | 13,243 | 1,953 | 15,196 | 7.79 | 39.98 | 39.66 |
| fatal | 1,151 | 143 | 10 | 153 | 11.73 | 0.26 | 0.40 |

### By road-user flag

| flag | pct_of_kept | pct_of_dropped | drop_rate_pct_when_true | drop_rate_pct_when_false |
|---|---|---|---|---|
| ped_injured_or_killed | 9.06 | 6.03 | 5.37 | 8.09 |
| cyclist_injured_or_killed | 5.12 | 4.09 | 6.37 | 7.93 |
| motorist_injured_or_killed | 24.05 | 28.68 | 9.22 | 7.41 |
| other_injured_or_killed | 2.38 | 1.58 | 5.34 | 7.91 |
| bike_vehicle_involved | 7.84 | 6.17 | 6.28 | 7.98 |

### By road class of `on_street_name`

Name-based: *bridge_tunnel* (bridge/tunnel names), *limited_access* (expressways, highways, FDR, Belt/Cross Island/Grand Central/Henry Hudson/Bronx River/Hutchinson parkways and similar), *parkway_surface* (other parkways such as Eastern or Ocean Parkway), *other* (any other street), *missing*.

| on_street_class | kept | dropped_missing | dropped_zero | dropped | drop_rate_pct | pct_of_kept | pct_of_dropped |
|---|---|---|---|---|---|---|---|
| bridge_tunnel | 1,393 | 6,037 | 4 | 6,041 | 81.26 | 0.31 | 15.76 |
| limited_access | 49,421 | 8,455 | 70 | 8,525 | 14.71 | 10.99 | 22.25 |
| parkway_surface | 5,060 | 756 | 40 | 796 | 13.59 | 1.13 | 2.08 |
| other | 263,411 | 14,069 | 2,121 | 16,190 | 5.79 | 58.59 | 42.25 |
| missing | 130,324 | 3,512 | 3,256 | 6,768 | 4.94 | 28.99 | 17.66 |

Drop rate (%) by road class and year:

| on_street_class | drop_pct_2021 | drop_pct_2022 | drop_pct_2023 | drop_pct_2024 | drop_pct_2025 | crashes_all_years | kept_all_years |
|---|---|---|---|---|---|---|---|
| bridge_tunnel | 91.60 | 96.70 | 95.80 | 80.80 | 3.70 | 7,434 | 1,393 |
| limited_access | 17.70 | 18.70 | 19.10 | 13.00 | 1.80 | 57,946 | 49,421 |
| parkway_surface | 15.90 | 17.90 | 15.00 | 14.80 | 2.40 | 5,856 | 5,060 |
| other | 6.30 | 8.00 | 5.20 | 7.80 | 0.90 | 279,601 | 263,411 |
| missing | 4.30 | 6.20 | 3.20 | 3.60 | 7.40 | 137,092 | 130,324 |

Largest bridge and tunnel names:

| on_street_name | crashes | dropped | kept_2021_2024 | kept_2025 | drop_rate_pct |
|---|---|---|---|---|---|
| TRIBOROUGH BRIDGE | 1,340 | 1,087 | 48 | 205 | 81.10 |
| VERRAZANO BRIDGE UPPER | 1,338 | 1,096 | 36 | 206 | 81.90 |
| BRONX WHITESTONE BRIDGE | 689 | 642 | 34 | 13 | 93.20 |
| THROGS NECK BRIDGE | 517 | 488 | 14 | 15 | 94.40 |
| VERRAZANO BRIDGE LOWER | 460 | 358 | 27 | 75 | 77.80 |
| BROOKLYN BRIDGE | 439 | 344 | 37 | 58 | 78.40 |
| WILLIAMSBURG BRIDGE OUTER ROADWAY | 254 | 215 | 15 | 24 | 84.60 |
| BROOKLYN BATTERY TUNNEL | 251 | 199 | 20 | 32 | 79.30 |
| QUEENS MIDTOWN TUNNEL | 229 | 205 | 11 | 13 | 89.50 |
| WILLIAMSBURG BRIDGE INNER ROADWAY | 196 | 171 | 6 | 19 | 87.20 |
| MACOMBS DAM BRIDGE | 169 | 81 | 85 | 3 | 47.90 |
| VERRAZANO BRIDGE | 162 | 123 | 7 | 32 | 75.90 |
| WILLIS AVENUE BRIDGE | 129 | 100 | 6 | 23 | 77.50 |
| MANHATTAN BRIDGE UPPER | 122 | 99 | 4 | 19 | 81.10 |
| QUEENSBORO BRIDGE LOWER | 107 | 105 | 1 | 1 | 98.10 |

### Could the dropped crashes be geocoded later?

*on_and_cross*: both `on_street_name` and `cross_street_name` filled (intersection geocodable). *address only*: an `off_street_name` address but not both street names. *on_street_only*: a single street name, which for highways and bridges places the crash on a road but not at a point along it.

| group | dropped | pct_on_and_cross | pct_address_(off_street)_only | pct_on_street_only | pct_no_street_text |
|---|---|---|---|---|---|
| all dropped | 38,320 | 41.23 | 17.65 | 41.10 | 0.01 |
| missing_coordinates | 32,829 | 43.02 | 10.68 | 46.28 | 0.02 |
| zero_coordinates | 5,491 | 30.54 | 59.30 | 10.16 | 0.00 |
| year 2021 | 9,662 | 45.18 | 13.22 | 41.60 | 0.01 |
| year 2022 | 10,807 | 45.41 | 16.12 | 38.46 | 0.02 |
| year 2023 | 7,591 | 44.96 | 11.21 | 43.82 | 0.01 |
| year 2024 | 7,619 | 33.00 | 12.23 | 54.77 | 0.00 |
| year 2025 | 2,641 | 22.79 | 74.25 | 2.92 | 0.04 |

## 3. Hour 0

Kept crashes. `hour_00_excl_0000` is 00:01–00:59. The excess is the 00:00 count minus the average of the exactly-23:00 and exactly-01:00 counts (other on-the-hour minutes, which also attract rounding).

| year | crashes | pct_exactly_0000 | pct_hour_00_excl_0000 | pct_hour_23 | pct_hour_01 | pct_exactly_2300 | pct_exactly_0100 | n_exactly_0000 | n_hour_23 | n_hour_01 | excess_0000_over_neighbour_minutes | pct_crashes_excess_0000 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2021 | 100,896 | 1.74 | 2.88 | 3.47 | 2.44 | 0.52 | 0.36 | 1,753 | 3,503 | 2,464 | 1,312 | 1.30 |
| 2022 | 93,081 | 1.58 | 2.91 | 3.45 | 2.39 | 0.49 | 0.32 | 1,475 | 3,214 | 2,224 | 1,097 | 1.18 |
| 2023 | 89,017 | 1.69 | 2.64 | 3.45 | 2.49 | 0.51 | 0.36 | 1,506 | 3,069 | 2,219 | 1,120 | 1.26 |
| 2024 | 83,697 | 1.81 | 2.69 | 3.29 | 2.50 | 0.48 | 0.33 | 1,518 | 2,752 | 2,089 | 1,181 | 1.41 |
| 2025 | 82,918 | 2.04 | 2.74 | 3.22 | 2.20 | 0.40 | 0.28 | 1,694 | 2,671 | 1,826 | 1,414 | 1.71 |
| all | 449,609 | 1.77 | 2.78 | 3.38 | 2.41 | 0.48 | 0.33 | 7,946 | 15,209 | 10,822 | 6,124 | 1.36 |

Profile of exactly-00:00 crashes vs the rest of the night and the day:

| time_group | crashes | pct_injury_or_fatal | pct_ped_injured_or_killed | pct_cross_street_present | pct_borough_present |
|---|---|---|---|---|---|
| exactly 00:00 | 7,946 | 38.50 | 7.70 | 50.98 | 77.17 |
| other 23:00-01:59 | 38,530 | 38.36 | 5.58 | 48.77 | 70.78 |
| rest of day | 403,133 | 40.45 | 9.42 | 51.11 | 75.85 |

Among dropped crashes, exactly 00:00 is 1.51%, about the same as for kept crashes.

## Summary and recommendations

**1. Are any stacked points placeholders?** Almost none. Only 2 location(s) with 10 or more crashes meet a placeholder test (35 crashes): JACKSON AVENUE at 40.748917,-73.937390 (24 crashes, 7 names, years 24:3,25:21); TRIBOROUGH BRIDGE at 40.769306,-73.915508 (11 crashes, 14 names, years 21:11). These are complex sites with many ramps and approaches (an RFK/Triborough Bridge approach and Queens Plaza), not citywide or precinct defaults. No stack sits on a borough or precinct centroid with mixed names. The big stacks are real: busy intersections, and **highway/bridge reference points** (1,295 locations, 33,186 crashes). For a reference point the geocoder puts every crash on that stretch of expressway, often with no cross street, at one point, so the position *along* the highway is approximate.

- *Recommendation:* drop nothing. Optionally flag the 2 suspect sites. In Phase 2, snap reference-point crashes to the highway they name (on-street name to OSM `ref`/`name`), not to the nearest segment, which may be a service road or an overpass street. Spread or aggregate them along that highway at corridor level, rather than piling them on one segment. Also flag the **address stacks** (225 locations; 28.99% of all crashes are address-only). Use a maximum snap distance, such as 25–30 m, so crashes in parking lots and depots aren't credited to the nearest street, and report how many fail to snap.

**2. Is missingness concentrated?** Yes, and in a way that biases route comparisons. In 2021–2023, coordinates are missing for 92–97% of bridge/tunnel crashes, 18–19% of limited-access crashes, 15–18% on surface parkways, and 5–8% on other streets. Only 1,393 of 7,434 bridge crashes survive cleaning, and 857 of those survivors are from 2025, when the geocoder improved and bridge/highway drop rates fell to 4% and 2%. Pooled over 2021–2025, **bridges, tunnels and expressways will look several times safer than they are**. That mostly affects *driving* routes (and cycling routes over the East River bridges). Missingness is otherwise even: about 3–4% in every borough where borough is filled, and similar across severity. Pedestrian and cyclist crashes are dropped *less* often than motorist ones because they rarely happen on highways. Blank `borough` mostly marks highway crashes, which is why its drop rate is high.

- *Recommendation:* (a) Recover bridge/tunnel crashes by name: 41% of dropped crashes have only an on-street name, and 72% of those are bridge, tunnel or limited-access names, so a name → OSM-way lookup can place them at corridor level. (b) For segments on bridges and limited-access roads, estimate rates from years with good coverage (2025, maybe late 2024) and annualize, or show them with an explicit 'undercounted' note in the app. (c) Don't compare crash counts across years for these road classes. (d) The 41% of dropped crashes with both an on and a cross street could be geocoded with NYC GeoSearch in Phase 5. That is a cheap improvement but not needed for Phase 2.

**3. Hour 0.** Exactly 00:00 holds 1.77% of crashes, against 0.48% at exactly 23:00 and 0.33% at exactly 01:00. That is an excess of about 6,124 crashes (1.36% of all; rising to 1.71% in 2025). Without that excess, hour 0 would hold about 3.19% of crashes, between hour 23 (3.38%) and hour 1 (2.41%), as expected. Instead it holds 4.55%. The 00:00 crashes look like other night crashes in severity and record completeness, so they are a mix of genuine midnight crashes and records with an unknown time.

- *Recommendation:* keep these crashes for all location-based counts. For 'worst hours', treat exactly-00:00 as unknown time and exclude it. This drops about 1.8% of crashes from the hour-of-day chart and removes the false midnight peak. Say so in the app's method note.
