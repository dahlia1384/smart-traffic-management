"""Application state: network, observations, trained model and derived views."""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .analysis.bottlenecks import find_bottlenecks
from .metrics import congestion_levels
from .network.graph import RoadNetwork
from .prediction.features import congestion_matrix
from .prediction.model import CongestionPredictor

log = logging.getLogger(__name__)

NETWORK_FILE = "network.json"
OBSERVATIONS_FILE = "observations.parquet"
MODEL_FILE = "model.joblib"
META_FILE = "meta.json"


class TrafficService:
    def __init__(
        self,
        network: RoadNetwork,
        observations: pd.DataFrame,
        predictor: CongestionPredictor | None = None,
        interval_minutes: int = 5,
        source: str = "synthetic",
    ):
        obs = observations[observations["edge_id"].isin(network.edge_ids)].copy()
        obs["timestamp"] = pd.to_datetime(obs["timestamp"])
        self.network = network
        self.observations = obs.sort_values(["timestamp", "edge_id"]).reset_index(drop=True)
        self.by_time = self.observations.set_index("timestamp").sort_index()
        self.matrix = congestion_matrix(self.observations)
        self.predictor = predictor
        self.interval_minutes = interval_minutes
        self.source = source
        self._bottlenecks: pd.DataFrame | None = None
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
        rows = self.by_time.loc[[ts]].set_index("edge_id")
        cols = ["congestion", "mean_speed_kph", "free_flow_kph", "flow_vph", "occupancy", "vehicle_count"]
        out = rows[cols].copy()
        out["level"] = congestion_levels(out["congestion"].to_numpy())
        return ts, out

    def forecast(self, at: str | pd.Timestamp | None = None) -> tuple[pd.Timestamp, pd.DataFrame]:
        if self.predictor is None:
            raise RuntimeError("No trained model; run `smart-traffic train` or POST /api/model/retrain")
        ts = self.resolve_timestamp(at)
        return ts, self.predictor.predict_at(self.network, self.matrix, ts)

    def bottlenecks(self, top: int = 10) -> pd.DataFrame:
        with self._lock:
            if self._bottlenecks is None or len(self._bottlenecks) < top:
                self._bottlenecks = find_bottlenecks(self.network, self.matrix, top=max(top, 25))
            return self._bottlenecks.head(top)

    def edge_timeseries(self, edge_id: str, end: str | None = None, hours: float = 24) -> pd.DataFrame:
        if not self.network.has_edge(edge_id):
            raise KeyError(edge_id)
        end_ts = self.resolve_timestamp(end)
        start_ts = end_ts - pd.Timedelta(hours=hours)
        rows = self.observations[self.observations["edge_id"] == edge_id]
        rows = rows[(rows["timestamp"] > start_ts) & (rows["timestamp"] <= end_ts)]
        return rows[["timestamp", "congestion", "mean_speed_kph", "flow_vph"]]

    def citywide(self, end: str | None = None, hours: float | None = 24) -> pd.Series:
        """Network-wide congestion over time, weighted by lane-kilometres."""
        table = self.network.edge_table().reindex(self.matrix.columns)
        weights = (table["length_m"] * table["lanes"]).to_numpy()
        values = self.matrix.ffill().fillna(0).to_numpy()
        series = pd.Series(values @ weights / weights.sum(), index=self.matrix.index)
        if hours is not None:
            end_ts = self.resolve_timestamp(end)
            series = series[(series.index > end_ts - pd.Timedelta(hours=hours)) & (series.index <= end_ts)]
        return series.round(4)

    def summary(self) -> dict[str, Any]:
        ts = self.timestamps
        latest_ts, latest = self.snapshot()
        min_lon, min_lat, max_lon, max_lat = self.network.bounds()
        return {
            "network": {
                "name": self.network.name,
                "source": self.source,
                "edges": len(self.network),
                "intersections": self.network.graph.number_of_nodes(),
                "lane_km": round(float((self.network.edge_table().eval("length_m * lanes")).sum() / 1000), 1),
                "bounds": [min_lon, min_lat, max_lon, max_lat],
            },
            "observations": {
                "rows": int(len(self.observations)),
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
            self.network, self.matrix, horizon_steps=horizon_steps, interval_minutes=self.interval_minutes
        )
        self.predictor = predictor
        return predictor

    # ------------------------------------------------------- persistence
    def save(self, data_dir: str | Path) -> None:
        data_dir = Path(data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        self.network.save(data_dir / NETWORK_FILE)
        self.observations.to_parquet(data_dir / OBSERVATIONS_FILE, index=False)
        if self.predictor is not None:
            self.predictor.save(data_dir / MODEL_FILE)
        (data_dir / META_FILE).write_text(
            json.dumps({"interval_minutes": self.interval_minutes, "source": self.source}, indent=2)
        )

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
    ) -> TrafficService:
        from .network.synthetic import build_grid_network
        from .simulation.synthetic import generate_observations

        network = network or build_grid_network(rows=rows, cols=cols, seed=seed)
        obs = generate_observations(network, days=days, interval_minutes=interval_minutes, seed=seed)
        service = cls(network, obs, interval_minutes=interval_minutes, source=source)
        service.retrain(horizon_steps)
        return service

    @classmethod
    def load_or_bootstrap(cls, data_dir: str | Path) -> TrafficService:
        if cls.exists(data_dir):
            log.info("Loading data from %s", data_dir)
            return cls.load(data_dir)
        log.info("No data in %s; generating a synthetic city and training a model", data_dir)
        service = cls.bootstrap_synthetic()
        service.save(data_dir)
        return service


def records(df: pd.DataFrame) -> list[dict[str, Any]]:
    """DataFrame -> JSON-safe list of dicts (NaN -> None, timestamps -> ISO)."""
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[col]):
            out[col] = out[col].dt.strftime("%Y-%m-%dT%H:%M:%S")
    out = out.astype(object).where(pd.notna(out), None)
    return [{k: (v.item() if isinstance(v, np.generic) else v) for k, v in r.items()}
            for r in out.to_dict(orient="records")]
