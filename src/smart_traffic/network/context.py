"""Map detail layer: everything around the simulated roads that makes a map readable.

The traffic model runs on the main road network only. For the maps we also
download, once per city, the context a reader uses to orient themselves:

* every minor street (residential, unclassified, living streets)
* water: lakes, rivers, canals and coastlines
* green space: parks, gardens, woods, grass and cemeteries
* railways

It is stored as one compact GeoJSON FeatureCollection with one multi-geometry
feature per ``kind`` (``street``, ``rail``, ``water``, ``waterway``,
``coastline``, ``green``), simplified to about 2 m.
"""

from __future__ import annotations

import gzip
import json
import math
from pathlib import Path
from typing import Any

from .overpass import overpass

CONTEXT_FILE = "context.json.gz"
KINDS = ("green", "water", "waterway", "coastline", "rail", "street")


def context_query(lat: float, lon: float, radius_m: float, timeout: int = 180) -> str:
    a = f"(around:{int(radius_m)},{lat},{lon})"
    return (
        f"[out:json][timeout:{timeout}];("
        f'way["highway"~"^(residential|unclassified|living_street|pedestrian)$"]["area"!="yes"]{a};'
        f'way["railway"~"^(rail|light_rail|subway|tram)$"]["tunnel"!="yes"]["service"!~"."]{a};'
        f'way["natural"="water"]{a};relation["natural"="water"]{a};'
        f'way["waterway"~"^(river|canal|riverbank)$"]{a};'
        f'way["natural"="coastline"]{a};'
        f'way["leisure"~"^(park|garden|nature_reserve|golf_course)$"]{a};relation["leisure"="park"]{a};'
        f'way["landuse"~"^(grass|forest|recreation_ground|cemetery|meadow|village_green)$"]{a};'
        f'relation["landuse"="forest"]{a};way["natural"~"^(wood|scrub)$"]{a};'
        ");out geom;"
    )


def fetch_context(lat: float, lon: float, radius_m: float) -> dict[str, Any]:
    """Download and build the detail layer for a circle around a point."""
    return context_from_overpass(overpass(context_query(lat, lon, radius_m)), lat=lat)


# ----------------------------------------------------------------- geometry
def _simplify(points: list[tuple[float, float]], tol_m: float, lat: float) -> list[tuple[float, float]]:
    """Ramer–Douglas–Peucker in local metres."""
    if len(points) < 3:
        return points
    mx, my = 111_320.0 * math.cos(math.radians(lat)), 111_320.0
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        i, j = stack.pop()
        (x1, y1), (x2, y2) = points[i], points[j]
        dx, dy = (x2 - x1) * mx, (y2 - y1) * my
        norm = math.hypot(dx, dy)
        best, best_k = 0.0, -1
        for k in range(i + 1, j):
            px, py = (points[k][0] - x1) * mx, (points[k][1] - y1) * my
            # Closed rings start and end at the same point: use distance to that point.
            d = abs(dx * py - dy * px) / norm if norm > 1e-6 else math.hypot(px, py)
            if d > best:
                best, best_k = d, k
        if best > tol_m and best_k > 0:
            keep[best_k] = True
            stack += [(i, best_k), (best_k, j)]
    return [p for p, k in zip(points, keep, strict=True) if k]


def _coords(geometry: list[dict], tol_m: float, lat: float) -> list[list[float]]:
    pts = [(g["lon"], g["lat"]) for g in geometry if g]
    return [[round(x, 5), round(y, 5)] for x, y in _simplify(pts, tol_m, lat)]


def stitch_rings(segments: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
    """Join open way geometries end-to-end into closed rings (multipolygon members)."""
    segs = [list(s) for s in segments if len(s) >= 2]
    rings = []
    while segs:
        cur = segs.pop()
        changed = True
        while cur[0] != cur[-1] and changed:
            changed = False
            for i, s in enumerate(segs):
                if s[0] == cur[-1]:
                    cur = cur + s[1:]
                elif s[-1] == cur[-1]:
                    cur = cur + s[::-1][1:]
                elif s[-1] == cur[0]:
                    cur = s + cur[1:]
                elif s[0] == cur[0]:
                    cur = s[::-1] + cur[1:]
                else:
                    continue
                segs.pop(i)
                changed = True
                break
        if cur[0] == cur[-1] and len(cur) >= 4:
            rings.append(cur)
    return rings


def _kind(tags: dict[str, str]) -> str | None:
    if tags.get("natural") == "coastline":
        return "coastline"
    if tags.get("natural") == "water" or tags.get("waterway") == "riverbank":
        return "water"
    if tags.get("waterway") in ("river", "canal"):
        return "waterway"
    if "railway" in tags:
        return "rail"
    if "highway" in tags:
        return "street"
    if tags.get("leisure") or tags.get("landuse") or tags.get("natural") in ("wood", "scrub"):
        return "green"
    return None


def context_from_overpass(data: dict, lat: float = 0.0, tol_m: float = 2.0) -> dict[str, Any]:
    lines: dict[str, list] = {"street": [], "rail": [], "waterway": [], "coastline": []}
    polys: dict[str, list] = {"water": [], "green": []}
    for el in data.get("elements", []):
        kind = _kind(el.get("tags", {}))
        if kind is None:
            continue
        if el["type"] == "way" and el.get("geometry"):
            coords = _coords(el["geometry"], tol_m, lat)
            if len(coords) < 2:
                continue
            if kind in polys:
                if coords[0] == coords[-1] and len(coords) >= 4:
                    polys[kind].append([coords])
            else:
                lines[kind].append(coords)
        elif el["type"] == "relation":
            outer = [
                [(g["lon"], g["lat"]) for g in m["geometry"] if g]
                for m in el.get("members", [])
                if m.get("type") == "way" and m.get("role") in ("outer", "") and m.get("geometry")
            ]
            for ring in stitch_rings(outer):
                coords = [[round(x, 5), round(y, 5)] for x, y in _simplify(ring, tol_m, lat)]
                if len(coords) >= 4 and kind in polys:
                    polys[kind].append([coords])

    features = []
    for kind in KINDS:
        if kind in polys and polys[kind]:
            features.append(
                {
                    "type": "Feature",
                    "properties": {"kind": kind},
                    "geometry": {"type": "MultiPolygon", "coordinates": polys[kind]},
                }
            )
        elif kind in lines and lines[kind]:
            features.append(
                {
                    "type": "Feature",
                    "properties": {"kind": kind},
                    "geometry": {"type": "MultiLineString", "coordinates": lines[kind]},
                }
            )
    return {"type": "FeatureCollection", "features": features}


# -------------------------------------------------------------- persistence
def save_context(context: dict[str, Any], data_dir: str | Path) -> Path:
    path = Path(data_dir) / CONTEXT_FILE
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(context, f, separators=(",", ":"))
    return path


def load_context(data_dir: str | Path) -> dict[str, Any] | None:
    path = Path(data_dir) / CONTEXT_FILE
    if not path.exists():
        return None
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)
