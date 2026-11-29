"""Builds the demo map for the README GIF from Glow Floorplan's public example
plan, with the room names a robot app typically uses (some match, some not).

Run: python3 tests/make_demo_map.py /path/to/glow-floorplan-card/test/example.json
"""

import importlib.util
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "tests", "out")
sys.path.insert(0, os.path.dirname(__file__))
import sample_map  # noqa: E402

spec = importlib.util.spec_from_file_location("gvm_mapdata", os.path.join(ROOT, "custom_components", "glow_vacuum_map", "mapdata.py"))
mapdata = importlib.util.module_from_spec(spec)
sys.modules["gvm_mapdata"] = mapdata
spec.loader.exec_module(mapdata)

example = json.load(open(sys.argv[1]))
sample_map.PLAN_ROOMS = {r["name"]: r["points"] for r in example["rooms"]}
# What the robot app calls the rooms. "Dining" was never named in the app.
sample_map.VAC_NAMES = {
    "Sunroom": (20, "Sunroom"), "Bedroom": (9, "Bedroom"), "Kids": (29, "Kids room"), "Dining": (21, ""),
    "Living": (33, "Living room"), "Kitchen": (19, "Kitchen"), "Hall": (24, "Hallway"), "WC": (22, "Bathroom"),
}
sample_map.ROBOT_ROOM, sample_map.DOCK_ROOM = "Living", "Hall"
payload = sample_map.build_payload()
m = mapdata.parse_payload(payload, {})
os.makedirs(OUT, exist_ok=True)
json.dump(m.to_card(), open(os.path.join(OUT, "demo_map.json"), "w"))
json.dump(m.summary(), open(os.path.join(OUT, "demo_summary.json"), "w"))

# A cleaning run in plan units: from the dock in the hall, through dining, living, kitchen and back.
route_plan = [(215, 660), (180, 560), (180, 420), (300, 300), (450, 300), (540, 420), (420, 470),
              (330, 560), (330, 700), (520, 650), (520, 800), (350, 840), (300, 900), (350, 1000),
              (500, 1050), (420, 1100), (300, 1080), (290, 960), (200, 900), (180, 760), (215, 660)]
pts = []
for (x0, y0), (x1, y1) in zip(route_plan, route_plan[1:]):
    n = max(2, int(math.hypot(x1 - x0, y1 - y0) / 28))
    for i in range(n):
        x, y = x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n
        pts.append(sample_map.plan_to_mm(x, y))
route = []
for i, (x, y) in enumerate(pts):
    nx, ny = pts[min(i + 1, len(pts) - 1)]
    a = math.degrees(math.atan2(ny - y, nx - x)) if (nx, ny) != (x, y) else (route[-1]["a"] if route else 0)
    route.append({"x": round(x), "y": round(y), "a": round(a, 1)})
json.dump(route, open(os.path.join(OUT, "demo_route.json"), "w"))
print("rooms", [r.name for r in m.rooms], "route", len(route))
