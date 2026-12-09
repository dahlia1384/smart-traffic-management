"""OSM parsing, using a tiny hand-made Overpass response (no network access)."""

from smart_traffic.network.overpass import network_from_overpass

#   1 ---- 2 ---- 3      way 10: two-way primary 1-2-3 (lanes=4)
#          |             way 11: two-way secondary 4-2-5 crossing at node 2
#   4 -----+             way 12: one-way tertiary 3 -> 6
#          5     6
NODES = {1: (0.000, 0.0), 2: (0.001, 0.0), 3: (0.002, 0.0), 4: (0.001, 0.001), 5: (0.001, -0.001), 6: (0.003, 0.0)}
DATA = {
    "elements": [
        *[{"type": "node", "id": i, "lon": lon, "lat": lat} for i, (lon, lat) in NODES.items()],
        {"type": "way", "id": 10, "nodes": [1, 2, 3], "tags": {"highway": "primary", "name": "Main St", "lanes": "4"}},
        {"type": "way", "id": 11, "nodes": [4, 2, 5], "tags": {"highway": "secondary", "maxspeed": "30 mph"}},
        {"type": "way", "id": 12, "nodes": [3, 6], "tags": {"highway": "tertiary", "oneway": "yes"}},
    ]
}


def test_ways_split_at_intersections_and_oneway():
    net = network_from_overpass(DATA, keep_largest_component=False, offset_m=0)
    g = net.graph
    # way 10 splits at node 2 into 1-2 and 2-3, both directions
    for u, v in [(1, 2), (2, 1), (2, 3), (3, 2), (4, 2), (2, 4), (2, 5), (5, 2)]:
        assert g.has_edge(u, v), (u, v)
    assert g.has_edge(3, 6) and not g.has_edge(6, 3)
    main = g.edges[1, 2]
    assert main["name"] == "Main St" and main["lanes"] == 2  # 4 lanes split across 2 directions
    assert round(g.edges[4, 2]["speed_limit_kph"]) == 48  # 30 mph
    assert 100 < main["length_m"] < 120


def test_largest_component_drops_one_way_dead_end():
    net = network_from_overpass(DATA)
    assert not net.graph.has_node(6)


def test_driving_side_offsets_point_opposite_ways():
    right = network_from_overpass(DATA, driving_side="right", offset_m=5)
    left = network_from_overpass(DATA, driving_side="left", offset_m=5)
    # eastbound 1->2: right-hand traffic shifts it south, left-hand shifts it north
    assert right.graph.edges[1, 2]["geometry"][0][1] < 0 < left.graph.edges[1, 2]["geometry"][0][1]
