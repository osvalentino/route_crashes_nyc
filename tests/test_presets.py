"""Preset commutes: build with injected routes, list/load and offline refresh (no network)."""
import json

import pytest

from crashcommute import config, geocode, presets, routing, score
from test_score_line import layers, ll_line  # noqa: F401  (fixture)


@pytest.fixture
def tmp_published(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PUBLISHED_DIR", tmp_path)
    monkeypatch.setattr(presets, "PATH", tmp_path / "preset_commutes.json")
    (tmp_path / "manifest.json").write_text(json.dumps({"files": []}))
    p = {"id": "walk-test", "mode": "walk", "title": "Main St", "description": "A test walk.",
         "origin": ("A", 0.0, 0.0, "coordinates used"), "destination": ("B", 0.0, 0.0, None)}
    monkeypatch.setattr(presets, "PRESETS", [p])
    monkeypatch.setattr(score, "_PCT_TABLE", __import__("pandas").DataFrame())
    return tmp_path


def fake_routes(o, d, mode, alternatives=True):
    geom = {"type": "LineString", "coordinates": ll_line((0, 0), (400, 0))}
    return [routing.Route(0, "foot-walking", geom, 0.4, 5.0, True, [[0, 1, 3]])]


def test_build_list_load_and_refresh_offline(layers, tmp_published, monkeypatch):
    monkeypatch.setattr(score, "_near_network", lambda p, L: True)
    doc = presets.build(layers=layers, get_routes=fake_routes)
    assert doc["scoring_policy"] == score.route_types.POLICY_VERSION
    listed = presets.list_presets()
    assert [p["id"] for p in listed] == ["walk-test"] and listed[0]["status"] == "ok"
    e = presets.load_preset("walk-test")
    assert e["geocode_notes"] == ["coordinates used"] and e["ors_routes"][0]["waytypes"] == [[0, 1, 3]]
    score.from_dict(e["result"])                       # schema-valid score_route result
    assert e["result"]["routes"][0]["matched"]["segment_ids"] == [1, 2]
    assert "crash_points" in e["result"]["routes"][0]          # None here: the synthetic layers have no crash file
    man = json.loads((tmp_published / "manifest.json").read_text())
    assert man["files"][0]["path"] == "data/published/preset_commutes.json"

    def no_network(*a, **k):
        raise AssertionError("refresh must not route or geocode")
    monkeypatch.setattr(routing, "get_routes", no_network)
    monkeypatch.setattr(geocode, "geocode", no_network)
    assert presets.refresh_offline(layers=layers)
    assert presets.load_preset("walk-test")["result"]["routes"][0]["crashes"] == e["result"]["routes"][0]["crashes"]
    with pytest.raises(KeyError):
        presets.load_preset("nope")


def test_refresh_without_file_is_a_noop(tmp_published):
    assert presets.refresh_offline() is False
    with pytest.raises(FileNotFoundError):
        presets.list_presets()
