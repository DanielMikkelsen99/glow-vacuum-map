"""Builds a realistic test map: the ground floor of the Glow Floorplan example,
placed in the vacuum's own frame (turned 90°, y up, millimetres) the way a real
robot map would be. Used by the Python tests and the card tests."""

from __future__ import annotations

import base64
import json
import math
import zlib

# Ground floor rooms in Glow plan units (y down).
PLAN_ROOMS = {
    "Udestue": [[597, 495], [772, 495], [772, 728], [597, 728]],
    "Soveværelse": [[275, 72], [597, 72], [597, 348], [275, 348]],
    "Elliot": [[110, 72], [275, 72], [275, 265], [110, 265]],
    "Spisestue": [[270, 348], [592, 348], [592, 610], [105, 610], [105, 265], [270, 265]],
    "Stue": [[260, 610], [597, 610], [597, 910], [260, 910]],
    "Køkken": [[260, 912], [597, 912], [597, 1152], [260, 1152]],
    "Gang": [[110, 610], [260, 610], [260, 970], [110, 970]],
    "Toilet": [[110, 970], [255, 970], [255, 1152], [110, 1152]],
}
# What the robot app calls them (some unnamed, some English).
VAC_NAMES = {
    "Soveværelse": (9, "Soveværelse"), "Køkken": (19, "Kitchen"), "Udestue": (20, ""), "Spisestue": (21, ""),
    "Toilet": (22, "Bathroom"), "Gang": (24, "Gangen"), "Elliot": (29, "Elliot"), "Stue": (33, "Living room"),
}

# plan -> vacuum mm: scale 11 mm per plan unit, turned 90°, y flipped, shifted.
ROBOT_ROOM, DOCK_ROOM = "Stue", "Gang"
SCALE, ANGLE, TX, TY = 11.0, math.radians(90), -6200.0, -3100.0
RES = 50


def plan_to_mm(x: float, y: float) -> tuple[float, float]:
    # flip y (plan y down -> map y up), then rotate and scale
    px, py = x * SCALE, -y * SCALE
    c, s = math.cos(ANGLE), math.sin(ANGLE)
    return c * px - s * py + TX, s * px + c * py + TY


def mm_to_plan(x: float, y: float) -> tuple[float, float]:
    x, y = x - TX, y - TY
    c, s = math.cos(-ANGLE), math.sin(-ANGLE)
    px, py = c * x - s * y, s * x + c * y
    return px / SCALE, -py / SCALE


def _inside(x, y, poly):
    ins = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            ins = not ins
        j = i
    return ins


def build_payload() -> dict:
    rooms_mm = {n: [plan_to_mm(*p) for p in pts] for n, pts in PLAN_ROOMS.items()}
    xs = [p[0] for pts in rooms_mm.values() for p in pts]
    ys = [p[1] for pts in rooms_mm.values() for p in pts]
    ox, oy = math.floor(min(xs) / RES) * RES - 600, math.floor(min(ys) / RES) * RES - 600
    w = int((max(xs) - ox) / RES) + 14
    h = int((max(ys) - oy) / RES) + 14
    grid_ids = {n: 3 + i for i, n in enumerate(PLAN_ROOMS)}
    px = bytearray(w * h)
    for cy in range(h):
        for cx in range(w):
            x, y = ox + (cx + 0.5) * RES, oy + (cy + 0.5) * RES
            for n, poly in rooms_mm.items():
                if _inside(x, y, poly):
                    px[cy * w + cx] = grid_ids[n]
                    break
    # Walls where a room meets another room or the outside; leave door gaps
    # in the middle of every shared edge.
    walls = bytearray(px)
    for cy in range(1, h - 1):
        for cx in range(1, w - 1):
            v = px[cy * w + cx]
            if not v:
                continue
            nb = [px[cy * w + cx + 1], px[cy * w + cx - 1], px[(cy + 1) * w + cx], px[(cy - 1) * w + cx]]
            if any(n != v for n in nb):
                walls[cy * w + cx] = 255
    # door gaps: knock out wall cells near midpoints between room centres
    for cy in range(h):
        for cx in range(w):
            if walls[cy * w + cx] == 255 and (cx % 23 in (0, 1, 2, 3)) and px[cy * w + cx] not in (0,):
                inner = all(px[(cy + dy) * w + cx + dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1))
                if inner:
                    walls[cy * w + cx] = px[cy * w + cx]
    stue = rooms_mm[ROBOT_ROOM]
    rx = sum(p[0] for p in stue) / 4
    ry = sum(p[1] for p in stue) / 4
    gang = rooms_mm[DOCK_ROOM]
    cx_, cy_ = sum(p[0] for p in gang) / 4, sum(p[1] for p in gang) / 4
    path = [{"x": rx - 1200 + i * 60, "y": ry + 400 * math.sin(i / 4)} for i in range(40)]
    return {
        "map_id": 1795953853,
        "width": w,
        "height": h,
        "resolution": RES,
        "origin_x": ox,
        "origin_y": oy,
        "map_data": base64.b64encode(zlib.compress(bytes(walls))).decode(),
        "map_room_info": [{"grid_id": grid_ids[n], "room_id": VAC_NAMES[n][0]} for n in PLAN_ROOMS],
        "room_attrs": [{"room_id": VAC_NAMES[n][0], "name": VAC_NAMES[n][1]} for n in PLAN_ROOMS if VAC_NAMES[n][1]],
        "have_pile": 1,
        "pile_x": round(cx_),
        "pile_y": round(cy_),
        "pile_yaw": 157,
        "position": {"x": round(rx), "y": round(ry), "yaw": 0.6},
        "paths": {"points": path},
        "fb_regions": [{"id": 1, "fb_attr": 0, "fb_point": [rx + 300, ry + 300, rx + 900, ry + 300, rx + 900, ry + 800, rx + 300, ry + 800]}],
        "fb_walls": [],
    }


if __name__ == "__main__":
    print(json.dumps(build_payload())[:300])
