"""Many cities side by side.

Each city lives in its own folder under ``<data_dir>/cities/<slug>/``. Cities are
loaded lazily and only the most recently used few stay in memory. New cities are
built in a background worker (one at a time, to be polite to the public OSM
services) and their progress can be polled.
"""

from __future__ import annotations

import json
import logging
import math
import re
import shutil
import threading
import unicodedata
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .regional import CityLocale, default_start
from .service import META_FILE, TrafficService

log = logging.getLogger(__name__)

DEMO_SLUG = "demo"
Progress = Callable[[str, str, float], None]


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:60] or "city"


@dataclass
class CityRequest:
    query: str
    radius_m: float = 3000
    road_level: str = "all"
    days: int = 7
    engine: str = "synthetic"  # or "sumo"
    weekend_days: tuple[int, ...] | None = None
    slug: str | None = None
    workdir: str | None = None
    # Display name, when the geocoding query needs extra words to find the centre.
    name: str | None = None
    # Map detail to reuse instead of downloading it again (e.g. when rebuilding a city).
    context: dict | None = field(default=None, repr=False)


@dataclass
class CityJob:
    slug: str
    query: str
    state: str = "queued"  # queued, geocoding, downloading, simulating, training, detail, saving, ready, failed
    message: str = "Waiting to start"
    progress: float = 0.0
    error: str | None = None
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
    finished_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def region_from_display_name(meta: dict[str, Any]) -> str:
    """Best-effort state/province for cities saved before ``region`` was stored.

    Nominatim's display name runs from the place to the country; the part just before the
    country (skipping postcodes) is the state or province in nearly every country.
    """
    parts = [p.strip() for p in str(meta.get("display_name") or "").split(",")]
    if meta.get("country") and parts and parts[-1] == meta["country"]:
        parts = parts[:-1]
    parts = [p for p in parts if p and not any(ch.isdigit() for ch in p)]
    if len(parts) < 2 or "(" in parts[-1] or ")" in parts[-1]:
        return ""
    return parts[-1]


def build_city(req: CityRequest, progress: Progress) -> TrafficService:
    """Geocode -> download roads -> simulate traffic -> train. Returns an unsaved service."""
    from .network.context import fetch_context
    from .network.overpass import fetch_roads, geocode, network_from_overpass

    progress("geocoding", f"Looking up {req.query}", 0.05)
    place = geocode(req.query)
    locale = CityLocale.for_location(place["lat"], place["lon"], place["country_code"], req.weekend_days)
    meta = {
        "slug": req.slug or slugify(req.query),
        "name": req.name or req.query.split(",")[0].strip() or place["name"],
        "display_name": place["display_name"],
        "country": place["country"],
        "region": place.get("region", ""),
        "query": req.query,
        "center": [place["lat"], place["lon"]],
        "radius_m": req.radius_m,
        "road_level": req.road_level,
        "engine": req.engine,
    }

    if req.engine == "sumo":
        from .simulation.sumo import run_pipeline

        dlat = req.radius_m / 111_320
        dlon = dlat / max(0.1, abs(math.cos(math.radians(place["lat"]))))
        bbox = (place["lat"] - dlat, place["lon"] - dlon, place["lat"] + dlat, place["lon"] + dlon)
        import pandas as pd

        from .simulation.synthetic import demand_profile

        progress("simulating", f"Running SUMO for {req.days} days (download, netconvert, routes, TraCI)", 0.3)
        start = default_start(req.days, locale.weekend_days)
        # Same weekday/weekend demand curve as the built-in model, sampled at the middle of each hour.
        hours = pd.date_range(start, periods=24 * req.days, freq="h") + pd.Timedelta(minutes=30)
        hourly = [round(float(x), 3) for x in demand_profile(hours, locale.weekend_days)]
        workdir = Path(req.workdir) if req.workdir else Path("sumo-runs") / meta["slug"]
        network, obs = run_pipeline(bbox, workdir, hourly_demand=hourly, start=start.strftime("%Y-%m-%d %H:%M"))
        network.name = place["name"]
        service = TrafficService(network, obs, source="osm+sumo", locale=locale, meta=meta)
    else:
        from .simulation.synthetic import generate_observations

        progress("downloading", f"Downloading roads within {req.radius_m / 1000:g} km from OpenStreetMap", 0.15)
        data = fetch_roads(place["lat"], place["lon"], req.radius_m, req.road_level)
        network = network_from_overpass(data, name=place["name"], driving_side=locale.driving_side)
        if len(network) < 20:
            raise ValueError(f"Only {len(network)} road segments found; try a larger radius or road level 'all'")
        progress("simulating", f"Simulating {req.days} days of traffic on {len(network):,} road segments", 0.4)
        obs = generate_observations(network, days=req.days, weekend_days=locale.weekend_days)
        service = TrafficService(network, obs, source="osm+synthetic-demand", locale=locale, meta=meta)

    progress("training", "Training the congestion forecaster", 0.7)
    service.retrain()
    if req.context is not None:
        service.context = req.context
        return service
    progress("detail", "Downloading map detail (streets, water, parks, rail)", 0.85)
    try:
        service.context = fetch_context(place["lat"], place["lon"], req.radius_m * 1.15)
    except Exception as exc:  # noqa: BLE001 - detail is optional; the city still works without it
        log.warning("Map detail for %s failed: %s", meta["slug"], exc)
    return service


class CityRegistry:
    def __init__(
        self,
        data_dir: str | Path,
        max_loaded: int = 3,
        builder: Callable[[CityRequest, Progress], TrafficService] = build_city,
    ):
        self.root = Path(data_dir) / "cities"
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_loaded = max_loaded
        self.builder = builder
        self._loaded: OrderedDict[str, TrafficService] = OrderedDict()
        self._context: dict[str, dict[str, Any] | None] = {}
        self._jobs: dict[str, CityJob] = {}
        self._futures: dict[str, Future] = {}
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="city-builder")
        self._lock = threading.RLock()

    # ------------------------------------------------------------ queries
    def path(self, slug: str) -> Path:
        return self.root / slug

    def exists(self, slug: str) -> bool:
        return TrafficService.exists(self.path(slug))

    def list(self) -> list[dict[str, Any]]:
        cities = []
        for meta_file in sorted(self.root.glob(f"*/{META_FILE}")):
            slug = meta_file.parent.name
            if not self.exists(slug):
                continue
            meta = json.loads(meta_file.read_text())
            cities.append(
                {
                    "slug": slug,
                    "name": meta.get("name", slug),
                    "display_name": meta.get("display_name"),
                    "country": meta.get("country"),
                    "country_code": (meta.get("locale") or {}).get("country_code"),
                    "region": meta.get("region") or region_from_display_name(meta),
                    "center": meta.get("center"),
                    "edges": meta.get("edges"),
                    "source": meta.get("source"),
                    "timezone": (meta.get("locale") or {}).get("timezone"),
                    "latest_mean_congestion": meta.get("latest_mean_congestion"),
                    "rush_hour_congestion": meta.get("rush_hour_congestion"),
                    "model_mae": meta.get("model_mae"),
                    "has_detail": (meta_file.parent / "context.json.gz").exists(),
                    "state": "ready",
                }
            )
        ready = {c["slug"] for c in cities}
        with self._lock:
            for job in self._jobs.values():
                if job.slug not in ready and job.state != "ready":
                    cities.append({"slug": job.slug, "name": job.query, "state": job.state, "job": job.to_dict()})
        cities.sort(key=lambda c: (c["slug"] != DEMO_SLUG, str(c["name"]).lower()))
        return cities

    def get(self, slug: str) -> TrafficService:
        with self._lock:
            if slug in self._loaded:
                self._loaded.move_to_end(slug)
                return self._loaded[slug]
        if not self.exists(slug):
            raise KeyError(slug)
        service = TrafficService.load(self.path(slug))
        service.meta.setdefault("slug", slug)
        with self._lock:
            self._loaded[slug] = service
            while len(self._loaded) > self.max_loaded:
                evicted, _ = self._loaded.popitem(last=False)
                log.info("Evicted %s from memory", evicted)
        return service

    def context(self, slug: str) -> dict[str, Any] | None:
        """The city's map detail layer (streets, water, parks, rail), if downloaded."""
        from .network.context import load_context

        with self._lock:
            if slug in self._context:
                return self._context[slug]
        ctx = load_context(self.path(slug))
        with self._lock:
            self._context[slug] = ctx
            while len(self._context) > 8:
                self._context.pop(next(iter(self._context)))
        return ctx

    def add_context(self, slug: str, radius_m: float | None = None) -> dict[str, Any]:
        """Download (or re-download) the map detail layer for an existing city."""
        from .network.context import fetch_context, save_context

        meta = json.loads((self.path(slug) / META_FILE).read_text())
        lat, lon = meta["center"]
        radius = radius_m or meta.get("radius_m") or 2500
        ctx = fetch_context(lat, lon, radius * 1.15)
        save_context(ctx, self.path(slug))
        with self._lock:
            self._context[slug] = ctx
        return ctx

    def put(self, slug: str, service: TrafficService) -> None:
        from .network.context import save_context

        service.meta["slug"] = slug
        service.save(self.path(slug))
        if getattr(service, "context", None):
            save_context(service.context, self.path(slug))
            with self._lock:
                self._context[slug] = service.context
        with self._lock:
            self._loaded[slug] = service
            self._loaded.move_to_end(slug)
            while len(self._loaded) > self.max_loaded:
                self._loaded.popitem(last=False)

    def delete(self, slug: str) -> None:
        with self._lock:
            job = self._jobs.get(slug)
            if job and job.state not in ("ready", "failed"):
                raise RuntimeError(f"{slug} is still being built")
            self._loaded.pop(slug, None)
            self._context.pop(slug, None)
            self._jobs.pop(slug, None)
        if self.path(slug).exists():
            shutil.rmtree(self.path(slug))

    # --------------------------------------------------------------- jobs
    def job(self, slug: str) -> CityJob | None:
        with self._lock:
            return self._jobs.get(slug)

    def submit(self, req: CityRequest) -> CityJob:
        slug = req.slug or slugify(req.query)
        req.slug = slug
        req.workdir = req.workdir or str(self.path(slug) / "sumo")
        with self._lock:
            existing = self._jobs.get(slug)
            if existing and existing.state not in ("ready", "failed"):
                return existing
            job = CityJob(slug=slug, query=req.query)
            self._jobs[slug] = job
            self._futures[slug] = self._executor.submit(self._run, req, job)
        return job

    def wait(self, slug: str, timeout: float | None = None) -> CityJob:
        future = self._futures.get(slug)
        if future is not None:
            future.result(timeout=timeout)
        return self._jobs[slug]

    def _run(self, req: CityRequest, job: CityJob) -> None:
        def progress(state: str, message: str, value: float) -> None:
            with self._lock:
                job.state, job.message, job.progress = state, message, value
            log.info("[%s] %s", job.slug, message)

        try:
            service = self.builder(req, progress)
            progress("saving", "Saving", 0.95)
            self.put(job.slug, service)
            progress("ready", f"Ready: {len(service.network):,} road segments", 1.0)
        except Exception as exc:  # noqa: BLE001 - report any failure to the client
            log.exception("Building %s failed", job.slug)
            with self._lock:
                job.state, job.error, job.message = "failed", str(exc), f"Failed: {exc}"
        finally:
            job.finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # --------------------------------------------------------------- demo
    def ensure_demo(self) -> None:
        if self.exists(DEMO_SLUG):
            return
        log.info("Creating the synthetic demo city")
        service = TrafficService.bootstrap_synthetic(
            meta={
                "name": "Demo grid",
                "display_name": "Synthetic demo city (Vancouver, Canada)",
                "country": "Canada",
                "center": [49.2827, -123.1207],
            }
        )
        self.put(DEMO_SLUG, service)
