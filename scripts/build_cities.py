"""Build every city shown in the README, and add map detail to any city missing it.

    python scripts/build_cities.py                 # all cities
    python scripts/build_cities.py --only canada   # one group

Builds run one at a time with a pause in between, and failed builds are retried
once, to stay within the public OpenStreetMap services' fair-use limits.
"""

from __future__ import annotations

import argparse
import json
import time

from smart_traffic.registry import CityRegistry, CityRequest, slugify

# (query, radius_m, road_level, slug or None)
CITIES: dict[str, list[tuple[str, int, str, str | None]]] = {
    "world": [
        ("Tokyo, Japan", 2500, "all", None),
        ("Riyadh, Saudi Arabia", 5000, "all", None),
        ("Manhattan, New York", 2500, "all", None),
        ("São Paulo, Brazil", 2500, "all", None),
        ("London, United Kingdom", 2500, "all", None),
        ("Nairobi, Kenya", 3000, "all", None),
        ("Tehran, Iran", 3000, "all", None),
        ("Seoul, South Korea", 2500, "all", None),
        ("Beijing, China", 3500, "all", None),
        ("Johannesburg, South Africa", 3000, "all", None),
        ("Baku, Azerbaijan", 3000, "all", None),
        ("Monaco", 1500, "all", None),
        ("Berlin, Germany", 2500, "all", None),
    ],
    "canada": [
        ("Toronto, Ontario, Canada", 3000, "all", None),
        ("Calgary, Alberta, Canada", 3000, "all", None),
        ("Vancouver, British Columbia, Canada", 2500, "all", None),
        ("Montreal, Quebec, Canada", 3000, "all", None),
        ("Edmonton, Alberta, Canada", 3000, "all", None),
        ("London, Ontario, Canada", 2500, "all", None),
        ("Kitchener, Ontario, Canada", 4500, "all", "kitchener-waterloo"),
        ("Kelowna, British Columbia, Canada", 2500, "all", None),
        ("Quebec City, Quebec, Canada", 2500, "all", None),
        ("Victoria, British Columbia, Canada", 2000, "all", None),
    ],
    "gta": [
        ("Mississauga, Ontario, Canada", 3000, "all", None),
        ("Brampton, Ontario, Canada", 3000, "all", None),
        ("Markham, Ontario, Canada", 3000, "all", None),
        ("Vaughan, Ontario, Canada", 3000, "all", None),
        ("Richmond Hill, Ontario, Canada", 3000, "all", None),
        ("Oakville, Ontario, Canada", 3000, "all", None),
        ("Burlington, Ontario, Canada", 3000, "all", None),
        ("Oshawa, Ontario, Canada", 3000, "all", None),
        ("Whitby, Ontario, Canada", 3000, "all", None),
        ("Ajax, Ontario, Canada", 3000, "all", None),
        ("Pickering, Ontario, Canada", 3000, "all", None),
        ("Milton, Ontario, Canada", 3000, "all", None),
        ("Newmarket, Ontario, Canada", 3000, "all", None),
    ],
    "metro-vancouver": [
        ("Burnaby, British Columbia, Canada", 3000, "all", None),
        ("Surrey, British Columbia, Canada", 3500, "all", None),
        ("Richmond, British Columbia, Canada", 3000, "all", None),
        ("Coquitlam, British Columbia, Canada", 3000, "all", None),
        ("North Vancouver, British Columbia, Canada", 2500, "all", None),
        ("West Vancouver, British Columbia, Canada", 2500, "all", None),
        ("New Westminster, British Columbia, Canada", 2500, "all", None),
        ("Delta, British Columbia, Canada", 3000, "all", None),
        ("Langley, British Columbia, Canada", 2500, "all", None),
        ("Maple Ridge, British Columbia, Canada", 2500, "all", None),
        ("Port Coquitlam, British Columbia, Canada", 2500, "all", None),
        ("Port Moody, British Columbia, Canada", 2500, "all", None),
        ("White Rock, British Columbia, Canada", 2000, "all", None),
        ("Pitt Meadows, British Columbia, Canada", 2000, "all", None),
    ],
    "usa": [
        ("Atlanta, Georgia, USA", 3000, "all", None),
        ("Boston, Massachusetts, USA", 2500, "all", None),
        ("Los Angeles, California, USA", 3500, "all", None),
        ("San Diego, California, USA", 3000, "all", None),
        ("Chicago, Illinois, USA", 3000, "all", None),
        ("Houston, Texas, USA", 3000, "all", None),
        ("Phoenix, Arizona, USA", 3000, "all", None),
        ("Philadelphia, Pennsylvania, USA", 3000, "all", None),
        ("San Antonio, Texas, USA", 3000, "all", None),
        ("Dallas, Texas, USA", 3000, "all", None),
        ("Austin, Texas, USA", 3000, "all", None),
        ("San Francisco, California, USA", 3000, "all", None),
        ("Seattle, Washington, USA", 3000, "all", None),
        ("Washington, District of Columbia, USA", 3000, "all", None),
        ("Miami, Florida, USA", 3000, "all", None),
        ("Denver, Colorado, USA", 3000, "all", None),
        ("Las Vegas, Nevada, USA", 3000, "all", None),
        ("Nashville, Tennessee, USA", 3000, "all", None),
        ("Detroit, Michigan, USA", 3000, "all", None),
        ("Minneapolis, Minnesota, USA", 3000, "all", None),
        ("Portland, Oregon, USA", 3000, "all", None),
    ],
    "europe": [
        ("Paris, France", 3000, "all", None),
        ("Madrid, Spain", 3000, "all", None),
        ("Barcelona, Spain", 3000, "all", None),
        ("Rome, Italy", 3000, "all", None),
        ("Milan, Italy", 3000, "all", None),
        ("Amsterdam, Netherlands", 2500, "all", None),
        ("Brussels, Belgium", 2500, "all", None),
        ("Vienna, Austria", 3000, "all", None),
        ("Munich, Germany", 3000, "all", None),
        ("Hamburg, Germany", 3000, "all", None),
        ("Zurich, Switzerland", 2500, "all", None),
        ("Prague, Czechia", 3000, "all", None),
        ("Warsaw city, Poland", 3000, "all", "warsaw-poland", "Warsaw"),
        ("Budapest, Budapest, Hungary", 3000, "all", "budapest-hungary"),
        ("Copenhagen, Denmark", 2500, "all", None),
        ("Stockholm, Sweden", 2500, "all", None),
        ("Oslo, Norway", 2500, "all", None),
        ("Helsinki, Finland", 2500, "all", None),
        ("Dublin, Ireland", 2500, "all", None),
        ("Lisbon, Portugal", 2500, "all", None),
        ("Athens, Greece", 3000, "all", None),
        ("Istanbul, Turkey", 3000, "all", None),
    ],
    "africa": [
        ("Cairo, Egypt", 3000, "all", None),
        ("Alexandria, Egypt", 3000, "all", None),
        ("Giza, Egypt", 3000, "all", None),
        ("Casablanca, Morocco", 3000, "all", None),
        ("Rabat, Morocco", 3000, "all", None),
        ("Marrakesh, Morocco", 3000, "all", None),
        ("Fes, Morocco", 3000, "all", None),
        ("Tangier, Morocco", 3000, "all", None),
        ("Algiers, Algeria", 3000, "all", None),
        ("Oran, Algeria", 3000, "all", None),
        ("Constantine, Algeria", 3000, "all", None),
        ("Tunis, Tunisia", 3000, "all", None),
        ("Sfax, Tunisia", 3000, "all", None),
        ("Tripoli, Libya", 3000, "all", None),
        ("Benghazi, Libya", 3000, "all", None),
        ("Khartoum, Sudan", 3000, "all", None),
        ("Nouakchott, Mauritania", 3000, "all", None),
        ("Lagos, Nigeria", 3000, "all", None),
        ("Accra, Ghana", 3000, "all", None),
        ("Addis Ababa, Ethiopia", 3000, "all", None),
        ("Dar es Salaam, Tanzania", 3000, "all", None),
        ("Kinshasa, DR Congo", 3000, "all", None),
        ("Dakar, Senegal", 3000, "all", None),
        ("Abidjan, Ivory Coast", 3000, "all", None),
        ("Kampala, Uganda", 3000, "all", None),
        ("Cape Town, South Africa", 3000, "all", None),
        ("Luanda, Angola", 3000, "all", None),
    ],
    "iran": [
        ("Mashhad, Iran", 3000, "all", None),
        ("Isfahan, Iran", 3000, "all", None),
        ("Karaj, Iran", 3000, "all", None),
        ("Shiraz, Iran", 3000, "all", None),
        ("Tabriz, Iran", 3000, "all", None),
        ("Qom, Iran", 3000, "all", None),
        ("Ahvaz, Iran", 3000, "all", None),
        ("Kermanshah, Kermanshah Province, Iran", 3000, "all", None),
        ("Urmia, Iran", 3000, "all", None),
        ("Rasht, Iran", 3000, "all", None),
        ("Kerman, Kerman Province, Iran", 3000, "all", None),
        ("Yazd, Yazd Province, Iran", 3000, "all", None),
        ("Hamadan, Hamadan Province, Iran", 3000, "all", None),
        ("Arak, Iran", 3000, "all", None),
        ("Bandar Abbas, Iran", 3000, "all", None),
        ("Zahedan, Iran", 3000, "all", None),
    ],
    "gulf": [
        ("Jeddah, Saudi Arabia", 4000, "all", None),
        ("Dubai, United Arab Emirates", 4000, "all", None),
        ("Doha, Qatar", 3500, "all", None),
    ],
}


def build(registry: CityRegistry, req: CityRequest, pause: float) -> bool:
    """Build one city, retrying once; print a one-line result."""
    for attempt in (1, 2):
        job = registry.wait(registry.submit(req).slug)
        if job.state == "ready":
            s = registry.get(job.slug)
            m = s.predictor.metrics
            print(
                f"✓ {job.slug}: {len(s.network):,} segments · {s.locale.timezone} · "
                f"MAE {m['mae']:.3f} vs {m['persistence_mae']:.3f}",
                flush=True,
            )
            return True
        print(f"✗ {job.slug} attempt {attempt}: {job.error}", flush=True)
        time.sleep(pause * 3)
    return False


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--only", choices=sorted(CITIES), help="build just one group")
    parser.add_argument("--pause", type=float, default=20, help="seconds between builds")
    parser.add_argument("--rebuild", action="store_true", help="rebuild cities whose road level or radius changed")
    args = parser.parse_args()

    registry = CityRegistry(args.data_dir)
    groups = [args.only] if args.only else list(CITIES)
    todo = [c for g in groups for c in CITIES[g]]
    failed = []
    for query, radius, level, slug, *extra in todo:
        name = extra[0] if extra else None
        target = slug or slugify(query)
        if registry.exists(target) and args.rebuild:
            meta = json.loads((registry.path(target) / "meta.json").read_text())
            if meta.get("road_level") == level and meta.get("radius_m") == radius:
                print(f"✓ {target} (already {level})")
                continue
            context = None
            if (registry.path(target) / "context.json.gz").exists():
                from smart_traffic.network.context import load_context

                context = load_context(registry.path(target))
            req = CityRequest(query, radius_m=radius, road_level=level, slug=target, context=context, name=name)
            ok = build(registry, req, args.pause)
            if not ok:
                failed.append(target)
            time.sleep(args.pause)
            continue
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
        req = CityRequest(query, radius_m=radius, road_level=level, slug=target, name=name)
        if not build(registry, req, args.pause):
            failed.append(target)
        time.sleep(args.pause)
    if failed:
        print("Failed:", ", ".join(failed))


if __name__ == "__main__":
    main()
