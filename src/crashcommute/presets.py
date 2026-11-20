"""Phase 5 part 2: static preset commutes for the website and app (no live routing needed).

``build()`` geocodes each endpoint (GeoSearch, or fixed coordinates when GeoSearch returns the wrong
place), requests ORS routes with alternatives once (cached) and scores them with ``score_route``.
Everything is saved to ``data/published/preset_commutes.json``, including each ORS route's waytype
intervals, so ``refresh_offline()`` can re-score every preset without any network call whenever the
reference tables are rebuilt (``reference.topup`` calls it after publishing).

``list_presets()`` / ``load_preset(id)`` read only the published file.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from . import config, geocode, route_types, routing, score

PATH = config.PUBLISHED_DIR / "preset_commutes.json"

# Endpoint: a GeoSearch query (str), or (label, lon, lat, note) when GeoSearch returned the wrong place.
PRESETS = [
    {"id": "walk-penn-grand-central", "mode": "walk", "title": "Penn Station to Grand Central",
     "description": "A crosstown Midtown walk between Manhattan's two big rail terminals.",
     "origin": "Penn Station", "destination": "Grand Central Terminal"},
    {"id": "walk-jackson-heights-queens-center", "mode": "walk", "title": "Jackson Heights to Queens Center",
     "description": "From the Jackson Heights–Roosevelt Av subway hub through Elmhurst to the Queens Center mall.",
     "origin": ("Jackson Heights–Roosevelt Av station", -73.89140, 40.74659,
                "GeoSearch has no match for the station; station coordinates used."),
     "destination": "Queens Center Mall"},
    {"id": "walk-fordham-bronx-zoo", "mode": "walk", "title": "Fordham Plaza to the Bronx Zoo",
     "description": "A Bronx walk from the Fordham transit hub across Fordham Road to the zoo.",
     "origin": "Fordham Plaza", "destination": "Bronx Zoo"},
    {"id": "walk-atlantic-brooklyn-museum", "mode": "walk", "title": "Atlantic Terminal to the Brooklyn Museum",
     "description": "From Downtown Brooklyn's rail hub along Flatbush Avenue to the museum.",
     "origin": "Atlantic Terminal", "destination": "Brooklyn Museum"},
    {"id": "bike-williamsburg-union-square", "mode": "bike", "title": "Williamsburg to Union Square",
     "description": "A classic bike commute over the Williamsburg Bridge into Manhattan.",
     "origin": ("Bedford Av L station, Williamsburg", -73.95683, 40.71762,
                "GeoSearch matched a Bedford Avenue address in Crown Heights; station coordinates used."),
     "destination": "Union Square"},
    {"id": "bike-lic-grand-central", "mode": "bike", "title": "Long Island City to Grand Central",
     "description": "From Court Square over the Queensboro Bridge to Midtown East.",
     "origin": "Court Square Long Island City", "destination": "Grand Central Terminal"},
    {"id": "bike-grand-army-city-hall", "mode": "bike", "title": "Grand Army Plaza to City Hall",
     "description": "From Prospect Park's main entrance through Brooklyn and over a bridge to Lower Manhattan.",
     "origin": "Grand Army Plaza Brooklyn", "destination": "City Hall"},
    {"id": "bike-harlem-columbus-circle", "mode": "bike", "title": "Harlem to Columbus Circle",
     "description": "From 125th Street and Lenox Avenue down to the southwest corner of Central Park.",
     "origin": ("125 St & Lenox Av, Harlem", -73.94530, 40.80810,
                "Intersections can't be geocoded; the corner's coordinates were used."),
     "destination": "Columbus Circle"},
    {"id": "drive-st-george-borough-hall", "mode": "drive", "title": "St. George to Brooklyn Borough Hall",
     "description": "From the Staten Island ferry terminal over the Verrazzano-Narrows Bridge to Downtown Brooklyn.",
     "origin": "St. George Ferry Terminal", "destination": "Brooklyn Borough Hall"},
    {"id": "drive-flushing-jfk", "mode": "drive", "title": "Flushing to JFK Airport",
     "description": "From downtown Flushing to JFK on the Van Wyck corridor.",
     "origin": ("Flushing–Main St station", -73.83003, 40.75960,
                "GeoSearch matched a Main Street address in the Bronx; station coordinates used."),
     "destination": "JFK Airport"},
    {"id": "drive-riverdale-columbus-circle", "mode": "drive", "title": "Wave Hill (Riverdale) to Columbus Circle",
     "description": "From the northwest Bronx down the Henry Hudson Parkway into Midtown.",
     "origin": "Wave Hill", "destination": "Columbus Circle"},
    {"id": "drive-bay-ridge-coney-island", "mode": "drive", "title": "Bay Ridge to Coney Island",
     "description": "From the Bay Ridge–86 St station to Luna Park on the Coney Island boardwalk.",
     "origin": ("Bay Ridge–86 St station", -74.02828, 40.62269,
                "GeoSearch matched 86 Bay Ridge Parkway; station coordinates used."),
     "destination": ("Luna Park, Coney Island", -73.97860, 40.57510,
                     "GeoSearch matched the Luna Park Houses; the amusement park's coordinates were used.")},
]


def _resolve(endpoint):
    """(GeocodeResult, note or None) for a preset endpoint."""
    if isinstance(endpoint, tuple):
        label, lon, lat, note = endpoint
        return geocode.GeocodeResult(label=label, lon=lon, lat=lat, confidence=None, borough=None,
                                     source="coordinates"), note
    return geocode.geocode(endpoint), None


def _score(p: dict, places, routes, layers) -> dict:
    """score_route with the given places and ORS routes injected (no network)."""
    it = iter(places)
    return score.score_route("origin", "destination", p["mode"], True, layers=layers,
                             geocode_fn=lambda _q: next(it), routes_fn=lambda *a, **k: routes)


def _route_records(routes) -> list[dict]:
    return [{"route_index": r.route_index, "profile": r.profile, "geometry": r.geometry, "distance_km": r.distance_km,
             "duration_min": r.duration_min, "waytypes": r.waytypes} for r in routes]


def _routes_from(records) -> list[routing.Route]:
    return [routing.Route(route_index=r["route_index"], profile=r["profile"], geometry=r["geometry"],
                          distance_km=r["distance_km"], duration_min=r["duration_min"], from_cache=True,
                          waytypes=r["waytypes"]) for r in records]


def _place_dict(g) -> dict:
    return {"label": g.label, "lon": g.lon, "lat": g.lat, "confidence": g.confidence, "borough": g.borough,
            "source": g.source}


def _write(entries: list[dict], layers) -> dict:
    doc = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "scoring_policy": route_types.POLICY_VERSION,
           "matching_context": layers.data_version.get("matching_context", "none"),
           "note": "Recorded crashes along fixed example commutes (NYPD, 2021-2025). Not personal risk.",
           "presets": entries}
    PATH.write_text(json.dumps(doc, indent=1) + "\n")
    _manifest(len(entries))
    return doc


def _manifest(n: int) -> None:
    man_path = config.PUBLISHED_DIR / "manifest.json"
    man = json.loads(man_path.read_text())
    entry = {"path": f"data/published/{PATH.name}", "source_path": "crashcommute.presets.build / refresh_offline",
             "source_manifest": "notebooks/08_phase5_part2.ipynb", "bytes": PATH.stat().st_size, "rows": n,
             "sha256": hashlib.sha256(PATH.read_bytes()).hexdigest(),
             "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "phase": "5",
             "scoring_policy": route_types.POLICY_VERSION}
    man["files"] = [f for f in man["files"] if f["path"] != entry["path"]] + [entry]
    man_path.write_text(json.dumps(man, indent=2) + "\n")


def build(layers=None, get_routes=None) -> dict:
    """Geocode, route (ORS, alternatives, cached) and score every preset; write the published file."""
    L = layers or score.get_layers()
    get_routes = get_routes or routing.get_routes
    entries = []
    for p in PRESETS:
        (o, onote), (d, dnote) = _resolve(p["origin"]), _resolve(p["destination"])
        routes = get_routes((o.lon, o.lat), (d.lon, d.lat), p["mode"], True)
        result = _score(p, [o, d], routes, L)
        entries.append({"id": p["id"], "mode": p["mode"], "title": p["title"], "description": p["description"],
                        "origin": _place_dict(o), "destination": _place_dict(d),
                        "geocode_notes": [n for n in (onote, dnote) if n],
                        "ors_routes": _route_records(routes), "result": result})
    return _write(entries, L)


def refresh_offline(layers=None) -> bool:
    """Re-score every saved preset from its stored ORS routes (no network). False if none saved."""
    if not PATH.exists():
        return False
    L = layers or score.get_layers()
    doc = json.loads(PATH.read_text())
    entries = []
    for e in doc["presets"]:
        places = [geocode.GeocodeResult(**{k: e[w][k] for k in ("label", "lon", "lat", "confidence", "borough",
                                                                "source")}) for w in ("origin", "destination")]
        e["result"] = _score(e, places, _routes_from(e["ors_routes"]), L)
        entries.append(e)
    _write(entries, L)
    return True


def _doc() -> dict:
    if not PATH.exists():
        raise FileNotFoundError(f"{PATH} is not published yet (run crashcommute.presets.build())")
    return json.loads(PATH.read_text())


def list_presets() -> list[dict]:
    """Summary of the published presets (id, mode, title, description, endpoints, main-route figures)."""
    out = []
    for e in _doc()["presets"]:
        r0 = e["result"]["routes"][0] if e["result"]["status"] == "ok" else None
        out.append({"id": e["id"], "mode": e["mode"], "title": e["title"], "description": e["description"],
                    "origin": e["origin"]["label"], "destination": e["destination"]["label"],
                    "status": e["result"]["status"], "n_routes": len(e["result"]["routes"]),
                    "distance_km": r0["distance_km"] if r0 else None,
                    "crashes_per_km": r0["metrics"]["crashes_per_km"] if r0 else None,
                    "percentile": r0["percentile"] if r0 else None})
    return out


def load_preset(preset_id: str) -> dict:
    """One published preset: metadata plus the full ``score_route`` result (``result``)."""
    for e in _doc()["presets"]:
        if e["id"] == preset_id:
            return e
    raise KeyError(f"No preset {preset_id!r}; available: {[e['id'] for e in _doc()['presets']]}")
