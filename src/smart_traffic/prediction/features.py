"""Feature engineering for short-term congestion forecasting.

For every (timestamp, edge) we combine the edge's own recent history, the state
of its upstream and downstream neighbours (congestion propagates along the
network), local calendar features, and static road attributes.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from ..network.graph import RoadNetwork
from ..regional import SAT, SUN, is_weekend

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

MEASURES = ["congestion", "mean_speed_kph", "free_flow_kph", "flow_vph", "occupancy", "vehicle_count"]


def wide_matrices(observations: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Long observations -> one (timestamp x edge) float32 matrix per measure."""
    try:
        wide = observations.pivot(index="timestamp", columns="edge_id", values=MEASURES)
    except ValueError:  # duplicate (timestamp, edge) pairs: average them
        wide = observations.pivot_table(
            index="timestamp", columns="edge_id", values=MEASURES, aggfunc="mean", observed=True
        )
    wide = wide.sort_index()
    out = {}
    for m in MEASURES:
        frame = wide[m].astype("float32")
        frame.columns = pd.Index(frame.columns.astype(str), name="edge_id")
        out[m] = frame
    return out


def congestion_matrix(observations: pd.DataFrame) -> pd.DataFrame:
    """Wide matrix: one row per timestamp, one column per edge."""
    obs = observations[["timestamp", "edge_id", "congestion"]].copy()
    obs["edge_id"] = obs["edge_id"].astype(str)
    return obs.pivot_table(index="timestamp", columns="edge_id", values="congestion", aggfunc="mean").sort_index()


def build_features(
    network: RoadNetwork,
    matrix: pd.DataFrame,
    horizon_steps: int,
    include_target: bool = True,
    weekend_days: tuple[int, ...] = (SAT, SUN),
    edges_subset: Sequence[str] | None = None,
) -> pd.DataFrame:
    """Long feature table. Neighbour features always use the whole network;
    ``edges_subset`` only limits which edges get output rows (to bound memory)."""
    edges = [e for e in matrix.columns if network.has_edge(e)]
    c_all = matrix[edges].astype("float64")
    filled = c_all.ffill().fillna(0.0).to_numpy()
    up, down = network.neighbor_matrices(edges)
    upstream_all = np.asarray(up @ filled.T).T
    downstream_all = np.asarray(down @ filled.T).T

    if edges_subset is not None:
        pos = {e: i for i, e in enumerate(edges)}
        keep = [pos[e] for e in edges_subset if e in pos]
        out_edges = [edges[i] for i in keep]
        c = c_all.iloc[:, keep]
        upstream, downstream = upstream_all[:, keep], downstream_all[:, keep]
    else:
        out_edges, c, upstream, downstream = edges, c_all, upstream_all, downstream_all

    n_t, n_e = c.shape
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
        "is_weekend": is_weekend(idx.day_of_week, weekend_days).astype(int),
    }

    static = network.edge_table().loc[out_edges]
    out = pd.DataFrame(
        {
            "timestamp": np.repeat(idx.to_numpy(), n_e),
            "edge_id": np.tile(np.asarray(out_edges, dtype=object), n_t),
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
