"""Clean chosen rooms, for every kind of robot Glow Vacuum Map reads.

`plan()` says what to send (pure, testable); `async_clean_rooms()` sends it:

* Xiaomi's own vacuums (xiaomi.vacuum.*) through the Xiaomi cloud: the
  "sweep mop type" property, then the start-vacuum-room-sweep action.
* Dreame / MOVA on a Xiaomi Home account: the cleaning-mode property and the
  custom-cleaning action with the rooms, as the Dreame app sends them.
* Dreamehome / MOVAhome robots through the Dreame Vacuum integration: its
  clean-segment service and its cleaning-mode select.
* Roborock on a Xiaomi Home account: app_segment_clean through the cloud.
* Roborock in the Roborock app through Home Assistant's Roborock integration:
  vacuum.send_command app_segment_clean.

mode: "vacuum", "mop" or "both". A mode the robot cannot do is skipped and the
rooms are cleaned the way the robot is set up.
"""

from __future__ import annotations

import json
import logging
from typing import Any

_LOGGER = logging.getLogger(__name__)

MODES = ("vacuum", "mop", "both")
# Xiaomi's own vacuums: (siid, piid) of the sweep/mop type and (siid, aiid, piid) of the room action.
XIAOMI_MODE_PROP = (2, 4)
XIAOMI_MODE_VALUE = {"vacuum": 1, "mop": 2, "both": 3}
XIAOMI_ROOM_ACTION = (2, 16, 15)
# Dreame (MIoT): cleaning mode property and the custom-clean action.
DREAME_MODE_PROP = (4, 23)
DREAME_MODE_VALUE = {"vacuum": 0, "mop": 1, "both": 2}
DREAME_CLEAN_ACTION = (4, 1)
# Roborock: water box and fan "off" values.
RR_WATER_OFF, RR_WATER_ON = 200, 202
RR_FAN_OFF, RR_FAN_ON = 105, 102


def plan(kind: str, rooms: list[int], mode: str) -> list[tuple[str, Any]]:
    """The steps for one robot kind: [("set_prop", (siid, piid, value)) | ("action", (siid, aiid, in)) | ("rpc", (method, params))]."""
    rooms = [int(r) for r in rooms]
    steps: list[tuple[str, Any]] = []
    if kind == "xiaomi":
        steps.append(("set_prop", (*XIAOMI_MODE_PROP, XIAOMI_MODE_VALUE[mode])))
        s, a, p = XIAOMI_ROOM_ACTION
        steps.append(("action", (s, a, [{"piid": p, "value": ",".join(str(r) for r in rooms)}])))
    elif kind == "dreame":
        steps.append(("set_prop", (*DREAME_MODE_PROP, DREAME_MODE_VALUE[mode])))
        selects = [[r, 1, 1, 2, i + 1] for i, r in enumerate(rooms)]  # room, repeats, suction, water, order
        steps.append(("action", (*DREAME_CLEAN_ACTION, [{"piid": 1, "value": 18}, {"piid": 10, "value": json.dumps({"selects": selects}, separators=(",", ":"))}])))
    elif kind == "roborock":
        if mode == "vacuum":
            steps.append(("rpc", ("set_water_box_custom_mode", [RR_WATER_OFF])))
        elif mode == "mop":
            steps.append(("rpc", ("set_custom_mode", [RR_FAN_OFF])))
            steps.append(("rpc", ("set_water_box_custom_mode", [RR_WATER_ON])))
        else:
            steps.append(("rpc", ("set_water_box_custom_mode", [RR_WATER_ON])))
            steps.append(("rpc", ("set_custom_mode", [RR_FAN_ON])))
        steps.append(("rpc", ("app_segment_clean", [{"segments": rooms, "repeat": 1}])))
    else:
        raise ValueError(f"Unknown robot kind {kind}")
    return steps


def pick_option(options: list[str], mode: str) -> str | None:
    """The cleaning-mode select option of the Dreame Vacuum integration that fits a mode."""
    want = {"vacuum": ("sweeping",), "mop": ("mopping",), "both": ("sweeping_and_mopping", "sweeping and mopping")}[mode]
    low = [str(o).lower() for o in options]
    for w in want:
        for o, lo in zip(options, low):
            if lo == w or lo.replace(" ", "_") == w:
                return o
    if mode == "both":
        for o, lo in zip(options, low):
            if "sweep" in lo and "mop" in lo and "after" not in lo:
                return o
    return None


async def async_clean_rooms(coordinator: Any, rooms: list[int], mode: str) -> None:
    """Send the rooms to the robot behind one Glow Vacuum Map entry."""
    from .const import SOURCE_BRIDGE, SOURCE_ROBOROCK  # noqa: PLC0415

    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    hass = coordinator.hass
    vac = coordinator.vacuum_entity
    if coordinator.source == SOURCE_BRIDGE:
        await _dreame_bridge(hass, coordinator, vac, rooms, mode)
    elif coordinator.source == SOURCE_ROBOROCK:
        await _roborock_bridge(hass, vac, rooms, mode)
    elif coordinator.is_roborock:
        for op, args in plan("roborock", rooms, mode):
            try:
                await coordinator._with_login(lambda a=args: coordinator.cloud.rpc(coordinator.did, a[0], a[1]))
            except Exception as err:  # noqa: BLE001 – a mode the model lacks must not stop the cleaning
                if args[0] == "app_segment_clean":
                    raise
                _LOGGER.debug("Roborock %s skipped: %s", args[0], err)
    else:
        await _miot(coordinator, plan("dreame" if coordinator.is_dreame else "xiaomi", rooms, mode))
    coordinator.vacuum_state_changed()


async def _miot(coordinator: Any, steps: list[tuple[str, Any]]) -> None:
    cloud, did = coordinator.cloud, coordinator.did
    for op, args in steps:
        if op == "set_prop":
            s, p, v = args
            try:
                await coordinator._with_login(lambda: cloud.set_props(did, [(s, p, v)]))
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Mode %s-%s not set: %s", s, p, err)
        elif op == "action":
            s, a, params = args
            res = await coordinator._with_login(lambda: cloud.action(did, s, a, params))
            code = (res or {}).get("code") if isinstance(res, dict) else None
            if code not in (None, 0):
                raise RuntimeError(f"The robot refused the cleaning (code {code})")


async def _dreame_bridge(hass: Any, coordinator: Any, vac: str | None, rooms: list[int], mode: str) -> None:
    if not vac:
        raise RuntimeError("No vacuum entity linked to this map")
    sel = _device_entity(hass, vac, "select", "cleaning_mode")
    st = hass.states.get(sel) if sel else None
    if st:
        opt = pick_option(st.attributes.get("options") or [], mode)
        if opt and opt != st.state:
            await hass.services.async_call("select", "select_option", {"entity_id": sel, "option": opt}, blocking=True)
    await hass.services.async_call("dreame_vacuum", "vacuum_clean_segment", {"entity_id": vac, "segments": [int(r) for r in rooms]}, blocking=True)


async def _roborock_bridge(hass: Any, vac: str | None, rooms: list[int], mode: str) -> None:
    if not vac:
        raise RuntimeError("No vacuum entity linked to this map")
    for op, (method, params) in plan("roborock", rooms, mode):
        try:
            await hass.services.async_call("vacuum", "send_command", {"entity_id": vac, "command": method, "params": params}, blocking=True)
        except Exception as err:  # noqa: BLE001
            if method == "app_segment_clean":
                raise
            _LOGGER.debug("Roborock %s skipped: %s", method, err)


def _device_entity(hass: Any, entity_id: str, domain: str, word: str) -> str | None:
    """An entity of `domain` on the same device as entity_id whose id contains `word`."""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

    reg = er.async_get(hass)
    ent = reg.async_get(entity_id)
    if not ent or not ent.device_id:
        return None
    for e in er.async_entries_for_device(reg, ent.device_id):
        if e.domain == domain and word in e.entity_id:
            return e.entity_id
    return None
