"""FastAPI service exposing congestion, forecasts and bottlenecks, plus the map dashboard."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..config import get_settings
from ..service import TrafficService, records

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


def create_app(service: TrafficService | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if app.state.service is None:
            app.state.service = TrafficService.load_or_bootstrap(get_settings().data_dir)
        yield

    app = FastAPI(
        title="Smart Traffic Management API",
        version=__version__,
        description="Predict traffic congestion and find bottlenecks across a city's road network.",
        lifespan=lifespan,
    )
    app.state.service = service
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["*"])

    def svc(request: Request) -> TrafficService:
        return request.app.state.service

    @app.get("/api/health", tags=["meta"])
    def health(request: Request) -> dict[str, Any]:
        s = svc(request)
        return {"status": "ok", "version": __version__, "model_loaded": s.predictor is not None}

    @app.get("/api/summary", tags=["meta"])
    def summary(request: Request) -> dict[str, Any]:
        return svc(request).summary()

    @app.get("/api/timestamps", tags=["meta"])
    def timestamps(request: Request) -> list[str]:
        return [t.strftime("%Y-%m-%dT%H:%M:%S") for t in svc(request).timestamps]

    @app.get("/api/network", tags=["network"])
    def network(request: Request) -> dict[str, Any]:
        """The road network as a GeoJSON FeatureCollection."""
        return svc(request).network.to_geojson()

    @app.get("/api/congestion", tags=["traffic"])
    def congestion(request: Request, at: str | None = Query(None, description="ISO time; default latest")):
        """Observed congestion per road segment at a point in time, as GeoJSON."""
        ts, values = svc(request).snapshot(at)
        geo = svc(request).network.to_geojson(values)
        geo["timestamp"] = ts.isoformat()
        return geo

    @app.get("/api/predict", tags=["traffic"])
    def predict(request: Request, at: str | None = Query(None, description="Forecast from this ISO time")):
        """Forecast congestion ``horizon_minutes`` ahead of ``at``, as GeoJSON."""
        s = svc(request)
        try:
            ts, values = s.forecast(at)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        geo = s.network.to_geojson(values)
        geo["timestamp"] = ts.isoformat()
        geo["target_timestamp"] = (ts + pd.Timedelta(minutes=s.predictor.horizon_minutes)).isoformat()
        geo["horizon_minutes"] = s.predictor.horizon_minutes
        return geo

    @app.get("/api/bottlenecks", tags=["traffic"])
    def bottlenecks(request: Request, top: int = Query(10, ge=1, le=100)) -> list[dict[str, Any]]:
        """Road segments ranked by bottleneck score."""
        df = svc(request).bottlenecks(top).reset_index()
        return records(df)

    @app.get("/api/edges/{edge_id:path}/timeseries", tags=["traffic"])
    def edge_timeseries(
        request: Request,
        edge_id: str,
        end: str | None = None,
        hours: float = Query(24, gt=0, le=24 * 31),
    ) -> dict[str, Any]:
        s = svc(request)
        try:
            df = s.edge_timeseries(edge_id, end, hours)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"Unknown edge {edge_id}") from exc
        attrs = s.network.edge_table().loc[edge_id]
        return {
            "edge_id": edge_id,
            "name": attrs["name"],
            "road_class": attrs["road_class"],
            "lanes": int(attrs["lanes"]),
            "speed_limit_kph": float(attrs["speed_limit_kph"]),
            "points": records(df),
        }

    @app.get("/api/citywide", tags=["traffic"])
    def citywide(
        request: Request, end: str | None = None, hours: float | None = Query(24, gt=0)
    ) -> list[dict[str, Any]]:
        """Lane-km weighted mean congestion across the whole network over time."""
        series = svc(request).citywide(end, hours)
        return [{"timestamp": t.strftime("%Y-%m-%dT%H:%M:%S"), "congestion": float(v)} for t, v in series.items()]

    @app.get("/api/model", tags=["model"])
    def model(request: Request) -> dict[str, Any]:
        s = svc(request)
        if s.predictor is None:
            raise HTTPException(status_code=404, detail="No trained model")
        return s.predictor.info()

    @app.post("/api/model/retrain", tags=["model"])
    def retrain(request: Request, horizon_steps: int = Query(3, ge=1, le=24)) -> dict[str, Any]:
        s = svc(request)
        predictor = s.retrain(horizon_steps)
        return predictor.info()

    if WEB_DIR.exists():
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="dashboard")
    return app


app = create_app()
