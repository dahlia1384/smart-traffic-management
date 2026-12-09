import pytest

from smart_traffic.network.synthetic import build_grid_network
from smart_traffic.prediction.features import congestion_matrix
from smart_traffic.service import TrafficService
from smart_traffic.simulation.synthetic import generate_observations


@pytest.fixture(scope="session")
def network():
    return build_grid_network(rows=5, cols=5, seed=1)


@pytest.fixture(scope="session")
def observations(network):
    return generate_observations(network, days=5, seed=1)


@pytest.fixture(scope="session")
def matrix(observations):
    return congestion_matrix(observations)


@pytest.fixture(scope="session")
def service(network, observations):
    s = TrafficService(network, observations, meta={"name": "Test grid"})
    s.retrain(horizon_steps=3)
    return s
