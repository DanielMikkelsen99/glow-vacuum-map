"""Run: python3 tests/test_relogin.py — a renewed cloud login must not reload the integration."""

import asyncio
import importlib
import os
import sys
import types
from unittest.mock import MagicMock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "custom_components"))


class Generic:
    def __class_getitem__(cls, item):
        return cls


class FakeHomeAssistant:
    """Any module Home Assistant brings along: classes become Generic, the rest a mock."""

    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in ("homeassistant", "voluptuous", "aiohttp", "yarl"):
            return importlib.machinery.ModuleSpec(name, self, is_package=True)
        return None

    def create_module(self, spec):
        module = types.ModuleType(spec.name)
        module.__getattr__ = lambda attr: special.get(attr) or MagicMock()
        return module

    def exec_module(self, module):
        module.__path__ = []


special = {n: type(n, (Generic,), {}) for n in ("DataUpdateCoordinator", "ConfigEntry", "CoordinatorEntity")}
special |= {n: type(n, (Exception,), {}) for n in ("UpdateFailed", "ConfigEntryAuthFailed", "HomeAssistantError", "ServiceValidationError")}
special["callback"] = lambda func: func
sys.meta_path.insert(0, FakeHomeAssistant())

for name in [m for m in sys.modules if m.split(".")[0] == "glow_vacuum_map"]:
    del sys.modules[name]  # other tests register a bare package
gvm = importlib.import_module("glow_vacuum_map")
const = importlib.import_module("glow_vacuum_map.const")


class Entries:
    """config_entries with Home Assistant's rule: listeners run only when something changed."""

    def __init__(self):
        self.reloads = 0

    def async_update_entry(self, entry, *, data=None, options=None):
        changed = (data is not None and data != entry.data) or (options is not None and options != entry.options)
        entry.data, entry.options = data or entry.data, options or entry.options
        if changed:
            asyncio.get_running_loop().create_task(gvm._options_updated(self.hass, entry))
        return changed

    async def async_reload(self, entry_id):
        self.reloads += 1


async def _only_settings_reload():
    entries = Entries()
    hass = entries.hass = types.SimpleNamespace(config_entries=entries)
    coord = gvm.MapCoordinator.__new__(gvm.MapCoordinator)
    entry = types.SimpleNamespace(entry_id="e", data={"session": {"t": 1}}, options={}, runtime_data=coord)
    coord.hass, coord.entry, coord.skip_next_reload = hass, entry, False

    async def login(token):
        coord.cloud = types.SimpleNamespace(export=lambda: types.SimpleNamespace(as_dict=lambda: {"t": token}))
        await coord._persist_session()
        await asyncio.sleep(0)

    await login(2)
    assert entry.data["session"] == {"t": 2} and entries.reloads == 0  # saved, not reloaded
    await login(2)  # same session: no listener runs, and nothing is left waiting
    assert coord.skip_next_reload is False

    entries.async_update_entry(entry, options={"image_scale": 6})
    await asyncio.sleep(0)
    assert entries.reloads == 1  # changed settings still reload
    entries.async_update_entry(entry, data={"session": {"t": 3}})
    await asyncio.sleep(0)
    assert entries.reloads == 2  # and so does a login the user renewed


def test_only_settings_reload():
    asyncio.run(_only_settings_reload())


def test_place_names_follow_the_language():
    assert const.place_name("da", "charger") == "Ladestation" and const.place_name("da", "unknown") == "Ukendt"
    assert const.place_name("en-GB", "charger") == "Charging station"
    assert const.place_name("de", "unknown") == "Unknown" and const.place_name(None, "unknown") == "Unknown"


if __name__ == "__main__":
    test_only_settings_reload()
    test_place_names_follow_the_language()
    print("ok")
