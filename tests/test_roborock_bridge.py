"""Run: python3 tests/test_roborock_bridge.py — finding robots in HA's Roborock integration."""

import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pkg = types.ModuleType("glow_vacuum_map")
pkg.__path__ = [os.path.join(ROOT, "custom_components", "glow_vacuum_map")]
sys.modules["glow_vacuum_map"] = pkg
from glow_vacuum_map import roborock  # noqa: E402

NS = types.SimpleNamespace


def dev(duid, name, model):
    return NS(duid=duid, name=name, product=NS(model=model))


V1 = NS(duid="a1", _device=dev("a1", "Stue", "roborock.vacuum.a75"), properties_api=object(), device_info={})
Q7 = NS(_device=dev("q7", "Gang", "roborock.vacuum.sc05"), device_info={})  # B01: no properties_api, no duid attr


class Registry:  # Home Assistant 2025.10+: RoborockCoordinators
    def __init__(self, *cs):
        self._c = {roborock.coordinator_duid(c): c for c in cs}

    def values(self):
        return list(self._c.values())


def test_registry():
    data = Registry(V1, Q7)
    assert [roborock.coordinator_duid(c) for c in roborock.map_coordinators(data)] == ["a1"]
    assert len(roborock.all_coordinators(data)) == 2
    assert roborock.coordinator_label(Q7) == ("Gang", "roborock.vacuum.sc05")


def test_old_dataclass():
    data = NS(v1=[V1], a01=[])
    assert roborock.map_coordinators(data) == [V1]


def test_empty():
    assert roborock.all_coordinators(None) == []
    assert roborock.map_coordinators(NS()) == []


if __name__ == "__main__":
    test_registry()
    test_old_dataclass()
    test_empty()
    print("ok")
