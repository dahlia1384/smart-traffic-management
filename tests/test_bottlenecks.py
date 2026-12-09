from smart_traffic.analysis.bottlenecks import find_bottlenecks


def test_bottlenecks_ranked(network, matrix):
    top = find_bottlenecks(network, matrix, top=5)
    assert len(top) == 5
    assert list(top["rank"]) == [1, 2, 3, 4, 5]
    assert top["score"].is_monotonic_decreasing
    assert top["score"].between(0, 1).all()


def test_bottlenecks_favour_arterials(network, matrix):
    top = find_bottlenecks(network, matrix, top=10)
    assert (top["road_class"] != "residential").sum() >= 5


def test_one_bottleneck_per_road(network, matrix):
    distinct = find_bottlenecks(network, matrix, top=8)
    assert distinct["name"].is_unique
    every_segment = find_bottlenecks(network, matrix, top=8, one_per_road=False)
    assert not every_segment["name"].is_unique  # grid avenues have many segments
