"use strict";

const STOPS = [
  [0.0, [34, 197, 94]],
  [0.25, [163, 230, 53]],
  [0.5, [250, 204, 21]],
  [0.75, [249, 115, 22]],
  [1.0, [220, 38, 38]],
];

const state = {
  timestamps: [],
  idx: 0,
  mode: "observed",
  layer: null,
  selected: null,
  playing: null,
  citywide: [],
  horizon: null,
};

const $ = (id) => document.getElementById(id);
const api = (path) => fetch(path).then((r) => {
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
});

function colorFor(c) {
  if (c == null) return "#555";
  for (let i = 1; i < STOPS.length; i++) {
    const [t1, c1] = STOPS[i];
    const [t0, c0] = STOPS[i - 1];
    if (c <= t1) {
      const f = (c - t0) / (t1 - t0);
      const rgb = c0.map((v, k) => Math.round(v + f * (c1[k] - v)));
      return `rgb(${rgb.join(",")})`;
    }
  }
  return "rgb(220,38,38)";
}

const fmtTime = (iso) =>
  new Date(iso).toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
const pct = (v) => (v == null ? "–" : `${Math.round(v * 100)}%`);

// ---------------------------------------------------------------- map
const map = L.map("map", { zoomControl: true, preferCanvas: true });
L.tileLayer("https://{s}.basemap.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png", {
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; CARTO',
  maxZoom: 20,
}).addTo(map);

function valueOf(p) {
  return state.mode === "observed" ? p.congestion : p.predicted_congestion;
}

function popupHtml(p) {
  const rows = state.mode === "observed"
    ? `Congestion <b>${pct(p.congestion)}</b> (${p.level})<br>Speed ${p.mean_speed_kph} / ${p.free_flow_kph} km/h<br>Flow ${Math.round(p.flow_vph)} veh/h`
    : `Now <b>${pct(p.current_congestion)}</b> → in ${state.horizon} min <b>${pct(p.predicted_congestion)}</b> (${p.level})`;
  return `<b>${p.name}</b><br><span style="color:#888">${p.road_class} · ${p.lanes} lane(s)</span><br>${rows}`;
}

async function loadLayer(fit = false) {
  const ts = state.timestamps[state.idx];
  const url = state.mode === "observed"
    ? `/api/congestion?at=${encodeURIComponent(ts)}`
    : `/api/predict?at=${encodeURIComponent(ts)}`;
  const geo = await api(url);
  const layer = L.geoJSON(geo, {
    style: (f) => ({
      color: colorFor(valueOf(f.properties)),
      weight: 2 + f.properties.lanes * 1.3,
      opacity: 0.9,
      lineCap: "round",
    }),
    onEachFeature: (f, l) => {
      l.bindPopup(() => popupHtml(f.properties));
      l.on("click", () => selectEdge(f.properties.edge_id));
    },
  });
  if (state.layer) map.removeLayer(state.layer);
  state.layer = layer.addTo(map);
  if (fit) map.fitBounds(layer.getBounds(), { padding: [20, 20] });

  const values = geo.features.map((f) => valueOf(f.properties)).filter((v) => v != null);
  const mean = values.reduce((a, b) => a + b, 0) / Math.max(values.length, 1);
  $("stat-congestion").textContent = pct(mean);
  $("stat-severe").textContent = values.filter((v) => v >= 0.75).length;
  $("time-label").textContent = state.mode === "observed"
    ? fmtTime(ts)
    : `${fmtTime(ts)} → forecast for ${fmtTime(geo.target_timestamp)}`;
  drawChart($("citywide"), state.citywide.map((p) => p.congestion), markerIndex());
}

function markerIndex() {
  const ts = state.timestamps[state.idx];
  return state.citywide.findIndex((p) => p.timestamp === ts);
}

// -------------------------------------------------------------- charts
function drawChart(canvas, values, marker = -1) {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  canvas.width = w * dpr; canvas.height = h * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, w, h);
  if (!values.length) return;
  const pad = 6;
  const x = (i) => pad + (i / Math.max(values.length - 1, 1)) * (w - 2 * pad);
  const y = (v) => h - pad - v * (h - 2 * pad);

  ctx.strokeStyle = "#262c36";
  [0.25, 0.5, 0.75].forEach((g) => { ctx.beginPath(); ctx.moveTo(pad, y(g)); ctx.lineTo(w - pad, y(g)); ctx.stroke(); });

  const grad = ctx.createLinearGradient(0, y(1), 0, y(0));
  grad.addColorStop(0, "#dc2626"); grad.addColorStop(0.5, "#facc15"); grad.addColorStop(1, "#22c55e");
  ctx.strokeStyle = grad; ctx.lineWidth = 2;
  ctx.beginPath();
  values.forEach((v, i) => (i ? ctx.lineTo(x(i), y(v ?? 0)) : ctx.moveTo(x(i), y(v ?? 0))));
  ctx.stroke();

  if (marker >= 0) {
    ctx.strokeStyle = "#60a5fa"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(x(marker), pad); ctx.lineTo(x(marker), h - pad); ctx.stroke();
  }
}

async function loadCitywide() {
  const ts = state.timestamps[state.idx];
  state.citywide = await api(`/api/citywide?end=${encodeURIComponent(ts)}&hours=24`);
}

async function selectEdge(edgeId) {
  state.selected = edgeId;
  const ts = state.timestamps[state.idx];
  const data = await api(`/api/edges/${encodeURIComponent(edgeId)}/timeseries?end=${encodeURIComponent(ts)}&hours=24`);
  $("edge-section").hidden = false;
  $("edge-name").textContent = data.name;
  const last = data.points[data.points.length - 1];
  $("edge-meta").textContent =
    `${data.road_class} · ${data.lanes} lane(s) · ${data.speed_limit_kph} km/h limit` +
    (last ? ` · now ${pct(last.congestion)}` : "");
  drawChart($("edge-chart"), data.points.map((p) => p.congestion), data.points.length - 1);
}

// --------------------------------------------------------- bottlenecks
async function loadBottlenecks() {
  const items = await api("/api/bottlenecks?top=12");
  const max = Math.max(...items.map((b) => b.score), 1e-6);
  $("bottlenecks").innerHTML = "";
  for (const b of items) {
    const li = document.createElement("li");
    li.innerHTML = `
      <span class="rank">${b.rank}</span>
      <span><div>${b.name}</div>
        <div class="muted" style="font-size:12px">peak ${pct(b.peak_congestion)} · queue ${pct(b.queue_signature)}</div>
        <div class="bar" style="width:${(b.score / max) * 100}%"></div></span>
      <span class="score">${b.score.toFixed(2)}</span>`;
    li.addEventListener("click", () => {
      map.flyTo([b.mid_lat, b.mid_lon], Math.max(map.getZoom(), 16));
      selectEdge(b.edge_id);
    });
    $("bottlenecks").appendChild(li);
  }
}

// ------------------------------------------------------------ controls
let debounce;
function setIndex(i) {
  state.idx = i;
  $("slider").value = i;
  clearTimeout(debounce);
  debounce = setTimeout(async () => {
    await loadCitywide();
    await loadLayer();
    if (state.selected) selectEdge(state.selected);
  }, 120);
}

function setMode(mode) {
  state.mode = mode;
  $("mode-observed").classList.toggle("active", mode === "observed");
  $("mode-predicted").classList.toggle("active", mode === "predicted");
  loadLayer();
}

$("slider").addEventListener("input", (e) => setIndex(Number(e.target.value)));
$("mode-observed").addEventListener("click", () => setMode("observed"));
$("mode-predicted").addEventListener("click", () => setMode("predicted"));
$("play").addEventListener("click", () => {
  if (state.playing) {
    clearInterval(state.playing); state.playing = null; $("play").textContent = "▶"; return;
  }
  $("play").textContent = "❚❚";
  state.playing = setInterval(() => setIndex((state.idx + 1) % state.timestamps.length), 600);
});
window.addEventListener("resize", () => loadLayer());

// ---------------------------------------------------------------- init
(async function init() {
  const [summary, timestamps] = await Promise.all([api("/api/summary"), api("/api/timestamps")]);
  state.timestamps = timestamps;
  $("network-name").textContent =
    `${summary.network.name} · ${summary.network.edges} segments · ${summary.network.lane_km} lane-km`;
  if (summary.model) {
    state.horizon = summary.model.horizon_minutes;
    $("horizon-label").textContent = `+${state.horizon} min`;
    $("stat-mae").textContent = summary.model.metrics.mae.toFixed(3);
  } else {
    $("mode-predicted").disabled = true;
  }
  // Start at the last weekday evening peak so the map has something to show.
  let start = timestamps.length - 1;
  for (let i = timestamps.length - 1; i >= 0; i--) {
    const d = new Date(timestamps[i]);
    if (d.getDay() >= 1 && d.getDay() <= 5 && d.getHours() === 17 && d.getMinutes() === 30) { start = i; break; }
  }
  $("slider").max = timestamps.length - 1;
  state.idx = start;
  $("slider").value = start;
  await loadCitywide();
  await loadLayer(true);
  await loadBottlenecks();
})().catch((err) => {
  $("network-name").textContent = `Failed to load: ${err.message}`;
});
