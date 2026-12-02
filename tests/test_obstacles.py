"""Run: python3 tests/test_obstacles.py — obstacles in the maps, and the cleaned area."""

import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pkg = types.ModuleType("glow_vacuum_map")
pkg.__path__ = [os.path.join(ROOT, "custom_components", "glow_vacuum_map")]
sys.modules["glow_vacuum_map"] = pkg
from glow_vacuum_map import mapdata, roborock  # noqa: E402


def test_labels():
    assert mapdata.obstacle_label("cable") == "Kabel"
    assert mapdata.obstacle_label("SOCK") == "Sok"
    assert mapdata.obstacle_label("pet_waste") == "Efterladenskaber"
    assert mapdata.obstacle_label(142) == "Forhindring"


def test_find_in_json():
    js = {"ai_obstacle": [["1200", "-340", "131", "80"], [10, 20]], "other": [1, 2]}
    obs = mapdata.find_obstacles(js)
    assert obs[0]["x"] == 1200 and obs[0]["y"] == -340 and len(obs) == 2
    assert mapdata.find_obstacles({"obstacles": [{"x": 5, "y": 6, "type": "shoe"}]})[0]["label"] == "Sko"


def test_roborock_block():
    w, h = 20, 20
    px = bytes([(1 << 3) | 7] * (w * h))
    raw = roborock.build_for_tests(w, h, 500, 500, px, (25600, 25600, 0), (25500, 25500, 0), obstacles=[(25700, 25800, 0), (25900, 25600, 2)])
    m = roborock.parse_roborock(raw)
    assert [(o["x"], o["y"], o["label"]) for o in m.obstacles] == [(25700, 25800, "Kabel"), (25900, 25600, "Sko")], m.obstacles


def test_area():
    # 2 m straight with 0.3 m width ≈ 0.6 m² (+ the round ends)
    a = mapdata.path_area_m2([[0, 0], [2000, 0]])
    assert 0.6 <= a <= 0.85, a  # 50 mm cells round up a little
    # going back over the same line adds nothing
    assert mapdata.path_area_m2([[0, 0], [2000, 0], [0, 0]]) == a
    assert mapdata.path_area_m2([[0, 0]]) == 0


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
