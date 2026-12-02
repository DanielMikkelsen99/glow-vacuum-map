"""Run: python3 tests/test_commands.py — what is sent to clean chosen rooms."""

import json
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pkg = types.ModuleType("glow_vacuum_map")
pkg.__path__ = [os.path.join(ROOT, "custom_components", "glow_vacuum_map")]
sys.modules["glow_vacuum_map"] = pkg
from glow_vacuum_map import commands  # noqa: E402


def test_xiaomi():
    steps = commands.plan("xiaomi", [8, 19], "mop")
    assert steps[0] == ("set_prop", (2, 4, 2))
    assert steps[1] == ("action", (2, 16, [{"piid": 15, "value": "8,19"}]))


def test_dreame():
    steps = commands.plan("dreame", [3, 5], "both")
    assert steps[0] == ("set_prop", (4, 23, 2))
    s, a, params = steps[1][1]
    assert (s, a) == (4, 1) and params[0] == {"piid": 1, "value": 18}
    assert json.loads(params[1]["value"]) == {"selects": [[3, 1, 1, 2, 1], [5, 1, 1, 2, 2]]}


def test_roborock():
    steps = commands.plan("roborock", [16, 17], "vacuum")
    assert steps[0] == ("rpc", ("set_water_box_custom_mode", [200]))
    assert steps[-1] == ("rpc", ("app_segment_clean", [{"segments": [16, 17], "repeat": 1}]))
    assert [s[1][0] for s in commands.plan("roborock", [1], "mop")] == ["set_custom_mode", "set_water_box_custom_mode", "app_segment_clean"]


def test_pick_option():
    opts = ["sweeping", "mopping", "sweeping_and_mopping", "mopping_after_sweeping"]
    assert commands.pick_option(opts, "vacuum") == "sweeping"
    assert commands.pick_option(opts, "both") == "sweeping_and_mopping"
    assert commands.pick_option(["Sweeping and mopping", "Mopping"], "both") == "Sweeping and mopping"
    assert commands.pick_option(["x"], "mop") is None


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
