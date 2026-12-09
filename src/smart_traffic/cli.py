"""Command line interface: ``smart-traffic <command>``.

Examples::

    smart-traffic demo
    smart-traffic city add "Nairobi, Kenya" --radius 3000
    smart-traffic city add "Riyadh, Saudi Arabia" --level major --radius 6000
    smart-traffic city list
    smart-traffic serve
"""

from __future__ import annotations

import argparse
import logging

from .config import get_settings
from .regional import DAY_NAMES


def _registry(args: argparse.Namespace):
    from .registry import CityRegistry

    return CityRegistry(args.data_dir)


def cmd_demo(args: argparse.Namespace) -> None:
    from .registry import DEMO_SLUG
    from .service import TrafficService

    service = TrafficService.bootstrap_synthetic(
        rows=args.rows,
        cols=args.cols,
        days=args.days,
        horizon_steps=args.horizon,
        seed=args.seed,
        meta={
            "name": "Demo grid",
            "display_name": "Synthetic demo city (Vancouver, Canada)",
            "country": "Canada",
            "center": [49.2827, -123.1207],
        },
    )
    _registry(args).put(DEMO_SLUG, service)
    _report(service)


def cmd_city_add(args: argparse.Namespace) -> None:
    from .regional import parse_days
    from .registry import CityRequest

    registry = _registry(args)
    req = CityRequest(
        query=args.query,
        radius_m=args.radius,
        road_level=args.level,
        days=args.days,
        engine=args.engine,
        weekend_days=parse_days(args.weekend) if args.weekend else None,
        slug=args.slug,
    )
    job = registry.submit(req)
    print(f"Building {job.slug} …")
    job = registry.wait(job.slug)
    if job.state != "ready":
        raise SystemExit(f"Failed: {job.error}")
    _report(registry.get(job.slug))


def cmd_city_list(args: argparse.Namespace) -> None:
    cities = _registry(args).list()
    if not cities:
        print('No cities yet. Try: smart-traffic demo  or  smart-traffic city add "Lisbon, Portugal"')
    for c in cities:
        cong = c.get("latest_mean_congestion")
        print(
            f"{c['slug']:<28} {c['name']:<24} {c.get('country') or '':<18} "
            f"{c.get('edges') or 0:>6} segments  {c.get('timezone') or '':<22} "
            f"{'' if cong is None else f'{cong:.0%} congested'}"
        )


def cmd_city_remove(args: argparse.Namespace) -> None:
    _registry(args).delete(args.slug)
    print(f"Removed {args.slug}")


def cmd_city_detail(args: argparse.Namespace) -> None:
    registry = _registry(args)
    slugs = (
        [c["slug"] for c in registry.list() if c["state"] == "ready" and c["slug"] != "demo"]
        if args.all
        else args.slugs
    )
    for slug in slugs:
        ctx = registry.add_context(slug)
        counts = ", ".join(f"{len(f['geometry']['coordinates'])} {f['properties']['kind']}" for f in ctx["features"])
        print(f"{slug}: {counts}")


def cmd_train(args: argparse.Namespace) -> None:
    registry = _registry(args)
    service = registry.get(args.city)
    service.retrain(args.horizon)
    registry.put(args.city, service)
    _report(service)


def cmd_serve(args: argparse.Namespace) -> None:
    import os
    from pathlib import Path

    import uvicorn

    os.environ["SMART_TRAFFIC_DATA_DIR"] = str(Path(args.data_dir).resolve())
    uvicorn.run("smart_traffic.api.app:app", host=args.host, port=args.port, reload=args.reload)


def _report(service) -> None:
    loc = service.locale
    weekend = "/".join(DAY_NAMES[d] for d in loc.weekend_days)
    print(f"{service.meta.get('display_name') or service.network.name}")
    print(
        f"  {len(service.network):,} road segments · {service.matrix.size:,} measurements · "
        f"tz {loc.timezone} · weekend {weekend}"
        f" · drives on the {loc.driving_side} · {loc.speed_unit}"
    )
    if service.predictor:
        m = service.predictor.metrics
        print(
            f"  Forecast +{service.predictor.horizon_minutes} min: MAE {m['mae']:.3f} vs persistence "
            f"{m['persistence_mae']:.3f} ({m['improvement_over_persistence_pct']}% better), R² {m['r2']:.3f}; "
            f"rush hour MAE {m['peak_mae']} vs {m['peak_persistence_mae']}"
        )
    print("  Top bottlenecks:")
    for edge_id, row in service.bottlenecks(5).iterrows():
        print(f"    {int(row['rank'])}. {row['name']} [{edge_id}] score {row['score']:.3f}")


def main(argv: list[str] | None = None) -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        prog="smart-traffic", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--data-dir", default=str(settings.data_dir), help="where cities are stored")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("demo", help="(re)build the synthetic demo city")
    p.add_argument("--rows", type=int, default=8)
    p.add_argument("--cols", type=int, default=8)
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--horizon", type=int, default=settings.horizon_steps, help="steps ahead to predict")
    p.add_argument("--seed", type=int, default=0)
    p.set_defaults(func=cmd_demo)

    city = sub.add_parser("city", help="manage cities").add_subparsers(dest="city_command", required=True)
    p = city.add_parser("add", help="build any city from OpenStreetMap")
    p.add_argument("query", help='a place name, e.g. "São Paulo, Brazil"')
    p.add_argument("--radius", type=float, default=3000, help="metres around the city centre (default 3000)")
    p.add_argument(
        "--level",
        choices=["major", "drive", "all"],
        default="drive",
        help="major = motorway..secondary, drive = + tertiary, all = + residential",
    )
    p.add_argument("--days", type=int, default=7, help="days of traffic to simulate")
    p.add_argument("--engine", choices=["synthetic", "sumo"], default="synthetic")
    p.add_argument("--weekend", help="override the local weekend, e.g. fri,sat")
    p.add_argument("--slug", help="folder / URL name (default: from the query)")
    p.set_defaults(func=cmd_city_add)
    p = city.add_parser("list", help="list cities")
    p.set_defaults(func=cmd_city_list)
    p = city.add_parser("detail", help="download map detail (streets, water, parks, rail) for cities")
    p.add_argument("slugs", nargs="*")
    p.add_argument("--all", action="store_true", help="every city")
    p.set_defaults(func=cmd_city_detail)
    p = city.add_parser("remove", help="delete a city's data")
    p.add_argument("slug")
    p.set_defaults(func=cmd_city_remove)

    p = sub.add_parser("train", help="retrain a city's model")
    p.add_argument("--city", default="demo")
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
