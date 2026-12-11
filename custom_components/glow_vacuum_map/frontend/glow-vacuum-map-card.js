/*
 * Glow Vacuum Map Card — live map of a Xiaomi vacuum from the Glow Vacuum Map
 * integration, in 2D (standard) or 3D (turn and zoom), with the rooms, the
 * path, the dock and the robot. Can also show the devices placed in a Glow
 * Floorplan card on the same map (positions found by matching room names).
 *
 * No dependencies; drawn on a <canvas> with an orthographic "dollhouse" camera.
 */

(() => {
const GVM_VERSION = "0.6.1";
const GVM_TAG = "glow-vacuum-map-card";
const GVM_EDITOR_TAG = "glow-vacuum-map-card-editor";

/* ------------------------------------------------------------------ */
/* Room-name matching and calibration (same code as in Glow Floorplan) */
/* ------------------------------------------------------------------ */

const ROOM_ALIASES = {
  kitchen: ["køkken", "kokken", "kjøkken", "kök", "küche", "kueche", "cuisine", "keuken"],
  living: ["living room", "livingroom", "stue", "dagligstue", "opholdsstue", "vardagsrum", "wohnzimmer", "lounge", "salon", "woonkamer"],
  dining: ["dining room", "dining", "spisestue", "spiserum", "matsal", "esszimmer"],
  bedroom: ["bedroom", "master bedroom", "soveværelse", "sovevaerelse", "soverum", "sovrum", "schlafzimmer", "chambre"],
  bathroom: ["bathroom", "bath", "toilet", "wc", "badeværelse", "badevaerelse", "bad", "badrum", "badezimmer", "restroom", "lavatory"],
  hallway: ["hallway", "hall", "corridor", "entrance", "entry", "gang", "entré", "entre", "hal", "korridor", "flur", "diele", "foyer"],
  office: ["office", "study", "kontor", "arbejdsværelse", "büro", "arbeitszimmer"],
  kids: ["kids room", "children room", "children's room", "nursery", "børneværelse", "boerneværelse", "barnrum", "kinderzimmer"],
  guest: ["guest room", "gæsteværelse", "gaesteværelse", "gästrum", "gästezimmer"],
  laundry: ["laundry", "utility", "utility room", "bryggers", "vaskerum", "tvättstuga", "waschküche"],
  conservatory: ["conservatory", "sunroom", "udestue", "orangeri", "vinterhave", "wintergarten"],
};
const _aliasIndex = (() => {
  const m = {};
  for (const [k, list] of Object.entries(ROOM_ALIASES)) for (const n of [k, ...list]) m[n] = k;
  return m;
})();

function canonRoom(name) {
  let n = String(name || "").toLowerCase().trim().replace(/\s+/g, " ");
  if (!n) return "";
  if (_aliasIndex[n]) return _aliasIndex[n];
  // Danish/Norwegian definite forms: "gangen" -> "gang", "køkkenet" -> "køkken"
  for (const suf of ["et", "en", "n"]) {
    if (n.endsWith(suf) && _aliasIndex[n.slice(0, -suf.length)]) return _aliasIndex[n.slice(0, -suf.length)];
  }
  return n;
}

/**
 * Least-squares similarity transform (scale, rotation, translation, optional
 * mirror) taking src points onto dst points. Returns {apply, inverse, err, mirror, scale}.
 */
function fitSimilarity(src, dst, preferMirror = true) {
  const n = src.length;
  if (n < 2) return null;
  const cs = [0, 0], cd = [0, 0];
  for (let i = 0; i < n; i++) { cs[0] += src[i][0] / n; cs[1] += src[i][1] / n; cd[0] += dst[i][0] / n; cd[1] += dst[i][1] / n; }
  const tryFit = (mirror) => {
    let a = 0, b = 0, ss = 0;
    const P = src.map(([x, y]) => [x - cs[0], (mirror ? -1 : 1) * (y - cs[1])]);
    const Q = dst.map(([x, y]) => [x - cd[0], y - cd[1]]);
    for (let i = 0; i < n; i++) {
      a += P[i][0] * Q[i][0] + P[i][1] * Q[i][1];
      b += P[i][0] * Q[i][1] - P[i][1] * Q[i][0];
      ss += P[i][0] ** 2 + P[i][1] ** 2;
    }
    if (ss < 1e-9) return null;
    const th = Math.atan2(b, a);
    const s = Math.hypot(a, b) / ss;
    const c = Math.cos(th) * s, si = Math.sin(th) * s;
    const m = mirror ? -1 : 1;
    // dst = [c -si; si c] * [x-csx, m(y-csy)] + cd
    const apply = ([x, y]) => {
      const px = x - cs[0], py = m * (y - cs[1]);
      return [c * px - si * py + cd[0], si * px + c * py + cd[1]];
    };
    const inverse = ([X, Y]) => {
      const qx = X - cd[0], qy = Y - cd[1];
      const k = 1 / (s * s);
      const px = (c * qx + si * qy) * k, py = (-si * qx + c * qy) * k;
      return [px + cs[0], m * py + cs[1]];
    };
    let err = 0;
    for (let i = 0; i < n; i++) { const q = apply(src[i]); err += Math.hypot(q[0] - dst[i][0], q[1] - dst[i][1]); }
    return { apply, inverse, err: err / n, mirror, scale: s, angle: (th * 180) / Math.PI };
  };
  const A = tryFit(false), B = tryFit(true);
  if (!A) return B;
  if (!B) return A;
  if (n === 2) return preferMirror ? B : A; // two points fit both exactly
  return B.err <= A.err ? B : A;
}

function polyCentroid(pts) {
  let a = 0, cx = 0, cy = 0;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const f = pts[j][0] * pts[i][1] - pts[i][0] * pts[j][1];
    a += f; cx += (pts[j][0] + pts[i][0]) * f; cy += (pts[j][1] + pts[i][1]) * f;
  }
  if (Math.abs(a) < 1e-9) return [pts.reduce((s, p) => s + p[0], 0) / pts.length, pts.reduce((s, p) => s + p[1], 0) / pts.length];
  return [cx / (3 * a), cy / (3 * a)];
}

/**
 * Pairs vacuum rooms ({name, center:[mm]}) with plan rooms ({name, points}) by
 * name and fits mm -> plan. roomMap: {"vacuum name": "plan name"} overrides.
 */
function calibrateRooms(vacRooms, planRooms, roomMap = {}) {
  const plan = {};
  for (const r of planRooms || []) {
    if (!r.name || !r.points || r.points.length < 3) continue;
    const k = canonRoom(r.name);
    (plan[k] = plan[k] || []).push(r);
  }
  const pairs = [];
  const used = new Set();
  for (const v of vacRooms || []) {
    const target = roomMap[v.name] || roomMap[v.id];
    const k = canonRoom(target || v.name);
    const cand = plan[k];
    if (!cand || cand.length !== 1 || used.has(k)) continue;
    used.add(k);
    pairs.push({ vac: v.name, plan: cand[0].name, src: v.center, dst: polyCentroid(cand[0].points) });
  }
  if (pairs.length < 2) return { ok: false, pairs };
  // A robot room can cover two plan rooms (living + dining as one): drop pairs
  // that fit much worse than the rest, as long as three remain.
  let use = pairs;
  let t = fitSimilarity(use.map((p) => p.src), use.map((p) => p.dst));
  while (t && use.length > 3) {
    const res = use.map((p) => { const q = t.apply(p.src); return Math.hypot(q[0] - p.dst[0], q[1] - p.dst[1]); });
    const sorted = [...res].sort((a, b) => a - b);
    const med = sorted[Math.floor(sorted.length / 2)];
    const worst = res.indexOf(sorted[sorted.length - 1]);
    if (sorted[sorted.length - 1] < Math.max(2.5 * med, 1e-6)) break;
    use = use.filter((_, i) => i !== worst);
    t = fitSimilarity(use.map((p) => p.src), use.map((p) => p.dst));
  }
  pairs.forEach((p) => (p.used = use.includes(p)));
  return { ok: !!t, pairs, ...t };
}

if (typeof window !== "undefined") window.__glowVacuumCalib = { canonRoom, fitSimilarity, calibrateRooms, polyCentroid };

/* ------------------------------------------------------------------ */
/* Map decoding                                                         */
/* ------------------------------------------------------------------ */

const C_FLOOR = 1, C_WALL = 2, C_ROOM0 = 3;

function decodeGrid(m) {
  const bin = atob(m.grid_rle);
  const g = new Uint8Array(m.width * m.height);
  let o = 0;
  for (let i = 0; i + 2 < bin.length; i += 3) {
    const v = bin.charCodeAt(i), n = bin.charCodeAt(i + 1) | (bin.charCodeAt(i + 2) << 8);
    g.fill(v, o, o + n);
    o += n;
  }
  return g;
}

/** Merges wall cells into boxes (rows, then equal rows below), split into short pieces for depth sorting. */
function wallBoxes(g, w, h, maxLen = 5) {
  const runs = [];
  for (let y = 0; y < h; y++) {
    let x = 0;
    while (x < w) {
      if (g[y * w + x] !== C_WALL) { x++; continue; }
      let x2 = x;
      while (x2 < w && g[y * w + x2] === C_WALL) x2++;
      runs.push([x, y, x2, y + 1]);
      x = x2;
    }
  }
  // merge vertically identical runs
  const key = (r) => r[0] + ":" + r[2];
  const open = new Map();
  const boxes = [];
  runs.sort((a, b) => a[1] - b[1] || a[0] - b[0]);
  for (const r of runs) {
    const k = key(r);
    const b = open.get(k);
    if (b && b[3] === r[1]) { b[3] = r[3]; continue; }
    if (b) boxes.push(b);
    open.set(k, [...r]);
  }
  for (const b of open.values()) boxes.push(b);
  const out = [];
  for (const [x0, y0, x1, y1] of boxes) {
    const nx = Math.ceil((x1 - x0) / maxLen), ny = Math.ceil((y1 - y0) / maxLen);
    for (let i = 0; i < nx; i++)
      for (let j = 0; j < ny; j++)
        out.push([x0 + ((x1 - x0) * i) / nx, y0 + ((y1 - y0) * j) / ny, x0 + ((x1 - x0) * (i + 1)) / nx, y0 + ((y1 - y0) * (j + 1)) / ny]);
  }
  return out;
}

const THEMES = {
  day: { floor: [238, 241, 247], floorLine: [214, 219, 230], wallTop: "#ffffff", wall: [226, 231, 241], wall2d: "#4a5266",
         text: "#3e465a", halo: "rgba(255,255,255,.85)", path: "rgba(60,90,150,.55)", roomMix: 0.62, shadow: "rgba(30,40,60,.18)" },
  night: { floor: [52, 58, 74], floorLine: [64, 71, 89], wallTop: "#7b849a", wall: [92, 100, 120], wall2d: "#aab3c7",
           text: "#e3e8f2", halo: "rgba(20,24,34,.8)", path: "rgba(170,200,255,.6)", roomMix: 0.25, shadow: "rgba(0,0,0,.35)" },
};

const OBSTACLE_ICONS = [
  ["Kabel", "mdi:cable-data"], ["Forlængerledning", "mdi:power-socket-eu"], ["Sok", "mdi:sock"], ["Sko", "mdi:shoe-sneaker"],
  ["Efterladenskaber", "mdi:emoticon-poop"], ["Tøj", "mdi:tshirt-crew"], ["Badevægt", "mdi:scale-bathroom"], ["Legetøj", "mdi:toy-brick"],
  ["Kæledyr", "mdi:paw"], ["Skål", "mdi:bowl"], ["Skraldespand", "mdi:trash-can"], ["Fejebakke", "mdi:broom"], ["Møbelfod", "mdi:sofa"],
];
/* ---------- Language: Danish texts are the keys, English below ---------- */

let LANG = "da";
function setLang(config, hass) {
  const want = config && config.language && config.language !== "auto" ? config.language : (hass && ((hass.locale && hass.locale.language) || hass.language)) || "da";
  LANG = String(want).toLowerCase().startsWith("da") ? "da" : "en";
}
const EN = {
  "Vælg kortets position-sensor (sensor.*_position) eller støvsugeren som entity": "Choose the map's position sensor (sensor.*_position) or the vacuum as entity",
  "Venter på det første kort fra skyen …": "Waiting for the first map from the cloud …",
  "Kunne ikke hente kortet: {err}": "Could not load the map: {err}",
  "Ingen Glow Floorplan på det dashboard": "No Glow Floorplan on that dashboard",
  "Skift mellem 2D og 3D": "Switch between 2D and 3D", "Nulstil visning": "Reset view",
  "Støvsug": "Vacuum", "Mop": "Mop", "Begge": "Both", "Fravælg": "Clear selection", "Kunne ikke starte: {err}": "Could not start: {err}",
  "Sidst {when}": "Last {when}",
  "Forhindring": "Obstacle", "Kabel": "Cable", "Forlængerledning": "Extension cord", "Sok": "Sock", "Sko": "Shoes", "Efterladenskaber": "Pet waste",
  "Tøj / stof": "Clothes / fabric", "Badevægt": "Scale", "Legetøj": "Toy", "Kæledyr": "Pet", "Skål": "Bowl", "Skraldespand": "Bin", "Fejebakke": "Dustpan", "Møbelfod": "Furniture leg",
  "Hovedbørste": "Main brush", "Sidebørste": "Side brush", "Filter": "Filter", "Moppe": "Mop pad", "Støvpose": "Dust bag", "Sensorer": "Sensors", "Rengøringsmiddel": "Detergent",
  "{n} t": "{n} h",
  "Kort (position-sensor)": "Map (position sensor)", "Titel": "Title", "Standardvisning": "Default view", "Drej kortet": "Turn the map",
  "Automatisk (som Glow-plantegningen)": "Automatic (like the Glow floor plan)", "Væghøjde i 3D (m)": "Wall height in 3D (m)",
  "Glow Floorplan-dashboard (vis enheder på kortet)": "Glow Floorplan dashboard (show devices on the map)", "fx dashboard-forside": "e.g. dashboard-home",
  "Glow-enheder": "Glow devices", "Kun dem der er tændt/kører": "Only those on/running", "Alle": "All", "Ingen": "None",
  "Sprog": "Language", "Automatisk (Home Assistants sprog)": "Automatic (Home Assistant's language)",
  "Live kort over støvsugeren i 2D og 3D": "Live map of your robot vacuum in 2D and 3D",
};
function tx(key, vars) {
  let out = LANG === "da" ? key : EN[key] !== undefined ? EN[key] : key;
  if (vars) out = out.replace(/\{(\w+)\}/g, (m, k) => (vars[k] === undefined ? m : vars[k]));
  return out;
}
const locale = () => (LANG === "da" ? "da-DK" : "en-GB");

const obstacleIcon = (label) => (OBSTACLE_ICONS.find(([k]) => String(label || "").startsWith(k)) || [0, "mdi:alert-circle-outline"])[1];
const fmtNum = (v, d = 1) => Number(v).toLocaleString(locale(), { maximumFractionDigits: d });

const mix = (c, k, base = 255) => c.map((v) => Math.round(v + (base - v) * k));
const rgb = (c, a = 1) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;

/* ------------------------------------------------------------------ */
/* Card                                                                 */
/* ------------------------------------------------------------------ */

const CSS = `
  :host { display: block; }
  ha-card { overflow: hidden; }
  .toolbar { display: flex; align-items: center; gap: 8px; padding: 10px 10px 4px; }
  .toolbar .info { font: 600 13px/1.2 Helvetica, Arial, sans-serif; color: var(--primary-text-color); opacity: .8; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .toolbar .info .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; background: #9aa3b5; vertical-align: 1px; }
  .toolbar .info .dot.on { background: #34c759; box-shadow: 0 0 6px #34c759; }
  .spacer { flex: 1; }
  .btn, .viewbtn { border: 1px solid var(--divider-color, rgba(127,127,127,.35)); border-radius: 999px; cursor: pointer;
    font: 600 12px/1 Helvetica, Arial, sans-serif; background: var(--secondary-background-color, rgba(127,127,127,.12)); color: var(--primary-text-color, #2e3442); }
  .btn { padding: 7px 10px; }
  .viewbtn { display: inline-flex; gap: 2px; padding: 3px; }
  .viewbtn span { padding: 5px 9px; border-radius: 999px; }
  .viewbtn span.on { background: var(--primary-text-color, #2e3442); color: var(--card-background-color, var(--ha-card-background, #fff)); }
  .wrap { position: relative; width: 100%; touch-action: none; cursor: grab; user-select: none; -webkit-user-select: none; }
  .wrap.dragging { cursor: grabbing; }
  canvas { display: block; width: 100%; height: 100%; }
  .layer { position: absolute; inset: 0; pointer-events: none; overflow: hidden; }
  .dev { position: absolute; transform: translate(-50%, -50%); pointer-events: auto; cursor: pointer; line-height: 0; }
  .dev ha-icon { --mdc-icon-size: 22px; filter: drop-shadow(0 1px 3px rgba(0,0,0,.7)); }
  .obs { position: absolute; transform: translate(-50%, -50%); pointer-events: auto; cursor: pointer; line-height: 0;
    background: rgba(255,149,0,.95); border-radius: 50%; padding: 3px; box-shadow: 0 1px 4px rgba(0,0,0,.45); }
  .obs ha-icon { --mdc-icon-size: 14px; color: #fff; }
  .tip { position: absolute; transform: translate(-50%, calc(-100% - 14px)); pointer-events: none; white-space: nowrap;
    background: rgba(20,24,34,.88); color: #fff; font: 600 12px/1 Helvetica, Arial, sans-serif; padding: 6px 9px; border-radius: 8px; }
  .selbar { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 8px 10px; border-top: 1px solid var(--divider-color, rgba(127,127,127,.25)); }
  .selbar .lbl { font: 600 13px/1.2 Helvetica, Arial, sans-serif; color: var(--primary-text-color); margin-right: auto; }
  .selbar .btn.go { background: var(--primary-color, #2f7bff); color: var(--text-primary-color, #fff); border-color: transparent; }
  .cons { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 6px 14px; padding: 8px 12px 12px; }
  .cons .c { font: 12px/1.2 Helvetica, Arial, sans-serif; color: var(--secondary-text-color); cursor: pointer; }
  .cons .c b { font-weight: 600; color: var(--primary-text-color); }
  .cons .c .pc { float: right; }
  .cons .bar { height: 5px; border-radius: 3px; background: var(--divider-color, rgba(127,127,127,.25)); margin-top: 4px; overflow: hidden; }
  .cons .bar i { display: block; height: 100%; border-radius: 3px; background: #34c759; }
  .cons .bar i.mid { background: #ff9f0a; }
  .cons .bar i.low { background: #ff3b30; }
  .msg { padding: 24px 16px; color: var(--secondary-text-color); font: 14px/1.4 Helvetica, Arial, sans-serif; }
  .msg.err { color: var(--error-color, #db4437); }
`;

class GlowVacuumMapCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._cam = null; // {yaw, pitch, zoom, panX, panY}
    this._pose = null; // animated robot pose
    this._raf = 0;
    this._t0 = performance.now();
  }

  static getStubConfig(hass) {
    const s = Object.values(hass.states).find((e) => e.entity_id.startsWith("sensor.") && e.attributes && e.attributes.rooms && "map_version" in e.attributes);
    return { entity: s ? s.entity_id : "" };
  }

  static getConfigElement() {
    return document.createElement(GVM_EDITOR_TAG);
  }

  setConfig(config) {
    setLang(config, this._hass);
    if (!config || !config.entity) throw new Error(tx("Vælg kortets position-sensor (sensor.*_position) eller støvsugeren som entity"));
    const old = this._config;
    this._config = {
      view: "2d", view_toggle: true, wall_height: 0.8, show_path: true, show_names: true, show_zones: true,
      theme: "auto", glow_devices: "active", room_select: true, show_cleaned: true, show_obstacles: true,
      show_consumables: true, ...config,
    };
    if (!old || old.entity !== config.entity) {
      this._data = null;
      this._version = null;
    }
    this._view = this._view || this._config.view;
    this._cam = null;
    this._glow = undefined;
    this._sel = this._sel || new Set();
    this._build();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    setLang(this._config, hass);
    if (this._builtLang && this._builtLang !== LANG) this._build();
    const pe = this._posEntity();
    const st = pe && hass.states[pe];
    const ver = st && st.attributes.map_version;
    const lc = st && st.attributes.last_clean;
    const runSig = `${st && st.attributes.moving ? 1 : 0}:${lc ? lc.end : ""}`;
    const runChanged = this._runSig !== undefined && runSig !== this._runSig;
    this._runSig = runSig;
    if (first || runChanged || (ver && ver !== this._version) || (!this._data && !this._loading && Date.now() - (this._lastTry || 0) > 15000)) this._load();
    if (st && this._data) this._setPose(st.attributes);
    if (this._config.glow_layout && this._glow === undefined) this._loadGlow();
    this._updateInfo();
    this._layoutDevices();
  }

  getCardSize() { return 6; }
  getGridOptions() { return { columns: 12, min_columns: 4, rows: "auto" }; }

  connectedCallback() {
    if (!this._ro) {
      this._ro = new ResizeObserver(() => this._resize());
    }
    const wrap = this.shadowRoot.querySelector(".wrap");
    if (wrap) this._ro.observe(wrap);
    this._resize();
  }

  disconnectedCallback() {
    if (this._ro) this._ro.disconnect();
    cancelAnimationFrame(this._raf);
    this._raf = 0;
  }

  /* ---------------- data ---------------- */

  _posEntity() {
    if (this._data && this._data.sensor_entity) return this._data.sensor_entity;
    const e = this._config.entity;
    return e && e.startsWith("sensor.") ? e : null;
  }

  async _load() {
    if (!this._hass || this._loading) return;
    this._loading = true;
    this._lastTry = Date.now();
    try {
      const d = await this._hass.callWS({ type: "glow_vacuum_map/map", entity_id: this._config.entity });
      this._error = null;
      if (!d.map) {
        this._msg(tx("Venter på det første kort fra skyen …"));
      } else {
        this._data = d;
        this._version = d.map.version;
        this._prepare();
        this._renderCons();
        const st = this._hass.states[this._posEntity()];
        this._setPose(st ? st.attributes : { x: d.robot && d.robot.x, y: d.robot && d.robot.y, angle: d.robot && d.robot.a }, true);
        this._msg(null);
        this._resize();
      }
    } catch (e) {
      this._error = (e && e.message) || String(e);
      this._msg(tx("Kunne ikke hente kortet: {err}", { err: this._error }), true);
    } finally {
      this._loading = false;
    }
  }

  async _loadGlow() {
    this._glow = null;
    const cfg = this._config.glow_layout;
    const url = typeof cfg === "string" ? cfg : cfg && cfg.dashboard;
    try {
      const lv = await this._hass.callWS({ type: "lovelace/config", url_path: url === "default" ? null : url });
      const find = (n) => {
        if (!n || typeof n !== "object") return null;
        if (n.type === "custom:glow-floorplan-card" && !n.layout_from) return n;
        for (const v of Object.values(n)) {
          const r = Array.isArray(v) ? v.map(find).find(Boolean) : find(v);
          if (r) return r;
        }
        return null;
      };
      const card = find(lv);
      if (!card) throw new Error(tx("Ingen Glow Floorplan på det dashboard"));
      const floors = card.floors || [{ name: "", rooms: card.rooms, devices: card.devices }];
      this._glow = { floors };
      this._calibrateGlow();
      if (!this._camTouched) this._cam = null;
      this._resize();
    } catch (e) {
      this._glow = { error: (e && e.message) || String(e), floors: [] };
    }
  }

  _calibrateGlow() {
    if (!this._glow || !this._data) return;
    const want = this._config.glow_floor;
    let best = null;
    for (const f of this._glow.floors) {
      if (want && f.name !== want) continue;
      const c = calibrateRooms(this._data.map.rooms, f.rooms || [], this._config.room_map || {});
      if (c.ok && (!best || c.pairs.length > best.cal.pairs.length)) best = { floor: f, cal: c };
    }
    this._glow.match = best;
  }

  _prepare() {
    const m = this._data.map;
    this._grid = decodeGrid(m);
    // grid rows run upwards (row 0 = lowest y); the drawing has y pointing down
    this._boxes = wallBoxes(this._grid, m.width, m.height).map(([x0, y0, x1, y1]) => [x0, m.height - y1, x1, m.height - y0]);
    this._floorCanvas = {}; // per theme+mode
    this._selTex = null;
    this._calibrateGlow();
  }

  /** mm -> map cells (x right, y down) */
  _cell(x, y) {
    const m = this._data.map;
    return [(x - m.origin[0]) / m.resolution, m.height - (y - m.origin[1]) / m.resolution];
  }

  _setPose(a, jump = false) {
    if (a == null || a.x == null || a.y == null) return;
    const target = { x: Number(a.x), y: Number(a.y), a: Number(a.angle ?? a.a ?? 0) };
    const now = performance.now();
    if (!this._pose || jump) {
      this._pose = { from: target, to: target, t0: now };
    } else if (target.x !== this._pose.to.x || target.y !== this._pose.to.y || target.a !== this._pose.to.a) {
      this._pose = { from: this._curPose(now), to: target, t0: now };
    }
    this._kick();
  }

  _curPose(now = performance.now()) {
    const p = this._pose;
    if (!p) return null;
    const k = Math.min(1, (now - p.t0) / 1800);
    const e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
    let da = ((p.to.a - p.from.a + 540) % 360) - 180;
    return { x: p.from.x + (p.to.x - p.from.x) * e, y: p.from.y + (p.to.y - p.from.y) * e, a: p.from.a + da * e, moving: k < 1 };
  }

  _moving() {
    const st = this._hass && this._hass.states[this._posEntity()];
    return !!(st && st.attributes.moving);
  }

  /* ---------------- DOM ---------------- */

  _build() {
    const c = this._config;
    setLang(c, this._hass);
    this._builtLang = LANG;
    const toggle = c.view_toggle === false ? "" : `<button class="viewbtn" title="${tx("Skift mellem 2D og 3D")}"><span data-v="2d">2D</span><span data-v="3d">3D</span></button>`;
    this.shadowRoot.innerHTML = `<style>${CSS}</style>
      <ha-card>
        ${c.title ? `<h1 class="card-header">${this._esc(c.title)}</h1>` : ""}
        <div class="toolbar"><div class="info"></div><div class="spacer"></div><button class="btn reset" title="${tx("Nulstil visning")}" hidden>⟲</button>${toggle}</div>
        <div class="msg" hidden></div>
        <div class="wrap"><canvas></canvas><div class="layer"></div><div class="tip" hidden></div></div>
        <div class="selbar" hidden></div>
        <div class="cons" hidden></div>
      </ha-card>`;
    const root = this.shadowRoot;
    this._canvas = root.querySelector("canvas");
    this._wrap = root.querySelector(".wrap");
    this._layer = root.querySelector(".layer");
    const vb = root.querySelector(".viewbtn");
    if (vb) vb.addEventListener("click", () => { this._view = this._view === "3d" ? "2d" : "3d"; this._cam = null; this._syncButtons(); this._resize(); });
    root.querySelector(".reset").addEventListener("click", () => { this._cam = null; this._syncButtons(); this._render(); });
    this._tipEl = root.querySelector(".tip");
    this._selbar = root.querySelector(".selbar");
    this._consEl = root.querySelector(".cons");
    this._bindGestures();
    this._syncButtons();
    this._renderSelbar();
    this._renderCons();
    if (this._ro) this._ro.observe(this._wrap);
    if (this._data) this._resize();
  }

  _syncButtons() {
    this.shadowRoot.querySelectorAll(".viewbtn span").forEach((s) => s.classList.toggle("on", s.dataset.v === this._view));
    const r = this.shadowRoot.querySelector(".reset");
    if (r) r.hidden = !this._camTouched;
  }

  _esc(s) {
    return String(s).replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[ch]);
  }

  _msg(text, err = false) {
    const el = this.shadowRoot.querySelector(".msg");
    if (!el) return;
    el.hidden = !text;
    el.classList.toggle("err", err);
    el.textContent = text || "";
    this._wrap.style.display = text && !this._data ? "none" : "";
  }

  _updateInfo() {
    const el = this.shadowRoot.querySelector(".info");
    if (!el || !this._hass) return;
    const st = this._hass.states[this._posEntity()];
    const vac = this._data && this._data.vacuum_entity && this._hass.states[this._data.vacuum_entity];
    const room = st ? st.state : "";
    const moving = st && st.attributes.moving;
    const vs = vac ? (this._hass.formatEntityState ? this._hass.formatEntityState(vac) : vac.state) : "";
    const parts = [vs, room && room !== "unknown" ? room : ""];
    const d = this._data;
    if (moving && d && d.area_m2) parts.push(`${fmtNum(d.area_m2)} m²`);
    const lr = (st && st.attributes.last_clean) || (d && d.last_run);
    if (!moving && lr && lr.end) {
      const t = new Date(lr.end * 1000);
      const today = new Date().toDateString() === t.toDateString();
      const when = today ? t.toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" })
        : t.toLocaleDateString(locale(), { day: "numeric", month: "short" }) + " " + t.toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit" });
      parts.push(`${tx("Sidst {when}", { when })}${lr.area_m2 ? ` · ${fmtNum(lr.area_m2)} m²` : ""}${lr.minutes != null ? ` · ${lr.minutes} min` : ""}`);
    }
    el.innerHTML = `<span class="dot${moving ? " on" : ""}"></span>${this._esc(parts.filter(Boolean).join(" · "))}`;
  }

  /* ---------------- camera & gestures ---------------- */

  /** Rotation: a number, or "auto" (default with glow_layout) = turn the map the way the Glow plan faces. */
  _rotation() {
    const r = this._config.rotate;
    if (r !== undefined && r !== "auto") return Number(r) || 0;
    const g = this._glow && this._glow.match;
    if (g && g.cal && g.cal.mirror) return g.cal.angle; // robot maps have y up; mirrored fit = a pure turn on screen
    return 0;
  }

  _defaultCam() {
    const rot = this._rotation();
    return this._view === "3d"
      ? { yaw: rot - 22, pitch: 52, zoom: 1, panX: 0, panY: 0 }
      : { yaw: rot, pitch: 90, zoom: 1, panX: 0, panY: 0 };
  }

  _bindGestures() {
    const el = this._wrap;
    const pts = new Map();
    let start = null;
    const camNow = () => (this._cam = this._cam || this._defaultCam());
    el.addEventListener("pointerdown", (e) => {
      if (e.target.closest && e.target.closest(".dev, .obs")) return;
      el.setPointerCapture(e.pointerId);
      pts.set(e.pointerId, [e.clientX, e.clientY]);
      const c = camNow();
      start = { cam: { ...c }, pts: new Map(pts), moved: false };
      el.classList.add("dragging");
    });
    el.addEventListener("pointermove", (e) => {
      if (!pts.has(e.pointerId) || !start) return;
      pts.set(e.pointerId, [e.clientX, e.clientY]);
      const c = camNow();
      const arr = [...pts.values()];
      const sarr = [...start.pts.values()];
      if (arr.length >= 2 && sarr.length >= 2) {
        const d0 = Math.hypot(sarr[0][0] - sarr[1][0], sarr[0][1] - sarr[1][1]) || 1;
        const d1 = Math.hypot(arr[0][0] - arr[1][0], arr[0][1] - arr[1][1]);
        c.zoom = Math.max(0.6, Math.min(6, start.cam.zoom * (d1 / d0)));
        const mx0 = (sarr[0][0] + sarr[1][0]) / 2, my0 = (sarr[0][1] + sarr[1][1]) / 2;
        const mx1 = (arr[0][0] + arr[1][0]) / 2, my1 = (arr[0][1] + arr[1][1]) / 2;
        c.panX = start.cam.panX + (mx1 - mx0);
        c.panY = start.cam.panY + (my1 - my0);
      } else {
        const p0 = sarr[0], p1 = arr[0];
        const dx = p1[0] - p0[0], dy = p1[1] - p0[1];
        if (Math.abs(dx) + Math.abs(dy) > 4) start.moved = true;
        if (this._view === "3d" && !e.shiftKey) {
          c.yaw = start.cam.yaw + dx * 0.35;
          c.pitch = Math.max(18, Math.min(90, start.cam.pitch + dy * 0.3));
        } else {
          c.panX = start.cam.panX + dx;
          c.panY = start.cam.panY + dy;
        }
      }
      this._camTouched = true;
      this._kick();
    });
    const end = (e) => {
      if (!pts.has(e.pointerId)) return;
      pts.delete(e.pointerId);
      if (start && !start.moved && pts.size === 0 && e.type === "pointerup") this._tap(e);
      start = pts.size ? { cam: { ...camNow() }, pts: new Map(pts), moved: true } : null;
      if (!pts.size) el.classList.remove("dragging");
      this._syncButtons();
    };
    el.addEventListener("pointerup", end);
    el.addEventListener("pointercancel", end);
    el.addEventListener("wheel", (e) => {
      e.preventDefault();
      const c = camNow();
      const r = el.getBoundingClientRect();
      const z0 = c.zoom;
      c.zoom = Math.max(0.6, Math.min(6, c.zoom * Math.exp(-e.deltaY * 0.0015)));
      // zoom around the pointer
      const mx = e.clientX - r.left - r.width / 2, my = e.clientY - r.top - r.height / 2;
      c.panX = mx - (mx - c.panX) * (c.zoom / z0);
      c.panY = my - (my - c.panY) * (c.zoom / z0);
      this._camTouched = true;
      this._syncButtons();
      this._kick();
    }, { passive: false });
    el.addEventListener("dblclick", () => { this._cam = null; this._camTouched = false; this._syncButtons(); this._render(); });
  }

  _tap(e) {
    if (!this._data || !this._proj) return;
    const r = this._wrap.getBoundingClientRect();
    const x = e.clientX - r.left, y = e.clientY - r.top;
    const p = this._curPose();
    if (p) {
      const [cx, cy] = this._cell(p.x, p.y);
      const [sx, sy] = this._proj(cx, cy, 2);
      if (Math.hypot(sx - x, sy - y) < 28) {
        const id = this._data.vacuum_entity || this._config.entity;
        this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId: id }, bubbles: true, composed: true }));
        return;
      }
    }
    this._hideTip();
    const room = this._roomAt(x, y);
    if (room && this._canClean()) {
      if (this._sel.has(room.id)) this._sel.delete(room.id); else this._sel.add(room.id);
      this._renderSelbar();
      this._render();
    }
  }

  /** The robot room under a screen point (CSS px), via the floor plane's inverse transform. */
  _roomAt(x, y) {
    const M = this._planeM, m = this._data && this._data.map;
    if (!M || !m) return null;
    const [a, b, c, d, e, f] = M;
    const det = a * d - b * c;
    if (!det) return null;
    const px = x - e, py = y - f;
    const cx = (d * px - c * py) / det, cy = (-b * px + a * py) / det;
    const gx = Math.floor(cx), gy = m.height - 1 - Math.floor(cy);
    if (gx < 0 || gy < 0 || gx >= m.width || gy >= m.height) return null;
    // a tap on a wall or a doorway still counts: look at the nearest room cell within ~2 cells
    for (let r = 0; r <= 2; r++)
      for (let dy = -r; dy <= r; dy++)
        for (let dx = -r; dx <= r; dx++) {
          const X = gx + dx, Y = gy + dy;
          if (X < 0 || Y < 0 || X >= m.width || Y >= m.height) continue;
          const v = this._grid[Y * m.width + X];
          const room = v >= C_ROOM0 && m.rooms.find((q) => q.class === v);
          if (room) return room;
        }
    return null;
  }

  _canClean() {
    return this._config.room_select !== false && !!(this._hass && this._hass.services && this._hass.services.glow_vacuum_map
      && this._hass.services.glow_vacuum_map.clean_rooms);
  }

  _renderSelbar() {
    const bar = this._selbar;
    if (!bar) return;
    // in the order they were picked (that is the cleaning order)
    const rooms = this._data ? [...this._sel].map((id) => this._data.map.rooms.find((r) => r.id === id)).filter(Boolean) : [];
    if (!rooms.length) { bar.hidden = true; bar.innerHTML = ""; return; }
    bar.hidden = false;
    const names = rooms.map((r) => r.name).join(", ");
    bar.innerHTML = `<span class="lbl">${this._esc(names)}</span>
      <button class="btn go" data-m="vacuum">${tx("Støvsug")}</button><button class="btn go" data-m="mop">${tx("Mop")}</button>
      <button class="btn go" data-m="both">${tx("Begge")}</button><button class="btn" data-m="x" title="${tx("Fravælg")}">✕</button>`;
    bar.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => this._startClean(b.dataset.m)));
  }

  async _startClean(mode) {
    if (mode === "x") { this._sel.clear(); this._renderSelbar(); this._render(); return; }
    const rooms = [...this._sel].filter((id) => this._data.map.rooms.some((r) => r.id === id));
    if (!rooms.length) return;
    const bar = this._selbar;
    bar.querySelectorAll("button").forEach((b) => (b.disabled = true));
    try {
      await this._hass.callService("glow_vacuum_map", "clean_rooms", { entity_id: this._posEntity() || this._config.entity, rooms, mode });
      this._sel.clear();
      this._renderSelbar();
      this._render();
    } catch (e) {
      bar.querySelectorAll("button").forEach((b) => (b.disabled = false));
      const lbl = bar.querySelector(".lbl");
      if (lbl) lbl.textContent = tx("Kunne ikke starte: {err}", { err: (e && e.message) || e });
    }
  }

  _renderCons() {
    const el = this._consEl;
    if (!el) return;
    const c = this._data && this._data.consumables;
    const rows = c && this._config.show_consumables !== false ? Object.values(c).filter((p) => p.percent != null) : [];
    if (!rows.length) { el.hidden = true; el.innerHTML = ""; return; }
    el.hidden = false;
    el.innerHTML = rows.map((p) => {
      const pc = Math.max(0, Math.min(100, Math.round(p.percent)));
      const cls = pc <= 10 ? "low" : pc <= 30 ? "mid" : "";
      const left = p.hours != null ? ` · ${tx("{n} t", { n: fmtNum(p.hours, 0) })}` : "";
      const ent = (p.entities && p.entities[0]) || "";
      return `<div class="c" data-e="${this._esc(ent)}"><b>${this._esc(tx(p.name))}</b><span class="pc">${pc} %${left}</span><div class="bar"><i class="${cls}" style="width:${pc}%"></i></div></div>`;
    }).join("");
    el.querySelectorAll(".c").forEach((d) => d.addEventListener("click", () => {
      if (d.dataset.e) this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId: d.dataset.e }, bubbles: true, composed: true }));
    }));
  }

  _showTip(text, x, y) {
    const t = this._tipEl;
    if (!t) return;
    t.textContent = text;
    t.style.left = `${x}px`; t.style.top = `${y}px`;
    t.hidden = false;
    clearTimeout(this._tipTimer);
    this._tipTimer = setTimeout(() => this._hideTip(), 3500);
  }

  _hideTip() { if (this._tipEl) this._tipEl.hidden = true; }

  _resize() {
    if (!this._canvas || !this._data) return;
    const w = this._wrap.clientWidth || 400;
    const m = this._data.map;
    const rad = (this._rotation() * Math.PI) / 180;
    const rw = Math.abs(m.width * Math.cos(rad)) + Math.abs(m.height * Math.sin(rad));
    const rh = Math.abs(m.width * Math.sin(rad)) + Math.abs(m.height * Math.cos(rad));
    const ar = this._config.aspect_ratio ? Number(this._config.aspect_ratio) : Math.max(0.55, Math.min(1.5, rh / rw));
    const h = this._config.height ? Number(this._config.height) : Math.round(w * (this._view === "3d" ? Math.max(0.62, ar * 0.85) : ar));
    this._wrap.style.height = `${h}px`;
    const dpr = Math.min(2.5, window.devicePixelRatio || 1);
    this._canvas.width = Math.round(w * dpr);
    this._canvas.height = Math.round(h * dpr);
    this._size = [w, h, dpr];
    this._render();
  }

  _kick() {
    if (this._raf) return;
    this._raf = requestAnimationFrame(() => {
      this._raf = 0;
      this._render();
      const p = this._curPose();
      if ((p && p.moving) || this._moving()) this._kick();
    });
  }

  /* ---------------- rendering ---------------- */

  _theme() {
    const t = this._config.theme;
    if (t === "day" || t === "night") return t;
    if (this._hass && this._hass.themes && this._hass.themes.darkMode) return "night";
    return "day";
  }

  /** Floor texture: one canvas pixel block per cell (rooms tinted, walls only in 2D). */
  _floorTexture(theme, withWalls) {
    const key = theme + (withWalls ? "w" : "");
    if (this._floorCanvas[key]) return this._floorCanvas[key];
    const m = this._data.map, g = this._grid, T = THEMES[theme];
    const k = 4;
    const cv = document.createElement("canvas");
    cv.width = m.width * k;
    cv.height = m.height * k;
    const ctx = cv.getContext("2d");
    const img = ctx.createImageData(m.width, m.height);
    const lut = new Array(256).fill(null);
    lut[C_FLOOR] = [...T.floor, 255];
    lut[C_WALL] = withWalls ? [...(theme === "day" ? [74, 82, 102] : [170, 179, 199]), 255] : [...T.floor.map((v) => v * 0.86), 255];
    for (const r of m.rooms) lut[r.class] = [...(theme === "day" ? mix(r.color, T.roomMix) : mix(r.color, T.roomMix, 40)), 255];
    for (let y = 0; y < m.height; y++) {
      for (let x = 0; x < m.width; x++) {
        const v = g[y * m.width + x];
        const c = lut[v];
        if (!c) continue;
        // grid row 0 is the lowest y -> bottom of the image
        const o = ((m.height - 1 - y) * m.width + x) * 4;
        img.data[o] = c[0]; img.data[o + 1] = c[1]; img.data[o + 2] = c[2]; img.data[o + 3] = c[3];
      }
    }
    const tmp = document.createElement("canvas");
    tmp.width = m.width; tmp.height = m.height;
    tmp.getContext("2d").putImageData(img, 0, 0);
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(tmp, 0, 0, cv.width, cv.height);
    this._floorCanvas[key] = cv;
    return cv;
  }

  _render() {
    if (!this._data || !this._size) return;
    const [W, H, dpr] = this._size;
    const ctx = this._canvas.getContext("2d");
    const theme = this._theme();
    const T = THEMES[theme];
    const m = this._data.map;
    const is3d = this._view === "3d";
    const cam = this._cam || this._defaultCam();
    const wallH = is3d ? (Number(this._config.wall_height) * 1000) / m.resolution : 0;
    const yaw = (cam.yaw * Math.PI) / 180, pitch = (cam.pitch * Math.PI) / 180;
    const cy = Math.cos(yaw), sy = Math.sin(yaw), sp = Math.sin(pitch), cp = Math.cos(pitch);
    const cx0 = m.width / 2, cy0 = m.height / 2;
    // unscaled projection around the map centre
    const P0 = (x, y, z) => {
      const X = x - cx0, Y = y - cy0;
      const xr = X * cy - Y * sy, yr = X * sy + Y * cy;
      return [xr, yr * sp - z * cp];
    };
    // fit
    let minX = 1e9, minY = 1e9, maxX = -1e9, maxY = -1e9;
    for (const [x, y] of [[0, 0], [m.width, 0], [0, m.height], [m.width, m.height]])
      for (const z of [0, wallH]) {
        const p = P0(x, y, z);
        minX = Math.min(minX, p[0]); maxX = Math.max(maxX, p[0]); minY = Math.min(minY, p[1]); maxY = Math.max(maxY, p[1]);
      }
    const pad = 12;
    const s0 = Math.min((W - pad * 2) / (maxX - minX), (H - pad * 2) / (maxY - minY));
    const s = s0 * cam.zoom;
    const ox = W / 2 - ((minX + maxX) / 2) * s + cam.panX;
    const oy = H / 2 - ((minY + maxY) / 2) * s + cam.panY;
    const proj = (x, y, z = 0) => { const p = P0(x, y, z); return [p[0] * s + ox, p[1] * s + oy]; };
    this._proj = proj;
    const depth = (x, y, z = 0) => (x - cx0) * sy + (y - cy0) * cy + z * 0.001;
    // plane transform (cell coords at height z -> screen), in CSS px
    {
      const a = cy * s, b = sy * sp * s, c = -sy * s, d = cy * sp * s;
      this._planeM = [a, b, c, d, ox - (cx0 * a + cy0 * c), oy - (cx0 * b + cy0 * d)];
    }
    const plane = (z = 0) => {
      const a = cy * s, b = sy * sp * s, c = -sy * s, d = cy * sp * s;
      const e = ox - (cx0 * a + cy0 * c), f = oy - (cx0 * b + cy0 * d) - z * cp * s;
      ctx.setTransform(a * dpr, b * dpr, c * dpr, d * dpr, e * dpr, f * dpr);
    };

    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, this._canvas.width, this._canvas.height);

    // floor
    const tex = this._floorTexture(theme, !is3d);
    plane(0);
    ctx.imageSmoothingEnabled = false;
    if (is3d) { // soft drop shadow under the house
      ctx.save();
      ctx.shadowColor = T.shadow; ctx.shadowBlur = 18 * dpr; ctx.shadowOffsetY = 6 * dpr;
      ctx.drawImage(tex, 0, 0, m.width, m.height);
      ctx.restore();
    } else ctx.drawImage(tex, 0, 0, m.width, m.height);
    if (this._sel && this._sel.size) {
      ctx.globalAlpha = 0.55;
      ctx.drawImage(this._selTexture(), 0, 0, m.width, m.height);
      ctx.globalAlpha = 1;
    }

    // zones & path on the floor
    const mm = (x, y) => this._cell(x, y);
    if (this._config.show_zones !== false) {
      const zones = [...(m.no_go || []).map((p) => [p, "rgba(255,59,48,.22)", "rgba(255,59,48,.8)"]), ...(m.no_mop || []).map((p) => [p, "rgba(80,140,255,.2)", "rgba(80,140,255,.8)"])];
      for (const [p, fill, line] of zones) {
        ctx.beginPath();
        for (let i = 0; i < 8; i += 2) { const q = mm(p[i], p[i + 1]); i ? ctx.lineTo(q[0], q[1]) : ctx.moveTo(q[0], q[1]); }
        ctx.closePath(); ctx.fillStyle = fill; ctx.fill(); ctx.lineWidth = 0.35; ctx.strokeStyle = line; ctx.stroke();
      }
      for (const w of m.walls || []) {
        const a = mm(w[0], w[1]), b = mm(w[2], w[3]);
        ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.lineWidth = 0.8; ctx.strokeStyle = "rgba(255,59,48,.9)"; ctx.stroke();
      }
    }
    const st = this._hass && this._hass.states[this._posEntity()];
    const live = !!(st && st.attributes.moving) || !!this._data.active;
    let path = m.path || [];
    const lrp = this._data.last_run && this._data.last_run.path;
    if (!live && Array.isArray(lrp) && lrp.length > 1) path = lrp;
    if (st && st.attributes.moving && Array.isArray(st.attributes.path_tail) && st.attributes.path_tail.length) path = path.concat(st.attributes.path_tail);
    if (this._config.show_cleaned !== false && path.length > 1) {
      // the strip the robot has cleaned: ~30 cm wide along its path
      ctx.beginPath();
      path.forEach((p, i) => { const q = mm(p[0], p[1]); i ? ctx.lineTo(q[0], q[1]) : ctx.moveTo(q[0], q[1]); });
      ctx.lineJoin = "round"; ctx.lineCap = "round";
      ctx.lineWidth = Number(this._config.cleaned_width ?? 300) / m.resolution;
      ctx.strokeStyle = theme === "day" ? (live ? "rgba(52,199,89,.22)" : "rgba(80,120,200,.16)") : (live ? "rgba(52,199,89,.28)" : "rgba(150,180,255,.16)");
      ctx.stroke();
    }
    if (this._config.show_path !== false && path.length > 1) {
      ctx.beginPath();
      path.forEach((p, i) => { const q = mm(p[0], p[1]); i ? ctx.lineTo(q[0], q[1]) : ctx.moveTo(q[0], q[1]); });
      ctx.lineJoin = "round"; ctx.lineCap = "round"; ctx.lineWidth = 0.55; ctx.strokeStyle = T.path; ctx.stroke();
    }

    // 3D items, back to front
    const items = [];
    if (is3d) {
      for (const b of this._boxes) items.push({ d: depth((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, wallH / 2), draw: () => this._box(ctx, proj, b, wallH, T, yaw, dpr) });
    }
    const pose = this._curPose();
    if (m.charger) {
      const [chx, chy] = mm(m.charger.x, m.charger.y);
      items.push({ d: depth(chx, chy, 1), draw: () => this._charger(ctx, plane, chx, chy, is3d, m) });
    }
    if (pose) {
      const [rx, ry] = mm(pose.x, pose.y);
      items.push({ d: depth(rx, ry, 2) + 0.5, draw: () => this._robot(ctx, plane, rx, ry, pose.a, is3d, m, theme) });
    }
    items.sort((a, b) => a.d - b.d);
    for (const it of items) it.draw();

    // labels (screen space)
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (this._config.show_names !== false) {
      ctx.font = `600 ${Math.round(Math.max(10, Math.min(14, s * 4)))}px Helvetica, Arial, sans-serif`;
      ctx.textAlign = "center"; ctx.textBaseline = "middle";
      for (const r of m.rooms) {
        const [lx, ly] = mm(...(r.label || r.center));
        const [sx, sy2] = proj(lx, ly, is3d ? 0.5 : 0);
        ctx.lineWidth = 3; ctx.strokeStyle = T.halo; ctx.strokeText(r.name, sx, sy2);
        ctx.fillStyle = T.text; ctx.fillText(r.name, sx, sy2);
      }
    }
    this._layoutDevices();
  }

  /** Selected rooms as a highlight texture (same layout as the floor texture). */
  _selTexture() {
    const key = [...this._sel].sort().join(",");
    if (this._selTex && this._selTex.key === key) return this._selTex.cv;
    const m = this._data.map, g = this._grid;
    const cls = new Set(m.rooms.filter((r) => this._sel.has(r.id)).map((r) => r.class));
    const cv = document.createElement("canvas");
    cv.width = m.width; cv.height = m.height;
    const ctx = cv.getContext("2d");
    const img = ctx.createImageData(m.width, m.height);
    for (let y = 0; y < m.height; y++)
      for (let x = 0; x < m.width; x++) {
        if (!cls.has(g[y * m.width + x])) continue;
        const o = ((m.height - 1 - y) * m.width + x) * 4;
        img.data[o] = 47; img.data[o + 1] = 123; img.data[o + 2] = 255; img.data[o + 3] = 255;
      }
    ctx.putImageData(img, 0, 0);
    this._selTex = { key, cv };
    return cv;
  }

  _box(ctx, proj, [x0, y0, x1, y1], h, T, yaw, dpr) {
    const corners = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
    const B = corners.map(([x, y]) => proj(x, y, 0));
    const U = corners.map(([x, y]) => proj(x, y, h));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    // side faces: draw those facing the camera (outward normal has a positive screen-down component)
    const normals = [[0, -1], [1, 0], [0, 1], [-1, 0]];
    const cy = Math.cos(yaw), sy = Math.sin(yaw);
    const light = [-0.5, 0.85];
    for (let i = 0; i < 4; i++) {
      const [nx, ny] = normals[i];
      const facing = nx * sy + ny * cy; // depth component of the normal
      if (facing <= 0) continue;
      const j = (i + 1) % 4;
      const lum = 0.78 + 0.22 * Math.max(-1, Math.min(1, (nx * cy - ny * sy) * light[0] + facing * light[1]));
      ctx.beginPath();
      ctx.moveTo(B[i][0], B[i][1]); ctx.lineTo(B[j][0], B[j][1]); ctx.lineTo(U[j][0], U[j][1]); ctx.lineTo(U[i][0], U[i][1]); ctx.closePath();
      ctx.fillStyle = rgb(T.wall.map((v) => Math.round(v * lum)));
      ctx.fill();
      ctx.strokeStyle = ctx.fillStyle; ctx.lineWidth = 0.6; ctx.stroke();
    }
    ctx.beginPath();
    U.forEach((p, i) => (i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])));
    ctx.closePath();
    ctx.fillStyle = T.wallTop; ctx.fill();
    ctx.strokeStyle = T.wallTop; ctx.lineWidth = 0.6; ctx.stroke();
  }

  _robot(ctx, plane, x, y, a, is3d, m, theme) {
    // a 35 cm robot, drawn larger so it is easy to spot (robot_scale, default 1.6)
    const r = (175 / m.resolution) * Number(this._config.robot_scale ?? 1.6);
    const h = is3d ? (95 / m.resolution) * Number(this._config.robot_scale ?? 1.6) : 0;
    const t = (performance.now() - this._t0) / 1000;
    const moving = this._moving();
    if (moving) { // pulse ring on the floor
      plane(0);
      const k = (t % 1.8) / 1.8;
      ctx.beginPath(); ctx.arc(x, y, r * (1.2 + k * 1.6), 0, Math.PI * 2);
      ctx.lineWidth = 0.45; ctx.strokeStyle = `rgba(52,199,89,${0.85 * (1 - k)})`; ctx.stroke();
    }
    if (is3d) {
      plane(0); // shadow
      ctx.beginPath(); ctx.arc(x + 0.4, y + 0.4, r * 1.05, 0, Math.PI * 2); ctx.fillStyle = "rgba(0,0,0,.22)"; ctx.fill();
      const steps = 6;
      for (let i = 0; i <= steps; i++) {
        plane((h * i) / steps);
        ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2);
        ctx.fillStyle = i === steps ? "#f7f9fc" : theme === "day" ? "#c7cedb" : "#8a93a8";
        ctx.fill();
      }
    }
    plane(h);
    if (!is3d) { ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fillStyle = "#f7f9fc"; ctx.fill(); }
    ctx.lineWidth = 0.35; ctx.strokeStyle = moving ? "#34c759" : "#2f7bff"; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.stroke();
    // lidar turret and heading (map angle is counter-clockwise with y up; our y is down)
    const ang = (-a * Math.PI) / 180;
    ctx.beginPath(); ctx.arc(x - Math.cos(ang) * r * 0.25, y - Math.sin(ang) * r * 0.25, r * 0.32, 0, Math.PI * 2); ctx.fillStyle = "#dfe4ee"; ctx.fill();
    ctx.lineWidth = 0.18; ctx.strokeStyle = "#9aa3b5"; ctx.stroke();
    ctx.beginPath(); ctx.moveTo(x + Math.cos(ang) * r * 0.95, y + Math.sin(ang) * r * 0.95);
    ctx.lineTo(x + Math.cos(ang + 2.6) * r * 0.45, y + Math.sin(ang + 2.6) * r * 0.45);
    ctx.lineTo(x + Math.cos(ang - 2.6) * r * 0.45, y + Math.sin(ang - 2.6) * r * 0.45);
    ctx.closePath(); ctx.fillStyle = moving ? "#34c759" : "#2f7bff"; ctx.fill();
  }

  _charger(ctx, plane, x, y, is3d, m) {
    const w = 170 / m.resolution, d = 90 / m.resolution, hh = is3d ? 160 / m.resolution : 0;
    const ang = (-(m.charger.a || 0) * Math.PI) / 180;
    const levels = is3d ? 5 : 1;
    for (let i = 0; i < levels; i++) {
      plane(is3d ? (hh * i) / (levels - 1) : 0);
      ctx.save(); ctx.translate(x, y); ctx.rotate(ang);
      ctx.fillStyle = i === levels - 1 ? "#4a5266" : "#3a4152";
      ctx.beginPath(); ctx.roundRect ? ctx.roundRect(-d, -w / 2, d * 1.2, w, 0.6) : ctx.rect(-d, -w / 2, d * 1.2, w); ctx.fill();
      if (i === levels - 1) { ctx.fillStyle = "#34c759"; ctx.beginPath(); ctx.arc(-d * 0.35, 0, 0.55, 0, Math.PI * 2); ctx.fill(); }
      ctx.restore();
    }
  }

  /* ---------------- Glow devices on the map ---------------- */

  _layoutDevices() {
    if (!this._layer) return;
    const g = this._glow && this._glow.match;
    const html = [];
    const obs = this._data && this._config.show_obstacles !== false ? this._data.map.obstacles || [] : [];
    if (this._proj) for (const o of obs) {
      const [cx, cy] = this._cell(o.x, o.y);
      const [sx, sy] = this._proj(cx, cy, 0);
      const lab = tx(o.label || "Forhindring");
      html.push(`<div class="obs" data-l="${this._esc(lab)}" style="left:${sx.toFixed(1)}px;top:${sy.toFixed(1)}px" title="${this._esc(lab)}"><ha-icon icon="${obstacleIcon(o.label)}"></ha-icon></div>`);
    }
    if (!g || !this._proj || !this._hass || this._config.glow_devices === "none") { this._setLayer(html); return; }
    const mode = this._config.glow_devices;
    const T = g.cal;
    const ACTIVE = ["on", "open", "playing", "cleaning", "mowing", "returning", "heating", "cooling", "unlocked"];
    for (const d of g.floor.devices || []) {
      if (!d.entity || d.type === "label") continue;
      if (d.entity === (this._data && this._data.vacuum_entity)) continue; // the robot itself is drawn
      const s = this._hass.states[d.entity];
      if (!s) continue;
      const on = (d.ring_states || ACTIVE).includes(s.state);
      if (mode !== "all" && !on) continue;
      const [x, y] = T.inverse([d.x, d.y]);
      const [cx, cy] = this._cell(x, y);
      const [sx, sy] = this._proj(cx, cy, 0);
      const icon = d.icon || s.attributes.icon || "mdi:circle-medium";
      let color = on ? "var(--state-active-color, #ffc107)" : "var(--state-icon-color, #44739e)";
      if (on && s.attributes.rgb_color) color = `rgb(${s.attributes.rgb_color.join(",")})`;
      html.push(`<div class="dev" data-e="${this._esc(d.entity)}" style="left:${sx.toFixed(1)}px;top:${sy.toFixed(1)}px" title="${this._esc(s.attributes.friendly_name || d.entity)}"><ha-icon icon="${this._esc(icon)}" style="color:${color}"></ha-icon></div>`);
    }
    this._setLayer(html);
  }

  _setLayer(html) {
    const sig = html.join("");
    if (sig === this._devSig) return;
    this._devSig = sig;
    this._layer.innerHTML = sig;
    this._layer.querySelectorAll(".dev").forEach((el) =>
      el.addEventListener("click", () => this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId: el.dataset.e }, bubbles: true, composed: true }))));
    this._layer.querySelectorAll(".obs").forEach((el) =>
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        this._showTip(el.dataset.l, parseFloat(el.style.left), parseFloat(el.style.top));
      }));
  }
}

/* ------------------------------------------------------------------ */
/* Editor                                                               */
/* ------------------------------------------------------------------ */

class GlowVacuumMapCardEditor extends HTMLElement {
  setConfig(config) { this._config = { ...config }; this._render(); }
  set hass(h) { this._hass = h; if (!this._done) this._render(); }

  _render() {
    if (!this._hass || !this._config) return;
    this._done = true;
    const sensors = Object.values(this._hass.states).filter((e) => e.entity_id.startsWith("sensor.") && e.attributes && "map_version" in e.attributes);
    const c = this._config;
    const opt = (v, l, cur) => `<option value="${v}" ${String(cur) === String(v) ? "selected" : ""}>${l}</option>`;
    setLang(c, this._hass);
    this.innerHTML = `
      <style>.f{display:grid;gap:10px;padding:4px 0}.f label{display:grid;gap:4px;font:13px Helvetica,Arial,sans-serif}.f input,.f select{padding:8px;border-radius:8px;border:1px solid var(--divider-color,#ccc);background:var(--card-background-color);color:var(--primary-text-color)}</style>
      <div class="f">
        <label>${tx("Kort (position-sensor)")}<select data-k="entity">${sensors.map((s) => opt(s.entity_id, s.attributes.friendly_name || s.entity_id, c.entity)).join("")}</select></label>
        <label>${tx("Titel")}<input data-k="title" value="${c.title || ""}"></label>
        <label>${tx("Standardvisning")}<select data-k="view">${opt("2d", "2D", c.view || "2d")}${opt("3d", "3D", c.view)}</select></label>
        <label>${tx("Drej kortet")}<select data-k="rotate">${opt("auto", tx("Automatisk (som Glow-plantegningen)"), c.rotate ?? "auto")}${[0, 90, 180, 270].map((v) => opt(v, v + "°", c.rotate ?? "auto")).join("")}</select></label>
        <label>${tx("Væghøjde i 3D (m)")}<input type="number" step="0.1" min="0.2" max="2.5" data-k="wall_height" value="${c.wall_height ?? 0.8}"></label>
        <label>${tx("Glow Floorplan-dashboard (vis enheder på kortet)")}<input data-k="glow_layout" placeholder="${tx("fx dashboard-forside")}" value="${c.glow_layout || ""}"></label>
        <label>${tx("Glow-enheder")}<select data-k="glow_devices">${opt("active", tx("Kun dem der er tændt/kører"), c.glow_devices || "active")}${opt("all", tx("Alle"), c.glow_devices)}${opt("none", tx("Ingen"), c.glow_devices)}</select></label>
        <label>${tx("Sprog")}<select data-k="language">${opt("", tx("Automatisk (Home Assistants sprog)"), c.language || "")}${opt("da", "Dansk", c.language)}${opt("en", "English", c.language)}</select></label>
      </div>`;
    this.querySelectorAll("[data-k]").forEach((el) =>
      el.addEventListener("change", () => {
        const k = el.dataset.k;
        let v = el.value;
        if (k === "wall_height" || (k === "rotate" && v !== "auto")) v = Number(v);
        if (k === "language") this._done = false;
        const cfg = { ...this._config };
        if (v === "" || v === undefined) delete cfg[k]; else cfg[k] = v;
        this._config = cfg;
        this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: cfg }, bubbles: true, composed: true }));
        if (k === "language") this._render();
      }));
  }
}

if (!customElements.get(GVM_TAG)) customElements.define(GVM_TAG, GlowVacuumMapCard);
if (!customElements.get(GVM_EDITOR_TAG)) customElements.define(GVM_EDITOR_TAG, GlowVacuumMapCardEditor);
window.customCards = window.customCards || [];
if (!window.customCards.find((c) => c.type === GVM_TAG))
  window.customCards.push({ type: GVM_TAG, name: "Glow Vacuum Map", description: "Live kort over støvsugeren i 2D og 3D (Xiaomi, Dreame, Roborock) · Live map of your robot vacuum in 2D and 3D", preview: false });
console.info(`%c GLOW-VACUUM-MAP %c v${GVM_VERSION} `, "color:#fff;background:#2f7bff;font-weight:700", "color:#2f7bff;background:#2e3442");
})();
