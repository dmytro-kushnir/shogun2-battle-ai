"""Game speed: battle time against wall time, measured by the server for every battle.

The player can run a battle at a raised speed (the game's fast-forward) or pause it. The LLM general plans in wall
time, so the speed changes how much battle passes while it thinks; the study must report it. The bridge sends
battle time with every state; the server notes the wall time it saw each new tick and compares the two over
windows of WINDOW_S seconds of wall time.

summary() -> {"mean": battle s per wall s while the battle ran (pauses excluded), "median": of the windows,
"max": fastest window, "paused_s": wall seconds with the battle clock stopped, "wall_s", "battle_s",
"share_raised": share of running wall time above 1.5x}. Written to runtime/speed-<battle>.json; summary.py copies
it into the battle's summary as "game_speed".
"""
from __future__ import annotations

import time

WINDOW_S = 5.0       # wall seconds per measuring window
GAP_S = 2.0          # no new tick for this long: the game was paused (a tick is 0.5 s of battle time)
PAUSED_BELOW = 0.05  # a window with less battle time than this per wall second counts as paused
RAISED_ABOVE = 1.5


class SpeedMeter:
    def __init__(self) -> None:
        self.samples: list[tuple[float, float]] = []  # (wall time, battle time)

    def add(self, battle_t: float, wall: float | None = None) -> None:
        wall = time.monotonic() if wall is None else wall
        if self.samples and battle_t <= self.samples[-1][1]:
            return  # the same tick seen again
        self.samples.append((wall, battle_t))

    def windows(self) -> list[tuple[float, float]]:
        """(wall seconds, speed) per window of at least WINDOW_S wall seconds. A paused game sends no new ticks,
        so a gap of more than GAP_S between two ticks is a pause: its own window at speed 0."""
        out, i = [], 0
        s = self.samples
        for j in range(1, len(s)):
            gap = s[j][0] - s[j - 1][0]
            if gap > GAP_S:
                dw = s[j - 1][0] - s[i][0]
                if dw > 0:
                    out.append((dw, (s[j - 1][1] - s[i][1]) / dw))
                out.append((gap, (s[j][1] - s[j - 1][1]) / gap))
                i = j
                continue
            dw = s[j][0] - s[i][0]
            if dw >= WINDOW_S:
                out.append((dw, (s[j][1] - s[i][1]) / dw))
                i = j
        if s and s[-1][0] - s[i][0] > 0:  # the last, shorter window
            dw = s[-1][0] - s[i][0]
            out.append((dw, (s[-1][1] - s[i][1]) / dw))
        return out

    def current(self) -> float | None:
        """Speed over the last window (None before one is complete)."""
        s = self.samples
        if len(s) < 2:
            return None
        j = len(s) - 1
        i = j
        while i > 0 and s[j][0] - s[i][0] < WINDOW_S:
            i -= 1
        dw = s[j][0] - s[i][0]
        return (s[j][1] - s[i][1]) / dw if dw >= WINDOW_S else None

    def summary(self) -> dict | None:
        w = self.windows()
        if not w:
            return None
        running = [(dw, v) for dw, v in w if v >= PAUSED_BELOW]
        paused = sum(dw for dw, v in w if v < PAUSED_BELOW)
        run_wall = sum(dw for dw, _ in running)
        speeds = sorted(v for _, v in running)
        return {
            "mean": round(sum(dw * v for dw, v in running) / run_wall, 2) if run_wall else 0.0,
            "median": round(speeds[len(speeds) // 2], 2) if speeds else 0.0,
            "max": round(speeds[-1], 2) if speeds else 0.0,
            "paused_s": round(paused),
            "wall_s": round(sum(dw for dw, _ in w)),
            "battle_s": round(self.samples[-1][1] - self.samples[0][1]),
            "share_raised": round(sum(dw for dw, v in running if v > RAISED_ABOVE) / run_wall, 2) if run_wall else 0.0,
        }
