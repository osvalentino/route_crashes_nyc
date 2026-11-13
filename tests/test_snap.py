import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import LineString, Point

from crashcommute import aggregate, network, snap
from crashcommute.collect import COUNT_FIELDS, VEHICLE_TYPE_FIELDS

CRS = "EPSG:32618"


# --------------------------------------------------------------------------- #
# Name normalizer
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "a,b",
    [
        ("EAST 125 STREET", "East 125th Street"),
        ("E 125 ST", "East 125th Street"),
        ("1 AVENUE", "1st Avenue"),
        ("FIRST AVENUE", "1st Avenue"),
        ("THIRD AVE", "3rd Avenue"),
        ("WEST 42 ST", "West 42nd Street"),
        ("BROOKLYN QUEENS EXPRESSWAY", "Brooklyn-Queens Expressway"),
        ("VAN WYCK EXPWY", "Van Wyck Expressway"),
        ("CROSS BRONX EXPY", "Cross Bronx Expressway"),
        ("GRAND CENTRAL PKWY", "Grand Central Parkway"),
        ("MARTIN LUTHER KING JR BOULEVARD", "Martin Luther King Jr. Boulevard"),
        ("PELHAM PARKWAY NORTH", "Pelham Parkway North"),
        ("ST NICHOLAS AVENUE", "Saint Nicholas Avenue"),
        ("FT HAMILTON PKWY", "Fort Hamilton Parkway"),
    ],
)
def test_normalize_name_matches_nypd_and_osm(a, b):
    assert snap.normalize_name(a) == snap.normalize_name(b)


def test_normalize_name_details():
    assert snap.normalize_name("East 125th Street") == "E 125 ST"
    assert snap.normalize_name("  queens   blvd ") == "QUEENS BLVD"
    assert snap.normalize_name("G.C.P / L.I.E. (CDR)") == "GCP LIE CDR"
    assert snap.normalize_name("") is None
    assert snap.normalize_name(None) is None
    assert snap.normalize_name(float("nan")) is None


def test_street_from_address():
    assert snap.street_from_address("110-00    ROCKAWAY BOULEVARD") == "ROCKAWAY BLVD"
    assert snap.street_from_address("355       FOOD CENTER DRIVE") == "FOOD CENTER DR"
    assert snap.street_from_address("123-01 ROOSEVELT AVENUE") == "ROOSEVELT AVE"
    assert snap.street_from_address(None) is None


@pytest.mark.parametrize('address,expected', [
    ('350 5 AVENUE', '5 AVE'),
    ('123 42 STREET', '42 ST'),
    ('110-00 37 AVENUE', '37 AVE'),
    ('350 FIFTH AVENUE', '5 AVE'),
    ('123A EAST 42ND STREET', 'E 42 ST'),
    ('5 AVENUE', '5 AVE'),
    ('', None),
])
def test_numbered_street_addresses(address, expected):
    assert snap.street_from_address(address) == expected


def test_numbered_address_prefers_named_segment(tiny_network):
    segs, nodes = tiny_network
    segs = segs.copy()
    segs.loc[segs.segment_id == 2, 'name_norm'] = '5 AVE'
    crashes = _crashes([(150, 20, None, None, '350 5 AVENUE')])
    out = snap.assign_crashes(crashes, nodes, segs)
    assert out.loc[0, 'element_id'] == 2
    assert out.loc[0, 'outcome'] == 'segment_name_match'


# --------------------------------------------------------------------------- #
# Limited-access classifier
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "name,corridor",
    [
        ("BELT PARKWAY", "BELT PKWY"),
        ("BELT PARKWAY RAMP", "BELT PKWY"),
        ("BROOKLYN QUEENS EXPRESSWAY", "BROOKLYN QUEENS EXPY"),
        ("BQE", "BROOKLYN QUEENS EXPY"),
        ("GOWANUS EXPY (BQE)", "GOWANUS EXPY"),
        ("L.I.E.", "LONG ISLAND EXPY"),
        ("VANWYCK EXPRESSWAY", "VAN WYCK EXPY"),
        ("MAJOR DEEGAN EXPRESSWAY", "MAJOR DEEGAN EXPY"),
        ("FDR DRIVE", "FDR DR"),
        ("Franklin D. Roosevelt East River Drive", "FDR DR"),
        ("HENRY HUDSON PARKWAY", "HENRY HUDSON PKWY"),
        ("HUTCHINSON RIVER PARKWAY", "HUTCHINSON RIVER PKWY"),
        ("BRUCKNER EXPRESSWAY", "BRUCKNER EXPY"),
        ("STATEN ISLAND EXPRESSWAY", "STATEN ISLAND EXPY"),
        ("VERRAZANO BRIDGE UPPER", "VERRAZZANO NARROWS BRIDGE"),
        ("Verrazzano-Narrows Bridge", "VERRAZZANO NARROWS BRIDGE"),
        ("TRIBOROUGH BRIDGE", "RFK TRIBOROUGH BRIDGE"),
        ("Robert F. Kennedy Bridge", "RFK TRIBOROUGH BRIDGE"),
        ("BROOKLYN BRIDGE", "BROOKLYN BRIDGE"),
        ("MANHATTAN BR UPPER", "MANHATTAN BRIDGE"),
        ("ED KOCH QUEENSBORO BRG", "QUEENSBORO BRIDGE"),
        ("BROOKLYN BATTERY TUNNEL", "HUGH L CAREY TUNNEL"),
        ("WILLIS AVE BRIDGE", "WILLIS AVE BRIDGE"),
        ("THIRD AVENUE BRIDGE", "3 AVE BRIDGE"),
        ("JFK Expressway", "JFK EXPY"),
        ("John F Kennedy Expressway", "JFK EXPY"),
        ("Dr. Martin Luther King Jr. Expressway", "DR MARTIN LUTHER KING JR EXPY"),
        ("Trans-Manhattan Expressway Upper Level", "TRANS MANHATTAN EXPY"),
        ("Hutchinson River Expressway", "HUTCHINSON RIVER EXPY"),
    ],
)
def test_limited_access_names(name, corridor):
    assert snap.limited_access_corridor(name) == corridor


@pytest.mark.parametrize(
    "name",
    [
        "EASTERN PARKWAY", "Eastern Parkway", "OCEAN PKWY", "PELHAM PARKWAY", "BAY PARKWAY",
        "BRIDGE STREET", "Bridge Street", "BRIDGE PLAZA", "KINGS HIGHWAY", "SUNRISE HIGHWAY",
        "HORACE HARDING EXPRESSWAY", "BRUCKNER BOULEVARD", "VAN WYCK EXPRESSWAY SERVICE ROAD",
        "Long Island Expressway Service Road", "MAJOR DEEGAN SERVICE ROAD", "HUTCHINSON RIVER PARKWAY EAST",
        "QUEENS BOULEVARD", "WASHINGTON STREET", "BROOKLYN AVENUE", "UNION TPKE", None, "",
        "HENRY HUDSON PARKWAY EAST", "HENRY HUDSON PKWY W", "VAN WYCK EXPY N SV RD",
        "MARTIN LUTHER KING JR", "DR MARTIN LUTHER KING JR BOULEVARD", "WILLOWBROOK ROAD",
    ],
)
def test_surface_names_are_not_limited_access(name):
    assert not snap.is_limited_access_name(name)


def test_washington_bridge_vs_gwb():
    assert snap.limited_access_corridor("GEORGE WASHINGTON BRIDGE") == "GEORGE WASHINGTON BRIDGE"
    assert snap.limited_access_corridor("WASHINGTON BRIDGE 181 ST") == "WASHINGTON BRIDGE"


# --------------------------------------------------------------------------- #
# Location type
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "on,cross,expected",
    [
        ("BELT PARKWAY", None, "limited_access"),
        ("BELT PARKWAY", "BAY PARKWAY", "limited_access"),
        ("WEST FORDHAM ROAD", "MAJOR DEEGAN EXPRESSWAY", "intersection"),
        ("ATLANTIC AVENUE", "PENNSYLVANIA AVENUE", "intersection"),
        ("ATLANTIC AVENUE", None, "address"),
        (None, None, "address"),
        ("EASTERN PARKWAY", "UTICA AVENUE", "intersection"),
        ("VAN WYCK EXPRESSWAY SERVICE ROAD", None, "address"),
    ],
)
def test_location_type(on, cross, expected):
    assert snap.location_type(on, cross) == expected


def test_add_location_columns_vectorized_matches_scalar():
    df = pd.DataFrame({
        "on_street_name": ["BELT PARKWAY", "ATLANTIC AVENUE", None, "QUEENS BLVD"],
        "cross_street_name": [None, "PENNSYLVANIA AVENUE", None, None],
        "off_street_name": [None, None, "110-00 ROCKAWAY BOULEVARD", None],
    })
    out = snap.add_location_columns(df)
    assert list(out["location_type"]) == ["limited_access", "intersection", "address", "address"]
    assert list(out["match_street"]) == ["BELT PKWY", "ATLANTIC AVE", "ROCKAWAY BLVD", "QUEENS BLVD"]
    assert out["la_corridor"].iloc[0] == "BELT PKWY"


# --------------------------------------------------------------------------- #
# Network helpers
# --------------------------------------------------------------------------- #
def test_network_attribute_helpers():
    assert network.as_list(["a", "b", "a"]) == ["a", "b"]
    assert network.as_list("x") == ["x"]
    assert network.as_list(float("nan")) == []
    assert network.primary_highway(["residential", "primary"]) == "primary"
    assert network.primary_highway(["motorway_link", "trunk"]) == "motorway_link"
    assert network.primary_highway([]) is None


def test_trunk_review_accepts_parquet_list_arrays(tmp_path):
    layer = gpd.GeoDataFrame({
        'name_list': [[], ['Linden Boulevard']], 'highway': ['trunk', 'trunk'],
        'is_limited_access': [False, False], 'la_corridor': [None, None], 'length_m': [10.0, 20.0],
    }, geometry=[LineString([(0, 0), (10, 0)]), LineString([(10, 0), (30, 0)])], crs=CRS)
    path = tmp_path / 'segments.parquet'
    layer.to_parquet(path)
    review = network.trunk_name_review(gpd.read_parquet(path))
    assert set(review.name) == {'(no name)', 'Linden Boulevard'}
    assert review.segments.sum() == 2


@pytest.mark.parametrize(
    "highway,names,expected",
    [
        ("motorway", [], True),
        ("motorway_link", ["Some Ramp"], True),
        ("trunk", ["Belt Parkway"], True),
        ("trunk", ["Eastern Parkway"], False),
        ("trunk", ["Long Island Expressway Service Road"], False),
        ("trunk_link", [], False),
        ("primary", ["Brooklyn Bridge"], True),
        ("primary", ["Ocean Parkway"], False),
        ("secondary", ["Bridge Street"], False),
        ("trunk", ["Brooklyn Bridge Boulevard", "Brooklyn Bridge"], False),
        ("secondary", ["Henry Hudson Parkway East", "Henry Hudson Parkway"], False),
    ],
)
def test_edge_limited_access(highway, names, expected):
    assert network.classify_edge_limited_access(highway, names)[0] is expected


# --------------------------------------------------------------------------- #
# Assignment rules on a tiny synthetic network
# --------------------------------------------------------------------------- #
#   N1 (0,0) --- MAIN ST --- N2 (100,0) --- MAIN ST --- N3 (200,0)
#                              |
#                           SIDE AVE
#                              |
#                           N4 (100,100)
#   plus a limited-access segment (BELT PKWY) along y = -40 and a node N5 at (100,-40)
#   whose only segment is limited-access.
@pytest.fixture
def tiny_network():
    segs = gpd.GeoDataFrame(
        {
            "segment_id": [0, 1, 2, 3],
            "name_norm": ["MAIN ST", "MAIN ST", "SIDE AVE", "BELT PKWY"],
            "is_limited_access": [False, False, False, True],
        },
        geometry=[LineString([(0, 0), (100, 0)]), LineString([(100, 0), (200, 0)]),
                  LineString([(100, 0), (100, 100)]), LineString([(0, -40), (200, -40)])],
        crs=CRS,
    )
    nodes = gpd.GeoDataFrame(
        {
            "node_id": [1, 2, 3, 4, 5],
            "street_names_norm": ["MAIN ST", "MAIN ST|SIDE AVE", "MAIN ST", "SIDE AVE", "BELT PKWY"],
            "all_limited_access": [False, False, False, False, True],
        },
        geometry=[Point(0, 0), Point(100, 0), Point(200, 0), Point(100, 100), Point(100, -40)],
        crs=CRS,
    )
    return segs, nodes


def _crashes(rows):
    df = pd.DataFrame(rows, columns=["x", "y", "on_street_name", "cross_street_name", "off_street_name"])
    gdf = gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(df.x, df.y), crs=CRS)
    return snap.add_location_columns(gdf)


def test_assignment_rules(tiny_network):
    segs, nodes = tiny_network
    crashes = _crashes([
        (103, 4, "MAIN STREET", "SIDE AVENUE", None),      # 0: node 2 (5 m)
        (12, 0, "SIDE AVENUE", "MAIN STREET", None),       # 1: node 1 is 12 m away but only MAIN matches...
        (100, -38, "SIDE AVENUE", "MAIN STREET", None),    # 2: near the LA-only node 5 -> not a candidate
        (150, 30, "MAIN STREET", "SIDE AVENUE", None),     # 3: no node within R -> fallback, name-match MAIN ST (30 m)
        (150, 20, None, None, "10 SIDE AVENUE"),           # 4: address, SIDE AVE within 50 m preferred over nearer MAIN ST
        (60, 10, "ELM STREET", None, None),                # 5: address, no name match -> nearest within 25 m
        (60, 70, "ELM STREET", None, None),                # 6: nothing within 25 m and no name match -> unsnapped
        (50, -40, "BELT PARKWAY", None, None),             # 7: limited-access -> set aside
    ])
    out = snap.assign_crashes(crashes, nodes, segs, radius=25)
    assert list(out["element_type"]) == ["node", "node", "segment", "segment", "segment", "segment",
                                         "unsnapped", "limited_access"]
    assert out.loc[0, "element_id"] == 2 and out.loc[0, "name_match"]
    assert out.loc[1, "element_id"] == 1
    # crash 2: the only node within 25 m (5) is limited-access-only -> fallback to segments
    assert out.loc[2, "fallback_from_intersection"]
    assert out.loc[2, "outcome"] == "segment_name_match"   # MAIN ST at 38 m, by cross-street name
    assert out.loc[3, "outcome"] == "segment_name_match" and out.loc[3, "element_id"] in (0, 1)
    assert out.loc[4, "outcome"] == "segment_name_match" and out.loc[4, "element_id"] == 2
    assert out.loc[5, "outcome"] == "segment_nearest" and out.loc[5, "element_id"] == 0
    assert out.loc[6, "outcome"] == "unsnapped"
    assert out.loc[7, "outcome"] == "limited_access" and pd.isna(out.loc[7, "element_id"])
    # never assigned to a limited-access segment
    assert not out["element_id"].isin([3]).any() or (out["element_type"] != "segment").all()
    # snap points lie on the assigned element
    assert out.loc[4, "snap_x"] == pytest.approx(100) and out.loc[4, "snap_y"] == pytest.approx(20)


def test_name_preference_among_nodes(tiny_network):
    segs, nodes = tiny_network
    # 9 m from node 1 (MAIN only), 11 m... both within R; node 2 matches both names
    nodes2 = nodes.copy()
    nodes2.loc[nodes2.node_id == 2, "geometry"] = Point(20, 0)
    crashes = _crashes([(9, 0, "MAIN STREET", "SIDE AVENUE", None)])
    out = snap.assign_crashes(crashes, nodes2, segs, radius=25)
    assert out.loc[0, "element_id"] == 2  # farther but matches 2 names


def test_radius_sensitivity_detects_node_to_segment_change(tiny_network):
    from crashcommute.phase2a_qa import radius_sensitivity
    segs, nodes = tiny_network
    crashes = _crashes([(20, 0, 'MAIN STREET', 'SIDE AVENUE', None)])
    crashes['year'] = 2024
    baseline = snap.assign_crashes(crashes, nodes, segs, radius=25)
    table = radius_sensitivity(crashes, nodes, segs, baseline, radii=(15, 25))
    table = table.loc[table.year_group.eq('all')].set_index('radius_m')
    assert table.loc[15, 'node'] == 0 and table.loc[15, 'segment'] == 1
    assert table.loc[15, 'changed_from_25m'] == 1
    assert table.loc[25, 'node'] == 1 and table.loc[25, 'changed_from_25m'] == 0


# --------------------------------------------------------------------------- #
# Aggregation
# --------------------------------------------------------------------------- #
def _snapped_rows():
    base = {c: 0 for c in COUNT_FIELDS}
    rows = []
    for et, eid, extra, veh, year, t in [
        ("node", 2, {"number_of_persons_injured": 1, "number_of_pedestrians_injured": 1}, ["Sedan"], 2021, "08:10"),
        ("node", 2, {}, ["Sedan"], 2025, "00:00"),
        ("segment", 0, {"number_of_persons_injured": 1}, ["E-Scooter"], 2024, "17:00"),
        ("segment", 0, {"number_of_persons_killed": 1, "number_of_motorist_killed": 1}, ["Sedan"], 2022, "17:30"),
        ("limited_access", None, {"number_of_persons_injured": 2, "number_of_motorist_injured": 2}, ["Sedan"], 2023, "09:00"),
        ("unsnapped", None, {}, ["Sedan"], 2023, "10:00"),
    ]:
        r = dict(base, **extra)
        for i, f in enumerate(VEHICLE_TYPE_FIELDS):
            r[f] = veh[i] if i < len(veh) else None
        r.update(element_type=et, element_id=eid, year=year, crash_time=t, hour=int(t[:2]))
        rows.append(r)
    df = pd.DataFrame(rows)
    df["element_id"] = df["element_id"].astype("Int64")
    from crashcommute import clean
    return clean.derive_severity(df)


def test_aggregation_and_hourly(tiny_network):
    segs, nodes = tiny_network
    snapped = _snapped_rows()
    seg, node = aggregate.build_layers(snapped, segs, nodes)
    n2 = node.set_index("node_id").loc[2]
    assert n2["drive_all"] == 2 and n2["walk"] == 1 and n2["ped_injured"] == 1
    assert n2["drive_all_2021"] == 1 and n2["drive_all_2025"] == 1
    s0 = seg.set_index("segment_id").loc[0]
    assert s0["bike"] == 1 and s0["cyc_injured"] == 1 and s0["fatal"] == 1 and s0["mot_killed"] == 1
    assert s0["drive_injury"] == 1 and s0["drive_fatal"] == 1
    assert pd.isna(seg.set_index("segment_id").loc[3, "drive_all"])  # limited-access -> NA
    assert seg.set_index("segment_id").loc[1, "drive_all"] == 0
    # every node/segment crash counted once
    assert node["drive_all"].sum() + seg["drive_all"].sum() == 4
    h = aggregate.hourly(snapped)
    drive = h[h["mode"] == "drive_all"]
    assert drive["count"].sum() == 3  # the 00:00 crash is excluded
    assert set(drive["element_type"]) == {"intersection", "segment"}
