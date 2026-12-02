"""Decrypting and parsing the map files of Xiaomi's own vacuums (xiaomi.vacuum.*).

No Home Assistant imports here, so the module can be tested on its own.

The robot uploads its map to the Xiaomi cloud as an object named
``<user id>/<device id>/<n>``. The file is AES-128-CBC encrypted with a key
derived from the model name and device id, then zlib-compressed JSON. The JSON
holds a pixel grid (base64 + zlib) and the rooms, dock, robot pose, path and
restricted zones in millimetres.

Pixel values in the grid: 0 = unknown/outside, 1-2 = floor not in a room,
3-63 = room (grid id), above 63 = wall. Row 0 of the grid is the lowest y.

Decryption follows the method found by the authors of vacuum-map-parser-xiaomi
(Apache-2.0); this is an independent implementation on `cryptography`.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import math
import struct
import zlib
from dataclasses import dataclass, field
from typing import Any

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

_LOGGER = logging.getLogger(__name__)

IV = b"ABCDEF1234123412"

# Classes in the compact grid sent to the card.
C_OUT = 0
C_FLOOR = 1
C_WALL = 2
C_ROOM0 = 3  # room k (0-based, in `rooms` order) is C_ROOM0 + k

ROOM_COLORS = [
    (122, 171, 255), (255, 176, 120), (128, 214, 160), (240, 140, 170),
    (190, 160, 255), (255, 214, 110), (110, 210, 220), (230, 160, 110),
    (170, 200, 120), (255, 150, 140), (150, 180, 220), (210, 170, 220),
]


# --------------------------------------------------------------------------- crypto


def model_key(model: str) -> str:
    return model.replace("xiaomi", "mi")


def derive_key(model: str, did: str) -> bytes:
    mk = model_key(model).encode("latin1")
    padder = padding.PKCS7(128).padder()
    plain = padder.update((model_key(model) + str(did)).encode("latin1")) + padder.finalize()
    enc = Cipher(algorithms.AES(mk), modes.CBC(IV)).encryptor()
    ct = enc.update(plain) + enc.finalize()
    return hashlib.md5(ct).digest()


def _aes_decrypt(data: bytes, key: bytes) -> bytes:
    dec = Cipher(algorithms.AES(key), modes.CBC(IV)).decryptor()
    out = dec.update(data) + dec.finalize()
    unpad = padding.PKCS7(128).unpadder()
    return unpad.update(out) + unpad.finalize()


def encrypt_for_tests(payload: dict, model: str, did: str) -> bytes:
    """Inverse of decrypt_map(), used by the tests."""
    key = derive_key(model, did)
    padder = padding.PKCS7(128).padder()
    raw = zlib.compress(json.dumps(payload).encode())
    data = padder.update(raw) + padder.finalize()
    enc = Cipher(algorithms.AES(key), modes.CBC(IV)).encryptor()
    return enc.update(data) + enc.finalize()


def _json_or_none(data: bytes) -> dict | None:
    try:
        j = json.loads(data)
        return j if isinstance(j, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def decrypt_map(raw: bytes, model: str, did: str) -> dict:
    """Returns the decoded JSON payload. Tries the known wrappings in turn."""
    blobs = [raw]
    wrapper = _json_or_none(raw)
    if wrapper is not None:
        if "map_data" in wrapper:  # not encrypted at all
            return wrapper
        if isinstance(wrapper.get("data"), str):
            blobs.insert(0, base64.decodebytes(wrapper["data"].encode("latin1")))
    else:
        try:
            txt = raw.strip()
            if txt and len(txt) % 4 == 0 and all(c in b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=\n\r" for c in txt[:200]):
                blobs.append(base64.b64decode(txt))
        except ValueError:
            pass
    key = derive_key(model, did)
    errors = []
    for blob in blobs:
        for step in ("aes", "zlib"):
            try:
                data = _aes_decrypt(blob, key) if step == "aes" else blob
                try:
                    data = zlib.decompress(data)
                except zlib.error:
                    pass
                j = _json_or_none(data)
                if j is not None:
                    return j
                errors.append(f"{step}: not json")
            except Exception as err:  # noqa: BLE001
                errors.append(f"{step}: {err}")
    raise ValueError("Could not decode map: " + "; ".join(errors[:4]))


# --------------------------------------------------------------------------- model


@dataclass
class Room:
    id: int
    grid_id: int
    name: str
    index: int
    color: tuple[int, int, int]
    cells: int = 0
    bbox: list[float] = field(default_factory=lambda: [0, 0, 0, 0])  # x0,y0,x1,y1 mm
    center: list[float] = field(default_factory=lambda: [0, 0])  # mm (pixel centroid)
    label: list[float] | None = None


@dataclass
class VacuumMap:
    width: int
    height: int
    resolution: float  # mm per cell
    origin: tuple[float, float]  # mm of cell (0,0) lower-left corner
    classes: bytearray  # width*height, row 0 = lowest y
    rooms: list[Room]
    map_id: int = 0
    robot: dict | None = None  # {x, y, a}
    charger: dict | None = None
    path: list[list[float]] = field(default_factory=list)
    no_go: list[list[float]] = field(default_factory=list)
    no_mop: list[list[float]] = field(default_factory=list)
    walls: list[list[float]] = field(default_factory=list)
    obstacles: list[dict] = field(default_factory=list)  # {x, y, type, label} in mm
    stats: dict = field(default_factory=dict)
    version: str = ""

    # -- coordinates
    def cell_to_mm(self, cx: float, cy: float) -> tuple[float, float]:
        return self.origin[0] + cx * self.resolution, self.origin[1] + cy * self.resolution

    def mm_to_cell(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.origin[0]) / self.resolution, (y - self.origin[1]) / self.resolution

    def room_at(self, x: float, y: float) -> Room | None:
        cx, cy = self.mm_to_cell(x, y)
        ix, iy = int(cx), int(cy)
        # Look in a small neighbourhood: the robot often stands on a doorway pixel.
        for r in range(0, 4):
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    x2, y2 = ix + dx, iy + dy
                    if 0 <= x2 < self.width and 0 <= y2 < self.height:
                        c = self.classes[y2 * self.width + x2]
                        if c >= C_ROOM0:
                            return self.rooms[c - C_ROOM0]
        return None

    def content_bbox(self, margin: int = 3) -> tuple[int, int, int, int]:
        w, h = self.width, self.height
        xs0, ys0, xs1, ys1 = w, h, -1, -1
        cl = self.classes
        for y in range(h):
            row = cl[y * w : (y + 1) * w]
            if not any(row):
                continue
            ys0 = min(ys0, y)
            ys1 = max(ys1, y)
            first = next(i for i, v in enumerate(row) if v)
            last = w - 1 - next(i for i, v in enumerate(reversed(row)) if v)
            xs0 = min(xs0, first)
            xs1 = max(xs1, last)
        if xs1 < 0:
            return 0, 0, w, h
        return max(0, xs0 - margin), max(0, ys0 - margin), min(w, xs1 + margin + 1), min(h, ys1 + margin + 1)

    def to_card(self) -> dict[str, Any]:
        """Compact JSON for the Lovelace card: cropped grid, run-length coded."""
        x0, y0, x1, y1 = self.content_bbox()
        cw, ch = x1 - x0, y1 - y0
        out = bytearray()
        prev, run = None, 0
        for y in range(y0, y1):
            row = self.classes[y * self.width + x0 : y * self.width + x1]
            for v in row:
                if v == prev and run < 0xFFFF:
                    run += 1
                else:
                    if prev is not None:
                        out += struct.pack("<BH", prev, run)
                    prev, run = v, 1
        if prev is not None:
            out += struct.pack("<BH", prev, run)
        ox, oy = self.cell_to_mm(x0, y0)
        return {
            "version": self.version,
            "map_id": self.map_id,
            "resolution": self.resolution,
            "width": cw,
            "height": ch,
            "origin": [round(ox, 1), round(oy, 1)],
            "grid_rle": base64.b64encode(bytes(out)).decode(),
            "rooms": [
                {
                    "id": r.id, "name": r.name, "class": C_ROOM0 + r.index, "color": list(r.color),
                    "bbox": [round(v) for v in r.bbox], "center": [round(v) for v in r.center],
                    "label": [round(v) for v in r.label] if r.label else None, "area_m2": round(r.cells * (self.resolution / 1000) ** 2, 1),
                }
                for r in self.rooms
            ],
            "robot": self.robot,
            "charger": self.charger,
            "path": self.path,
            "no_go": self.no_go,
            "no_mop": self.no_mop,
            "walls": self.walls,
            "obstacles": self.obstacles,
        }

    def summary(self) -> dict[str, Any]:
        """Small enough for state attributes: what Glow Floorplan needs to calibrate."""
        return {
            "map_version": self.version,
            "map_id": self.map_id,
            "rooms": [
                {"id": r.id, "name": r.name, "center": [round(v) for v in r.center], "bbox": [round(v) for v in r.bbox]}
                for r in self.rooms
            ],
            "charger": [round(self.charger["x"]), round(self.charger["y"])] if self.charger else None,
        }


# --------------------------------------------------------------------------- obstacles & cleaned area

# Words in an obstacle's type (Roborock description, Dreame type name) -> Danish label.
_OBSTACLE_WORDS = (
    (("cable", "wire", "cord", "thread"), "Kabel"),
    (("power_strip", "extension", "strip"), "Forlængerledning"),
    (("sock",), "Sok"),
    (("shoe",), "Sko"),
    (("poo", "feces", "pet_waste", "excrement"), "Efterladenskaber"),
    (("cloth", "fabric", "towel"), "Tøj / stof"),
    (("scale",), "Badevægt"),
    (("toy",), "Legetøj"),
    (("pet", "cat", "dog"), "Kæledyr"),
    (("bowl",), "Skål"),
    (("trash", "bin", "can"), "Skraldespand"),
    (("dustpan",), "Fejebakke"),
    (("base", "pedestal", "furniture", "chair", "table"), "Møbelfod"),
)
# Roborock obstacle type numbers (from the map format).
ROBOROCK_OBSTACLES = {0: "cable", 2: "shoes", 3: "poop", 5: "extension cord", 9: "weighting scale", 10: "clothes",
                      25: "dustpan", 26: "furniture", 27: "furniture", 34: "clothes", 48: "cable", 49: "pet", 50: "pet", 51: "fabric"}


def obstacle_label(kind: Any) -> str:
    """A Danish label for an obstacle type (a word, a name or a number we know nothing about)."""
    t = str(kind or "").lower().replace(" ", "_")
    for words, label in _OBSTACLE_WORDS:
        if any(w in t for w in words):
            return label
    return "Forhindring"


def make_obstacle(x: Any, y: Any, kind: Any = None) -> dict | None:
    try:
        fx, fy = float(x), float(y)
    except (TypeError, ValueError):
        return None
    if abs(fx) > 1e6 or abs(fy) > 1e6:
        return None
    return {"x": round(fx), "y": round(fy), "type": kind if isinstance(kind, (int, str)) else None, "label": obstacle_label(kind)}


def path_area_m2(path: list[list[float]], width_mm: float = 300.0, cell_mm: float = 50.0) -> float:
    """Floor the robot has covered: its path drawn with the cleaning width, counted on a grid."""
    if len(path) < 2:
        return 0.0
    r = width_mm / 2
    rc = max(1, int(round(r / cell_mm)))
    cells: set[tuple[int, int]] = set()
    disc = [(dx, dy) for dx in range(-rc, rc + 1) for dy in range(-rc, rc + 1) if dx * dx + dy * dy <= rc * rc]
    for (x0, y0), (x1, y1) in zip(path, path[1:]):
        n = max(1, int(math.hypot(x1 - x0, y1 - y0) / (cell_mm / 2)))
        if n > 4000:  # a jump (relocalised), not a stretch it cleaned
            continue
        for k in range(n + 1):
            cx = int(round((x0 + (x1 - x0) * k / n) / cell_mm))
            cy = int(round((y0 + (y1 - y0) * k / n) / cell_mm))
            for dx, dy in disc:
                cells.add((cx + dx, cy + dy))
    return round(len(cells) * (cell_mm / 1000) ** 2, 1)


def find_obstacles(payload: Any) -> list[dict]:
    """Obstacles in a map JSON whatever the key ("ai_obstacle", "obstacles", ...): lists [x, y, type, ...] or dicts."""
    out: list[dict] = []
    if not isinstance(payload, dict):
        return out
    for k, v in payload.items():
        if "obstacle" not in str(k).lower() or not isinstance(v, list):
            continue
        for o in v:
            if isinstance(o, (list, tuple)) and len(o) >= 2:
                ob = make_obstacle(o[0], o[1], o[2] if len(o) > 2 else None)
            elif isinstance(o, dict):
                ob = make_obstacle(o.get("x"), o.get("y"), o.get("type", o.get("name", o.get("label"))))
            else:
                ob = None
            if ob:
                out.append(ob)
    return out[:200]


# --------------------------------------------------------------------------- parsing


def _yaw_deg(v: Any) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    if abs(f) <= 2 * math.pi + 0.001:
        return math.degrees(f)
    if abs(f) > 360:
        return (f / 100.0) % 360
    return f % 360


def _num(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _simplify(points: list[list[float]], tol: float) -> list[list[float]]:
    """Ramer-Douglas-Peucker, iterative."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        ax, ay = points[a]
        bx, by = points[b]
        dx, dy = bx - ax, by - ay
        L = math.hypot(dx, dy) or 1e-9
        idx, dmax = -1, 0.0
        for i in range(a + 1, b):
            px, py = points[i]
            d = abs(dy * px - dx * py + bx * ay - by * ax) / L if L > 1e-6 else math.hypot(px - ax, py - ay)
            if d > dmax:
                idx, dmax = i, d
        if dmax > tol and idx > 0:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(points, keep) if k]


def extract_points(obj: Any) -> list[list[float]]:
    """Finds a path in various shapes: [{x,y}], {points:[...]}, flat [x,y,x,y]."""
    if isinstance(obj, dict):
        for k in ("points", "paths", "path", "trajectory", "data"):
            if k in obj:
                pts = extract_points(obj[k])
                if pts:
                    return pts
        return []
    if isinstance(obj, list) and obj:
        if isinstance(obj[0], dict) and "x" in obj[0]:
            return [[_num(p.get("x")), _num(p.get("y"))] for p in obj if isinstance(p, dict)]
        if isinstance(obj[0], (list, tuple)) and len(obj[0]) >= 2 and not isinstance(obj[0][0], (list, dict)):
            return [[_num(p[0]), _num(p[1])] for p in obj]
        if isinstance(obj[0], (int, float)) and len(obj) % 2 == 0:
            return [[_num(obj[i]), _num(obj[i + 1])] for i in range(0, len(obj), 2)]
        if isinstance(obj[0], (list, dict)):
            out: list[list[float]] = []
            for o in obj:
                out += extract_points(o)
            return out
    return []


def parse_payload(payload: dict, room_names: dict[int, str] | None = None) -> VacuumMap:
    width = int(payload["width"])
    height = int(payload["height"])
    res = _num(payload.get("resolution"), 50.0) or 50.0
    origin = (_num(payload.get("origin_x")), _num(payload.get("origin_y")))
    pixels = zlib.decompress(base64.b64decode(payload["map_data"]))
    if len(pixels) < width * height:
        raise ValueError(f"map_data has {len(pixels)} cells, expected {width * height}")

    # grid id -> room id (the id the app and the cleaning commands use)
    grid_to_room: dict[int, int] = {}
    for e in payload.get("map_room_info") or []:
        if isinstance(e, dict) and e.get("grid_id") is not None and e.get("room_id") is not None:
            try:
                grid_to_room[int(e["grid_id"])] = int(e["room_id"])
            except (TypeError, ValueError):
                pass

    hist: dict[int, int] = {}
    counts: dict[int, int] = {}
    sums: dict[int, list[float]] = {}
    boxes: dict[int, list[int]] = {}
    for i in range(width * height):
        v = pixels[i]
        hist[v] = hist.get(v, 0) + 1
        if 3 <= v <= 63:
            x, y = i % width, i // width
            counts[v] = counts.get(v, 0) + 1
            s = sums.setdefault(v, [0.0, 0.0])
            s[0] += x
            s[1] += y
            b = boxes.get(v)
            if b is None:
                boxes[v] = [x, y, x, y]
            else:
                if x < b[0]: b[0] = x
                if y < b[1]: b[1] = y
                if x > b[2]: b[2] = x
                if y > b[3]: b[3] = y

    # Ignore specks: a "room" smaller than 0.3 m² is noise.
    min_cells = max(4, int(300_000 / (res * res)))
    grids = sorted(g for g, n in counts.items() if n >= min_cells)
    rooms: list[Room] = []
    gid_to_class: dict[int, int] = {}
    for k, g in enumerate(grids):
        rid = grid_to_room.get(g, g)
        b = boxes[g]
        n = counts[g]
        room = Room(id=rid, grid_id=g, name="", index=k, color=ROOM_COLORS[k % len(ROOM_COLORS)], cells=n)
        room.bbox = [origin[0] + b[0] * res, origin[1] + b[1] * res, origin[0] + (b[2] + 1) * res, origin[1] + (b[3] + 1) * res]
        room.center = [origin[0] + (sums[g][0] / n + 0.5) * res, origin[1] + (sums[g][1] / n + 0.5) * res]
        rooms.append(room)
        gid_to_class[g] = C_ROOM0 + k

    # Names: from the map itself, else from the robot's room list (prop 2-16).
    by_id = {r.id: r for r in rooms}
    by_grid = {r.grid_id: r for r in rooms}
    for a in payload.get("room_attrs") or []:
        if not isinstance(a, dict):
            continue
        rid = a.get("room_id", a.get("id", a.get("grid_id")))
        try:
            rid = int(rid)
        except (TypeError, ValueError):
            continue
        room = by_id.get(rid) or by_grid.get(rid)
        if room is None:
            continue
        name = a.get("name") or a.get("room_name")
        if name:
            room.name = str(name)
        tx, ty = a.get("text_x", a.get("name_pos_x")), a.get("text_y", a.get("name_pos_y"))
        if tx is not None and ty is not None:
            room.label = [_num(tx), _num(ty)]
    for r in rooms:
        if not r.name and room_names and r.id in room_names:
            r.name = room_names[r.id]
        if not r.name:
            r.name = f"Room {r.id}"

    classes = bytearray(width * height)
    for i in range(width * height):
        v = pixels[i]
        if v == 0:
            continue
        if v in (1, 2):
            classes[i] = C_FLOOR
        elif v <= 63:
            classes[i] = gid_to_class.get(v, C_FLOOR)
        else:
            classes[i] = C_WALL

    m = VacuumMap(width=width, height=height, resolution=res, origin=origin, classes=classes, rooms=rooms,
                  map_id=int(_num(payload.get("map_id"), 0)))
    m.stats = {"pixel_values": dict(sorted(hist.items())), "keys": sorted(payload.keys())}

    if payload.get("have_pile") or ("pile_x" in payload and "pile_y" in payload):
        m.charger = {"x": _num(payload.get("pile_x")), "y": _num(payload.get("pile_y")), "a": round(_yaw_deg(payload.get("pile_yaw")), 1)}
    pos = payload.get("position")
    if isinstance(pos, dict) and "x" in pos:
        x, y = _num(pos.get("x")), _num(pos.get("y"))
        if abs(x) < 1e6 and abs(y) < 1e6:
            m.robot = {"x": round(x), "y": round(y), "a": round(_yaw_deg(pos.get("yaw", pos.get("angle"))), 1)}

    pts = extract_points(payload.get("paths") or payload.get("path") or [])
    if pts:
        m.path = [[round(p[0]), round(p[1])] for p in _simplify(pts, res * 0.6)][-4000:]

    for area in payload.get("fb_regions") or []:
        if not isinstance(area, dict):
            continue
        fp = area.get("fb_point")
        if isinstance(fp, list) and len(fp) == 8:
            (m.no_mop if area.get("fb_attr") == 1 else m.no_go).append([_num(v) for v in fp])
            continue
        p = area.get("points")
        if isinstance(p, list) and len(p) == 4:
            flat = [_num(c) for q in p for c in (q.get("x"), q.get("y"))]
            t = area.get("type")
            if t == "wall":
                m.walls.append([flat[0], flat[1], flat[4], flat[5]])
            elif t == "no_mop":
                m.no_mop.append(flat)
            else:
                m.no_go.append(flat)
    m.obstacles = find_obstacles(payload)
    for w in payload.get("fb_walls") or []:
        wp = w.get("wall_points") if isinstance(w, dict) else None
        if isinstance(wp, list) and len(wp) == 4:
            m.walls.append([_num(v) for v in wp])

    m.version = hashlib.sha1(pixels[: width * height] + json.dumps([m.robot, len(m.path), m.map_id]).encode()).hexdigest()[:12]
    return m


def parse_position_prop(value: Any) -> dict | None:
    """The live pose property (siid 10 piid 4) on some firmwares: JSON with x, y and yaw/angle."""
    if not value:
        return None
    try:
        j = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return None
    if isinstance(j, dict) and "x" in j and "y" in j:
        return {"x": round(_num(j["x"])), "y": round(_num(j["y"])), "a": round(_yaw_deg(j.get("yaw", j.get("angle", j.get("a")))), 1)}
    if isinstance(j, list) and len(j) >= 2 and all(isinstance(v, (int, float)) for v in j[:2]):
        return {"x": round(j[0]), "y": round(j[1]), "a": round(_yaw_deg(j[2]) if len(j) > 2 else 0.0, 1)}
    return None


def parse_room_names(value: Any) -> dict[int, str]:
    """Room list property (siid 2 piid 16): {"rooms":[{"id":9,"name":"..."}]}."""
    try:
        j = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return {}
    out: dict[int, str] = {}
    for r in (j or {}).get("rooms", []) if isinstance(j, dict) else []:
        try:
            if r.get("name"):
                out[int(r["id"])] = str(r["name"])
        except (TypeError, ValueError, AttributeError):
            pass
    return out
