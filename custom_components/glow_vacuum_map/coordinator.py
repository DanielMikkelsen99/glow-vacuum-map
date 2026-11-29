"""Polls the map from the Xiaomi cloud: fast while the robot moves, slow when it rests."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .cloud import CloudSession, FailedConnectionError, FailedLoginError, XiaomiCloud
from .const import (
    ACTIVE_STATES,
    CONF_DID,
    CONF_MODEL,
    CONF_SESSION,
    DEFAULTS,
    DOMAIN,
    MAP_PROP_EXCEPTIONS,
    OPT_INTERVAL_ACTIVE,
    OPT_INTERVAL_IDLE,
    OPT_VACUUM_ENTITY,
    PROP_MAP_OBJ,
    PROP_POSE,
    PROP_ROOMS,
    STATUS_PROP_DEFAULT,
    STATUS_PROP_EXCEPTIONS,
)
from .mapdata import VacuumMap, decrypt_map, parse_payload, parse_position_prop, parse_room_names

_LOGGER = logging.getLogger(__name__)
ROOM_NAMES_EVERY = 600  # s


@dataclass
class MapState:
    vmap: VacuumMap | None = None
    robot: dict | None = None  # newest pose (map file or live property)
    room: Any = None  # mapdata.Room
    active: bool = False
    updated: float = 0.0
    map_changed: float = 0.0
    raw_hash: str = ""
    debug: dict = field(default_factory=dict)


class MapCoordinator(DataUpdateCoordinator[MapState]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        self.did: str = entry.data[CONF_DID]
        self.model: str = entry.data[CONF_MODEL]
        self.map_prop = MAP_PROP_EXCEPTIONS.get(self.model, PROP_MAP_OBJ)
        self.status_prop = STATUS_PROP_EXCEPTIONS.get(self.model, STATUS_PROP_DEFAULT)
        self._room_names: dict[int, str] = {}
        self._room_names_at = 0.0
        self._state = MapState()
        self._idle_fetches = 0
        self.cloud = XiaomiCloud.restore(
            CloudSession.from_dict(entry.data[CONF_SESSION]),
            lambda: async_create_clientsession(hass),
            entry.data.get("username"),
            entry.data.get("password"),
        )
        super().__init__(
            hass, _LOGGER, name=f"{DOMAIN} {self.did}", config_entry=entry,
            update_interval=timedelta(seconds=self._opt(OPT_INTERVAL_IDLE)),
        )

    # ------------------------------------------------------------------ helpers

    def _opt(self, key: str):
        return self.entry.options.get(key, DEFAULTS.get(key))

    @property
    def vacuum_entity(self) -> str | None:
        """The HA vacuum entity for this robot: chosen in options, else found by device id."""
        if ent := self.entry.options.get(OPT_VACUUM_ENTITY):
            return ent
        ereg = er.async_get(self.hass)
        dreg = dr.async_get(self.hass)
        for dev in dreg.devices.values():
            if any(self.did in str(ident[1]).split("_") or str(ident[1]) == self.did for ident in dev.identifiers):
                for e in er.async_entries_for_device(ereg, dev.id):
                    if e.domain == "vacuum" and e.platform != DOMAIN:
                        return e.entity_id
        return None

    def _is_active_from_entity(self) -> bool | None:
        ent = self.vacuum_entity
        st = self.hass.states.get(ent) if ent else None
        if st is None or st.state in ("unavailable", "unknown"):
            return None
        return st.state in ACTIVE_STATES

    @callback
    def vacuum_state_changed(self) -> None:
        """Called on a state change of the linked vacuum: switch to fast polling at once."""
        active = self._is_active_from_entity()
        if active and not self._state.active:
            self.update_interval = timedelta(seconds=self._opt(OPT_INTERVAL_ACTIVE))
            self.hass.async_create_task(self.async_request_refresh())

    async def _persist_session(self) -> None:
        data = {**self.entry.data, CONF_SESSION: self.cloud.export().as_dict()}
        self.hass.config_entries.async_update_entry(self.entry, data=data)

    async def _with_login(self, coro_fn):
        try:
            return await coro_fn()
        except FailedLoginError:
            _LOGGER.info("Xiaomi cloud session expired, logging in again")
            if await self.cloud.relogin():
                await self._persist_session()
                return await coro_fn()
            raise ConfigEntryAuthFailed("Xiaomi cloud login needed (2FA or changed password)")

    # ------------------------------------------------------------------ update

    async def _async_update_data(self) -> MapState:
        s = self._state
        now = time.time()
        props = [self.map_prop, PROP_POSE]
        need_names = now - self._room_names_at > ROOM_NAMES_EVERY
        if need_names:
            props.append(PROP_ROOMS)
        active = self._is_active_from_entity()
        if active is None:
            props.append(self.status_prop[:2])
        try:
            values = await self._with_login(lambda: self.cloud.get_props(self.did, props))
        except ConfigEntryAuthFailed:
            raise
        except FailedConnectionError as err:
            raise UpdateFailed(f"Xiaomi cloud: {err}") from err
        if active is None:
            st = values.get(self.status_prop[:2])
            active = st is not None and st not in self.status_prop[2]
        if need_names and PROP_ROOMS in values:
            self._room_names = parse_room_names(values[PROP_ROOMS]) or self._room_names
            self._room_names_at = now
        s.debug = {"props": {f"{k[0]}-{k[1]}": (v if len(str(v)) < 300 else str(v)[:300] + "…") for k, v in values.items()}}

        # Fetch the map file while moving, and also every idle tick (cheap: skipped when unchanged).
        obj = self._obj_name(values.get(self.map_prop))
        try:
            url = await self._with_login(lambda: self.cloud.get_file_url(obj))
            if not url:
                raise UpdateFailed(f"No download URL for map object {obj}")
            raw = await self.cloud.download(url)
        except ConfigEntryAuthFailed:
            raise
        except FailedConnectionError as err:
            if s.vmap is None:
                raise UpdateFailed(f"Map download failed: {err}") from err
            _LOGGER.debug("Map download failed, keeping the last map: %s", err)
            raw = None
        if raw:
            h = hashlib.sha1(raw).hexdigest()
            if h != s.raw_hash:
                try:
                    payload = await self.hass.async_add_executor_job(decrypt_map, raw, self.model, self.did)
                    vmap = await self.hass.async_add_executor_job(parse_payload, payload, self._room_names)
                except Exception as err:  # noqa: BLE001
                    s.debug["parse_error"] = repr(err)
                    s.debug["raw_head"] = raw[:64].hex()
                    if s.vmap is None:
                        raise UpdateFailed(f"Could not decode the map ({err}); see diagnostics") from err
                else:
                    s.vmap = vmap
                    s.raw_hash = h
                    s.map_changed = now
                    s.robot = vmap.robot
                    s.debug["payload_keys"] = vmap.stats.get("keys")
                    s.debug["pixel_values"] = vmap.stats.get("pixel_values")
            s.debug["obj_name"] = obj
            s.debug["raw_size"] = len(raw)

        live = parse_position_prop(values.get(PROP_POSE))
        if live:
            s.robot = live
        if s.vmap is not None and not s.robot and s.vmap.charger:
            s.robot = {**s.vmap.charger}
        s.room = s.vmap.room_at(s.robot["x"], s.robot["y"]) if (s.vmap and s.robot) else None
        s.active = bool(active)
        s.updated = now

        # Poll fast while moving; after it stops, a few more fast polls catch the final map.
        if s.active:
            self._idle_fetches = 0
        else:
            self._idle_fetches += 1
        fast = s.active or self._idle_fetches <= 3
        self.update_interval = timedelta(seconds=self._opt(OPT_INTERVAL_ACTIVE if fast else OPT_INTERVAL_IDLE))
        return s

    def _obj_name(self, value: Any) -> str:
        uid = self.cloud.user_id
        if value is None or value == "":
            return f"{self.entry.data.get('owner_id') or uid}/{self.did}/0"
        if isinstance(value, int):
            return f"{self.entry.data.get('owner_id') or uid}/{self.did}/{value}"
        v = str(value)
        if v.startswith("{"):
            try:
                v = json.loads(v).get("obj_name") or v
            except ValueError:
                pass
        if "/" in v:
            return v
        return f"{self.entry.data.get('owner_id') or uid}/{self.did}/{v}"

    # ------------------------------------------------------------------ for entities / card

    def card_payload(self) -> dict[str, Any]:
        s = self.data or self._state
        out: dict[str, Any] = {
            "entry_id": self.entry.entry_id,
            "title": self.entry.title,
            "model": self.model,
            "vacuum_entity": self.vacuum_entity,
            "active": s.active,
            "robot": s.robot,
            "room": s.room.name if s.room else None,
            "updated": s.updated,
        }
        if s.vmap is not None:
            out["map"] = s.vmap.to_card()
        return out
