# Smart Traffic Management System

Predict traffic congestion and visualize bottlenecks across a city's road network.

**Stack:** Python · OpenStreetMap (OSMnx / Overpass) · SUMO (TraCI) · scikit-learn · FastAPI · Leaflet

The system builds a road network from **OpenStreetMap**, produces traffic measurements
with a **SUMO** microsimulation (or a built-in synthetic traffic model), trains a
**15-minute-ahead congestion forecaster**, ranks **bottlenecks**, and serves everything
through a **FastAPI** backend with an interactive map dashboard.

```
 OpenStreetMap ──► road network ──► traffic data ──► features ──► forecaster ──┐
  (OSMnx / Overpass)   (RoadNetwork)  (SUMO / synthetic)                         ├─► FastAPI ─► map dashboard
                                            └──────────► bottleneck analysis ──┘
```

## Quick start

```bash
make install          # creates .venv and installs the package with dev tools
make bootstrap        # synthetic 8x8 city, 14 days of traffic, trains the model (~10 s)
make serve            # http://127.0.0.1:8000  (API docs at /docs)
```

`smart-traffic serve` also bootstraps a synthetic city by itself if `data/` is empty, so
`docker compose up --build` works with no setup.

## Data sources

| Command | Road network | Traffic | Needs |
|---|---|---|---|
| `smart-traffic bootstrap` | synthetic street grid | synthetic demand model | nothing |
| `smart-traffic osm --place "Kelowna, British Columbia, Canada"` | real OSM network | synthetic demand model | `pip install -e ".[osm]"` |
| `smart-traffic sumo --bbox 49.880,-119.500,49.895,-119.475` | real OSM network via `netconvert` | SUMO microsimulation | `pip install -e ".[sumo]"` or a system SUMO with `SUMO_HOME` |

Every source writes the same files to `data/` (`network.json`, `observations.parquet`,
`model.joblib`), so the model, the API and the dashboard work the same way on each.

### SUMO pipeline

`smart_traffic.simulation.sumo.run_pipeline` runs these steps:

1. Download OSM XML for the bounding box from the Overpass API.
2. `netconvert` it into a SUMO network, guessing traffic signals and ramps.
3. Generate demand that changes over time with `randomTrips.py`, one route file per hour.
   Set the relative demand per hour with `--demand 0.6,1.0,0.8,...`.
4. Run SUMO through **TraCI**. Edge subscriptions collect speed, occupancy and vehicle counts
   every step, and these are summed into 5-minute intervals.

Pass `gui=True` to `run_simulation` to watch the run in `sumo-gui`.

### Synthetic traffic model

Use this to develop and test without SUMO. Demand follows weekday peaks (morning and evening)
and flatter weekends. It is heavier on roads with high betweenness centrality and has noise
that carries over from one interval to the next. Random incidents cut a road's capacity and
back traffic up onto the roads that feed it. A BPR curve turns demand into speed.

## Congestion index

`congestion = 1 − observed_speed / free_flow_speed`, clipped to [0, 1].
Levels: **free** < 0.25 ≤ **moderate** < 0.5 ≤ **heavy** < 0.75 ≤ **severe**.

## Forecasting

A `HistGradientBoostingRegressor` predicts each road segment's congestion
`horizon_steps` intervals ahead (default 3 × 5 min = 15 min). Its inputs are:

- **The segment's own history:** current value, lags 1–3, change since the last interval,
  and the 30-minute rolling mean and max
- **Neighbouring segments:** mean congestion on the upstream and downstream segments (spillback)
- **Calendar:** time of day (as sine and cosine), day of week, weekend flag
- **Static attributes:** lanes, speed limit, length, betweenness centrality

The data is split by time, not at random, so the model never trains on the future. It is
compared against a *persistence* baseline that assumes congestion stays the same. On the
default synthetic city:

| | MAE | Persistence MAE | R² |
|---|---|---|---|
| All hours | 0.017 | 0.026 | 0.94 |
| Weekday rush hours | 0.034 | 0.059 | – |

## Bottleneck detection

Each segment's score adds up these parts, with these weights:

| Component | Weight | Meaning |
|---|---|---|
| `peak_congestion` | 0.40 | Mean congestion in weekday peaks (7–10, 16–19) |
| `congested_share` | 0.20 | Share of time with congestion ≥ 0.5 |
| `queue_signature` | 0.25 | Share of congested time where traffic is backed up on the roads feeding the segment (≥ 0.4) and flowing freely on the roads leaving it (≤ 0.3): the head of a queue |
| `centrality` | 0.15 | How many shortest paths use the segment |

## API

| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | Liveness and model status |
| GET | `/api/summary` | Network, data and model overview |
| GET | `/api/network` | Road network as GeoJSON |
| GET | `/api/timestamps` | Available observation times |
| GET | `/api/congestion?at=` | Observed congestion per segment (GeoJSON) |
| GET | `/api/predict?at=` | Forecast `horizon_minutes` after `at` (GeoJSON) |
| GET | `/api/bottlenecks?top=10` | Ranked bottlenecks |
| GET | `/api/edges/{edge_id}/timeseries?end=&hours=24` | History of one segment |
| GET | `/api/citywide?end=&hours=24` | Network-wide congestion, weighted by lane-km |
| GET | `/api/model` | Model metadata and evaluation metrics |
| POST | `/api/model/retrain?horizon_steps=3` | Retrain on the stored data |

## Dashboard

The dashboard at `/` shows each segment colored by congestion and drawn wider for more lanes.
It has:

- A time slider with play button
- A switch between observed and forecast congestion
- A chart of citywide congestion over the last 24 hours
- A chart for the segment you click
- A list of top bottlenecks; clicking one zooms the map to it

## Project layout

```
src/smart_traffic/
  network/     RoadNetwork model, synthetic grid, OSM loader
  simulation/  synthetic traffic model, SUMO/TraCI pipeline
  prediction/  feature engineering, gradient-boosted forecaster
  analysis/    bottleneck detection
  api/         FastAPI app
  web/         Leaflet dashboard (static)
  service.py   application state and persistence
  cli.py       `smart-traffic` command
tests/         pytest suite (SUMO tests are skipped unless SUMO is installed)
```

## Configuration

| Variable | Default | |
|---|---|---|
| `SMART_TRAFFIC_DATA_DIR` | `./data` | Where the network, observations and model are stored |
| `SMART_TRAFFIC_HORIZON_STEPS` | `3` | Default forecast horizon, in intervals |
| `SMART_TRAFFIC_INTERVAL_MINUTES` | `5` | Aggregation interval |

## Development

```bash
make test   # pytest
make lint   # ruff
```
