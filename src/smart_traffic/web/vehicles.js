"use strict";

// Animated vehicles drawn over the traffic map.
//
// Each road segment gets vehicles in proportion to its traffic density
// (flow / speed), and they move at the segment's speed for the selected time,
// so congested roads look slow and crowded. At a segment's end a vehicle carries
// on to a connecting segment, found by matching endpoints. It is an
// illustration of the simulated traffic, sped up, not individual tracked cars.

const VEHICLE_TYPES = {
  car: { label: "Car", length: 4.6, width: 1.9, color: "#e6ecf7", light: "#1f2937" },
  motorcycle: { label: "Motorcycle", length: 2.2, width: 0.9, color: "#f472b6", light: "#db2777" },
  truck: { label: "Truck", length: 10, width: 2.5, color: "#fb923c", light: "#ea580c" },
  bus: { label: "Bus", length: 12, width: 2.6, color: "#facc15", light: "#ca8a04" },
};
const isLight = () => document.documentElement.dataset.theme === "light";
const vehicleColor = (t) => (isLight() ? t.light : t.color);
// Fleet mix by road type: more trucks on highways, more buses on main streets.
const FLEET_MIX = {
  highway: { car: 0.8, motorcycle: 0.03, truck: 0.15, bus: 0.02 },
  main: { car: 0.82, motorcycle: 0.06, truck: 0.06, bus: 0.06 },
  local: { car: 0.88, motorcycle: 0.07, truck: 0.04, bus: 0.01 },
};
const HIGHWAY = new Set(["motorway", "trunk", "motorway_link", "trunk_link"]);
const MAIN = new Set(["primary", "secondary", "primary_link", "secondary_link", "tertiary"]);
const TIME_SCALE = 8; // animation runs this many times faster than real time
const MAX_VEHICLES = 1800;
const LINK_M = 25; // a segment starting within this distance of another's end connects to it
const EARTH = 40075016.686;

class VehicleLayer {
  constructor(map, container) {
    this.map = map;
    this.canvas = document.createElement("canvas");
    this.canvas.className = "vehicle-canvas";
    container.appendChild(this.canvas);
    this.ctx = this.canvas.getContext("2d");
    this.enabled = false;
    this.segments = [];
    this.byId = new Map();
    this.starts = new Map(); // spatial hash of segment start points
    this.vehicles = [];
    this.perIcon = 1;
    this.frame = null;
    this.last = 0;
    this.onChange = () => {};
    const reseed = () => this.enabled && this.seed();
    map.on("zoomstart", () => { this.canvas.style.opacity = 0; });
    map.on("zoomend", () => { this.canvas.style.opacity = 1; reseed(); });
    map.on("moveend", reseed);
    map.on("resize", () => this.resize());
    this.resize();
  }

  // Segment geometry is fixed per city; speeds and flows change with the time shown.
  setGeoJSON(geo, mode) {
    const cityChanged = !this.segments.length || geo.features.length !== this.segments.length ||
      !this.byId.has(geo.features[0]?.properties.edge_id);
    if (cityChanged) this.build(geo);
    for (const f of geo.features) {
      const seg = this.byId.get(f.properties.edge_id);
      if (!seg) continue;
      const p = f.properties;
      const free = p.free_flow_kph ?? p.speed_limit_kph ?? 40;
      const kph = mode === "observed" ? (p.mean_speed_kph ?? free)
        : free * (1 - Math.min(p.predicted_congestion ?? 0, 0.95));
      seg.speed = Math.max(kph, 3) / 3.6; // m/s
      const flow = p.flow_vph ?? 0;
      // Density (vehicles per metre) = flow / speed. Forecasts carry no flow, so scale it by the change.
      const scale = mode === "observed" ? 1 : (1 + (p.change ?? 0) * 2);
      seg.density = flow > 0 ? (flow * scale) / (Math.max(kph, 3) * 1000) : 0;
    }
    if (this.enabled) this.seed(!cityChanged);
  }

  build(geo) {
    this.segments = [];
    this.byId = new Map();
    this.starts = new Map();
    const lat0 = geo.features[0]?.geometry.coordinates[0][1] ?? 0;
    this.kx = 111320 * Math.cos((lat0 * Math.PI) / 180);
    this.ky = 110540;
    for (const f of geo.features) {
      const c = f.geometry.coordinates;
      if (c.length < 2) continue;
      const cum = [0];
      for (let i = 1; i < c.length; i++) {
        const dx = (c[i][0] - c[i - 1][0]) * this.kx, dy = (c[i][1] - c[i - 1][1]) * this.ky;
        cum.push(cum[i - 1] + Math.hypot(dx, dy));
      }
      const p = f.properties;
      const kind = HIGHWAY.has(p.road_class) ? "highway" : MAIN.has(p.road_class) ? "main" : "local";
      const seg = {
        id: p.edge_id, coords: c, cum, length: cum[cum.length - 1], lanes: Math.max(1, p.lanes || 1),
        kind, speed: 10, density: 0, next: null,
        west: Math.min(...c.map((x) => x[0])), east: Math.max(...c.map((x) => x[0])),
        south: Math.min(...c.map((x) => x[1])), north: Math.max(...c.map((x) => x[1])),
      };
      if (seg.length < 1) continue;
      this.segments.push(seg);
      this.byId.set(seg.id, seg);
      const key = this.cell(c[0]);
      if (!this.starts.has(key)) this.starts.set(key, []);
      this.starts.get(key).push(seg);
    }
  }

  cell([lon, lat]) {
    return `${Math.floor((lon * this.kx) / LINK_M)},${Math.floor((lat * this.ky) / LINK_M)}`;
  }

  // Segments that start where this one ends, excluding the way straight back.
  successors(seg) {
    if (seg.next) return seg.next;
    const end = seg.coords[seg.coords.length - 1], start = seg.coords[0];
    const cx = Math.floor((end[0] * this.kx) / LINK_M), cy = Math.floor((end[1] * this.ky) / LINK_M);
    const out = [];
    for (let dx = -1; dx <= 1; dx++) {
      for (let dy = -1; dy <= 1; dy++) {
        for (const s of this.starts.get(`${cx + dx},${cy + dy}`) || []) {
          if (s === seg) continue;
          const back = s.coords[s.coords.length - 1];
          const reverse = Math.hypot((back[0] - start[0]) * this.kx, (back[1] - start[1]) * this.ky) < LINK_M &&
            Math.abs(s.length - seg.length) < LINK_M;
          if (!reverse) out.push(s);
        }
      }
    }
    seg.next = out;
    return out;
  }

  visible() {
    const b = this.map.getBounds().pad(0.1);
    const w = b.getWest(), e = b.getEast(), s = b.getSouth(), n = b.getNorth();
    return this.segments.filter((g) => g.east >= w && g.west <= e && g.north >= s && g.south <= n && g.density > 0);
  }

  // Place vehicles on the visible roads in proportion to how many are really there.
  seed(keep = false) {
    const segs = this.visible();
    const total = segs.reduce((n, s) => n + s.density * s.length, 0);
    this.perIcon = Math.max(1, total / MAX_VEHICLES);
    const target = Math.min(MAX_VEHICLES, Math.round(total));
    if (keep && Math.abs(this.vehicles.length - target) < target * 0.15) {
      this.vehicles = this.vehicles.filter((v) => this.byId.get(v.seg.id) === v.seg);
      this.onChange();
      return;
    }
    this.vehicles = [];
    if (!segs.length || !target) { this.onChange(); return; }
    const cdf = [];
    let acc = 0;
    for (const s of segs) { acc += s.density * s.length; cdf.push(acc); }
    for (let i = 0; i < target; i++) {
      const r = Math.random() * acc;
      let lo = 0, hi = cdf.length - 1;
      while (lo < hi) { const mid = (lo + hi) >> 1; if (cdf[mid] < r) lo = mid + 1; else hi = mid; }
      const seg = segs[lo];
      this.vehicles.push(this.spawn(seg, Math.random() * seg.length));
    }
    this.onChange();
  }

  spawn(seg, pos) {
    const mix = FLEET_MIX[seg.kind];
    let r = Math.random(), type = "car";
    for (const [k, share] of Object.entries(mix)) { if ((r -= share) < 0) { type = k; break; } }
    return {
      seg, pos, type, i: 0,
      jitter: 0.85 + Math.random() * 0.3,
      lane: Math.floor(Math.random() * seg.lanes),
    };
  }

  advance(v, metres) {
    v.pos += metres;
    let hops = 0;
    while (v.pos >= v.seg.length && hops++ < 8) {
      const extra = v.pos - v.seg.length;
      const options = this.successors(v.seg).filter((s) => s.density > 0 || s.kind !== "local");
      if (!options.length) {
        // Dead end or edge of the map: reappear somewhere busy in view.
        const segs = this.visible();
        if (!segs.length) return;
        const seg = segs[Math.floor(Math.random() * segs.length)];
        Object.assign(v, { seg, pos: Math.random() * seg.length, i: 0, lane: Math.floor(Math.random() * seg.lanes) });
        return;
      }
      // Prefer busier roads, as traffic does.
      const weights = options.map((s) => 0.2 + s.density * 1000 * (s.kind === v.seg.kind ? 2 : 1));
      let r = Math.random() * weights.reduce((a, b) => a + b, 0), k = 0;
      while ((r -= weights[k]) > 0 && k < options.length - 1) k++;
      v.seg = options[k];
      v.pos = extra;
      v.i = 0;
      v.lane = Math.min(v.lane, v.seg.lanes - 1);
    }
  }

  // Position and heading at distance `pos` along a segment.
  locate(v) {
    const { coords, cum } = v.seg;
    while (v.i < cum.length - 2 && cum[v.i + 1] < v.pos) v.i++;
    const a = coords[v.i], b = coords[v.i + 1];
    const span = cum[v.i + 1] - cum[v.i] || 1;
    const t = Math.min(Math.max((v.pos - cum[v.i]) / span, 0), 1);
    const lon = a[0] + (b[0] - a[0]) * t, lat = a[1] + (b[1] - a[1]) * t;
    const heading = Math.atan2(-(b[1] - a[1]) * this.ky, (b[0] - a[0]) * this.kx);
    return { lat, lon, heading };
  }

  resize() {
    const size = this.map.getSize(), dpr = window.devicePixelRatio || 1;
    this.canvas.width = size.x * dpr;
    this.canvas.height = size.y * dpr;
    this.canvas.style.width = `${size.x}px`;
    this.canvas.style.height = `${size.y}px`;
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  draw(now) {
    const dt = Math.min((now - (this.last || now)) / 1000, 0.05);
    this.last = now;
    const ctx = this.ctx, size = this.map.getSize();
    ctx.clearRect(0, 0, size.x, size.y);
    const zoom = this.map.getZoom();
    const centerLat = this.map.getCenter().lat;
    const mpp = (EARTH * Math.cos((centerLat * Math.PI) / 180)) / 2 ** (zoom + 8);
    // Drawn larger than life so they read at city zoom levels.
    const grow = 3.2 / mpp;
    const laneShift = 3.3 / mpp;
    const light = isLight();
    ctx.strokeStyle = light ? "rgba(255, 255, 255, .9)" : "rgba(6, 8, 12, .85)";
    ctx.lineWidth = 1.5;
    for (const v of this.vehicles) {
      this.advance(v, v.seg.speed * v.jitter * dt * TIME_SCALE);
      const { lat, lon, heading } = this.locate(v);
      const p = this.map.latLngToContainerPoint([lat, lon]);
      if (p.x < -20 || p.y < -20 || p.x > size.x + 20 || p.y > size.y + 20) continue;
      const t = VEHICLE_TYPES[v.type];
      const len = Math.min(Math.max(t.length * grow, t.length > 5 ? 7 : t.length > 3 ? 4.5 : 3), t.length * 3.2);
      const wid = Math.min(Math.max(t.width * grow, t.width > 2 ? 3.2 : t.width > 1 ? 2.6 : 1.8), t.width * 3);
      const lane = (v.lane - (v.seg.lanes - 1) / 2) * Math.min(laneShift, 3);
      ctx.save();
      ctx.translate(p.x, p.y);
      ctx.rotate(heading);
      ctx.translate(0, lane);
      ctx.fillStyle = light ? t.light : t.color;
      ctx.beginPath();
      if (ctx.roundRect) ctx.roundRect(-len / 2, -wid / 2, len, wid, Math.min(wid / 2, 2));
      else ctx.rect(-len / 2, -wid / 2, len, wid);
      ctx.stroke();
      ctx.fill();
      if (len > 7) { // windscreen hint at close zoom
        ctx.fillStyle = light ? "rgba(255, 255, 255, .6)" : "rgba(10, 14, 22, .55)";
        ctx.fillRect(len / 2 - Math.min(len * 0.3, 4), -wid / 2 + 0.6, Math.min(len * 0.12, 1.6), wid - 1.2);
      }
      ctx.restore();
    }
    this.frame = requestAnimationFrame((t) => this.draw(t));
  }

  setEnabled(on) {
    this.enabled = on;
    this.canvas.hidden = !on;
    cancelAnimationFrame(this.frame);
    this.last = 0;
    if (on) {
      this.seed();
      this.frame = requestAnimationFrame((t) => this.draw(t));
    } else {
      this.vehicles = [];
      this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
    }
  }

  clear() {
    this.segments = [];
    this.byId = new Map();
    this.vehicles = [];
  }

  counts() {
    const out = Object.fromEntries(Object.keys(VEHICLE_TYPES).map((k) => [k, 0]));
    for (const v of this.vehicles) out[v.type]++;
    return out;
  }
}
