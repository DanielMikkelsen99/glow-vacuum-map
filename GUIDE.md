# Guide: your robot vacuum on Glow Floorplan

[Dansk version](GUIDE.da.md)

![The robot driving on Glow Floorplan and on the vacuum map in 2D and 3D](images/demo.gif)

Glow Vacuum Map puts your robot vacuum's live position on the floor plan you drew in [Glow Floorplan](https://github.com/DanielMikkelsen99/glow-floorplan-card). You do not measure anything: the two maps are lined up by matching the **room names** in the robot's app with the room names in Glow.

---

## What you need

| | |
|---|---|
| Home Assistant | 2025.3 or newer |
| Glow Floorplan | 1.11.1 or newer |
| Robot | A Xiaomi, Dreame or Roborock robot vacuum (see [supported vacuums](README.md#supported-vacuums)) |
| Rooms | At least **2 rooms** whose names match between the robot's app and Glow (more is better) |

---

## Step 1 — Install Glow Vacuum Map

1. **Settings → Marketplace** (HACS on older versions) → ⋮ → **Custom repositories**.
2. Add `DanielMikkelsen99/glow-vacuum-map` as type **Integration** → **Download**.
3. Restart Home Assistant.

## Step 2 — Add your robot

**Settings → Devices & services → Add integration → Glow Vacuum Map**, then pick how your robot is connected:

| Your robot is in… | Choose | Notes |
|---|---|---|
| The **Xiaomi Home** app (Xiaomi, Dreame and Roborock robots) | *Username and password* or *QR code* | Xiaomi often e-mails a code the first time; type it in |
| The **Roborock** app | *Roborock app* | Set up Home Assistant's built-in [Roborock](https://www.home-assistant.io/integrations/roborock/) integration first |
| The **Dreamehome** or **MOVAhome** app | *Dreamehome / MOVAhome* | Set up the [Dreame Vacuum](https://github.com/Tasshack/dreame-vacuum) integration first |

Choose your vacuum. You now have two new entities:

- `sensor.<robot>_kort_position` — the room the robot is in, with its position.
- `image.<robot>_kort` — the map as a picture.

## Step 3 — The robot on Glow Floorplan

1. Open your dashboard and edit the Glow Floorplan card.
2. Make sure your **vacuum entity** (`vacuum.…`) is placed as a device on the plan. Put it where the dock is — that is where it stays when there is no live position.
3. Save. **That's it.** When the robot runs, its icon moves around the plan with a short trail behind it.

### How the lining up works

Glow takes every room in the robot's map, looks for a room with the same name in your plan, and fits one map onto the other (size, turn and mirror). Names are matched across languages:

| Robot app says | Matches Glow room |
|---|---|
| Living room | Living, Lounge, Stue, Dagligstue |
| Kitchen | Køkken, Kök, Küche |
| Bedroom | Soveværelse, Sovrum, Schlafzimmer |
| Bathroom | WC, Toilet, Badeværelse, Bad |
| Hallway / Corridor / Entrance | Hall, Gang, Gangen, Entré, Flur |
| Dining room | Dining, Spisestue |
| Kids room / Nursery | Kids, Børneværelse |
| Office / Study | Kontor |
| Sunroom / Conservatory | Udestue, Vinterhave |
| Laundry / Utility room | Bryggers, Vaskerum |

Any other name matches when it is written the same in both places (capitals do not matter), e.g. *Elliot* and *Elliot*.

A room that fits much worse than the others is left out of the fit, for example when the robot treats living and dining room as one room. So one odd room does not pull the robot off.

### When names do not match: `room_map`

Rooms you never named in the robot's app show up as *Room 21* and so on. Link them to a plan room in the Glow card's YAML:

```yaml
- entity: vacuum.my_robot
  icon: mdi:robot-vacuum
  x: 215
  y: 660
  room_map:
    "Room 21": Dining
    "Room 31": Sunroom
```

Or simply give the rooms the same names in the robot's app.

### More settings on the vacuum device in Glow

| Setting | What it does |
|---|---|
| `trail: false` | No trail behind the robot |
| `track: false` | Keep the icon where you placed it |
| `track: sensor.x` | Use this position sensor (found automatically otherwise) |
| `calibration: {points: [[robot_x_mm, robot_y_mm, plan_x, plan_y], …]}` | Exact point pairs instead of room names (2 or more) |

### Several floors

The robot is shown on the floor whose rooms match its map. On the other floors its icon stays where it was placed.

---

## Step 4 — The vacuum map card (optional)

```yaml
type: custom:glow-vacuum-map-card
entity: sensor.my_robot_kort_position
view: 3d                       # or 2d
glow_layout: dashboard-home    # url of the dashboard with your Glow Floorplan
```

- With `glow_layout` the map **turns to face the same way as your floor plan**, and shows the lamps and appliances from Glow that are on.
- 3D: drag to turn and tilt, pinch or scroll to zoom, double-tap to reset.
- **Clean rooms:** tap one or more rooms, then press **Vacuum**, **Mop** or **Both**. The rooms are cleaned in the order you tapped them. In Glow Floorplan, hold a room for the same buttons.
- The strip the robot has cleaned is painted green while it runs; afterwards the last run stays (blue) with its time, m² and minutes at the top.
- Obstacles the camera found (socks, cables, shoes …) show as orange icons; tap one to see what it is.
- Brushes, filter and mop show as bars under the map, and as sensors you can use in automations.
- All options are in the [README](README.md#card).

---

## Check that it works

1. Start the robot.
2. Within ~10 seconds the vacuum icon on Glow Floorplan moves, with a dotted green trail.
3. Open **Developer tools → States** and look at `sensor.<robot>_kort_position`: the state is the room the robot is in, and the `rooms` attribute lists the robot's room names, which are the names Glow matches against.

## Troubleshooting

| Problem | Fix |
|---|---|
| The icon does not move | Is Glow Floorplan 1.11.1 or newer? Is the device in Glow the robot's **vacuum** entity? Clear the browser cache after updating. |
| The icon moves, but in the wrong place | Fewer than 2–3 rooms match, or a name matches the wrong room. Compare the `rooms` attribute with your Glow room names and add `room_map`. |
| The icon is mirrored or turned | Usually only 2 matching rooms. Add a third (rename a room or use `room_map`). |
| "Waiting for the first map" | The robot has not uploaded a map yet: run it once, or open its app. See the integration's **Download diagnostics**. |
| Login keeps failing | Xiaomi may want a new e-mail code: **Settings → Devices & services → Glow Vacuum Map → Reconfigure / Re-authenticate**. |
