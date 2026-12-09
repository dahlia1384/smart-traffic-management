"""SUMO pipeline: OpenStreetMap -> SUMO network -> demand -> TraCI simulation.

Requires SUMO. Either install it system-wide (``SUMO_HOME`` set, ``sumo`` and
``netconvert`` on ``PATH``) or use the pip wheels: ``pip install -e ".[sumo]"``.

The simulation output uses the same schema as
:func:`smart_traffic.simulation.synthetic.generate_observations`, so the
prediction and bottleneck code works on either source.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd

from ..metrics import congestion_index
from ..network.graph import RoadNetwork
from ..network.overpass import OverpassError, overpass_raw

log = logging.getLogger(__name__)


# Relative demand per hour, used to vary the trip-generation period over the day.
DEFAULT_HOURLY_DEMAND = [0.6, 1.0, 0.8, 0.7, 0.9, 1.0]


# ---------------------------------------------------------------- locating SUMO
def find_sumo_home() -> Path | None:
    if os.environ.get("SUMO_HOME"):
        return Path(os.environ["SUMO_HOME"])
    try:
        import sumo  # eclipse-sumo wheel

        return Path(sumo.SUMO_HOME)
    except ImportError:
        return None


def sumo_binary(name: str = "sumo") -> str:
    found = shutil.which(name)
    if found:
        return found
    home = find_sumo_home()
    if home and (home / "bin" / name).exists():
        return str(home / "bin" / name)
    raise RuntimeError(
        f"Could not find the SUMO tool '{name}'. Install SUMO and set SUMO_HOME, or run: pip install -e \".[sumo]\""
    )


def sumo_available() -> bool:
    try:
        sumo_binary("sumo")
        sumo_binary("netconvert")
        return True
    except RuntimeError:
        return False


def _run(cmd: Sequence[str]) -> None:
    log.info("Running: %s", " ".join(map(str, cmd)))
    subprocess.run(list(map(str, cmd)), check=True)


# ---------------------------------------------------------------- build inputs
def download_osm(bbox: tuple[float, float, float, float], out: str | Path, timeout: int = 180) -> Path:
    """Download raw OSM XML for ``bbox = (south, west, north, east)`` from Overpass."""
    s, w, n, e = bbox
    query = f'[out:xml][timeout:{timeout}];(way["highway"]({s},{w},{n},{e}););(._;>;);out body;'
    body = overpass_raw(query, timeout)
    if b"<osm" not in body[:400]:
        raise OverpassError(f"Overpass did not return OSM XML: {body[:160]!r}")
    out = Path(out)
    out.write_bytes(body)
    return out


def build_sumo_network(osm_file: str | Path, net_file: str | Path) -> Path:
    """Convert OSM XML into a SUMO ``.net.xml`` with guessed signals and ramps."""
    _run(
        [
            sumo_binary("netconvert"),
            "--osm-files",
            osm_file,
            "--output-file",
            net_file,
            "--geometry.remove",
            "--ramps.guess",
            "--junctions.join",
            "--tls.guess-signals",
            "--tls.discard-simple",
            "--remove-edges.by-vclass",
            "pedestrian,bicycle,rail,tram,bus",
            "--keep-edges.by-vclass",
            "passenger",
            "--no-warnings",
        ]
    )
    return Path(net_file)


def generate_routes(
    net_file: str | Path,
    out_dir: str | Path,
    hourly_demand: Sequence[float] = DEFAULT_HOURLY_DEMAND,
    base_period_s: float = 1.0,
    seed: int = 42,
) -> list[Path]:
    """Generate time-varying demand with SUMO's ``randomTrips.py``.

    One route file is produced per hour; a demand value of 1.0 releases one
    vehicle every ``base_period_s`` seconds, 0.5 every ``2 * base_period_s``.
    """
    home = find_sumo_home()
    if home is None:
        raise RuntimeError("SUMO_HOME not found; cannot locate randomTrips.py")
    script = home / "tools" / "randomTrips.py"
    out_dir = Path(out_dir)
    files = []
    for hour, demand in enumerate(hourly_demand):
        route_file = out_dir / f"demand_h{hour:02d}.rou.xml"
        _run(
            [
                sys.executable,
                script,
                "-n",
                net_file,
                "-r",
                route_file,
                "-o",
                out_dir / f"trips_h{hour:02d}.xml",
                "--begin",
                hour * 3600,
                "--end",
                (hour + 1) * 3600,
                "--period",
                base_period_s / max(demand, 0.05),
                "--prefix",
                f"h{hour:02d}_",
                "--fringe-factor",
                5,
                "--min-distance",
                300,
                "--seed",
                seed + hour,
                "--validate",
            ]
        )
        files.append(route_file)
    return files


# ------------------------------------------------------------- read the network
def load_sumo_network(net_file: str | Path) -> RoadNetwork:
    """Read a SUMO ``.net.xml`` into a :class:`RoadNetwork` with lon/lat geometry."""
    import sumolib

    net = sumolib.net.readNet(str(net_file))
    g = nx.DiGraph()
    for node in net.getNodes():
        lon, lat = net.convertXY2LonLat(*node.getCoord())
        g.add_node(node.getID(), lon=lon, lat=lat)
    skipped = 0
    for edge in net.getEdges(withInternal=False):
        u, v = edge.getFromNode().getID(), edge.getToNode().getID()
        if g.has_edge(u, v) or u == v:
            skipped += 1
            continue
        geometry = [list(net.convertXY2LonLat(x, y)) for x, y in edge.getShape()]
        g.add_edge(
            u,
            v,
            edge_id=edge.getID(),
            name=edge.getName() or edge.getType().replace("highway.", "").title(),
            road_class=edge.getType().replace("highway.", "") or "unclassified",
            length_m=float(edge.getLength()),
            speed_limit_kph=float(edge.getSpeed() * 3.6),
            lanes=int(edge.getLaneNumber()),
            geometry=geometry,
        )
    if skipped:
        log.info("Skipped %d parallel or looped SUMO edges", skipped)
    return RoadNetwork(g, name=f"SUMO {Path(net_file).stem}")


# ------------------------------------------------------------- run simulation
def run_simulation(
    net_file: str | Path,
    route_files: Sequence[str | Path],
    start: str | pd.Timestamp = "2026-01-05 06:00",
    interval_s: int = 300,
    end_s: int | None = None,
    gui: bool = False,
    extra_args: Sequence[str] = (),
) -> pd.DataFrame:
    """Run SUMO through TraCI and aggregate per-edge measurements every ``interval_s``.

    Edge values are collected with TraCI subscriptions (one round trip per
    step, not per edge), which keeps large networks tractable.
    """
    import traci
    import traci.constants as tc

    cmd = [
        sumo_binary("sumo-gui" if gui else "sumo"),
        "-n",
        str(net_file),
        "-r",
        ",".join(map(str, route_files)),
        "--no-step-log",
        "true",
        "--no-warnings",
        "true",
        "--time-to-teleport",
        "300",
        *extra_args,
    ]
    traci.start(cmd)
    try:
        edges = [e for e in traci.edge.getIDList() if not e.startswith(":")]
        variables = [tc.LAST_STEP_VEHICLE_NUMBER, tc.LAST_STEP_MEAN_SPEED, tc.LAST_STEP_OCCUPANCY]
        for e in edges:
            traci.edge.subscribe(e, variables)
        free_flow = np.array([traci.lane.getMaxSpeed(f"{e}_0") for e in edges]) * 3.6
        lengths_km = np.array([traci.lane.getLength(f"{e}_0") for e in edges]) / 1000.0
        lanes = np.array([traci.edge.getLaneNumber(e) for e in edges])

        start_ts = pd.Timestamp(start)
        step_len = traci.simulation.getDeltaT()
        steps_per_interval = max(1, int(round(interval_s / step_len)))
        n = len(edges)
        acc_speed, acc_occ, acc_veh = np.zeros(n), np.zeros(n), np.zeros(n)
        frames, step = [], 0

        while traci.simulation.getMinExpectedNumber() > 0:
            traci.simulationStep()
            step += 1
            res = traci.edge.getAllSubscriptionResults()
            for i, e in enumerate(edges):
                r = res.get(e)
                if r:
                    acc_veh[i] += r[tc.LAST_STEP_VEHICLE_NUMBER]
                    acc_speed[i] += r[tc.LAST_STEP_MEAN_SPEED] * 3.6  # free-flow speed when empty
                    acc_occ[i] += r[tc.LAST_STEP_OCCUPANCY] / 100.0
            if step % steps_per_interval == 0:
                speed = acc_speed / steps_per_interval
                veh = acc_veh / steps_per_interval
                density = veh / np.maximum(lengths_km * lanes, 1e-3)  # veh/km/lane
                frames.append(
                    pd.DataFrame(
                        {
                            "timestamp": start_ts + pd.Timedelta(seconds=step * step_len),
                            "edge_id": edges,
                            "mean_speed_kph": speed.round(2),
                            "free_flow_kph": free_flow.round(2),
                            "congestion": congestion_index(speed, free_flow).round(4),
                            "occupancy": (acc_occ / steps_per_interval).round(4),
                            "flow_vph": (density * lanes * speed).round(1),
                            "vehicle_count": np.round(veh).astype(int),
                        }
                    )
                )
                acc_speed[:], acc_occ[:], acc_veh[:] = 0, 0, 0
            if end_s is not None and step * step_len >= end_s:
                break
    finally:
        traci.close()

    if not frames:
        raise RuntimeError("Simulation ended before the first aggregation interval")
    return pd.concat(frames, ignore_index=True)


def run_pipeline(
    bbox: tuple[float, float, float, float],
    workdir: str | Path,
    hourly_demand: Sequence[float] = DEFAULT_HOURLY_DEMAND,
    start: str = "2026-01-05 06:00",
    interval_s: int = 300,
) -> tuple[RoadNetwork, pd.DataFrame]:
    """End to end: download OSM for ``bbox``, build the SUMO net, simulate."""
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    osm_file = download_osm(bbox, workdir / "map.osm.xml")
    net_file = build_sumo_network(osm_file, workdir / "map.net.xml")
    network = load_sumo_network(net_file)  # before simulating, so a projection problem fails fast
    routes = generate_routes(net_file, workdir, hourly_demand)
    observations = run_simulation(net_file, routes, start=start, interval_s=interval_s, end_s=len(hourly_demand) * 3600)
    observations = observations[observations["edge_id"].isin(network.edge_ids)].reset_index(drop=True)
    return network, observations
