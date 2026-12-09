"""Build a road network for any city in the world from OpenStreetMap.

* :func:`geocode` resolves a free-text place ("Lagos, Nigeria", "東京") with Nominatim.
* :func:`fetch_roads` downloads the drivable ways around a point from the Overpass API.
* :func:`network_from_overpass` turns that into a routable :class:`RoadNetwork`:
  ways are split at intersections, one-way rules are applied, the largest strongly
  connected component is kept, and both directions of two-way roads are offset to
  the correct side for the country's driving side.

Please respect the OSM services' usage policies: set ``SMART_TRAFFIC_USER_AGENT``
to identify your deployment, and don't hammer the public endpoints.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections import Counter
from typing import Any

import networkx as nx
import requests

from .graph import RoadNetwork, haversine_m, offset_two_way_edges, road_class_info

NOMINATIM_URL = os.environ.get("SMART_TRAFFIC_NOMINATIM_URL", "https://nominatim.openstreetmap.org/search")
OVERPASS_URLS = [
    u.strip()
    for u in os.environ.get(
        "SMART_TRAFFIC_OVERPASS_URL",
        "https://overpass-api.de/api/interpreter,https://overpass.private.coffee/api/interpreter",
    ).split(",")
    if u.strip()
]
USER_AGENT = os.environ.get("SMART_TRAFFIC_USER_AGENT", "smart-traffic-management/0.2")

_MAJOR = ["motorway", "trunk", "primary", "secondary"]
ROAD_LEVELS: dict[str, list[str]] = {
    "major": _MAJOR + [f"{c}_link" for c in _MAJOR],
    "drive": _MAJOR + ["tertiary"] + [f"{c}_link" for c in _MAJOR + ["tertiary"]],
    "all": _MAJOR
    + ["tertiary", "unclassified", "residential", "living_street"]
    + [f"{c}_link" for c in _MAJOR + ["tertiary"]],
}

ONEWAY_YES = {"yes", "true", "1"}
ONEWAY_REVERSE = {"-1", "reverse"}


class GeocodeError(LookupError):
    pass


# ----------------------------------------------------------------- network IO
def geocode(query: str, timeout: int = 20) -> dict[str, Any]:
    """Resolve a place name to its centre, bounding box and country code."""
    resp = requests.get(
        NOMINATIM_URL,
        params={"q": query, "format": "jsonv2", "limit": 1, "addressdetails": 1},
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
        timeout=timeout,
    )
    resp.raise_for_status()
    results = resp.json()
    if not results:
        raise GeocodeError(f"No place found for {query!r}")
    r = results[0]
    s, n, w, e = (float(x) for x in r["boundingbox"])
    address = r.get("address", {})
    name = (
        address.get("city")
        or address.get("town")
        or address.get("municipality")
        or address.get("state")
        or r.get("name")
        or query
    )
    return {
        "name": name,
        "display_name": r.get("display_name", query),
        "lat": float(r["lat"]),
        "lon": float(r["lon"]),
        "bbox": [s, w, n, e],
        "country_code": address.get("country_code", ""),
        "country": address.get("country", ""),
        "region": address.get("state") or address.get("province") or address.get("region") or "",
    }


def fetch_roads(lat: float, lon: float, radius_m: float = 3000, level: str = "drive", timeout: int = 180) -> dict:
    """Download drivable OSM ways within ``radius_m`` of a point, with their nodes."""
    if level not in ROAD_LEVELS:
        raise ValueError(f"level must be one of {sorted(ROAD_LEVELS)}")
    pattern = "|".join(ROAD_LEVELS[level])
    query = (
        f"[out:json][timeout:{timeout}];"
        f'way["highway"~"^({pattern})$"]["area"!="yes"]["access"!~"^(private|no)$"]'
        f"(around:{int(radius_m)},{lat},{lon});"
        "(._;>;);out body;"
    )
    return overpass(query, timeout)


class OverpassError(RuntimeError):
    pass


# Mirrors that refused us for good (403 or an explicit ban) are skipped for the rest of the process.
_BLOCKED: set[str] = set()


def _refusal(resp: requests.Response) -> str | None:
    """Return why a mirror refused the query, or ``None`` if the body looks like real data."""
    head = resp.content[:600].decode("utf-8", "replace").strip()
    if resp.status_code == 403 or "banned" in head.lower():
        return "blocked"
    if head.startswith("{") and '"error"' in head:
        return "error"
    if "runtime error" in head.lower() or head.lower().startswith(("<!doctype html", "<html")):
        return "error"
    return None


def overpass_raw(query: str, timeout: int = 180) -> bytes:
    """POST a query to Overpass and return the raw body, retrying across mirrors.

    Rate limits and server errors are retried with back-off. A mirror that bans or
    forbids this client is dropped for the rest of the run instead of being retried.
    Error documents that come back with status 200 are treated as failures, never as data.
    """
    last_error = "no Overpass mirrors configured"
    for attempt, url in enumerate(OVERPASS_URLS * 3):
        if url in _BLOCKED:
            continue
        try:
            resp = requests.post(url, data={"data": query}, headers={"User-Agent": USER_AGENT}, timeout=timeout + 30)
        except requests.RequestException as exc:
            last_error = f"{url}: {exc}"
        else:
            reason = _refusal(resp)
            if reason == "blocked":
                _BLOCKED.add(url)
                last_error = f"{url} refused this client ({resp.status_code}): {resp.text[:160]}"
                continue
            if reason is None and resp.ok:
                return resp.content
            last_error = f"{url} returned {resp.status_code}: {resp.text[:160]}"
        if len(_BLOCKED) == len(set(OVERPASS_URLS)):
            break
        time.sleep(min(3 + 4 * attempt, 20))
    if _BLOCKED and len(_BLOCKED) == len(set(OVERPASS_URLS)):
        last_error += " — every Overpass mirror refused this client; set SMART_TRAFFIC_OVERPASS_URL to another server"
    raise OverpassError(f"Overpass request failed: {last_error}")


def overpass(query: str, timeout: int = 180) -> dict:
    """Run a JSON Overpass query (see :func:`overpass_raw`)."""
    try:
        data = json.loads(overpass_raw(query, timeout))
    except ValueError as exc:
        raise OverpassError(f"Overpass returned invalid JSON: {exc}") from exc
    if "elements" not in data:
        raise OverpassError(f"Overpass returned no elements: {str(data)[:160]}")
    return data


# ------------------------------------------------------------- graph building
def _speed_kph(tags: dict[str, str], default: float) -> float:
    raw = tags.get("maxspeed", "")
    m = re.search(r"\d+(\.\d+)?", raw)
    if not m:
        return default
    v = float(m.group())
    return v * 1.609 if "mph" in raw else v


def _int(value: str | None) -> int | None:
    try:
        return max(1, int(float(str(value).split(";")[0])))
    except (TypeError, ValueError):
        return None


def _direction(tags: dict[str, str]) -> tuple[bool, bool]:
    """(forward allowed, backward allowed) for a way."""
    oneway = tags.get("oneway", "").lower()
    if oneway in ONEWAY_REVERSE:
        return False, True
    if oneway in ONEWAY_YES:
        return True, False
    if oneway == "no":
        return True, True
    if tags.get("junction") in ("roundabout", "circular") or tags.get("highway") in ("motorway", "motorway_link"):
        return True, False
    return True, True


def network_from_overpass(
    data: dict,
    name: str = "OSM network",
    driving_side: str = "right",
    keep_largest_component: bool = True,
    offset_m: float = 5.0,
) -> RoadNetwork:
    nodes: dict[int, tuple[float, float]] = {}
    ways: list[dict] = []
    for el in data.get("elements", []):
        if el["type"] == "node":
            nodes[el["id"]] = (el["lon"], el["lat"])
        elif el["type"] == "way" and len(el.get("nodes", [])) >= 2:
            ways.append(el)

    # A node used by more than one way, or a way end, is an intersection.
    usage: Counter[int] = Counter()
    for w in ways:
        usage.update(w["nodes"])
        usage[w["nodes"][0]] += 1
        usage[w["nodes"][-1]] += 1

    g = nx.DiGraph()

    def add(u: int, v: int, coords: list, edge_id: str, tags: dict, lanes: int, length: float) -> None:
        if u == v or g.has_edge(u, v):
            return
        for n in (u, v):
            if n not in g:
                g.add_node(n, lon=nodes[n][0], lat=nodes[n][1])
        road_class = tags["highway"].replace("_link", "")
        info = road_class_info(road_class)
        g.add_edge(
            u,
            v,
            edge_id=edge_id,
            name=tags.get("name") or tags.get("ref") or "",
            road_class=road_class,
            length_m=length,
            speed_limit_kph=_speed_kph(tags, float(info["speed"])),
            lanes=lanes,
            geometry=coords,
        )

    for w in ways:
        tags = w.get("tags", {})
        ids = [n for n in w["nodes"] if n in nodes]
        if len(ids) < 2:
            continue
        fwd, bwd = _direction(tags)
        default_lanes = int(road_class_info(tags.get("highway")).get("lanes", 1))
        total = _int(tags.get("lanes"))
        if fwd and bwd:
            lanes_f = _int(tags.get("lanes:forward")) or (max(1, total // 2) if total else default_lanes)
            lanes_b = _int(tags.get("lanes:backward")) or (max(1, total // 2) if total else default_lanes)
        else:
            lanes_f = lanes_b = total or default_lanes

        start, seg = 0, 0
        for i in range(1, len(ids)):
            if usage[ids[i]] >= 2 or i == len(ids) - 1:
                part = ids[start : i + 1]
                coords = [[nodes[n][0], nodes[n][1]] for n in part]
                length = sum(
                    haversine_m(coords[k][0], coords[k][1], coords[k + 1][0], coords[k + 1][1])
                    for k in range(len(coords) - 1)
                )
                if fwd:
                    add(part[0], part[-1], coords, f"w{w['id']}:{seg}+", tags, lanes_f, length)
                if bwd:
                    add(part[-1], part[0], coords[::-1], f"w{w['id']}:{seg}-", tags, lanes_b, length)
                start, seg = i, seg + 1

    if keep_largest_component and g.number_of_nodes():
        largest = max(nx.strongly_connected_components(g), key=len)
        g = g.subgraph(largest).copy()
    offset_two_way_edges(g, driving_side, offset_m)
    return RoadNetwork(g, name=name)
