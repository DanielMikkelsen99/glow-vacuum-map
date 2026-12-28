// node tests/js/features.test.js — room picking + clean, cleaned area, obstacles, consumables, last run.
const { chromium } = require("/opt/npm-tools/node_modules/playwright");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..", "..");
const OUT = path.join(ROOT, "tests", "out");
const CARD = fs.readFileSync(path.join(ROOT, "custom_components/glow_vacuum_map/frontend/glow-vacuum-map-card.js"), "utf8");
const MAP = JSON.parse(fs.readFileSync(path.join(OUT, "card_map.json"), "utf8"));
const CHROME = fs.existsSync("/usr/bin/google-chrome") ? { executablePath: "/usr/bin/google-chrome" } : {};

(async () => {
  const b = await chromium.launch(CHROME);
  const p = await b.newPage({ viewport: { width: 520, height: 900 }, deviceScaleFactor: 2 });
  const errs = [];
  p.on("pageerror", (e) => errs.push(e.message));
  p.on("console", (m) => m.type() === "error" && errs.push(m.text()));
  await p.setContent(`<html><body style="margin:0;background:#f4f6fa"><div id="c" style="width:500px;padding:10px"></div></body></html>`);
  await p.addScriptTag({ content: `customElements.define("ha-card", class extends HTMLElement{connectedCallback(){this.style.display="block";this.style.background="#fff";this.style.borderRadius="16px"}});
    customElements.define("ha-icon", class extends HTMLElement{connectedCallback(){this.style.cssText="display:inline-block;width:14px;height:14px;border-radius:50%;background:currentColor"}});` });
  await p.addScriptTag({ content: CARD });

  const r = await p.evaluate(async (MAP) => {
    const robot = MAP.robot;
    const room0 = MAP.rooms[0], room1 = MAP.rooms[1];
    MAP.obstacles = [{ x: room0.center[0] + 300, y: room0.center[1], type: "sock", label: "Sok" }, { x: room1.center[0], y: room1.center[1] + 200, type: 0, label: "Kabel" }];
    const now = Date.now() / 1000;
    const lastRun = { start: now - 2400, end: now - 60, minutes: 39, area_m2: 23.4, path: MAP.path && MAP.path.length ? MAP.path : [[room0.center[0], room0.center[1]], [room1.center[0], room1.center[1]]] };
    const states = {
      "sensor.x_pos": { entity_id: "sensor.x_pos", state: room0.name,
        attributes: { x: robot.x, y: robot.y, angle: robot.a, moving: false, map_version: MAP.version, path_tail: [], last_clean: { start: lastRun.start, end: lastRun.end, minutes: 39, area_m2: 23.4 } } },
      "vacuum.x": { entity_id: "vacuum.x", state: "docked", attributes: {} },
    };
    const calls = [];
    const hass = {
      states, themes: { darkMode: false },
      services: { glow_vacuum_map: { clean_rooms: {} } },
      callService: async (d, s, data) => { calls.push({ d, s, data }); },
      callWS: async () => ({ map: MAP, robot, vacuum_entity: "vacuum.x", sensor_entity: "sensor.x_pos", active: false, last_run: lastRun,
        consumables: { main_brush: { name: "Hovedbørste", percent: 82, hours: 246, entities: ["sensor.main"] },
                       filter: { name: "Filter", percent: 8, hours: 12, entities: ["sensor.filter"] } } }),
    };
    const el = document.createElement("glow-vacuum-map-card");
    el.setConfig({ entity: "sensor.x_pos", view: "2d" });
    document.getElementById("c").appendChild(el);
    el.hass = hass;
    await new Promise((res) => setTimeout(res, 500));
    const sr = el.shadowRoot;
    const out = {};
    out.info = sr.querySelector(".info").textContent;
    out.cons = [...sr.querySelectorAll(".cons .c")].map((c) => c.textContent.replace(/\s+/g, " ").trim());
    out.lowBar = !!sr.querySelector(".cons .bar i.low");
    out.obstacles = sr.querySelectorAll(".obs").length;
    // tap the middle of two rooms
    const wrap = sr.querySelector(".wrap").getBoundingClientRect();
    const tapRoom = (room) => {
      const [cx, cy] = el._cell(...(room.label || room.center));
      const [sx, sy] = el._proj(cx, cy, 0);
      const hit = el._roomAt(sx, sy);
      el._tap({ clientX: wrap.left + sx, clientY: wrap.top + sy });
      return hit && hit.id;
    };
    out.hit0 = tapRoom(room0);
    out.hit1 = tapRoom(room1);
    out.bar = sr.querySelector(".selbar").hidden ? null : sr.querySelector(".selbar .lbl").textContent;
    sr.querySelector('.selbar button[data-m="both"]').click();
    await new Promise((res) => setTimeout(res, 50));
    out.calls = calls;
    out.barAfter = sr.querySelector(".selbar").hidden;
    // obstacle tip
    sr.querySelector(".obs").click();
    out.tip = sr.querySelector(".tip").hidden ? null : sr.querySelector(".tip").textContent;
    // reselect one room for the screenshot
    tapRoom(room1);
    out.ids = [room0.id, room1.id];
    // English: same card with Home Assistant in English
    const el2 = document.createElement("glow-vacuum-map-card");
    el2.setConfig({ entity: "sensor.x_pos", view: "2d" });
    document.getElementById("c").appendChild(el2);
    el2.hass = { ...hass, locale: { language: "en" } };
    await new Promise((res) => setTimeout(res, 300));
    el2._tap({ clientX: -999, clientY: -999 });
    out.en = { info: el2.shadowRoot.querySelector(".info").textContent, cons: el2.shadowRoot.querySelector(".cons").textContent.replace(/\s+/g, " "),
      title: el2.shadowRoot.querySelector(".viewbtn").title, obs: el2.shadowRoot.querySelector(".obs").title };
    // while cleaning: the route is drawn, and path_tail (the end of it again) adds no line
    const route = [[0, 0], [0, 1500], [3000, 1500], [3000, 500]].map(([x, y]) => [robot.x + x, robot.y + y]);
    el2._robot = () => {}; // its pulse ring is animated
    const live = (path, tail) => {
      el2._data = { ...el2._data, map: { ...el2._data.map, path } };
      const st = states["sensor.x_pos"];
      el2._hass = { ...hass, states: { ...states, "sensor.x_pos": { ...st, attributes: { ...st.attributes, moving: true, path_tail: tail } } } };
      el2._render();
      return el2.shadowRoot.querySelector("canvas").toDataURL();
    };
    out.tail = live(route, route.slice(1)) === live(route, []) && live(route, []) !== live([], []);
    el2.remove();
    return out;
  }, MAP);
  await p.waitForTimeout(150);
  await (await p.$("glow-vacuum-map-card")).screenshot({ path: path.join(OUT, "features.png") });
  await b.close();
  console.log(JSON.stringify(r, null, 1));
  const ok = r.hit0 === r.ids[0] && r.hit1 === r.ids[1] && r.calls.length === 1 && r.calls[0].s === "clean_rooms"
    && JSON.stringify(r.calls[0].data.rooms) === JSON.stringify(r.ids) && r.calls[0].data.mode === "both" && r.calls[0].data.entity_id === "sensor.x_pos"
    && r.barAfter && r.obstacles === 2 && r.tip === "Sok" && r.cons.length === 2 && r.lowBar && /^.*Last /.test(r.en.info) && /Main brush/.test(r.en.cons) && /246 h/.test(r.en.cons) && r.en.title === "Switch between 2D and 3D" && r.en.obs === "Sock" && /Sidst .*23,4 m² · 39 min/.test(r.info) && r.tail && !errs.length;
  if (errs.length) console.log("errors:", errs);
  console.log(ok ? "OK" : "FAIL");
  process.exit(ok ? 0 : 1);
})();
