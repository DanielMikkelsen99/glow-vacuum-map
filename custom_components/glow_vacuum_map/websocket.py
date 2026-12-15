"""WebSocket API used by the Lovelace card (the full map is too big for state attributes)."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN


def _coordinator(hass: HomeAssistant, entity_id: str | None, entry_id: str | None):
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if entry_id:
        entries = [e for e in entries if e.entry_id == entry_id]
    elif entity_id:
        ent = er.async_get(hass).async_get(entity_id)
        if ent and ent.config_entry_id:
            entries = [e for e in entries if e.entry_id == ent.config_entry_id]
        else:
            # A vacuum entity from another integration: find the map that links it.
            entries = [e for e in entries if e.runtime_data.vacuum_entity == entity_id]
    return entries[0].runtime_data if entries else None


def _map_entities(hass: HomeAssistant, coord) -> tuple[str | None, str | None]:
    """The position sensor and the map image. The robot has more sensors, so look them up by id."""
    ereg = er.async_get(hass)
    return (
        ereg.async_get_entity_id("sensor", DOMAIN, f"{coord.did}_position"),
        ereg.async_get_entity_id("image", DOMAIN, f"{coord.did}_map"),
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/map",
        vol.Optional("entity_id"): str,
        vol.Optional("entry_id"): str,
    }
)
@callback
def ws_map(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    coord = _coordinator(hass, msg.get("entity_id"), msg.get("entry_id"))
    if coord is None:
        connection.send_error(msg["id"], "not_found", "No Glow Vacuum Map for that entity")
        return
    out = coord.card_payload()
    position, image = _map_entities(hass, coord)
    if position:
        out["sensor_entity"] = position
    if image:
        out["image_entity"] = image
    connection.send_result(msg["id"], out)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/list"})
@callback
def ws_list(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    out = []
    for e in hass.config_entries.async_loaded_entries(DOMAIN):
        position, image = _map_entities(hass, e.runtime_data)
        out.append({"entry_id": e.entry_id, "title": e.title, "vacuum_entity": e.runtime_data.vacuum_entity,
                    "position_entity": position, "image_entity": image})
    connection.send_result(msg["id"], out)


@callback
def async_register_ws(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_map)
    websocket_api.async_register_command(hass, ws_list)
