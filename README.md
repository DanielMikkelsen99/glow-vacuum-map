# Glow Vacuum Map

![The robot driving on Glow Floorplan and on the vacuum map in 2D and 3D](images/demo.gif)

📖 **Step-by-step guide: [English](GUIDE.md) · [Dansk](GUIDE.da.md)** — install, log in and get the robot on your Glow Floorplan.

Live map of your Xiaomi, Dreame or Roborock robot vacuum in Home Assistant — **straight from the cloud**. No IP address, no token, no LAN connection to the robot, so it keeps working when the vacuum changes IP or sits on its own IoT network.

- **2D and 3D** map card: rooms in colour, walls you can turn and zoom around in 3D, the path, no-go zones, the dock and the robot moving live.
- **Glow Floorplan** ([glow-floorplan-card](https://github.com/DanielMikkelsen99/glow-floorplan-card) 1.11+): the vacuum icon on your floor plan follows the robot, with a trail. The two maps are lined up by matching room names — nothing to measure.
- The other way round too: the lamps and running appliances from your Glow Floorplan appear on the vacuum map.
- A PNG **image entity** (for picture cards and notifications) and a **position sensor** (state = the room the robot is in).

Built as a cloud-only alternative to [Xiaomi Cloud Map Extractor](https://github.com/PiotrMachowski/Home-Assistant-custom-components-Xiaomi-Cloud-Map-Extractor), whose login code it reuses (MIT). The extractor asks the robot itself (on the LAN) for the name of the map file; this integration reads that name from the cloud.

## Supported vacuums

| Robot | App / account | How |
|---|---|---|
| Xiaomi's own (`xiaomi.vacuum.*`), e.g. X20 Pro, X20 Max, X10+, S20+, H40/H50 | Xiaomi Home | Built in: log in with your Xiaomi account |
| Dreame (`dreame.vacuum.*`), e.g. L10s, L20, W10, D10 | Xiaomi Home | Built in: log in with your Xiaomi account; encrypted maps of 700+ models are decoded |
| Roborock (`roborock.vacuum.*`), e.g. S5, S6, S7, S8, Q7, Q8 | Xiaomi Home | Built in: log in with your Xiaomi account; room names come from your Xiaomi Home rooms |
| Roborock | Roborock app | Via Home Assistant's built-in [Roborock](https://www.home-assistant.io/integrations/roborock/) integration: set it up first, then pick *Roborock app* when adding Glow Vacuum Map. The map is read from it, and refreshed every 10 s while the robot cleans |
| Dreame, MOVA and Trouver | Dreamehome / MOVAhome | Via the [Dreame Vacuum](https://github.com/Tasshack/dreame-vacuum) integration: set it up first, then pick *Dreamehome / MOVAhome* when adding Glow Vacuum Map. The Dreame cloud blocks ordinary HTTPS clients, so its login is left to that integration and the map is read from it |

Viomi, Roidmi and Ecovacs are not supported yet. Roborock's newest Q7/Q10 "B01" models use another protocol and are not supported yet either.

## Install

[![Open your Home Assistant instance and open this repository in the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=DanielMikkelsen99&repository=glow-vacuum-map&category=integration)

Or by hand:

1. Marketplace (HACS) → ⋮ → Custom repositories → `DanielMikkelsen99/glow-vacuum-map`, type *Integration* → Download → restart Home Assistant.
2. Settings → Devices & services → Add integration → **Glow Vacuum Map**.
3. Log in: reuse the login of an existing Xiaomi Cloud Map Extractor entry, username/password, or the QR code. Xiaomi often e-mails a code the first time; type it in. For a robot in the Roborock app or the Dreamehome / MOVAhome app pick that option instead (the Roborock or Dreame Vacuum integration must be set up first).
4. Pick the vacuum. Optionally choose its vacuum entity (found automatically for the official *Xiaomi Home* integration) — the map then refreshes every 5 s as soon as it starts cleaning.

The card is served by the integration itself; there is no separate dashboard resource to add.

## Card

```yaml
type: custom:glow-vacuum-map-card
entity: sensor.xiaomi_robot_vacuum_x20_pro_kort_position
view: 2d                 # 2d (default) or 3d; the 2D/3D button switches
glow_layout: dashboard-forside   # optional: show Glow Floorplan devices on the map
```

| Option | Default | |
|---|---|---|
| `entity` | – | The map's position sensor (or the vacuum entity) |
| `view` | `2d` | Start in `2d` or `3d` |
| `view_toggle` | `true` | Show the 2D/3D button |
| `rotate` | `auto` | `auto` turns the map to face like your Glow plan (with `glow_layout`), or 0/90/180/270° |
| `wall_height` | `0.8` | Wall height in 3D, metres |
| `robot_scale` | `1.6` | Draw the robot larger than life so it is easy to spot |
| `show_path` / `show_names` / `show_zones` | `true` | |
| `theme` | `auto` | `day`, `night` or follow HA's dark mode |
| `glow_layout` | – | Dashboard (url path) holding a Glow Floorplan card |
| `glow_floor` | best match | Floor name in that card |
| `glow_devices` | `active` | `active` (on/running), `all` or `none` |
| `room_map` | – | `{ "robot room name": "plan room name" }` when names differ |
| `height` / `aspect_ratio` | auto | Fixed size |
| `room_select` | `true` | Tap rooms to pick them, then **Vacuum / Mop / Both** cleans them (in the order you picked) |
| `show_cleaned` | `true` | Paint the strip the robot has cleaned (live, then the last run until the next start) |
| `cleaned_width` | `300` | Width of that strip in mm |
| `show_obstacles` | `true` | Obstacles the robot's camera has seen, as icons (tap one for its type) |
| `show_consumables` | `true` | Bars for brushes, filter, mop … under the map |
| `language` | auto | `da` or `en`; by default Home Assistant's language (Danish → Danish, otherwise English) |

3D: drag to turn and tilt, pinch or scroll to zoom, shift-drag (or two fingers) to move, double-tap to reset. Tap the robot for its controls.

## Entities

- `image.<name>_kort` — the map as PNG (options: scale, rotation, names, dark).
- `sensor.<name>_kort_position` — state is the room the robot is in; attributes `x`, `y` (mm), `angle`, `moving`, `rooms`, `path_tail`, `vacuum_entity`.
- `sensor.<name>_<part>` — consumables found on the robot's own device (main brush, side brush, filter, mop, dust bag, sensors, detergent) as % left, with `hours_left`.
- `sensor.<name>_kort_<room>_last_cleaned` — one per room: when it was last cleaned (the end of that run), with `coverage` (% of the floor). A room counts when the robot has covered at least half of it, so driving through does not count. Unknown until the robot has cleaned the room. The names follow the room names in the robot's app.
- The position sensor's `last_clean` attribute: start, end, minutes and m² of the last cleaning.
- The position sensor's `runs` attribute: every run of the last 24 hours as `[{start, end, points: [[x, y, t], ...]}]` (mm, Unix seconds; `end` is null while it runs). [Glow Floorplan](https://github.com/DanielMikkelsen99/glow-floorplan-card)'s timeline draws and replays them. Kept by the integration itself, not in Home Assistant's database; older runs are dropped.
- Action `glow_vacuum_map.refresh` fetches the map now.
- Action `glow_vacuum_map.clean_rooms` cleans rooms: `entity_id` (the position sensor, optional with one robot), `rooms` (robot room ids, as in the `rooms` attribute) and `mode` (`vacuum`, `mop` or `both`). The integration sends the command itself: MIoT through the Xiaomi/Dreame cloud, the Roborock cloud, or through the Dreame Vacuum / Roborock integration when the map comes from a bridge.

```yaml
action: glow_vacuum_map.clean_rooms
data:
  entity_id: sensor.x20_pro_kort_position
  rooms: [8, 19]
  mode: both
```

Clean the kitchen when it has not been done for four days:

```yaml
triggers:
  - trigger: time
    at: "10:00:00"
conditions:
  - condition: template
    value_template: >
      {{ now() - states('sensor.x20_pro_kort_kitchen_last_cleaned') | as_datetime(now()) > timedelta(days=4) }}
actions:
  - action: glow_vacuum_map.clean_rooms
    data:
      entity_id: sensor.x20_pro_kort_position
      rooms: [19]
```

## How it works

1. MIoT property 10-1 (`map_obj_name`) is read through the cloud API (`/miotspec/prop/get`); it names the map file, e.g. `8276653789/1152154335/0`.
2. `/v2/home/get_interim_file_url` gives a signed download URL.
3. The file is AES-128-CBC encrypted (key derived from model and device id), then zlib-compressed JSON with a 5 cm pixel grid, rooms, dock, pose, path and zones.
4. Polling: every 5 s while the robot cleans or returns, every 5 min when docked; unchanged files are not decoded again.

If a map does not decode, download the diagnostics (Settings → Devices & services → Glow Vacuum Map → ⋮ → Download diagnostics): it lists the payload keys and pixel values without any secrets.

## Development

```
python3 tests/test_mapdata.py     # Xiaomi: decryption, parser, PNG (needs Pillow + cryptography)
python3 tests/test_dreame.py      # Dreame: encrypted files, v3 layout, the Dreame Vacuum bridge (numpy)
python3 tests/test_roborock.py    # Roborock: RRMap blocks, rooms, room names
python3 tests/test_obstacles.py   # obstacles in all three map formats, cleaned area
python3 tests/test_rooms.py       # which rooms a run has cleaned
python3 tests/test_consumables.py # brushes, filter … from the robot's sensors
python3 tests/test_commands.py    # room-cleaning commands per brand
node tests/js/card.test.js        # the card in headless Chrome (Playwright)
node tests/js/features.test.js    # picking rooms, obstacles, consumables, last run
```

---

## Kort fortalt på dansk

Integrationen henter Xiaomi-, Dreame- og Roborock-støvsugeres kort fra skyen, så der skal ikke bruges IP-adresse eller token. Installér via Marketplace som brugerdefineret repository, tilføj integrationen *Glow Vacuum Map*, log ind (evt. med koden Xiaomi sender på mail) og vælg støvsugeren. Kortet `custom:glow-vacuum-map-card` viser kortet i 2D eller 3D, og i Glow Floorplan flytter støvsuger-ikonet sig nu live rundt på plantegningen. Tryk på rum for at vælge dem og start Støvsug, Mop eller Begge; kortet viser også det rengjorte areal, forhindringer og sliddele.

MIT licence.
