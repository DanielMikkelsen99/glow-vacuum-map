"""Shared base entity."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, NAME, VERSION
from .coordinator import MapCoordinator


class GlowMapEntity(CoordinatorEntity[MapCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: MapCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.did}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.did)},
            name=f"{coordinator.entry.title} kort",
            manufacturer=NAME,
            model=coordinator.model,
            sw_version=VERSION,
        )
