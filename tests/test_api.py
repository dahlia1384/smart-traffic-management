from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from smart_traffic.api.app import create_app


@pytest.fixture(scope="module")
def client(service):
    return TestClient(create_app(service))


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok", "version": "0.1.0", "model_loaded": True}


def test_summary(client):
    body = client.get("/api/summary").json()
    assert body["network"]["edges"] == 80
    assert body["model"]["horizon_minutes"] == 15


def test_congestion_geojson(client):
    body = client.get("/api/congestion", params={"at": "2026-01-06T08:30:00"}).json()
    assert body["timestamp"] == "2026-01-06T08:30:00"
    props = body["features"][0]["properties"]
    assert {"congestion", "level", "mean_speed_kph"} <= set(props)


def test_predict_geojson(client):
    body = client.get("/api/predict", params={"at": "2026-01-06T08:30:00"}).json()
    assert body["target_timestamp"] == "2026-01-06T08:45:00"
    assert "predicted_congestion" in body["features"][0]["properties"]


def test_bottlenecks(client):
    items = client.get("/api/bottlenecks", params={"top": 3}).json()
    assert [b["rank"] for b in items] == [1, 2, 3]


def test_edge_timeseries(client):
    r = client.get(f"/api/edges/{quote('n0_0->n0_1', safe='')}/timeseries", params={"hours": 2})
    assert r.status_code == 200
    assert len(r.json()["points"]) == 24
    assert client.get("/api/edges/nope/timeseries").status_code == 404


def test_citywide_and_dashboard(client):
    assert len(client.get("/api/citywide", params={"hours": 1}).json()) == 12
    assert "Smart Traffic" in client.get("/").text
