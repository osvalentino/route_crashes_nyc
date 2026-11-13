"""Named-corridor crash densities, including incidents rejected for coordinates.

Offline: ``python -m crashcommute.phase2b`` after Phase 2a. The primary length
unit is mapped road-edge km, NOT route/centreline km or traffic exposure.
"""
from __future__ import annotations

import hashlib
import json
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely import union_all
from shapely.geometry import LineString

from . import clean, config, modes, network, snap

YEARS = tuple(range(2021, 2026))
MODES = tuple(modes.MODES)
# OSM explicitly gives Laurelton Parkway as an alt_name of the Belt mainline.
ALIASES = {"LAURELTON PKWY": "BELT PKWY"}
HELD = {"INTERSTATE (UNNAMED)": "ambiguous_interstate",
        "SHERIDAN EXPY": "surface_replacement_name_incomplete"}
PEOPLE = modes.PERSON_COLS


def ascii_name(value):
    # Preserve a separator before ASCII transliteration: dropping an en dash
    # would turn Queens–Midtown into QueensMidtown and break word boundaries.
    text = "".join("-" if unicodedata.category(c) == "Pd" else c for c in str(value))
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def canonical(value):
    return ALIASES.get(value, value)


def combine_crashes(with_coords, without_coords, years=YEARS):
    frames = []
    for frame, usable, source in [(with_coords, True, snap.LA_PATH.name),
                                  (without_coords, False, snap.LA_NOCOORDS_PATH.name)]:
        frame = pd.DataFrame(frame.drop(columns="geometry", errors="ignore")).copy()
        frame["has_usable_coords"] = usable
        frame["source_file"] = source
        frame["coord_status"] = "kept" if usable else frame["coord_status"]
        frames.append(frame)
    out = pd.concat(frames, ignore_index=True)
    required = ["collision_id", "la_corridor", "year", "crash_date", *MODES, *PEOPLE]
    if out[required].isna().any().any():
        raise ValueError("Missing collision IDs, corridor labels, dates, mode flags or people counts")
    if not out.collision_id.is_unique:
        raise ValueError("Collision IDs must be unique within and across the two inputs")
    if not out.year.isin(years).all():
        raise ValueError("Input year outside the configured complete-calendar-year study period")
    if not pd.to_datetime(out.crash_date, errors="coerce").dt.year.eq(out.year).all():
        raise ValueError("Crash dates do not agree with the annual grouping year")
    if not out.loc[~out.has_usable_coords, "coord_status"].isin(clean.COORD_REASONS).all():
        raise ValueError("Coordinate-rejected input contains an invalid coordinate status")
    if not out.drive_all.eq(True).all() or not out[list(MODES)].isin([True, False]).all().all():
        raise ValueError("Invalid mode flags")
    if (out[PEOPLE] < 0).any().any() or (out[PEOPLE] % 1 != 0).any().any():
        raise ValueError("People counts must be nonnegative integers")
    out["source_corridor"] = out.la_corridor
    out["la_corridor"] = out.la_corridor.map(canonical)
    out["ramp_name_hint"] = out.on_street_name.fillna("").str.contains(
        r"\b(?:RAMP|EXIT|ENTRANCE|EN|ET)\b", case=False, regex=True)
    for column in ["latitude", "longitude"]:
        out[column] = pd.to_numeric(out[column], errors="coerce")
    out["year"] = out.year.astype("int16")
    return out


def complete_calendar_years(cleaning_report, years=YEARS):
    """Do not divide by years with observed crashes: zero-count years still count."""
    months = pd.DataFrame(cleaning_report["monthly"])
    expected = {(y, m) for y in years for m in range(1, 13)}
    actual = set(zip(months.year.astype(int), months.month.astype(int)))
    if not expected <= actual or months.loc[months.year.isin(years), "possibly_incomplete"].any():
        raise ValueError("Study years have missing or flagged months; review the study window before annualizing")
    return tuple(years)


def load_osm_snapshot():
    meta = network.graph_meta()
    timestamp = meta.get("osm_base_timestamp")
    elements, sources = {}, []
    for path in sorted((config.RAW_DIR / "osmnx_http_cache").glob("*.json")):
        response = json.loads(path.read_text())
        if "elements" not in response:
            continue
        if timestamp and response.get("osm3s", {}).get("timestamp_osm_base") != timestamp:
            continue
        sources.append(path)
        for element in response["elements"]:
            key = (element["type"], element["id"])
            if key in elements and elements[key] != element:
                raise ValueError("Conflicting OSM objects across cached responses")
            elements[key] = element
    if not sources:
        raise FileNotFoundError("No raw Overpass response matching the Phase 2a OSM snapshot; share its HTTP cache too")
    return list(elements.values()), sources


def way_corridors(tags):
    """Use structural names and road aliases without inheriting surface-road aliases."""
    highway = tags.get("highway", "")
    primary = ascii_name(tags.get("name", ""))
    if highway not in ("motorway", "motorway_link") and snap.is_surface_override(primary):
        return set()
    names = [ascii_name(tags[k]) for k in ["name", "alt_name", "official_name", "old_name"] if tags.get(k)]
    for key, structure in [("bridge:name", "bridge"), ("tunnel:name", "tunnel")]:
        if tags.get(structure, "no") not in ("no", "false", "0") and tags.get(key):
            names.append(ascii_name(tags[key]))
    hits = [snap.classify_limited_access(name) for name in names]
    allowed = highway in ("motorway", "motorway_link", "trunk", "trunk_link")
    return {canonical(hit[0]) for hit in hits if hit and (allowed or hit[1] in ("bridge", "tunnel"))
            and hit[0] != "INTERSTATE (UNNAMED)"}


def build_way_geometry(elements, polygon):
    nodes = {e["id"]: (e["lon"], e["lat"]) for e in elements if e["type"] == "node"}
    rows = []
    for element in elements:
        if element["type"] != "way":
            continue
        tags = element.get("tags", {})
        corridors = way_corridors(tags)
        if not corridors:
            continue
        try:
            coords = [nodes[n] for n in element["nodes"]]
        except KeyError as exc:
            raise ValueError(f"Missing OSM nodes for way {element['id']}") from exc
        if len(coords) < 2:
            continue
        one = str(tags.get("oneway", "yes" if tags.get("highway") in ("motorway", "motorway_link") else "no")).lower()
        for corridor in sorted(corridors):
            rows.append({"way_id": element["id"], "la_corridor": corridor,
                         "highway": tags.get("highway"), "osm_name": tags.get("name"),
                         "oneway": one in ("yes", "true", "1", "-1", "reverse"),
                         "is_link": str(tags.get("highway", "")).endswith("_link"),
                         "geometry": LineString(coords)})
    if not rows:
        raise ValueError("No named limited-access OSM ways found")
    ways = gpd.GeoDataFrame(rows, crs=config.CRS_LATLON).to_crs(config.CRS_ANALYSIS)
    ways["source_length_m"] = ways.geometry.length
    land = polygon.to_crs(config.CRS_ANALYSIS).union_all()
    ways["geometry"] = ways.geometry.intersection(land)
    ways["length_m"] = ways.geometry.length
    ways = ways.loc[ways.length_m > 0].copy()
    if ways.duplicated(["way_id", "la_corridor"]).any() or not ways.geometry.is_valid.all():
        raise ValueError("Invalid or duplicated clipped OSM way geometry")
    # One OSM way can legitimately describe both a bridge span and its parent road.
    ways["shared_structure_way"] = ways.way_id.map(ways.groupby("way_id").la_corridor.nunique()) > 1
    return ways.reset_index(drop=True)


def corridor_lengths(ways, cohort):
    rows = []
    for corridor in sorted(set(cohort.la_corridor) | set(ways.la_corridor)):
        d = ways.loc[ways.la_corridor.eq(corridor)]
        main = d.loc[~d.is_link]
        edge_km = float(d.length_m.sum() / 1000)
        source_km = float(d.source_length_m.sum() / 1000) if 'source_length_m' in d else edge_km
        fraction = edge_km / source_km if source_km > 0 else np.nan
        proxy = float((main.length_m * np.where(main.oneway, 0.5, 1.0)).sum() / 1000)
        status = HELD.get(corridor, "mapped_named_road_edges" if edge_km > 0 else "no_mapped_geometry")
        if status == "mapped_named_road_edges" and edge_km < 0.1 and fraction < 0.1:
            status = "boundary_fragment"
        rows.append({"la_corridor": corridor, "length_status": status,
                     "road_edge_km": edge_km if edge_km > 0 else np.nan,
                     "unclipped_cached_way_km": source_km if source_km > 0 else np.nan,
                     "nyc_fraction_of_cached_ways": fraction,
                     "mainline_road_edge_km": float(main.length_m.sum() / 1000) if len(main) else np.nan,
                     "mainline_equivalent_km_proxy": proxy if proxy > 0 else np.nan,
                     "named_link_km": float(d.loc[d.is_link, "length_m"].sum() / 1000),
                     "osm_way_count": len(d), "shared_structure_way_count": int(d.shared_structure_way.sum()),
                     "length_basis": "NYC-clipped distinct OSM road ways; each direction/carriageway retained",
                     "geometry_role": "map union only; denominator sums distinct source-way lengths",
                     "geometry": union_all(d.geometry.values) if len(d) else None})
    return gpd.GeoDataFrame(rows, crs=config.CRS_ANALYSIS)


def aggregate_rates(cohort, lengths, years=YEARS):
    """Complete year/mode grid; primary density has an explicit road-edge denominator."""
    corridors = sorted(lengths.la_corridor)
    index = pd.MultiIndex.from_product([corridors, years], names=["la_corridor", "year"])
    annual_parts = []
    for mode in MODES:
        d = cohort.loc[cohort[mode]].copy()
        d["with_coords"] = d.has_usable_coords.astype("int64")
        d["without_coords"] = (~d.has_usable_coords).astype("int64")
        grouped = d.groupby(["la_corridor", "year"]).agg(
            crashes=("collision_id", "size"), with_coords=("with_coords", "sum"),
            without_coords=("without_coords", "sum"), ramp_name_hints=("ramp_name_hint", "sum"))
        grouped[PEOPLE] = d.groupby(["la_corridor", "year"])[PEOPLE].sum()
        grouped = grouped.reindex(index, fill_value=0).astype("int64").reset_index()
        grouped["mode"] = mode
        annual_parts.append(grouped)
    annual = pd.concat(annual_parts, ignore_index=True)
    numeric = ["crashes", "with_coords", "without_coords", "ramp_name_hints", *PEOPLE]
    summary = annual.groupby(["la_corridor", "mode"], as_index=False)[numeric].sum()
    observed = annual.assign(has_records=annual.crashes > 0).groupby(
        ["la_corridor", "mode"])["has_records"].sum().rename("years_with_mode_records")
    summary = summary.merge(observed, on=["la_corridor", "mode"], validate="one_to_one")
    summary["calendar_years"] = len(years)
    summary["period_start"] = min(years)
    summary["period_end"] = max(years)
    total_counts = cohort.groupby("la_corridor").size()
    summary["corridor_named_records"] = summary.la_corridor.map(total_counts).fillna(0).astype("int64")
    base = pd.DataFrame(lengths.drop(columns="geometry"))
    summary = summary.merge(base, on="la_corridor", validate="many_to_one")
    annual = annual.merge(base, on="la_corridor", validate="many_to_one")
    for table, period in [(summary, len(years)), (annual, 1)]:
        table["coordinate_coverage_pct"] = 100 * table.with_coords / table.crashes.replace(0, np.nan)
        named = table.la_corridor.map(total_counts).fillna(0) > 0
        usable = table.length_status.eq("mapped_named_road_edges") & table.road_edge_km.gt(0) & named
        table["rate_available"] = usable
        table["rate_status"] = np.where(~named, "no_named_records", table.length_status)
        table["crashes_per_road_edge_km_year"] = (table.crashes / period / table.road_edge_km).where(usable)
        table["coordinate_only_crashes_per_road_edge_km_year"] = (table.with_coords / period / table.road_edge_km).where(usable)
        table["persons_injured_per_road_edge_km_year"] = (table.persons_injured / period / table.road_edge_km).where(usable)
        table["persons_killed_per_road_edge_km_year"] = (table.persons_killed / period / table.road_edge_km).where(usable)
        table["metric_scope"] = "name-associated recorded crashes, including named ramps; not exposure or route-km risk"
    return summary, annual


def validate(cohort, lengths, summary, annual, years=YEARS):
    checks = {}
    def check(name, value):
        checks[name] = bool(value)
        if not checks[name]:
            raise ValueError(f"Phase 2b validation failed: {name}")
    check("unique combined collision IDs", cohort.collision_id.is_unique)
    check("unique corridor and rate keys", lengths.la_corridor.is_unique
          and not summary.duplicated(["la_corridor", "mode"]).any()
          and not annual.duplicated(["la_corridor", "mode", "year"]).any())
    check("complete calendar grid", len(annual) == len(lengths) * len(MODES) * len(years))
    check("valid calendar and mode keys", annual.year.isin(years).all() and annual["mode"].isin(MODES).all()
          and set(annual.la_corridor) == set(lengths.la_corridor)
          and len(summary) == len(lengths) * len(MODES))
    check("coordinate accounting", summary.crashes.eq(summary.with_coords + summary.without_coords).all())
    check("all original corridors retained", set(cohort.la_corridor) <= set(summary.la_corridor))
    check("positive finite available denominators", np.isfinite(summary.loc[summary.rate_available, "road_edge_km"]).all()
          and summary.loc[summary.rate_available, "road_edge_km"].gt(0).all())
    check("held rates are null", summary.loc[~summary.rate_available, "crashes_per_road_edge_km_year"].isna().all())
    for label, table, period in [("study", summary, len(years)), ("annual", annual, 1)]:
        usable = table.rate_available
        check(f"{label}: density formula", np.allclose(table.loc[usable, "crashes_per_road_edge_km_year"],
              table.loc[usable, "crashes"] / period / table.loc[usable, "road_edge_km"], rtol=1e-12))
    for mode in MODES:
        expected = cohort.loc[cohort[mode]]
        actual = summary.loc[summary["mode"].eq(mode)]
        check(f"{mode}: crash totals", int(actual.crashes.sum()) == len(expected))
        check(f"{mode}: people totals", actual[PEOPLE].sum().eq(expected[PEOPLE].sum()).all())
        cells = annual.loc[annual["mode"].eq(mode)].set_index(["la_corridor", "year"])
        expected_counts = expected.groupby(["la_corridor", "year"]).size().reindex(cells.index, fill_value=0)
        check(f"{mode}: annual cells", cells.crashes.eq(expected_counts).all())
        expected_people = expected.groupby(["la_corridor", "year"])[PEOPLE].sum().reindex(cells.index, fill_value=0)
        check(f"{mode}: annual people cells", cells[PEOPLE].eq(expected_people).all().all())
        coords = expected.groupby(["la_corridor", "year"]).has_usable_coords.sum().reindex(cells.index, fill_value=0)
        check(f"{mode}: coordinate-source cells", cells.with_coords.eq(coords).all()
              and cells.without_coords.eq(expected_counts - coords).all())
    keys = ["la_corridor", "mode"]
    compare = annual.groupby(keys).crashes.sum()
    check("annual totals equal study totals", compare.to_dict() == summary.set_index(keys).crashes.to_dict())
    return checks


def plot_coverage(cohort, audit):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5), facecolor="#fcfcfb")
    yearly = cohort.groupby("year").agg(with_coords=("has_usable_coords", "sum"), total=("collision_id", "size"))
    axes[0].bar(yearly.index, yearly.with_coords, color="#2a78d6", label="usable coordinates")
    axes[0].bar(yearly.index, yearly.total-yearly.with_coords, bottom=yearly.with_coords, color="#eb6834", label="recovered by name")
    axes[0].set_title("Coordinate rejection recovered by corridor name", loc="left", fontsize=10)
    axes[0].set_xticks(list(YEARS));axes[0].legend(frameon=False, fontsize=8)
    c=cohort.groupby("la_corridor").agg(total=("collision_id", "size"), kept=("has_usable_coords", "sum"))
    c=c.loc[c.total>=100].assign(missing_pct=lambda d:100*(1-d.kept/d.total)).nlargest(10,"missing_pct").sort_values("missing_pct")
    axes[1].barh(c.index, c.missing_pct, color="#eb6834")
    axes[1].set_title("Largest coordinate gaps (100+ named records)",loc="left",fontsize=10)
    axes[1].set_xlabel("% recovered without usable coordinates");axes[1].set_xlim(0,100)
    for ax in axes:
        ax.set_facecolor("#fcfcfb");ax.spines[["top","right"]].set_visible(False);ax.tick_params(labelsize=8)
    fig.tight_layout()
    path=config.REPORTS_DIR/'figures/phase2b_coverage.png';path.parent.mkdir(parents=True,exist_ok=True)
    fig.savefig(path,dpi=150);plt.close(fig)
    yearly.to_csv(audit/'coordinate_recovery_by_year.csv')


def run():
    input_manifest = json.loads((config.REPORTS_DIR/'phase2a_manifest.json').read_text())
    recorded = {item['path']:item['sha256'] for item in input_manifest['files']}
    for path in [snap.LA_PATH, snap.LA_NOCOORDS_PATH]:
        if hashlib.sha256(path.read_bytes()).hexdigest() != recorded.get(str(path.relative_to(config.ROOT))):
            raise ValueError(f"Phase 2a input checksum mismatch: {path.name}")
    with_coords = gpd.read_parquet(snap.LA_PATH)
    without_coords = pd.read_parquet(snap.LA_NOCOORDS_PATH)
    years = complete_calendar_years(json.loads((config.REPORTS_DIR/'cleaning_report.json').read_text()))
    cohort = combine_crashes(with_coords, without_coords, years)
    elements, sources = load_osm_snapshot()
    boundary_path=config.RAW_DIR/'borough_boundaries_water.geojson'
    ways=build_way_geometry(elements,gpd.read_file(boundary_path))
    lengths=corridor_lengths(ways,cohort)
    summary, annual=aggregate_rates(cohort,lengths,years)
    checks=validate(cohort,lengths,summary,annual,years)
    audit=config.REPORTS_DIR/'audit/phase2b';audit.mkdir(parents=True,exist_ok=True)
    outputs={"limited_access_rates.parquet":summary,"limited_access_yearly.parquet":annual,
             "limited_access_corridors.parquet":lengths,"limited_access_crashes.parquet":cohort}
    for name,frame in outputs.items():frame.to_parquet(config.PROCESSED_DIR/name,index=False)
    # Reopen the actual exports rather than certifying only in-memory objects.
    reread={name:(gpd.read_parquet if isinstance(frame,gpd.GeoDataFrame) else pd.read_parquet)(config.PROCESSED_DIR/name)
            for name,frame in outputs.items()}
    validate(reread['limited_access_crashes.parquet'],reread['limited_access_corridors.parquet'],
             reread['limited_access_rates.parquet'],reread['limited_access_yearly.parquet'],years)
    ways.to_parquet(config.PROCESSED_DIR/'limited_access_osm_ways.parquet',index=False)
    summary.loc[summary['mode'].eq('drive_all')].to_csv(audit/'corridor_review.csv',index=False)
    ways.drop(columns='geometry').to_csv(audit/'length_sources.csv',index=False)
    plot_coverage(cohort,audit)
    paths=[snap.LA_PATH,snap.LA_NOCOORDS_PATH,boundary_path,*sources,
           config.REPORTS_DIR/'phase2a_manifest.json',config.REPORTS_DIR/'cleaning_report.json',
           *[config.PROCESSED_DIR/name for name in outputs],config.PROCESSED_DIR/'limited_access_osm_ways.parquet']
    files=[{"path":str(p.relative_to(config.ROOT)),"bytes":p.stat().st_size,
            "sha256":hashlib.sha256(p.read_bytes()).hexdigest()} for p in paths]
    manifest={"generated_at":datetime.now(timezone.utc).isoformat(),"years":years,"validation":checks,
              "aliases":ALIASES,"held_corridors":HELD,"length_unit":"mapped road-edge km; not centreline km",
              "source_graph_sha256":network.graph_meta().get('graph_sha256'),"files":files,
              "source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    (config.REPORTS_DIR/'phase2b_manifest.json').write_text(json.dumps(manifest,indent=2))
    write_report(cohort,summary,annual,lengths,checks)
    print(f"Phase 2b: {len(cohort):,} unique incidents; {len(lengths)} corridors; {len(summary)} mode rows")
    print(summary.loc[summary['mode'].eq('drive_all'),['la_corridor','crashes','without_coords','road_edge_km','rate_status']].to_string(index=False))
    return {"cohort":cohort,"summary":summary,"annual":annual,"lengths":lengths,"checks":checks}


def write_report(cohort,summary,annual,lengths,checks):
    from .report import _md
    drive=summary.loc[summary['mode'].eq('drive_all')]
    rank=drive.loc[drive.rate_available & drive.crashes.ge(100)].nlargest(12,'crashes_per_road_edge_km_year')
    held=drive.loc[~drive.rate_available & drive.crashes.gt(0)]
    parts=["# Phase 2b: named limited-access corridor crash densities", "",
      f"Generated {datetime.now(timezone.utc).isoformat()}. **{len(cohort):,} unique named incidents**: "
      f"{int(cohort.has_usable_coords.sum()):,} with usable coordinates and {int((~cohort.has_usable_coords).sum()):,} recovered without them.","",
      f"The outputs contain {len(lengths)} geometry/name entries and {len(summary)} mode rows. "
      f"{int(drive.rate_available.sum())} observed corridors have usable densities, covering "
      f"{int(drive.loc[drive.rate_available,'crashes'].sum()):,} incidents "
      f"({100*drive.loc[drive.rate_available,'crashes'].sum()/len(cohort):.3f}% of this named input cohort). "
      f"The {int(held.crashes.sum())} incidents in withheld entries are retained with reasons. "
      f"{int(drive.corridor_named_records.eq(0).sum())} geometry-only entries have no named records; they are not assigned zero densities.","",
      "## Method and denominator", "",
      "Combine the two Phase 2a inputs by unique collision ID, retaining source, original corridor name, year, modes and people counts. "
      "Laurelton Parkway merges into Belt Parkway because the cached OSM explicitly uses it as a mainline alt_name. "
      "Do not recover a generic interstate label by guessing which road it represents.","",
      "Lengths come from original cached OSM way geometries and structural bridge/tunnel names, clipped to the water-inclusive NYC boundary. "
      "Each distinct way/carriageway is counted once per corridor. Opposite carriageways are intentionally separate. "
      "The primary unit is **recorded crashes / mapped road-edge km / calendar year**, not centreline or route km and not traffic exposure. "
      "Named ramp incidents and named ramp ways are included; unnamed ramps have no invented corridor attribution. "
      "This is a reproducible named-road density, not a complete physical-corridor crash census.","",
      "A secondary `mainline_equivalent_km_proxy` counts one-way mainline lengths at half weight and two-way mainlines at full weight, excluding link ways. "
      "It is an approximate direction adjustment, not a measured centreline, and is **not** the default rate denominator. "
      "Bridge names may share mapped ways with their parent road; do not add corridor lengths or densities across such overlapping definitions.","",
      "## Calendar years and coverage", "",
      "The study uses all five complete calendar years, 2021–2025, including zero-record years. The Phase 1 report has all 60 months and no flagged incomplete month. "
      "After restoring named coordinate-rejected records, low coordinate coverage is a diagnostic, not grounds to discard years. "
      "Divide observed counts by five calendar years, never by the number of years with positive counts; that would inflate sparse corridors. "
      "Completeness flags are screening heuristics, not proof that police reporting or road names are complete.","",
      "![Coordinate recovery](figures/phase2b_coverage.png)","",
      "## Largest densities among corridors with 100+ named incidents", "",
      _md(rank[['la_corridor','crashes','without_coords','road_edge_km','crashes_per_road_edge_km_year']].round(3)),"",
      "The 100-record display filter improves readability and is not a statistical confidence threshold. No low-data scoring threshold is imposed here; Phase 4 owns that policy.","",
      "## Incidents retained without a usable rate", "",
      _md(held[['la_corridor','crashes','rate_status']]),"",
      "A missing geometry or ambiguous label produces a null rate, never a zero. Sheridan Expressway is withheld because the current road is a surface boulevard and this input does not contain all boulevard-named incidents. "
      "A boundary-fragment guard also withholds a corridor when less than 100 m of road edges survive NYC clipping and that is less than 10% of its cached source-way length; this explicit screening rule prevents tiny city-edge slivers from generating extreme rates. "
      "Geometry-only corridors have no named-record rate rather than a misleading zero. Zero counts for a particular mode on an otherwise observed corridor remain observed zeros, not claims of safety.","",
      "## Validation and handoff", "",
      f"{sum(checks.values())}/{len(checks)} input/aggregation checks passed, including unique IDs, source accounting, complete annual grids, per-mode people totals and annual/period conservation. Exports were reopened and revalidated.","",
      "`data/processed/limited_access_rates.parquet`: one row per `(la_corridor, mode)`; "
      "`limited_access_yearly.parquet`: `(la_corridor, mode, year)`; "
      "`limited_access_corridors.parquet`: mapped corridor geometry and length diagnostics; "
      "`limited_access_crashes.parquet`: combined unique incident provenance. "
      "Detailed source-way and corridor review tables stay in gitignored `data/reports/audit/phase2b/`. "
      "`phase2b_manifest.json` records input/output hashes. See [interfaces](../../docs/interfaces.md).", "",
      "Run `python -m crashcommute.phase2b` after Phase 2a. It uses local caches and makes no API requests. "
      "Counts and densities cannot establish personal risk. Walking/cycling counts refer to involved road users under the shared mode rules; "
      "drive-road geometry is not a mode-specific walking/cycling route length. Do not substitute these road-edge densities directly for route-km metrics or exposure-adjusted rates.","\n"]
    (config.REPORTS_DIR/'limited_access_report.md').write_text('\n'.join(parts))


if __name__ == '__main__':
    run()
