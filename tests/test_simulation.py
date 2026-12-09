import pandas as pd

from smart_traffic.simulation.synthetic import OBSERVATION_COLUMNS


def test_schema_and_ranges(network, observations):
    assert list(observations.columns) == OBSERVATION_COLUMNS
    assert len(observations) == 5 * 288 * len(network)
    assert observations["congestion"].between(0, 1).all()
    assert (observations["mean_speed_kph"] <= observations["free_flow_kph"] * 1.1).all()


def test_rush_hour_is_worse_than_night(observations):
    ts = pd.to_datetime(observations["timestamp"])
    weekday = ts.dt.day_of_week < 5
    rush = observations[weekday & (ts.dt.hour == 17)]["congestion"].mean()
    night = observations[weekday & (ts.dt.hour == 3)]["congestion"].mean()
    assert rush > night + 0.1
