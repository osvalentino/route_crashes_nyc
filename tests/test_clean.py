import pandas as pd
import pytest

from crashcommute import clean
from crashcommute.collect import COUNT_FIELDS


def _counts(**overrides):
    row = {c: 0 for c in COUNT_FIELDS}
    row.update(overrides)
    return row


@pytest.fixture
def severity_df():
    rows = [
        _counts(),  # nothing -> pdo
        _counts(number_of_persons_injured=2, number_of_motorist_injured=2),  # injury
        _counts(number_of_persons_injured=1, number_of_persons_killed=1,
                number_of_pedestrians_killed=1, number_of_cyclist_injured=1),  # fatal beats injury
        _counts(number_of_cyclist_injured=1),  # total column disagrees, still injury
        _counts(number_of_pedestrians_killed=1),  # total column disagrees, still fatal
    ]
    return pd.DataFrame(rows)


def test_severity(severity_df):
    out = clean.derive_severity(severity_df)
    assert list(out["severity"].astype(str)) == ["pdo", "injury", "fatal", "injury", "fatal"]


def test_road_user_flags(severity_df):
    out = clean.derive_severity(severity_df)
    assert list(out["ped_injured_or_killed"]) == [False, False, True, False, True]
    assert list(out["cyclist_injured_or_killed"]) == [False, False, True, True, False]
    assert list(out["motorist_injured_or_killed"]) == [False, True, False, False, False]


def test_cast_counts_handles_strings_and_nulls():
    df = pd.DataFrame({c: ["1", None, "0"] for c in COUNT_FIELDS})
    out = clean.cast_counts(df)
    for c in COUNT_FIELDS:
        assert out[c].dtype == "int64"
        assert list(out[c]) == [1, 0, 0]


def test_coordinate_filter_reasons_and_counts():
    df = pd.DataFrame(
        {
            "latitude":  ["40.7128", None, "40.70", "0", "0.0", "41.50", "40.60", "40.75", "abc"],
            "longitude": ["-74.0060", "-73.9", None, "0", "-73.95", "-73.95", "-75.00", "-73.90", "-73.9"],
        }
    )
    reasons = clean.coordinate_problem(df)
    assert list(reasons.fillna("ok")) == [
        "ok",
        "missing_coordinates",
        "missing_coordinates",
        "zero_coordinates",
        "zero_coordinates",
        "outside_nyc_bbox",
        "outside_nyc_bbox",
        "ok",
        "missing_coordinates",
    ]
    clog = clean.CleaningLog(rows_downloaded=len(df))
    out = clean.filter_coordinates(df, clog)
    assert len(out) == 2
    assert out["latitude"].dtype == float
    dropped = {s["reason"]: s["dropped"] for s in clog.steps}
    assert dropped == {"missing_coordinates": 3, "zero_coordinates": 2, "outside_nyc_bbox": 2}


def test_bbox_edges_are_inclusive():
    df = pd.DataFrame({"latitude": [40.49, 40.92], "longitude": [-74.27, -73.68]})
    assert clean.coordinate_problem(df).isna().all()


@pytest.mark.parametrize(
    "value",
    ["Bike", "BIKE", "bike", "Bicycle", "bicycle", "E-Bike", "E-BIKE", "e bike", "Ebike",
     "E-Bik", "Bicyc", "bycicle", "Bicyle", "Citi Bike", "Pedal bike", "Electric Bicycle", " bike ", "E Bike w p", "E-BIKE NO PEDALS", "Bicyclist", "CITIBIKE", "Pedicab", "PEDI CAB"],
)
def test_bike_values_match(value):
    assert clean.is_bike_type(value)


@pytest.mark.parametrize(
    "value",
    ["Sedan", "Motorbike", "Motorcycle", "Minibike", "Dirt Bike", "Moped", "E-Scooter",
     "Pocket bike", "Gas bicycl", "gas bike", "Moped bike", "BK", "E-Unicycle", "Station Wagon/Sport Utility Vehicle", "Bus", "", None, float("nan")],
)
def test_non_bike_values_do_not_match(value):
    assert not clean.is_bike_type(value)


def test_normalize_vehicle_type():
    assert clean.normalize_vehicle_type("  E-Bike ") == "e bike"
    assert clean.normalize_vehicle_type("Station Wagon/Sport Utility Vehicle") == "station wagon sport utility vehicle"
    assert clean.normalize_vehicle_type("---") is None
    assert clean.normalize_vehicle_type(None) is None


def test_bike_involved_any_vehicle_field():
    df = pd.DataFrame(
        {
            "vehicle_type_code1": ["Sedan", "Sedan", None],
            "vehicle_type_code2": [None, "Taxi", "Sedan"],
            "vehicle_type_code_3": [None, None, None],
            "vehicle_type_code_4": [None, "e-bike", None],
            "vehicle_type_code_5": ["Bike", None, None],
        }
    )
    out, matched = clean.derive_bike_involved(df, verbose=False)
    assert list(out["bike_vehicle_involved"]) == [True, True, False]
    assert set(matched["raw_value"]) == {"Bike", "e-bike"}


def test_dedupe_and_datetime():
    df = pd.DataFrame(
        {
            "collision_id": ["a", "a", "b", None],
            "crash_date": ["2024-03-05T00:00:00.000"] * 4,
            "crash_time": ["7:05", "7:05", "23:59", "0:00"],
        }
    )
    clog = clean.CleaningLog(rows_downloaded=4)
    out = clean.parse_datetimes(clean.dedupe(df, clog))
    assert list(out["collision_id"]) == ["a", "b"]
    assert out.loc[0, "crash_datetime"] == pd.Timestamp("2024-03-05 07:05")
    assert list(out["hour"]) == [7, 23]
    assert out.loc[0, "day_of_week"] == 1  # Tuesday
    assert sum(s["dropped"] for s in clog.steps) == 2


def test_other_injured_counts_unattributed_people():
    df = pd.DataFrame([
        _counts(number_of_persons_injured=2, number_of_cyclist_injured=1),  # 1 unattributed
        _counts(number_of_persons_injured=1, number_of_motorist_injured=1),  # fully attributed
        _counts(number_of_persons_killed=1),  # unattributed death
    ])
    out = clean.derive_severity(df)
    assert list(out["number_of_other_injured"]) == [1, 0, 0]
    assert list(out["other_injured_or_killed"]) == [True, False, True]
    assert list(out["severity"].astype(str)) == ["injury", "injury", "fatal"]


@pytest.mark.parametrize(
    "value,expected",
    [("E-Scooter", True), ("Standing Scooter", True), ("SCOOTER", True), ("kick scoot", True),
     ("Lime Scoot", True), ("Razor Scoo", True), ("Motorscooter", False), ("GAS SCOOTE", False),
     ("Moped scoo", False), ("50cc Scoot", False), ("REVEL SCOO", False), ("Handicap Scooter", False),
     ("E-Bike", False), (None, False)],
)
def test_escooter_matcher(value, expected):
    assert clean.is_escooter_type(value) is expected


@pytest.mark.parametrize("value", ["Bike", "E-Bike", "Pedicab", "E-Scooter", "Standing Scooter"])
def test_micromobility_matcher(value):
    assert clean.is_micromobility_type(value)


def test_flag_time_unknown():
    df = pd.DataFrame({"crash_time": ["00:00", "0:00", "00:01", "23:59", None]})
    assert list(clean.flag_time_unknown(df)["time_unknown"]) == [True, True, False, False, False]
