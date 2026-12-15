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
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .cloud import CloudSession, FailedConnectionError, FailedLoginError, XiaomiCloud
from .const import (
    ACTIVE_STATES,
    CONF_DID,
    CONF_MODEL,
    CONF_BRIDGE_ENTRY,
    CONF_DUID,
    CONF_SESSION,
    CONF_SOURCE,
    DEFAULTS,
    DREAME_DOMAIN,
    SOURCE_BRIDGE,
    SOURCE_ROBOROCK,
    ROBOROCK_DOMAIN,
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
from . import consumables, dreame, roborock
from .rooms import RoomLog
from .runs import RunLog
from .mapdata import VacuumMap, decrypt_map, parse_payload, parse_position_prop, parse_room_names, path_area_m2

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
        self.skip_next_reload = False
        self.source: str = entry.data.get(CONF_SOURCE, "cloud")
        self.is_dreame = self.model.startswith(("dreame.", "mova.", "trouver.")) or self.source == SOURCE_BRIDGE
        self.is_roborock = self.model.startswith(("roborock.", "rockrobo.")) or self.source == SOURCE_ROBOROCK
        self._home_rooms: dict[str, str] = {}
        self._rr_names: dict[int, str] = {}
        self._rr_last_refresh = 0.0
        # The last finished cleaning, kept until the next one starts (and across restarts).
        self.last_run: dict | None = None
        self._run: dict | None = None
        self._was_active = False
        self._rooms_seeded = False
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.last_run")
        # Every run of the last 24 hours, with times (for Glow Floorplan's timeline).
        self.run_log = RunLog()
        self._runs_store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.runs")
        # When each room was last cleaned.
        self.room_log = RoomLog()
        self._rooms_store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.rooms")
        if self.model.startswith(("dreame.", "mova.", "trouver.", "roborock.", "rockrobo.")):
            self.status_prop = (2, 1, None)  # Dreame: active states listed in dreame.ACTIVE_STATES
        self.cloud: XiaomiCloud | None = None
        if self.source not in (SOURCE_BRIDGE, SOURCE_ROBOROCK):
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
        if self.source == SOURCE_BRIDGE:
            for e in er.async_entries_for_config_entry(ereg, self.entry.data[CONF_BRIDGE_ENTRY]):
                if e.domain == "vacuum":
                    return e.entity_id
            return None
        if self.source == SOURCE_ROBOROCK:
            dev = dr.async_get(self.hass).async_get_device(identifiers={(ROBOROCK_DOMAIN, self.entry.data[CONF_DUID])})
            if dev:
                for e in er.async_entries_for_device(ereg, dev.id):
                    if e.domain == "vacuum":
                        return e.entity_id
            return None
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
        # Saving the new session is not a settings change: reloading here would drop
        # this coordinator in the middle of an update and lose a cleaning in progress.
        self.skip_next_reload = True
        if not self.hass.config_entries.async_update_entry(self.entry, data=data):
            self.skip_next_reload = False  # nothing changed, so no listener is called

    async def _with_login(self, coro_fn):
        try:
            return await coro_fn()
        except FailedLoginError:
            _LOGGER.info("Xiaomi cloud session expired, logging in again")
            if await self.cloud.relogin():
                await self._persist_session()
                return await coro_fn()
            raise ConfigEntryAuthFailed("Xiaomi cloud login needed (2FA or changed password)")

    # ------------------------------------------------------------------ cleaning runs

    async def async_load_last_run(self) -> None:
        try:
            self.last_run = await self._store.async_load()
        except Exception:  # noqa: BLE001
            self.last_run = None
        try:
            self.run_log = RunLog(await self._runs_store.async_load())
        except Exception:  # noqa: BLE001
            self.run_log = RunLog()
        try:
            self.room_log = RoomLog(await self._rooms_store.async_load())
        except Exception:  # noqa: BLE001
            self.room_log = RoomLog()

    def _note_rooms(self, vmap: VacuumMap | None) -> None:
        """Works out in the background which rooms the last run cleaned."""
        if vmap is None or not self.last_run or not self.last_run.get("path"):
            return
        run = self.last_run

        async def _work() -> None:
            if await self.hass.async_add_executor_job(self.room_log.add_run, vmap, run):
                self._rooms_store.async_delay_save(lambda: self.room_log.data, 5)
                self.async_update_listeners()

        self.entry.async_create_background_task(self.hass, _work(), f"{DOMAIN} rooms cleaned")

    def _track_run(self, s: MapState, now: float) -> None:
        """Notes when a cleaning starts and ends; keeps the path and the area of the last one."""
        if self.run_log.update(s.active, s.robot, now):
            self._runs_store.async_delay_save(self.run_log.stored, 30)
        path = list(s.vmap.path) if s.vmap else []
        if s.active and not self._was_active:
            self._run = {"start": now}
        if s.active and self._run is not None:
            self._run["path"] = path or self._run.get("path", [])
        if not s.active and self._was_active and self._run is not None:
            p = path or self._run.get("path") or []
            self.last_run = {"start": self._run["start"], "end": now, "minutes": round((now - self._run["start"]) / 60),
                             "area_m2": path_area_m2(p), "path": p}
            self._run = None
            self._store.async_delay_save(lambda: self.last_run, 5)
            self._note_rooms(s.vmap)
        elif not s.active and self.last_run and now - self.last_run.get("end", 0) < 180 and len(path) > len(self.last_run.get("path") or []):
            # The final map often arrives a little after the robot reports it is done.
            self.last_run = {**self.last_run, "path": path, "area_m2": path_area_m2(path)}
            self._store.async_delay_save(lambda: self.last_run, 5)
            self._note_rooms(s.vmap)
        elif not self._rooms_seeded and s.vmap is not None and not s.active:
            # After an upgrade: the last run from before this version counts too.
            self._note_rooms(s.vmap)
        if s.vmap is not None:
            self._rooms_seeded = True
        self._was_active = s.active

    def last_run_summary(self) -> dict | None:
        if not self.last_run:
            return None
        return {k: self.last_run.get(k) for k in ("start", "end", "minutes", "area_m2")}

    def consumables(self) -> dict[str, dict]:
        """Brushes, filter, mop … from the sensors on the robot's own device."""
        vac = self.vacuum_entity
        ereg = er.async_get(self.hass)
        ent = ereg.async_get(vac) if vac else None
        if not ent or not ent.device_id:
            return {}
        rows = []
        for e in er.async_entries_for_device(ereg, ent.device_id):
            if e.domain != "sensor" or e.platform == DOMAIN:
                continue
            st = self.hass.states.get(e.entity_id)
            if st is None:
                continue
            rows.append({"entity_id": e.entity_id, "name": e.original_name or e.name or st.attributes.get("friendly_name"),
                         "state": st.state, "unit": st.attributes.get("unit_of_measurement")})
        return consumables.classify(rows)

    # ------------------------------------------------------------------ update

    async def _async_update_data(self) -> MapState:
        if self.source == SOURCE_BRIDGE:
            return await self._update_bridge()
        if self.source == SOURCE_ROBOROCK:
            return await self._update_roborock_bridge()
        if self.is_roborock:
            return await self._update_roborock_cloud()
        if self.is_dreame:
            return await self._update_dreame_cloud()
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
            active = self._status_active(values.get(self.status_prop[:2]))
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
        self._track_run(s, now)
        return s

    def _status_active(self, st) -> bool:
        if st is None:
            return False
        if self.status_prop[2] is None:  # Dreame / Roborock
            return st in (roborock.ACTIVE_STATES if self.is_roborock else dreame.ACTIVE_STATES)
        return st not in self.status_prop[2]

    def _finish(self, s: MapState, active: bool, now: float) -> MapState:
        if s.vmap is not None and not s.robot and s.vmap.charger:
            s.robot = {**s.vmap.charger}
        s.room = s.vmap.room_at(s.robot["x"], s.robot["y"]) if (s.vmap and s.robot) else None
        s.active = bool(active)
        s.updated = now
        if s.active:
            self._idle_fetches = 0
        else:
            self._idle_fetches += 1
        fast = s.active or self._idle_fetches <= 3
        self.update_interval = timedelta(seconds=self._opt(OPT_INTERVAL_ACTIVE if fast else OPT_INTERVAL_IDLE))
        self._track_run(s, now)
        return s

    # ------------------------------------------------------------------ Dreame on a Xiaomi Home account

    async def _update_dreame_cloud(self) -> MapState:
        s = self._state
        now = time.time()
        active = self._is_active_from_entity()
        try:
            if active is None:
                vals = await self._with_login(lambda: self.cloud.get_props(self.did, [(2, 1)]))
                active = self._status_active(vals.get((2, 1)))
            raw, key, info = await self._with_login(self._dreame_fetch)
        except ConfigEntryAuthFailed:
            raise
        except FailedConnectionError as err:
            if s.vmap is None:
                raise UpdateFailed(f"Xiaomi cloud: {err}") from err
            return self._finish(s, bool(active), now)
        s.debug = {"request": info}
        if raw:
            h = hashlib.sha1(raw if isinstance(raw, bytes) else raw.encode()).hexdigest()
            if h != s.raw_hash:
                try:
                    binary = await self.hass.async_add_executor_job(dreame.decode_raw, raw, self.model, key)
                    vmap = await self.hass.async_add_executor_job(dreame.parse_binary, binary)
                except Exception as err:  # noqa: BLE001
                    s.debug["parse_error"] = repr(err)
                    if s.vmap is None:
                        raise UpdateFailed(f"Could not decode the Dreame map ({err}); see diagnostics") from err
                else:
                    s.vmap, s.raw_hash, s.map_changed, s.robot = vmap, h, now, vmap.robot
                    s.debug["payload_keys"] = vmap.stats.get("keys")
        elif s.vmap is None:
            raise UpdateFailed("The vacuum sent no map (is it online?)")
        return self._finish(s, bool(active), now)

    async def _dreame_fetch(self) -> tuple[bytes | str | None, str | None, dict]:
        """Ask the robot (through the cloud) for a full map; returns (data, key, debug)."""
        req = {"req_type": 1, "frame_type": "I", "force_type": 1}
        r = await self.cloud.call(
            f"/v2/home/rpc/{self.did}",
            {"method": "action", "params": {"did": self.did, "siid": 6, "aiid": 1,
                                             "in": [{"piid": 2, "value": json.dumps(req, separators=(",", ":"))}]}},
        )
        res = (r or {}).get("result") or {}
        out = res.get("out") if isinstance(res, dict) else None
        obj = inline = None
        for prop in out or []:
            v, piid = prop.get("value"), prop.get("piid")
            if v in (None, ""):
                continue
            if piid == 3:
                obj = v
            elif piid == 1:
                inline = v
            elif piid == 13 and not (obj or inline):
                parts = str(v).split(",")
                if parts[0] == "0" and len(parts) > 1:
                    inline = parts[1]
                elif len(parts) > 1:
                    obj = ",".join(parts[1:])
        if not obj and not inline:
            vals = await self.cloud.get_props(self.did, [(6, 3)])
            v = vals.get((6, 3))
            if v:
                try:
                    v = json.loads(v)[0] if str(v).startswith("[") else v
                except ValueError:
                    pass
                obj = v
        info = {"code": res.get("code") if isinstance(res, dict) else None, "object": bool(obj), "inline": bool(inline)}
        if inline:
            return inline, None, info
        if not obj:
            return None, None, info
        name, _, key = str(obj).partition(",")
        url = await self.cloud.get_file_url(name)
        info["object_name"] = name
        if not url:
            return None, None, info
        return await self.cloud.download(url), (key or None), info

    # ------------------------------------------------------------------ Roborock on a Xiaomi Home account

    async def _update_roborock_cloud(self) -> MapState:
        s = self._state
        now = time.time()
        active = self._is_active_from_entity()
        try:
            if active is None:
                st = await self._with_login(lambda: self.cloud.rpc(self.did, "get_status"))
                code = (st[0] if isinstance(st, list) and st else st or {}).get("state") if st else None
                active = self._status_active(code)
            if now - self._room_names_at > ROOM_NAMES_EVERY:
                try:
                    self._home_rooms = await self._with_login(self.cloud.get_home_rooms) or self._home_rooms
                    mapping = await self._with_login(lambda: self.cloud.rpc(self.did, "get_room_mapping"))
                    self._rr_names = roborock.room_names_from_mapping(mapping, self._home_rooms) or self._rr_names
                    self._room_names_at = now
                except FailedConnectionError as err:
                    _LOGGER.debug("Room names not available: %s", err)
            res = await self._with_login(lambda: self.cloud.rpc(self.did, "get_map_v1"))
            name = res[0] if isinstance(res, list) and res else res if isinstance(res, str) else None
            raw = None
            if name and name != "retry":
                url = await self._with_login(lambda: self.cloud.get_roborock_map_url(name))
                if url:
                    raw = await self.cloud.download(url)
        except ConfigEntryAuthFailed:
            raise
        except FailedConnectionError as err:
            if s.vmap is None:
                raise UpdateFailed(f"Xiaomi cloud: {err}") from err
            return self._finish(s, bool(active), now)
        s.debug = {"map_name": name, "rooms_named": len(self._rr_names)}
        if raw:
            await self._apply_roborock(raw, now)
        elif s.vmap is None:
            raise UpdateFailed("The vacuum sent no map yet (is it online?)")
        return self._finish(s, bool(active), now)

    async def _apply_roborock(self, raw: bytes, now: float) -> None:
        s = self._state
        h = hashlib.sha1(raw + repr(sorted(self._rr_names.items())).encode()).hexdigest()
        if h == s.raw_hash:
            return
        try:
            vmap = await self.hass.async_add_executor_job(roborock.parse_roborock, raw, self._rr_names)
        except Exception as err:  # noqa: BLE001
            s.debug["parse_error"] = repr(err)
            if s.vmap is None:
                raise UpdateFailed(f"Could not decode the Roborock map ({err}); see diagnostics") from err
            return
        s.vmap, s.raw_hash, s.map_changed, s.robot = vmap, h, now, vmap.robot

    # ------------------------------------------------------------------ Roborock app, via the built-in Roborock integration

    async def _update_roborock_bridge(self) -> MapState:
        s = self._state
        now = time.time()
        entry = self.hass.config_entries.async_get_entry(self.entry.data[CONF_BRIDGE_ENTRY])
        coords = getattr(entry, "runtime_data", None) if entry else None
        coord = None
        for c in roborock.map_coordinators(coords):
            if roborock.coordinator_duid(c) == str(self.entry.data[CONF_DUID]):
                coord = c
        api = getattr(coord, "properties_api", None)
        if api is None:
            if s.vmap is None:
                raise UpdateFailed("The Roborock integration is not loaded (or the robot has no map)")
            return self._finish(s, bool(self._is_active_from_entity()), now)
        active = bool(self._is_active_from_entity())
        content = getattr(api, "map_content", None)
        # While it cleans, ask for the current map ourselves (the integration refreshes it more rarely).
        if active and content is not None and now - self._rr_last_refresh >= max(10.0, float(self._opt(OPT_INTERVAL_ACTIVE))):
            self._rr_last_refresh = now
            try:
                await content.refresh()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Roborock map refresh failed: %s", err)
        raw = getattr(content, "raw_api_response", None)
        home = getattr(api, "home", None)
        if not raw and home is not None:
            cur = getattr(home, "current_map_data", None)
            mc = (getattr(home, "home_map_content", None) or {}).get(getattr(cur, "map_flag", None))
            raw = getattr(mc, "raw_api_response", None)
        try:
            rooms = getattr(home, "current_rooms", None) or []
            self._rr_names = {int(r.segment_id): str(r.name) for r in rooms if getattr(r, "segment_id", None) is not None}
        except (TypeError, ValueError):
            pass
        s.debug = {"source": "roborock", "rooms_named": len(self._rr_names), "has_map": bool(raw)}
        if raw:
            await self._apply_roborock(bytes(raw), now)
        elif s.vmap is None:
            raise UpdateFailed("The Roborock integration has no map for this robot yet")
        return self._finish(s, active, now)

    # ------------------------------------------------------------------ Dreamehome / MOVAhome via the Dreame Vacuum integration

    async def _update_bridge(self) -> MapState:
        s = self._state
        now = time.time()
        coord = self.hass.data.get(DREAME_DOMAIN, {}).get(self.entry.data[CONF_BRIDGE_ENTRY])
        device = getattr(coord, "device", None) if coord else None
        status = getattr(device, "status", None)
        md = getattr(status, "current_map", None) if status else None
        if md is None:
            if s.vmap is None:
                raise UpdateFailed("Dreame Vacuum has no map yet (is it loaded and logged in?)")
            return self._finish(s, bool(self._is_active_from_entity()), now)
        key = (id(md), getattr(md, "frame_id", None), getattr(md, "last_updated", None), getattr(md, "timestamp_ms", None),
               getattr(getattr(md, "robot_position", None), "x", None), getattr(getattr(md, "robot_position", None), "y", None))
        if key != s.raw_hash:
            try:
                vmap = await self.hass.async_add_executor_job(dreame.from_tasshack, md)
            except Exception as err:  # noqa: BLE001
                s.debug = {"parse_error": repr(err)}
                if s.vmap is None:
                    raise UpdateFailed(f"Could not read the Dreame Vacuum map ({err})") from err
            else:
                s.vmap, s.raw_hash, s.map_changed, s.robot = vmap, key, now, vmap.robot
                s.debug = {"source": "dreame_vacuum", "rooms": len(vmap.rooms)}
        return self._finish(s, bool(self._is_active_from_entity()), now)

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
            if s.active:
                out["area_m2"] = path_area_m2(s.vmap.path)
        out["last_run"] = self.last_run
        out["consumables"] = self.consumables()
        return out
