"""Synthetic traffic observations for any :class:`RoadNetwork`.

Demand follows a realistic weekday/weekend profile with morning and evening
peaks, is concentrated on high-centrality roads, and is perturbed by
autocorrelated noise and random incidents that spill back upstream. Speeds come
from a BPR-style volume-delay function, so the output looks like loop-detector
or probe data and uses the same schema as the SUMO simulation output.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..metrics import congestion_index
from ..network.graph import RoadNetwork
from ..regional import SAT, SUN, default_start, is_weekend

# BPR volume-delay parameters, calibrated for signalised urban roads.
BPR_ALPHA = 1.0
BPR_BETA = 4.0
JAM_DENSITY_VEH_PER_KM_LANE = 150.0

# Extra demand relative to capacity by road class (arterials attract through traffic).
CLASS_DEMAND_BIAS = {"motorway": 0.1, "trunk": 0.1, "primary": 0.12, "secondary": 0.02, "residential": -0.08}

OBSERVATION_COLUMNS = [
    "timestamp",
    "edge_id",
    "mean_speed_kph",
    "free_flow_kph",
    "congestion",
    "occupancy",
    "flow_vph",
    "vehicle_count",
]


def demand_profile(timestamps: pd.DatetimeIndex, weekend_days: tuple[int, ...] = (SAT, SUN)) -> np.ndarray:
    """Relative network demand (roughly 0.1 - 1.1) for each timestamp, in local time."""
    h = np.asarray(timestamps.hour + timestamps.minute / 60.0, dtype=float)
    weekday = ~is_weekend(timestamps.day_of_week, weekend_days)
    wk = (
        0.12
        + 0.28 * np.exp(-(((h - 13.0) / 4.0) ** 2))
        + 0.72 * np.exp(-(((h - 8.25) / 1.1) ** 2))
        + 0.82 * np.exp(-(((h - 17.5) / 1.4) ** 2))
    )
    we = 0.10 + 0.55 * np.exp(-(((h - 14.0) / 3.5) ** 2))
    return np.where(weekday, wk, we)


def generate_observations(
    network: RoadNetwork,
    days: int = 7,
    interval_minutes: int = 5,
    start: str | pd.Timestamp | None = None,
    incidents_per_day: float = 3.0,
    weekend_days: tuple[int, ...] = (SAT, SUN),
    seed: int = 0,
) -> pd.DataFrame:
    """Simulate ``days`` of measurements. ``start`` defaults to a date that makes
    the series end on the last workday of a week (given ``weekend_days``)."""
    if start is None:
        start = default_start(days, weekend_days)
    rng = np.random.default_rng(seed)
    table = network.edge_table()
    edges = table.index.to_numpy()
    n_edges = len(edges)

    timestamps = pd.date_range(
        pd.Timestamp(start), periods=int(days * 24 * 60 / interval_minutes), freq=f"{interval_minutes}min"
    )
    n_t = len(timestamps)

    # --- per-edge demand factor: busy roads are central arterials ---------
    class_bias = table["road_class"].map(CLASS_DEMAND_BIAS).fillna(0.0)
    factor = (
        0.55
        + 0.75 * np.sqrt(table["centrality"].to_numpy())
        + class_bias.to_numpy()
        + rng.normal(0, 0.05, n_edges)
    ).clip(0.15, 1.5)

    # --- volume / capacity ratio over time ----------------------------------
    profile = demand_profile(timestamps, weekend_days)
    eps = np.zeros((n_t, n_edges))
    shocks = rng.normal(0, 0.05, (n_t, n_edges))
    for t in range(1, n_t):  # AR(1) noise gives realistic persistence
        eps[t] = 0.9 * eps[t - 1] + shocks[t]
    daily = rng.normal(1.0, 0.06, days)  # some days are simply busier
    day_idx = np.minimum(np.arange(n_t) // int(24 * 60 / interval_minutes), days - 1)
    vc = profile[:, None] * factor[None, :] * daily[day_idx, None] * (1.0 + eps)

    # --- incidents: capacity drop on one edge, spillback upstream ----------
    up, down = network.neighbor_matrices(list(edges))
    n_incidents = rng.poisson(incidents_per_day * days)
    weights = factor / factor.sum()
    for _ in range(n_incidents):
        e = rng.choice(n_edges, p=weights)
        t0 = rng.integers(0, n_t)
        dur = int(rng.integers(6, 19))
        sl = slice(t0, min(n_t, t0 + dur))
        vc[sl, e] /= rng.uniform(0.4, 0.6)
        upstream = up[e].indices
        downstream = down[e].indices
        vc[min(n_t, t0 + 1) : min(n_t, t0 + dur + 2), upstream] *= 1.3
        vc[sl, downstream] *= 0.85

    vc = np.clip(vc, 0.0, 2.0)

    # --- traffic flow model ---------------------------------------------------
    free_flow = (table["speed_limit_kph"].to_numpy() * 0.92)[None, :]
    speed = free_flow / (1.0 + BPR_ALPHA * vc**BPR_BETA)
    speed = np.clip(speed * rng.normal(1.0, 0.02, speed.shape), 2.0, None)
    congestion = congestion_index(speed, free_flow)

    capacity = table["capacity_vph"].to_numpy()[None, :]
    lanes = table["lanes"].to_numpy()[None, :]
    breakdown = np.where(vc <= 1.0, vc, np.maximum(0.6, 1.0 - 0.4 * (vc - 1.0)))
    flow = capacity * breakdown
    density = flow / lanes / speed
    occupancy = np.clip(density / JAM_DENSITY_VEH_PER_KM_LANE, 0.0, 1.0)
    count = np.round(flow * interval_minutes / 60.0).astype(int)

    return pd.DataFrame(
        {
            "timestamp": np.repeat(timestamps.to_numpy(), n_edges),
            "edge_id": pd.Categorical.from_codes(np.tile(np.arange(n_edges), n_t), categories=edges),
            "mean_speed_kph": speed.ravel().round(2),
            "free_flow_kph": np.broadcast_to(free_flow, speed.shape).ravel().round(2),
            "congestion": congestion.ravel().round(4),
            "occupancy": occupancy.ravel().round(4),
            "flow_vph": flow.ravel().round(1),
            "vehicle_count": count.ravel(),
        }
    )
