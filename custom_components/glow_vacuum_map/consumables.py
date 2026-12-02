"""Consumables (brushes, filter, mop, dust bag …) read from the vacuum's own sensors.

The Xiaomi Home, Dreame Vacuum and Roborock integrations all expose these as
sensors on the robot's device, but with different names and units. This picks
them out and gives each part a percentage and the hours left. No Home Assistant
imports, so it can be tested on its own.
"""

from __future__ import annotations

import re
from typing import Any

# part key -> (Danish name, words that identify it, typical life in hours for a % from hours)
PARTS: dict[str, tuple[str, tuple[str, ...], float]] = {
    "main_brush": ("Hovedbørste", ("main_brush", "mainbrush", "roller_brush", "brush"), 300),
    "side_brush": ("Sidebørste", ("side_brush", "sidebrush", "side brush"), 200),
    "filter": ("Filter", ("filter",), 150),
    "mop": ("Moppe", ("mop_pad", "mop"), 80),
    "dust_bag": ("Støvpose", ("dust_bag", "dustbag", "dust bag"), 1000),
    "sensor": ("Sensorer", ("sensor_dirty", "sensor_time_left", "sensors_left", "sensor_left"), 30),
    "detergent": ("Rengøringsmiddel", ("detergent",), 0),
}
_LIFE = re.compile(r"life|left|remain|time|level|usage|percent")
_SIID = re.compile(r"_p_(\d+)_(\d+)")
_EXCLUDE = re.compile(r"status|mode|state|water|wash|dry|install|switch|humidity|_on_|self_clean")


def _hours(value: float, unit: str | None) -> float:
    u = (unit or "h").lower()
    if u in ("s", "sec", "seconds"):
        return value / 3600
    if u in ("min", "minutes"):
        return value / 60
    if u in ("d", "days"):
        return value * 24
    return value


def classify(entities: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """entities: [{entity_id, name, state, unit, device_class}] -> {part: {name, percent, hours, entities}}."""
    found: dict[str, dict[str, Any]] = {}
    brushes: list[tuple[int, dict]] = []  # Xiaomi names both brushes "brush": told apart by service id
    for e in entities:
        eid = str(e.get("entity_id", ""))
        if not eid.startswith("sensor."):
            continue
        text = f"{eid} {e.get('name') or ''}".lower().replace(" ", "_")
        if not _LIFE.search(text) or _EXCLUDE.search(text):
            continue
        try:
            value = float(e.get("state"))
        except (TypeError, ValueError):
            continue
        unit = e.get("unit")
        part = None
        for key, (_, words, _life) in PARTS.items():
            if any(w.replace(" ", "_") in text for w in words):
                if key == "main_brush" and any(w in text for w in PARTS["side_brush"][1]):
                    continue
                part = key
                break
        if part is None:
            continue
        if part == "main_brush" and "main" not in text:
            m = _SIID.search(eid)
            brushes.append((int(m.group(1)) if m else 0, {"e": e, "value": value, "unit": unit}))
            continue
        _add(found, part, eid, value, unit)
    if brushes:
        brushes.sort(key=lambda b: b[0])
        sids = sorted({s for s, _ in brushes})
        for sid, b in brushes:
            part = "side_brush" if len(sids) > 1 and sid == sids[-1] and "side_brush" not in found else "main_brush"
            _add(found, part, b["e"]["entity_id"], b["value"], b["unit"])
    for key, d in found.items():
        life = PARTS[key][2]
        if d.get("percent") is None and d.get("hours") is not None and life:
            d["percent"] = max(0, min(100, round(d["hours"] / life * 100)))
        d["name"] = PARTS[key][0]
    order = list(PARTS)
    return dict(sorted(found.items(), key=lambda kv: order.index(kv[0])))


def _add(found: dict, part: str, eid: str, value: float, unit: str | None) -> None:
    d = found.setdefault(part, {"percent": None, "hours": None, "entities": []})
    d["entities"].append(eid)
    if unit == "%":
        d["percent"] = max(0, min(100, round(value)))
    else:
        d["hours"] = round(_hours(value, unit), 1)
