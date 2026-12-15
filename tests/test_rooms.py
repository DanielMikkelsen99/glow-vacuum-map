"""Run: python3 tests/test_rooms.py — which rooms a run has cleaned (no Home Assistant needed)."""

import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
for name in [m for m in sys.modules if m.split(".")[0] == "glow_vacuum_map"]:
    del sys.modules[name]
pkg = types.ModuleType("glow_vacuum_map")
pkg.__path__ = [os.path.join(ROOT, "custom_components", "glow_vacuum_map")]
sys.modules["glow_vacuum_map"] = pkg
from glow_vacuum_map import mapdata, rooms  # noqa: E402
import sample_map  # noqa: E402

VMAP = mapdata.parse_payload(sample_map.build_payload(), {20: "Udestue"})
ROOM = {r.id: r for r in VMAP.rooms}
HALL, LIVING = ROOM[24], ROOM[33]


def lanes(room, share=1.0, step=250):
    """Back and forth through the first `share` of a room."""
    x0, y0, x1, y1 = room.bbox
    out, left = [], True
    y = y0 + 100
    while y < y0 + (y1 - y0) * share:
        out += [[x0 + 100, y], [x1 - 100, y]] if left else [[x1 - 100, y], [x0 + 100, y]]
        left, y = not left, y + step
    return out


def run(path, end=1000):
    return {"start": end - 600, "end": end, "path": path}


def test_cleaned_room_counts_and_driving_through_does_not():
    through = [[HALL.center[0], HALL.bbox[1]], [HALL.center[0], HALL.bbox[3]]]
    shares = rooms.coverage(VMAP, through + lanes(LIVING))
    assert shares[LIVING.index] > 0.9 and 0 < shares[HALL.index] < 0.4, shares
    log = rooms.RoomLog()
    assert log.add_run(VMAP, run(through + lanes(LIVING)))
    assert list(log.data) == [rooms.room_key(VMAP, LIVING)]


def test_path_that_grows_afterwards():
    log = rooms.RoomLog()
    assert not log.add_run(VMAP, run(lanes(LIVING, 0.3)))
    assert log.add_run(VMAP, run(lanes(LIVING, 0.7)))
    first = log.data[rooms.room_key(VMAP, LIVING)]["coverage"]
    assert log.add_run(VMAP, run(lanes(LIVING))) and log.data[rooms.room_key(VMAP, LIVING)]["coverage"] > first
    assert not log.add_run(VMAP, run(lanes(LIVING)))  # nothing new


def test_newer_run_wins_and_store_round_trip():
    log = rooms.RoomLog()
    log.add_run(VMAP, run(lanes(LIVING), end=5000))
    log = rooms.RoomLog({**log.data, "broken": None})
    assert not log.add_run(VMAP, run(lanes(LIVING), end=1000))
    assert log.add_run(VMAP, run(lanes(LIVING), end=9000))
    assert [r["end"] for r in log.data.values()] == [9000]


def test_key_per_floor_but_not_per_timestamp():
    key = lambda map_id: rooms.room_key(types.SimpleNamespace(map_id=map_id), HALL)  # noqa: E731
    assert key(1) != key(2) and key(1795953853) == key(1796000000)


def test_empty_path():
    assert rooms.coverage(VMAP, []) == {} and not rooms.RoomLog().add_run(VMAP, run([]))


if __name__ == "__main__":
    for test in [v for k, v in list(globals().items()) if k.startswith("test_")]:
        test()
    print("ok")
