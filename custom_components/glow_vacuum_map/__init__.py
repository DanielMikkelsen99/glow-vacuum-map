"""Glow Vacuum Map: live maps of Xiaomi vacuums straight from the Xiaomi cloud.

No IP address, no token and no LAN access to the robot are needed.
"""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, FRONTEND_URL, VERSION
from .coordinator import MapCoordinator
from .websocket import async_register_ws

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.IMAGE, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type GlowMapConfigEntry = ConfigEntry[MapCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the Lovelace card from the integration and load it on every dashboard."""
    path = Path(__file__).parent / "frontend" / "glow-vacuum-map-card.js"
    await hass.http.async_register_static_paths([StaticPathConfig(FRONTEND_URL, str(path), False)])
    add_extra_js_url(hass, f"{FRONTEND_URL}?v={VERSION}")
    async_register_ws(hass)

    async def _refresh(call: ServiceCall) -> None:
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            await entry.runtime_data.async_request_refresh()

    hass.services.async_register(DOMAIN, "refresh", _refresh)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: GlowMapConfigEntry) -> bool:
    coordinator = MapCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Start fast polling the moment the robot starts (no waiting for the idle tick).
    if vac := coordinator.vacuum_entity:

        @callback
        def _changed(event: Event) -> None:
            coordinator.vacuum_state_changed()

        entry.async_on_unload(async_track_state_change_event(hass, [vac], _changed))
    entry.async_on_unload(entry.add_update_listener(_options_updated))
    return True


async def _options_updated(hass: HomeAssistant, entry: GlowMapConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: GlowMapConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
