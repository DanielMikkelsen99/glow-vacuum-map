"""Roborock vacuum maps (the "RRMap" binary format).

Two sources:

* the map file from the Xiaomi cloud, for Roborock robots in the Xiaomi Home
  app (gzip-compressed);
* the raw map the built-in Home Assistant Roborock integration already holds,
  for robots in the Roborock app.

Block layout follows vacuum-map-parser-roborock (Apache-2.0, Piotr Machowski);
this is an independent implementation. No Home Assistant imports.
"""

from __future__ import annotations

import gzip
import hashlib
import struct
from typing import Any

from .dreame import SEG_FLOOR, SEG_WALL, build_map
from .mapdata import ROBOROCK_OBSTACLES, VacuumMap, _simplify, make_obstacle

PIXEL_MM = 50  # Roborock map pixels are always 5 cm

B_CHARGER, B_IMAGE, B_PATH, B_ROBOT, B_NO_GO, B_WALLS, B_NO_MOP, B_SUBMAP = 1, 2, 3, 8, 9, 10, 12, 17
B_OBSTACLES, B_OBSTACLES_PHOTO = 13, 15  # the "ignored" variants (14, 16) are left out

# Status codes (get_status -> state) in which the robot moves.
ACTIVE_STATES = (1, 4, 5, 6, 7, 11, 15, 16, 17, 18, 26)


# ---------------------------------------------------------------- Home Assistant's Roborock integration
# Duck-typed, so this file keeps no Home Assistant imports. Home Assistant has changed the
# shape of the Roborock entry's runtime_data several times:
#   * 2024-2025: a dataclass with a `v1` list (and `a01`);
#   * 2025.10+: RoborockCoordinators, a registry keyed by DUID with `v1`, `a01`,
#     `b01_q7`, `b01_q10` properties and `values()`.
# Only v1 robots carry the map (properties_api); Q7/Q10 (B01) and Dyad/Zeo (A01) do not.


def all_coordinators(runtime_data: Any) -> list:
    """Every device coordinator in a Roborock entry's runtime_data, whatever its shape."""
    if runtime_data is None:
        return []
    values = getattr(runtime_data, "values", None)
    if callable(values):
        try:
            return list(values())
        except Exception:  # noqa: BLE001
            pass
    out: list = []
    for name in ("v1", "a01", "b01", "b01_q7", "b01_q10"):
        try:
            out.extend(getattr(runtime_data, name, None) or [])
        except Exception:  # noqa: BLE001
            continue
    if not out and isinstance(runtime_data, (list, tuple)):
        out = list(runtime_data)
    return out


def map_coordinators(runtime_data: Any) -> list:
    """The coordinators that can deliver a map: those with a properties_api (v1 robots)."""
    return [c for c in all_coordinators(runtime_data) if getattr(c, "properties_api", None) is not None]


def coordinator_duid(c: Any) -> str | None:
    duid = getattr(c, "duid", None)
    if duid is None:
        dev = getattr(c, "device", None) or getattr(c, "_device", None)
        duid = getattr(dev, "duid", None)
    return str(duid) if duid else None


def coordinator_label(c: Any) -> tuple[str, str]:
    """(name, model) of a coordinator's robot, as well as it can be told."""
    dev = getattr(c, "device", None) or getattr(c, "_device", None)
    info = getattr(c, "device_info", None) or {}
    get = info.get if isinstance(info, dict) else (lambda *_: None)
    name = getattr(dev, "name", None) or get("name") or coordinator_duid(c) or "Roborock"
    product = getattr(dev, "product", None)
    model = getattr(product, "model", None) or get("model") or "roborock.vacuum"
    return str(name), str(model)


def _u16(b: bytes, o: int) -> int:
    return struct.unpack_from("<H", b, o)[0]


def _i16(b: bytes, o: int) -> int:
    return struct.unpack_from("<h", b, o)[0]


def _u32(b: bytes, o: int) -> int:
    return struct.unpack_from("<I", b, o)[0]


def unpack(data: bytes) -> bytes:
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def _position(data: bytes) -> dict:
    x, y = _u32(data, 0), _u32(data, 4)
    a = 0
    if len(data) > 8:
        a = _u32(data, 8)
        if a > 0xFF:
            a = (a & 0xFF) - 256
    return {"x": x, "y": y, "a": a}


def parse_roborock(raw: bytes, names: dict[int, str] | None = None) -> VacuumMap:
    raw = unpack(raw)
    if len(raw) < 0x14 or raw[0:2] != b"rr":
        raise ValueError("Not a Roborock map")
    pos = _u16(raw, 0x02)
    map_index = _u32(raw, 0x0C) if len(raw) >= 0x10 else 0
    charger = robot = None
    image = None
    path: list[list[float]] = []
    no_go: list[list[float]] = []
    no_mop: list[list[float]] = []
    walls: list[list[float]] = []
    obstacles: list[dict] = []
    removed: set[int] = set()
    while pos + 8 <= len(raw):
        btype = _u16(raw, pos)
        hlen = _u16(raw, pos + 2)
        dlen = _u32(raw, pos + 4)
        header = raw[pos : pos + hlen]
        data = raw[pos + hlen : pos + hlen + dlen]
        if btype == B_CHARGER:
            charger = _position(data)
        elif btype == B_ROBOT:
            robot = _position(data)
        elif btype == B_IMAGE:
            image = (
                _u32(header, hlen - 16),  # top (pixels)
                _u32(header, hlen - 12),  # left
                _u32(header, hlen - 8),  # height
                _u32(header, hlen - 4),  # width
                data,
            )
        elif btype == B_PATH:
            n = _u32(header, 0x04)
            start = pos + 0x14
            path = [[_i16(raw, p), _i16(raw, p + 2)] for p in range(start, start + n, 4)]
        elif btype in (B_NO_GO, B_NO_MOP):
            count = _u16(header, 0x08)
            target = no_go if btype == B_NO_GO else no_mop
            for o in range(0, count * 16, 16):
                target.append([float(_i16(data, o + k)) for k in range(0, 16, 2)])
        elif btype == B_WALLS:
            count = _u16(header, 0x08)
            for o in range(0, count * 8, 8):
                walls.append([float(_i16(data, o + k)) for k in range(0, 8, 2)])
        elif btype in (B_OBSTACLES, B_OBSTACLES_PHOTO):
            count = _u16(header, 0x08) if hlen >= 0x0A else 0
            size = dlen // count if count else 0
            for o in range(0, count * size, size) if size >= 4 else []:
                kind = _i16(data, o + 4) if size >= 6 else None
                ob = make_obstacle(_i16(data, o), _i16(data, o + 2), ROBOROCK_OBSTACLES.get(kind, kind))
                if ob:
                    obstacles.append(ob)
        elif btype == B_SUBMAP:
            removed = {i for i, v in enumerate(data) if v & (8 | 16)}
        if hlen == 0 and dlen == 0:
            break
        pos = pos + dlen + raw[pos + 2]  # the header length byte, as the robot counts it

    if image is None:
        raise ValueError("Roborock map has no image")
    top, left, h, w, pixels = image
    seg = bytearray(w * h)
    for i, px in enumerate(pixels[: w * h]):
        if px == 0 or i in removed:
            continue
        if px == 1:
            seg[i] = SEG_WALL
        elif px in (0xFF, 0x07):
            seg[i] = SEG_FLOOR
        else:
            kind = px & 0x07
            if kind == 7:
                seg[i] = px >> 3 or SEG_FLOOR
            elif kind in (0, 1):
                seg[i] = SEG_WALL
            else:
                seg[i] = SEG_FLOOR
    info = {k: {"name": v} for k, v in (names or {}).items() if v}
    m = build_map(w, h, PIXEL_MM, (left * PIXEL_MM, top * PIXEL_MM), seg, info, map_index)
    m.robot = robot
    m.charger = charger
    if path:
        m.path = [[round(a), round(b)] for a, b in _simplify(path, PIXEL_MM * 0.6)][-4000:]
    m.no_go, m.no_mop, m.walls, m.obstacles = no_go, no_mop, walls, obstacles[:200]
    m.stats = {"format": "roborock", "size": [w, h]}
    m.version = hashlib.sha1(raw).hexdigest()[:12]
    return m


def build_for_tests(w: int, h: int, top: int, left: int, pixels: bytes, robot: tuple, charger: tuple,
                    path: list[tuple[int, int]] | None = None, no_go: list[list[int]] | None = None,
                    obstacles: list[tuple[int, int, int]] | None = None) -> bytes:
    """A minimal RRMap file, for the tests."""
    blocks = b""

    def block(btype: int, header_extra: bytes, data: bytes) -> bytes:
        hlen = 8 + len(header_extra)
        return struct.pack("<HHI", btype, hlen, len(data)) + header_extra + data

    blocks += block(B_CHARGER, b"", struct.pack("<III", charger[0], charger[1], charger[2] & 0xFFFFFFFF))
    img_hdr = struct.pack("<IIII", top, left, h, w)
    blocks += block(B_IMAGE, struct.pack("<I", 0) + img_hdr, pixels)
    if path:
        pts = b"".join(struct.pack("<hh", x, y) for x, y in path)
        hdr = struct.pack("<HHIIII", B_PATH, 0x14, len(pts), len(path), 4, 0)
        blocks += hdr + pts
    if no_go:
        data = b"".join(struct.pack("<8h", *a) for a in no_go)
        blocks += block(B_NO_GO, struct.pack("<H", len(no_go)) + b"\x00\x00", data)
    if obstacles:
        data = b"".join(struct.pack("<hhhhh", x, y, t, 9, 10) for x, y, t in obstacles)
        blocks += block(B_OBSTACLES, struct.pack("<H", len(obstacles)) + b"\x00\x00", data)
    blocks += block(B_ROBOT, b"", struct.pack("<III", robot[0], robot[1], robot[2] & 0xFFFFFFFF))
    head = b"rr" + struct.pack("<HIHHII", 0x14, len(blocks), 1, 0, 7, 1)
    return gzip.compress(head + blocks)


def room_names_from_mapping(mapping: Any, home_rooms: dict[str, str]) -> dict[int, str]:
    """get_room_mapping ([[segment, room_id, ...], ...]) + the home's room list -> {segment: name}."""
    out: dict[int, str] = {}
    if not isinstance(mapping, list):
        return out
    pairs = [mapping] if mapping and not isinstance(mapping[0], list) else mapping
    for p in pairs:
        try:
            seg, rid = int(p[0]), str(p[1])
        except (TypeError, ValueError, IndexError):
            continue
        if rid in home_rooms:
            out[seg] = home_rooms[rid]
    return out
