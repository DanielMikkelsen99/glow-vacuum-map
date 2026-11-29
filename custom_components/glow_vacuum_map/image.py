"""The map as a PNG image entity (usable in any picture card or notification)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone

from homeassistant.components.image import ImageEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DEFAULTS, OPT_DARK, OPT_NAMES, OPT_ROTATE, OPT_SCALE
from .coordinator import MapCoordinator
from .entity import GlowMapEntity
from .render import placeholder_png, render_png


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([MapImage(hass, entry.runtime_data)])


class MapImage(GlowMapEntity, ImageEntity):
    _attr_name = None  # the device itself: "<vacuum> kort"
    _attr_content_type = "image/png"

    def __init__(self, hass: HomeAssistant, coordinator: MapCoordinator) -> None:
        GlowMapEntity.__init__(self, coordinator, "map")
        ImageEntity.__init__(self, hass)
        self._key = None
        self._seen_key = None
        self._png: bytes | None = None
        self._attr_image_last_updated = datetime.now(timezone.utc)

    def _opt(self, k):
        return self.coordinator.entry.options.get(k, DEFAULTS[k])

    def _render_key(self):
        s = self.coordinator.data
        if not s or not s.vmap:
            return None
        r = s.robot or {}
        o = self.coordinator.entry.options
        return (s.vmap.version, r.get("x"), r.get("y"), r.get("a"), tuple(sorted(o.items())))

    @callback
    def _handle_coordinator_update(self) -> None:
        key = self._render_key()
        if key != self._seen_key:
            self._seen_key = key
            self._attr_image_last_updated = datetime.now(timezone.utc)
        super()._handle_coordinator_update()

    async def async_image(self) -> bytes | None:
        s = self.coordinator.data
        key = self._render_key()
        if key is None:
            return await self.hass.async_add_executor_job(placeholder_png)
        if key != self._key or self._png is None:
            vmap = s.vmap
            if s.robot is not vmap.robot:
                vmap = replace(vmap, robot=s.robot)
            self._png = await self.hass.async_add_executor_job(
                lambda: render_png(vmap, int(self._opt(OPT_SCALE)), int(self._opt(OPT_ROTATE)), bool(self._opt(OPT_NAMES)), bool(self._opt(OPT_DARK)))
            )
            self._key = key
        return self._png
