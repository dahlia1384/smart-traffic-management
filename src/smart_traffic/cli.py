"""Command line interface: ``smart-traffic <command>``."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from .config import get_settings


def _bbox(value: str) -> tuple[float, float, float, float]:
    parts = [float(p) for p in value.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("bbox must be south,west,north,east")
    return parts[0], parts[1], parts[2], parts[3]


def cmd_bootstrap(args: argparse.Namespace) -> None:
    from .service import TrafficService

    service = TrafficService.bootstrap_synthetic(
        rows=args.rows, cols=args.cols, days=args.days, horizon_steps=args.horizon, seed=args.seed
    )
    service.save(args.data_dir)
    _report(service, args.data_dir)


def cmd_osm(args: argparse.Namespace) -> None:
    from .network.osm import load_osm_network
    from .service import TrafficService

    point = tuple(float(p) for p in args.point.split(",")) if args.point else None
    network = load_osm_network(place=args.place, point=point, dist_m=args.dist)
    print(f"Loaded {len(network)} road segments from OpenStreetMap")
    service = TrafficService.bootstrap_synthetic(
        days=args.days, horizon_steps=args.horizon, network=network, source="osm+synthetic-demand"
    )
    service.save(args.data_dir)
    _report(service, args.data_dir)


def cmd_sumo(args: argparse.Namespace) -> None:
    from .service import TrafficService
    from .simulation.sumo import run_pipeline

    demand = [float(x) for x in args.demand.split(",")]
    network, obs = run_pipeline(args.bbox, Path(args.data_dir) / "sumo", hourly_demand=demand,
                                start=args.start, interval_s=args.interval * 60)
    service = TrafficService(network, obs, interval_minutes=args.interval, source="osm+sumo")
    service.retrain(args.horizon)
    service.save(args.data_dir)
    _report(service, args.data_dir)


def cmd_train(args: argparse.Namespace) -> None:
    from .service import TrafficService

    service = TrafficService.load(args.data_dir)
    service.retrain(args.horizon)
    service.save(args.data_dir)
    _report(service, args.data_dir)


def cmd_serve(args: argparse.Namespace) -> None:
    import os

    import uvicorn

    os.environ["SMART_TRAFFIC_DATA_DIR"] = str(Path(args.data_dir).resolve())
    uvicorn.run("smart_traffic.api.app:app", host=args.host, port=args.port, reload=args.reload)


def _report(service, data_dir) -> None:
    print(f"Saved {len(service.network)} edges and {len(service.observations):,} observations to {data_dir}")
    if service.predictor:
        m = service.predictor.metrics
        print(
            f"Model (+{service.predictor.horizon_minutes} min): MAE {m['mae']:.3f} "
            f"vs persistence {m['persistence_mae']:.3f} "
            f"({m['improvement_over_persistence_pct']}% better), R² {m['r2']:.3f}; "
            f"rush hour MAE {m['peak_mae']} vs {m['peak_persistence_mae']}"
        )
    top = service.bottlenecks(5)
    print("Top bottlenecks:")
    for edge_id, row in top.iterrows():
        print(f"  {int(row['rank'])}. {row['name']} [{edge_id}] score {row['score']:.3f}")


def main(argv: list[str] | None = None) -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(prog="smart-traffic", description=__doc__)
    parser.add_argument("--data-dir", default=str(settings.data_dir), help="where data and models are stored")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("bootstrap", help="synthetic city grid + synthetic traffic + model")
    p.add_argument("--rows", type=int, default=8)
    p.add_argument("--cols", type=int, default=8)
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--horizon", type=int, default=settings.horizon_steps, help="steps ahead to predict")
    p.add_argument("--seed", type=int, default=0)
    p.set_defaults(func=cmd_bootstrap)

    p = sub.add_parser("osm", help="real OSM road network + synthetic demand + model")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--place", help='e.g. "Kelowna, British Columbia, Canada"')
    g.add_argument("--point", help="lat,lon")
    p.add_argument("--dist", type=float, default=1500, help="radius in metres for --point")
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--horizon", type=int, default=settings.horizon_steps)
    p.set_defaults(func=cmd_osm)

    p = sub.add_parser("sumo", help="OSM -> SUMO microsimulation -> model")
    p.add_argument("--bbox", type=_bbox, required=True, help="south,west,north,east")
    p.add_argument("--demand", default="0.6,1.0,0.8,0.7,0.9,1.0", help="relative demand per simulated hour")
    p.add_argument("--start", default="2026-01-05 06:00", help="wall-clock time of simulation start")
    p.add_argument("--interval", type=int, default=5, help="aggregation interval in minutes")
    p.add_argument("--horizon", type=int, default=settings.horizon_steps)
    p.set_defaults(func=cmd_sumo)

    p = sub.add_parser("train", help="retrain the model on stored observations")
    p.add_argument("--horizon", type=int, default=settings.horizon_steps)
    p.set_defaults(func=cmd_train)

    p = sub.add_parser("serve", help="run the API and dashboard")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--reload", action="store_true")
    p.set_defaults(func=cmd_serve)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s")
    args.func(args)


if __name__ == "__main__":
    main()
