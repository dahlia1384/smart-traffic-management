import time
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from smart_traffic.api.app import create_app
from smart_traffic.registry import CityRegistry

from .test_registry import fake_builder


@pytest.fixture(scope="module")
def client(service, tmp_path_factory):
    registry = CityRegistry(tmp_path_factory.mktemp("data"), builder=fake_builder)
    registry.put("demo", service)
    with TestClient(create_app(registry)) as c:  # runs lifespan; demo already exists
        yield c


def test_health_and_cities(client):
    assert client.get("/api/health").json()["status"] == "ok"
    cities = client.get("/api/cities").json()
    assert cities[0]["slug"] == "demo" and cities[0]["state"] == "ready"


def test_summary(client):
    body = client.get("/api/cities/demo/summary").json()
    assert body["network"]["edges"] == 80
    assert body["model"]["horizon_minutes"] == 15
    assert body["locale"]["weekend_days"] == [5, 6]


def test_congestion_and_predict_geojson(client):
    body = client.get("/api/cities/demo/congestion", params={"at": "2026-01-06T08:30:00"}).json()
    assert body["timestamp"] == "2026-01-06T08:30:00"
    assert {"congestion", "level", "mean_speed_kph"} <= set(body["features"][0]["properties"])
    body = client.get("/api/cities/demo/predict", params={"at": "2026-01-06T08:30:00"}).json()
    assert body["target_timestamp"] == "2026-01-06T08:45:00"
    assert "predicted_congestion" in body["features"][0]["properties"]


def test_bottlenecks_timeseries_citywide(client):
    items = client.get("/api/cities/demo/bottlenecks", params={"top": 3}).json()
    assert [b["rank"] for b in items] == [1, 2, 3]
    r = client.get(f"/api/cities/demo/edges/{quote('n0_0->n0_1', safe='')}/timeseries", params={"hours": 2})
    assert r.status_code == 200 and len(r.json()["points"]) == 24
    assert client.get("/api/cities/demo/edges/nope/timeseries").status_code == 404
    assert len(client.get("/api/cities/demo/citywide", params={"hours": 1}).json()) == 12


def test_unknown_city_404(client):
    assert client.get("/api/cities/nowhere/summary").status_code == 404


def test_add_city_flow(client):
    r = client.post("/api/cities", json={"query": "Osaka, Japan", "radius_m": 2000})
    assert r.status_code == 202
    slug = r.json()["slug"]
    for _ in range(100):
        status = client.get(f"/api/cities/{slug}/status").json()
        if status["state"] in ("ready", "failed"):
            break
        time.sleep(0.2)
    assert status["state"] == "ready"
    assert client.get(f"/api/cities/{slug}/summary").json()["locale"]["driving_side"] == "left"
    assert client.delete(f"/api/cities/{slug}").status_code == 204


def test_validation(client):
    assert client.post("/api/cities", json={"query": "x"}).status_code == 422
    assert client.post("/api/cities", json={"query": "Paris", "weekend": "funday"}).status_code == 422


def test_dashboard_served(client):
    assert "Smart Traffic" in client.get("/").text


def test_corridor_travel_times(client):
    for mode in ("observed", "forecast"):
        body = client.get(f"/api/cities/demo/corridors?mode={mode}").json()
        assert body["mode"] == mode
        items = body["corridors"]
        assert items, "the demo grid has named primary roads"
        for c in items:
            assert c["direction"] in {"Northbound", "Eastbound", "Southbound", "Westbound"}
            assert c["minutes"] >= c["free_flow_minutes"] * 0.95
            assert c["length_km"] > 0.5 and c["edge_ids"]
    # A road gets one corridor per direction.
    names = {(c["name"], c["direction"]) for c in items}
    assert len(names) == len(items)


def test_forecast_carries_current_flow(client):
    props = client.get("/api/cities/demo/predict").json()["features"][0]["properties"]
    assert {"predicted_congestion", "flow_vph", "free_flow_kph"} <= props.keys()
