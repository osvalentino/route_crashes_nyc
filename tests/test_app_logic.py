"""Phase 6 app data shaping (stub, fixtures and synthetic layers; no network)."""
import re

import pytest

from crashcommute import app_logic as al, presets, routing, score
from test_score_line import layers, ll_line  # noqa: F401

FORBIDDEN = re.compile(r"\b(risk|risky|safe|safer|safest|danger|dangerous)\b", re.IGNORECASE)


@pytest.fixture
def stub():
    return score.score_route_stub("Union Square", "Times Square", "walk")


def test_summary_card_values_and_wording(stub):
    r0, r1 = stub["routes"]
    card = al.summary_card(r0, "walk")
    assert card["length_km"] == r0["distance_km"] and card["crashes_per_km"] == r0["metrics"]["crashes_per_km"]
    assert card["crashes"]["total"] == r0["crashes"]["total"]
    assert card["crashes"]["no_injury"] == pytest.approx(r0["crashes"]["total"] - r0["crashes"]["injury"]
                                                         - r0["crashes"]["fatal"])
    assert [p["who"] for p in card["people"]] == ["Pedestrians", "Cyclists", "Motorists", "All people"]
    assert "Provisional" in card["percentile_text"] and "across all of NYC" in card["percentile_text"]
    withheld = al.summary_card(r1, "walk")
    assert withheld["percentile"] is None and withheld["percentile_text"].startswith("No comparison")
    assert withheld["not_covered"] and all(x["km"] > 0 for x in withheld["not_covered"])
    for c, r in ((card, r0), (withheld, r1)):
        html = al.summary_html(c, "walk")
        assert "not the same as zero crashes" in html
        assert not FORBIDDEN.search(html)


def test_app_wording_never_says_risk_or_safe():
    texts = [*al.PRIMARY_LABEL.values(), *al.NOT_COVERED_LABELS.values(), *al.ERROR_HINTS.values(),
             *al.SEVERITY_LABEL.values(), al.presets_only({}, False)[1], al.presets_only({"remaining": 1}, True)[1]]
    assert not any(FORBIDDEN.search(t) for t in texts)


def test_map_layers_points_hotspots_and_not_covered(stub):
    stub["routes"][0]["sections"] = [
        {"status": "covered_street", "covered": True, "km": 0.5, "geometry": stub["routes"][0]["geometry"]},
        {"status": "off_street", "covered": False, "km": 0.2, "geometry": stub["routes"][0]["geometry"]}]
    lay = al.map_layers(stub, selected=0)
    assert len(lay["routes"]["xs"]) == 2 and lay["routes"]["index"] == [0, 1]
    assert len(lay["not_covered"]["xs"]) == 1 and "not covered by the crash data" in lay["not_covered"]["reason"][0]
    pts = lay["points"]
    assert len(pts) == len(stub["routes"][0]["crash_points"]) and set(pts["color"]) <= set(al.SEVERITY_COLORS.values())
    assert "unknown" in set(pts["hour"])                                   # null hour shown as unknown
    hs = lay["hotspots"]
    assert len(hs) == len(stub["routes"][0]["hotspots"]) and "clustering settings" in hs["flags"].iloc[0]
    assert list(lay["endpoints"]["role"]) == ["Start", "End"]
    assert al.bounds(lay) is not None
    other = al.map_layers(stub, selected=1)
    assert other["points"].empty and other["hotspots"].empty


def test_hourly_severity_and_alternatives(stub):
    r0 = stub["routes"][0]
    h = al.hourly_data(r0)
    assert len(h) == 24 and h["worst"].sum() == len(r0["hourly"]["worst_hours"])
    sv = al.severity_data(r0)
    assert sv["count"].sum() == pytest.approx(r0["crashes"]["total"])
    t = al.alternatives_table(stub["routes"], "walk")
    assert list(t["Route"]) == ["1 (recommended)", "2"] and t["Percentile"].iloc[1] == "–"


def test_error_messages_and_presets_only_switch():
    for code in ("no_geocode_match", "outside_nyc", "unroutable", "ors_quota_exhausted"):
        msg = al.error_message({"status": "error", "error": {"code": code, "message": "X."}})
        assert msg.startswith("X.") and len(msg) > 5
    assert "preset" in al.error_message({"status": "error", "error": {"code": "ors_quota_exhausted", "message": "Y"}})
    assert al.presets_only({}, has_key=False)[0]
    assert al.presets_only({"remaining": 19}, has_key=True)[0]
    assert not al.presets_only({"remaining": 20}, has_key=True)[0]
    assert not al.presets_only({}, has_key=True)[0]


def test_mercator_round_trip():
    x, y = al.mercator(-73.9857, 40.7484)
    lon, lat = al.lonlat(x, y)
    assert lon == pytest.approx(-73.9857, abs=1e-9) and lat == pytest.approx(40.7484, abs=1e-9)


def _fake_routes(n):
    def routes_fn(o, d, mode, alternatives=True):
        routes_fn.calls += 1
        return [routing.Route(i, "foot-walking", {"type": "LineString", "coordinates": ll_line((0, 0), (400, 0))},
                              0.4, 5.0, True, [[0, 1, 3]]) for i in range(n)]
    routes_fn.calls = 0
    return routes_fn


def test_live_query_partial_then_full_then_cache(layers, tmp_path, monkeypatch):
    from crashcommute import geocode
    monkeypatch.setattr(score, "_near_network", lambda p, L: True)
    monkeypatch.setattr(score, "_PCT_TABLE", __import__("pandas").DataFrame())
    place = geocode.GeocodeResult("A", -73.98, 40.75, 1.0, None, "geosearch")
    cache = al.ResultCache(tmp_path)
    partial, routes_fn = [], _fake_routes(2)
    full = al.live_query("a", "b", "walk", layers, cache, on_partial=partial.append,
                         geocode_fn=lambda q: place, routes_fn=routes_fn)
    assert full["status"] == "ok" and len(full["routes"]) == 2
    assert len(partial) == 1 and len(partial[0]["routes"]) == 1
    assert full["routes"][0]["sections"] and full["routes"][0]["sections"][0]["covered"]
    again = al.live_query("a", "b", "walk", layers, al.ResultCache(tmp_path), geocode_fn=lambda q: place,
                          routes_fn=routes_fn)
    assert routes_fn.calls == 1 and again == full                 # disk cache: no second routing call


def test_presets_load_one_at_a_time_without_network(monkeypatch):
    def no_network(*a, **k):
        raise AssertionError("no network in presets")
    monkeypatch.setattr(routing, "get_routes", no_network)
    listed = presets.list_presets()
    ids = [p["id"] for p in listed]
    assert "walk-jackson-heights-queens-center" in ids and len(ids) == 12
    e = presets.load_preset(ids[0])
    card = al.summary_card(e["result"]["routes"][0], e["mode"])
    assert card["length_km"] > 0 and isinstance(e["result"]["routes"][0]["crash_points"], list)


def test_sections_partition_the_route_by_status(layers):
    geometry = {"type": "LineString", "coordinates": ll_line((0, 0), (200, 0), (200, 8), (400, 8))}
    r = score.score_line(geometry, "walk", layers, waytypes=[[0, 1, 3], [1, 3, 6]])
    secs = r.sections
    assert [s["status"] for s in secs] == ["covered_street", "independent_path"]
    assert secs[0]["covered"] and not secs[1]["covered"]
    assert sum(s["km"] for s in secs) == pytest.approx(r.coverage.route_km, abs=0.002)
    assert secs[1]["km"] == pytest.approx(r.coverage.not_covered_km["independent_path"], abs=0.002)
    for s in secs:
        assert s["geometry"]["type"] == "LineString" and len(s["geometry"]["coordinates"]) >= 2
    lay = al.map_layers({"routes": [score.to_dict(r)], "query": {}}, 0)
    assert len(lay["not_covered"]["xs"]) == 1 and lay["not_covered"]["reason"][0].startswith("Separate path")


def test_fit_aspect_keeps_metres_per_pixel_equal():
    x0, x1, y0, y1 = al.fit_aspect(0, 1000, 0, 4000, width_px=900, height_px=450)
    assert (x1 - x0) / 900 == pytest.approx((y1 - y0) / 450) and y1 - y0 == pytest.approx(4000)
    x0, x1, y0, y1 = al.fit_aspect(0, 9000, 0, 100, width_px=900, height_px=450)
    assert (x1 - x0) == pytest.approx(9000) and (y1 - y0) == pytest.approx(4500)


# --------------------------------------------------------------------------- #
# Display units (km | mi): labels only, never the scores
# --------------------------------------------------------------------------- #
MI = 1.609344


def test_convert_helper_lengths_rates_and_none():
    assert al.KM_PER_MI == MI
    assert al.convert(1.609344, "mi") == pytest.approx(1.0)
    assert al.convert(10.0, "km") == 10.0
    assert al.convert(2.0, "mi", per=True) == pytest.approx(2 * MI)       # 2 per km = 3.22 per mile
    assert al.convert(None, "mi") is None and al.convert(None, "mi", per=True) is None
    assert al.fmt_length(1.609344, "mi") == "1.00 mi" and al.fmt_length(1.5, "km") == "1.50 km"
    with pytest.raises(ValueError):
        al.convert(1.0, "ft")


def test_bin_labels_and_text_conversion():
    assert al.bin_label("1.5-3 km", "km") == "1.5–3 km"
    assert al.bin_label("1.5-3 km", "mi") == "0.9–1.9 mi"
    assert al.bin_label("15-40 km", "mi") == "9.3–24.9 mi"
    assert al.bin_label(None, "mi") is None
    note = "The X cluster is spread out (parts are more than 1 km apart)."
    assert al.convert_text(note, "km") == note
    assert al.convert_text(note, "mi") == "The X cluster is spread out (parts are more than 0.6 mi apart)."
    assert al.convert_text("0.22 km of this route is on paths", "mi") == "0.14 mi of this route is on paths"
    assert al.convert_text("routes of 1.5-3 km, per covered km", "mi") == "routes of 0.9–1.9 mi, per covered mile"
    assert al.convert_text("Only 40% of this route has crash data (needs at least 50%).", "mi") \
        == "Only 40% of this route has crash data (needs at least 50%)."


def test_summary_card_and_html_in_both_units(stub):
    r0 = stub["routes"][0]
    km, mi = al.summary_card(r0, "walk", "km"), al.summary_card(r0, "walk", "mi")
    met = r0["metrics"]
    assert km["crashes_per_unit"] == met["crashes_per_km"]
    assert mi["crashes_per_unit"] == pytest.approx(met["crashes_per_km"] * MI)
    assert mi["injury_fatal_per_unit"] == pytest.approx(met["injury_fatal_per_km"] * MI)
    assert mi["persons_injured_per_unit"] == pytest.approx(met["persons_injured_per_km"] * MI)
    assert mi["persons_killed_per_unit"] == pytest.approx(met["persons_killed_per_km"] * MI)
    assert mi["length"] == f"{r0['distance_km'] / MI:.2f} mi" and km["length"] == f"{r0['distance_km']:.2f} km"
    assert mi["covered_length"] == f"{r0['coverage']['covered_km'] / MI:.2f} mi"
    # scored values, counts and the percentile itself do not change with the unit
    for k in ("length_km", "crashes_per_km", "covered_km", "crashes", "coverage_share", "percentile", "people"):
        assert km[k] == mi[k]
    h_km, h_mi = al.summary_html(km, "walk"), al.summary_html(mi, "walk")
    assert "per covered km" in h_km and "per covered mile" not in h_km
    assert "per covered mile" in h_mi and " km" not in h_mi
    assert f"{met['crashes_per_km'] * MI:,.1f}" in h_mi
    withheld = al.summary_card(stub["routes"][1], "walk", "mi")
    assert withheld["not_covered"] and all(x["length"].endswith(" mi") for x in withheld["not_covered"])
    assert not FORBIDDEN.search(al.summary_html(withheld, "walk"))


def test_percentile_text_identical_percentile_both_units(stub):
    r0 = stub["routes"][0]
    t_km, t_mi = al.percentile_text(r0, "walk", "km"), al.percentile_text(r0, "walk", "mi")
    p = f"{r0['percentile']:.0f}%"
    assert p in t_km and p in t_mi
    assert "per covered km" in t_km and "per covered mile" in t_mi
    assert al.bin_label(r0["percentile_bin"], "mi") in t_mi and al.bin_label(r0["percentile_bin"], "km") in t_km


def test_alternatives_table_both_units(stub):
    km = al.alternatives_table(stub["routes"], "walk", "km")
    mi = al.alternatives_table(stub["routes"], "walk", "mi")
    assert "Length (km)" in km and "Crashes per covered km" in km and "Injury or fatal crashes per covered km" in km
    assert "Length (mi)" in mi and "Crashes per covered mile" in mi and "People injured or killed per covered mile" in mi
    assert not any("km" in c for c in mi.columns)
    for r, (_, a), (_, b) in zip(stub["routes"], km.iterrows(), mi.iterrows()):
        m = r["metrics"]
        assert b["Length (mi)"] == pytest.approx(r["distance_km"] / MI, abs=0.006)
        assert b["Crashes per covered mile"] == pytest.approx(m["crashes_per_km"] * MI, abs=0.006)
        assert b["Injury or fatal crashes per covered mile"] == pytest.approx(m["injury_fatal_per_km"] * MI, abs=0.006)
        people = m["persons_injured_per_km"] + m["persons_killed_per_km"]
        assert b["People injured or killed per covered mile"] == pytest.approx(people * MI, abs=0.006)
        assert a["Percentile"] == b["Percentile"]                          # percentiles identical


def test_map_labels_and_how_to_read_in_miles(stub):
    stub["routes"][0]["sections"] = [
        {"status": "off_street", "covered": False, "km": 1.609344, "geometry": stub["routes"][0]["geometry"]}]
    stub["routes"][0]["hotspots"][0]["diffuse_extent"] = True
    km, mi = al.map_layers(stub, 0, unit="km"), al.map_layers(stub, 0, unit="mi")
    assert km["not_covered"]["length"] == ["1.61 km"] and mi["not_covered"]["length"] == ["1.00 mi"]
    assert km["not_covered"]["xs"] == mi["not_covered"]["xs"]              # geometry unchanged
    assert "spread out (>1 km)" in km["hotspots"]["flags"].iloc[0]
    assert "spread out (>0.6 mi)" in mi["hotspots"]["flags"].iloc[0]
    assert list(km["points"]["x"]) == list(mi["points"]["x"])
    h_km, h_mi = al.how_to_read("km"), al.how_to_read("mi")
    assert "Crashes per covered km" in h_km and "Crashes per covered mile" in h_mi
    assert "same in either unit" in h_km and "same in either unit" in h_mi
    assert not FORBIDDEN.search(h_mi)


def test_preset_in_miles_does_not_change_the_published_result():
    import copy
    e = presets.load_preset("walk-penn-grand-central")
    before = copy.deepcopy(e["result"])
    for r in e["result"]["routes"]:
        card = al.summary_card(r, e["mode"], "mi")
        assert all(" km" not in n for n in card["data_notes"])
        al.map_layers(e["result"], r["route_index"], unit="mi")
    al.alternatives_table(e["result"]["routes"], e["mode"], "mi")
    assert e["result"] == before


# --------------------------------------------------------------------------- #
# Search-box suggestions: debounce and stale-response guard (no network, no UI)
# --------------------------------------------------------------------------- #
def _suggester(delay=0.02, **kw):
    calls = []

    def lookup(text):
        calls.append(text)
        return [f"match for {text}"]
    return al.Suggester(lookup, delay=delay, **kw), calls


def test_suggester_debounce_only_looks_up_after_a_pause():
    import asyncio
    sg, calls = _suggester()

    async def typing(text, gap):
        tasks = []
        for i in range(1, len(text) + 1):          # one keystroke at a time, faster than the debounce delay
            tasks.append(asyncio.create_task(sg.suggest("origin", sg.typed("origin", text[:i]), text[:i])))
            await asyncio.sleep(gap)
        return await asyncio.gather(*tasks)
    out = asyncio.run(typing("Queens College", gap=0.002))
    assert calls == ["Queens College"]                       # one lookup, for the final text only
    assert out[:-1] == [None] * (len("Queens College") - 1) and out[-1] == ["match for Queens College"]


def test_suggester_min_chars_and_skip():
    import asyncio
    sg, calls = _suggester(skip=lambda t: "&" in t)
    assert not sg.wanted("Qu") and not sg.wanted("   ab  ") and sg.wanted("Que")
    assert not sg.wanted("Main St & 5th Ave")
    assert asyncio.run(sg.suggest("o", sg.typed("o", "Qu"), "Qu")) is None
    assert asyncio.run(sg.suggest("o", sg.typed("o", "A & B"), "A & B")) is None
    assert calls == []


def test_suggester_drops_responses_that_return_after_more_typing():
    import asyncio, threading
    release = threading.Event()
    calls = []

    def slow_lookup(text):
        calls.append(text)
        release.wait(2)
        return [text]
    sg = al.Suggester(slow_lookup, delay=0.0)

    async def run():
        first = asyncio.create_task(sg.suggest("origin", sg.typed("origin", "Queens"), "Queens"))
        while not calls:                                     # lookup for "Queens" is now in flight
            await asyncio.sleep(0.001)
        sg.typed("origin", "Queens College")                 # the user keeps typing meanwhile
        release.set()
        return await first
    assert asyncio.run(run()) is None                        # stale: never shown
    # boxes are independent: typing in the end box does not cancel the start box
    sg2, _ = _suggester(delay=0.0)
    t = sg2.typed("origin", "Queens College")
    sg2.typed("destination", "Flushing")
    assert asyncio.run(sg2.suggest("origin", t, "Queens College")) == ["match for Queens College"]


def test_suggester_failed_lookup_means_no_suggestions_and_is_current_guard():
    import asyncio

    def broken(text):
        raise RuntimeError("GeoSearch down")
    sg = al.Suggester(broken, delay=0.0)
    assert asyncio.run(sg.suggest("o", sg.typed("o", "Queens"), "Queens")) is None
    assert al.Suggester.is_current("Queens College", "Queens College")
    assert not al.Suggester.is_current("Queens College", "Queens Col")
    assert not al.Suggester.is_current("Queens Colleg", "Queens College")
    assert al.Suggester.is_current(None, "")
