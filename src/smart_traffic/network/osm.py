"""Load a real city's drivable road network from OpenStreetMap via OSMnx.

Requires the optional ``osm`` extra: ``pip install -e ".[osm]"``.
"""

from __future__ import annotations

import re
from typing import Any

import networkx as nx

from .graph import RoadNetwork, road_class_info


def _first(value: Any) -> Any:
    return value[0] if isinstance(value, list) and value else value


def _parse_speed(value: Any, default: float) -> float:
    value = _first(value)
    if value is None:
        return default
    match = re.search(r"\d+(\.\d+)?", str(value))
    if not match:
        return default
    speed = float(match.group())
    return speed * 1.609 if "mph" in str(value) else speed


def _parse_lanes(value: Any, default: int) -> int:
    value = _first(value)
    try:
        return max(1, int(float(value)))
    except (TypeError, ValueError):
        return default


def from_osmnx_graph(mg: nx.MultiDiGraph, name: str = "OSM network") -> RoadNetwork:
    """Convert an OSMnx MultiDiGraph to a :class:`RoadNetwork`.

    Parallel edges between the same pair of intersections are collapsed to the
    first one, and two-way streets keep one directed edge per direction.
    """
    g = nx.DiGraph()
    for node, d in mg.nodes(data=True):
        g.add_node(node, lon=float(d["x"]), lat=float(d["y"]))

    for u, v, k, d in mg.edges(keys=True, data=True):
        if g.has_edge(u, v) or u == v:
            continue
        road_class = str(_first(d.get("highway")) or "unclassified")
        info = road_class_info(road_class)
        if "geometry" in d and d["geometry"] is not None:
            coords = [[float(x), float(y)] for x, y in d["geometry"].coords]
        else:
            coords = [[g.nodes[u]["lon"], g.nodes[u]["lat"]], [g.nodes[v]["lon"], g.nodes[v]["lat"]]]
        lanes = _parse_lanes(d.get("lanes"), int(info["lanes"]))
        if not d.get("oneway", False) and d.get("lanes") is not None:
            lanes = max(1, lanes // 2)  # OSM `lanes` counts both directions on two-way roads
        g.add_edge(
            u,
            v,
            edge_id=f"{u}-{v}-{k}",
            name=str(_first(d.get("name")) or road_class.replace("_", " ").title()),
            road_class=road_class.replace("_link", ""),
            length_m=float(d.get("length", 1.0)),
            speed_limit_kph=_parse_speed(d.get("maxspeed"), float(info["speed"])),
            lanes=lanes,
            geometry=coords,
        )

    # Keep the largest strongly connected component so routing is well defined.
    if g.number_of_nodes():
        largest = max(nx.strongly_connected_components(g), key=len)
        g = g.subgraph(largest).copy()
    return RoadNetwork(g, name=name)


def load_osm_network(
    place: str | None = None,
    point: tuple[float, float] | None = None,
    dist_m: float = 1500,
    network_type: str = "drive",
) -> RoadNetwork:
    """Download a drivable network by place name (e.g. ``"Kelowna, BC, Canada"``)
    or by a ``(lat, lon)`` point and radius."""
    try:
        import osmnx as ox
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise RuntimeError('OSMnx is not installed. Run: pip install -e ".[osm]"') from exc

    if place:
        mg = ox.graph_from_place(place, network_type=network_type)
        name = place
    elif point:
        mg = ox.graph_from_point(point, dist=dist_m, network_type=network_type)
        name = f"OSM around {point[0]:.4f}, {point[1]:.4f}"
    else:
        raise ValueError("Pass either place or point")
    return from_osmnx_graph(mg, name=name)
