"""Pre-Phase-2 diagnostics (read-only: nothing here changes the cleaned data).

1. Stacked coordinates: which exact lat/lon points hold many crashes, and are
   any of them placeholder geocodes?
2. Missing coordinates: how do crashes dropped for missing/zero coordinates
   differ from the kept ones?
3. Hour 0: is 00:00 a placeholder time?
"""

from __future__ import annotations

import re

import geopandas as gpd
import numpy as np
import pandas as pd

from . import clean, config

# --------------------------------------------------------------------------- #
# Street names
# --------------------------------------------------------------------------- #
_ABBREV = {
    "ST": "STREET", "STR": "STREET", "AVE": "AVENUE", "AV": "AVENUE", "AVENU": "AVENUE",
    "BLVD": "BOULEVARD", "BL": "BOULEVARD", "RD": "ROAD", "DR": "DRIVE", "PL": "PLACE",
    "PKWY": "PARKWAY", "PKY": "PARKWAY", "PRKWY": "PARKWAY", "EXPY": "EXPRESSWAY",
    "EXPWY": "EXPRESSWAY", "EXWY": "EXPRESSWAY", "EXPRESSWY": "EXPRESSWAY", "EXP": "EXPRESSWAY",
    "HWY": "HIGHWAY", "HGWY": "HIGHWAY", "BRDG": "BRIDGE", "BRG": "BRIDGE", "BR": "BRIDGE", "TUNL": "TUNNEL",
    "TPKE": "TURNPIKE", "LN": "LANE", "CT": "COURT", "TER": "TERRACE", "SQ": "SQUARE",
}
_DIRECTIONS = {"E": "EAST", "W": "WEST", "N": "NORTH", "S": "SOUTH"}


def normalize_street(name) -> str | None:
    """Uppercase, strip punctuation, expand common abbreviations and ordinals.

    "E 125 ST" and "EAST 125TH STREET" both become "EAST 125 STREET".
    """
    if name is None or (isinstance(name, float) and np.isnan(name)) or name is pd.NA:
        return None
    s = re.sub(r"[^A-Z0-9 ]+", " ", str(name).upper())
    s = re.sub(r"\b(\d+)(ST|ND|RD|TH)\b", r"\1", s)
    tokens = s.split()
    if not tokens:
        return None
    out = []
    for i, tok in enumerate(tokens):
        if i == 0 and tok in _DIRECTIONS and len(tokens) > 1:
            out.append(_DIRECTIONS[tok])
        else:
            out.append(_ABBREV.get(tok, tok))
    return " ".join(out)


BRIDGE_TUNNEL = re.compile(r"\b(BRIDGE|TUNNEL|VERRAZ+ANO|BATTERY UNDERPASS)\b")
# Limited-access roads in NYC by name. "PARKWAY" alone is NOT enough: Eastern,
# Ocean and Pelham Parkways are surface boulevards.
LIMITED_ACCESS = re.compile(
    r"EXPRESSWAY|\bHIGHWAY\b|THRUWAY|TURNPIKE|\bFDR\b|F D R|HARLEM RIVER DRIVE|HENRY HUDSON"
    r"|BELT PARKWAY|SHORE PARKWAY|CROSS ISLAND|GRAND CENTRAL|JACKIE ROBINSON|INTERBORO"
    r"|HUTCHINSON RIVER|BRONX RIVER PARKWAY|MOSHOLU PARKWAY|CLEARVIEW|LAURELTON PARKWAY"
    r"|KOREAN WAR|\bBQE\b|\bLIE\b|\bI ?\d{2,3}\b|MAJOR DEEGAN|CROSS BRONX|SHERIDAN"
    r"|GOWANUS|RICHMOND PARKWAY|VAN WYCK|NASSAU EXPRESSWAY|WEST SHORE"
)
PARKWAY = re.compile(r"\bPARKWAY\b")

ROAD_CLASSES = ["bridge_tunnel", "limited_access", "parkway_surface", "other", "missing"]


def classify_road_name(name) -> str:
    """Name-based road class: bridge_tunnel > limited_access > parkway_surface > other.

    Ramps of a highway count as that highway. Returns "missing" for empty names.
    """
    norm = normalize_street(name)
    if norm is None:
        return "missing"
    if BRIDGE_TUNNEL.search(norm):
        return "bridge_tunnel"
    if LIMITED_ACCESS.search(norm):
        return "limited_access"
    if PARKWAY.search(norm):
        return "parkway_surface"
    return "other"


# --------------------------------------------------------------------------- #
# 1. Stacked coordinates
# --------------------------------------------------------------------------- #
STACK_BINS = [(1, 1, "1"), (2, 9, "2-9"), (10, 49, "10-49"), (50, np.inf, "50+")]


def location_key(df: pd.DataFrame) -> pd.Series:
    return df["latitude"].round(6).map("{:.6f}".format) + "," + df["longitude"].round(6).map("{:.6f}".format)


def stack_size_distribution(gdf: pd.DataFrame) -> pd.DataFrame:
    sizes = location_key(gdf).value_counts()
    rows = []
    for lo, hi, label in STACK_BINS:
        s = sizes[(sizes >= lo) & (sizes <= hi)]
        rows.append({"stack_size": label, "locations": int(len(s)), "crashes": int(s.sum())})
    out = pd.DataFrame(rows)
    out["pct_locations"] = (100 * out["locations"] / out["locations"].sum()).round(2)
    out["pct_crashes"] = (100 * out["crashes"] / out["crashes"].sum()).round(2)
    return out


def stack_share_by_year(gdf: pd.DataFrame) -> pd.DataFrame:
    """Share of each year's crashes at points stacked (over all years) by size bin."""
    key = location_key(gdf)
    size = key.map(key.value_counts())
    label = pd.cut(size, [0, 1, 9, 49, np.inf], labels=[b[2] for b in STACK_BINS])
    tab = pd.crosstab(gdf["year"], label, normalize="index").mul(100).round(2)
    tab.columns = [f"pct_in_{c}" for c in tab.columns]
    # Same thing, but stacks counted within each year only.
    within = gdf.assign(key=key).groupby("year")["key"].transform(lambda s: s.map(s.value_counts()))
    tab["pct_in_10plus_within_year"] = (within >= 10).groupby(gdf["year"]).mean().mul(100).round(2)
    return tab.reset_index()


def _name_long(df: pd.DataFrame) -> pd.DataFrame:
    """Long table (key, name) of normalized on/cross street names and off-street addresses."""
    parts = []
    for col in ["on_street_name", "cross_street_name", "off_street_name"]:
        parts.append(pd.DataFrame({"key": df["key"], "name": df[col].map(normalize_street)}))
    return pd.concat(parts, ignore_index=True).dropna(subset=["name"])


def _top_k(s: pd.Series, k: int = 3) -> str:
    vc = s.map(normalize_street).fillna("(blank)").value_counts()
    return "; ".join(f"{name} ({n})" for name, n in vc.head(k).items())


def _centroid_points(polys: gpd.GeoDataFrame, label_col: str) -> gpd.GeoDataFrame:
    p = polys.to_crs(config.CRS_ANALYSIS)
    return gpd.GeoDataFrame({label_col: p[label_col].values}, geometry=p.geometry.centroid.values, crs=p.crs)


def location_summary(
    gdf: gpd.GeoDataFrame,
    boroughs: gpd.GeoDataFrame,
    precincts: gpd.GeoDataFrame,
    min_size: int = 10,
) -> pd.DataFrame:
    """One row per stacked location (>= ``min_size`` crashes) with placeholder checks.

    Columns include street-name diversity, land/bridge/highway context and the
    distance to the nearest borough and precinct centroid.
    """
    df = gdf.assign(key=location_key(gdf))
    sizes = df["key"].value_counts()
    keep = sizes[sizes >= min_size].index
    sub = df[df["key"].isin(keep)].copy()
    sub["address_only"] = sub["on_street_name"].isna() & sub["cross_street_name"].isna() & sub["off_street_name"].notna()

    # Street-name diversity (on, cross and off-street address text)
    names = _name_long(sub)
    name_counts = names.groupby(["key", "name"]).size().rename("n").reset_index()
    name_counts = name_counts.sort_values(["key", "n"], ascending=[True, False])
    diversity = name_counts.groupby("key").agg(
        distinct_names=("name", "size"),
        name_mentions=("n", "sum"),
        top2_mentions=("n", lambda s: s.head(2).sum()),
        dominant_name=("name", "first"),
    )
    diversity["top2_name_share"] = (diversity["top2_mentions"] / diversity["name_mentions"]).round(3)

    g = sub.groupby("key")
    loc = pd.DataFrame(
        {
            "crashes": g.size(),
            "latitude": g["latitude"].first(),
            "longitude": g["longitude"].first(),
            "pct_no_cross_street": g["cross_street_name"].apply(lambda s: round(100 * s.isna().mean(), 1)),
            "pct_address_only": g["address_only"].apply(lambda s: round(100 * s.mean(), 1)),
            "borough": g["borough"].agg(lambda s: s.mode().iat[0] if s.notna().any() else None),
            "pct_borough_missing": g["borough"].apply(lambda s: round(100 * s.isna().mean(), 1)),
            "years": g["year"].agg(lambda s: ",".join(f"{y % 100:02d}:{n}" for y, n in s.value_counts().sort_index().items())),
            "pct_injury_or_fatal": g["severity"].apply(lambda s: round(100 * (s != "pdo").mean(), 1)),
        }
    ).join(diversity)
    loc["distinct_names"] = loc["distinct_names"].fillna(0).astype(int)

    # Geography
    pts = gpd.GeoDataFrame(
        loc, geometry=gpd.points_from_xy(loc["longitude"], loc["latitude"]), crs=config.CRS_LATLON
    ).to_crs(config.CRS_ANALYSIS)
    land = boroughs.to_crs(config.CRS_ANALYSIS).union_all()
    pts["on_land"] = pts.geometry.within(land)
    pts["dist_to_land_m"] = pts.geometry.distance(land).round(0)
    bc = _centroid_points(boroughs, "boroname")
    pc = _centroid_points(precincts, "precinct")
    pts = gpd.sjoin_nearest(pts, bc, how="left", distance_col="dist_borough_centroid_m").drop(columns="index_right")
    pts = gpd.sjoin_nearest(pts, pc, how="left", distance_col="dist_precinct_centroid_m").drop(columns="index_right")
    pts = pts[~pts.index.duplicated()]
    for c in ["dist_borough_centroid_m", "dist_precinct_centroid_m"]:
        pts[c] = pts[c].round(0)

    # Context class. Street names come from on/cross street only (not addresses).
    street = pd.concat(
        [sub[["key", "on_street_name"]].rename(columns={"on_street_name": "n"}),
         sub[["key", "cross_street_name"]].rename(columns={"cross_street_name": "n"})]
    ).dropna()
    street["cls"] = street["n"].map(classify_road_name)
    street_top = (
        street.assign(norm=street["n"].map(normalize_street))
        .groupby(["key", "norm", "cls"]).size().rename("c").reset_index()
        .sort_values(["key", "c"], ascending=[True, False])
    )
    top1 = street_top.groupby("key").head(1).set_index("key")["cls"].reindex(pts.index)
    top2_has_hwy = street_top.groupby("key").head(2).groupby("key")["cls"].apply(
        lambda c: (c == "limited_access").any()).reindex(pts.index).fillna(False).astype(bool)
    bridge_share = street.groupby("key")["cls"].apply(lambda c: (c == "bridge_tunnel").mean()).reindex(pts.index).fillna(0)
    pts["dominant_street_class"] = top1.fillna("missing")
    is_bridge = (bridge_share >= 0.5) | (top1 == "bridge_tunnel")
    hwy = top1 == "limited_access"
    pts["location_type"] = np.select(
        [
            pts["pct_address_only"] >= 50,
            is_bridge | (~pts["on_land"] & hwy),
            ~pts["on_land"],
            hwy & (pts["pct_no_cross_street"] >= 80),
            top2_has_hwy,
        ],
        ["address point (off-street)", "bridge / over water", "off land (water)", "highway mainline", "highway interchange"],
        default="surface intersection / street",
    )

    # Placeholder / approximate-location flags
    near_centroid = (pts["dist_borough_centroid_m"] < 300) | (pts["dist_precinct_centroid_m"] < 100)
    pts["near_any_centroid"] = near_centroid
    pts["flag_many_unrelated_names"] = (pts["distinct_names"] >= 6) & (pts["top2_name_share"] < 0.6)
    pts["flag_no_location_text"] = pts["distinct_names"] == 0
    pts["flag_centroid_with_mixed_names"] = near_centroid & ((pts["distinct_names"] >= 4) | (pts["distinct_names"] == 0))
    pts["flag_highway_reference_point"] = pts["location_type"].isin(["highway mainline", "bridge / over water"]) & (
        pts["pct_no_cross_street"] >= 80
    )
    pts["flag_address_stack"] = pts["location_type"] == "address point (off-street)"
    pts["placeholder_suspect"] = (
        pts["flag_many_unrelated_names"] | pts["flag_no_location_text"] | pts["flag_centroid_with_mixed_names"]
    )
    return pd.DataFrame(pts.drop(columns="geometry")).sort_values("crashes", ascending=False)


def top_stacks(gdf: gpd.GeoDataFrame, loc: pd.DataFrame, n: int = 30) -> pd.DataFrame:
    """Top-``n`` locations with the top-3 on/cross street names."""
    top = loc.head(n).copy()
    df = gdf.assign(key=location_key(gdf))
    sub = df[df["key"].isin(top.index)]
    g = sub.groupby("key")
    top["top_on_street"] = g["on_street_name"].apply(_top_k)
    top["top_cross_street"] = g["cross_street_name"].apply(_top_k)
    top["top_address"] = g["off_street_name"].apply(lambda s: _top_k(s.dropna(), 1) if s.notna().any() else "")
    top.insert(0, "rank", range(1, len(top) + 1))
    return top.rename_axis("lat_lon").reset_index()


# --------------------------------------------------------------------------- #
# 2. Missing coordinates
# --------------------------------------------------------------------------- #
def build_audit_table(raw: pd.DataFrame) -> pd.DataFrame:
    """Every deduplicated crash (kept *and* dropped) with derived fields.

    Reuses the Phase 1 cleaning functions; adds ``coord_status`` ("kept",
    "missing_coordinates", "zero_coordinates", "outside_nyc_bbox"),
    ``dropped`` (bool) and ``on_street_class``.
    """
    df = clean.dedupe(raw)
    df = clean.parse_datetimes(df)
    df = clean.cast_counts(df)
    df = clean.derive_severity(df)
    df, _ = clean.derive_bike_involved(df, verbose=False)
    df["coord_status"] = clean.coordinate_problem(df).fillna("kept")
    df["dropped"] = df["coord_status"] != "kept"
    df["on_street_class"] = df["on_street_name"].map(classify_road_name)
    df["has_on"] = df["on_street_name"].map(normalize_street).notna()
    df["has_cross"] = df["cross_street_name"].map(normalize_street).notna()
    df["has_off"] = df["off_street_name"].map(normalize_street).notna()
    df["borough_filled"] = df["borough"].fillna("(missing)")
    return df


def compare_dropped_kept(audit: pd.DataFrame, col: str, order: list | None = None) -> pd.DataFrame:
    """Kept vs dropped counts for one categorical column, with drop rate and mix."""
    tab = pd.crosstab(audit[col], audit["coord_status"])
    for c in ["kept", "missing_coordinates", "zero_coordinates"]:
        if c not in tab:
            tab[c] = 0
    out = pd.DataFrame(
        {
            "kept": tab["kept"],
            "dropped_missing": tab["missing_coordinates"],
            "dropped_zero": tab["zero_coordinates"],
        }
    )
    out["dropped"] = out["dropped_missing"] + out["dropped_zero"]
    out["drop_rate_pct"] = (100 * out["dropped"] / (out["kept"] + out["dropped"])).round(2)
    out["pct_of_kept"] = (100 * out["kept"] / out["kept"].sum()).round(2)
    out["pct_of_dropped"] = (100 * out["dropped"] / out["dropped"].sum()).round(2)
    if order is not None:
        out = out.reindex([o for o in order if o in out.index])
    return out.rename_axis(col).reset_index()


def compare_flags(audit: pd.DataFrame, flags: list[str]) -> pd.DataFrame:
    rows = []
    for f in flags:
        kept = audit.loc[~audit["dropped"], f]
        drop = audit.loc[audit["dropped"], f]
        rows.append(
            {
                "flag": f,
                "pct_of_kept": round(100 * kept.mean(), 2),
                "pct_of_dropped": round(100 * drop.mean(), 2),
                "drop_rate_pct_when_true": round(100 * audit.loc[audit[f], "dropped"].mean(), 2),
                "drop_rate_pct_when_false": round(100 * audit.loc[~audit[f], "dropped"].mean(), 2),
            }
        )
    return pd.DataFrame(rows)


def geocodability(audit: pd.DataFrame) -> pd.DataFrame:
    """Share of dropped crashes with enough street text to geocode later, by drop reason and year."""
    d = audit[audit["dropped"]].copy()
    d["on_and_cross"] = d["has_on"] & d["has_cross"]
    d["address_only"] = d["has_off"] & ~d["on_and_cross"]
    d["on_only"] = d["has_on"] & ~d["has_cross"] & ~d["has_off"]
    d["nothing"] = ~d["has_on"] & ~d["has_cross"] & ~d["has_off"]

    def summarize(x: pd.DataFrame) -> pd.Series:
        return pd.Series(
            {
                "dropped": len(x),
                "pct_on_and_cross": round(100 * x["on_and_cross"].mean(), 2),
                "pct_address_(off_street)_only": round(100 * x["address_only"].mean(), 2),
                "pct_on_street_only": round(100 * x["on_only"].mean(), 2),
                "pct_no_street_text": round(100 * x["nothing"].mean(), 2),
            }
        )

    parts = [summarize(d).rename("all dropped")]
    for reason, x in d.groupby("coord_status"):
        parts.append(summarize(x).rename(reason))
    for year, x in d.groupby("year"):
        parts.append(summarize(x).rename(f"year {year}"))
    out = pd.DataFrame(parts)
    out["dropped"] = out["dropped"].astype(int)
    return out.rename_axis("group").reset_index()


# --------------------------------------------------------------------------- #
# 3. Hour 0
# --------------------------------------------------------------------------- #
def _minutes(df: pd.DataFrame) -> pd.Series:
    hm = df["crash_time"].astype("string").str.extract(r"^\s*(\d{1,2}):(\d{2})").astype(float)
    return hm[0] * 60 + hm[1]


def hour_zero_table(df: pd.DataFrame) -> pd.DataFrame:
    """Per year: exactly 00:00 vs the 23:00 and 01:00 hours (and their :00 minutes)."""
    m = _minutes(df)
    flags = pd.DataFrame(
        {
            "year": df["year"].to_numpy(),
            "exactly_0000": (m == 0).to_numpy(),
            "hour_00_excl_0000": ((m > 0) & (m < 60)).to_numpy(),
            "hour_23": ((m >= 23 * 60) & (m < 24 * 60)).to_numpy(),
            "hour_01": ((m >= 60) & (m < 120)).to_numpy(),
            "exactly_2300": (m == 23 * 60).to_numpy(),
            "exactly_0100": (m == 60).to_numpy(),
        }
    )
    g = flags.groupby("year")
    out = pd.DataFrame({"crashes": g.size()})
    for c in flags.columns.drop("year"):
        out[f"pct_{c}"] = (100 * g[c].mean()).round(2)
    out["n_exactly_0000"] = g["exactly_0000"].sum()
    out["n_hour_23"] = g["hour_23"].sum()
    out["n_hour_01"] = g["hour_01"].sum()
    # Expected 00:00 count if it behaved like the neighbouring on-the-hour minutes
    expected = (g["exactly_2300"].sum() + g["exactly_0100"].sum()) / 2
    out["excess_0000_over_neighbour_minutes"] = (out["n_exactly_0000"] - expected).round(0).astype(int)
    out["pct_crashes_excess_0000"] = (100 * out["excess_0000_over_neighbour_minutes"] / out["crashes"]).round(2)
    total = flags.drop(columns="year").mean().mul(100).round(2)
    out = out.reset_index()
    out["year"] = out["year"].astype(str)
    tot = {"year": "all", "crashes": len(flags), **{f"pct_{k}": v for k, v in total.items()}}
    tot["n_exactly_0000"] = int(flags["exactly_0000"].sum())
    tot["n_hour_23"] = int(flags["hour_23"].sum())
    tot["n_hour_01"] = int(flags["hour_01"].sum())
    exp_all = (flags["exactly_2300"].sum() + flags["exactly_0100"].sum()) / 2
    tot["excess_0000_over_neighbour_minutes"] = int(round(tot["n_exactly_0000"] - exp_all))
    tot["pct_crashes_excess_0000"] = round(100 * tot["excess_0000_over_neighbour_minutes"] / len(flags), 2)
    return pd.concat([out, pd.DataFrame([tot])], ignore_index=True)


def hour_zero_profile(df: pd.DataFrame) -> pd.DataFrame:
    """Severity and record completeness of exactly-00:00 crashes vs all others."""
    m = _minutes(df)
    grp = np.where(m == 0, "exactly 00:00", np.where((m >= 23 * 60) | (m < 120), "other 23:00-01:59", "rest of day"))
    d = df.assign(grp=grp)
    g = d.groupby("grp")
    return pd.DataFrame(
        {
            "crashes": g.size(),
            "pct_injury_or_fatal": g["severity"].apply(lambda s: round(100 * (s != "pdo").mean(), 2)),
            "pct_ped_injured_or_killed": g["ped_injured_or_killed"].apply(lambda s: round(100 * s.mean(), 2)),
            "pct_cross_street_present": g["cross_street_name"].apply(lambda s: round(100 * s.notna().mean(), 2)),
            "pct_borough_present": g["borough"].apply(lambda s: round(100 * s.notna().mean(), 2)),
        }
    ).reindex(["exactly 00:00", "other 23:00-01:59", "rest of day"]).rename_axis("time_group").reset_index()


def drop_rate_by_class_and_year(audit: pd.DataFrame) -> pd.DataFrame:
    """Drop rate (%) for each on-street road class by year, plus crash counts."""
    rate = pd.crosstab(audit["on_street_class"], audit["year"], values=audit["dropped"], aggfunc="mean").mul(100).round(1)
    rate.columns = [f"drop_pct_{c}" for c in rate.columns]
    n = pd.crosstab(audit["on_street_class"], audit["year"])
    rate["crashes_all_years"] = n.sum(axis=1)
    rate["kept_all_years"] = (~audit["dropped"]).groupby(audit["on_street_class"]).sum()
    return rate.reindex([c for c in ROAD_CLASSES if c in rate.index]).rename_axis("on_street_class").reset_index()


def top_bridges(audit: pd.DataFrame, n: int = 15) -> pd.DataFrame:
    b = audit[audit["on_street_class"] == "bridge_tunnel"].copy()
    b["name"] = b["on_street_name"].map(normalize_street)
    t = b.groupby("name").agg(
        crashes=("dropped", "size"),
        dropped=("dropped", "sum"),
        kept_2021_2024=("year", lambda y: int(((y < 2025) & ~b.loc[y.index, "dropped"]).sum())),
        kept_2025=("year", lambda y: int(((y == 2025) & ~b.loc[y.index, "dropped"]).sum())),
    )
    t["drop_rate_pct"] = (100 * t["dropped"] / t["crashes"]).round(1)
    return t.sort_values("crashes", ascending=False).head(n).rename_axis("on_street_name").reset_index()


# --------------------------------------------------------------------------- #
# Run everything + Markdown report
# --------------------------------------------------------------------------- #
FLAG_LABELS = {
    "flag_many_unrelated_names": "PLACEHOLDER? many unrelated names",
    "flag_no_location_text": "PLACEHOLDER? no location text",
    "flag_centroid_with_mixed_names": "PLACEHOLDER? centroid + mixed names",
    "flag_highway_reference_point": "highway/bridge reference point",
    "flag_address_stack": "address stack (off-street)",
}
FLAG_COLS = list(FLAG_LABELS)
ROAD_USER_FLAGS = [
    "ped_injured_or_killed",
    "cyclist_injured_or_killed",
    "motorist_injured_or_killed",
    "other_injured_or_killed",
    "bike_vehicle_involved",
]


def _flag_text(row) -> str:
    return "; ".join(lbl for col, lbl in FLAG_LABELS.items() if bool(row[col]))


def run_diagnostics(
    gdf: gpd.GeoDataFrame,
    raw: pd.DataFrame,
    boroughs: gpd.GeoDataFrame,
    precincts: gpd.GeoDataFrame,
    top_n: int = 30,
) -> dict:
    """Compute every diagnostic table. Read-only with respect to ``gdf``/``raw``."""
    loc = location_summary(gdf, boroughs, precincts, min_size=10)
    top = top_stacks(gdf, loc, top_n)
    top["flags"] = top.apply(_flag_text, axis=1)
    audit = build_audit_table(raw)
    kept = gdf
    type_summary = (
        loc.groupby("location_type")
        .agg(locations=("crashes", "size"), crashes=("crashes", "sum"))
        .sort_values("crashes", ascending=False)
        .reset_index()
    )
    type_summary["pct_of_stacked_crashes"] = (100 * type_summary["crashes"] / type_summary["crashes"].sum()).round(2)
    flag_summary = pd.DataFrame(
        [
            {"flag": lbl, "locations": int(loc[col].sum()), "crashes": int(loc.loc[loc[col], "crashes"].sum())}
            for col, lbl in {**FLAG_LABELS, "near_any_centroid": "near a borough (<300 m) or precinct (<100 m) centroid"}.items()
        ]
    )
    suspects = loc[loc["placeholder_suspect"]].copy()
    centroid = loc[loc["near_any_centroid"]].copy()
    addr = loc[loc["flag_address_stack"]].copy()
    df = gdf.assign(key=location_key(gdf))
    addr_names = (
        df[df["key"].isin(addr.index)].groupby("key")["off_street_name"].agg(lambda s: _top_k(s.dropna(), 1))
    )
    addr["top_address"] = addr_names.reindex(addr.index)
    address_only = kept["on_street_name"].isna() & kept["cross_street_name"].isna() & kept["off_street_name"].notna()

    return {
        "n_kept": len(kept),
        "n_dropped": int(audit["dropped"].sum()),
        "stack_dist": stack_size_distribution(kept),
        "stack_by_year": stack_share_by_year(kept),
        "locations": loc,
        "type_summary": type_summary,
        "flag_summary": flag_summary,
        "top": top,
        "suspects": suspects,
        "centroid": centroid,
        "address_stacks": addr,
        "address_only_pct": round(100 * address_only.mean(), 2),
        "address_only_severity": kept.loc[address_only, "severity"].value_counts(normalize=True).mul(100).round(2),
        "audit": audit,
        "cmp_year": compare_dropped_kept(audit, "year"),
        "cmp_borough": compare_dropped_kept(
            audit, "borough_filled", ["BRONX", "BROOKLYN", "MANHATTAN", "QUEENS", "STATEN ISLAND", "(missing)"]
        ),
        "cmp_severity": compare_dropped_kept(audit, "severity", ["pdo", "injury", "fatal"]),
        "cmp_flags": compare_flags(audit, ROAD_USER_FLAGS),
        "cmp_road": compare_dropped_kept(audit, "on_street_class", ROAD_CLASSES),
        "road_by_year": drop_rate_by_class_and_year(audit),
        "bridges": top_bridges(audit),
        "geocodable": geocodability(audit),
        "hour0": hour_zero_table(kept),
        "hour0_profile": hour_zero_profile(kept),
        "hour0_dropped": hour_zero_table(audit[audit["dropped"]]).tail(1),
    }


def diagnostics_markdown(res: dict) -> str:
    from datetime import datetime, timezone

    from .report import _md

    top = res["top"].copy()
    top["borough"] = top["borough"].fillna("") + top["pct_borough_missing"].map(lambda p: f" ({p:.0f}% blank)" if p else "")
    top_md = top[
        ["rank", "lat_lon", "crashes", "top_on_street", "top_cross_street", "top_address", "borough",
         "location_type", "on_land", "years", "flags"]
    ]
    sus = res["suspects"].reset_index()[
        ["key", "crashes", "dominant_name", "distinct_names", "top2_name_share", "location_type", "years"]
    ].rename(columns={"key": "lat_lon"})
    cen = res["centroid"]
    addr = res["address_stacks"].assign(borough=lambda d: d["borough"].fillna("(blank)")).reset_index().head(12)[["key", "crashes", "top_address", "borough", "pct_injury_or_fatal", "years"]].rename(columns={"key": "lat_lon"})

    a = res["audit"]
    dist = res["stack_dist"].set_index("stack_size")
    rby = res["road_by_year"].set_index("on_street_class")
    h = res["hour0"].set_index("year")
    h_all = h.loc["all"]
    geo = res["geocodable"].set_index("group")
    br_kept = int(rby.loc["bridge_tunnel", "kept_all_years"])
    br_all = int(rby.loc["bridge_tunnel", "crashes_all_years"])
    br_2025 = int(((a["on_street_class"] == "bridge_tunnel") & ~a["dropped"] & (a["year"] == 2025)).sum())
    on_only = a[a["dropped"] & a["has_on"] & ~a["has_cross"] & ~a["has_off"]]
    on_only_hwy_pct = 100 * on_only["on_street_class"].isin(["bridge_tunnel", "limited_access"]).mean()
    early = [f"drop_pct_{y}" for y in (2021, 2022, 2023)]

    def rng(cls: str) -> str:
        v = rby.loc[cls, early].astype(float)
        return f"{v.min():.0f}–{v.max():.0f}%"

    sus_desc = "; ".join(
        f"{r.dominant_name} at {k} ({r.crashes} crashes, {r.distinct_names} names, years {r.years})"
        for k, r in res["suspects"].iterrows()
    ) or "none"
    h0_without = float(h_all["pct_exactly_0000"]) + float(h_all["pct_hour_00_excl_0000"]) - float(h_all["pct_crashes_excess_0000"])
    la = rby.loc["limited_access"]
    oth = rby.loc["other"]
    n_flagged_ph = len(res["suspects"])
    ph_crashes = int(res["suspects"]["crashes"].sum())
    hwy_ref = res["flag_summary"].set_index("flag").loc["highway/bridge reference point"]
    addr_tot = res["flag_summary"].set_index("flag").loc["address stack (off-street)"]
    by_year = res["stack_by_year"].set_index("year")
    sev_addr = res["address_only_severity"]

    parts = [
        "# Pre-Phase-2 diagnostics",
        "",
        f"Generated {datetime.now(timezone.utc).isoformat(timespec='seconds')} by `crashcommute.diagnostics` "
        "(see `notebooks/01b_diagnostics.ipynb`). Inputs: `data/processed/crashes_2021_2025.parquet` "
        f"({res['n_kept']:,} kept crashes) and the {res['n_dropped']:,} raw rows dropped for missing or zero "
        "coordinates. The cleaned data was **not** changed.",
        "",
        "## 1. Stacked coordinates",
        "",
        "A *location* is an exact latitude/longitude pair (6 decimals). Street names are normalized "
        "(\"E 125 ST\" and \"EAST 125 STREET\" become the same name) before counting.",
        "",
        "### Stack-size distribution (all kept crashes)",
        "",
        _md(res["stack_dist"]),
        "",
        "Share of each year's crashes by stack size (stacks counted over all five years), plus the share in "
        "stacks of 10 or more counted *within* the year:",
        "",
        _md(res["stack_by_year"]),
        "",
        "Stacking across years collapses in 2025, while stacking within 2025 stays normal. **The 2025 geocoder "
        "puts the same intersection at a slightly different coordinate than 2021–2024 did** (most of the top "
        "intersection stacks below have no 2025 crashes). This is harmless once crashes are snapped to segments, "
        "but exact-coordinate grouping shouldn't be used across that boundary.",
        "",
        "### What the stacked locations (10 or more crashes) are",
        "",
        "Location type comes from the most-mentioned street name. *Highway mainline* means a limited-access road "
        "with a cross street on fewer than 20% of crashes. *Highway interchange* means a limited-access road among "
        "the top two names, with cross streets. *Bridge / over water* means a bridge or tunnel name, or a "
        "highway point outside the shoreline polygons. *Address point* means at least 50% of crashes carry only an "
        "`off_street_name` address. On land = inside the shoreline-clipped borough polygons (`gthc-hcne`).",
        "",
        _md(res["type_summary"]),
        "",
        "Flags (a location can have several). A *placeholder* flag needs either 6 or more distinct street names with "
        "the top two under 60% of mentions, no location text at all, or proximity to a borough/precinct centroid "
        "together with mixed or missing names:",
        "",
        _md(res["flag_summary"]),
        "",
        f"### Top {len(top)} stacked coordinates",
        "",
        "`years` lists crashes per year (`21:44` means 44 crashes in 2021). Street-name counts are per crash.",
        "",
        _md(top_md),
        "",
        "### Placeholder suspects (all locations with 10 or more crashes)",
        "",
        _md(sus) if len(sus) else "None.",
        "",
        f"{len(cen)} stacked locations lie near a borough centroid (<300 m) or a precinct centroid (<100 m) "
        f"({int(cen['crashes'].sum()):,} crashes). Every one of them has 1 to 3 consistent street names (median "
        f"top-two name share {cen['top2_name_share'].median():.2f}), so they are real intersections that happen to be "
        "near a centroid, not centroid placeholders.",
        "",
        "### Largest address stacks (off-street points)",
        "",
        f"{res['address_only_pct']}% of all kept crashes are located only by a building address (`off_street_name`, no "
        "on/cross street). Their severity mix: "
        + ", ".join(f"{k} {v}%" for k, v in sev_addr.items())
        + f". Overall it is {int(round(100 * (a.loc[~a['dropped'], 'severity'] == 'pdo').mean()))}% pdo. "
        "The biggest address stacks are large retail, parking and venue sites, so many of these crashes likely "
        "happened in parking lots or driveways, not on the street:",
        "",
        _md(addr),
        "",
        "## 2. Missing coordinates (dropped vs kept)",
        "",
        "`dropped` = missing coordinates + zero coordinates (no rows fell outside the bbox). "
        "`drop_rate_pct` = dropped ÷ (kept + dropped) within the row.",
        "",
        "### By year",
        "",
        _md(res["cmp_year"]),
        "",
        "### By borough (where filled)",
        "",
        _md(res["cmp_borough"]),
        "",
        "### By severity",
        "",
        _md(res["cmp_severity"]),
        "",
        "### By road-user flag",
        "",
        _md(res["cmp_flags"]),
        "",
        "### By road class of `on_street_name`",
        "",
        "Name-based: *bridge_tunnel* (bridge/tunnel names), *limited_access* (expressways, highways, FDR, Belt/Cross "
        "Island/Grand Central/Henry Hudson/Bronx River/Hutchinson parkways and similar), *parkway_surface* (other "
        "parkways such as Eastern or Ocean Parkway), *other* (any other street), *missing*.",
        "",
        _md(res["cmp_road"]),
        "",
        "Drop rate (%) by road class and year:",
        "",
        _md(res["road_by_year"]),
        "",
        "Largest bridge and tunnel names:",
        "",
        _md(res["bridges"]),
        "",
        "### Could the dropped crashes be geocoded later?",
        "",
        "*on_and_cross*: both `on_street_name` and `cross_street_name` filled (intersection geocodable). "
        "*address only*: an `off_street_name` address but not both street names. *on_street_only*: a single street "
        "name, which for highways and bridges places the crash on a road but not at a point along it.",
        "",
        _md(res["geocodable"]),
        "",
        "## 3. Hour 0",
        "",
        "Kept crashes. `hour_00_excl_0000` is 00:01–00:59. The excess is the 00:00 count minus the average of the "
        "exactly-23:00 and exactly-01:00 counts (other on-the-hour minutes, which also attract rounding).",
        "",
        _md(res["hour0"]),
        "",
        "Profile of exactly-00:00 crashes vs the rest of the night and the day:",
        "",
        _md(res["hour0_profile"]),
        "",
        f"Among dropped crashes, exactly 00:00 is {float(res['hour0_dropped']['pct_exactly_0000'].iat[0]):.2f}%, "
        "about the same as for kept crashes.",
        "",
        "## Summary and recommendations",
        "",
        "**1. Are any stacked points placeholders?** Almost none. "
        f"Only {n_flagged_ph} location(s) with 10 or more crashes meet a placeholder test ({ph_crashes} crashes): "
        f"{sus_desc}. These are complex sites with many ramps and approaches (an RFK/Triborough Bridge approach and "
        "Queens Plaza), not citywide or precinct defaults. No stack sits on a borough or precinct centroid with "
        "mixed names. "
        "The big stacks are real: busy intersections, and **highway/bridge reference points** "
        f"({int(hwy_ref['locations']):,} locations, {int(hwy_ref['crashes']):,} crashes). For a reference point the "
        "geocoder puts every crash on that stretch of expressway, often with no cross street, at one point, so "
        "the position *along* the highway is approximate.",
        "",
        "- *Recommendation:* drop nothing. Optionally flag the 2 suspect sites. In Phase 2, snap reference-point "
        "crashes to the highway they name (on-street name to OSM `ref`/`name`), not to the nearest segment, which "
        "may be a service road or an overpass street. Spread or aggregate them along that highway at corridor level, "
        "rather than piling them on one segment. Also flag the **address stacks** "
        f"({int(addr_tot['locations'])} locations; {res['address_only_pct']}% of all crashes are address-only). "
        "Use a maximum snap distance, such as 25–30 m, so crashes in parking lots and depots aren't credited to "
        "the nearest street, and report how many fail to snap.",
        "",
        "**2. Is missingness concentrated?** Yes, and in a way that biases route comparisons. In 2021–2023, "
        f"coordinates are missing for {rng('bridge_tunnel')} of bridge/tunnel crashes, {rng('limited_access')} of "
        f"limited-access crashes, {rng('parkway_surface')} on surface parkways, and {rng('other')} on other streets. Only "
        f"{br_kept:,} of {br_all:,} bridge crashes survive cleaning, and {br_2025:,} of those survivors are from 2025, "
        "when the geocoder improved and bridge/highway drop rates fell to "
        f"{rby.loc['bridge_tunnel', 'drop_pct_2025']:.0f}% and {la['drop_pct_2025']:.0f}%. Pooled over 2021–2025, "
        "**bridges, tunnels and expressways will look several times safer than they are**. That mostly affects "
        "*driving* routes (and cycling routes over the East River bridges). Missingness is otherwise even: "
        "about 3–4% in every borough where borough is filled, and similar across severity. "
        "Pedestrian and cyclist crashes are dropped *less* often than motorist ones because they rarely happen on "
        "highways. Blank `borough` mostly marks highway crashes, which is why its drop rate is high.",
        "",
        f"- *Recommendation:* (a) Recover bridge/tunnel crashes by name: {geo.loc['all dropped', 'pct_on_street_only']:.0f}% "
        f"of dropped crashes have only an on-street name, and {on_only_hwy_pct:.0f}% of those are bridge, tunnel or "
        "limited-access names, so a name → OSM-way lookup can place them at corridor level. (b) For segments on bridges and limited-access "
        "roads, estimate rates from years with good coverage (2025, maybe late 2024) and annualize, or show them "
        "with an explicit 'undercounted' note in the app. (c) Don't compare crash counts across years for these "
        f"road classes. (d) The {geo.loc['all dropped', 'pct_on_and_cross']:.0f}% of dropped crashes with both an on "
        "and a cross street could be geocoded with NYC GeoSearch in Phase 5. That is a cheap improvement but not "
        "needed for Phase 2.",
        "",
        f"**3. Hour 0.** Exactly 00:00 holds {h_all['pct_exactly_0000']:.2f}% of crashes, against "
        f"{h_all['pct_exactly_2300']:.2f}% at exactly 23:00 and {h_all['pct_exactly_0100']:.2f}% at exactly 01:00. "
        f"That is an excess of about {int(h_all['excess_0000_over_neighbour_minutes']):,} crashes "
        f"({h_all['pct_crashes_excess_0000']:.2f}% of all; rising to {h.loc['2025', 'pct_crashes_excess_0000']:.2f}% in 2025). "
        f"Without that excess, hour 0 would hold about {h0_without:.2f}% of crashes, between hour 23 "
        f"({h_all['pct_hour_23']:.2f}%) and hour 1 ({h_all['pct_hour_01']:.2f}%), as expected. Instead it holds "
        f"{float(h_all['pct_exactly_0000']) + float(h_all['pct_hour_00_excl_0000']):.2f}%. The 00:00 crashes look "
        "like other night crashes in severity and record completeness, so they are a mix of genuine midnight "
        "crashes and records with an unknown time.",
        "",
        "- *Recommendation:* keep these crashes for all location-based counts. For 'worst hours', treat "
        "exactly-00:00 as unknown time and exclude it. This drops about 1.8% of crashes from the hour-of-day chart "
        "and removes the false midnight peak. Say so in the app's method note.",
        "",
    ]
    return "\n".join(parts)


def write_diagnostics(res: dict, reports_dir=config.REPORTS_DIR):
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / "diagnostics.md"
    path.write_text(diagnostics_markdown(res))
    return path
