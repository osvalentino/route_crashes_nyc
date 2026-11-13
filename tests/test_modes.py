import pandas as pd

from crashcommute import modes
from crashcommute.collect import COUNT_FIELDS, VEHICLE_TYPE_FIELDS


def _row(vehicles=(), time="12:00", **counts):
    r = {c: 0 for c in COUNT_FIELDS}
    r.update(counts)
    for i, f in enumerate(VEHICLE_TYPE_FIELDS):
        r[f] = vehicles[i] if i < len(vehicles) else None
    r["crash_time"] = time
    return r


def test_mode_definitions_and_people_counts():
    df = pd.DataFrame([
        _row(["Sedan"], number_of_persons_injured=1, number_of_pedestrians_injured=1),          # walk
        _row(["Sedan", "Bike"], number_of_persons_injured=1, number_of_cyclist_injured=1),       # bike (cyclist col)
        _row(["Sedan", "E-Scooter"], number_of_persons_injured=1),                                # bike (other + e-scooter)
        _row(["Sedan", "Moped"], number_of_persons_injured=1),                                    # other, not micromobility
        _row(["Sedan", "Pedicab"], time="00:00"),                                                 # pdo, bike vehicle, time unknown
        _row(["Sedan"], number_of_persons_killed=1, number_of_motorist_killed=1),                # fatal motorist
    ])
    out = modes.add_mode_columns(df)
    assert list(out["walk"]) == [True, False, False, False, False, False]
    assert list(out["bike"]) == [False, True, True, False, False, False]
    assert list(out["bike_vehicle_any"]) == [False, True, False, False, True, False]
    assert out["drive_all"].all()
    assert list(out["drive_injury"]) == [True, True, True, True, False, False]
    assert list(out["fatal"]) == [False, False, False, False, False, True]
    assert list(out["cyc_injured"]) == [0, 1, 1, 0, 0, 0]
    assert list(out["persons_injured"]) == [1, 1, 1, 1, 0, 0]
    assert list(out["mot_killed"]) == [0, 0, 0, 0, 0, 1]
    assert list(out["time_unknown"]) == [False, False, False, False, True, False]
    # walk/bike crashes are always injury or fatal
    assert (out["walk"] == out["walk_injury"] | out["walk_fatal"]).all()
    assert (out["bike"] == out["bike_injury"] | out["bike_fatal"]).all()
