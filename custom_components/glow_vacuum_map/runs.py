"""The robot's runs of the last 24 hours, with a time on every point.

Glow Floorplan's timeline reads them from the position sensor's `runs`
attribute to draw where the robot drove and to replay it. Positions are not
written to Home Assistant's database (the attribute is unrecorded); the log is
kept here and in the integration's own store, and runs older than a day are
dropped. No Home Assistant imports, so it can be tested on its own.
"""

from __future__ import annotations

KEEP_S = 24 * 3600
MIN_STEP_MM = 60  # a new point once the robot has moved this far
MAX_POINTS = 500  # per run; longer runs are thinned evenly
MIN_POINTS = 2


class RunLog:
    def __init__(self, runs: list[dict] | None = None) -> None:
        self._runs: list[dict] = [r for r in (runs or []) if isinstance(r, dict) and r.get("points")]
        self._cur: dict | None = None

    def update(self, active: bool, robot: dict | None, now: float) -> bool:
        """Adds the robot's pose while it works. True when something changed (worth saving)."""
        changed = self.prune(now)
        if active and robot and robot.get("x") is not None and robot.get("y") is not None:
            pt = [round(float(robot["x"])), round(float(robot["y"])), round(now)]
            if self._cur is None:
                self._cur = {"start": round(now), "end": None, "points": [pt]}
                self._runs.append(self._cur)
                return True
            last = self._cur["points"][-1]
            if abs(pt[0] - last[0]) + abs(pt[1] - last[1]) >= MIN_STEP_MM:
                self._cur["points"].append(pt)
                if len(self._cur["points"]) > MAX_POINTS * 2:
                    self._cur["points"] = _thin(self._cur["points"], MAX_POINTS)
                return True
            return changed
        if not active and self._cur is not None:
            self._cur["end"] = round(now)
            self._cur["points"] = _thin(self._cur["points"], MAX_POINTS)
            if len(self._cur["points"]) < MIN_POINTS:
                self._runs.remove(self._cur)
            self._cur = None
            return True
        return changed

    def prune(self, now: float) -> bool:
        """Drops runs that ended more than a day ago."""
        before = len(self._runs)
        self._runs = [r for r in self._runs if r is self._cur or (r.get("end") or now) >= now - KEEP_S]
        return len(self._runs) != before

    def runs(self) -> list[dict]:
        """For the sensor attribute: finished runs and the one in progress (end null)."""
        return [{"start": r["start"], "end": r["end"], "points": _thin(r["points"], MAX_POINTS)} for r in self._runs if len(r["points"]) >= MIN_POINTS or r is self._cur]

    def stored(self) -> list[dict]:
        """For the store: only finished runs (a run cut off by a restart is closed at its last point)."""
        out = [dict(r) for r in self._runs if r is not self._cur]
        if self._cur and len(self._cur["points"]) >= MIN_POINTS:
            out.append({**self._cur, "end": self._cur["points"][-1][2]})
        return out


def _thin(points: list[list[int]], limit: int) -> list[list[int]]:
    """Keeps at most `limit` points, evenly spread, always with the first and the last."""
    n = len(points)
    if n <= limit:
        return points
    step = (n - 1) / (limit - 1)
    return [points[round(i * step)] for i in range(limit)]
