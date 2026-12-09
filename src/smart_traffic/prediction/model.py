"""Gradient-boosted short-term congestion forecaster."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

from ..metrics import congestion_levels
from ..network.graph import RoadNetwork
from ..regional import SAT, SUN, is_weekend
from .features import FEATURE_COLUMNS, HISTORY_STEPS, build_features


@dataclass
class CongestionPredictor:
    """Predicts each edge's congestion index ``horizon_steps`` intervals ahead."""

    model: HistGradientBoostingRegressor
    horizon_steps: int
    interval_minutes: int
    metrics: dict[str, Any] = field(default_factory=dict)
    trained_at: str = ""
    weekend_days: tuple[int, ...] = (SAT, SUN)

    @property
    def horizon_minutes(self) -> int:
        return self.horizon_steps * self.interval_minutes

    # ---------------------------------------------------------------- train
    @classmethod
    def train(
        cls,
        network: RoadNetwork,
        matrix: pd.DataFrame,
        horizon_steps: int = 3,
        interval_minutes: int = 5,
        test_fraction: float = 0.2,
        weekend_days: tuple[int, ...] = (SAT, SUN),
        max_train_edges: int = 400,
        random_state: int = 0,
    ) -> CongestionPredictor:
        """Fit on the earliest ``1 - test_fraction`` of time, evaluate on the rest.

        A chronological split avoids leaking the future into training. On large
        city networks a random sample of ``max_train_edges`` edges is used for
        training rows (neighbour features still see the whole network).
        """
        edges = [e for e in matrix.columns if network.has_edge(e)]
        subset = None
        if len(edges) > max_train_edges:
            rng = np.random.default_rng(random_state)
            subset = list(rng.choice(edges, size=max_train_edges, replace=False))
        data = build_features(network, matrix, horizon_steps, weekend_days=weekend_days, edges_subset=subset).dropna(
            subset=["target"]
        )
        times = np.sort(data["timestamp"].unique())
        cutoff = times[int(len(times) * (1 - test_fraction))]
        train, test = data[data["timestamp"] < cutoff], data[data["timestamp"] >= cutoff]

        model = HistGradientBoostingRegressor(
            max_iter=300,
            learning_rate=0.08,
            max_leaf_nodes=31,
            l2_regularization=0.1,
            random_state=random_state,
        )
        model.fit(train[FEATURE_COLUMNS], train["target"])

        pred = np.clip(model.predict(test[FEATURE_COLUMNS]), 0, 1)
        y = test["target"].to_numpy()
        persistence = test["congestion"].fillna(0).to_numpy()
        mae = mean_absolute_error(y, pred)
        base_mae = mean_absolute_error(y, persistence)
        ts = pd.DatetimeIndex(test["timestamp"])
        workday = ~is_weekend(ts.day_of_week, weekend_days)
        peak = workday & np.asarray(((ts.hour >= 7) & (ts.hour < 10)) | ((ts.hour >= 16) & (ts.hour < 19)))
        hours = np.asarray(ts.hour)
        by_hour = []
        for h in range(24):
            sel = workday & (hours == h)
            if sel.any():
                by_hour.append(
                    {
                        "hour": h,
                        "mae": round(float(mean_absolute_error(y[sel], pred[sel])), 4),
                        "persistence_mae": round(float(mean_absolute_error(y[sel], persistence[sel])), 4),
                    }
                )
        metrics = {
            "mae": round(float(mae), 4),
            "rmse": round(float(np.sqrt(mean_squared_error(y, pred))), 4),
            "r2": round(float(r2_score(y, pred)), 4),
            "persistence_mae": round(float(base_mae), 4),
            "improvement_over_persistence_pct": round(float(100 * (1 - mae / base_mae)), 1) if base_mae > 0 else 0.0,
            "peak_mae": round(float(mean_absolute_error(y[peak], pred[peak])), 4) if peak.any() else None,
            "peak_persistence_mae": round(float(mean_absolute_error(y[peak], persistence[peak])), 4)
            if peak.any()
            else None,
            "level_accuracy": round(float(np.mean(congestion_levels(pred) == congestion_levels(y))), 4),
            "workday_mae_by_hour": by_hour,
            "n_train": int(len(train)),
            "n_test": int(len(test)),
        }
        return cls(
            model=model,
            horizon_steps=horizon_steps,
            interval_minutes=interval_minutes,
            metrics=metrics,
            trained_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            weekend_days=tuple(weekend_days),
        )

    # -------------------------------------------------------------- predict
    def predict_at(self, network: RoadNetwork, matrix: pd.DataFrame, at: pd.Timestamp) -> pd.DataFrame:
        """Forecast every edge using only data up to and including ``at``."""
        window = matrix.loc[:at].tail(HISTORY_STEPS)
        if window.empty:
            raise ValueError(f"No observations at or before {at}")
        weekend = tuple(getattr(self, "weekend_days", (SAT, SUN)))
        feats = build_features(network, window, self.horizon_steps, include_target=False, weekend_days=weekend)
        latest = feats[feats["timestamp"] == window.index[-1]]
        pred = np.clip(self.model.predict(latest[FEATURE_COLUMNS]), 0, 1)
        out = pd.DataFrame(
            {
                "current_congestion": latest["congestion"].to_numpy(),
                "predicted_congestion": pred.round(4),
                "level": congestion_levels(pred),
            },
            index=pd.Index(latest["edge_id"].to_numpy(), name="edge_id"),
        )
        out["change"] = (out["predicted_congestion"] - out["current_congestion"]).round(4)
        return out

    # ---------------------------------------------------------- persistence
    def save(self, path: str | Path) -> None:
        joblib.dump(self, path)

    @classmethod
    def load(cls, path: str | Path) -> CongestionPredictor:
        return joblib.load(path)

    def info(self) -> dict[str, Any]:
        return {
            "horizon_steps": self.horizon_steps,
            "horizon_minutes": self.horizon_minutes,
            "interval_minutes": self.interval_minutes,
            "trained_at": self.trained_at,
            "features": FEATURE_COLUMNS,
            "metrics": self.metrics,
        }
