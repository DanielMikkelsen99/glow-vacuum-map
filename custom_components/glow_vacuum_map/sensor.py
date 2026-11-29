"""Robot position sensor: state = the room it is in; attributes = pose in mm + room list.

Glow Floorplan reads this sensor (`track:`) to move the robot icon over the
floor plan and to calibrate the two coordinate systems from the room names.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import MapCoordinator
from .entity import GlowMapEntity

PATH_TAIL = 80


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([PositionSensor(entry.runtime_data)])


class PositionSensor(GlowMapEntity, SensorEntity):
    _attr_translation_key = "position"
    _attr_icon = "mdi:map-marker-radius"
    # Live data that changes every few seconds: keep it out of the database.
    _unrecorded_attributes = frozenset({"x", "y", "angle", "rooms", "path_tail", "charger", "map_version", "updated"})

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
            return "Ladestation"
        return "Ukendt"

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
            "updated": round(s.updated),
        }
