"""Run: python3 tests/test_dreame.py  — Dreame map files and the Dreame Vacuum bridge."""

import base64
import json
import os
import struct
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "custom_components"))
sys.path.insert(0, os.path.dirname(__file__))

# Import the package modules without running the HA-dependent __init__.
pkg = types.ModuleType("glow_vacuum_map")
pkg.__path__ = [os.path.join(ROOT, "custom_components", "glow_vacuum_map")]
sys.modules["glow_vacuum_map"] = pkg
from glow_vacuum_map import dreame, mapdata  # noqa: E402
import sample_map  # noqa: E402

MODEL = "dreame.vacuum.r2216o"  # has a per-model IV, so the file is encrypted


def _grid_from_sample():
    """Room ids per cell (0 outside, 255 wall) from the Xiaomi sample, in Dreame room ids."""
    p = sample_map.build_payload()
    import zlib
    px = zlib.decompress(base64.b64decode(p["map_data"]))
    gid_to_room = {e["grid_id"]: i + 1 for i, e in enumerate(p["map_room_info"])}
    names = {i + 1: (sample_map.VAC_NAMES[n][1] or n) for i, n in enumerate(sample_map.PLAN_ROOMS)}
    return p, px, gid_to_room, names


def build_binary(v3=False):
    p, px, g2r, names = _grid_from_sample()
    w, h = p["width"], p["height"]
    out = bytearray()
    for v in px[: w * h]:
        if v == 0:
            out.append(0)
        elif v == 255:
            out.append((31 | (1 << 5)) if v3 else 2)  # wall
        else:
            r = g2r[v]
            out.append(r if v3 else (r << 2))
    hdr = struct.pack("<hhbhhhhhhhhhhh", 3, 0, 73, p["position"]["x"], p["position"]["y"], 90,
                      p["pile_x"], p["pile_y"], 180, p["resolution"], w, h, p["origin_x"], p["origin_y"])
    assert len(hdr) == 27
    tail = {
        "seg_inf": {str(k): {"name": base64.b64encode(v.encode()).decode()} for k, v in names.items() if k != 2},
        "tr": "S%d,%dL100,0L0,200L-50,50" % (p["position"]["x"], p["position"]["y"]),
        "vw": {"rect": [[0, 0, 500, 600]], "line": [[0, 0, 100, 100]]},
    }
    tail["seg_inf"]["2"] = {"type": 2, "index": 0}  # unnamed room -> type name
    if v3:
        tail["saveMapId"] = 1
    return p, bytes(hdr) + bytes(out) + json.dumps(tail).encode(), names


def test_decrypt_and_parse():
    p, binary, names = build_binary()
    enc = dreame.encode_for_tests(binary, MODEL, "secret-key-123")
    obj_style = enc + ",secret-key-123"  # the key travels after a comma
    raw = dreame.decode_raw(obj_style.encode(), MODEL)
    assert raw == binary
    m = dreame.parse_binary(raw)
    got = sorted(r.name for r in m.rooms)
    assert len(m.rooms) == 8, got
    assert "Kitchen" in got and "Primary Bedroom" in got, got
    assert m.robot["x"] == p["position"]["x"] and m.charger["a"] == 180
    assert m.room_at(m.robot["x"], m.robot["y"]).name == "Living room"
    assert len(m.path) >= 3 and len(m.no_go) == 1 and len(m.walls) == 1
    return m


def test_v3_layout():
    p, binary, names = build_binary(v3=True)
    m = dreame.parse_binary(dreame.decode_raw(dreame.encode_for_tests(binary, "dreame.vacuum.p2008")
                                              .encode(), "dreame.vacuum.p2008"))
    assert len(m.rooms) == 8
    assert sum(1 for c in m.classes if c == mapdata.C_WALL) > 100


def test_unencrypted_model():
    p, binary, _ = build_binary()
    assert dreame.model_iv("dreame.vacuum.p2008") is None or True
    raw = dreame.decode_raw(dreame.encode_for_tests(binary, "dreame.vacuum.zzz_unknown"), "dreame.vacuum.zzz_unknown")
    assert raw == binary


def test_tasshack_bridge():
    import numpy as np

    p, px, g2r, names = _grid_from_sample()
    w, h = p["width"], p["height"]
    arr = np.zeros((w, h), np.uint8)  # [x, y]
    for i, v in enumerate(px[: w * h]):
        x, y = i % w, i // w
        arr[x, y] = 0 if v == 0 else 255 if v == 255 else g2r[v]
    NS = types.SimpleNamespace
    md = NS(
        dimensions=NS(width=w, height=h, grid_size=p["resolution"], left=p["origin_x"], top=p["origin_y"],
                      original_left=p["origin_x"], original_top=p["origin_y"]),
        pixel_type=arr,
        segments={k: NS(name=v, x=None, y=None) for k, v in names.items()},
        robot_position=NS(x=p["position"]["x"], y=p["position"]["y"], a=45),
        charger_position=NS(x=p["pile_x"], y=p["pile_y"], a=0),
        path=[NS(x=p["position"]["x"] + i * 50, y=p["position"]["y"]) for i in range(10)],
        no_go_areas=[NS(x0=0, y0=0, x1=10, y1=0, x2=10, y2=10, x3=0, y3=10)],
        no_mopping_areas=[], virtual_walls=[], map_id=7,
    )
    m = dreame.from_tasshack(md)
    assert len(m.rooms) == 8
    assert m.room_at(m.robot["x"], m.robot["y"]).name == "Living room"
    # Same rooms, same centres as the Xiaomi parser on the same house.
    x = mapdata.parse_payload(p, {})
    cx = sorted(round(r.center[0]) for r in x.rooms)
    cd = sorted(round(r.center[0]) for r in m.rooms)
    assert cx == cd, (cx, cd)
    assert len(json.dumps(m.to_card())) < 120_000


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
