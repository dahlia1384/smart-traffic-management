"""Major-road corridors and their travel times.

A corridor is one named highway (or main road) in one direction of travel. Its
direction comes from the road's overall axis, so the separate OSM ways and both
carriageways of a divided highway fall into the right half.

Travel time uses the corridor's span along that axis rather than the summed
segment length, so parallel express/collector lanes with the same name are not
counted twice. Speed is the length-weighted harmonic mean over its segments,
which is what a driver covering the whole span would average.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..network.graph import RoadNetwork, is_unnamed

# Classes tried in order until enough corridors are found.
TIERS = (("motorway", "trunk"), ("primary",), ("secondary",))
LINK_SUFFIX = "_link"
COMPASS = ("Northbound", "Eastbound", "Southbound", "Westbound")


@dataclass
class Corridor:
    name: str
    direction: str
    road_class: str
    edge_ids: list[str]
    length_m: float  # span along the axis
    bounds: list[float]  # [west, south, east, north]
    weights: np.ndarray = field(repr=False)  # segment lengths, for the harmonic mean

    @property
    def key(self) -> str:
        return f"{self.name}|{self.direction}"


def _bound(bearing_deg: float) -> str:
    return COMPASS[int(((bearing_deg + 45) % 360) // 90)]


def find_corridors(network: RoadNetwork, top: int = 8, min_length_m: float = 900) -> list[Corridor]:
    """The longest named major-road corridors, one entry per direction."""
    table = network.edge_table()
    geoms = {d["edge_id"]: d["geometry"] for _, _, d in network.graph.edges(data=True)}
    found: list[Corridor] = []
    for tier in TIERS:
        if len(found) >= top:
            break
        rows = table[table["road_class"].isin(tier) & ~table["name"].map(is_unnamed)]
        for name, group in rows.groupby("name"):
            if any(c.name == name for c in found):
                continue
            found.extend(_split(str(name), group, geoms, min_length_m))
    rank = {c: i for i, tier in enumerate(TIERS) for c in tier}
    found.sort(key=lambda c: (rank.get(c.road_class, 9), -c.length_m))
    return found[:top]


def _split(name: str, group: pd.DataFrame, geoms: dict, min_length_m: float) -> list[Corridor]:
    lat0 = math.radians(float(np.mean([geoms[e][0][1] for e in group.index])))
    kx, ky = 111_320 * math.cos(lat0), 110_540

    vecs, pts = [], []
    for eid in group.index:
        g = geoms[eid]
        (x1, y1), (x2, y2) = g[0], g[-1]
        vecs.append(((x2 - x1) * kx, (y2 - y1) * ky))
        pts.append([(x * kx, y * ky) for x, y in g])
    vecs = np.array(vecs)
    # Principal axis of the edge vectors: sign-free, so opposite carriageways agree.
    _, _, vt = np.linalg.svd(np.vstack([vecs, -vecs]), full_matrices=False)
    axis = vt[0]
    sides = vecs @ axis >= 0

    out = []
    for forward in (True, False):
        mask = sides if forward else ~sides
        if not mask.any():
            continue
        ids = list(group.index[mask])
        proj = np.concatenate([np.array(pts[i]) @ axis for i in np.flatnonzero(mask)])
        span = float(proj.max() - proj.min())
        if span < min_length_m:
            continue
        heading = axis if forward else -axis
        bearing = math.degrees(math.atan2(heading[0], heading[1])) % 360
        coords = np.array([c for e in ids for c in geoms[e]])
        sub = group.loc[ids]
        out.append(
            Corridor(
                name=name,
                direction=_bound(bearing),
                road_class=str(sub["road_class"].mode().iat[0]).removesuffix(LINK_SUFFIX),
                edge_ids=ids,
                length_m=span,
                bounds=[
                    float(coords[:, 0].min()),
                    float(coords[:, 1].min()),
                    float(coords[:, 0].max()),
                    float(coords[:, 1].max()),
                ],
                weights=sub["length_m"].to_numpy(dtype=float),
            )
        )
    return out


def travel_times(corridors: list[Corridor], speed_kph: pd.Series, free_kph: pd.Series) -> list[dict]:
    """Minutes to drive each corridor at the given per-edge speeds, against free flow."""
    out = []
    for c in corridors:
        w = c.weights
        speed = np.clip(speed_kph.reindex(c.edge_ids).to_numpy(dtype=float), 3, None)
        free = np.clip(free_kph.reindex(c.edge_ids).to_numpy(dtype=float), 3, None)
        ok = ~(np.isnan(speed) | np.isnan(free))
        if not ok.any():
            continue
        mean_speed = w[ok].sum() / (w[ok] / speed[ok]).sum()
        mean_free = w[ok].sum() / (w[ok] / free[ok]).sum()
        minutes = c.length_m / 1000 / mean_speed * 60
        free_minutes = c.length_m / 1000 / mean_free * 60
        out.append(
            {
                "name": c.name,
                "direction": c.direction,
                "road_class": c.road_class,
                "length_km": round(c.length_m / 1000, 2),
                "minutes": round(minutes, 1),
                "free_flow_minutes": round(free_minutes, 1),
                "delay_minutes": round(minutes - free_minutes, 1),
                "delay_ratio": round(minutes / free_minutes, 2),
                "mean_speed_kph": round(mean_speed, 1),
                "bounds": c.bounds,
                "edge_ids": c.edge_ids,
            }
        )
    return out
