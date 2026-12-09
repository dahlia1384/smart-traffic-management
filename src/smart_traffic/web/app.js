"use strict";

// Congestion colour ramps. The light one is a step darker so it reads on a pale map.
const RAMPS = {
  dark: [[0.0, [34, 197, 94]], [0.25, [163, 230, 53]], [0.5, [250, 204, 21]], [0.75, [249, 115, 22]], [1.0, [220, 38, 38]]],
  light: [[0.0, [22, 163, 74]], [0.25, [101, 163, 13]], [0.5, [202, 138, 4]], [0.75, [234, 88, 12]], [1.0, [220, 38, 38]]],
};
const theme = () => (document.documentElement.dataset.theme === "light" ? "light" : "dark");
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

const state = {
  city: null,
  summary: null,
  timestamps: [],
  idx: 0,
  mode: "observed",
  layer: null,
  contextLayer: null,
  worldLayer: L.layerGroup(),
  selected: null,
  playing: null,
  citywide: [],
  horizon: null,
  unit: "kph",
  thin: false,
  pending: 0,
  geo: null,
  corridors: [],
  corridor: null, // "name|direction" of the highlighted highway
  corridorEdges: null,
  showVehicles: false,
};

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// Two-letter country code → flag emoji (regional indicator letters).
function flagEmoji(code) {
  if (!/^[a-z]{2}$/i.test(code || "")) return "";
  return String.fromCodePoint(...[...code.toUpperCase()].map((ch) => 0x1f1a5 + ch.charCodeAt(0)));
}

async function api(path, opts) {
  state.pending++;
  $("loading").hidden = false;
  try {
    const r = await fetch(path, opts);
    if (!r.ok) {
      let detail = r.statusText;
      try { detail = (await r.json()).detail || detail; } catch { /* not json */ }
      throw new Error(typeof detail === "string" ? detail : detail.map?.((d) => d.msg).join("; ") || JSON.stringify(detail));
    }
    return r.status === 204 ? null : await r.json();
  } finally {
    if (--state.pending === 0) $("loading").hidden = true;
  }
}
const cityApi = (path) => api(`/api/cities/${state.city}${path}`);

function colorFor(c) {
  const STOPS = RAMPS[theme()];
  if (c == null) return theme() === "light" ? "#a3acbb" : "#4b5263";
  for (let i = 1; i < STOPS.length; i++) {
    const [t1, c1] = STOPS[i];
    const [t0, c0] = STOPS[i - 1];
    if (c <= t1) {
      const f = (c - t0) / (t1 - t0);
      return `rgb(${c0.map((v, k) => Math.round(v + f * (c1[k] - v))).join(",")})`;
    }
  }
  return "rgb(220,38,38)";
}

// Timestamps are the city's local wall-clock time (no UTC offset), so they are shown as-is.
const d = (iso) => new Date(iso);
const fmtClock = (iso) => d(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
const fmtDay = (iso) => `${DAY_NAMES[(d(iso).getDay() + 6) % 7]} ${d(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" })}`;
const pct = (v) => (v == null ? "–" : `${Math.round(v * 100)}%`);
const speed = (kph) => (kph == null ? "–" : state.unit === "mph" ? `${Math.round(kph / 1.609)} mph` : `${Math.round(kph)} km/h`);
const pyDay = (iso) => (d(iso).getDay() + 6) % 7;

// ---------------------------------------------------------------- map
const map = L.map("map", { zoomControl: false, preferCanvas: true, worldCopyJump: true, minZoom: 2, zoomSnap: 0.25 });
L.control.zoom({ position: "topleft" }).addTo(map);
map.createPane("labels").classList.add("leaflet-labels-pane");
map.getPane("labels").style.zIndex = 450;
// Esri's gray canvas (dark or light): keyless, with a separate label layer drawn above the traffic.
const ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas";
const basemapUrl = (part) => `${ESRI}/World_${theme() === "light" ? "Light" : "Dark"}_Gray_${part}/MapServer/tile/{z}/{y}/{x}`;
const baseTiles = L.tileLayer(basemapUrl("Base"), {
  attribution: 'Basemap &copy; <a href="https://www.esri.com/">Esri</a>, HERE, Garmin, &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  maxZoom: 20,
  maxNativeZoom: 16,
}).addTo(map);
const labelTiles = L.tileLayer(basemapUrl("Reference"), {
  pane: "labels",
  maxZoom: 20,
  maxNativeZoom: 16,
}).addTo(map);
map.setView([20, 10], 2);

// Map detail (streets, water, parks, rail) sits above the basemap and below traffic.
map.createPane("context").style.zIndex = 350;
const contextRenderer = L.canvas({ pane: "context", padding: 0.5 });
const CONTEXT_STYLES = {
  dark: {
    green: { stroke: false, fill: true, fillColor: "#12241a", fillOpacity: 1 },
    water: { stroke: false, fill: true, fillColor: "#0d2033", fillOpacity: 1 },
    waterway: { color: "#173350", weight: 3, opacity: 1 },
    coastline: { color: "#22476b", weight: 1.5, opacity: 1 },
    rail: { color: "#3b4254", weight: 1.2, opacity: 1, dashArray: "4 4" },
    street: { color: "#252c3a", weight: 1.1, opacity: 1 },
  },
  light: {
    green: { stroke: false, fill: true, fillColor: "#dcebdd", fillOpacity: 1 },
    water: { stroke: false, fill: true, fillColor: "#cfe0f1", fillOpacity: 1 },
    waterway: { color: "#b3cce6", weight: 3, opacity: 1 },
    coastline: { color: "#9dbbd9", weight: 1.5, opacity: 1 },
    rail: { color: "#b4bac6", weight: 1.2, opacity: 1, dashArray: "4 4" },
    street: { color: "#dfe3ea", weight: 1.1, opacity: 1 },
  },
};
const contextStyle = (f) => ({ ...CONTEXT_STYLES[theme()][f.properties.kind], interactive: false });

async function loadContext() {
  if (state.contextLayer) { map.removeLayer(state.contextLayer); state.contextLayer = null; }
  const slug = state.city;
  const geo = await cityApi("/context");
  if (slug !== state.city || !geo.features.length) return;
  state.contextLayer = L.geoJSON(geo, {
    renderer: contextRenderer,
    interactive: false,
    style: contextStyle,
  }).addTo(map);
}

// Traffic is drawn on a canvas: cities with every street have tens of thousands of segments.
map.createPane("traffic").style.zIndex = 420;
const trafficRenderer = L.canvas({ pane: "traffic", padding: 0.3, tolerance: 4 });
const CLASS_WEIGHT = {
  motorway: 4.2, trunk: 3.8, primary: 3.2, secondary: 2.6, tertiary: 2.1,
  motorway_link: 2.2, trunk_link: 2.0, primary_link: 1.8, secondary_link: 1.6, tertiary_link: 1.4,
};
function roadWeight(p) {
  const base = CLASS_WEIGHT[p.road_class] ?? 1.1;
  const zoom = map.getZoom();
  const scale = zoom >= 16 ? 1.6 : zoom >= 15 ? 1.3 : zoom >= 14 ? 1.0 : 0.8;
  return (base + Math.min(p.lanes, 4) * 0.15) * scale;
}
function roadStyle(f) {
  const v = valueOf(f.properties);
  const minor = !(f.properties.road_class in CLASS_WEIGHT);
  const focus = state.corridorEdges;
  if (focus && focus.has(f.properties.edge_id)) {
    return { color: colorFor(v), weight: roadWeight(f.properties) + 2.5, opacity: 1, lineCap: "round", lineJoin: "round" };
  }
  if (f.properties.edge_id === state.selected) {
    return { color: theme() === "light" ? "#111827" : "#ffffff", weight: roadWeight(f.properties) + 3, opacity: 1, lineCap: "round", lineJoin: "round" };
  }
  return {
    color: colorFor(v),
    weight: roadWeight(f.properties),
    // Quiet side streets recede; congested ones stay bright so problems stand out.
    // Dimmed when a highway is focused, or when vehicles are shown on top.
    opacity: (minor ? 0.45 + Math.min(v ?? 0, 0.6) : 0.95) * (focus ? 0.3 : state.showVehicles ? 0.55 : 1),
    lineCap: "round",
    lineJoin: "round",
  };
}
map.on("zoomend", () => { if (state.layer) state.layer.setStyle(roadStyle); });

const vehicles = new VehicleLayer(map, $("map-wrap"));
vehicles.onChange = renderVehicleLegend;

function renderVehicleLegend() {
  const counts = vehicles.counts();
  $("vehicle-speed").textContent = `· ${TIME_SCALE}× speed`;
  $("vehicle-types").innerHTML = Object.entries(VEHICLE_TYPES).map(([k, t]) =>
    `<div><i style="background:${vehicleColor(t)};width:${Math.round(6 + t.length * 1.4)}px"></i>${t.label}<b>${counts[k].toLocaleString()}</b></div>`).join("");
  const n = vehicles.vehicles.length;
  $("vehicle-note").textContent = !n ? "No traffic in view at this time."
    : vehicles.perIcon > 1.5 ? `Each icon ≈ ${Math.round(vehicles.perIcon)} vehicles` : "Each icon is one vehicle";
}

function setVehicles(on, remember = true) {
  if (remember) state.showVehicles = on;
  $("vehicles-btn").setAttribute("aria-pressed", String(on));
  $("vehicle-legend").hidden = !on;
  vehicles.setEnabled(on);
  if (state.layer) state.layer.setStyle(roadStyle);
}
$("vehicles-btn").addEventListener("click", () => setVehicles(!state.showVehicles));

const valueOf = (p) => (state.mode === "observed" ? p.congestion : p.predicted_congestion);

function popupHtml(p) {
  const head = `<div class="popup-title">${esc(p.name)}</div>
    <div class="popup-sub">${esc(p.road_class)} · ${p.lanes} lane${p.lanes > 1 ? "s" : ""} · limit ${speed(p.speed_limit_kph)}</div>`;
  if (state.mode === "observed") {
    return `${head}<div class="popup-big" style="color:${colorFor(p.congestion)}">${pct(p.congestion)} <span class="small muted">${p.level}</span></div>
      Speed <b>${speed(p.mean_speed_kph)}</b> of ${speed(p.free_flow_kph)}<br>Flow <b>${Math.round(p.flow_vph).toLocaleString()}</b> veh/h`;
  }
  const arrow = p.change > 0.02 ? "▲" : p.change < -0.02 ? "▼" : "→";
  return `${head}<div class="popup-big" style="color:${colorFor(p.predicted_congestion)}">${pct(p.predicted_congestion)} <span class="small muted">in ${state.horizon} min</span></div>
    Now ${pct(p.current_congestion)} ${arrow} ${p.level}`;
}

async function loadLayer(fit = false) {
  const ts = state.timestamps[state.idx];
  const path = state.mode === "observed" ? "congestion" : "predict";
  const geo = await cityApi(`/${path}?at=${encodeURIComponent(ts)}`);
  const layer = L.geoJSON(geo, {
    renderer: trafficRenderer,
    style: roadStyle,
    onEachFeature: (f, l) => {
      l.bindPopup(() => popupHtml(f.properties), { maxWidth: 260 });
      l.on("click", () => selectEdge(f.properties.edge_id));
    },
  });
  if (state.layer) map.removeLayer(state.layer);
  state.layer = layer.addTo(map);
  if (fit) map.fitBounds(layer.getBounds(), { padding: [30, 30] });
  state.geo = geo;
  vehicles.setGeoJSON(geo, state.mode === "observed" ? "observed" : "forecast");
  loadCorridors();

  const values = geo.features.map((f) => valueOf(f.properties)).filter((v) => v != null);
  $("stat-congestion").textContent = pct(values.reduce((a, b) => a + b, 0) / Math.max(values.length, 1));
  $("stat-severe").textContent = values.filter((v) => v >= 0.75).length.toLocaleString();
  const shown = state.mode === "observed" ? ts : geo.target_timestamp;
  $("clock-time").textContent = fmtClock(shown);
  $("clock-date").textContent = `${fmtDay(shown)} · ${state.summary.locale.timezone}` +
    (state.mode === "predicted" ? ` · forecast from ${fmtClock(ts)}` : "");
  $("mode-badge").hidden = state.mode !== "predicted";
  $("mode-badge").textContent = `Forecast · ${fmtClock(geo.target_timestamp)}`;
  drawChart($("citywide"), state.citywide, state.citywide.findIndex((p) => p.timestamp === ts));
  updateSliderFill();
}

// -------------------------------------------------------------- charts
function drawChart(canvas, points, marker = -1) {
  const values = points.map((p) => p.congestion ?? 0);
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  canvas.width = w * dpr; canvas.height = h * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, w, h);
  if (!values.length) return;
  const left = 28, right = 4, top = 6, bottom = 18;
  const max = Math.max(0.5, Math.ceil(Math.max(...values) * 4) / 4);
  const x = (i) => left + (i / Math.max(values.length - 1, 1)) * (w - left - right);
  const y = (v) => top + (1 - v / max) * (h - top - bottom);

  ctx.font = "10px Inter, system-ui, sans-serif";
  const accent = css("--accent");
  ctx.fillStyle = css("--faint");
  ctx.strokeStyle = css("--line");
  ctx.lineWidth = 1;
  for (let g = 0; g <= max + 1e-9; g += max / 2) {
    ctx.beginPath(); ctx.moveTo(left, y(g)); ctx.lineTo(w - right, y(g)); ctx.stroke();
    ctx.textAlign = "right"; ctx.textBaseline = "middle";
    ctx.fillText(`${Math.round(g * 100)}%`, left - 6, y(g));
  }
  ctx.textAlign = "center"; ctx.textBaseline = "alphabetic";
  points.forEach((p, i) => {
    const t = d(p.timestamp);
    if (t.getMinutes() === 0 && t.getHours() % 6 === 0) ctx.fillText(`${String(t.getHours()).padStart(2, "0")}:00`, x(i), h - 4);
  });

  const line = new Path2D();
  values.forEach((v, i) => (i ? line.lineTo(x(i), y(v)) : line.moveTo(x(i), y(v))));
  const area = new Path2D(line);
  area.lineTo(x(values.length - 1), y(0)); area.lineTo(x(0), y(0)); area.closePath();
  const fill = ctx.createLinearGradient(0, top, 0, h - bottom);
  fill.addColorStop(0, `${accent}59`); fill.addColorStop(1, `${accent}00`);
  ctx.fillStyle = fill; ctx.fill(area);
  ctx.strokeStyle = accent; ctx.lineWidth = 1.8; ctx.lineJoin = "round"; ctx.stroke(line);

  if (marker >= 0) {
    ctx.strokeStyle = css("--muted"); ctx.lineWidth = 1; ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(x(marker), top); ctx.lineTo(x(marker), h - bottom); ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = colorFor(values[marker]);
    ctx.beginPath(); ctx.arc(x(marker), y(values[marker]), 4, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = css("--card"); ctx.lineWidth = 2; ctx.stroke();
  }
}

async function loadCitywide() {
  state.citywide = await cityApi(`/citywide?end=${encodeURIComponent(state.timestamps[state.idx])}&hours=24`);
}

async function selectEdge(edgeId) {
  state.selected = edgeId;
  if (state.layer) state.layer.setStyle(roadStyle);
  const ts = state.timestamps[state.idx];
  const data = await cityApi(`/edges/${encodeURIComponent(edgeId)}/timeseries?end=${encodeURIComponent(ts)}&hours=24`);
  $("edge-section").hidden = false;
  $("edge-name").textContent = data.name;
  const last = data.points[data.points.length - 1];
  $("edge-meta").textContent = `${data.road_class} · ${data.lanes} lane${data.lanes > 1 ? "s" : ""} · limit ${speed(data.speed_limit_kph)}` +
    (last ? ` · now ${pct(last.congestion)}, ${speed(last.mean_speed_kph)}` : "");
  drawChart($("edge-chart"), data.points, data.points.length - 1);
}

// ------------------------------------------------------------ corridors
const BEARING = { Northbound: 0, Eastbound: 90, Southbound: 180, Westbound: 270 };

async function loadCorridors() {
  const slug = state.city, ts = state.timestamps[state.idx];
  const mode = state.mode === "predicted" ? "forecast" : "observed";
  let data;
  try {
    data = await cityApi(`/corridors?at=${encodeURIComponent(ts)}&mode=${mode}`);
  } catch {
    data = { corridors: [] };
  }
  if (slug !== state.city || ts !== state.timestamps[state.idx]) return;
  state.corridors = data.corridors;
  const active = state.corridors.find((c) => `${c.name}|${c.direction}` === state.corridor);
  state.corridorEdges = active ? new Set(active.edge_ids) : null;
  if (!active) state.corridor = null;
  renderCorridors();
  if (state.layer) state.layer.setStyle(roadStyle);
}

function renderCorridors() {
  const list = $("corridors");
  list.innerHTML = "";
  $("corridors-empty").hidden = state.corridors.length > 0;
  $("corridor-note").textContent = state.mode === "predicted" ? `in ${state.horizon} min · vs free flow` : "vs free flow";
  for (const c of state.corridors) {
    const key = `${c.name}|${c.direction}`;
    const severity = Math.min(Math.max((c.delay_ratio - 1) / 1.2, 0), 1);
    const delay = c.delay_minutes >= 0.1
      ? `<span class="delay" style="color:${colorFor(severity)}">+${c.delay_minutes.toFixed(1)} min</span>`
      : `<span class="delay" style="color:${colorFor(0)}">free-flowing</span>`;
    const li = document.createElement("li");
    li.classList.toggle("active", key === state.corridor);
    li.innerHTML = `
      <span class="dir" title="${esc(c.direction)}">
        <svg viewBox="0 0 24 24" style="transform:rotate(${BEARING[c.direction] ?? 0}deg)"><path d="M12 19V5M6 11l6-6 6 6"/></svg>
      </span>
      <div class="body">
        <div class="row"><span class="name" title="${esc(c.name)}">${esc(c.name)}</span>
          <span class="minutes">${c.minutes.toFixed(1)}<small> min</small></span></div>
        <div class="row sub"><span>${esc(c.direction)} · ${unitDistance(c.length_km)} · ${speed(c.mean_speed_kph)}</span>${delay}</div>
      </div>`;
    li.addEventListener("click", () => focusCorridor(c));
    list.appendChild(li);
  }
}

function unitDistance(km) {
  return state.unit === "mph" ? `${(km / 1.609).toFixed(1)} mi` : `${km.toFixed(1)} km`;
}

function focusCorridor(c) {
  const key = `${c.name}|${c.direction}`;
  if (state.corridor === key) {
    state.corridor = null;
    state.corridorEdges = null;
  } else {
    state.corridor = key;
    state.corridorEdges = new Set(c.edge_ids);
    const [w, s, e, n] = c.bounds;
    map.flyToBounds([[s, w], [n, e]], { padding: [60, 60], maxZoom: 16, duration: 0.8 });
  }
  renderCorridors();
  if (state.layer) state.layer.setStyle(roadStyle);
}

async function loadBottlenecks() {
  const items = await cityApi("/bottlenecks?top=15");
  const max = Math.max(...items.map((b) => b.score), 1e-6);
  $("bottlenecks").innerHTML = "";
  for (const b of items) {
    const li = document.createElement("li");
    li.innerHTML = `
      <span class="rank">${b.rank}</span>
      <div class="body">
        <div class="row"><span class="name" title="${esc(b.name)}">${esc(b.name)}</span><span class="score">${b.score.toFixed(2)}</span></div>
        <div class="sub">Rush hour ${pct(b.peak_congestion)} · queue pattern ${pct(b.queue_signature)} · ${esc(b.road_class)}</div>
        <div class="meter"><div style="width:${(b.score / max) * 100}%; background:${colorFor(b.peak_congestion * 1.4)}"></div></div>
      </div>`;
    li.addEventListener("click", () => {
      map.flyTo([b.mid_lat, b.mid_lon], Math.max(map.getZoom(), 16), { duration: 0.8 });
      selectEdge(b.edge_id);
    });
    $("bottlenecks").appendChild(li);
  }
}

// ------------------------------------------------------------- cities
// Country -> state/province -> city. Cities with no region (city-states) sit straight under the country.
function groupCities(cities) {
  const countries = new Map();
  for (const c of cities) {
    const country = c.country || "Other";
    const region = c.region && c.region !== c.name ? c.region : "";
    if (!countries.has(country)) countries.set(country, { code: c.country_code, regions: new Map() });
    const g = countries.get(country);
    g.code ||= c.country_code;
    if (!g.regions.has(region)) g.regions.set(region, []);
    g.regions.get(region).push(c);
  }
  const byName = (a, b) => a.localeCompare(b);
  return [...countries.keys()].sort(byName).map((country) => {
    const g = countries.get(country);
    const regions = [...g.regions.keys()].sort((a, b) => (a === "") - (b === "") || byName(a, b))
      .map((region) => ({ region, cities: g.regions.get(region).sort((a, b) => byName(a.name, b.name)) }));
    return { country, code: g.code, count: regions.reduce((n, r) => n + r.cities.length, 0), regions };
  });
}

async function refreshCities() {
  const cities = await api("/api/cities");
  readyCities = cities.filter((c) => c.state === "ready");
  const sel = $("city-select");
  sel.innerHTML = "";
  const addOption = (parent, c, label) => {
    const opt = document.createElement("option");
    opt.value = c.slug;
    opt.textContent = label;
    parent.appendChild(opt);
  };
  const placeholder = new Option("Choose a city…", "");
  placeholder.hidden = true;
  sel.appendChild(placeholder);
  const demo = readyCities.filter((c) => c.slug === "demo");
  for (const c of demo) addOption(sel, c, c.name);
  for (const g of groupCities(readyCities.filter((c) => c.slug !== "demo"))) {
    for (const r of g.regions) {
      const group = document.createElement("optgroup");
      group.label = [`${flagEmoji(g.code)} ${g.country}`.trim(), r.region].filter(Boolean).join(" · ");
      for (const c of r.cities) addOption(group, c, c.name);
      sel.appendChild(group);
    }
  }
  sel.value = $("world-view").hidden && state.city ? state.city : "";
  renderWorld(cities);
  return cities;
}

function cityRow(c) {
  const isReady = c.state === "ready";
  const level = c.rush_hour_congestion ?? c.latest_mean_congestion;
  const li = document.createElement("li");
  li.innerHTML = `
    <span class="swatch" style="background:${isReady ? colorFor(level * 2) : colorFor(null)}"></span>
    <div class="body">
      <div class="row"><span class="name">${esc(c.name)}</span><span class="score">${isReady ? pct(level) : esc(c.state)}</span></div>
      <div class="sub">${c.edges ? `${c.edges.toLocaleString()} segments` : ""}${c.timezone ? ` · ${esc(c.timezone)}` : ""}</div>
    </div>`;
  if (isReady) li.addEventListener("click", () => openCity(c.slug));
  return li;
}

function renderWorld(cities) {
  lastCities = cities;
  const tree = $("city-list");
  const open = new Set([...tree.querySelectorAll("details[open]")].map((d) => d.dataset.key));
  const first = !tree.children.length;
  tree.innerHTML = "";
  state.worldLayer.clearLayers();

  const building = cities.filter((c) => c.state !== "ready");
  if (building.length) {
    const ol = document.createElement("ol");
    ol.className = "list";
    building.forEach((c) => ol.appendChild(cityRow(c)));
    tree.insertAdjacentHTML("beforeend", '<div class="tree-label">Building</div>');
    tree.appendChild(ol);
  }

  for (const g of groupCities(readyCities)) {
    const country = document.createElement("details");
    country.className = "country";
    country.dataset.key = g.country;
    country.open = first || open.has(g.country);
    country.innerHTML = `<summary><span class="flag">${flagEmoji(g.code)}</span><span class="label">${esc(g.country)}</span><span class="count">${g.count}</span></summary>`;
    for (const r of g.regions) {
      const ol = document.createElement("ol");
      ol.className = "list";
      r.cities.forEach((c) => ol.appendChild(cityRow(c)));
      if (r.region) {
        const region = document.createElement("details");
        region.className = "region";
        region.dataset.key = `${g.country}/${r.region}`;
        region.open = first || open.has(region.dataset.key);
        region.innerHTML = `<summary><span class="label">${esc(r.region)}</span><span class="count">${r.cities.length}</span></summary>`;
        region.appendChild(ol);
        country.appendChild(region);
      } else {
        country.appendChild(ol);
      }
    }
    tree.appendChild(country);
  }

  for (const c of readyCities) {
    if (!c.center) continue;
    const level = c.rush_hour_congestion ?? c.latest_mean_congestion;
    L.circleMarker(c.center, {
      radius: 8 + Math.sqrt(c.edges || 100) / 7,
      color: "rgba(255,255,255,.85)", weight: 1.5, fillOpacity: 0.9, fillColor: colorFor(level * 2),
    }).bindTooltip(`<b>${esc(c.name)}</b><br>${pct(level)} rush-hour congestion`, { direction: "top", offset: [0, -6] })
      .on("click", () => openCity(c.slug))
      .addTo(state.worldLayer);
  }
}

function showWorld() {
  stopPlaying();
  $("city-select").value = "";
  setVehicles(false, false);
  $("vehicles-btn").hidden = true;
  if (state.layer) { map.removeLayer(state.layer); state.layer = null; }
  if (state.contextLayer) { map.removeLayer(state.contextLayer); state.contextLayer = null; }
  $("city-view").hidden = true;
  $("world-view").hidden = false;
  $("mode-badge").hidden = true;
  $("world-btn").classList.add("active");
  state.worldLayer.addTo(map);
  const pts = [];
  state.worldLayer.eachLayer((l) => pts.push(l.getLatLng()));
  if (pts.length > 1) map.flyToBounds(L.latLngBounds(pts), { padding: [80, 80], maxZoom: 5, duration: 1 });
  history.replaceState(null, "", "#world");
}

async function openCity(slug) {
  stopPlaying();
  state.city = slug;
  state.selected = null;
  state.corridor = null;
  state.corridorEdges = null;
  vehicles.clear();
  $("vehicles-btn").hidden = false;
  $("city-select").value = slug;
  $("world-btn").classList.remove("active");
  map.removeLayer(state.worldLayer);
  $("world-view").hidden = true;
  $("city-view").hidden = false;
  $("edge-section").hidden = true;
  const linked = new URLSearchParams(location.hash.slice(1));
  const linkedTime = linked.get("city") === slug ? linked.get("t") : null;
  const linkedMode = linked.get("city") === slug ? linked.get("mode") : null;

  const [summary, timestamps] = await Promise.all([cityApi("/summary"), cityApi("/timestamps")]);
  state.summary = summary;
  state.timestamps = timestamps;
  state.unit = summary.locale.speed_unit;
  state.thin = summary.network.edges > 600;
  const loc = summary.locale;
  $("city-name").textContent = summary.city.name || summary.network.name;
  const flag = flagEmoji(loc.country_code);
  if (flag) $("city-name").insertAdjacentHTML("beforeend", ` <span class="flag" title="${esc(summary.city.country || "")}">${flag}</span>`);
  $("city-meta").textContent = summary.city.display_name || "";
  const weekend = loc.weekend_days.map((x) => DAY_NAMES[x]).join("–");
  $("city-chips").innerHTML = [
    `<b>${summary.network.edges.toLocaleString()}</b> segments`,
    `<b>${Math.round(summary.network.lane_km).toLocaleString()}</b> lane-km`,
    `Weekend <b>${weekend}</b>`,
    `Drives on the <b>${loc.driving_side}</b>`,
    `<b>${loc.speed_unit === "mph" ? "mph" : "km/h"}</b>`,
  ].map((t) => `<span class="chip">${t}</span>`).join("");

  if (summary.model) {
    state.horizon = summary.model.horizon_minutes;
    $("horizon-label").textContent = `+${state.horizon}m`;
    $("stat-mae").textContent = `±${Math.round(summary.model.metrics.mae * 100 * 10) / 10}%`;
    $("mode-predicted").disabled = false;
  } else {
    $("mode-predicted").disabled = true;
    setMode("observed", false);
  }
  // Open at the latest local workday evening peak, so there is traffic to look at.
  let start = timestamps.length - 1;
  for (let i = timestamps.length - 1; i >= 0; i--) {
    const t = d(timestamps[i]);
    if (!loc.weekend_days.includes(pyDay(timestamps[i])) && t.getHours() === 17 && t.getMinutes() === 30) { start = i; break; }
  }
  if (linkedTime && timestamps.includes(linkedTime)) start = timestamps.indexOf(linkedTime);
  $("slider").max = timestamps.length - 1;
  state.idx = start;
  setMode(linkedMode === "forecast" && summary.model ? "predicted" : "observed", false);
  $("slider").value = start;
  const detail = loadContext();
  await loadCitywide();
  await loadLayer(true);
  if (state.showVehicles) setVehicles(true);
  await Promise.all([loadBottlenecks(), detail]);
  syncHash();
}

// ---------------------------------------------------------- add a city
const dialog = $("add-dialog");
$("add-btn").addEventListener("click", () => { $("add-error").hidden = true; dialog.showModal(); $("add-query").focus(); });
$("add-cancel").addEventListener("click", () => dialog.close());
document.querySelectorAll(".chip-btn").forEach((b) => b.addEventListener("click", () => { $("add-query").value = b.textContent; }));

$("add-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = { query: $("add-query").value.trim(), radius_m: Number($("add-radius").value), road_level: $("add-level").value };
  try {
    const job = await api("/api/cities", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    dialog.close();
    $("add-query").value = "";
    pollJob(job.slug, body.query);
  } catch (err) {
    $("add-error").textContent = err.message;
    $("add-error").hidden = false;
  }
});

function toast(text, progress = null, error = false) {
  $("toast").hidden = false;
  $("toast").classList.toggle("error", error);
  $("toast-text").textContent = text;
  $("toast-bar").parentElement.hidden = progress == null;
  if (progress != null) $("toast-bar").style.width = `${Math.round(progress * 100)}%`;
}
$("toast-close").addEventListener("click", () => { $("toast").hidden = true; });

async function pollJob(slug, label = slug) {
  let job;
  try { job = await api(`/api/cities/${slug}/status`); } catch (err) { return toast(err.message, null, true); }
  if (job.state === "ready") {
    toast(`${label} is ready`, 1);
    setTimeout(() => { $("toast").hidden = true; }, 2500);
    await refreshCities();
    openCity(slug);
  } else if (job.state === "failed") {
    toast(`Couldn't build ${label}: ${job.error}`, null, true);
  } else {
    toast(`${label}: ${job.message}`, job.progress);
    setTimeout(() => pollJob(slug, label), 1500);
  }
}

// ------------------------------------------------------------ controls
function syncHash() {
  if (!state.city || !$("world-view").hidden) return;
  const params = new URLSearchParams({ city: state.city });
  if (state.mode === "predicted") params.set("mode", "forecast");
  if (state.timestamps.length) params.set("t", state.timestamps[state.idx]);
  history.replaceState(null, "", `#${params}`);
}

function updateSliderFill() {
  const s = $("slider");
  s.style.setProperty("--pct", `${(s.value / Math.max(s.max, 1)) * 100}%`);
}

let debounce;
function setIndex(i) {
  state.idx = i;
  $("slider").value = i;
  updateSliderFill();
  clearTimeout(debounce);
  debounce = setTimeout(async () => {
    await loadCitywide();
    await loadLayer();
    if (state.selected) selectEdge(state.selected);
    syncHash();
  }, 120);
}

function setMode(mode, reload = true) {
  state.mode = mode;
  $("mode-observed").classList.toggle("active", mode === "observed");
  $("mode-predicted").classList.toggle("active", mode === "predicted");
  if (reload) loadLayer().then(syncHash);
}

function stopPlaying() {
  if (state.playing) { clearInterval(state.playing); state.playing = null; }
  $("play").classList.remove("playing");
}

$("slider").addEventListener("input", (e) => setIndex(Number(e.target.value)));
$("mode-observed").addEventListener("click", () => setMode("observed"));
$("mode-predicted").addEventListener("click", () => setMode("predicted"));
$("city-select").addEventListener("change", (e) => openCity(e.target.value));
$("world-btn").addEventListener("click", showWorld);
$("edge-close").addEventListener("click", () => {
  $("edge-section").hidden = true;
  state.selected = null;
  if (state.layer) state.layer.setStyle(roadStyle);
});
$("play").addEventListener("click", () => {
  if (state.playing) return stopPlaying();
  $("play").classList.add("playing");
  state.playing = setInterval(() => setIndex((state.idx + 1) % state.timestamps.length), 700);
});
document.addEventListener("keydown", (e) => {
  if (e.target.matches("input, select, textarea") || dialog.open || !state.timestamps.length) return;
  if (e.key === "ArrowRight") setIndex(Math.min(state.idx + 1, state.timestamps.length - 1));
  if (e.key === "ArrowLeft") setIndex(Math.max(state.idx - 1, 0));
  if (e.key === " ") { e.preventDefault(); $("play").click(); }
});
let resizeTimer;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => state.city && !$("city-view").hidden && loadLayer(), 200);
});

// --------------------------------------------------------------- theme
let lastCities = [];
function setTheme(next) {
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("theme", next); } catch { /* private mode */ }
  baseTiles.setUrl(basemapUrl("Base"));
  labelTiles.setUrl(basemapUrl("Reference"));
  if (state.contextLayer) state.contextLayer.setStyle(contextStyle);
  if (state.layer) state.layer.setStyle(roadStyle);
  renderWorld(lastCities);
  if (!$("city-view").hidden && state.timestamps.length) {
    drawChart($("citywide"), state.citywide, state.citywide.findIndex((p) => p.timestamp === state.timestamps[state.idx]));
    if (state.selected) selectEdge(state.selected);
    renderCorridors();
    loadBottlenecks();
  }
  if (state.showVehicles) renderVehicleLegend();
}
$("theme-btn").addEventListener("click", () => setTheme(theme() === "light" ? "dark" : "light"));
matchMedia("(prefers-color-scheme: light)").addEventListener("change", (e) => {
  let saved = null;
  try { saved = localStorage.getItem("theme"); } catch { /* ignore */ }
  if (!saved) setTheme(e.matches ? "light" : "dark");
});

// ---------------------------------------------------------------- init
let readyCities = [];
function route() {
  const wanted = new URLSearchParams(location.hash.slice(1)).get("city");
  if (location.hash === "#world" || !readyCities.length) return showWorld();
  const slug = readyCities.some((c) => c.slug === wanted) ? wanted : readyCities[0].slug;
  if (slug !== state.city || !$("world-view").hidden) return openCity(slug);
  return null;
}
window.addEventListener("hashchange", () => { route()?.catch?.((err) => toast(err.message, null, true)); });

(async function init() {
  const cities = await refreshCities();
  readyCities = cities.filter((c) => c.state === "ready");
  for (const c of cities.filter((c) => !["ready", "failed"].includes(c.state))) pollJob(c.slug, c.name);
  await route();
})().catch((err) => toast(`Failed to load: ${err.message}`, null, true));
