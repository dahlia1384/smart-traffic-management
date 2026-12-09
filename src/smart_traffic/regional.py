"""Per-country conventions that change how traffic behaves and how it is shown.

* **Weekend days** decide when rush hours happen (Fri–Sat in much of the Middle East).
* **Driving side** decides which side of the centre line each direction is drawn on.
* **Speed unit** decides whether the dashboard shows km/h or mph.
* **Time zone** labels timestamps with the city's local time.

The country tables are a best-effort snapshot of common practice; override weekend
days per city with ``--weekend fri,sat`` when you know better.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd

MON, TUE, WED, THU, FRI, SAT, SUN = range(7)
DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

FRI_SAT_WEEKEND = {
    "bh",
    "bd",
    "dz",
    "eg",
    "il",
    "iq",
    "jo",
    "kw",
    "ly",
    "mv",
    "om",
    "qa",
    "sa",
    "sd",
    "sy",
    "ye",
}
THU_FRI_WEEKEND = {"af"}
FRI_ONLY_WEEKEND = {"ir"}

LEFT_HAND_TRAFFIC = {
    "ag",
    "ai",
    "au",
    "bb",
    "bd",
    "bm",
    "bn",
    "bs",
    "bt",
    "bw",
    "ck",
    "cy",
    "dm",
    "fj",
    "fk",
    "gb",
    "gd",
    "gg",
    "gy",
    "hk",
    "id",
    "ie",
    "im",
    "in",
    "je",
    "jm",
    "jp",
    "ke",
    "ki",
    "kn",
    "ky",
    "lc",
    "lk",
    "ls",
    "mo",
    "ms",
    "mt",
    "mu",
    "mv",
    "mw",
    "my",
    "mz",
    "na",
    "np",
    "nr",
    "nz",
    "pg",
    "pk",
    "sb",
    "sc",
    "sg",
    "sh",
    "sr",
    "sz",
    "tc",
    "th",
    "tl",
    "to",
    "tt",
    "tv",
    "tz",
    "ug",
    "vc",
    "vg",
    "ws",
    "za",
    "zm",
    "zw",
}
MPH_COUNTRIES = {
    "ag",
    "ai",
    "as",
    "bs",
    "bz",
    "dm",
    "fk",
    "gb",
    "gd",
    "gg",
    "gu",
    "im",
    "je",
    "kn",
    "ky",
    "lc",
    "lr",
    "mm",
    "mp",
    "ms",
    "pr",
    "tc",
    "us",
    "vc",
    "vg",
    "vi",
    "ws",
}


def weekend_for(country_code: str | None) -> tuple[int, ...]:
    cc = (country_code or "").lower()
    if cc in FRI_SAT_WEEKEND:
        return (FRI, SAT)
    if cc in THU_FRI_WEEKEND:
        return (THU, FRI)
    if cc in FRI_ONLY_WEEKEND:
        return (FRI,)
    return (SAT, SUN)


def parse_days(text: str) -> tuple[int, ...]:
    """``"fri,sat"`` -> ``(4, 5)``."""
    days = []
    for part in text.split(","):
        part = part.strip().lower()[:3]
        if part not in DAY_NAMES:
            raise ValueError(f"Unknown day {part!r}; use mon,tue,wed,thu,fri,sat,sun")
        days.append(DAY_NAMES.index(part))
    return tuple(sorted(set(days)))


def is_weekend(day_of_week, weekend_days: tuple[int, ...]) -> np.ndarray:
    return np.isin(np.asarray(day_of_week), list(weekend_days))


@lru_cache(maxsize=1)
def _tz_finder():
    try:
        from timezonefinder import TimezoneFinder

        return TimezoneFinder()
    except ImportError:  # pragma: no cover
        return None


def timezone_at(lat: float, lon: float) -> str:
    finder = _tz_finder()
    tz = finder.timezone_at(lng=lon, lat=lat) if finder else None
    return tz or "UTC"


@dataclass(frozen=True)
class CityLocale:
    country_code: str = ""
    timezone: str = "UTC"
    weekend_days: tuple[int, ...] = (SAT, SUN)
    driving_side: str = "right"
    speed_unit: str = "kph"

    @classmethod
    def for_location(
        cls, lat: float, lon: float, country_code: str = "", weekend_days: tuple[int, ...] | None = None
    ) -> CityLocale:
        cc = country_code.lower()
        return cls(
            country_code=cc,
            timezone=timezone_at(lat, lon),
            weekend_days=tuple(weekend_days) if weekend_days else weekend_for(cc),
            driving_side="left" if cc in LEFT_HAND_TRAFFIC else "right",
            speed_unit="mph" if cc in MPH_COUNTRIES else "kph",
        )

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["weekend_days"] = list(self.weekend_days)
        d["weekend_names"] = [DAY_NAMES[i] for i in self.weekend_days]
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> CityLocale:
        if not d:
            return cls()
        return cls(
            country_code=d.get("country_code", ""),
            timezone=d.get("timezone", "UTC"),
            weekend_days=tuple(d.get("weekend_days", (SAT, SUN))),
            driving_side=d.get("driving_side", "right"),
            speed_unit=d.get("speed_unit", "kph"),
        )


def default_start(days: int, weekend_days: tuple[int, ...], anchor: date = date(2026, 1, 5)) -> pd.Timestamp:
    """Start date so that a ``days``-long dataset ends on the last workday of a week.

    The model is evaluated on the final ~20% of time, so ending on workdays keeps
    rush hours in the test set whatever the local weekend is.
    """
    weekend = set(weekend_days)
    d = anchor
    for _ in range(14):
        if d.weekday() not in weekend and (d + timedelta(days=1)).weekday() in weekend:
            break
        d += timedelta(days=1)
    return pd.Timestamp(d + timedelta(days=1) - timedelta(days=days))


def first_workday_morning(weekend_days: tuple[int, ...], hour: int = 6) -> pd.Timestamp:
    d = date(2026, 1, 5)
    while d.weekday() in set(weekend_days):
        d += timedelta(days=1)
    return pd.Timestamp(d) + pd.Timedelta(hours=hour)
