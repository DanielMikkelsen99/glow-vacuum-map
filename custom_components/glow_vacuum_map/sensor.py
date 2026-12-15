"""Robot position sensor: state = the room it is in; attributes = pose in mm + room list.

Glow Floorplan reads this sensor (`track:`) to move the robot icon over the
floor plan and to calibrate the two coordinate systems from the room names.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import place_name
from .coordinator import MapCoordinator
from .entity import GlowMapEntity
from .rooms import room_key

PATH_TAIL = 80


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coord: MapCoordinator = entry.runtime_data
    async_add_entities([PositionSensor(coord)])
    added: set[str] = set()

    @callback
    def _parts() -> None:
        # Consumables come from the robot's own integration, which may load after this one.
        new = [ConsumableSensor(coord, k, v["name"]) for k, v in coord.consumables().items() if k not in added]
        if new:
            added.update(e.part for e in new)
            async_add_entities(new)

    _parts()
    entry.async_on_unload(coord.async_add_listener(_parts))
    rooms: set[str] = set()

    @callback
    def _rooms() -> None:
        # One sensor per room, also for rooms (or maps) that turn up later.
        vmap = coord.data.vmap if coord.data else None
        new = [(room_key(vmap, r), r.name) for r in vmap.rooms if room_key(vmap, r) not in rooms] if vmap else []
        if new:
            rooms.update(key for key, _ in new)
            async_add_entities(RoomCleanedSensor(coord, key, name) for key, name in new)

    _rooms()
    entry.async_on_unload(coord.async_add_listener(_rooms))


class RoomCleanedSensor(GlowMapEntity, SensorEntity):
    """When a room was last cleaned (the end of that run)."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_translation_key = "room_cleaned"
    _attr_icon = "mdi:broom"

    def __init__(self, coordinator: MapCoordinator, key: str, room: str) -> None:
        super().__init__(coordinator, f"room_{key}_cleaned")
        self.key = key
        self._attr_translation_placeholders = {"room": room}

    @property
    def native_value(self) -> datetime | None:
        last = self.coordinator.room_log.data.get(self.key)
        return datetime.fromtimestamp(last["end"], timezone.utc).replace(microsecond=0) if last else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"coverage": (self.coordinator.room_log.data.get(self.key) or {}).get("coverage")}


class ConsumableSensor(GlowMapEntity, SensorEntity):
    """How much is left of a brush, the filter, the mop … in % (hours left as an attribute)."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:progress-wrench"

    def __init__(self, coordinator: MapCoordinator, part: str, name: str) -> None:
        super().__init__(coordinator, f"consumable_{part}")
        self.part = part
        self._attr_name = name
        self._attr_translation_key = None

    def _info(self) -> dict:
        return self.coordinator.consumables().get(self.part) or {}

    @property
    def native_value(self) -> int | None:
        return self._info().get("percent")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        i = self._info()
        return {"hours_left": i.get("hours"), "source": i.get("entities")}


class PositionSensor(GlowMapEntity, SensorEntity):
    _attr_translation_key = "position"
    _attr_icon = "mdi:map-marker-radius"
    # Live data that changes every few seconds: keep it out of the database.
    _unrecorded_attributes = frozenset({"x", "y", "angle", "rooms", "path_tail", "charger", "map_version", "updated", "last_clean", "runs"})

    def __init__(self, coordinator: MapCoordinator) -> None:
        super().__init__(coordinator, "position")

    @property
    def native_value(self) -> str | None:
        s = self.coordinator.data
        if not s or not s.vmap:
            return None
        if s.room:
            return s.room.name
        if s.vmap.charger and s.robot and abs(s.robot["x"] - s.vmap.charger["x"]) + abs(s.robot["y"] - s.vmap.charger["y"]) < 300:
            return place_name(self.hass.config.language, "charger")
        return place_name(self.hass.config.language, "unknown")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        s = self.coordinator.data
        if not s or not s.vmap:
            return {}
        summ = s.vmap.summary()
        r = s.robot or {}
        return {
            "x": r.get("x"),
            "y": r.get("y"),
            "angle": r.get("a"),
            "room_id": s.room.id if s.room else None,
            "moving": s.active,
            "vacuum_entity": self.coordinator.vacuum_entity,
            "map_version": summ["map_version"],
            "map_id": summ["map_id"],
            "charger": summ["charger"],
            "rooms": summ["rooms"],
            "path_tail": s.vmap.path[-PATH_TAIL:] if s.active else [],
            "last_clean": self.coordinator.last_run_summary(),
            "runs": self.coordinator.run_log.runs(),
            "updated": round(s.updated),
        }
