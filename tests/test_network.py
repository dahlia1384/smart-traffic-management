import numpy as np

from smart_traffic.network.graph import RoadNetwork


def test_grid_has_two_way_edges(network):
    # 5x5 grid: 2 * (5*4) undirected segments, each in both directions
    assert len(network) == 2 * 2 * 5 * 4
    assert network.has_edge("n0_0->n0_1") and network.has_edge("n0_1->n0_0")


def test_edge_table_has_static_attributes(network):
    table = network.edge_table()
    assert {"length_m", "lanes", "capacity_vph", "centrality"} <= set(table.columns)
    assert (table["length_m"] > 300).all()
    assert table["centrality"].between(0, 1).all()


def test_neighbor_matrices_are_row_normalised(network):
    edges = network.edge_ids
    up, down = network.neighbor_matrices(edges)
    for m in (up, down):
        sums = np.asarray(m.sum(axis=1)).ravel()
        assert np.all(np.isclose(sums, 1.0) | np.isclose(sums, 0.0))
    # n0_1->n0_2 is fed by n0_0->n0_1 and n1_1->n0_1, never by its own U-turn n0_2->n0_1
    i = edges.index("n0_1->n0_2")
    feeders = {edges[j] for j in up[i].indices}
    assert feeders == {"n0_0->n0_1", "n1_1->n0_1"}


def test_geojson_and_roundtrip(network, tmp_path):
    geo = network.to_geojson()
    assert geo["type"] == "FeatureCollection"
    assert len(geo["features"]) == len(network)
    path = tmp_path / "net.json"
    network.save(path)
    loaded = RoadNetwork.load(path)
    assert loaded.edge_ids == network.edge_ids
