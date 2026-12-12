"""Generate the README figures from the cities stored in ``data/cities``.

    pip install -e ".[figures]"
    python scripts/make_figures.py            # writes docs/figures/*.png
    python scripts/make_figures.py --data-dir data --out docs/figures

Each figure is computed from real model output; nothing is hand-drawn.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.collections import LineCollection, PolyCollection  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

from smart_traffic.network.context import load_context  # noqa: E402
from smart_traffic.prediction.features import FEATURE_COLUMNS, build_features  # noqa: E402
from smart_traffic.prediction.model import CongestionPredictor  # noqa: E402
from smart_traffic.regional import DAY_NAMES  # noqa: E402
from smart_traffic.registry import region_from_display_name  # noqa: E402
from smart_traffic.service import MODEL_FILE, TrafficService  # noqa: E402

# Congestion ramp: the same stops as the dashboard (traffic-map convention).
CONGESTION = LinearSegmentedColormap.from_list(
    "congestion", [(0, "#22c55e"), (0.25, "#a3e635"), (0.5, "#facc15"), (0.75, "#f97316"), (1, "#dc2626")]
)
# Validated categorical slots (light surface) + neutral reference ink.
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
INK, INK2, GRID, REF = "#191919", "#666666", "#e6e6e6", "#9a9a9a"
DARK_BG, DARK_INK, DARK_INK2 = "#0a0c11", "#e9ecf2", "#8790a3"

plt.rcParams.update(
    {
        # Fallbacks so Japanese, Korean, Chinese and Arabic-script street names render.
        "font.family": [
            f
            for f in (
                "DejaVu Sans",
                "Hiragino Sans",
                "Apple SD Gothic Neo",
                "Hiragino Sans GB",
                "Arial Unicode MS",
                "Noto Sans CJK JP",
            )
            if f == "DejaVu Sans" or any(e.name == f for e in font_manager.fontManager.ttflist)
        ],
        "font.size": 11,
        "axes.edgecolor": GRID,
        "axes.labelcolor": INK2,
        "axes.titlecolor": INK,
        "axes.titleweight": "bold",
        "axes.titlesize": 12,
        "axes.titlelocation": "left",
        "xtick.color": INK2,
        "ytick.color": INK2,
        "axes.grid": True,
        "grid.color": GRID,
        "grid.linewidth": 0.8,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.spines.left": False,
        "legend.frameon": False,
        "savefig.dpi": 200,
        "savefig.bbox": "tight",
    }
)


def load_city(data_dir: Path, slug: str) -> TrafficService:
    d = data_dir / "cities" / slug
    s = TrafficService.load(d)
    s.context = load_context(d)
    return s


class LazyCities:
    """Loads a city when it is used and keeps nothing: there are too many to hold at once."""

    def __init__(self, data_dir: Path):
        self.data_dir = data_dir

    def __contains__(self, slug: str) -> bool:
        return (self.data_dir / "cities" / slug / "meta.json").exists()

    def __getitem__(self, slug: str) -> TrafficService:
        return load_city(self.data_dir, slug)


@dataclass
class CityStats:
    """What the all-city figures need, without holding every city's traffic in memory."""

    meta: dict
    predictor: CongestionPredictor | None
    edges: int


def load_stats(data_dir: Path) -> dict[str, CityStats]:
    out = {}
    for d in sorted((data_dir / "cities").iterdir()):
        if not (d / "meta.json").exists() or d.name == "demo":
            continue
        meta = json.loads((d / "meta.json").read_text())
        model = d / MODEL_FILE
        out[d.name] = CityStats(
            meta, CongestionPredictor.load(model) if model.exists() else None, int(meta.get("edges") or 0)
        )
    return out


def label(s: TrafficService | CityStats) -> str:
    """Short city label: the first part of the place name that was searched for."""
    return s.meta.get("name") or s.meta.get("slug", "")


def evening_peak(s: TrafficService) -> pd.Timestamp:
    """Latest local workday 17:30."""
    for ts in s.timestamps[::-1]:
        if ts.hour == 17 and ts.minute == 30 and ts.day_of_week not in s.locale.weekend_days:
            return ts
    return s.timestamps[-1]


# Detail layer colours: the same as the dashboard.
CONTEXT_STYLE = {
    "green": {"facecolor": "#12241a"},
    "water": {"facecolor": "#0d2033"},
    "waterway": {"color": "#173350", "lw": 1.6},
    "coastline": {"color": "#22476b", "lw": 0.9},
    "rail": {"color": "#3b4254", "lw": 0.5, "ls": (0, (3, 3))},
    "street": {"color": "#252c3a", "lw": 0.45},
}


def draw_context(ax, s: TrafficService, scale: float = 1.0) -> None:
    """Minor streets, water, parks and rail under the traffic layer."""
    ctx = getattr(s, "context", None)
    if not ctx:
        return
    for f in ctx["features"]:
        kind, geom = f["properties"]["kind"], f["geometry"]
        style = CONTEXT_STYLE[kind]
        if geom["type"] == "MultiPolygon":
            rings = [poly[0] for poly in geom["coordinates"]]
            ax.add_collection(PolyCollection(rings, facecolors=style["facecolor"], edgecolors="none", zorder=0))
        else:
            ax.add_collection(
                LineCollection(
                    geom["coordinates"],
                    colors=style["color"],
                    linewidths=style["lw"] * scale,
                    linestyles=style.get("ls", "solid"),
                    zorder=1,
                )
            )


def draw_network(ax, s: TrafficService, values: pd.Series, lw_scale: float = 1.0) -> None:
    segs, colors, widths = [], [], []
    table = s.network.edge_table()
    for _, _, d in s.network.graph.edges(data=True):
        v = values.get(d["edge_id"])
        if v is None or np.isnan(v):
            continue
        segs.append(d["geometry"])
        colors.append(CONGESTION(float(v)))
        widths.append((0.35 + 0.25 * table.at[d["edge_id"], "lanes"]) * lw_scale)
    draw_context(ax, s, scale=0.8 if lw_scale < 1 else 1.0)
    ax.add_collection(LineCollection(segs, colors=colors, linewidths=widths, capstyle="round", zorder=2))
    lon0, lat0, lon1, lat1 = s.network.bounds()
    ax.set_xlim(lon0, lon1)
    ax.set_ylim(lat0, lat1)
    ax.set_aspect(1 / np.cos(np.radians((lat0 + lat1) / 2)))
    ax.axis("off")


# --------------------------------------------------------------------- figures
def fig_city_grid(cities: LazyCities, out: Path, slugs: list[str]) -> None:
    slugs = [s for s in slugs if s in cities]
    cols = 4
    rows = int(np.ceil(len(slugs) / cols))
    fig, axes = plt.subplots(rows, cols, figsize=(16, 4.3 * rows), facecolor=DARK_BG)
    for ax in np.ravel(axes):
        ax.set_facecolor(DARK_BG)
        ax.axis("off")
    for ax, slug in zip(np.ravel(axes), slugs, strict=False):
        s = cities[slug]
        ts = evening_peak(s)
        draw_network(ax, s, s.frames["congestion"].loc[ts], lw_scale=0.9 if len(s.network) > 2500 else 1.2)
        country = s.meta.get("country") or ""
        ax.set_title(label(s), color=DARK_INK, fontsize=14, loc="left", pad=22)
        ax.text(
            0,
            1.01,
            f"{country} · {DAY_NAMES[ts.day_of_week].title()} {ts:%H:%M} local · {len(s.network):,} segments",
            transform=ax.transAxes,
            color=DARK_INK2,
            fontsize=9.5,
            va="bottom",
        )
    cax = fig.add_axes([0.35, 0.02, 0.3, 0.012])
    cb = fig.colorbar(plt.cm.ScalarMappable(cmap=CONGESTION), cax=cax, orientation="horizontal")
    cb.set_ticks([0, 0.25, 0.5, 0.75, 1], labels=["Free", "", "Heavy", "", "Standstill"])
    cb.ax.tick_params(colors=DARK_INK2, labelsize=10, length=0)
    cb.outline.set_visible(False)
    fig.text(
        0.5,
        0.045,
        "Congestion index (1 − speed / free-flow speed) at the evening rush hour",
        ha="center",
        color=DARK_INK2,
        fontsize=10.5,
    )
    fig.subplots_adjust(left=0.01, right=0.99, top=0.95, bottom=0.08, wspace=0.05, hspace=0.18)
    fig.savefig(out / "cities_grid.png", facecolor=DARK_BG)
    plt.close(fig)


def fig_weekly_profiles(cities: LazyCities, out: Path, slugs: list[str]) -> None:
    slugs = [s for s in slugs if s in cities]
    fig, axes = plt.subplots(len(slugs), 1, figsize=(11, 1.9 * len(slugs) + 0.6), sharex=True, sharey=True)
    for ax, slug in zip(np.atleast_1d(axes), slugs, strict=True):
        s = cities[slug]
        series = s.citywide(hours=None)
        idx = pd.DatetimeIndex(series.index)
        week_hour = idx.day_of_week * 24 + idx.hour + idx.minute / 60
        order = np.argsort(week_hour)
        for wd in s.locale.weekend_days:
            ax.axvspan(wd * 24, wd * 24 + 24, color="#f1f1f1", zorder=0, lw=0)
        ax.plot(np.asarray(week_hour)[order], series.to_numpy()[order], color=BLUE, lw=2)
        weekend = "–".join(DAY_NAMES[d].title() for d in s.locale.weekend_days)
        ax.set_title(f"{label(s)}  ", fontsize=12)
        ax.text(
            1.0,
            1.02,
            f"weekend: {weekend} (shaded)",
            transform=ax.transAxes,
            ha="right",
            va="bottom",
            color=INK2,
            fontsize=10,
        )
        ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
        ax.set_ylim(0, None)
        ax.grid(axis="x", visible=False)
    ax.set_xticks([d * 24 + 12 for d in range(7)], [d.title() for d in DAY_NAMES])
    ax.tick_params(axis="x", length=0)
    ax.set_xlim(0, 168)
    fig.suptitle("Rush hours follow each country's working week", x=0.065, ha="left", fontweight="bold", fontsize=14)
    fig.text(
        0.065,
        0.955 - 0.01 * len(slugs),
        "Citywide congestion, weighted by lane-km, over one simulated week",
        color=INK2,
        fontsize=10.5,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.95 - 0.012 * len(slugs)))
    fig.savefig(out / "weekly_profiles.png")
    plt.close(fig)


def fig_forecast_example(s: TrafficService, out: Path) -> None:
    edge = s.bottlenecks(1).index[0]
    p = s.predictor
    feats = build_features(
        s.network,
        s.matrix,
        p.horizon_steps,
        include_target=False,
        weekend_days=s.locale.weekend_days,
        edges_subset=[edge],
    )
    feats["pred"] = np.clip(p.model.predict(feats[FEATURE_COLUMNS]), 0, 1)
    step = pd.Timedelta(minutes=p.horizon_minutes)
    target_ts = pd.DatetimeIndex(feats["timestamp"]) + step
    pred = pd.Series(feats["pred"].to_numpy(), index=target_ts)
    persistence = pd.Series(feats["congestion"].to_numpy(), index=target_ts)
    actual = s.matrix[edge]

    day = evening_peak(s).normalize()
    window = (day + pd.Timedelta(hours=5), day + pd.Timedelta(hours=22))

    def cut(x: pd.Series) -> pd.Series:
        return x[(x.index >= window[0]) & (x.index <= window[1])]

    a, f, b = cut(actual), cut(pred), cut(persistence)
    fig, ax = plt.subplots(figsize=(11, 4.2))
    ax.plot(a.index, a, color=INK, lw=2, label="Actual")
    ax.plot(b.index, b, color=ORANGE, lw=1.6, ls=(0, (4, 2)), label=f"Persistence (value {p.horizon_minutes} min ago)")
    ax.plot(f.index, f, color=BLUE, lw=2, label=f"Model forecast ({p.horizon_minutes} min ahead)")
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%H:%M"))
    ax.set_ylim(0, 1)
    ax.legend(loc="upper left", ncols=3, fontsize=10)
    name = s.network.edge_table().at[edge, "name"]
    ax.set_title(
        f"{p.horizon_minutes}-minute forecast on {name}, {label(s)} (top bottleneck), "
        f"{DAY_NAMES[day.day_of_week].title()} {day:%b %d}",
        pad=26,
    )
    mae_m = np.nanmean(np.abs(f.reindex(a.index) - a))
    mae_p = np.nanmean(np.abs(b.reindex(a.index) - a))
    ax.text(
        0,
        1.02,
        f"Mean absolute error on this day: model {mae_m:.3f}, persistence {mae_p:.3f}",
        transform=ax.transAxes,
        color=INK2,
        fontsize=10,
    )
    ax.set_ylabel("Congestion")
    fig.savefig(out / "forecast_example.png")
    plt.close(fig)


def fig_accuracy_by_city(cities: dict[str, CityStats], out: Path) -> pd.DataFrame:
    rows = []
    for s in cities.values():
        if s.predictor is None:
            continue
        m = s.predictor.metrics
        rows.append(
            {
                "city": label(s),
                "country": s.meta.get("country") or "",
                "region": s.meta.get("region") or region_from_display_name(s.meta),
                "segments": s.edges,
                "mae": m["mae"],
                "persistence_mae": m["persistence_mae"],
                "r2": m["r2"],
                "peak_mae": m["peak_mae"],
                "peak_persistence_mae": m["peak_persistence_mae"],
                "improvement": m["improvement_over_persistence_pct"],
            }
        )
    df = pd.DataFrame(rows).sort_values("improvement")
    # Same name in two places (London, England and London, Ontario): add the region.
    dup = df["city"].duplicated(keep=False)
    df.loc[dup, "city"] = (
        df.loc[dup, "city"]
        + " ("
        + df.loc[dup, "region"].where(df.loc[dup, "region"] != "", df.loc[dup, "country"])
        + ")"
    )
    df = df.drop(columns="region")
    fig, ax = plt.subplots(figsize=(10, 0.36 * len(df) + 1.4))
    y = np.arange(len(df))
    ax.hlines(y, df["mae"], df["persistence_mae"], color="#cfcfcf", lw=3, zorder=1)
    ax.scatter(df["persistence_mae"], y, s=60, color=REF, zorder=2, label="Persistence baseline")
    ax.scatter(df["mae"], y, s=60, color=BLUE, zorder=3, label="Gradient-boosted model")
    for yi, (_, r) in zip(y, df.iterrows(), strict=True):
        ax.text(r["persistence_mae"] + 0.0006, yi, f"−{r['improvement']:.0f}%", va="center", fontsize=9.5, color=INK2)
    ax.set_yticks(y, df["city"])
    ax.tick_params(axis="y", length=0)
    ax.grid(axis="y", visible=False)
    ax.set_xlim(0, df["persistence_mae"].max() * 1.15)
    ax.set_xlabel("Mean absolute error of the 15-minute forecast (congestion index, held-out final 20% of time)")
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncols=2, fontsize=10)
    ax.set_title("The model beats the persistence baseline in every city", pad=34)
    fig.savefig(out / "accuracy_by_city.png")
    plt.close(fig)
    return df.sort_values("city")


def fig_error_by_hour(cities: dict[str, CityStats], out: Path) -> None:
    frames = [pd.DataFrame(s.predictor.metrics.get("workday_mae_by_hour", [])) for s in cities.values() if s.predictor]
    df = pd.concat([f for f in frames if not f.empty]).groupby("hour").mean()
    fig, ax = plt.subplots(figsize=(10, 3.8))
    for lo, hi in ((7, 10), (16, 19)):
        ax.axvspan(lo - 0.5, hi - 0.5, color="#f1f1f1", lw=0, zorder=0)
    ax.plot(df.index, df["persistence_mae"], color=REF, lw=2, marker="o", ms=4)
    ax.plot(df.index, df["mae"], color=BLUE, lw=2, marker="o", ms=4)
    last = df.index.max()
    peak_h = df["persistence_mae"].idxmax()
    ax.annotate(
        "Persistence",
        (peak_h, df.at[peak_h, "persistence_mae"]),
        xytext=(8, 0),
        textcoords="offset points",
        color=INK2,
        fontsize=10,
        va="center",
    )
    ax.annotate(
        "Model",
        (peak_h, df.at[peak_h, "mae"]),
        xytext=(8, -2),
        textcoords="offset points",
        color=BLUE,
        fontsize=10,
        va="center",
        fontweight="bold",
    )
    ax.set_xticks(range(0, 24, 3), [f"{h:02d}:00" for h in range(0, 24, 3)])
    ax.set_xlim(-0.5, last + 0.5)
    ax.set_ylim(0, None)
    ax.set_ylabel("Mean absolute error")
    ax.set_title("Forecast error by local hour on workdays, averaged over all cities (rush hours shaded)", pad=10)
    fig.savefig(out / "error_by_hour.png")
    plt.close(fig)


def fig_bottlenecks(s: TrafficService, out: Path, top: int = 10) -> pd.DataFrame:
    b = s.bottlenecks(top)
    fig, (ax, side) = plt.subplots(1, 2, figsize=(13, 7.5), facecolor=DARK_BG, gridspec_kw={"width_ratios": [1.35, 1]})
    ax.set_facecolor(DARK_BG)
    draw_context(ax, s, scale=1.4)
    segs = [d["geometry"] for _, _, d in s.network.graph.edges(data=True)]
    ax.add_collection(LineCollection(segs, colors="#3a4256", linewidths=1.1, zorder=2))
    geo = {d["edge_id"]: d["geometry"] for _, _, d in s.network.graph.edges(data=True)}
    for edge_id, r in b.iterrows():
        color = CONGESTION(min(1.0, r["peak_congestion"] * 1.4))
        g = np.array(geo[edge_id])
        ax.plot(g[:, 0], g[:, 1], color=color, lw=6, solid_capstyle="round", zorder=3)
        ax.annotate(
            str(int(r["rank"])),
            (r["mid_lon"], r["mid_lat"]),
            xytext=(16, 16),
            textcoords="offset points",
            color=DARK_BG,
            fontsize=8.5,
            fontweight="bold",
            ha="center",
            va="center",
            zorder=5,
            bbox={"boxstyle": "circle,pad=0.25", "fc": DARK_INK, "ec": "none"},
            arrowprops={"arrowstyle": "-", "color": DARK_INK, "lw": 0.8, "shrinkA": 0, "shrinkB": 4},
        )
    lon0, lat0, lon1, lat1 = s.network.bounds()
    ax.set_xlim(lon0, lon1)
    ax.set_ylim(lat0, lat1)
    ax.set_aspect(1 / np.cos(np.radians((lat0 + lat1) / 2)))
    ax.axis("off")
    side.set_facecolor(DARK_BG)
    side.axis("off")
    side.text(0, 1.0, f"Top {top} bottlenecks · {label(s)}", color=DARK_INK, fontsize=15, fontweight="bold", va="top")
    side.text(
        0,
        0.95,
        "score = 0.40 rush-hour congestion + 0.20 share of time congested\n"
        "+ 0.25 queue pattern + 0.15 network centrality",
        color=DARK_INK2,
        fontsize=9.5,
        va="top",
    )
    for i, (_, r) in enumerate(b.iterrows()):
        yy = 0.84 - i * 0.082
        side.text(0, yy, f"{int(r['rank']):>2}", color=DARK_INK2, fontsize=11, va="top", family="DejaVu Sans Mono")
        side.text(0.08, yy, str(r["name"])[:34], color=DARK_INK, fontsize=11.5, va="top")
        side.text(
            0.08,
            yy - 0.033,
            f"score {r['score']:.2f} · rush hour {r['peak_congestion']:.0%} · queue {r['queue_signature']:.0%}",
            color=DARK_INK2,
            fontsize=9.5,
            va="top",
        )
    fig.subplots_adjust(left=0.01, right=0.99, top=0.97, bottom=0.03, wspace=0.04)
    fig.savefig(out / "bottlenecks.png", facecolor=DARK_BG)
    plt.close(fig)
    return b


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="data", type=Path)
    parser.add_argument("--out", default="docs/figures", type=Path)
    parser.add_argument(
        "--grid",
        default="tokyo-japan,manhattan-new-york,london-united-kingdom,sao-paulo-brazil,"
        "nairobi-kenya,riyadh-saudi-arabia,seoul-south-korea,berlin-germany,"
        "johannesburg-south-africa,dubai-united-arab-emirates,toronto-ontario-canada,monaco",
    )
    parser.add_argument("--weekly", default="london-united-kingdom,riyadh-saudi-arabia,tehran-iran")
    parser.add_argument("--forecast-city", default="tokyo-japan")
    parser.add_argument("--bottleneck-city", default="manhattan-new-york")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    cities = LazyCities(args.data_dir)
    real = load_stats(args.data_dir)
    print(f"Found {len(real)} cities")
    fig_city_grid(cities, args.out, args.grid.split(","))
    fig_weekly_profiles(cities, args.out, args.weekly.split(","))
    fig_forecast_example(cities[args.forecast_city], args.out)
    acc = fig_accuracy_by_city(real, args.out)
    fig_error_by_hour(real, args.out)
    fig_bottlenecks(cities[args.bottleneck_city], args.out)

    acc.to_csv(args.out / "accuracy_by_city.csv", index=False)
    summary = {
        "cities": len(real),
        "segments": int(acc["segments"].sum()),
        "mean_mae": round(float(acc["mae"].mean()), 4),
        "mean_persistence_mae": round(float(acc["persistence_mae"].mean()), 4),
        "mean_improvement_pct": round(float(acc["improvement"].mean()), 1),
        "mean_peak_mae": round(float(acc["peak_mae"].mean()), 4),
        "mean_peak_persistence_mae": round(float(acc["peak_persistence_mae"].mean()), 4),
        "mean_r2": round(float(acc["r2"].mean()), 3),
    }
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    print(acc.to_string(index=False))


if __name__ == "__main__":
    main()
