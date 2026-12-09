"""Runtime settings, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    interval_minutes: int = 5
    horizon_steps: int = 3  # 3 x 5 min = 15 minutes ahead


def get_settings() -> Settings:
    return Settings(
        data_dir=Path(os.environ.get("SMART_TRAFFIC_DATA_DIR", "data")).resolve(),
        interval_minutes=int(os.environ.get("SMART_TRAFFIC_INTERVAL_MINUTES", "5")),
        horizon_steps=int(os.environ.get("SMART_TRAFFIC_HORIZON_STEPS", "3")),
    )
