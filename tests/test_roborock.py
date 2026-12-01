"""Run: python3 tests/test_roborock.py — Roborock map files."""

import base64
import json
import os
import sys
import types
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(__file__))
pkg = types.ModuleType("glow_vacuum_map")
pkg.__path__ = [os.path.join(ROOT, "custom_components", "glow_vacuum_map")]
sys.modules["glow_vacuum_map"] = pkg
from glow_vacuum_map import mapdata, roborock  # noqa: E402
import sample_map  # noqa: E402

SHIFT = 25600  # Roborock coordinates are all positive


def build():
    p = sample_map.build_payload()
    px = zlib.decompress(base64.b64decode(p["map_data"]))
    w, h = p["width"], p["height"]
    g2seg = {e["grid_id"]: i + 1 for i, e in enumerate(p["map_room_info"])}
    names = {i + 1: (sample_map.VAC_NAMES[n][1] or n) for i, n in enumerate(sample_map.PLAN_ROOMS)}
    out = bytearray()
    for v in px[: w * h]:
        out.append(0 if v == 0 else 1 if v == 255 else (g2seg[v] << 3) | 7)
    left, top = (p["origin_x"] + SHIFT) // 50, (p["origin_y"] + SHIFT) // 50
    r = (p["position"]["x"] + SHIFT, p["position"]["y"] + SHIFT, -30)
    c = (p["pile_x"] + SHIFT, p["pile_y"] + SHIFT, 90)
    path = [(r[0] + i * 40, r[1] + (i % 5) * 30) for i in range(30)]
    nogo = [[r[0], r[1], r[0] + 500, r[1], r[0] + 500, r[1] + 500, r[0], r[1] + 500]]
    raw = roborock.build_for_tests(w, h, top, left, bytes(out), r, c, path, nogo)
    return p, raw, names


def test_parse():
    p, raw, names = build()
    m = roborock.parse_roborock(raw, names)
    got = sorted(x.name for x in m.rooms)
    assert len(m.rooms) == 8, got
    assert "Kitchen" in got and "Living room" in got
    assert m.robot["a"] == -30 and m.charger["a"] == 90
    assert m.room_at(m.robot["x"], m.robot["y"]).name == "Living room"
    assert len(m.path) >= 2 and len(m.no_go) == 1
    # Same house as the Xiaomi parser: same room centres (shifted)
    x = mapdata.parse_payload(p, {})
    cx = sorted(round(r.center[0]) + SHIFT for r in x.rooms)
    cr = sorted(round(r.center[0]) for r in m.rooms)
    assert all(abs(a - b) <= 1 for a, b in zip(cx, cr)), (cx, cr)
    assert len(json.dumps(m.to_card())) < 120_000


def test_unnamed_and_uncompressed():
    p, raw, names = build()
    import gzip
    m = roborock.parse_roborock(gzip.decompress(raw), {})
    assert all(r.name.startswith("Room ") for r in m.rooms)


def test_room_names_from_mapping():
    home = {"101": "Køkken", "102": "Stue"}
    assert roborock.room_names_from_mapping([[16, "101", 14], [17, 102]], home) == {16: "Køkken", 17: "Stue"}
    assert roborock.room_names_from_mapping([16, "101"], home) == {16: "Køkken"}
    assert roborock.room_names_from_mapping(None, home) == {}


def test_not_a_map():
    try:
        roborock.parse_roborock(b"hello world, not a map at all")
    except ValueError:
        return
    raise AssertionError("should fail")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
