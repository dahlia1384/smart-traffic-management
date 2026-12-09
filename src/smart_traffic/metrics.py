"""Congestion index and level helpers shared across the system.

The congestion index of a road segment is ``1 - observed_speed / free_flow_speed``,
clipped to ``[0, 1]``: 0 means traffic moves at free-flow speed, 1 means standstill.
"""

from __future__ import annotations

import numpy as np

LEVEL_BINS = [0.0, 0.25, 0.5, 0.75, 1.0]
LEVEL_NAMES = ["free", "moderate", "heavy", "severe"]


def congestion_index(speed, free_flow_speed):
    speed = np.asarray(speed, dtype=float)
    free_flow_speed = np.maximum(np.asarray(free_flow_speed, dtype=float), 1e-6)
    return np.clip(1.0 - speed / free_flow_speed, 0.0, 1.0)


def congestion_levels(values) -> np.ndarray:
    """Map congestion indices to level names (vectorised)."""
    values = np.nan_to_num(np.asarray(values, dtype=float), nan=0.0)
    idx = np.clip(np.digitize(values, LEVEL_BINS[1:-1], right=False), 0, len(LEVEL_NAMES) - 1)
    return np.asarray(LEVEL_NAMES, dtype=object)[idx]


def congestion_level(value: float) -> str:
    return str(congestion_levels([value])[0])
