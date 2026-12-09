<div align="center">

# Smart Traffic Management System

**Predict traffic congestion and find bottlenecks in any city's road network, anywhere in the world.**

![Python](https://img.shields.io/badge/python-3.10%2B-3776ab)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688)
![OpenStreetMap](https://img.shields.io/badge/roads-OpenStreetMap-7ebc6f)
![SUMO](https://img.shields.io/badge/simulation-SUMO-e2001a)

Python · OpenStreetMap · SUMO · scikit-learn · FastAPI · Leaflet

<img src="docs/figures/cities_grid.png" alt="Evening rush-hour congestion on the road networks of twelve cities" width="100%">

<sub>Evening rush hour (17:30 local time on a workday) in twelve of the 43 cities built with this project. Each map shows the city's real OpenStreetMap road network, colored by the simulated congestion index.</sub>

</div>

---

## Contents

- [What it does](#what-it-does)
- [The dashboard](#the-dashboard)
- [Quick start](#quick-start)
- [How it works](#how-it-works)
- [Built for every country](#built-for-every-country)
- [Forecasting congestion](#forecasting-congestion)
- [Finding bottlenecks](#finding-bottlenecks)
- [Results across 43 cities](#results-across-43-cities)
- [Cities included](#cities-included) · [Limitations](#limitations)
- [API](#api) · [Command line](#command-line) · [Configuration](#configuration)
- [Project layout](#project-layout) · [Development](#development)

## What it does

1. **Builds any city's road network from OpenStreetMap.** Type a place name, such as *Nairobi*, *Baku* or *東京*. The system downloads every drivable street around it, from motorways down to residential streets, splits them at intersections, applies one-way rules and keeps the part of the network you can drive around in.
2. **Produces traffic measurements** every 5 minutes on every road segment. These come either from a **SUMO** microsimulation or from a built-in traffic model with rush hours, incidents and queues that spill back onto the roads feeding a jam.
3. **Forecasts congestion 15 minutes ahead** with a gradient-boosted model that uses each road's recent history and its neighbours' state.
4. **Ranks bottlenecks**: roads that stay congested at rush hour, with traffic queued on the roads feeding them while the roads leaving them flow freely.
5. **Draws a detailed map**: minor streets, rivers, lakes, coastlines, parks, woods and railways from OpenStreetMap sit under the traffic colors, so each city is recognisable at a glance.
6. **Serves it all** through a FastAPI backend and an interactive map dashboard.
7. **Works anywhere.** Weekend days, time zone, driving side and speed units are set from each city's country.

## The dashboard

<img src="docs/figures/dashboard_city.png" alt="Dashboard showing Tokyo's road network colored by congestion" width="100%">

<table>
<tr>
<td width="50%"><img src="docs/figures/dashboard_forecast.png" alt="Forecast mode"></td>
<td width="50%"><img src="docs/figures/dashboard_riyadh.png" alt="Riyadh, with a Friday–Saturday weekend"></td>
</tr>
<tr>
<td><sub><b>Forecast mode</b> shows the predicted congestion 15 minutes ahead.</sub></td>
<td><sub><b>Riyadh</b> uses a Fri–Sat weekend, so Thursday evening is its last rush hour of the week.</sub></td>
</tr>
<tr>
<td colspan="2"><img src="docs/figures/dashboard_mississauga.png" alt="Mississauga, in the Greater Toronto Area"></td>
</tr>
<tr>
<td colspan="2"><sub><b>Mississauga</b>, one of 13 Greater Toronto Area cities. Hurontario Street ranks as its top bottleneck.</sub></td>
</tr>
</table>

- **City switcher** and a **world view** of every city built.
- **Add any city** from the browser. It builds in the background, and a progress bar shows each step.
- **Time slider** with play/pause (press the space bar), stepping through the week in the city's **local time**.
- **Observed / Forecast** toggle.
- **Map detail layer**: water, parks, rail and every minor street are drawn under the traffic in muted tones.
- **Highway travel times**: minutes to drive each main highway in each direction, against free-flow time, for the observed time or the forecast. Click one to focus it on the map.
- **Moving vehicles**: a toggle animates cars, motorcycles, trucks and buses along the roads, placed by each road's traffic density and moving at its speed (8× real time), so jams look slow and crowded.
- **Click any road** to see its speed, flow and last 24 hours. **Click a bottleneck** to fly the map to it.
- Speeds are shown in **km/h or mph** depending on the country.
- **Light and dark mode**: the button beside the city picker switches the panel, basemap, charts and vehicles. It starts from your system setting and remembers your choice.
- **Shareable links**: the address keeps the city, view and time, e.g. `/#city=tokyo-japan&mode=forecast&t=2026-01-09T17:30:00`.

> The basemap is Esri's dark gray canvas, which needs no API key. The project's own detail layer (streets, water, parks, rail) is drawn on top of it, and place labels sit above the traffic.

## Quick start

```bash
git clone https://github.com/dahlia1384/smart-traffic-management.git
cd smart-traffic-management
make install          # .venv with the package, tests and figure tools
make serve            # http://127.0.0.1:8000
```

On first start the server builds a small **synthetic demo city**, which needs no network access. Add real cities from the **+** button in the dashboard, or from the command line:

```bash
.venv/bin/smart-traffic city add "Lisbon, Portugal"
.venv/bin/smart-traffic city add "Riyadh, Saudi Arabia" --radius 5000 --level major
.venv/bin/smart-traffic city list
```

To rebuild every city shown in this README, run `make cities` (about 45 minutes; builds run one at a time to respect OpenStreetMap's fair-use limits). Docker: `docker compose up --build`.

## How it works

```mermaid
flowchart LR
    Q["Place name<br/><i>'Seoul, South Korea'</i>"] --> G["Nominatim<br/>geocoding"]
    G --> L["Locale rules<br/>weekend · time zone ·<br/>driving side · units"]
    G --> O["Overpass API<br/>drivable OSM ways"]
    O --> N["RoadNetwork<br/>split at intersections,<br/>one-way rules,<br/>largest connected part"]
    N --> S{"Traffic source"}
    S -->|default| T["Traffic model<br/>daily demand · BPR speed-flow ·<br/>incidents · spillback"]
    S -->|--engine sumo| U["SUMO + TraCI<br/>netconvert · randomTrips ·<br/>microsimulation"]
    T --> M[("Measurements<br/>speed · flow · occupancy<br/>every 5 min per segment")]
    U --> M
    L --> T
    M --> F["Features<br/>lags · neighbours ·<br/>local calendar"]
    F --> P["Gradient-boosted<br/>15-min forecaster"]
    M --> B["Bottleneck<br/>ranking"]
    P --> A["FastAPI"]
    B --> A
    M --> A
    A --> D["Leaflet dashboard"]
```

| Stage | Module | Details |
|---|---|---|
| Geocode | [`network/overpass.py`](src/smart_traffic/network/overpass.py) | Nominatim, with English names preferred |
| Roads | [`network/overpass.py`](src/smart_traffic/network/overpass.py) | Overpass query around the centre; ways are split at shared nodes. `oneway`, `junction=roundabout` and motorways are handled. Lane counts come from `lanes`, `lanes:forward` and `lanes:backward`, speed limits from `maxspeed` (mph is converted). Only the largest strongly connected part is kept. |
| Locale | [`regional.py`](src/smart_traffic/regional.py) | Country tables for weekend days, driving side and speed units; time zone from coordinates |
| Traffic | [`simulation/synthetic.py`](src/smart_traffic/simulation/synthetic.py) | Weekday/weekend demand curves, demand weighted by betweenness centrality, autocorrelated noise, incidents with spillback upstream, and a BPR volume-delay curve |
| SUMO | [`simulation/sumo.py`](src/smart_traffic/simulation/sumo.py) | `netconvert` with guessed traffic signals and ramps; hourly `randomTrips.py` demand that varies by time of day; TraCI edge subscriptions summed into 5-minute intervals |
| Forecast | [`prediction/`](src/smart_traffic/prediction) | 18 features; `HistGradientBoostingRegressor`; split by time, not at random |
| Bottlenecks | [`analysis/bottlenecks.py`](src/smart_traffic/analysis/bottlenecks.py) | Weighted score, one entry per road |
| Travel times | [`analysis/corridors.py`](src/smart_traffic/analysis/corridors.py) | Highways split by direction along their axis; span ÷ harmonic-mean speed |
| Serve | [`api/app.py`](src/smart_traffic/api/app.py), [`registry.py`](src/smart_traffic/registry.py) | Many cities on disk; the most recently used stay in memory; background build jobs |

All traffic sources write the same columns (`timestamp, edge_id, mean_speed_kph, free_flow_kph, congestion, occupancy, flow_vph, vehicle_count`). The forecaster, the bottleneck ranking and the API work the same way on any of them, including real detector data in that format.

**Congestion index** = `1 − observed speed / free-flow speed`, clipped to [0, 1]. Levels: **free** < 0.25 ≤ **moderate** < 0.5 ≤ **heavy** < 0.75 ≤ **severe**.

## Built for every country

Traffic depends on local customs, so each city gets its own rules:

| Rule | Why it matters | Examples |
|---|---|---|
| **Weekend days** | Decide which days have rush hours, which days the model treats as weekend, and which days count for the bottleneck ranking | Sat–Sun in most countries · **Fri–Sat** in Saudi Arabia, Qatar, Egypt and others · **Fri** in Iran |
| **Time zone** | Rush hours are local; the dashboard shows local time | Looked up from coordinates with `timezonefinder` |
| **Driving side** | Each direction of a two-way road is drawn on the correct side of the centre line | Left in the UK, Japan, South Africa, Kenya, India and others |
| **Speed units** | The dashboard shows mph or km/h | mph in the US and UK |

<img src="docs/figures/weekly_profiles.png" alt="Weekly congestion profiles for London, Riyadh and Tehran" width="100%">

The tables are best-effort. Override a city's weekend with `--weekend fri,sat` (CLI) or `"weekend": "fri,sat"` (API).

## Forecasting congestion

For every road segment and every 5-minute step, the model predicts the congestion index **15 minutes later**:

| Feature group | Features |
|---|---|
| The road's own history | current value, lags 1–3, change since the last step, 30-minute rolling mean and max |
| Its neighbours | mean congestion of upstream segments (now and 5 minutes ago) and downstream segments, which captures queues spilling back |
| Local calendar | time of day (as sine and cosine), day of week, weekend flag under the local weekend |
| Static attributes | lanes, speed limit, length, betweenness centrality |

Training uses the first 80% of time and testing the last 20%. Each dataset is arranged to end on the last workday of a local week, so the test period always includes rush hours. On large networks, training uses a random sample of 400 segments; the neighbour features still use the whole network. The baseline is **persistence**, which assumes congestion stays as it is now. It is hard to beat at short horizons.

<img src="docs/figures/forecast_example.png" alt="Forecast vs actual on a Tokyo bottleneck" width="100%">

The persistence line is the actual line shifted 15 minutes late, so it misses every build-up and every recovery. The model sees congestion building upstream and the time of day, so it turns with the traffic.

<img src="docs/figures/error_by_hour.png" alt="Forecast error by hour of day" width="100%">

Most of the gain comes at rush hour, when traffic changes fastest and forecasts matter most.

## Finding bottlenecks

Each segment gets a score from four parts:

| Component | Weight | Meaning |
|---|---|---|
| `peak_congestion` | 0.40 | Mean congestion in local workday rush hours (7–10, 16–19) |
| `congested_share` | 0.20 | Share of all time with congestion ≥ 0.5 |
| `queue_signature` | 0.25 | Share of congested time when the roads feeding the segment are backed up (≥ 0.4) and the roads leaving it are clear (≤ 0.3). This is the sign of the head of a queue. |
| `centrality` | 0.15 | How many shortest paths use the segment, by free-flow travel time |

The list keeps only the worst segment of each road, so one long avenue doesn't fill the whole top ten.

<img src="docs/figures/bottlenecks.png" alt="Top ten bottlenecks in Manhattan" width="100%">

## Results across 43 cities

<img src="docs/figures/accuracy_by_city.png" alt="Forecast error by city, model vs persistence" width="100%">

| | Model | Persistence | Improvement |
|---|---|---|---|
| **MAE, all hours** (mean of 43 cities) | **0.0184** | 0.0272 | **−32%** |
| **MAE, workday rush hours** | **0.0375** | 0.0629 | **−40%** |
| **R²** | 0.937 | | |

43 cities · 80,330 road segments · 7 simulated days each, 5-minute steps.

<details>
<summary><b>Per-city results</b> (click to expand)</summary>

| City | Country | Segments | MAE | Persistence MAE | Improvement | Rush-hour MAE | Rush-hour persistence | R² |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Ajax | Canada | 1,134 | 0.0164 | 0.0234 | **−30%** | 0.0318 | 0.0510 | 0.930 |
| Atlanta | United States | 2,645 | 0.0153 | 0.0212 | **−28%** | 0.0289 | 0.0442 | 0.897 |
| Baku | Azerbaijan | 1,581 | 0.0195 | 0.0304 | **−36%** | 0.0404 | 0.0726 | 0.953 |
| Beijing | China | 1,765 | 0.0178 | 0.0264 | **−32%** | 0.0358 | 0.0600 | 0.941 |
| Berlin | Germany | 3,335 | 0.0190 | 0.0281 | **−32%** | 0.0399 | 0.0661 | 0.936 |
| Boston | United States | 2,179 | 0.0175 | 0.0258 | **−32%** | 0.0351 | 0.0590 | 0.936 |
| Brampton | Canada | 1,195 | 0.0168 | 0.0240 | **−30%** | 0.0335 | 0.0532 | 0.919 |
| Burlington | Canada | 885 | 0.0194 | 0.0295 | **−34%** | 0.0404 | 0.0701 | 0.944 |
| Calgary | Canada | 1,699 | 0.0196 | 0.0289 | **−32%** | 0.0413 | 0.0680 | 0.939 |
| Doha | Qatar | 2,035 | 0.0191 | 0.0293 | **−35%** | 0.0396 | 0.0696 | 0.947 |
| Dubai | United Arab Emirates | 1,586 | 0.0169 | 0.0241 | **−30%** | 0.0337 | 0.0536 | 0.925 |
| Edmonton | Canada | 1,831 | 0.0184 | 0.0273 | **−33%** | 0.0378 | 0.0634 | 0.937 |
| Jeddah | Saudi Arabia | 950 | 0.0195 | 0.0304 | **−36%** | 0.0407 | 0.0728 | 0.949 |
| Johannesburg | South Africa | 1,605 | 0.0179 | 0.0265 | **−32%** | 0.0366 | 0.0612 | 0.934 |
| Kelowna | Canada | 559 | 0.0194 | 0.0296 | **−34%** | 0.0401 | 0.0700 | 0.951 |
| Kitchener–Waterloo | Canada | 2,943 | 0.0190 | 0.0272 | **−30%** | 0.0400 | 0.0632 | 0.926 |
| London | United Kingdom | 5,771 | 0.0212 | 0.0321 | **−34%** | 0.0454 | 0.0778 | 0.946 |
| London (Ontario) | Canada | 1,183 | 0.0195 | 0.0301 | **−35%** | 0.0408 | 0.0720 | 0.947 |
| Los Angeles | United States | 6,202 | 0.0167 | 0.0238 | **−30%** | 0.0331 | 0.0524 | 0.919 |
| Manhattan | United States | 1,988 | 0.0192 | 0.0277 | **−31%** | 0.0404 | 0.0646 | 0.925 |
| Markham | Canada | 1,250 | 0.0174 | 0.0257 | **−32%** | 0.0347 | 0.0583 | 0.941 |
| Milton | Canada | 847 | 0.0210 | 0.0328 | **−36%** | 0.0444 | 0.0796 | 0.954 |
| Mississauga | Canada | 2,483 | 0.0159 | 0.0223 | **−29%** | 0.0306 | 0.0475 | 0.919 |
| Monaco | Monaco | 1,184 | 0.0168 | 0.0237 | **−29%** | 0.0332 | 0.0521 | 0.929 |
| Montreal | Canada | 2,737 | 0.0169 | 0.0244 | **−31%** | 0.0333 | 0.0546 | 0.932 |
| Nairobi | Kenya | 1,199 | 0.0179 | 0.0264 | **−32%** | 0.0365 | 0.0607 | 0.937 |
| Newmarket | Canada | 1,101 | 0.0200 | 0.0307 | **−35%** | 0.0418 | 0.0727 | 0.952 |
| Oakville | Canada | 903 | 0.0196 | 0.0295 | **−34%** | 0.0410 | 0.0696 | 0.947 |
| Oshawa | Canada | 1,314 | 0.0180 | 0.0268 | **−33%** | 0.0367 | 0.0620 | 0.939 |
| Pickering | Canada | 1,270 | 0.0185 | 0.0280 | **−34%** | 0.0377 | 0.0652 | 0.946 |
| Quebec City | Canada | 692 | 0.0206 | 0.0315 | **−35%** | 0.0436 | 0.0761 | 0.948 |
| Richmond Hill | Canada | 967 | 0.0184 | 0.0279 | **−34%** | 0.0375 | 0.0649 | 0.949 |
| Riyadh | Saudi Arabia | 1,562 | 0.0196 | 0.0307 | **−36%** | 0.0406 | 0.0736 | 0.952 |
| San Diego | United States | 3,155 | 0.0173 | 0.0244 | **−29%** | 0.0349 | 0.0542 | 0.920 |
| Seoul | South Korea | 1,234 | 0.0179 | 0.0257 | **−30%** | 0.0362 | 0.0583 | 0.939 |
| São Paulo | Brazil | 2,091 | 0.0154 | 0.0212 | **−27%** | 0.0292 | 0.0445 | 0.904 |
| Tehran | Iran | 1,556 | 0.0173 | 0.0259 | **−33%** | 0.0343 | 0.0587 | 0.942 |
| Tokyo | Japan | 3,327 | 0.0178 | 0.0259 | **−31%** | 0.0361 | 0.0590 | 0.936 |
| Toronto | Canada | 2,950 | 0.0183 | 0.0266 | **−31%** | 0.0380 | 0.0613 | 0.930 |
| Vancouver | Canada | 1,920 | 0.0169 | 0.0248 | **−32%** | 0.0336 | 0.0557 | 0.927 |
| Vaughan | Canada | 1,058 | 0.0183 | 0.0273 | **−33%** | 0.0372 | 0.0627 | 0.946 |
| Victoria | Canada | 1,286 | 0.0211 | 0.0318 | **−34%** | 0.0451 | 0.0763 | 0.948 |
| Whitby | Canada | 1,173 | 0.0202 | 0.0308 | **−34%** | 0.0428 | 0.0740 | 0.948 |

</details>

<sub>MAE = mean absolute error of the 15-minute forecast of the congestion index, on the held-out final 20% of time. Rush-hour columns use local workday 7–10 and 16–19. Per-city figures are in <a href="docs/figures/accuracy_by_city.csv"><code>docs/figures/accuracy_by_city.csv</code></a>.</sub>

## Cities included

Every city below was built from live OpenStreetMap data with [`scripts/build_cities.py`](scripts/build_cities.py):

| Region | Cities |
|---|---|
| **Metro Vancouver** | Burnaby · Surrey · Richmond · Coquitlam · North Vancouver · West Vancouver · New Westminster · Delta · Langley · Maple Ridge · Port Coquitlam · Port Moody · White Rock · Pitt Meadows |
| **Greater Toronto Area** | Mississauga · Brampton · Markham · Vaughan · Richmond Hill · Oakville · Burlington · Oshawa · Whitby · Ajax · Pickering · Milton · Newmarket |
| **Canada** | Toronto · Montreal · Vancouver · Calgary · Edmonton · Quebec City · Kitchener–Waterloo · London (Ontario) · Kelowna · Victoria |
| **United States** | Manhattan · Boston · Atlanta · Los Angeles · San Diego |
| **Middle East** | Riyadh · Jeddah · Dubai · Doha · Tehran · Baku |
| **Europe** | London · Berlin · Monaco |
| **Asia** | Tokyo · Seoul · Beijing |
| **Africa & South America** | Nairobi · Johannesburg · São Paulo |

## Limitations

- **The road networks are real; the traffic is not.** Unless you run the SUMO engine or load your own measurements, congestion comes from the built-in traffic model. The accuracy figures show how well the forecaster learns that model's patterns of demand, incidents and spillback. They are not a claim about real traffic in these cities. To use real data, write detector or probe measurements in the format above and run `smart-traffic train`.
- **Demand is the same shape everywhere.** Every city has the same rush-hour times (shifted for local weekends) and demand concentrated on central roads. Real cities differ: school runs, events, weather, transit.
- **Each city is a 1.5–5 km radius around its centre**, so traffic entering from outside is not modelled.
- **Every street is simulated by default** (`--level all`). Use `--level drive` (arterials and up) or `--level major` for very large areas: memory grows with the number of segments, about 0.6 MB each during a build.
- **The weekend, driving-side and units tables are a snapshot** and can be overridden per city.

## API

Interactive docs at **`/docs`**. Every city has its own endpoints under `/api/cities/{slug}`.

| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | Liveness and number of cities |
| GET | `/api/cities` | Ready cities, plus any being built |
| POST | `/api/cities` | Build a city: `{"query": "Doha, Qatar", "radius_m": 3500, "road_level": "all", "days": 7, "engine": "synthetic", "weekend": null}` → `202` |
| GET | `/api/cities/{slug}/status` | Build progress: `geocoding → downloading → simulating → training → detail → ready` |
| DELETE | `/api/cities/{slug}` | Remove a city |
| GET | `/api/cities/{slug}/summary` | Network, locale, data range and model metrics |
| GET | `/api/cities/{slug}/network` | Road network as GeoJSON |
| GET | `/api/cities/{slug}/context` | Map detail (streets, water, parks, rail) as GeoJSON |
| GET | `/api/cities/{slug}/timestamps` | Available local timestamps |
| GET | `/api/cities/{slug}/congestion?at=` | Observed congestion per segment (GeoJSON) |
| GET | `/api/cities/{slug}/predict?at=` | Congestion forecast 15 minutes ahead (GeoJSON) |
| GET | `/api/cities/{slug}/bottlenecks?top=10` | Ranked bottlenecks |
| GET | `/api/cities/{slug}/corridors?at=&mode=observed\|forecast` | Travel time on each main highway and direction vs free flow |
| GET | `/api/cities/{slug}/edges/{edge_id}/timeseries?end=&hours=24` | History of one segment |
| GET | `/api/cities/{slug}/citywide?end=&hours=24` | Lane-km-weighted citywide congestion |
| GET | `/api/cities/{slug}/model` | Model metadata and evaluation |
| POST | `/api/cities/{slug}/model/retrain?horizon_steps=3` | Retrain |

```bash
curl -X POST localhost:8000/api/cities -H 'Content-Type: application/json' \
     -d '{"query": "Baku, Azerbaijan", "radius_m": 3000}'
curl localhost:8000/api/cities/baku-azerbaijan/status
curl "localhost:8000/api/cities/baku-azerbaijan/bottlenecks?top=5"
```

## Command line

```text
smart-traffic demo                       # synthetic demo city, no network needed
smart-traffic city add "PLACE" [--radius M] [--level all|drive|major] [--days N]
                               [--engine synthetic|sumo] [--weekend fri,sat] [--slug NAME]
smart-traffic city list
smart-traffic city remove SLUG
smart-traffic city detail [SLUG ...] [--all]   # download the map detail layer for existing cities
smart-traffic train --city SLUG [--horizon STEPS]
smart-traffic serve [--host H] [--port P] [--reload]
```

**SUMO engine:** install SUMO (`pip install -e ".[sumo]"` installs the `eclipse-sumo` wheels and `pyproj`, or use a system install with `SUMO_HOME`), then run `smart-traffic city add "Monaco" --engine sumo --radius 1000 --days 2`. SUMO is driven by the same hourly weekday/weekend demand curve as the built-in model, for the number of days you ask for. Microsimulation is much slower than the built-in model: two days of a 1 km radius in Monaco take about half an hour.

**Overpass etiquette:** the public Overpass servers are shared and rate-limited, and they ban clients that send too much. Building dozens of cities in one go is enough to get banned. The client skips any server that refuses it and moves to the next one in `SMART_TRAFFIC_OVERPASS_URL`. For bulk builds, run your own Overpass instance or use a commercial one.

## Configuration

| Variable | Default | |
|---|---|---|
| `SMART_TRAFFIC_DATA_DIR` | `./data` | Where cities are stored (`data/cities/<slug>/`) |
| `SMART_TRAFFIC_HORIZON_STEPS` | `3` | Forecast horizon in intervals (3 × 5 min) |
| `SMART_TRAFFIC_INTERVAL_MINUTES` | `5` | Aggregation interval |
| `SMART_TRAFFIC_USER_AGENT` | `smart-traffic-management/0.2` | **Set this to identify your deployment** to the OSM services |
| `SMART_TRAFFIC_NOMINATIM_URL` | public Nominatim | Geocoder endpoint |
| `SMART_TRAFFIC_OVERPASS_URL` | public Overpass (two mirrors) | Comma-separated Overpass endpoints |

## Project layout

```
src/smart_traffic/
  network/      RoadNetwork model · OpenStreetMap/Overpass loader · map detail layer · synthetic grid
  simulation/   traffic model · SUMO/TraCI pipeline
  prediction/   feature engineering · gradient-boosted forecaster
  analysis/     bottleneck ranking
  api/          FastAPI app
  web/          dashboard (HTML/CSS/JS + Leaflet, no build step)
  regional.py   weekend days · driving side · speed units · time zones
  registry.py   multi-city storage and background build jobs
  service.py    per-city state, views and persistence
  cli.py        `smart-traffic` command
scripts/
  build_cities.py   build every city in this README
  make_figures.py   regenerate docs/figures from data/cities
tests/          pytest (offline: OSM parsing uses a fixture; SUMO tests skip without SUMO)
```

## Development

```bash
make test       # pytest
make lint       # ruff
make figures    # regenerate every figure in this README from data/cities
```


## Acknowledgements

Road data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, available under the ODbL. Geocoding by [Nominatim](https://nominatim.org/), road queries by the [Overpass API](https://overpass-api.de/), basemap by [Esri](https://www.esri.com/) (World Dark Gray Canvas). Microsimulation by [Eclipse SUMO](https://eclipse.dev/sumo/).
