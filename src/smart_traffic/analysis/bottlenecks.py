"""Bottleneck detection.

A road segment is a bottleneck when it is regularly congested *and* shows the
classic queue signature: traffic is backed up on the roads feeding it while the
roads leaving it flow freely. Network importance (betweenness centrality)
raises the score of segments whose failure affects many trips.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..network.graph import RoadNetwork, is_unnamed
from ..regional import SAT, SUN, is_weekend

CONGESTED = 0.5
QUEUE_UPSTREAM = 0.4
FREE_DOWNSTREAM = 0.3

WEIGHTS = {"peak_congestion": 0.4, "congested_share": 0.2, "queue_signature": 0.25, "centrality": 0.15}


def _is_peak(
    index: pd.DatetimeIndex, peaks: tuple[tuple[int, int], ...], weekend_days: tuple[int, ...] = (SAT, SUN)
) -> np.ndarray:
    hours = index.hour
    weekday = ~is_weekend(index.day_of_week, weekend_days)
    in_peak = np.zeros(len(index), dtype=bool)
    for start, end in peaks:
        in_peak |= (hours >= start) & (hours < end)
    return in_peak & weekday


def find_bottlenecks(
    network: RoadNetwork,
    matrix: pd.DataFrame,
    top: int = 10,
    peaks: tuple[tuple[int, int], ...] = ((7, 10), (16, 19)),
    weekend_days: tuple[int, ...] = (SAT, SUN),
    one_per_road: bool = True,
) -> pd.DataFrame:
    """Rank segments by bottleneck score.

    With ``one_per_road`` (default) only the worst segment of each named road is
    kept, so a long congested avenue shows up once instead of filling the list.
    """
    edges = [e for e in matrix.columns if network.has_edge(e)]
    c = matrix[edges].astype("float64").ffill().fillna(0.0)
    values = c.to_numpy()
    up, down = network.neighbor_matrices(edges)
    upstream = np.asarray(up @ values.T).T
    downstream = np.asarray(down @ values.T).T

    peak_rows = _is_peak(pd.DatetimeIndex(c.index), peaks, weekend_days)
    if not peak_rows.any():  # e.g. a short SUMO run: treat everything as peak
        peak_rows[:] = True

    congested = values >= CONGESTED
    queue = congested & (upstream >= QUEUE_UPSTREAM) & (downstream <= FREE_DOWNSTREAM)
    n_congested = congested.sum(axis=0)

    table = network.edge_table().loc[edges]
    result = pd.DataFrame(
        {
            "name": table["name"],
            "road_class": table["road_class"],
            "mid_lon": table["mid_lon"],
            "mid_lat": table["mid_lat"],
            "peak_congestion": values[peak_rows].mean(axis=0),
            "p90_congestion": np.quantile(values, 0.9, axis=0),
            "congested_share": congested.mean(axis=0),
            "queue_signature": np.divide(
                queue.sum(axis=0), n_congested, out=np.zeros(len(edges)), where=n_congested > 0
            ),
            "centrality": table["centrality"].to_numpy(),
        },
        index=pd.Index(edges, name="edge_id"),
    )
    result["score"] = sum(result[k] * w for k, w in WEIGHTS.items())
    result = result.sort_values("score", ascending=False)
    if one_per_road:
        named = ~result["name"].map(is_unnamed)
        result = result[~(named & result["name"].duplicated())]
    result = result.head(top)
    result.insert(0, "rank", np.arange(1, len(result) + 1))
    return result.round(4)
