"""Map detail layer, from a tiny hand-made Overpass response (no network access)."""

from smart_traffic.network.context import _simplify, context_from_overpass, stitch_rings


def g(*pts):
    return [{"lon": x, "lat": y} for x, y in pts]


SQUARE = g((0, 0), (0.001, 0), (0.001, 0.001), (0, 0.001), (0, 0))
DATA = {
    "elements": [
        {"type": "way", "tags": {"highway": "residential"}, "geometry": g((0, 0), (0.0005, 0.00001), (0.001, 0))},
        {"type": "way", "tags": {"leisure": "park"}, "geometry": SQUARE},
        {"type": "way", "tags": {"natural": "water"}, "geometry": g((0, 0), (0.001, 0))},  # open: not an area
        {
            "type": "relation",
            "tags": {"natural": "water"},
            "members": [
                {"type": "way", "role": "outer", "geometry": g((1, 1), (1.001, 1), (1.001, 1.001))},
                {"type": "way", "role": "outer", "geometry": g((1, 1), (1, 1.001), (1.001, 1.001))},
            ],
        },
        {"type": "way", "tags": {"building": "yes"}, "geometry": SQUARE},  # ignored
    ]
}


def test_simplify_keeps_closed_rings():
    ring = [(0, 0), (0.001, 0), (0.001, 0.001), (0, 0.001), (0, 0)]
    assert len(_simplify(ring, 2.0, 0.0)) == 5


def test_stitch_joins_open_members_into_a_ring():
    rings = stitch_rings([[(1, 1), (2, 1), (2, 2)], [(1, 1), (1, 2), (2, 2)]])
    assert len(rings) == 1 and rings[0][0] == rings[0][-1]


def test_context_layer_kinds():
    ctx = context_from_overpass(DATA)
    kinds = {f["properties"]["kind"]: f["geometry"] for f in ctx["features"]}
    assert set(kinds) == {"street", "green", "water"}
    assert kinds["green"]["type"] == "MultiPolygon" and len(kinds["green"]["coordinates"]) == 1
    assert len(kinds["water"]["coordinates"]) == 1  # the stitched relation; the open way is skipped
    assert len(kinds["street"]["coordinates"][0]) == 2  # the 1 m wiggle is simplified away
