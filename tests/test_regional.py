from datetime import timedelta

import numpy as np
import pandas as pd

from smart_traffic.network.synthetic import build_grid_network
from smart_traffic.regional import (
    FRI,
    SAT,
    SUN,
    THU,
    CityLocale,
    default_start,
    parse_days,
    weekend_for,
)
from smart_traffic.simulation.synthetic import generate_observations


def test_country_rules():
    assert weekend_for("sa") == (FRI, SAT)
    assert weekend_for("af") == (THU, FRI)
    assert weekend_for("de") == (SAT, SUN)
    jp = CityLocale.for_location(35.68, 139.69, "jp")
    assert (jp.driving_side, jp.speed_unit, jp.timezone) == ("left", "kph", "Asia/Tokyo")
    us = CityLocale.for_location(40.71, -74.0, "us")
    assert (us.driving_side, us.speed_unit, us.timezone) == ("right", "mph", "America/New_York")
    assert CityLocale.from_dict(jp.to_dict()) == jp


def test_parse_days():
    assert parse_days("Fri, sat") == (FRI, SAT)


def test_default_start_ends_on_last_workday():
    for weekend in [(SAT, SUN), (FRI, SAT), (THU, FRI)]:
        start = default_start(7, weekend)
        last_day = (start + timedelta(days=6)).day_of_week
        assert last_day not in weekend
        assert (last_day + 1) % 7 in weekend


def test_rush_hour_follows_local_weekend():
    net = build_grid_network(rows=4, cols=4, seed=2)
    obs = generate_observations(net, days=7, seed=2, weekend_days=(FRI, SAT))
    ts = pd.to_datetime(obs["timestamp"])
    at_five = ts.dt.hour == 17
    friday = obs[at_five & (ts.dt.day_of_week == FRI)]["congestion"].mean()
    sunday = obs[at_five & (ts.dt.day_of_week == SUN)]["congestion"].mean()
    assert sunday > friday + 0.05  # Sunday is a workday in a Fri–Sat weekend country
    assert np.isfinite(friday)
