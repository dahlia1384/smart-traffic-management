"""SUMO integration tests; skipped unless SUMO is installed."""

import pytest

from smart_traffic.simulation import sumo

pytestmark = pytest.mark.skipif(not sumo.sumo_available(), reason="SUMO not installed")


def test_sumo_binaries_resolve():
    assert sumo.sumo_binary("sumo")
    assert sumo.sumo_binary("netconvert")
