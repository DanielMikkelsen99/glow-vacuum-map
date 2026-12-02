// node tests/js/card.test.js  — renders the card with the test map in headless Chrome.
const { chromium } = require("/opt/npm-tools/node_modules/playwright");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..", "..");
const OUT = path.join(ROOT, "tests", "out");
const CARD = fs.readFileSync(path.join(ROOT, "custom_components/glow_vacuum_map/frontend/glow-vacuum-map-card.js"), "utf8");
const MAP = JSON.parse(fs.readFileSync(path.join(OUT, "card_map.json"), "utf8"));
const SUMMARY = JSON.parse(fs.readFileSync(path.join(OUT, "summary.json"), "utf8"));
const LOVELACE = JSON.parse(fs.readFileSync(path.join(OUT, "glow_lovelace.json"), "utf8"));

(async () => {
  const b = await chromium.launch(require("fs").existsSync("/usr/bin/google-chrome") ? { executablePath: "/usr/bin/google-chrome" } : {});
  const p = await b.newPage({ viewport: { width: 520, height: 900 }, deviceScaleFactor: 2 });
  const errs = [];
  p.on("pageerror", (e) => errs.push(e.message));
  p.on("console", (m) => m.type() === "error" && errs.push(m.text()));
  await p.setContent(`<html><body style="margin:0;background:#f4f6fa;font-family:sans-serif"><div id="c" style="width:500px;padding:10px"></div></body></html>`);
  await p.addScriptTag({ content: `customElements.define("ha-card", class extends HTMLElement{connectedCallback(){this.style.display="block";this.style.background="#fff";this.style.borderRadius="16px"}});
    customElements.define("ha-icon", class extends HTMLElement{connectedCallback(){this.style.cssText="display:inline-block;width:22px;height:22px;border-radius:50%;background:currentColor"}});` });
  await p.addScriptTag({ content: CARD });

  const result = await p.evaluate(async ({ MAP, SUMMARY, LOVELACE }) => {
    const robot = MAP.robot;
    const states = {
      "sensor.x20_pro_kort_position": { entity_id: "sensor.x20_pro_kort_position", state: "Living room",
        attributes: { x: robot.x, y: robot.y, angle: robot.a, moving: false, map_version: MAP.version, rooms: SUMMARY.rooms, vacuum_entity: "vacuum.x20", path_tail: [] } },
      "vacuum.x20": { entity_id: "vacuum.x20", state: "docked", attributes: { friendly_name: "X20 Pro" } },
      "light.stuebord": { entity_id: "light.stuebord", state: "on", attributes: { rgb_color: [255, 180, 90] } },
      "light.kokken": { entity_id: "light.kokken", state: "on", attributes: { rgb_color: [40, 200, 120] } },
      "light.sovevaerelse_loft": { entity_id: "light.sovevaerelse_loft", state: "off", attributes: {} },
      "input_boolean.opvaskemaskine_korer": { entity_id: "input_boolean.opvaskemaskine_korer", state: "on", attributes: {} },
      "media_player.tv": { entity_id: "media_player.tv", state: "playing", attributes: {} },
    };
    const calls = [];
    const hass = {
      states, themes: { darkMode: false },
      callWS: async (m) => {
        calls.push(m.type);
        if (m.type === "glow_vacuum_map/map") return { map: MAP, robot, vacuum_entity: "vacuum.x20", sensor_entity: "sensor.x20_pro_kort_position", active: false };
        if (m.type === "lovelace/config") return LOVELACE;
        throw new Error("unexpected " + m.type);
      },
    };
    const mk = (cfg) => {
      const el = document.createElement("glow-vacuum-map-card");
      el.setConfig({ entity: "sensor.x20_pro_kort_position", ...cfg });
      el.style.display = "block"; el.style.marginBottom = "10px";
      document.getElementById("c").appendChild(el);
      el.hass = hass;
      return el;
    };
    const c2 = mk({ view: "2d", glow_layout: "dashboard-forside" });
    const c3 = mk({ view: "3d", glow_layout: "dashboard-forside" });
    await new Promise((r) => setTimeout(r, 600));
    // move the robot: state update with new pose, moving
    const st = states["sensor.x20_pro_kort_position"];
    states["sensor.x20_pro_kort_position"] = { ...st, attributes: { ...st.attributes, x: robot.x - 1500, y: robot.y + 600, angle: 120, moving: true, path_tail: [[robot.x, robot.y], [robot.x - 800, robot.y + 300], [robot.x - 1500, robot.y + 600]] } };
    states["vacuum.x20"] = { ...states["vacuum.x20"], state: "cleaning" };
    c2.hass = { ...hass, states: { ...states } };
    c3.hass = { ...hass, states: { ...states } };
    await new Promise((r) => setTimeout(r, 2200));
    const cal = c2._glow && c2._glow.match;
    return {
      calls,
      pairs: cal ? cal.cal.pairs.map((p) => `${p.vac}→${p.plan}`) : null,
      err: cal ? cal.cal.err : null,
      mirror: cal ? cal.cal.mirror : null,
      floor: cal ? cal.floor.name : null,
      devs2: c2.shadowRoot.querySelectorAll(".dev").length,
      devs3: c3.shadowRoot.querySelectorAll(".dev").length,
      info: c2.shadowRoot.querySelector(".info").textContent,
      boxes: c3._boxes.length,
    };
  }, { MAP, SUMMARY, LOVELACE });
  await p.screenshot({ path: path.join(OUT, "card_day.png"), fullPage: true });

  // 3D turned + night
  await p.evaluate(() => {
    const cards = document.querySelectorAll("glow-vacuum-map-card");
    const c3 = cards[1];
    c3._cam = { yaw: 35, pitch: 40, zoom: 1.15, panX: 0, panY: 0 };
    c3._config.theme = "night";
    c3._render();
  });
  await new Promise((r) => setTimeout(r, 300));
  const el = await p.$$("glow-vacuum-map-card");
  await el[1].screenshot({ path: path.join(OUT, "card_3d_night.png") });

  // drag gesture rotates the 3D view; toggle switches view
  const box = await el[1].boundingBox();
  await p.mouse.move(box.x + 200, box.y + 250);
  await p.mouse.down();
  await p.mouse.move(box.x + 300, box.y + 270, { steps: 5 });
  await p.mouse.up();
  const after = await p.evaluate(() => {
    const c3 = document.querySelectorAll("glow-vacuum-map-card")[1];
    const yaw = c3._cam.yaw;
    c3.shadowRoot.querySelector(".viewbtn").click();
    return { yaw, view: c3._view, resetVisible: !c3.shadowRoot.querySelector(".reset").hidden };
  });

  console.log(JSON.stringify({ result, after, errs }, null, 1));
  const ok = result.pairs && result.pairs.length >= 5 && result.err < 15 && result.devs2 >= 3 && after.yaw > 40 && after.view === "2d" && errs.length === 0;
  await b.close();
  if (!ok) { console.error("FAILED"); process.exit(1); }
  console.log("card tests ok");
})();
