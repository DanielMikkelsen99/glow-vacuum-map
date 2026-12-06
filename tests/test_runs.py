"""Run: python3 tests/test_runs.py  (no Home Assistant needed)."""

import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("gvm_runs", os.path.join(ROOT, "custom_components", "glow_vacuum_map", "runs.py"))
runs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runs)

DAY = 24 * 3600
t0 = 1_800_000_000

log = runs.RunLog()
# Docked: nothing is logged.
assert not log.update(False, {"x": 0, "y": 0}, t0)
assert log.runs() == []

# A run: points every 5 s, small wobbles are skipped.
assert log.update(True, {"x": 0, "y": 0}, t0 + 10)
assert not log.update(True, {"x": 20, "y": 10}, t0 + 15)  # moved less than 60 mm
for i in range(1, 50):
    log.update(True, {"x": i * 100, "y": (i % 2) * 300}, t0 + 10 + i * 5)
cur = log.runs()
assert len(cur) == 1 and cur[0]["end"] is None and len(cur[0]["points"]) == 50, cur
assert cur[0]["points"][1] == [100, 300, t0 + 15]
# A restart mid-run stores it closed at its last point.
assert log.stored()[0]["end"] == t0 + 10 + 49 * 5

# The run ends.
assert log.update(False, {"x": 0, "y": 0}, t0 + 400)
done = log.runs()[0]
assert done["end"] == t0 + 400 and done["start"] == t0 + 10

# A long run is thinned to the limit, keeping its first and last point.
for i in range(3000):
    log.update(True, {"x": (i % 2) * 1000, "y": i}, t0 + 1000 + i * 5)
log.update(False, None, t0 + 20000)
long = log.runs()[1]["points"]
assert len(long) == runs.MAX_POINTS and long[0][2] == t0 + 1000 and long[-1][2] == t0 + 1000 + 2999 * 5, len(long)

# Back from the store.
log2 = runs.RunLog(log.stored())
assert len(log2.runs()) == 2

# A day later the first run is dropped, the second a little later.
assert log2.update(False, None, t0 + 400 + DAY + 1)
assert len(log2.runs()) == 1
log2.update(False, None, t0 + 20000 + DAY + 1)
assert log2.runs() == []

# A one-point run (started and stopped at once) is not kept.
log3 = runs.RunLog()
log3.update(True, {"x": 5, "y": 5}, t0)
log3.update(False, None, t0 + 5)
assert log3.runs() == []

print("runs ok")
