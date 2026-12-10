"""FastAPI service: build any city, then query its congestion, forecasts and bottlenecks."""

from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi import Path as PathParam
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__
from ..config import get_settings, on_serverless
from ..regional import parse_days
from ..registry import CityRegistry, CityRequest
from ..service import TrafficService, records

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class CityCreate(BaseModel):
    query: str = Field(..., min_length=2, max_length=200, examples=["Nairobi, Kenya"])
    radius_m: float = Field(3000, ge=500, le=10_000, description="Radius around the city centre")
    road_level: Literal["major", "drive", "all"] = "all"
    days: int = Field(7, ge=3, le=28, description="Days of traffic to simulate")
    engine: Literal["synthetic", "sumo"] = "synthetic"
    weekend: str | None = Field(None, examples=["fri,sat"], description="Override the local weekend days")


def create_app(registry: CityRegistry | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if app.state.registry is None:
            app.state.registry = CityRegistry(get_settings().data_dir)
        app.state.registry.ensure_demo()
        app.state.demo_ready = True
        yield

    app = FastAPI(
        title="Smart Traffic Management API",
        version=__version__,
        description="Predict traffic congestion and find bottlenecks in any city's road network.",
        lifespan=lifespan,
    )
    app.state.registry = registry
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST", "DELETE"], allow_headers=["*"]
    )

    init_lock = threading.Lock()

    def reg(request: Request) -> CityRegistry:
        # Normally set up by the lifespan; serverless runtimes may skip it, so start lazily too.
        state = request.app.state
        if state.registry is None or not getattr(state, "demo_ready", False):
            with init_lock:
                if state.registry is None:
                    state.registry = CityRegistry(get_settings().data_dir)
                if not getattr(state, "demo_ready", False):
                    state.registry.ensure_demo()
                    state.demo_ready = True
        return state.registry

    def city(request: Request, slug: str = PathParam(..., pattern=r"^[a-z0-9-]+$")) -> TrafficService:
        try:
            return reg(request).get(slug)
        except KeyError as exc:
            job = reg(request).job(slug)
            if job and job.state not in ("ready", "failed"):
                raise HTTPException(status_code=409, detail=f"{slug} is still being built ({job.state})") from exc
            raise HTTPException(status_code=404, detail=f"Unknown city {slug}") from exc

    # ------------------------------------------------------------ meta
    @app.get("/api/health", tags=["meta"])
    def health(request: Request) -> dict[str, Any]:
        return {"status": "ok", "version": __version__, "cities": len(reg(request).list())}

    # ---------------------------------------------------------- cities
    @app.get("/api/cities", tags=["cities"])
    def list_cities(request: Request) -> list[dict[str, Any]]:
        """All cities: ready ones plus any being built."""
        return reg(request).list()

    @app.post("/api/cities", tags=["cities"], status_code=202)
    def create_city(request: Request, body: CityCreate) -> dict[str, Any]:
        """Start building a city from OpenStreetMap. Poll ``/api/cities/{slug}/status``."""
        if on_serverless():
            raise HTTPException(
                status_code=501,
                detail="Building cities needs a long-running server (minutes of work and several GB of memory). "
                "This deployment shows the demo city; run the app locally or with Docker to add cities.",
            )
        try:
            weekend = parse_days(body.weekend) if body.weekend else None
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        job = reg(request).submit(
            CityRequest(body.query, body.radius_m, body.road_level, body.days, body.engine, weekend)
        )
        return job.to_dict()

    @app.get("/api/cities/{slug}/status", tags=["cities"])
    def city_status(request: Request, slug: str) -> dict[str, Any]:
        job = reg(request).job(slug)
        if job:
            return job.to_dict()
        if reg(request).exists(slug):
            return {"slug": slug, "state": "ready", "progress": 1.0, "message": "Ready"}
        raise HTTPException(status_code=404, detail=f"Unknown city {slug}")

    @app.delete("/api/cities/{slug}", tags=["cities"], status_code=204)
    def delete_city(request: Request, slug: str) -> None:
        if not reg(request).exists(slug) and not reg(request).job(slug):
            raise HTTPException(status_code=404, detail=f"Unknown city {slug}")
        try:
            reg(request).delete(slug)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    # ------------------------------------------------- per-city traffic
    r = APIRouter(prefix="/api/cities/{slug}")

    @r.get("/summary", tags=["traffic"])
    def summary(s: TrafficService = Depends(city)) -> dict[str, Any]:
        return s.summary()

    @r.get("/context", tags=["network"])
    def context(request: Request, slug: str, s: TrafficService = Depends(city)) -> dict[str, Any]:
        """Map detail layer: minor streets, water, green space and railways (GeoJSON).

        One feature per ``kind``; empty if the city was built without it.
        """
        return reg(request).context(slug) or {"type": "FeatureCollection", "features": []}

    @r.get("/timestamps", tags=["traffic"])
    def timestamps(s: TrafficService = Depends(city)) -> list[str]:
        return [t.strftime("%Y-%m-%dT%H:%M:%S") for t in s.timestamps]

    @r.get("/network", tags=["traffic"])
    def network(s: TrafficService = Depends(city)) -> dict[str, Any]:
        """The road network as a GeoJSON FeatureCollection."""
        return s.network.to_geojson()

    @r.get("/congestion", tags=["traffic"])
    def congestion(
        s: TrafficService = Depends(city),
        at: str | None = Query(None, description="Local ISO time; default latest"),
    ) -> dict[str, Any]:
        """Observed congestion per road segment at a point in time, as GeoJSON."""
        ts, values = s.snapshot(at)
        geo = s.network.to_geojson(values)
        geo["timestamp"] = ts.isoformat()
        return geo

    @r.get("/predict", tags=["traffic"])
    def predict(
        s: TrafficService = Depends(city),
        at: str | None = Query(None, description="Forecast from this local ISO time"),
    ) -> dict[str, Any]:
        """Forecast congestion ``horizon_minutes`` after ``at``, as GeoJSON."""
        try:
            ts, values = s.forecast(at)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        # Current flow and free-flow speed, so clients can scale traffic volume with the forecast.
        _, now = s.snapshot(ts)
        values = values.join(now[["flow_vph", "free_flow_kph"]], how="left")
        geo = s.network.to_geojson(values)
        geo["timestamp"] = ts.isoformat()
        geo["target_timestamp"] = (ts + pd.Timedelta(minutes=s.predictor.horizon_minutes)).isoformat()
        geo["horizon_minutes"] = s.predictor.horizon_minutes
        return geo

    @r.get("/bottlenecks", tags=["traffic"])
    def bottlenecks(s: TrafficService = Depends(city), top: int = Query(10, ge=1, le=100)) -> list[dict[str, Any]]:
        """Road segments ranked by bottleneck score."""
        return records(s.bottlenecks(top).reset_index())

    @r.get("/corridors", tags=["traffic"])
    def corridors(
        s: TrafficService = Depends(city),
        at: str | None = Query(None, description="Local ISO time; default latest"),
        mode: Literal["observed", "forecast"] = "observed",
    ) -> dict[str, Any]:
        """Travel time along each main highway and direction, against free-flow time."""
        try:
            ts, items = s.corridors(at, mode)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {"timestamp": ts.isoformat(), "mode": mode, "corridors": items}

    @r.get("/edges/{edge_id:path}/timeseries", tags=["traffic"])
    def edge_timeseries(
        edge_id: str,
        s: TrafficService = Depends(city),
        end: str | None = None,
        hours: float = Query(24, gt=0, le=24 * 31),
    ) -> dict[str, Any]:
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

    @r.get("/citywide", tags=["traffic"])
    def citywide(
        s: TrafficService = Depends(city), end: str | None = None, hours: float | None = Query(24, gt=0)
    ) -> list[dict[str, Any]]:
        """Lane-km weighted mean congestion across the whole network over time."""
        return [
            {"timestamp": t.strftime("%Y-%m-%dT%H:%M:%S"), "congestion": float(v)}
            for t, v in s.citywide(end, hours).items()
        ]

    @r.get("/model", tags=["model"])
    def model(s: TrafficService = Depends(city)) -> dict[str, Any]:
        if s.predictor is None:
            raise HTTPException(status_code=404, detail="No trained model")
        return s.predictor.info()

    @r.post("/model/retrain", tags=["model"])
    def retrain(
        request: Request, slug: str, s: TrafficService = Depends(city), horizon_steps: int = Query(3, ge=1, le=24)
    ) -> dict[str, Any]:
        info = s.retrain(horizon_steps).info()
        reg(request).put(slug, s)
        return info

    app.include_router(r)

    @app.middleware("http")
    async def revalidate_static(request: Request, call_next):
        """Dashboard files are small: make browsers revalidate (ETag) so updates show at once."""
        response = await call_next(request)
        if not request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    if WEB_DIR.exists():
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="dashboard")
    return app


app = create_app()
