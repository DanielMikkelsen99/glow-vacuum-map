"""Config flow: log in to the Xiaomi cloud and pick the vacuum. No IP or token asked."""

from __future__ import annotations

import asyncio
import base64
import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from . import roborock
from .cloud import (
    CaptchaRequired,
    CloudDevice,
    FailedLoginError,
    TwoFactorRequired,
    XiaomiCloud,
    XiaomiCloudError,
)
from .const import (
    CONF_BRIDGE_ENTRY,
    CONF_DID,
    CONF_DUID,
    CONF_MODEL,
    CONF_OWNER,
    CONF_SERVER,
    CONF_SESSION,
    CONF_SOURCE,
    DEFAULTS,
    DREAME_DOMAIN,
    SOURCE_BRIDGE,
    SOURCE_ROBOROCK,
    ROBOROCK_DOMAIN,
    DOMAIN,
    OPT_DARK,
    OPT_INTERVAL_ACTIVE,
    OPT_INTERVAL_IDLE,
    OPT_NAMES,
    OPT_ROTATE,
    OPT_SCALE,
    OPT_VACUUM_ENTITY,
    SUPPORTED_PREFIXES,
)

_LOGGER = logging.getLogger(__name__)
EXTRACTOR = "xiaomi_cloud_map_extractor"


class GlowVacuumMapFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._cloud: XiaomiCloud | None = None
        self._username: str | None = None
        self._password: str | None = None
        self._captcha: CaptchaRequired | None = None
        self._two_factor: TwoFactorRequired | None = None
        self._qr_task: asyncio.Task | None = None
        self._qr: dict[str, str] = {}
        self._devices: list[CloudDevice] = []
        self._device: CloudDevice | None = None

    @staticmethod
    @callback
    def async_get_options_flow(entry: ConfigEntry) -> OptionsFlow:
        return GlowVacuumMapOptions()

    def _new_cloud(self) -> XiaomiCloud:
        return XiaomiCloud(lambda: async_create_clientsession(self.hass))

    # ------------------------------------------------------------------ start

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        options = ["auth_credentials", "auth_qr", "roborock_bridge", "dreame_bridge"]
        if self._extractor_credentials():
            options.insert(0, "auth_import")
        return self.async_show_menu(step_id="user", menu_options=options)

    # ------------------------------------------------------------------ Roborock app

    def _roborock_robots(self) -> tuple[list[dict[str, str]], str | None, dict[str, str]]:
        """Robots with a map in Home Assistant's Roborock integration.

        Returns (robots, abort reason, placeholders); the reason says why the list is empty.
        """
        entries = self.hass.config_entries.async_entries(ROBOROCK_DOMAIN)
        if not entries:
            return [], "no_roborock", {}
        loaded = self.hass.config_entries.async_loaded_entries(ROBOROCK_DOMAIN)
        if not loaded:
            states = ", ".join(sorted({str(getattr(e.state, "value", e.state)) for e in entries}))
            return [], "roborock_not_loaded", {"state": states}
        out: list[dict[str, str]] = []
        others: list[str] = []
        no_runtime = True
        for e in loaded:
            data = getattr(e, "runtime_data", None)
            if data is None:
                continue
            no_runtime = False
            for c in roborock.all_coordinators(data):
                duid = roborock.coordinator_duid(c)
                name, model = roborock.coordinator_label(c)
                if duid and getattr(c, "properties_api", None) is not None:
                    out.append({"entry": e.entry_id, "duid": duid, "name": name, "model": model})
                else:
                    others.append(f"{name} ({model})")
        if out:
            return out, None, {}
        if no_runtime:
            # A custom Roborock integration from HACS (stored in hass.data) replaces the built-in one.
            return [], "roborock_custom", {}
        if others:
            return [], "roborock_no_map", {"robots": ", ".join(others)}
        return [], "roborock_no_robots", {}

    async def async_step_roborock_bridge(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Robots in the Roborock app: read the map from Home Assistant's own Roborock integration."""
        robots, reason, placeholders = self._roborock_robots()
        if not robots:
            _LOGGER.warning("Roborock setup stopped: %s %s", reason, placeholders)
            return self.async_abort(reason=reason or "no_roborock", description_placeholders=placeholders)
        if user_input is None and len(robots) > 1:
            opts = [SelectOptionDict(value=r["duid"], label=f"{r['name']} — {r['model']}") for r in robots]
            return self.async_show_form(
                step_id="roborock_bridge",
                data_schema=vol.Schema({vol.Required(CONF_DUID): SelectSelector(
                    SelectSelectorConfig(options=opts, mode=SelectSelectorMode.LIST))}),
            )
        r = next(x for x in robots if x["duid"] == user_input[CONF_DUID]) if user_input else robots[0]
        await self.async_set_unique_id(f"roborock_{r['duid']}")
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=r["name"],
            data={CONF_SOURCE: SOURCE_ROBOROCK, CONF_BRIDGE_ENTRY: r["entry"], CONF_DUID: r["duid"], CONF_DID: r["duid"], CONF_MODEL: r["model"]},
        )

    # ------------------------------------------------------------------ Dreamehome / MOVAhome

    async def async_step_dreame_bridge(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Robots in the Dreamehome / MOVAhome apps: read the map from the Dreame Vacuum integration."""
        entries = self.hass.config_entries.async_loaded_entries(DREAME_DOMAIN)
        if not entries:
            return self.async_abort(reason="no_dreame_vacuum")
        if user_input is None and len(entries) > 1:
            opts = [SelectOptionDict(value=e.entry_id, label=e.title) for e in entries]
            return self.async_show_form(
                step_id="dreame_bridge",
                data_schema=vol.Schema({vol.Required(CONF_BRIDGE_ENTRY): SelectSelector(
                    SelectSelectorConfig(options=opts, mode=SelectSelectorMode.LIST))}),
            )
        eid = user_input[CONF_BRIDGE_ENTRY] if user_input else entries[0].entry_id
        entry = next(e for e in entries if e.entry_id == eid)
        coord = self.hass.data.get(DREAME_DOMAIN, {}).get(eid)
        info = getattr(getattr(coord, "device", None), "info", None)
        model = getattr(info, "model", None) or entry.data.get("model") or "dreame.vacuum"
        did = str(entry.data.get("did") or entry.unique_id or eid)
        await self.async_set_unique_id(f"dreame_{did}")
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=entry.title,
            data={CONF_SOURCE: SOURCE_BRIDGE, CONF_BRIDGE_ENTRY: eid, CONF_DID: did, CONF_MODEL: model},
        )

    def _extractor_credentials(self) -> tuple[str, str] | None:
        """Login from an existing Xiaomi Cloud Map Extractor entry, if there is one."""
        for e in self.hass.config_entries.async_entries(EXTRACTOR):
            u, p = e.data.get(CONF_USERNAME), e.data.get(CONF_PASSWORD)
            if u and p:
                return u, p
        return None

    async def async_step_auth_import(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        creds = self._extractor_credentials()
        if not creds:
            return await self.async_step_auth_credentials()
        return await self._login(*creds, step="auth_credentials")

    async def async_step_auth_credentials(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            return await self._login(user_input[CONF_USERNAME], user_input[CONF_PASSWORD], step="auth_credentials")
        return self.async_show_form(
            step_id="auth_credentials",
            data_schema=vol.Schema({vol.Required(CONF_USERNAME, default=self._username or ""): str, vol.Required(CONF_PASSWORD): str}),
            errors=errors,
        )

    async def _login(self, username: str, password: str, step: str) -> ConfigFlowResult:
        self._username, self._password = username, password
        self._cloud = self._new_cloud()
        try:
            await self._cloud.login(username, password)
        except CaptchaRequired as e:
            self._captcha = e
            return await self.async_step_auth_captcha()
        except TwoFactorRequired as e:
            self._two_factor = e
            return await self.async_step_auth_two_factor()
        except XiaomiCloudError:
            return self.async_show_form(
                step_id="auth_credentials",
                data_schema=vol.Schema({vol.Required(CONF_USERNAME, default=username): str, vol.Required(CONF_PASSWORD): str}),
                errors={"base": "cloud_login_error"},
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Unexpected error logging in to the Xiaomi cloud")
            return self.async_abort(reason="unknown")
        return await self._after_auth()

    async def async_step_auth_captcha(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._cloud.continue_with_captcha(user_input["captcha_code"])
                return await self._after_auth()
            except CaptchaRequired as e:
                self._captcha = e
                errors["captcha_code"] = "invalid_captcha"
            except TwoFactorRequired as e:
                self._two_factor = e
                return await self.async_step_auth_two_factor()
            except XiaomiCloudError:
                errors["base"] = "cloud_login_error"
        return self.async_show_form(
            step_id="auth_captcha",
            data_schema=vol.Schema({vol.Required("captcha_code"): str}),
            errors=errors,
            description_placeholders={"captcha_image_b64": base64.b64encode(self._captcha.image_data).decode()},
        )

    async def async_step_auth_two_factor(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._cloud.continue_with_two_factor(user_input["code"].strip(), self._two_factor)
                return await self._after_auth()
            except XiaomiCloudError as err:
                _LOGGER.debug("2FA failed: %s", err)
                errors["base"] = "invalid_code"
        return self.async_show_form(step_id="auth_two_factor", data_schema=vol.Schema({vol.Required("code"): str}), errors=errors)

    async def async_step_auth_qr(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._qr_task is None:
            self._cloud = self._new_cloud()
            try:
                img, link = await self._cloud.qr_start()
            except XiaomiCloudError:
                return self.async_abort(reason="qr_code_unavailable")
            self._qr = {"qr_image_b64": base64.b64encode(img).decode(), "login_link": link}
            self._qr_task = self.hass.async_create_task(self._cloud.qr_wait())
        if self._qr_task.done():
            if self._qr_task.exception():
                return self.async_show_progress_done(next_step_id="qr_failed")
            return self.async_show_progress_done(next_step_id="after_auth")
        return self.async_show_progress(
            step_id="auth_qr", progress_action="wait_for_login", description_placeholders=self._qr, progress_task=self._qr_task
        )

    async def async_step_qr_failed(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_abort(reason="cannot_connect")

    async def async_step_after_auth(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._after_auth()

    # ------------------------------------------------------------------ device

    async def _after_auth(self) -> ConfigFlowResult:
        if self.source == "reauth":
            entry = self._get_reauth_entry()
            self._cloud.server = entry.data[CONF_SERVER]
            return self.async_update_reload_and_abort(entry, data_updates=self._entry_data_auth())
        try:
            devices = await self._cloud.get_devices()
        except FailedLoginError:
            return self.async_abort(reason="cloud_login_error")
        self._devices = [d for d in devices if "vacuum" in d.spec_type or ".vacuum." in d.model]
        if not self._devices:
            return self.async_abort(reason="no_devices")
        if len(self._devices) == 1:
            self._device = self._devices[0]
            return await self.async_step_confirm()
        return await self.async_step_select()

    async def async_step_select(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._device = next(d for d in self._devices if d.did == user_input[CONF_DID])
            return await self.async_step_confirm()
        opts = [SelectOptionDict(value=d.did, label=f"{d.name} — {d.model} [{d.server}]") for d in self._devices]
        return self.async_show_form(
            step_id="select",
            data_schema=vol.Schema({vol.Required(CONF_DID): SelectSelector(SelectSelectorConfig(options=opts, mode=SelectSelectorMode.LIST))}),
        )

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        d = self._device
        await self.async_set_unique_id(d.did)
        self._abort_if_unique_id_configured()
        supported = d.model.startswith(SUPPORTED_PREFIXES)
        if user_input is not None:
            self._cloud.server = d.server
            data = {
                **self._entry_data_auth(),
                CONF_DID: d.did, CONF_MODEL: d.model, CONF_SERVER: d.server, CONF_OWNER: d.owner_id,
            }
            options = {k: v for k, v in user_input.items() if v}
            return self.async_create_entry(title=d.name, data=data, options=options)
        return self.async_show_form(
            step_id="confirm",
            data_schema=vol.Schema({vol.Optional(OPT_VACUUM_ENTITY): EntitySelector(EntitySelectorConfig(domain="vacuum"))}),
            description_placeholders={"name": d.name, "model": d.model, "server": d.server,
                                      "warning": "" if supported else "⚠️ Denne model er ikke testet – kortformatet kan være anderledes."},
        )

    def _entry_data_auth(self) -> dict[str, Any]:
        return {CONF_SESSION: self._cloud.export().as_dict(), CONF_USERNAME: self._username, CONF_PASSWORD: self._password}

    # ------------------------------------------------------------------ reauth

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        self._username = entry_data.get(CONF_USERNAME)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_show_menu(step_id="reauth_method", menu_options=["auth_credentials", "auth_qr"])
        return self.async_show_form(step_id="reauth_confirm")


class GlowVacuumMapOptions(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        o = {**DEFAULTS, **self.config_entry.options}
        vac = {"suggested_value": o.get(OPT_VACUUM_ENTITY)} if o.get(OPT_VACUUM_ENTITY) else {}
        schema = vol.Schema(
            {
                vol.Optional(OPT_VACUUM_ENTITY, description=vac): EntitySelector(EntitySelectorConfig(domain="vacuum")),
                vol.Required(OPT_INTERVAL_ACTIVE, default=o[OPT_INTERVAL_ACTIVE]): NumberSelector(
                    NumberSelectorConfig(min=3, max=60, step=1, unit_of_measurement="s", mode=NumberSelectorMode.BOX)),
                vol.Required(OPT_INTERVAL_IDLE, default=o[OPT_INTERVAL_IDLE]): NumberSelector(
                    NumberSelectorConfig(min=60, max=3600, step=10, unit_of_measurement="s", mode=NumberSelectorMode.BOX)),
                vol.Required(OPT_SCALE, default=o[OPT_SCALE]): NumberSelector(NumberSelectorConfig(min=1, max=8, step=1, mode=NumberSelectorMode.SLIDER)),
                vol.Required(OPT_ROTATE, default=str(o[OPT_ROTATE])): SelectSelector(
                    SelectSelectorConfig(options=["0", "90", "180", "270"], mode=SelectSelectorMode.DROPDOWN)),
                vol.Required(OPT_NAMES, default=o[OPT_NAMES]): BooleanSelector(),
                vol.Required(OPT_DARK, default=o[OPT_DARK]): BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
