// Renders images/demo.gif: a cleaning run shown live on Glow Floorplan and on the
// Glow Vacuum Map card (2D, then 3D turning). Needs ffmpeg and the glow-floorplan-card repo.
// Usage: python3 tests/make_demo_map.py <glow>/test/example.json && node tests/js/demo-gif.js <glow-repo> [out.gif]
const { chromium } = require("/opt/npm-tools/node_modules/playwright");
const fs = require("fs");
const path = require("path");
const { execSync } = require("child_process");

const ROOT = path.resolve(__dirname, "..", "..");
const GLOW = path.resolve(process.argv[2] || path.join(ROOT, "..", "glow-floorplan-card"));
const OUTGIF = process.argv[3] || path.join(ROOT, "images", "demo.gif");
const OUT = path.join(ROOT, "tests", "out");
const FR = path.join(OUT, "frames");
fs.rmSync(FR, { recursive: true, force: true });
fs.mkdirSync(FR, { recursive: true });
fs.mkdirSync(path.dirname(OUTGIF), { recursive: true });

const MAP = JSON.parse(fs.readFileSync(path.join(OUT, "demo_map.json"), "utf8"));
MAP.path = [];
MAP.no_go = [];
const SUMMARY = JSON.parse(fs.readFileSync(path.join(OUT, "demo_summary.json"), "utf8"));
const ROUTE = JSON.parse(fs.readFileSync(path.join(OUT, "demo_route.json"), "utf8"));
const GLOWCFG = JSON.parse(fs.readFileSync(path.join(GLOW, "test", "example.json"), "utf8"));
GLOWCFG.furniture = [
  { type: "double_bed", x: 362, y: 125 }, { type: "dresser", x: 300, y: 270 }, { type: "crib", x: 160, y: 85 },
  { type: "dining_table", x: 360, y: 360 }, { type: "plant", x: 140, y: 470 },
  { type: "rug", x: 390, y: 640, w: 185, h: 130 }, { type: "sofa_corner", x: 395, y: 625, rotation: 180 },
  { type: "coffee_table", x: 420, y: 700 }, { type: "kitchen_counter", x: 270, y: 1085 },
  { type: "toilet", x: 175, y: 1110, rotation: 90 }, { type: "sofa_3", x: 640, y: 520, rotation: 90 },
];
GLOWCFG.devices = GLOWCFG.devices.filter((d) => !["lawn_mower.mower", "switch.christmas_lights", "light.front_door"].includes(d.entity));
const CARD = fs.readFileSync(path.join(ROOT, "custom_components/glow_vacuum_map/frontend/glow-vacuum-map-card.js"), "utf8");
const GLOWJS = fs.readFileSync(path.join(GLOW, "glow-floorplan-card.js"), "utf8");

const PAIRS = "Living room → Living · Hallway → Hall · Bathroom → WC · Kids room → Kids · Kitchen · Bedroom · Sunroom";

(async () => {
  const b = await chromium.launch({ executablePath: "/usr/bin/google-chrome" });
  const p = await b.newPage({ viewport: { width: 1000, height: 700 }, deviceScaleFactor: 1 });
  const errs = [];
  p.on("pageerror", (e) => errs.push(e.message));
  await p.setContent(`<html><head><style>
    body{margin:0;background:#eef1f6;font-family:Helvetica,Arial,sans-serif;color:#2e3442}
    #stage{width:1000px;height:700px;box-sizing:border-box;padding:18px 22px;display:flex;flex-direction:column;gap:12px}
    .top h1{margin:0;font-size:24px;letter-spacing:-.2px} .top h1 span{color:#2f7bff}
    .cap{font-size:15px;margin-top:4px;color:#4a5266;min-height:20px}
    .pairs{font-size:12.5px;color:#2f7bff;margin-top:4px;font-weight:600}
    .row{display:flex;gap:18px;align-items:flex-start;flex:1}
    .col{display:flex;flex-direction:column;gap:6px} .lab{font-size:12px;font-weight:700;color:#7a8396;text-transform:uppercase;letter-spacing:.6px}
    #g{width:340px} #v{width:598px}
  </style></head><body><div id="stage">
    <div class="top"><h1>Glow Vacuum Map <span>+</span> Glow Floorplan</h1><div class="cap" id="cap"></div><div class="pairs" id="pairs"></div></div>
    <div class="row"><div class="col" id="g"><div class="lab">Glow Floorplan</div></div><div class="col" id="v"><div class="lab">Glow Vacuum Map</div></div></div>
  </div></body></html>`);
  await p.addScriptTag({ content: `customElements.define("ha-card", class extends HTMLElement{connectedCallback(){this.style.display="block";this.style.background="#fff";this.style.borderRadius="16px";this.style.boxShadow="0 2px 10px rgba(30,40,60,.10)";this.style.overflow="hidden"}});
    const GLYPH={'mdi:ceiling-light':'💡','mdi:lamp':'🛋','mdi:robot-vacuum':'🤖','mdi:airplane':'✈'};
    customElements.define("ha-icon", class extends HTMLElement{static get observedAttributes(){return['icon']} attributeChangedCallback(){this.r()} connectedCallback(){this.r()} r(){const g=GLYPH[this.getAttribute('icon')]||'●';this.innerHTML='<span style="display:inline-block;width:24px;height:24px;border-radius:50%;background:currentColor;font-size:14px;line-height:24px;text-align:center">'+g+'</span>'}});` });
  await p.addScriptTag({ content: GLOWJS });
  await p.addScriptTag({ content: CARD });

  await p.evaluate(({ MAP, SUMMARY, GLOWCFG, R0 }) => {
    const S = {
      "sun.sun": { entity_id: "sun.sun", state: "above_horizon", attributes: {} },
      "vacuum.robot": { entity_id: "vacuum.robot", state: "cleaning", attributes: { friendly_name: "Robot" } },
      "sensor.robot_kort_position": { entity_id: "sensor.robot_kort_position", state: "Hallway", attributes: {
        x: R0.x, y: R0.y, angle: R0.a, moving: true, vacuum_entity: "vacuum.robot", rooms: SUMMARY.rooms, map_version: MAP.version, path_tail: [] } },
      "light.living_table": { entity_id: "light.living_table", state: "on", attributes: { brightness: 220, color_temp_kelvin: 2700 } },
      "light.kitchen": { entity_id: "light.kitchen", state: "on", attributes: { brightness: 255, rgb_color: [255, 190, 120] } },
      "light.corner_1": { entity_id: "light.corner_1", state: "on", attributes: { brightness: 160, rgb_color: [255, 140, 90] } },
      "light.bedroom_ceiling": { entity_id: "light.bedroom_ceiling", state: "off", attributes: {} },
    };
    window.__S = S;
    const hass = () => ({ states: { ...window.__S }, themes: { darkMode: false },
      callWS: async (m) => m.type === "glow_vacuum_map/map"
        ? { map: MAP, robot: R0, vacuum_entity: "vacuum.robot", sensor_entity: "sensor.robot_kort_position", active: true }
        : { views: [{ cards: [GLOWCFG] }] } });
    window.__hass = hass;
    const g = document.createElement("glow-floorplan-card");
    g.setConfig({ ...GLOWCFG, view: "2d", view_toggle: false, show_names: true });
    document.getElementById("g").appendChild(g);
    g.hass = hass();
    const v = document.createElement("glow-vacuum-map-card");
    v.setConfig({ entity: "sensor.robot_kort_position", view: "2d", glow_layout: "demo", glow_devices: "active", height: 540 });
    document.getElementById("v").appendChild(v);
    v.hass = hass();
    window.__g = g; window.__v = v;
  }, { MAP, SUMMARY, GLOWCFG, R0: ROUTE[0] });
  await p.waitForTimeout(800);

  const total = ROUTE.length;
  const half = Math.floor(total * 0.48);
  let n = 0;
  const shot = async () => {
    await p.screenshot({ path: path.join(FR, `f${String(n).padStart(4, "0")}.png`), clip: { x: 0, y: 0, width: 1000, height: 700 } });
    n++;
  };
  for (let i = 0; i < total; i++) {
    const r = ROUTE[i];
    const phase3d = i >= half;
    const cap = phase3d
      ? "Switch to 3D — drag to turn and tilt, pinch to zoom. Works for Xiaomi, Dreame and Roborock robots."
      : "Install, log in — the robot appears on your floor plan by itself, lined up by matching room names:";
    await p.evaluate(({ r, tail, cap, pairs, phase3d, yaw }) => {
      document.getElementById("cap").textContent = cap;
      document.getElementById("pairs").textContent = pairs;
      const S = window.__S;
      const room = "";
      S["sensor.robot_kort_position"] = { ...S["sensor.robot_kort_position"], attributes: { ...S["sensor.robot_kort_position"].attributes, x: r.x, y: r.y, angle: r.a, path_tail: tail } };
      const h = window.__hass();
      window.__g.hass = h;
      const v = window.__v;
      if (phase3d && v._view !== "3d") { v._view = "3d"; v._cam = null; v._syncButtons(); v._resize(); }
      if (phase3d) v._cam = { yaw: v._rotation() + yaw, pitch: 48, zoom: 1.05, panX: 0, panY: 0 };
      v.hass = h;
      v._data.map.path = tail;
      v._pose = { from: { x: r.x, y: r.y, a: r.a }, to: { x: r.x, y: r.y, a: r.a }, t0: 0 };
      v._render();
    }, { r, tail: ROUTE.slice(Math.max(0, i - 30), i + 1).map((q) => [q.x, q.y]), cap, pairs: phase3d ? "" : PAIRS,
         phase3d, yaw: -30 + (i - half) * 1.6 });
    await p.waitForTimeout(40);
    await shot();
    if (i === 0) for (let k = 0; k < 8; k++) await shot(); // hold the first frame
  }
  for (let k = 0; k < 10; k++) await shot(); // hold the end
  await b.close();
  if (errs.length) { console.error("page errors", errs); process.exit(1); }
  execSync(`ffmpeg -y -loglevel error -framerate 9 -i ${FR}/f%04d.png -vf "scale=820:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=160:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle" ${OUTGIF}`);
  console.log("wrote", OUTGIF, (fs.statSync(OUTGIF).size / 1e6).toFixed(2), "MB,", n, "frames");
  fs.copyFileSync(path.join(FR, `f${String(Math.floor(n * 0.3)).padStart(4, "0")}.png`), path.join(OUT, "demo_frame_2d.png"));
  fs.copyFileSync(path.join(FR, `f${String(Math.floor(n * 0.8)).padStart(4, "0")}.png`), path.join(OUT, "demo_frame_3d.png"));
})();
