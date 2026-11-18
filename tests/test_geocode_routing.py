"""geocode.py and routing.py with mocked HTTP (never calls live APIs)."""
import json

import pytest
import requests

from crashcommute import geocode, routing


class FakeResponse:
    def __init__(self, status=200, payload=None, text="", headers=None):
        self.headers = headers or {}
        self.status_code = status
        self._payload = payload
        self.text = text or json.dumps(payload)

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def _next(self, method, url, **kw):
        self.calls.append((method, url, kw))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    def get(self, url, **kw):
        return self._next("GET", url, **kw)

    def post(self, url, **kw):
        return self._next("POST", url, **kw)


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(geocode, "CACHE_DIR", tmp_path / "gs")
    geocode._memory.clear()
    monkeypatch.setattr(routing, "CACHE_DIR", tmp_path / "ors")
    monkeypatch.setattr(routing.time, "sleep", lambda s: None)
    monkeypatch.setattr(geocode.time, "sleep", lambda s: None)
    monkeypatch.setattr(routing, "_throttle", routing._Throttle(10_000))


def feature(lon, lat, label="5 UNION SQUARE, New York, NY, USA", conf=0.8):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"label": label, "confidence": conf, "borough": "Manhattan"}}


# --------------------------------------------------------------------------- #
# geocode
# --------------------------------------------------------------------------- #
def test_geocode_best_match_and_cache():
    sess = FakeSession([FakeResponse(200, {"features": [feature(-73.9917, 40.7357)]})])
    r = geocode.geocode("Union Square", session=sess)
    assert (r.lon, r.lat, r.confidence, r.source) == (-73.9917, 40.7357, 0.8, "geosearch")
    assert sess.calls[0][1].endswith("/v2/search") and sess.calls[0][2]["params"]["text"] == "Union Square"
    again = geocode.geocode("  union square ", session=FakeSession([]))  # cached: no HTTP
    assert again.label == r.label
    geocode._memory.clear()
    assert geocode.geocode("union square", session=FakeSession([])).lon == -73.9917  # disk cache


def test_geocode_coordinates_skip_lookup_and_outside_nyc():
    r = geocode.geocode((-73.99, 40.73), session=FakeSession([FakeResponse(503, {})] * 3))
    assert r.source == "coordinates" and r.confidence is None and r.label == "Dropped pin (40.73000, -73.99000)"
    with pytest.raises(geocode.GeocodeError) as e:
        geocode.geocode((-75.16, 39.95))  # Philadelphia
    assert e.value.code == "outside_nyc"


def test_geocode_no_match_outside_and_errors():
    with pytest.raises(geocode.GeocodeError) as e:
        geocode.geocode("zzzz", session=FakeSession([FakeResponse(200, {"features": []})]))
    assert e.value.code == "no_geocode_match"
    with pytest.raises(geocode.GeocodeError) as e:
        geocode.geocode("Yonkers", session=FakeSession([FakeResponse(200, {"features": [feature(-73.90, 40.95)]})]))
    assert e.value.code == "outside_nyc"
    with pytest.raises(geocode.GeocodeError) as e:
        geocode.geocode("x", session=FakeSession([FakeResponse(503, {})] * 3))
    assert e.value.code == "geocoder_unavailable"
    with pytest.raises(geocode.GeocodeError) as e:
        geocode.geocode("   ")
    assert e.value.code == "invalid_input"


def test_autocomplete():
    sess = FakeSession([FakeResponse(200, {"features": [feature(-73.99, 40.73, "A"), feature(-74.5, 40.0, "far")]})])
    out = geocode.autocomplete("union sq", session=sess)
    assert [r.label for r in out] == ["A"] and sess.calls[0][1].endswith("/v2/autocomplete")
    assert geocode.autocomplete("un") == []


# --------------------------------------------------------------------------- #
# routing
# --------------------------------------------------------------------------- #
def ors_payload(n=2):
    feats = []
    for i in range(n):
        feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[-73.99, 40.73], [-73.98, 40.74 + i / 1000]]},
                      "properties": {"summary": {"distance": 1500.0 + i * 100, "duration": 1080.0}}})
    return {"type": "FeatureCollection", "features": feats}


def test_routes_key_in_header_not_url_and_cached():
    sess = FakeSession([FakeResponse(200, ors_payload(2))])
    routes = routing.get_routes((-73.99, 40.73), (-73.98, 40.74), "walk", api_key="SECRET123", session=sess)
    assert [r.route_index for r in routes] == [0, 1] and routes[0].distance_km == 1.5 and routes[0].duration_min == 18
    method, url, kw = sess.calls[0]
    assert url.endswith("/v2/directions/foot-walking/geojson") and "SECRET123" not in url
    assert kw["headers"]["Authorization"] == "SECRET123"
    assert kw["json"]["alternative_routes"]["target_count"] == 3
    # Second call is served from cache: no HTTP at all.
    again = routing.get_routes((-73.990001, 40.730001), (-73.98, 40.74), "walk", api_key="SECRET123", session=FakeSession([]))
    assert again[0].from_cache and len(again) == 2
    # Cache files never contain the key.
    for p in routing.CACHE_DIR.rglob("*.json"):
        assert "SECRET123" not in p.read_text()


def test_cache_key_includes_profile_and_alternatives():
    a = routing.cache_key("foot-walking", (-73.9, 40.7), (-73.8, 40.8), True)
    assert a != routing.cache_key("foot-walking", (-73.9, 40.7), (-73.8, 40.8), False)
    assert a != routing.cache_key("driving-car", (-73.9, 40.7), (-73.8, 40.8), True)


def test_routing_no_alternatives_body():
    sess = FakeSession([FakeResponse(200, ors_payload(1))])
    routing.get_routes((-73.99, 40.73), (-73.98, 40.74), "drive", alternatives=False, api_key="k", session=sess)
    assert "alternative_routes" not in sess.calls[0][2]["json"] and "driving-car" in sess.calls[0][1]


@pytest.mark.parametrize("resp,code", [
    (FakeResponse(404, {"error": {"code": 2010, "message": "Could not find routable point"}}), "unroutable"),
    (FakeResponse(400, {"error": {"code": 2009, "message": "Route could not be found"}}), "unroutable"),
    (FakeResponse(403, {"error": "Quota exceeded"}), "ors_quota_exhausted"),
    (FakeResponse(403, {"error": "Access to this API has been disallowed"}), "missing_api_key"),
    (FakeResponse(429, {"error": "Daily quota reached"}), "ors_quota_exhausted"),
])
def test_routing_errors(resp, code):
    with pytest.raises(routing.RoutingError) as e:
        routing.get_routes((-73.99, 40.73), (-73.98, 40.74), "bike", api_key="SECRET", session=FakeSession([resp]))
    assert e.value.code == code and "SECRET" not in (e.value.detail or "") and "SECRET" not in e.value.message


def test_routing_retries_transient_then_succeeds():
    sess = FakeSession([FakeResponse(502, {"error": "bad gateway"}), FakeResponse(429, {"error": "Rate limit exceeded"}),
                        requests.ConnectionError("reset"), FakeResponse(200, ors_payload(1))])
    routes = routing.get_routes((-73.99, 40.73), (-73.98, 40.74), "bike", api_key="k", session=sess)
    assert len(routes) == 1 and len(sess.calls) == 4


def test_routing_gives_up_after_retries_and_missing_key(monkeypatch):
    with pytest.raises(routing.RoutingError) as e:
        routing.get_routes((-73.99, 40.73), (-73.98, 40.74), "walk", api_key="k",
                           session=FakeSession([FakeResponse(503, {"error": "x"})] * (routing.MAX_RETRIES + 1)))
    assert e.value.code == "ors_unavailable"
    monkeypatch.setattr(routing.config, "ors_api_key", lambda: None)
    with pytest.raises(routing.RoutingError) as e:
        routing.get_routes((-73.99, 40.73), (-73.97, 40.75), "walk", session=FakeSession([]))
    assert e.value.code == "missing_api_key"


def test_throttle_spacing(monkeypatch):
    t = {"now": 0.0}
    slept = []
    monkeypatch.setattr(routing.time, "monotonic", lambda: t["now"])
    monkeypatch.setattr(routing.time, "sleep", lambda s: (slept.append(s), t.__setitem__("now", t["now"] + s)))
    th = routing._Throttle(40)
    th.wait(); th.wait()
    assert slept and abs(slept[-1] - 1.5) < 1e-9


@pytest.mark.parametrize("text,expected", [
    ("Chambers Street & West Street, Manhattan", True), ("Queens Blvd and 39th St", True),
    ("Broadway / W 72nd St", True), ("5th Ave at 42nd St", True),
    ("350 5th Ave", False), ("Union Square", False), ("Barnes and Noble Union Square", False),
    ("39-02 Queens Boulevard", False),
])
def test_intersection_queries_are_detected(text, expected):
    assert geocode.looks_like_intersection(text) is expected


def test_intersection_query_rejected_without_http():
    with pytest.raises(geocode.GeocodeError) as e:
        geocode.geocode("Chambers Street & West Street", session=FakeSession([]))
    assert e.value.code == "no_geocode_match" and "intersection" in e.value.message.lower()


def test_quota_headers_recorded_and_exhaustion_detected(monkeypatch):
    monkeypatch.setattr(routing, "quota", {})
    ok = FakeResponse(200, ors_payload(1), headers={"x-ratelimit-limit": "200", "x-ratelimit-remaining": "57",
                                                    "x-ratelimit-reset": "1795060693"})
    routing.get_routes((-73.99, 40.73), (-73.98, 40.74), "walk", api_key="k", session=FakeSession([ok]))
    assert routing.quota == {"limit": 200, "remaining": 57, "reset": 1795060693}
    spent = FakeResponse(429, {"error": "Rate limit exceeded"}, headers={"x-ratelimit-remaining": "0"})
    sess = FakeSession([spent])
    with pytest.raises(routing.RoutingError) as e:
        routing.get_routes((-73.99, 40.73), (-73.97, 40.75), "walk", api_key="k", session=sess)
    assert e.value.code == "ors_quota_exhausted" and len(sess.calls) == 1   # no wasted retries


def rev_feature(label, dist_km):
    f = feature(-73.9848, 40.7581, label)
    f["properties"]["distance"] = dist_km
    return f


def test_reverse_geocode_label_cache_and_dropped_pin():
    sess = FakeSession([FakeResponse(200, {"features": [rev_feature("1540 B'WAY, New York, NY, USA", 0.058)]})])
    r = geocode.reverse_geocode(-73.9855, 40.7580, session=sess)
    assert r.label == "1540 B'WAY, New York, NY, USA" and (r.lon, r.lat) == (-73.9855, 40.758)   # clicked point kept
    assert sess.calls[0][1].endswith("/v2/reverse")
    assert sess.calls[0][2]["params"] == {"point.lat": 40.758, "point.lon": -73.9855, "size": 1}
    assert geocode.reverse_geocode(-73.9855, 40.7580, session=FakeSession([])).label == r.label   # cached
    far = geocode.reverse_geocode(-74.03, 40.70, session=FakeSession(
        [FakeResponse(200, {"features": [rev_feature("1 BUCKING ISLAND", 0.889)]})]))
    assert far.label == "Dropped pin (40.70000, -74.03000)"
    none = geocode.reverse_geocode(-73.95, 40.75, session=FakeSession([FakeResponse(200, {"features": []})]))
    assert none.label.startswith("Dropped pin")


def test_geocode_tuple_uses_reverse_label():
    sess = FakeSession([FakeResponse(200, {"features": [rev_feature("5 UNION SQUARE, New York, NY, USA", 0.01)]})])
    r = geocode.geocode((-73.9917, 40.7357), session=sess)
    assert r.label == "5 UNION SQUARE, New York, NY, USA" and r.source == "coordinates"


def test_waytype_metadata_and_capability_cache():
    payload=ors_payload(2)
    payload['features'][0]['properties']['extras']={'waytype':{'values':[[0,1,6]]}}
    payload['features'][1]['properties']['extras']={'waytype':{'values':[[0,1,3]]}}
    sess=FakeSession([FakeResponse(200,payload)])
    routes=routing.get_routes((-73.99,40.73),(-73.98,40.74),'bike',api_key='SECRET',session=sess)
    assert sess.calls[0][2]['json']['extra_info']==['waytype']
    assert routes[0].waytypes==[[0,1,6]] and routes[1].waytypes==[[0,1,3]]
    key=routing.cache_key(routing.PROFILES['bike'],(-73.99,40.73),(-73.98,40.74),True)
    assert key.endswith('|extras=waytype-v1')
    cached=routing.get_routes((-73.99,40.73),(-73.98,40.74),'bike',session=FakeSession([]))
    assert cached[0].from_cache and cached[0].waytypes==[[0,1,6]]
