"""A synthetic city grid, so the whole system runs without downloads or SUMO."""

from __future__ import annotations

import math

import networkx as nx
import numpy as np

from .graph import RoadNetwork, haversine_m, road_class_info

AVENUE_NAMES = [
    "1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th", "9th", "10th",
    "11th", "12th", "13th", "14th", "15th", "16th", "17th", "18th", "19th", "20th",
]
STREET_NAMES = [
    "Alder", "Birch", "Cedar", "Dogwood", "Elm", "Fir", "Granville", "Hemlock",
    "Ivy", "Juniper", "Kingsway", "Larch", "Maple", "Nanaimo", "Oak", "Pine",
    "Quince", "Rupert", "Spruce", "Trout",
]


def _class_for(index: int, arterial_every: int) -> str:
    if index % arterial_every == 0:
        return "primary"
    return "secondary" if index % 2 == 0 else "residential"


def _offset_right(a: dict, b: dict, offset_m: float, m_per_deg_lon: float, m_per_deg_lat: float) -> list:
    """Shift a segment ``offset_m`` to the right of travel so both directions show on a map."""
    dx = (b["lon"] - a["lon"]) * m_per_deg_lon
    dy = (b["lat"] - a["lat"]) * m_per_deg_lat
    norm = math.hypot(dx, dy) or 1.0
    ox, oy = dy / norm * offset_m / m_per_deg_lon, -dx / norm * offset_m / m_per_deg_lat
    return [[a["lon"] + ox, a["lat"] + oy], [b["lon"] + ox, b["lat"] + oy]]


def build_grid_network(
    rows: int = 8,
    cols: int = 8,
    spacing_m: float = 400.0,
    center: tuple[float, float] = (49.2827, -123.1207),
    arterial_every: int = 3,
    jitter_m: float = 25.0,
    lane_offset_m: float = 7.0,
    seed: int = 0,
) -> RoadNetwork:
    """Build a two-way street grid centred on ``center`` (lat, lon).

    Every ``arterial_every``-th avenue/street is a 2-lane primary arterial; the
    rest alternate between secondary and residential roads.
    """
    rng = np.random.default_rng(seed)
    lat0, lon0 = center
    m_per_deg_lat = 111_320.0
    m_per_deg_lon = 111_320.0 * math.cos(math.radians(lat0))

    g = nx.DiGraph()
    for r in range(rows):
        for c in range(cols):
            dy = (r - (rows - 1) / 2) * spacing_m + rng.normal(0, jitter_m)
            dx = (c - (cols - 1) / 2) * spacing_m + rng.normal(0, jitter_m)
            g.add_node(f"n{r}_{c}", lat=lat0 + dy / m_per_deg_lat, lon=lon0 + dx / m_per_deg_lon)

    def add_two_way(a: str, b: str, road_class: str, name: str) -> None:
        info = road_class_info(road_class)
        la, lb = g.nodes[a], g.nodes[b]
        length = haversine_m(la["lon"], la["lat"], lb["lon"], lb["lat"])
        for u, v, lu, lv in ((a, b, la, lb), (b, a, lb, la)):
            g.add_edge(
                u,
                v,
                edge_id=f"{u}->{v}",
                name=name,
                road_class=road_class,
                length_m=length,
                speed_limit_kph=float(info["speed"]),
                lanes=int(info["lanes"]),
                geometry=_offset_right(lu, lv, lane_offset_m, m_per_deg_lon, m_per_deg_lat),
            )

    for r in range(rows):  # avenues run east-west
        cls = _class_for(r, arterial_every)
        name = f"{AVENUE_NAMES[r % len(AVENUE_NAMES)]} Avenue"
        for c in range(cols - 1):
            add_two_way(f"n{r}_{c}", f"n{r}_{c + 1}", cls, name)
    for c in range(cols):  # streets run north-south
        cls = _class_for(c, arterial_every)
        name = f"{STREET_NAMES[c % len(STREET_NAMES)]} Street"
        for r in range(rows - 1):
            add_two_way(f"n{r}_{c}", f"n{r + 1}_{c}", cls, name)

    return RoadNetwork(g, name=f"Synthetic grid {rows}x{cols}")
