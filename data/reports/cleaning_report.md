# Phase 1 cleaning report: NYC Motor Vehicle Collisions, Crashes

- Dataset: `h9gi-nx95` (NYC Open Data, SODA API); data last updated 2026-11-09T14:34:01+00:00
- Study period: 2021-01-01 to 2025-12-31 (by `crash_date`)
- Downloaded: 2026-11-10T03:40:54.363593+00:00 (10 pages of 50,000 rows; server count at download time 487,929)
- Report generated: 2026-11-10T03:45:26.852484+00:00

## Row counts

| stage | rows |
|---|---|
| rows downloaded | 487,929 |
| after dedupe on collision_id | 487,929 |
| final (valid NYC coordinates) | 449,609 |

Final rows are 92.15% of rows downloaded.

## Rows dropped, by reason

Coordinate reasons are mutually exclusive, applied in the order missing, then zero, then outside the bounding box (lat 40.49 to 40.92, lon -74.27 to -73.68).

| step | reason | dropped | pct_of_downloaded | rows_after |
|---|---|---|---|---|
| dedupe | duplicate collision_id | 0 | 0.00 | 487,929 |
| filter_coordinates | missing_coordinates | 32,829 | 6.73 | 455,100 |
| filter_coordinates | zero_coordinates | 5,491 | 1.12 | 449,609 |
| filter_coordinates | outside_nyc_bbox | 0 | 0.00 | 449,609 |

Notes (no rows dropped):

- parse_datetimes: 0 unparseable crash_date, 0 unparseable crash_time (kept, as NA)
- cast_counts: number_of_persons_injured: 1 null -> 0, 0 negative, 0 non-integer

## Crashes per year and coordinate coverage

Counts are after dedupe and before the coordinate filter.

| year | crashes | valid_coords | pct_valid_coords | missing_coordinates | zero_coordinates | outside_nyc_bbox |
|---|---|---|---|---|---|---|
| 2021 | 110,558 | 100,896 | 91.26 | 8,788 | 874 | 0 |
| 2022 | 103,888 | 93,081 | 89.60 | 8,942 | 1,865 | 0 |
| 2023 | 96,608 | 89,017 | 92.14 | 7,282 | 309 | 0 |
| 2024 | 91,316 | 83,697 | 91.66 | 7,091 | 528 | 0 |
| 2025 | 85,559 | 82,918 | 96.91 | 726 | 1,915 | 0 |

## Monthly counts

A month is flagged *possibly incomplete* if it falls below 80% of the median of the six surrounding months or of the same calendar month in the other years.

**No months flagged.**

| period | crashes | valid_coords | pct_valid_coords | ratio_to_neighbours | ratio_to_same_month | possibly_incomplete |
|---|---|---|---|---|---|---|
| 2021-01 | 7,719 | 7,122 | 92.27 | 0.93 | 1.03 |  |
| 2021-02 | 6,976 | 6,456 | 92.55 | 0.82 | 1.02 |  |
| 2021-03 | 8,262 | 7,131 | 86.31 | 0.94 | 1.03 |  |
| 2021-04 | 8,754 | 8,067 | 92.15 | 0.96 | 1.17 |  |
| 2021-05 | 10,290 | 9,417 | 91.52 | 1.10 | 1.20 |  |
| 2021-06 | 10,611 | 9,759 | 91.97 | 1.07 | 1.31 |  |
| 2021-07 | 10,003 | 9,214 | 92.11 | 0.99 | 1.27 |  |
| 2021-08 | 9,880 | 8,988 | 90.97 | 0.98 | 1.26 |  |
| 2021-09 | 9,898 | 8,920 | 90.12 | 1.00 | 1.23 |  |
| 2021-10 | 10,205 | 9,294 | 91.07 | 1.06 | 1.24 |  |
| 2021-11 | 9,377 | 8,643 | 92.17 | 1.02 | 1.23 |  |
| 2021-12 | 8,583 | 7,885 | 91.87 | 0.94 | 1.10 |  |
| 2022-01 | 7,915 | 7,314 | 92.41 | 0.91 | 1.05 |  |
| 2022-02 | 7,391 | 6,485 | 87.74 | 0.85 | 1.08 |  |
| 2022-03 | 8,860 | 8,107 | 91.50 | 1.03 | 1.10 |  |
| 2022-04 | 8,550 | 7,216 | 84.40 | 0.96 | 1.15 |  |
| 2022-05 | 9,464 | 7,816 | 82.59 | 1.07 | 1.10 |  |
| 2022-06 | 9,478 | 8,431 | 88.95 | 1.07 | 1.17 |  |
| 2022-07 | 8,885 | 8,126 | 91.46 | 0.99 | 1.13 |  |
| 2022-08 | 8,923 | 8,206 | 91.96 | 1.00 | 1.14 |  |
| 2022-09 | 8,884 | 8,195 | 92.24 | 1.00 | 1.10 |  |
| 2022-10 | 8,960 | 8,134 | 90.78 | 1.04 | 1.08 |  |
| 2022-11 | 8,185 | 7,501 | 91.64 | 0.95 | 1.07 |  |
| 2022-12 | 8,393 | 7,550 | 89.96 | 1.03 | 1.08 |  |
| 2023-01 | 7,464 | 6,888 | 92.28 | 0.91 | 0.98 |  |
| 2023-02 | 6,884 | 6,393 | 92.87 | 0.84 | 1.00 |  |
| 2023-03 | 8,180 | 7,513 | 91.85 | 1.02 | 1.01 |  |
| 2023-04 | 7,772 | 7,120 | 91.61 | 0.95 | 0.99 |  |
| 2023-05 | 8,995 | 8,140 | 90.49 | 1.11 | 1.02 |  |
| 2023-06 | 8,191 | 7,583 | 92.58 | 1.00 | 0.94 |  |
| 2023-07 | 8,243 | 7,600 | 92.20 | 1.00 | 1.01 |  |
| 2023-08 | 8,015 | 7,400 | 92.33 | 0.97 | 0.97 |  |
| 2023-09 | 8,293 | 7,666 | 92.44 | 1.02 | 0.99 |  |
| 2023-10 | 8,717 | 8,017 | 91.97 | 1.09 | 1.04 |  |
| 2023-11 | 7,860 | 7,292 | 92.77 | 0.98 | 1.01 |  |
| 2023-12 | 7,994 | 7,405 | 92.63 | 1.02 | 1.00 |  |
| 2024-01 | 7,542 | 7,068 | 93.72 | 0.96 | 0.99 |  |
| 2024-02 | 6,841 | 6,415 | 93.77 | 0.87 | 0.99 |  |
| 2024-03 | 7,861 | 7,359 | 93.61 | 1.01 | 0.96 |  |
| 2024-04 | 7,161 | 6,687 | 93.38 | 0.93 | 0.88 |  |
| 2024-05 | 8,196 | 7,709 | 94.06 | 1.08 | 0.89 |  |
| 2024-06 | 7,967 | 7,504 | 94.19 | 1.03 | 0.90 |  |
| 2024-07 | 7,496 | 6,720 | 89.65 | 0.96 | 0.88 |  |
| 2024-08 | 7,640 | 6,312 | 82.62 | 0.98 | 0.90 |  |
| 2024-09 | 7,842 | 6,495 | 82.82 | 1.03 | 0.91 |  |
| 2024-10 | 7,796 | 6,956 | 89.23 | 1.03 | 0.88 |  |
| 2024-11 | 7,364 | 7,124 | 96.74 | 0.97 | 0.92 |  |
| 2024-12 | 7,610 | 7,348 | 96.56 | 1.06 | 0.93 |  |
| 2025-01 | 6,482 | 6,266 | 96.67 | 0.90 | 0.85 |  |
| 2025-02 | 5,988 | 5,784 | 96.59 | 0.83 | 0.86 |  |
| 2025-03 | 7,035 | 6,764 | 96.15 | 0.98 | 0.86 |  |
| 2025-04 | 6,924 | 6,693 | 96.66 | 0.96 | 0.85 |  |
| 2025-05 | 7,636 | 7,430 | 97.30 | 1.09 | 0.83 |  |
| 2025-06 | 7,486 | 7,254 | 96.90 | 1.04 | 0.85 |  |
| 2025-07 | 7,415 | 7,212 | 97.26 | 0.99 | 0.87 |  |
| 2025-08 | 6,992 | 6,793 | 97.15 | 0.93 | 0.83 |  |
| 2025-09 | 7,538 | 7,300 | 96.84 | 1.02 | 0.88 |  |
| 2025-10 | 7,538 | 7,318 | 97.08 | 1.02 | 0.85 |  |
| 2025-11 | 7,148 | 6,933 | 96.99 | 0.96 | 0.89 |  |
| 2025-12 | 7,377 | 7,171 | 97.21 | 0.98 | 0.90 |  |

## Severity (final rows)

`fatal` = anyone killed; `injury` = anyone injured, no deaths; `pdo` = property damage only (no reported injuries).

| severity | crashes | pct |
|---|---|---|
| pdo | 268,684 | 59.76 |
| injury | 179,774 | 39.98 |
| fatal | 1,151 | 0.26 |

## Road-user flags (final rows)

`other_injured_or_killed`: the persons totals exceed pedestrian + cyclist + motorist (mostly e-bike, e-scooter and moped crashes, whose riders aren't counted as cyclists). `bike_vehicle_involved` comes from vehicle types, not from injuries.

| flag | crashes | pct |
|---|---|---|
| ped_injured_or_killed | 40,726 | 9.06 |
| cyclist_injured_or_killed | 23,016 | 5.12 |
| motorist_injured_or_killed | 108,144 | 24.05 |
| other_injured_or_killed | 10,722 | 2.38 |
| bike_vehicle_involved | 35,238 | 7.84 |

People injured/killed (final rows):

| column | total |
|---|---|
| number_of_persons_injured | 240,052 |
| number_of_persons_killed | 1,200 |
| number_of_pedestrians_injured | 41,954 |
| number_of_pedestrians_killed | 558 |
| number_of_cyclist_injured | 23,276 |
| number_of_cyclist_killed | 94 |
| number_of_motorist_injured | 163,685 |
| number_of_motorist_killed | 458 |
| number_of_other_injured | 11,138 |
| number_of_other_killed | 90 |

## Bike vehicle-type values matched

Values from `vehicle_type_code1`, `vehicle_type_code2` and `vehicle_type_code_3` to `_5` that set `bike_vehicle_involved` (counts are across all five fields, final rows). Please review.

| raw_value | n | normalized | is_bike |
|---|---|---|---|
| Bike | 25,290 | bike | **yes** |
| E-Bike | 10,485 | e bike | **yes** |
| E-BIKE | 8 | e bike | **yes** |
| E-bike | 6 | e bike | **yes** |
| Ebike | 3 | ebike | **yes** |
| Bicyclist | 3 | bicyclist | **yes** |
| e-bike | 3 | e bike | **yes** |
| Electric Bike | 2 | electric bike | **yes** |
| E Bike w p | 2 | e bike w p | **yes** |
| EBIKE | 2 | ebike | **yes** |
| E BIKE | 2 | e bike | **yes** |
| E bike | 1 | e bike | **yes** |
| PEDAL BIKE | 1 | pedal bike | **yes** |
| Bicycle | 1 | bicycle | **yes** |
| Citi bike | 1 | citi bike | **yes** |
| CITIBIKE | 1 | citibike | **yes** |
| E-BIKE NO PEDALS | 1 | e bike no pedals | **yes** |
| bicycle | 1 | bicycle | **yes** |
| e-BIKE | 1 | e bike | **yes** |
| E Bike | 1 | e bike | **yes** |
| BICYCLE | 1 | bicycle | **yes** |

## Other observations

- `borough` is missing on 24.56% of final rows (location is still known from lat/lon).
- 163,459 unique coordinate pairs; 38.36% of crashes sit at a coordinate shared by 10 or more crashes (max 227 at one point). Geocoding stacks crashes on intersections, which matters for snapping in Phase 2.
- 1.77% of crashes have `crash_time` exactly 00:00 (hour 0: 20,445 vs hour 1: 10,822), so 00:00 likely stands in for an unknown time. 16.87% are exactly on the hour (rounding). Treat hour 0 with care in 'worst hours'.
