"""Road network model shared by every data source (synthetic grid, OSM, SUMO).

A :class:`RoadNetwork` wraps a directed ``networkx`` graph in which

* nodes are intersections with ``lon`` / ``lat`` attributes, and
* edges are directed road segments with ``edge_id``, ``name``, ``road_class``,
  ``length_m``, ``speed_limit_kph``, ``lanes`` and ``geometry`` (a list of
  ``[lon, lat]`` points).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import networkx as nx
import numpy as np
import pandas as pd
from scipy import sparse

# Per-lane capacity (vehicles/hour), default speed (km/h) and default lane count by class.
ROAD_CLASSES: dict[str, dict[str, float]] = {
    "motorway": {"capacity_per_lane": 2000, "speed": 100, "lanes": 3},
    "trunk": {"capacity_per_lane": 1800, "speed": 80, "lanes": 2},
    "primary": {"capacity_per_lane": 1000, "speed": 60, "lanes": 2},
    "secondary": {"capacity_per_lane": 850, "speed": 50, "lanes": 2},
    "tertiary": {"capacity_per_lane": 700, "speed": 50, "lanes": 1},
    "residential": {"capacity_per_lane": 600, "speed": 40, "lanes": 1},
    "unclassified": {"capacity_per_lane": 600, "speed": 40, "lanes": 1},
}


def road_class_info(road_class: str | None) -> dict[str, float]:
    key = (road_class or "unclassified").replace("highway.", "").replace("_link", "")
    return ROAD_CLASSES.get(key, ROAD_CLASSES["unclassified"])


def haversine_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def offset_polyline(coords: list[list[float]], offset_m: float, side: str = "right") -> list[list[float]]:
    """Shift a lon/lat polyline sideways by ``offset_m`` metres.

    ``side="right"`` moves it to the right of the direction of travel (right-hand
    traffic); ``"left"`` to the left. Used so both directions of a two-way road are
    visible on the map, each on its correct side.
    """
    if len(coords) < 2 or offset_m == 0:
        return coords
    lat0 = sum(c[1] for c in coords) / len(coords)
    mx, my = 111_320.0 * math.cos(math.radians(lat0)), 111_320.0
    pts = np.array([[c[0] * mx, c[1] * my] for c in coords])
    seg = np.diff(pts, axis=0)
    seg_len = np.linalg.norm(seg, axis=1, keepdims=True)
    seg_len[seg_len == 0] = 1.0
    unit = seg / seg_len
    normals = np.column_stack([unit[:, 1], -unit[:, 0]])  # right-hand normal
    vertex_normals = np.vstack([normals[:1], normals[:-1] + normals[1:], normals[-1:]])
    vn_len = np.linalg.norm(vertex_normals, axis=1, keepdims=True)
    vn_len[vn_len == 0] = 1.0
    sign = 1.0 if side == "right" else -1.0
    shifted = pts + sign * offset_m * vertex_normals / vn_len
    return [[round(x / mx, 7), round(y / my, 7)] for x, y in shifted]


def offset_two_way_edges(graph: nx.DiGraph, driving_side: str = "right", offset_m: float = 6.0) -> None:
    """Offset the geometry of every edge whose reverse edge also exists."""
    for u, v, d in graph.edges(data=True):
        if graph.has_edge(v, u):
            d["geometry"] = offset_polyline(d["geometry"], offset_m, driving_side)


def display_name(d: dict[str, Any]) -> str:
    """Road name for display. Unnamed OSM roads were stored under their class
    (e.g. "Secondary"); show them as "Unnamed secondary road" instead."""
    name = (d.get("name") or "").strip()
    road_class = str(d.get("road_class") or "road").replace("_", " ")
    if not name or name.lower() == road_class.lower() or name == "Unnamed road":
        return f"Unnamed {road_class} road"
    return name


def is_unnamed(name: str) -> bool:
    return name.startswith("Unnamed ")


def _jsonable(value: Any) -> Any:
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return None if not np.isfinite(value) else round(float(value), 4)
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    return value


class RoadNetwork:
    def __init__(self, graph: nx.DiGraph, name: str = "network"):
        self.graph = graph
        self.name = name
        self._edge_index: dict[str, tuple[Any, Any]] = {d["edge_id"]: (u, v) for u, v, d in graph.edges(data=True)}
        self._centrality: pd.Series | None = None
        self._neighbor_cache: dict[int, tuple[sparse.csr_matrix, sparse.csr_matrix]] = {}
        self._table: pd.DataFrame | None = None

    # ------------------------------------------------------------------ basics
    @property
    def edge_ids(self) -> list[str]:
        return list(self._edge_index)

    def __len__(self) -> int:
        return len(self._edge_index)

    def has_edge(self, edge_id: str) -> bool:
        return edge_id in self._edge_index

    def edge(self, edge_id: str) -> dict[str, Any]:
        u, v = self._edge_index[edge_id]
        return self.graph.edges[u, v]

    def edge_table(self) -> pd.DataFrame:
        """Static attributes of every edge, indexed by ``edge_id``."""
        if self._table is None:
            rows = []
            for u, v, d in self.graph.edges(data=True):
                info = road_class_info(d.get("road_class"))
                geom = d["geometry"]
                mid = (
                    geom[len(geom) // 2]
                    if len(geom) > 2
                    else [
                        (geom[0][0] + geom[-1][0]) / 2,
                        (geom[0][1] + geom[-1][1]) / 2,
                    ]
                )
                rows.append(
                    {
                        "edge_id": d["edge_id"],
                        "u": u,
                        "v": v,
                        "name": display_name(d),
                        "road_class": d.get("road_class", "unclassified"),
                        "length_m": float(d["length_m"]),
                        "speed_limit_kph": float(d["speed_limit_kph"]),
                        "lanes": int(d["lanes"]),
                        "capacity_vph": float(info["capacity_per_lane"] * d["lanes"]),
                        "mid_lon": float(mid[0]),
                        "mid_lat": float(mid[1]),
                    }
                )
            self._table = pd.DataFrame(rows).set_index("edge_id")
            self._table["centrality"] = self.edge_centrality().reindex(self._table.index).fillna(0.0)
        return self._table

    def bounds(self) -> tuple[float, float, float, float]:
        """(min_lon, min_lat, max_lon, max_lat)."""
        lons = [d["lon"] for _, d in self.graph.nodes(data=True)]
        lats = [d["lat"] for _, d in self.graph.nodes(data=True)]
        return min(lons), min(lats), max(lons), max(lats)

    # ------------------------------------------------------------- topology
    def neighbor_matrices(self, edge_order: list[str]) -> tuple[sparse.csr_matrix, sparse.csr_matrix]:
        """Row-normalised upstream / downstream adjacency between edges.

        ``up[i, j] = 1/k`` when edge ``j`` is one of the ``k`` edges that feed into
        edge ``i`` (U-turns excluded), so ``up @ x`` is the mean of ``x`` over the
        upstream neighbours of every edge. ``down`` is the same for outgoing edges.
        """
        key = hash(tuple(edge_order))
        if key in self._neighbor_cache:
            return self._neighbor_cache[key]
        idx = {e: i for i, e in enumerate(edge_order)}
        n = len(edge_order)
        up_r, up_c, dn_r, dn_c = [], [], [], []
        for e, i in idx.items():
            u, v = self._edge_index[e]
            for w in self.graph.predecessors(u):
                if w == v:
                    continue
                j = idx.get(self.graph.edges[w, u]["edge_id"])
                if j is not None:
                    up_r.append(i)
                    up_c.append(j)
            for x in self.graph.successors(v):
                if x == u:
                    continue
                j = idx.get(self.graph.edges[v, x]["edge_id"])
                if j is not None:
                    dn_r.append(i)
                    dn_c.append(j)

        def build(rows: list[int], cols: list[int]) -> sparse.csr_matrix:
            m = sparse.csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, n))
            deg = np.asarray(m.sum(axis=1)).ravel()
            deg[deg == 0] = 1.0
            return sparse.diags(1.0 / deg) @ m

        result = (build(up_r, up_c).tocsr(), build(dn_r, dn_c).tocsr())
        if len(self._neighbor_cache) > 8:
            self._neighbor_cache.clear()
        self._neighbor_cache[key] = result
        return result

    def edge_centrality(self, max_sources: int = 300) -> pd.Series:
        """Edge betweenness centrality on free-flow travel time, scaled to [0, 1].

        Sampled over at most ``max_sources`` source nodes so it stays fast on
        city-sized OSM graphs.
        """
        if self._centrality is None:
            g = self.graph
            for _, _, d in g.edges(data=True):
                d.setdefault("travel_time_s", d["length_m"] / max(d["speed_limit_kph"] / 3.6, 0.1))
            k = min(max_sources, g.number_of_nodes())
            raw = nx.edge_betweenness_centrality(
                g, k=k if k < g.number_of_nodes() else None, weight="travel_time_s", seed=0
            )
            s = pd.Series({g.edges[u, v]["edge_id"]: c for (u, v), c in raw.items()}, dtype=float)
            self._centrality = s / s.max() if len(s) and s.max() > 0 else s
        return self._centrality

    # -------------------------------------------------------------- export
    def to_geojson(self, values: pd.DataFrame | None = None) -> dict[str, Any]:
        """GeoJSON FeatureCollection of edges, optionally joined with per-edge values."""
        records = values.to_dict(orient="index") if values is not None else {}
        features = []
        for _, _, d in self.graph.edges(data=True):
            eid = d["edge_id"]
            if values is not None and eid not in records:
                continue
            props = {
                "edge_id": eid,
                "name": display_name(d),
                "road_class": d.get("road_class", "unclassified"),
                "lanes": int(d["lanes"]),
                "speed_limit_kph": _jsonable(d["speed_limit_kph"]),
                "length_m": _jsonable(d["length_m"]),
            }
            props.update({k: _jsonable(v) for k, v in records.get(eid, {}).items()})
            features.append(
                {
                    "type": "Feature",
                    "geometry": {"type": "LineString", "coordinates": d["geometry"]},
                    "properties": props,
                }
            )
        return {"type": "FeatureCollection", "features": features}

    # ----------------------------------------------------------- persistence
    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "nodes": [{"id": n, **d} for n, d in self.graph.nodes(data=True)],
            "edges": [
                {"u": u, "v": v, **{k: val for k, val in d.items() if k != "travel_time_s"}}
                for u, v, d in self.graph.edges(data=True)
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RoadNetwork:
        g = nx.DiGraph()
        for node in data["nodes"]:
            node = dict(node)
            g.add_node(node.pop("id"), **node)
        for edge in data["edges"]:
            edge = dict(edge)
            g.add_edge(edge.pop("u"), edge.pop("v"), **edge)
        return cls(g, name=data.get("name", "network"))

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict()))

    @classmethod
    def load(cls, path: str | Path) -> RoadNetwork:
        return cls.from_dict(json.loads(Path(path).read_text()))
