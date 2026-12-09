import pytest

from smart_traffic.network.synthetic import build_grid_network
from smart_traffic.regional import CityLocale
from smart_traffic.registry import CityRegistry, CityRequest, slugify
from smart_traffic.service import TrafficService
from smart_traffic.simulation.synthetic import generate_observations


def fake_builder(req: CityRequest, progress):
    progress("downloading", "fake", 0.2)
    if req.query == "Atlantis":
        raise ValueError("No place found")
    net = build_grid_network(rows=4, cols=4, seed=3, driving_side="left")
    locale = CityLocale(country_code="jp", timezone="Asia/Tokyo", driving_side="left")
    s = TrafficService(
        net,
        generate_observations(net, days=4, seed=3),
        locale=locale,
        meta={"name": req.query, "country": "Japan", "center": [35.68, 139.69]},
    )
    s.retrain()
    return s


def test_slugify():
    assert slugify("São Paulo, Brazil") == "sao-paulo-brazil"
    assert slugify("東京") == "city"


@pytest.fixture
def registry(tmp_path):
    return CityRegistry(tmp_path, max_loaded=1, builder=fake_builder)


def test_build_list_load_delete(registry):
    job = registry.submit(CityRequest("Tokyo, Japan"))
    assert registry.wait(job.slug).state == "ready"
    cities = registry.list()
    assert [c["slug"] for c in cities] == ["tokyo-japan"]
    assert cities[0]["timezone"] == "Asia/Tokyo"

    registry._loaded.clear()  # force a reload from disk
    s = registry.get("tokyo-japan")
    assert s.locale.driving_side == "left" and s.predictor is not None

    registry.delete("tokyo-japan")
    assert registry.list() == []


def test_failed_build_is_reported(registry):
    job = registry.submit(CityRequest("Atlantis"))
    job = registry.wait(job.slug)
    assert job.state == "failed" and "No place found" in job.error


def test_build_city_reuses_given_context(monkeypatch):
    """A rebuild hands over the existing map detail, so it is not downloaded again."""
    from smart_traffic import registry as reg
    from smart_traffic.network import context, overpass

    net = build_grid_network(rows=4, cols=4, seed=3)
    place = {
        "name": "Grid",
        "display_name": "Grid",
        "country": "Canada",
        "country_code": "ca",
        "lat": 49.25,
        "lon": -123.0,
        "bbox": [49.2, -123.1, 49.3, -122.9],
    }
    monkeypatch.setattr(overpass, "geocode", lambda q: place)
    monkeypatch.setattr(overpass, "fetch_roads", lambda *a, **k: {"elements": []})
    monkeypatch.setattr(overpass, "network_from_overpass", lambda *a, **k: net)

    def no_download(*a, **k):
        raise AssertionError("map detail should have been reused")

    monkeypatch.setattr(context, "fetch_context", no_download)
    detail = {"type": "FeatureCollection", "features": []}
    service = reg.build_city(CityRequest("Grid", days=3, context=detail), lambda *a: None)
    assert service.context is detail
    assert service.meta["road_level"] == "all"


def test_region_from_display_name():
    from smart_traffic.registry import region_from_display_name

    def region(display, country):
        return region_from_display_name({"display_name": display, "country": country})

    assert region("Ajax, Durham Region, Ontario, Canada", "Canada") == "Ontario"
    jeddah = "Jeddah, Governorate of Jeddah, Makkah Region, 23124, Saudi Arabia"
    assert region(jeddah, "Saudi Arabia") == "Makkah Region"
    assert region("Baku, Azerbaijan", "Azerbaijan") == ""
    assert region("Synthetic demo city (Vancouver, Canada)", "Canada") == ""
