import pandas as pd
import pytest

from crashcommute import diagnostics as dg


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("E 125 ST", "EAST 125 STREET"),
        ("EAST 125TH STREET", "EAST 125 STREET"),
        ("Van Wyck Expwy", "VAN WYCK EXPRESSWAY"),
        ("MANHATTAN BR UPPER", "MANHATTAN BRIDGE UPPER"),
        ("  ", None),
        (None, None),
    ],
)
def test_normalize_street(raw, expected):
    assert dg.normalize_street(raw) == expected


@pytest.mark.parametrize(
    "name,cls",
    [
        ("VERRAZANO BRIDGE UPPER", "bridge_tunnel"),
        ("QUEENS MIDTOWN TUNNEL", "bridge_tunnel"),
        ("BELT PARKWAY", "limited_access"),
        ("CROSS BRONX EXPY", "limited_access"),
        ("FDR DRIVE", "limited_access"),
        ("EASTERN PARKWAY", "parkway_surface"),
        ("OCEAN PKWY", "parkway_surface"),
        ("BRUCKNER BOULEVARD", "other"),
        (None, "missing"),
    ],
)
def test_classify_road_name(name, cls):
    assert dg.classify_road_name(name) == cls


def test_stack_size_distribution():
    df = pd.DataFrame(
        {
            "latitude": [40.7] * 12 + [40.71] * 3 + [40.72],
            "longitude": [-73.9] * 12 + [-73.91] * 3 + [-73.92],
        }
    )
    out = dg.stack_size_distribution(df).set_index("stack_size")
    assert out.loc["1", "locations"] == 1
    assert out.loc["2-9", "crashes"] == 3
    assert out.loc["10-49", "crashes"] == 12
    assert out["crashes"].sum() == len(df)


def test_hour_zero_table_counts_and_excess():
    times = ["00:00"] * 5 + ["00:30", "23:00", "23:15", "01:00", "12:00"]
    df = pd.DataFrame({"crash_time": times, "year": [2024] * len(times)})
    row = dg.hour_zero_table(df).set_index("year").loc["2024"]
    assert row["n_exactly_0000"] == 5
    assert row["n_hour_23"] == 2
    assert row["n_hour_01"] == 1
    assert row["pct_hour_00_excl_0000"] == 10.0
    assert row["excess_0000_over_neighbour_minutes"] == 4  # 5 - mean(1, 1)


def test_compare_dropped_kept():
    audit = pd.DataFrame(
        {
            "year": [2021, 2021, 2021, 2022],
            "coord_status": ["kept", "missing_coordinates", "zero_coordinates", "kept"],
        }
    )
    out = dg.compare_dropped_kept(audit, "year").set_index("year")
    assert out.loc[2021, "dropped"] == 2
    assert out.loc[2021, "drop_rate_pct"] == pytest.approx(66.67)
    assert out.loc[2022, "drop_rate_pct"] == 0
