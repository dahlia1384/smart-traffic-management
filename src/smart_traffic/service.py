"""Per-city application state: network, measurements, trained model and derived views."""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .analysis.bottlenecks import find_bottlenecks
from .analysis.corridors import Corridor, find_corridors, travel_times
from .metrics import congestion_levels
from .network.graph import RoadNetwork
from .prediction.features import MEASURES, wide_matrices
from .prediction.model import CongestionPredictor
from .regional import CityLocale, is_weekend

log = logging.getLogger(__name__)

NETWORK_FILE = "network.json"
OBSERVATIONS_FILE = "observations.parquet"
MODEL_FILE = "model.joblib"
META_FILE = "meta.json"


class TrafficService:
    """Everything the API needs for one city.

    Measurements are held as wide float32 matrices (time x edge), which is far
    smaller than the long table for city-sized networks.
    """

    def __init__(
        self,
        network: RoadNetwork,
        observations: pd.DataFrame,
        predictor: CongestionPredictor | None = None,
        interval_minutes: int = 5,
        source: str = "synthetic",
        locale: CityLocale | None = None,
        meta: dict[str, Any] | None = None,
    ):
        obs = observations[observations["edge_id"].astype(str).isin(set(network.edge_ids))]
        obs = obs.assign(timestamp=pd.to_datetime(obs["timestamp"]))
        self.network = network
        self.frames = wide_matrices(obs)
        edges = [e for e in self.frames["congestion"].columns if network.has_edge(e)]
        self.frames = {k: v[edges] for k, v in self.frames.items()}
        self.matrix = self.frames["congestion"]
        self.predictor = predictor
        self.interval_minutes = interval_minutes
        self.source = source
        self.locale = locale or CityLocale()
        self.meta: dict[str, Any] = dict(meta or {})
        self._bottlenecks: pd.DataFrame | None = None
        self._corridors: list[Corridor] | None = None
        self.context: dict[str, Any] | None = None  # map detail layer, set while building
        self._lock = threading.Lock()

    # -------------------------------------------------------------- time
    @property
    def timestamps(self) -> pd.DatetimeIndex:
        return pd.DatetimeIndex(self.matrix.index)

    def resolve_timestamp(self, at: str | pd.Timestamp | None) -> pd.Timestamp:
        """Latest timestamp at or before ``at`` (default: the most recent one)."""
        ts = self.timestamps
        if at is None or at == "":
            return ts[-1]
        pos = ts.searchsorted(pd.Timestamp(at), side="right") - 1
        return ts[max(pos, 0)]

    # ------------------------------------------------------------- views
    def snapshot(self, at: str | pd.Timestamp | None = None) -> tuple[pd.Timestamp, pd.DataFrame]:
        ts = self.resolve_timestamp(at)
        out = pd.DataFrame({m: self.frames[m].loc[ts] for m in MEASURES})
        out.index.name = "edge_id"
        out["vehicle_count"] = out["vehicle_count"].round()
        out["level"] = congestion_levels(out["congestion"].to_numpy())
        return ts, out

    def forecast(self, at: str | pd.Timestamp | None = None) -> tuple[pd.Timestamp, pd.DataFrame]:
        if self.predictor is None:
            raise RuntimeError("No trained model; run `smart-traffic train` or POST .../model/retrain")
        ts = self.resolve_timestamp(at)
        return ts, self.predictor.predict_at(self.network, self.matrix, ts)

    def bottlenecks(self, top: int = 10) -> pd.DataFrame:
        with self._lock:
            if self._bottlenecks is None or len(self._bottlenecks) < top:
                self._bottlenecks = find_bottlenecks(
                    self.network, self.matrix, top=max(top, 25), weekend_days=self.locale.weekend_days
                )
            return self._bottlenecks.head(top)

    def corridors(
        self, at: str | pd.Timestamp | None = None, mode: str = "observed"
    ) -> tuple[pd.Timestamp, list[dict]]:
        """Travel times along the main highways, observed or forecast."""
        with self._lock:
            if self._corridors is None:
                self._corridors = find_corridors(self.network)
        free = self.frames["free_flow_kph"]
        if mode == "forecast":
            ts, pred = self.forecast(at)
            free_now = free.loc[ts]
            speed = free_now.reindex(pred.index) * (1 - pred["predicted_congestion"].clip(0, 0.97))
            ts = ts + pd.Timedelta(minutes=self.predictor.horizon_minutes)
        else:
            ts = self.resolve_timestamp(at)
            free_now = free.loc[ts]
            speed = self.frames["mean_speed_kph"].loc[ts]
        return ts, travel_times(self._corridors, speed, free_now)

    def edge_timeseries(self, edge_id: str, end: str | None = None, hours: float = 24) -> pd.DataFrame:
        if edge_id not in self.matrix.columns:
            raise KeyError(edge_id)
        end_ts = self.resolve_timestamp(end)
        start_ts = end_ts - pd.Timedelta(hours=hours)
        window = slice(start_ts + pd.Timedelta(seconds=1), end_ts)
        df = pd.DataFrame(
            {m: self.frames[m].loc[window, edge_id] for m in ("congestion", "mean_speed_kph", "flow_vph")}
        )
        df.index.name = "timestamp"
        return df.reset_index()

    def citywide(self, end: str | None = None, hours: float | None = 24) -> pd.Series:
        """Network-wide congestion over time, weighted by lane-kilometres."""
        table = self.network.edge_table().reindex(self.matrix.columns)
        weights = (table["length_m"] * table["lanes"]).to_numpy()
        values = self.matrix.ffill().fillna(0).to_numpy(dtype="float64")
        series = pd.Series(values @ weights / weights.sum(), index=self.matrix.index)
        if hours is not None:
            end_ts = self.resolve_timestamp(end)
            series = series[(series.index > end_ts - pd.Timedelta(hours=hours)) & (series.index <= end_ts)]
        return series.round(4)

    def rush_hour_congestion(self) -> float:
        """Mean citywide congestion over local workday rush hours (7-10 and 16-19)."""
        series = self.citywide(hours=None)
        idx = pd.DatetimeIndex(series.index)
        workday = ~is_weekend(idx.day_of_week, self.locale.weekend_days)
        peak = workday & (((idx.hour >= 7) & (idx.hour < 10)) | ((idx.hour >= 16) & (idx.hour < 19)))
        return round(float(series[peak].mean()), 4) if peak.any() else round(float(series.mean()), 4)

    def summary(self) -> dict[str, Any]:
        ts = self.timestamps
        latest_ts, latest = self.snapshot()
        min_lon, min_lat, max_lon, max_lat = self.network.bounds()
        table = self.network.edge_table()
        return {
            "city": {k: self.meta.get(k) for k in ("slug", "name", "display_name", "country", "center")},
            "locale": self.locale.to_dict(),
            "network": {
                "name": self.network.name,
                "source": self.source,
                "edges": len(self.network),
                "intersections": self.network.graph.number_of_nodes(),
                "lane_km": round(float((table["length_m"] * table["lanes"]).sum() / 1000), 1),
                "bounds": [min_lon, min_lat, max_lon, max_lat],
                "road_classes": table["road_class"].value_counts().to_dict(),
            },
            "observations": {
                "rows": int(self.matrix.size),
                "start": ts[0].isoformat(),
                "end": ts[-1].isoformat(),
                "interval_minutes": self.interval_minutes,
                "timestamps": int(len(ts)),
            },
            "latest": {
                "timestamp": latest_ts.isoformat(),
                "mean_congestion": round(float(latest["congestion"].mean()), 4),
                "levels": latest["level"].value_counts().to_dict(),
            },
            "model": self.predictor.info() if self.predictor else None,
        }

    # ---------------------------------------------------------- training
    def retrain(self, horizon_steps: int = 3) -> CongestionPredictor:
        predictor = CongestionPredictor.train(
            self.network,
            self.matrix,
            horizon_steps=horizon_steps,
            interval_minutes=self.interval_minutes,
            weekend_days=self.locale.weekend_days,
        )
        self.predictor = predictor
        return predictor

    # ------------------------------------------------------- persistence
    def to_long(self) -> pd.DataFrame:
        """Wide matrices -> the long interchange schema used on disk."""
        idx = self.matrix.index
        edges = list(self.matrix.columns)
        n_t, n_e = self.matrix.shape
        data: dict[str, Any] = {
            "timestamp": np.repeat(idx.to_numpy(), n_e),
            "edge_id": pd.Categorical.from_codes(np.tile(np.arange(n_e), n_t), categories=edges),
        }
        for m in MEASURES:
            data[m] = self.frames[m].to_numpy().ravel()
        return pd.DataFrame(data)

    def save(self, data_dir: str | Path) -> None:
        data_dir = Path(data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        self.network.save(data_dir / NETWORK_FILE)
        self.to_long().to_parquet(data_dir / OBSERVATIONS_FILE, index=False)
        if self.predictor is not None:
            self.predictor.save(data_dir / MODEL_FILE)
        _, latest = self.snapshot()
        lon0, lat0, lon1, lat1 = self.network.bounds()
        meta = {
            **self.meta,
            "interval_minutes": self.interval_minutes,
            "source": self.source,
            "locale": self.locale.to_dict(),
            "edges": len(self.network),
            "bounds": [lon0, lat0, lon1, lat1],
            "center": self.meta.get("center") or [(lat0 + lat1) / 2, (lon0 + lon1) / 2],
            "latest_mean_congestion": round(float(latest["congestion"].mean()), 4),
            "rush_hour_congestion": self.rush_hour_congestion(),
            "model_mae": self.predictor.metrics.get("mae") if self.predictor else None,
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        self.meta = meta
        (data_dir / META_FILE).write_text(json.dumps(meta, indent=2, ensure_ascii=False))

    @staticmethod
    def exists(data_dir: str | Path) -> bool:
        d = Path(data_dir)
        return (d / NETWORK_FILE).exists() and (d / OBSERVATIONS_FILE).exists()

    @classmethod
    def load(cls, data_dir: str | Path) -> TrafficService:
        d = Path(data_dir)
        meta = json.loads((d / META_FILE).read_text()) if (d / META_FILE).exists() else {}
        predictor = CongestionPredictor.load(d / MODEL_FILE) if (d / MODEL_FILE).exists() else None
        return cls(
            RoadNetwork.load(d / NETWORK_FILE),
            pd.read_parquet(d / OBSERVATIONS_FILE),
            predictor,
            interval_minutes=int(meta.get("interval_minutes", 5)),
            source=meta.get("source", "unknown"),
            locale=CityLocale.from_dict(meta.get("locale")),
            meta=meta,
        )

    @classmethod
    def bootstrap_synthetic(
        cls,
        rows: int = 8,
        cols: int = 8,
        days: int = 14,
        interval_minutes: int = 5,
        horizon_steps: int = 3,
        seed: int = 0,
        network: RoadNetwork | None = None,
        source: str = "synthetic",
        locale: CityLocale | None = None,
        meta: dict[str, Any] | None = None,
    ) -> TrafficService:
        from .network.synthetic import build_grid_network
        from .simulation.synthetic import generate_observations

        locale = locale or CityLocale(country_code="ca", timezone="America/Vancouver")
        network = network or build_grid_network(rows=rows, cols=cols, seed=seed, driving_side=locale.driving_side)
        obs = generate_observations(
            network, days=days, interval_minutes=interval_minutes, seed=seed, weekend_days=locale.weekend_days
        )
        service = cls(network, obs, interval_minutes=interval_minutes, source=source, locale=locale, meta=meta)
        service.retrain(horizon_steps)
        return service


def records(df: pd.DataFrame) -> list[dict[str, Any]]:
    """DataFrame -> JSON-safe list of dicts (NaN -> None, timestamps -> ISO)."""
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[col]):
            out[col] = out[col].dt.strftime("%Y-%m-%dT%H:%M:%S")
    out = out.astype(object).where(pd.notna(out), None)
    rows = []
    for r in out.to_dict(orient="records"):
        row = {}
        for k, v in r.items():
            if isinstance(v, np.generic):
                v = v.item()
            if isinstance(v, float):
                v = round(v, 4)
            row[k] = v
        rows.append(row)
    return rows
