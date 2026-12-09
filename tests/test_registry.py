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
