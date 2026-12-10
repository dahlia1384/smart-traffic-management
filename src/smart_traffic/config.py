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


def on_serverless() -> bool:
    """True on Vercel (or AWS Lambda): read-only disk apart from /tmp, no long background jobs."""
    return bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))


def get_settings() -> Settings:
    default_dir = "/tmp/smart-traffic" if on_serverless() else "data"
    return Settings(
        data_dir=Path(os.environ.get("SMART_TRAFFIC_DATA_DIR", default_dir)).resolve(),
        interval_minutes=int(os.environ.get("SMART_TRAFFIC_INTERVAL_MINUTES", "5")),
        horizon_steps=int(os.environ.get("SMART_TRAFFIC_HORIZON_STEPS", "3")),
    )
