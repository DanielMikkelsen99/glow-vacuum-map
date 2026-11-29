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
    for x in er.async_entries_for_config_entry(er.async_get(hass), coord.entry.entry_id):
        if x.domain in ("sensor", "image"):
            out[f"{x.domain}_entity"] = x.entity_id
    connection.send_result(msg["id"], out)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/list"})
@callback
def ws_list(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    ereg = er.async_get(hass)
    out = []
    for e in hass.config_entries.async_loaded_entries(DOMAIN):
        ents = {x.domain: x.entity_id for x in er.async_entries_for_config_entry(ereg, e.entry_id)}
        out.append({"entry_id": e.entry_id, "title": e.title, "vacuum_entity": e.runtime_data.vacuum_entity,
                    "position_entity": ents.get("sensor"), "image_entity": ents.get("image")})
    connection.send_result(msg["id"], out)


@callback
def async_register_ws(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_map)
    websocket_api.async_register_command(hass, ws_list)
