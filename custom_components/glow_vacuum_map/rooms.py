"""When each room was last cleaned, worked out from the robot's path.

A room counts as cleaned when the robot's strip has covered at least half of its
floor, so driving through the hallway to reach the kitchen does not count.
No Home Assistant imports, so it can be tested on its own.
"""

from __future__ import annotations

import math
from typing import Any

from .mapdata import C_ROOM0, VacuumMap

CLEANED_FROM = 0.5  # share of the room's floor
STRIP_MM = 300.0


def coverage(vmap: VacuumMap, path: list[list[float]], width_mm: float = STRIP_MM) -> dict[int, float]:
    """Share of each room's floor that the path has covered: {room index: 0.0–1.0}."""
    res = vmap.resolution
    r = max(1, round(width_mm / 2 / res))
    disc = [(dx, dy) for dx in range(-r, r + 1) for dy in range(-r, r + 1) if dx * dx + dy * dy <= r * r]
    centres: set[tuple[int, int]] = set()
    for (x0, y0), (x1, y1) in zip(path, path[1:]):
        n = max(1, int(math.hypot(x1 - x0, y1 - y0) / (res / 2)))
        if n > 4000:  # a jump (relocalised), not a stretch it cleaned
            continue
        for k in range(n + 1):
            cx, cy = vmap.mm_to_cell(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n)
            centres.add((int(cx), int(cy)))
    cells = {
        (cy + dy) * vmap.width + cx + dx
        for cx, cy in centres
        for dx, dy in disc
        if 0 <= cx + dx < vmap.width and 0 <= cy + dy < vmap.height
    }
    hits: dict[int, int] = {}
    for cell in cells:
        c = vmap.classes[cell]
        if c >= C_ROOM0:
            hits[c - C_ROOM0] = hits.get(c - C_ROOM0, 0) + 1
    return {room.index: hits[room.index] / room.cells for room in vmap.rooms if room.cells and room.index in hits}


def room_key(vmap: VacuumMap, room: Any) -> str:
    """Room ids repeat between saved maps (floors), so the map's number is part of the key.

    Some robots give a timestamp instead, which changes when the map is made anew;
    those maps share one number, so a room keeps its sensor and its history.
    """
    slot = vmap.map_id if 0 <= vmap.map_id < 1000 else 0
    return f"{slot}_{room.id}"


class RoomLog:
    """The last cleaning of every room: {key: {"start", "end", "coverage"}}."""

    def __init__(self, data: dict[str, dict] | None = None) -> None:
        self.data: dict[str, dict] = {k: v for k, v in (data or {}).items() if isinstance(v, dict) and v.get("end")}

    def add_run(self, vmap: VacuumMap, run: dict) -> bool:
        """Adds a finished run (start, end, path); safe to repeat as the path grows. True when something changed."""
        changed = False
        shares = coverage(vmap, run.get("path") or [])
        for room in vmap.rooms:
            share = shares.get(room.index, 0)
            key = room_key(vmap, room)
            old = self.data.get(key)
            if share < CLEANED_FROM or (old and old["end"] > run["end"]):
                continue
            new = {"start": run["start"], "end": run["end"], "coverage": min(100, round(share * 100))}
            if new != old:
                self.data[key] = new
                changed = True
        return changed
