"""Dreame (and MOVA / Trouver) vacuum maps.

Two sources end up here:

* the raw map file from the cloud (Xiaomi Home accounts): url-safe base64,
  maybe AES-CBC encrypted, zlib-compressed; a 27-byte header, a pixel grid and
  a JSON tail with rooms, path and zones;
* the map object of the "Dreame Vacuum" integration (Tasshack), for robots in
  the Dreamehome / MOVAhome apps, whose cloud this integration does not talk to.

Both become the same VacuumMap the card and Glow Floorplan use.

Pixel layouts and the per-model AES IVs follow Tasshack/dreame-vacuum (MIT)
and vacuum-map-parser-dreame (Apache-2.0). No Home Assistant imports.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import struct
import zlib
from functools import lru_cache
from typing import Any

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from .mapdata import C_FLOOR, C_ROOM0, C_WALL, ROOM_COLORS, Room, VacuumMap, _simplify, find_obstacles, make_obstacle

_LOGGER = logging.getLogger(__name__)

HEADER_SIZE = 27
FRAME_I = 73  # "I"
SEG_FLOOR = 254
SEG_WALL = 255

ROOM_TYPES = {
    1: "Living Room", 2: "Primary Bedroom", 3: "Study", 4: "Kitchen", 5: "Dining Hall", 6: "Bathroom",
    7: "Balcony", 8: "Corridor", 9: "Utility Room", 10: "Closet", 11: "Meeting Room", 12: "Office",
    13: "Fitness Area", 14: "Recreation Area", 15: "Secondary Bedroom",
}

# HA-free status values (siid 2 piid 1) in which the robot moves.
ACTIVE_STATES = (1, 5, 7, 10, 11, 12, 15, 17, 18, 23, 25, 27, 28, 31, 37, 38)


@lru_cache(maxsize=1)
def _keys() -> dict[str, str]:
    with open(os.path.join(os.path.dirname(__file__), "dreame_keys.json"), encoding="utf-8") as f:
        return json.load(f)


def model_iv(model: str) -> str | None:
    return _keys().get(model.rsplit(".", 1)[-1])


# --------------------------------------------------------------------------- raw file


def decode_raw(data: bytes | str, model: str, key: str | None = None) -> bytes:
    """Map file / inline map string -> decompressed binary map."""
    text = data.decode("utf-8", "ignore") if isinstance(data, (bytes, bytearray)) else str(data)
    text = text.strip().strip('"')
    if "," in text and key is None:
        text, key = text.split(",", 1)
    raw = base64.b64decode(text.replace("_", "/").replace("-", "+") + "===")
    iv = model_iv(model)
    if key and iv:
        k = hashlib.sha256(key.encode()).hexdigest()[0:32].encode("utf8")
        dec = Cipher(algorithms.AES(k), modes.CBC(iv.encode("utf8"))).decryptor()
        raw = dec.update(raw) + dec.finalize()
    return zlib.decompress(raw)


def encode_for_tests(binary: bytes, model: str, key: str | None = None) -> str:
    data = zlib.compress(binary)
    iv = model_iv(model)
    if key and iv:
        data += b"\x00" * (-len(data) % 16)  # zero padding, as the robots do
        k = hashlib.sha256(key.encode()).hexdigest()[0:32].encode("utf8")
        enc = Cipher(algorithms.AES(k), modes.CBC(iv.encode("utf8"))).encryptor()
        data = enc.update(data) + enc.finalize()
    return base64.b64encode(data).decode().replace("/", "_").replace("+", "-")


def _i16(b: bytes, o: int) -> int:
    return struct.unpack_from("<h", b, o)[0]


def parse_binary(raw: bytes) -> VacuumMap:
    if len(raw) < HEADER_SIZE:
        raise ValueError("Dreame map too short")
    map_id = _i16(raw, 0)
    frame = raw[4]
    if frame != FRAME_I:
        raise ValueError(f"Dreame frame type {chr(frame)!r} is not a full map")
    robot = {"x": _i16(raw, 5), "y": _i16(raw, 7), "a": _i16(raw, 9)}
    charger = {"x": _i16(raw, 11), "y": _i16(raw, 13), "a": _i16(raw, 15)}
    grid = _i16(raw, 17) or 50
    w, h = _i16(raw, 19), _i16(raw, 21)
    left, top = _i16(raw, 23), _i16(raw, 25)
    if w <= 0 or h <= 0 or len(raw) < HEADER_SIZE + w * h:
        raise ValueError("Dreame map has no image")
    pixels = raw[HEADER_SIZE : HEADER_SIZE + w * h]
    tail = raw[HEADER_SIZE + w * h :]
    try:
        js = json.loads(tail.decode("utf-8")) if tail else {}
    except ValueError:
        js = {}

    seg = None
    # Saved map with rooms inside ("rism"): rooms and walls come from there.
    if js.get("rism") and js.get("ris") == 2:
        try:
            inner = parse_binary_inner(decode_raw(js["rism"], "", None))
            seg, w, h, grid, left, top, js_inner = inner
            for k in ("seg_inf", "vw"):
                js.setdefault(k, js_inner.get(k))
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("rism decode failed: %s", err)
    if seg is None:
        seg = classify(pixels, js)

    m = build_map(w, h, grid, (left, top), seg, names_from_seg_inf(js.get("seg_inf")), map_id)
    if not (robot["x"] == 0 and robot["y"] == 0):
        m.robot = robot
    m.charger = charger
    m.path = _path(js.get("tr"), grid)
    vw = js.get("vw") or {}
    m.no_go = [_rect(r) for r in vw.get("rect") or [] if len(r) >= 4]
    m.no_mop = [_rect(r) for r in vw.get("mop") or [] if len(r) >= 4]
    m.walls = [[float(v) for v in l[:4]] for l in vw.get("line") or [] if len(l) >= 4]
    m.obstacles = find_obstacles(js)
    m.stats = {"format": "dreame", "keys": sorted(js.keys()), "frame": "I"}
    m.version = hashlib.sha1(raw).hexdigest()[:12]
    return m


def parse_binary_inner(raw: bytes):
    """A rism map: px & 0x3F = room, bit 7 = wall."""
    w, h = _i16(raw, 19), _i16(raw, 21)
    grid = _i16(raw, 17) or 50
    left, top = _i16(raw, 23), _i16(raw, 25)
    pixels = raw[HEADER_SIZE : HEADER_SIZE + w * h]
    try:
        js = json.loads(raw[HEADER_SIZE + w * h :].decode("utf-8"))
    except ValueError:
        js = {}
    seg = bytearray(w * h)
    for i, px in enumerate(pixels):
        if px >> 7:
            seg[i] = SEG_WALL
        elif px & 0x3F:
            seg[i] = px & 0x3F
    return seg, w, h, grid, left, top, js


def classify(pixels: bytes, js: dict) -> bytearray:
    """Pixel byte -> 0 outside, 1..63 room, SEG_FLOOR, SEG_WALL."""
    seg = bytearray(len(pixels))
    v3 = any(k in js for k in ("saveMapId", "cover", "diff", "curtain"))
    if v3:
        for i, px in enumerate(pixels):
            if not px:
                continue
            s, wall = px & 0x1F, (px >> 5) & 0x03
            if s == 0:
                continue
            if s == 31:
                seg[i] = SEG_WALL if wall else SEG_FLOOR
            elif wall and wall != 3:
                seg[i] = SEG_WALL
            else:
                seg[i] = s
        return seg
    ris = js.get("ris")
    if ris in (0, 1) and not js.get("fsm"):
        for i, px in enumerate(pixels):
            s = px & 0x3F
            if s == 2:
                seg[i] = SEG_WALL
            elif s in (1, 3):
                seg[i] = SEG_FLOOR
        return seg
    # Live frame (default): px >> 2 = room 1..60, 61 unknown, 62 floor, 63 wall; else px & 3: 1 floor, 2 wall.
    for i, px in enumerate(pixels):
        if not px:
            continue
        s = px >> 2
        if 0 < s < 61:
            seg[i] = s
        elif s == 63:
            seg[i] = SEG_WALL
        elif s in (61, 62):
            seg[i] = SEG_FLOOR
        else:
            t = px & 0x03
            seg[i] = SEG_WALL if t == 2 else SEG_FLOOR if t in (1, 3) else 0
    return seg


def names_from_seg_inf(seg_inf: Any) -> dict[int, dict]:
    out: dict[int, dict] = {}
    if not isinstance(seg_inf, dict):
        return out
    for k, v in seg_inf.items():
        try:
            sid = int(k)
        except (TypeError, ValueError):
            continue
        name = None
        if isinstance(v, dict):
            if v.get("name"):
                try:
                    name = base64.b64decode(v["name"]).decode("utf-8")
                except Exception:  # noqa: BLE001
                    name = str(v["name"])
            elif v.get("type") in ROOM_TYPES:
                name = ROOM_TYPES[v["type"]] + (f" {v['index'] + 1}" if v.get("index") else "")
        if name:
            out[sid] = {"name": name}
    return out


_PATH = re.compile(r"(?P<op>[SLMWl])(?P<x>-?\d+),(?P<y>-?\d+)")


def _path(tr: Any, grid: float) -> list[list[float]]:
    if not isinstance(tr, str):
        return []
    pts: list[list[float]] = []
    x = y = 0
    for m in _PATH.finditer(tr):
        dx, dy = int(m["x"]), int(m["y"])
        if m["op"] == "S":
            x, y = dx, dy
        else:
            x, y = x + dx, y + dy
        pts.append([x, y])
    return [[round(p[0]), round(p[1])] for p in _simplify(pts, grid * 0.6)][-4000:] if pts else []


def _rect(r: list) -> list[float]:
    x0, x1 = sorted((float(r[0]), float(r[2])))
    y0, y1 = sorted((float(r[1]), float(r[3])))
    return [x0, y0, x1, y0, x1, y1, x0, y1]


# --------------------------------------------------------------------------- common builder


def build_map(
    w: int, h: int, res: float, origin: tuple[float, float], seg: bytes, names: dict[int, dict], map_id: int = 0
) -> VacuumMap:
    """Room-segment grid (row 0 = lowest y) -> VacuumMap."""
    counts: dict[int, int] = {}
    sums: dict[int, list[float]] = {}
    boxes: dict[int, list[int]] = {}
    for i, s in enumerate(seg):
        if 0 < s < SEG_FLOOR:
            x, y = i % w, i // w
            counts[s] = counts.get(s, 0) + 1
            a = sums.setdefault(s, [0.0, 0.0])
            a[0] += x
            a[1] += y
            b = boxes.get(s)
            if b is None:
                boxes[s] = [x, y, x, y]
            else:
                if x < b[0]: b[0] = x
                if y < b[1]: b[1] = y
                if x > b[2]: b[2] = x
                if y > b[3]: b[3] = y
    min_cells = max(4, int(300_000 / (res * res)))
    rooms: list[Room] = []
    cls_of: dict[int, int] = {}
    ox, oy = origin
    for k, s in enumerate(sorted(x for x, n in counts.items() if n >= min_cells)):
        n, b = counts[s], boxes[s]
        info = names.get(s, {})
        r = Room(id=s, grid_id=s, name=info.get("name") or f"Room {s}", index=k, color=ROOM_COLORS[k % len(ROOM_COLORS)], cells=n)
        r.bbox = [ox + b[0] * res, oy + b[1] * res, ox + (b[2] + 1) * res, oy + (b[3] + 1) * res]
        r.center = [ox + (sums[s][0] / n + 0.5) * res, oy + (sums[s][1] / n + 0.5) * res]
        if info.get("label"):
            r.label = list(info["label"])
        rooms.append(r)
        cls_of[s] = C_ROOM0 + k
    classes = bytearray(w * h)
    for i, s in enumerate(seg):
        if s == 0:
            continue
        if s == SEG_WALL:
            classes[i] = C_WALL
        elif s == SEG_FLOOR:
            classes[i] = C_FLOOR
        else:
            classes[i] = cls_of.get(s, C_FLOOR)
    return VacuumMap(width=w, height=h, resolution=float(res), origin=(float(ox), float(oy)), classes=classes,
                     rooms=rooms, map_id=int(map_id or 0))


# --------------------------------------------------------------------------- Tasshack bridge


def _get(o: Any, *names: str, default=None):
    for n in names:
        v = getattr(o, n, None)
        if v is not None:
            return v
    return default


def from_tasshack(md: Any) -> VacuumMap:
    """The MapData object of the Dreame Vacuum integration -> VacuumMap.

    pixel_type is a numpy array indexed [x, y]: 0 outside, 1..63 room,
    100+room room edge (wall), 200+room room, 249/250/252..254 floor, 251/255 wall.
    """
    dims = md.dimensions
    pt = md.pixel_type
    if dims is None or pt is None:
        raise ValueError("Dreame Vacuum has no map yet")
    w, h = int(dims.width), int(dims.height)
    raw = pt.T.tobytes() if hasattr(pt, "T") else bytes(pt)
    seg = bytearray(w * h)
    for i, v in enumerate(raw[: w * h]):
        if v == 0:
            continue
        if 1 <= v <= 63:
            seg[i] = v
        elif 100 < v < 164:
            seg[i] = SEG_WALL
        elif 200 < v < 248:
            seg[i] = v - 200
        elif v in (251, 255):
            seg[i] = SEG_WALL
        else:
            seg[i] = SEG_FLOOR
    names: dict[int, dict] = {}
    for sid, s in (md.segments or {}).items():
        nm = _get(s, "name", "custom_name")
        info: dict = {"name": str(nm)} if nm else {}
        if getattr(s, "x", None) is not None and getattr(s, "y", None) is not None:
            info["label"] = (float(s.x), float(s.y))
        names[int(sid)] = info
    left = float(_get(dims, "original_left", "left", default=0))
    top = float(_get(dims, "original_top", "top", default=0))
    m = build_map(w, h, float(dims.grid_size), (left, top), seg, names, _get(md, "map_id", default=0))
    rp, cp = md.robot_position, md.charger_position
    if rp is not None:
        m.robot = {"x": round(rp.x), "y": round(rp.y), "a": round(float(rp.a or 0), 1)}
    if cp is not None:
        m.charger = {"x": round(cp.x), "y": round(cp.y), "a": round(float(cp.a or 0), 1)}
    pts = [[p.x, p.y] for p in (md.path or []) if getattr(p, "x", None) is not None]
    m.path = [[round(a), round(b)] for a, b in _simplify(pts, m.resolution * 0.6)][-4000:] if pts else []
    for attr, target in (("no_go_areas", m.no_go), ("no_mopping_areas", m.no_mop)):
        for a in getattr(md, attr, None) or []:
            try:
                target.append([float(a.x0), float(a.y0), float(a.x1), float(a.y1), float(a.x2), float(a.y2), float(a.x3), float(a.y3)])
            except (AttributeError, TypeError):
                pass
    for ln in getattr(md, "virtual_walls", None) or []:
        try:
            m.walls.append([float(ln.x0), float(ln.y0), float(ln.x1), float(ln.y1)])
        except (AttributeError, TypeError):
            pass
    obs = getattr(md, "obstacles", None) or {}
    for o in (obs.values() if isinstance(obs, dict) else obs):
        t = getattr(o, "type", None)
        ob = make_obstacle(getattr(o, "x", None), getattr(o, "y", None), getattr(t, "name", t))
        if ob:
            m.obstacles.append(ob)
    m.stats = {"format": "dreame-vacuum-integration"}
    m.version = hashlib.sha1(bytes(seg) + json.dumps([m.robot, len(m.path)]).encode()).hexdigest()[:12]
    return m
