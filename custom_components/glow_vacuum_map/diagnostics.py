"""Diagnostics: enough to tell why a map does not decode, without any secrets."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_SESSION

REDACT = {"password", "username", CONF_SESSION, "service_token", "ssecurity"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    coord = entry.runtime_data
    s = coord.data
    out: dict[str, Any] = {
        "entry": async_redact_data(dict(entry.data), REDACT),
        "options": dict(entry.options),
        "model": coord.model,
        "source": coord.source,
        "map_prop": coord.map_prop,
        "status_prop": coord.status_prop,
        "vacuum_entity": coord.vacuum_entity,
        "last_update_success": coord.last_update_success,
        "update_interval": str(coord.update_interval),
    }
    if s:
        out["debug"] = s.debug
        out["active"] = s.active
        out["robot"] = s.robot
        if s.vmap:
            m = s.vmap
            out["map"] = {
                "size": [m.width, m.height], "resolution": m.resolution, "origin": m.origin, "map_id": m.map_id,
                "rooms": [{"id": r.id, "grid": r.grid_id, "name": r.name, "cells": r.cells, "center": r.center} for r in m.rooms],
                "charger": m.charger, "path_points": len(m.path), "no_go": len(m.no_go), "walls": len(m.walls),
            }
    return out
