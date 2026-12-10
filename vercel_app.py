"""Vercel entrypoint: the FastAPI app, with ``src/`` importable.

Vercel's filesystem is read-only apart from ``/tmp``, so cities are stored
there (see ``smart_traffic.config``). Each instance builds the synthetic demo
city on its first request; cities don't persist between instances.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from smart_traffic.api.app import app  # noqa: E402

__all__ = ["app"]
