"""Build every city shown in the README, and add map detail to any city missing it.

    python scripts/build_cities.py                 # all cities
    python scripts/build_cities.py --only canada   # one group

Builds run one at a time with a pause in between, and failed builds are retried
once, to stay within the public OpenStreetMap services' fair-use limits.
"""

from __future__ import annotations

import argparse
import time

from smart_traffic.registry import CityRegistry, CityRequest, slugify

# (query, radius_m, road_level, slug or None)
CITIES: dict[str, list[tuple[str, int, str, str | None]]] = {
    "world": [
        ("Tokyo, Japan", 2500, "drive", None),
        ("Riyadh, Saudi Arabia", 5000, "major", None),
        ("Manhattan, New York", 2500, "drive", None),
        ("São Paulo, Brazil", 2500, "drive", None),
        ("London, United Kingdom", 2500, "drive", None),
        ("Nairobi, Kenya", 3000, "drive", None),
        ("Tehran, Iran", 3000, "drive", None),
        ("Seoul, South Korea", 2500, "drive", None),
        ("Beijing, China", 3500, "drive", None),
        ("Johannesburg, South Africa", 3000, "drive", None),
        ("Baku, Azerbaijan", 3000, "drive", None),
        ("Monaco", 1500, "all", None),
        ("Berlin, Germany", 2500, "drive", None),
    ],
    "canada": [
        ("Toronto, Ontario, Canada", 3000, "drive", None),
        ("Calgary, Alberta, Canada", 3000, "drive", None),
        ("Vancouver, British Columbia, Canada", 2500, "drive", None),
        ("Montreal, Quebec, Canada", 3000, "drive", None),
        ("Edmonton, Alberta, Canada", 3000, "drive", None),
        ("London, Ontario, Canada", 2500, "drive", None),
        ("Kitchener, Ontario, Canada", 4500, "drive", "kitchener-waterloo"),
        ("Kelowna, British Columbia, Canada", 2500, "drive", None),
        ("Quebec City, Quebec, Canada", 2500, "drive", None),
        ("Victoria, British Columbia, Canada", 2000, "drive", None),
    ],
    "gta": [
        ("Mississauga, Ontario, Canada", 3000, "drive", None),
        ("Brampton, Ontario, Canada", 3000, "drive", None),
        ("Markham, Ontario, Canada", 3000, "drive", None),
        ("Vaughan, Ontario, Canada", 3000, "drive", None),
        ("Richmond Hill, Ontario, Canada", 3000, "drive", None),
        ("Oakville, Ontario, Canada", 3000, "drive", None),
        ("Burlington, Ontario, Canada", 3000, "drive", None),
        ("Oshawa, Ontario, Canada", 3000, "drive", None),
        ("Whitby, Ontario, Canada", 3000, "drive", None),
        ("Ajax, Ontario, Canada", 3000, "drive", None),
        ("Pickering, Ontario, Canada", 3000, "drive", None),
        ("Milton, Ontario, Canada", 3000, "drive", None),
        ("Newmarket, Ontario, Canada", 3000, "drive", None),
    ],
    "usa": [
        ("Atlanta, Georgia, USA", 3000, "drive", None),
        ("Boston, Massachusetts, USA", 2500, "drive", None),
        ("Los Angeles, California, USA", 3500, "drive", None),
        ("San Diego, California, USA", 3000, "drive", None),
    ],
    "gulf": [
        ("Jeddah, Saudi Arabia", 4000, "major", None),
        ("Dubai, United Arab Emirates", 4000, "drive", None),
        ("Doha, Qatar", 3500, "drive", None),
    ],
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--only", choices=sorted(CITIES), help="build just one group")
    parser.add_argument("--pause", type=float, default=20, help="seconds between builds")
    args = parser.parse_args()

    registry = CityRegistry(args.data_dir)
    groups = [args.only] if args.only else list(CITIES)
    todo = [c for g in groups for c in CITIES[g]]
    failed = []
    for query, radius, level, slug in todo:
        target = slug or slugify(query)
        if registry.exists(target):
            if not (registry.path(target) / "context.json.gz").exists():
                try:
                    registry.add_context(target)
                    print(f"✓ {target}: added map detail", flush=True)
                except Exception as exc:  # noqa: BLE001
                    print(f"✗ {target} map detail: {exc}", flush=True)
                time.sleep(args.pause)
            else:
                print(f"✓ {target} (exists)")
            continue
        for attempt in (1, 2):
            req = CityRequest(query, radius_m=radius, road_level=level, slug=target)
            job = registry.wait(registry.submit(req).slug)
            if job.state == "ready":
                s = registry.get(job.slug)
                m = s.predictor.metrics
                print(
                    f"✓ {job.slug}: {len(s.network):,} segments · {s.locale.timezone} · "
                    f"MAE {m['mae']:.3f} vs {m['persistence_mae']:.3f}",
                    flush=True,
                )
                break
            print(f"✗ {job.slug} attempt {attempt}: {job.error}", flush=True)
            time.sleep(args.pause * 3)
        else:
            failed.append(target)
        time.sleep(args.pause)
    if failed:
        print("Failed:", ", ".join(failed))


if __name__ == "__main__":
    main()
