<div align="center">

# Smart Traffic Management System

**Predict traffic congestion and find bottlenecks in any city's road network, anywhere in the world.**

![Python](https://img.shields.io/badge/python-3.10%2B-3776ab)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688)
![OpenStreetMap](https://img.shields.io/badge/roads-OpenStreetMap-7ebc6f)
![SUMO](https://img.shields.io/badge/simulation-SUMO-e2001a)

Python · OpenStreetMap · SUMO · scikit-learn · FastAPI · Leaflet

<img src="docs/figures/cities_grid.png" alt="Evening rush-hour congestion on the road networks of twelve cities" width="100%">

<sub>Evening rush hour (17:30 local time on a workday) in twelve of the 139 cities built with this project. Each map shows the city's real OpenStreetMap road network, colored by the simulated congestion index.</sub>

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
- [Results across 139 cities](#results-across-139-cities)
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

To rebuild every city shown in this README, run `make cities` (several hours; builds run one at a time to respect OpenStreetMap's fair-use limits). Docker: `docker compose up --build`.

**Vercel:** the repo deploys as-is (`vercel_app.py` is the entrypoint, set in `pyproject.toml`). Serverless instances are short-lived with a read-only disk, so a deployment serves the synthetic demo city, built on each instance's first request, and adding cities is turned off there. Run locally or with Docker to build real cities.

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

## Results across 139 cities

<img src="docs/figures/accuracy_by_city.png" alt="Forecast error by city, model vs persistence" width="100%">

| | Model | Persistence | Improvement |
|---|---|---|---|
| **MAE, all hours** (mean of 139 cities) | **0.0143** | 0.0194 | **−26%** |
| **MAE, workday rush hours** | **0.0257** | 0.0380 | **−32%** |
| **R²** | 0.902 | | |

139 cities · 1,200,537 road segments · 7 simulated days each, 5-minute steps.

<details>
<summary><b>Per-city results</b> (click to expand)</summary>

| City | Country | Segments | MAE | Persistence MAE | Improvement | Rush-hour MAE | Rush-hour persistence | R² |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Abidjan | Ivory Coast | 4,534 | 0.0137 | 0.0183 | **−25%** | 0.0239 | 0.0346 | 0.904 |
| Accra | Ghana | 5,404 | 0.0143 | 0.0187 | **−24%** | 0.0258 | 0.0358 | 0.890 |
| Addis Ababa | Ethiopia | 11,486 | 0.0139 | 0.0184 | **−24%** | 0.0241 | 0.0347 | 0.908 |
| Ahvaz | Iran | 9,476 | 0.0128 | 0.0167 | **−23%** | 0.0209 | 0.0293 | 0.880 |
| Ajax | Canada | 3,257 | 0.0154 | 0.0213 | **−28%** | 0.0287 | 0.0440 | 0.928 |
| Alexandria | Egypt | 16,775 | 0.0128 | 0.0168 | **−24%** | 0.0208 | 0.0296 | 0.896 |
| Algiers | Algeria | 5,351 | 0.0147 | 0.0204 | **−28%** | 0.0265 | 0.0412 | 0.930 |
| Amsterdam | Netherlands | 6,338 | 0.0139 | 0.0180 | **−23%** | 0.0244 | 0.0338 | 0.899 |
| Arak | Iran | 21,868 | 0.0123 | 0.0158 | **−22%** | 0.0193 | 0.0266 | 0.839 |
| Athens | Greece | 15,880 | 0.0138 | 0.0182 | **−24%** | 0.0242 | 0.0343 | 0.892 |
| Atlanta | United States | 6,928 | 0.0140 | 0.0190 | **−26%** | 0.0245 | 0.0369 | 0.906 |
| Austin | United States | 7,171 | 0.0150 | 0.0209 | **−28%** | 0.0276 | 0.0428 | 0.926 |
| Baku | Azerbaijan | 4,135 | 0.0160 | 0.0217 | **−26%** | 0.0308 | 0.0452 | 0.921 |
| Bandar Abbas | Iran | 20,867 | 0.0125 | 0.0162 | **−23%** | 0.0202 | 0.0280 | 0.876 |
| Barcelona | Spain | 5,660 | 0.0143 | 0.0195 | **−27%** | 0.0255 | 0.0384 | 0.913 |
| Beijing | China | 5,180 | 0.0144 | 0.0195 | **−26%** | 0.0260 | 0.0384 | 0.912 |
| Benghazi | Libya | 13,879 | 0.0125 | 0.0164 | **−24%** | 0.0199 | 0.0283 | 0.885 |
| Berlin | Germany | 8,693 | 0.0155 | 0.0209 | **−26%** | 0.0290 | 0.0429 | 0.918 |
| Boston | United States | 5,172 | 0.0148 | 0.0203 | **−27%** | 0.0271 | 0.0411 | 0.914 |
| Brampton | Canada | 3,855 | 0.0159 | 0.0220 | **−28%** | 0.0303 | 0.0464 | 0.928 |
| Brussels | Belgium | 6,791 | 0.0144 | 0.0192 | **−25%** | 0.0259 | 0.0379 | 0.905 |
| Budapest | Hungary | 8,214 | 0.0146 | 0.0190 | **−23%** | 0.0265 | 0.0370 | 0.904 |
| Burlington | Canada | 2,381 | 0.0169 | 0.0239 | **−29%** | 0.0328 | 0.0519 | 0.946 |
| Burnaby | Canada | 4,552 | 0.0153 | 0.0207 | **−26%** | 0.0283 | 0.0423 | 0.926 |
| Cairo | Egypt | 27,404 | 0.0127 | 0.0163 | **−22%** | 0.0206 | 0.0281 | 0.864 |
| Calgary | Canada | 5,821 | 0.0158 | 0.0219 | **−28%** | 0.0300 | 0.0460 | 0.928 |
| Cape Town | South Africa | 6,016 | 0.0148 | 0.0200 | **−26%** | 0.0272 | 0.0400 | 0.908 |
| Casablanca | Morocco | 10,349 | 0.0134 | 0.0178 | **−24%** | 0.0228 | 0.0327 | 0.891 |
| Chicago | United States | 5,999 | 0.0147 | 0.0200 | **−27%** | 0.0268 | 0.0404 | 0.899 |
| Constantine | Algeria | 6,616 | 0.0135 | 0.0177 | **−24%** | 0.0232 | 0.0328 | 0.882 |
| Copenhagen | Denmark | 6,442 | 0.0154 | 0.0216 | **−29%** | 0.0285 | 0.0450 | 0.932 |
| Coquitlam | Canada | 5,390 | 0.0146 | 0.0197 | **−26%** | 0.0266 | 0.0392 | 0.912 |
| Dakar | Senegal | 10,536 | 0.0131 | 0.0171 | **−23%** | 0.0221 | 0.0309 | 0.867 |
| Dallas | United States | 7,245 | 0.0162 | 0.0220 | **−26%** | 0.0316 | 0.0464 | 0.911 |
| Dar es Salaam | Tanzania | 5,020 | 0.0141 | 0.0184 | **−23%** | 0.0253 | 0.0350 | 0.883 |
| Delta | Canada | 1,747 | 0.0137 | 0.0179 | **−23%** | 0.0240 | 0.0334 | 0.875 |
| Denver | United States | 7,107 | 0.0149 | 0.0206 | **−28%** | 0.0274 | 0.0424 | 0.923 |
| Detroit | United States | 5,195 | 0.0153 | 0.0210 | **−27%** | 0.0289 | 0.0436 | 0.914 |
| Doha | Qatar | 10,105 | 0.0139 | 0.0187 | **−26%** | 0.0242 | 0.0357 | 0.909 |
| Dubai | United Arab Emirates | 6,577 | 0.0139 | 0.0180 | **−23%** | 0.0247 | 0.0337 | 0.884 |
| Dublin | Ireland | 8,473 | 0.0143 | 0.0195 | **−27%** | 0.0254 | 0.0385 | 0.914 |
| Edmonton | Canada | 5,328 | 0.0151 | 0.0208 | **−28%** | 0.0280 | 0.0428 | 0.919 |
| Fes | Morocco | 16,948 | 0.0120 | 0.0153 | **−21%** | 0.0185 | 0.0249 | 0.818 |
| Giza | Egypt | 28,443 | 0.0119 | 0.0150 | **−21%** | 0.0182 | 0.0241 | 0.752 |
| Hamadan | Iran | 19,606 | 0.0121 | 0.0151 | **−20%** | 0.0186 | 0.0243 | 0.827 |
| Hamburg | Germany | 6,499 | 0.0157 | 0.0220 | **−29%** | 0.0298 | 0.0465 | 0.929 |
| Helsinki | Finland | 7,642 | 0.0149 | 0.0205 | **−28%** | 0.0274 | 0.0420 | 0.921 |
| Houston | United States | 9,079 | 0.0130 | 0.0168 | **−23%** | 0.0213 | 0.0299 | 0.859 |
| Isfahan | Iran | 37,662 | 0.0122 | 0.0156 | **−22%** | 0.0189 | 0.0258 | 0.847 |
| Istanbul | Turkey | 6,348 | 0.0135 | 0.0179 | **−24%** | 0.0231 | 0.0332 | 0.891 |
| Jeddah | Saudi Arabia | 17,661 | 0.0122 | 0.0156 | **−22%** | 0.0190 | 0.0259 | 0.840 |
| Johannesburg | South Africa | 6,340 | 0.0145 | 0.0199 | **−27%** | 0.0258 | 0.0397 | 0.927 |
| Kampala | Uganda | 5,668 | 0.0137 | 0.0183 | **−25%** | 0.0236 | 0.0347 | 0.908 |
| Karaj | Iran | 11,974 | 0.0131 | 0.0174 | **−25%** | 0.0219 | 0.0316 | 0.899 |
| Kelowna | Canada | 2,019 | 0.0144 | 0.0198 | **−27%** | 0.0257 | 0.0394 | 0.918 |
| Kerman | Iran | 18,144 | 0.0126 | 0.0163 | **−23%** | 0.0203 | 0.0279 | 0.840 |
| Kermanshah | Iran | 13,047 | 0.0132 | 0.0174 | **−24%** | 0.0223 | 0.0319 | 0.895 |
| Khartoum | Sudan | 14,796 | 0.0127 | 0.0164 | **−23%** | 0.0205 | 0.0284 | 0.864 |
| Kinshasa | Democratic Republic of the Congo | 3,994 | 0.0126 | 0.0163 | **−23%** | 0.0202 | 0.0281 | 0.864 |
| Kitchener | Canada | 9,118 | 0.0150 | 0.0205 | **−27%** | 0.0279 | 0.0418 | 0.910 |
| Lagos | Nigeria | 2,311 | 0.0139 | 0.0187 | **−26%** | 0.0243 | 0.0360 | 0.900 |
| Langley | Canada | 2,763 | 0.0164 | 0.0234 | **−30%** | 0.0318 | 0.0506 | 0.937 |
| Las Vegas | United States | 6,952 | 0.0156 | 0.0216 | **−28%** | 0.0296 | 0.0453 | 0.922 |
| Lisbon | Portugal | 3,853 | 0.0153 | 0.0212 | **−28%** | 0.0288 | 0.0440 | 0.919 |
| London (England) | United Kingdom | 13,570 | 0.0151 | 0.0207 | **−27%** | 0.0280 | 0.0426 | 0.914 |
| London (Ontario) | Canada | 3,402 | 0.0161 | 0.0229 | **−30%** | 0.0310 | 0.0495 | 0.936 |
| Los Angeles | United States | 10,302 | 0.0145 | 0.0195 | **−25%** | 0.0265 | 0.0385 | 0.890 |
| Luanda | Angola | 8,500 | 0.0138 | 0.0183 | **−25%** | 0.0241 | 0.0345 | 0.890 |
| Madrid | Spain | 7,806 | 0.0151 | 0.0204 | **−26%** | 0.0280 | 0.0413 | 0.913 |
| Manhattan | United States | 3,342 | 0.0163 | 0.0229 | **−29%** | 0.0317 | 0.0494 | 0.918 |
| Maple Ridge | Canada | 2,397 | 0.0168 | 0.0239 | **−30%** | 0.0325 | 0.0517 | 0.948 |
| Markham | Canada | 2,976 | 0.0157 | 0.0215 | **−27%** | 0.0296 | 0.0448 | 0.924 |
| Marrakesh | Morocco | 8,437 | 0.0136 | 0.0178 | **−23%** | 0.0236 | 0.0326 | 0.863 |
| Mashhad | Iran | 14,536 | 0.0121 | 0.0155 | **−22%** | 0.0188 | 0.0257 | 0.847 |
| Miami | United States | 5,856 | 0.0148 | 0.0204 | **−28%** | 0.0270 | 0.0414 | 0.920 |
| Milan | Italy | 9,907 | 0.0133 | 0.0175 | **−24%** | 0.0225 | 0.0323 | 0.883 |
| Milton | Canada | 3,135 | 0.0144 | 0.0195 | **−26%** | 0.0260 | 0.0382 | 0.911 |
| Minneapolis | United States | 6,693 | 0.0147 | 0.0202 | **−27%** | 0.0268 | 0.0408 | 0.914 |
| Mississauga | Canada | 4,525 | 0.0148 | 0.0202 | **−27%** | 0.0270 | 0.0406 | 0.911 |
| Monaco | Monaco | 1,184 | 0.0168 | 0.0237 | **−29%** | 0.0332 | 0.0521 | 0.929 |
| Montreal | Canada | 5,707 | 0.0153 | 0.0210 | **−27%** | 0.0286 | 0.0433 | 0.919 |
| Munich | Germany | 9,033 | 0.0141 | 0.0190 | **−26%** | 0.0246 | 0.0368 | 0.910 |
| Nairobi | Kenya | 4,449 | 0.0136 | 0.0179 | **−24%** | 0.0233 | 0.0333 | 0.878 |
| Nashville | United States | 5,482 | 0.0160 | 0.0223 | **−28%** | 0.0304 | 0.0468 | 0.936 |
| New Westminster | Canada | 2,941 | 0.0155 | 0.0213 | **−27%** | 0.0293 | 0.0441 | 0.922 |
| Newmarket | Canada | 3,457 | 0.0148 | 0.0203 | **−27%** | 0.0269 | 0.0410 | 0.932 |
| North Vancouver | Canada | 3,421 | 0.0154 | 0.0217 | **−29%** | 0.0288 | 0.0452 | 0.933 |
| Nouakchott | Mauritania | 20,368 | 0.0125 | 0.0159 | **−22%** | 0.0200 | 0.0268 | 0.857 |
| Oakville | Canada | 2,303 | 0.0152 | 0.0213 | **−29%** | 0.0278 | 0.0440 | 0.937 |
| Oran | Algeria | 8,046 | 0.0129 | 0.0169 | **−23%** | 0.0213 | 0.0301 | 0.878 |
| Oshawa | Canada | 4,844 | 0.0142 | 0.0192 | **−26%** | 0.0251 | 0.0374 | 0.914 |
| Oslo | Norway | 5,501 | 0.0170 | 0.0236 | **−28%** | 0.0338 | 0.0513 | 0.926 |
| Paris | France | 7,703 | 0.0145 | 0.0198 | **−27%** | 0.0262 | 0.0392 | 0.908 |
| Philadelphia | United States | 8,749 | 0.0148 | 0.0202 | **−27%** | 0.0270 | 0.0410 | 0.918 |
| Phoenix | United States | 6,041 | 0.0153 | 0.0215 | **−29%** | 0.0282 | 0.0446 | 0.937 |
| Pickering | Canada | 2,704 | 0.0161 | 0.0216 | **−25%** | 0.0312 | 0.0448 | 0.915 |
| Pitt Meadows | Canada | 1,223 | 0.0151 | 0.0213 | **−29%** | 0.0276 | 0.0442 | 0.938 |
| Port Coquitlam | Canada | 3,520 | 0.0147 | 0.0199 | **−26%** | 0.0267 | 0.0399 | 0.914 |
| Port Moody | Canada | 3,246 | 0.0156 | 0.0213 | **−27%** | 0.0294 | 0.0437 | 0.921 |
| Portland | United States | 10,686 | 0.0140 | 0.0186 | **−24%** | 0.0247 | 0.0357 | 0.899 |
| Prague | Czechia | 7,673 | 0.0149 | 0.0199 | **−25%** | 0.0276 | 0.0401 | 0.906 |
| Qom | Iran | 19,158 | 0.0131 | 0.0173 | **−24%** | 0.0219 | 0.0312 | 0.901 |
| Quebec City | Canada | 2,894 | 0.0155 | 0.0213 | **−27%** | 0.0291 | 0.0440 | 0.922 |
| Rabat | Morocco | 5,212 | 0.0137 | 0.0180 | **−24%** | 0.0236 | 0.0339 | 0.905 |
| Rasht | Iran | 17,365 | 0.0129 | 0.0171 | **−24%** | 0.0213 | 0.0308 | 0.899 |
| Richmond | Canada | 4,459 | 0.0148 | 0.0206 | **−28%** | 0.0270 | 0.0418 | 0.931 |
| Richmond Hill | Canada | 3,922 | 0.0143 | 0.0195 | **−27%** | 0.0254 | 0.0384 | 0.928 |
| Riyadh | Saudi Arabia | 45,473 | 0.0119 | 0.0150 | **−21%** | 0.0180 | 0.0239 | 0.805 |
| Rome | Italy | 7,946 | 0.0146 | 0.0193 | **−24%** | 0.0269 | 0.0382 | 0.893 |
| San Antonio | United States | 7,971 | 0.0145 | 0.0197 | **−26%** | 0.0265 | 0.0394 | 0.910 |
| San Diego | United States | 4,629 | 0.0150 | 0.0207 | **−28%** | 0.0279 | 0.0427 | 0.917 |
| San Francisco | United States | 7,845 | 0.0154 | 0.0212 | **−27%** | 0.0290 | 0.0440 | 0.924 |
| Seattle | United States | 9,114 | 0.0142 | 0.0192 | **−26%** | 0.0254 | 0.0373 | 0.901 |
| Seoul | South Korea | 7,943 | 0.0149 | 0.0198 | **−25%** | 0.0273 | 0.0392 | 0.915 |
| Sfax | Tunisia | 9,094 | 0.0136 | 0.0179 | **−24%** | 0.0235 | 0.0333 | 0.896 |
| Shiraz | Iran | 16,508 | 0.0128 | 0.0168 | **−24%** | 0.0211 | 0.0297 | 0.879 |
| Stockholm | Sweden | 7,303 | 0.0138 | 0.0184 | **−25%** | 0.0240 | 0.0349 | 0.890 |
| Surrey | Canada | 6,405 | 0.0155 | 0.0205 | **−24%** | 0.0295 | 0.0419 | 0.907 |
| São Paulo | Brazil | 4,969 | 0.0149 | 0.0205 | **−27%** | 0.0277 | 0.0419 | 0.917 |
| Tabriz | Iran | 13,827 | 0.0128 | 0.0168 | **−24%** | 0.0207 | 0.0294 | 0.896 |
| Tangier | Morocco | 17,750 | 0.0129 | 0.0165 | **−22%** | 0.0211 | 0.0289 | 0.876 |
| Tehran | Iran | 16,125 | 0.0128 | 0.0168 | **−24%** | 0.0207 | 0.0297 | 0.900 |
| Tokyo | Japan | 8,672 | 0.0137 | 0.0182 | **−25%** | 0.0238 | 0.0343 | 0.885 |
| Toronto | Canada | 6,024 | 0.0143 | 0.0196 | **−27%** | 0.0256 | 0.0390 | 0.910 |
| Tripoli | Libya | 9,059 | 0.0128 | 0.0167 | **−23%** | 0.0210 | 0.0293 | 0.875 |
| Tunis | Tunisia | 8,033 | 0.0133 | 0.0174 | **−24%** | 0.0224 | 0.0316 | 0.885 |
| Urmia | Iran | 19,648 | 0.0123 | 0.0159 | **−22%** | 0.0194 | 0.0266 | 0.872 |
| Vancouver | Canada | 6,135 | 0.0156 | 0.0213 | **−27%** | 0.0295 | 0.0440 | 0.922 |
| Vaughan | Canada | 1,961 | 0.0156 | 0.0218 | **−29%** | 0.0293 | 0.0459 | 0.930 |
| Victoria | Canada | 3,280 | 0.0169 | 0.0239 | **−30%** | 0.0332 | 0.0522 | 0.938 |
| Vienna | Austria | 9,029 | 0.0144 | 0.0196 | **−26%** | 0.0259 | 0.0387 | 0.909 |
| Warsaw | Poland | 5,716 | 0.0148 | 0.0203 | **−27%** | 0.0270 | 0.0412 | 0.918 |
| Washington | United States | 7,009 | 0.0161 | 0.0223 | **−28%** | 0.0313 | 0.0476 | 0.914 |
| West Vancouver | Canada | 2,151 | 0.0151 | 0.0208 | **−27%** | 0.0279 | 0.0427 | 0.925 |
| Whitby | Canada | 3,716 | 0.0154 | 0.0218 | **−30%** | 0.0285 | 0.0454 | 0.945 |
| White Rock | Canada | 1,979 | 0.0165 | 0.0235 | **−30%** | 0.0323 | 0.0514 | 0.938 |
| Yazd | Iran | 21,509 | 0.0129 | 0.0169 | **−23%** | 0.0213 | 0.0299 | 0.887 |
| Zahedan | Iran | 14,121 | 0.0127 | 0.0165 | **−23%** | 0.0209 | 0.0288 | 0.860 |
| Zurich | Switzerland | 6,834 | 0.0147 | 0.0201 | **−27%** | 0.0268 | 0.0405 | 0.912 |

</details>

<sub>MAE = mean absolute error of the 15-minute forecast of the congestion index, on the held-out final 20% of time. Rush-hour columns use local workday 7–10 and 16–19. Per-city figures are in <a href="docs/figures/accuracy_by_city.csv"><code>docs/figures/accuracy_by_city.csv</code></a>.</sub>

## Cities included

Every city below was built from live OpenStreetMap data with [`scripts/build_cities.py`](scripts/build_cities.py):

| Region | Cities |
|---|---|
| **Metro Vancouver** (14) | Burnaby · Surrey · Richmond · Coquitlam · North Vancouver · West Vancouver · New Westminster · Delta · Langley · Maple Ridge · Port Coquitlam · Port Moody · White Rock · Pitt Meadows |
| **Greater Toronto Area** (13) | Mississauga · Brampton · Markham · Vaughan · Richmond Hill · Oakville · Burlington · Oshawa · Whitby · Ajax · Pickering · Milton · Newmarket |
| **Canada** (10) | Toronto · Calgary · Vancouver · Montreal · Edmonton · London · Kitchener · Kelowna · Quebec City · Victoria |
| **United States** (22) | Manhattan · Atlanta · Boston · Los Angeles · San Diego · Chicago · Houston · Phoenix · Philadelphia · San Antonio · Dallas · Austin · San Francisco · Seattle · Washington · Miami · Denver · Las Vegas · Nashville · Detroit · Minneapolis · Portland |
| **Iran** (17) | Tehran · Mashhad · Isfahan · Karaj · Shiraz · Tabriz · Qom · Ahvaz · Kermanshah · Urmia · Rasht · Kerman · Yazd · Hamadan · Arak · Bandar Abbas · Zahedan |
| **Middle East & Caucasus** (5) | Jeddah · Dubai · Doha · Riyadh · Baku |
| **Europe** (25) | London · Berlin · Monaco · Paris · Madrid · Barcelona · Rome · Milan · Amsterdam · Brussels · Vienna · Munich · Hamburg · Zurich · Prague · Warsaw · Budapest · Copenhagen · Stockholm · Oslo · Helsinki · Dublin · Lisbon · Athens · Istanbul |
| **Asia** (3) | Tokyo · Seoul · Beijing |
| **North Africa** (17) | Cairo · Alexandria · Giza · Casablanca · Rabat · Marrakesh · Fes · Tangier · Algiers · Oran · Constantine · Tunis · Sfax · Tripoli · Benghazi · Khartoum · Nouakchott |
| **Sub-Saharan Africa** (12) | Nairobi · Johannesburg · Lagos · Accra · Addis Ababa · Dar es Salaam · Kinshasa · Dakar · Abidjan · Kampala · Cape Town · Luanda |
| **South America** (1) | São Paulo |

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
