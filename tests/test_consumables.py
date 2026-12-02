"""Run: python3 tests/test_consumables.py — consumables picked from the vacuum's own sensors."""

import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pkg = types.ModuleType("glow_vacuum_map")
pkg.__path__ = [os.path.join(ROOT, "custom_components", "glow_vacuum_map")]
sys.modules["glow_vacuum_map"] = pkg
from glow_vacuum_map import consumables  # noqa: E402


def test_xiaomi_home():
    ents = [
        {"entity_id": "sensor.xiaomi_de_1_d102gl_brush_life_level_p_12_1", "name": "Brush Cleaner Brush Life Level", "state": "72", "unit": "%"},
        {"entity_id": "sensor.xiaomi_de_1_d102gl_brush_left_time_p_12_2", "name": "Brush Cleaner Brush Left Time", "state": "210", "unit": "h"},
        {"entity_id": "sensor.xiaomi_de_1_d102gl_brush_life_level_p_13_1", "name": "Brush Cleaner Brush Life Level", "state": "40", "unit": "%"},
        {"entity_id": "sensor.xiaomi_de_1_d102gl_filter_life_level_p_14_1", "name": "Filter Life Level", "state": "90", "unit": "%"},
        {"entity_id": "sensor.xiaomi_de_1_d102gl_mop_life_level_p_9_1", "name": "Mop Life Level", "state": "15", "unit": "%"},
        {"entity_id": "sensor.xiaomi_de_1_d102gl_dust_bag_life_level_p_19_1", "name": "Dust Bag Life Level", "state": "55", "unit": "%"},
        {"entity_id": "sensor.xiaomi_de_1_d102gl_mop_status_p_2_11", "name": "Mop Status", "state": "1", "unit": None},
        {"entity_id": "sensor.xiaomi_de_1_d102gl_battery_level_p_3_1", "name": "Battery Level", "state": "100", "unit": "%"},
    ]
    r = consumables.classify(ents)
    assert list(r) == ["main_brush", "side_brush", "filter", "mop", "dust_bag"], list(r)
    assert r["main_brush"]["percent"] == 72 and r["main_brush"]["hours"] == 210
    assert r["side_brush"]["percent"] == 40
    assert r["mop"]["name"] == "Moppe"


def test_roborock():
    ents = [
        {"entity_id": "sensor.s7_main_brush_time_left", "name": "Main brush time left", "state": "540000", "unit": "s"},
        {"entity_id": "sensor.s7_side_brush_time_left", "name": "Side brush time left", "state": "100", "unit": "h"},
        {"entity_id": "sensor.s7_filter_time_left", "name": "Filter time left", "state": "4500", "unit": "min"},
        {"entity_id": "sensor.s7_sensor_time_left", "name": "Sensor time left", "state": "15", "unit": "h"},
    ]
    r = consumables.classify(ents)
    assert r["main_brush"]["hours"] == 150 and r["main_brush"]["percent"] == 50, r["main_brush"]
    assert r["side_brush"]["percent"] == 50
    assert r["filter"]["hours"] == 75
    assert r["sensor"]["percent"] == 50


def test_dreame():
    ents = [
        {"entity_id": "sensor.l10s_main_brush_left", "name": "Main Brush Left", "state": "88", "unit": "%"},
        {"entity_id": "sensor.l10s_main_brush_time_left", "name": "Main Brush Time Left", "state": "264", "unit": "h"},
        {"entity_id": "sensor.l10s_side_brush_left", "name": "Side Brush Left", "state": "60", "unit": "%"},
        {"entity_id": "sensor.l10s_mop_pad_left", "name": "Mop Pad Left", "state": "30", "unit": "%"},
        {"entity_id": "sensor.l10s_cleaning_mode", "name": "Cleaning mode", "state": "sweeping", "unit": None},
    ]
    r = consumables.classify(ents)
    assert r["main_brush"]["percent"] == 88 and r["main_brush"]["hours"] == 264
    assert r["mop"]["percent"] == 30


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
