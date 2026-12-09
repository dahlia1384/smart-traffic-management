"""Feature engineering for short-term congestion forecasting.

For every (timestamp, edge) we combine the edge's own recent history, the state
of its upstream and downstream neighbours (congestion propagates along the
network), calendar features, and static road attributes.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..network.graph import RoadNetwork

FEATURE_COLUMNS = [
    "congestion",
    "lag_1",
    "lag_2",
    "lag_3",
    "delta_1",
    "roll_mean_6",
    "roll_max_6",
    "upstream_mean",
    "upstream_lag_1",
    "downstream_mean",
    "hour_sin",
    "hour_cos",
    "dow",
    "is_weekend",
    "lanes",
    "speed_limit_kph",
    "length_m",
    "centrality",
]

# How many past intervals the features look at (lags + rolling windows).
HISTORY_STEPS = 7


def congestion_matrix(observations: pd.DataFrame) -> pd.DataFrame:
    """Wide matrix: one row per timestamp, one column per edge."""
    return observations.pivot_table(
        index="timestamp", columns="edge_id", values="congestion", aggfunc="mean"
    ).sort_index()


def build_features(
    network: RoadNetwork,
    matrix: pd.DataFrame,
    horizon_steps: int,
    include_target: bool = True,
) -> pd.DataFrame:
    edges = [e for e in matrix.columns if network.has_edge(e)]
    c = matrix[edges]
    n_t, n_e = c.shape
    filled = c.ffill().fillna(0.0).to_numpy()

    up, down = network.neighbor_matrices(edges)
    upstream = np.asarray(up @ filled.T).T
    downstream = np.asarray(down @ filled.T).T
    upstream_lag = np.vstack([np.full((1, n_e), np.nan), upstream[:-1]]) if n_t else upstream

    roll = c.rolling(6, min_periods=1)
    feats: dict[str, np.ndarray] = {
        "congestion": c.to_numpy(),
        "lag_1": c.shift(1).to_numpy(),
        "lag_2": c.shift(2).to_numpy(),
        "lag_3": c.shift(3).to_numpy(),
        "delta_1": (c - c.shift(1)).to_numpy(),
        "roll_mean_6": roll.mean().to_numpy(),
        "roll_max_6": roll.max().to_numpy(),
        "upstream_mean": upstream,
        "upstream_lag_1": upstream_lag,
        "downstream_mean": downstream,
    }

    idx = pd.DatetimeIndex(c.index)
    hour = idx.hour + idx.minute / 60.0
    per_time = {
        "hour_sin": np.sin(2 * np.pi * hour / 24),
        "hour_cos": np.cos(2 * np.pi * hour / 24),
        "dow": idx.day_of_week.to_numpy(),
        "is_weekend": (idx.day_of_week >= 5).astype(int),
    }

    static = network.edge_table().loc[edges]
    out = pd.DataFrame(
        {
            "timestamp": np.repeat(idx.to_numpy(), n_e),
            "edge_id": np.tile(np.asarray(edges, dtype=object), n_t),
        }
    )
    for name, m in feats.items():
        out[name] = m.ravel()
    for name, v in per_time.items():
        out[name] = np.repeat(np.asarray(v, dtype=float), n_e)
    for name in ("lanes", "speed_limit_kph", "length_m", "centrality"):
        out[name] = np.tile(static[name].to_numpy(dtype=float), n_t)
    if include_target:
        out["target"] = c.shift(-horizon_steps).to_numpy().ravel()
    return out
