"""PROBE (a test battle, not a research run): how does a unit take up the yari wall?

The game's data give spear ashigaru the ability `pike_wall_formation` (db unit_to_unit_abilities_junctions); our
ability list leaves formations out because no probe had shown how a script switches one on. The bridge already
has two generic commands, `ability` (perform_special_ability) and `formation` (change_formation), so this needs no
Lua change. `--commander probe` takes ONE spear unit of the commanded side, halts it, then tries each way in
WAYS in turn: it sends the order, waits CHECK_S, and logs whether the game refused it and how the unit's frontage
(w) and its reported ability changed. A way that is accepted and changes the frontage by over CHANGE_SHARE stops the
probe. Everything else stays with the game's AI. Results: the server log and runtime/probe-<battle>.jsonl.
"""
from __future__ import annotations

import json
import logging

from . import report

log = logging.getLogger("s2ai")

SPEAR_TYPES = ("Spear_Yari", "Yari_Ashigaru", "Spear")  # unit types with pike_wall_formation in the data
# Run 1 (20261130-161821): ability "pike_wall_formation" accepted but no wall seen by the author; "pike_wall" is
# not an ability name; change_formation takes only army formations (crane's wing, spear point, ...). Run 2: the
# controller's close_formation and guard_mode (bridge handlers added for this probe), then the ability once more.
# RESULT run 2 (20261130-163058): close_formation and guard_mode accepted, the unit did not stir; the ability
# "pike_wall_formation" -> the author saw the yari wall form, and the unit stepped back ~1.9 m within 4 s (as in
# run 1, 28-32 s: the wall forms, run 1's author missed it). The frontage w never changes, so the probe cannot see
# it. WAY FOUND: perform_special_ability("pike_wall_formation") (command {"cmd": "ability"}).
WAYS = [
    {"cmd": "close_formation", "on": True},
    {"cmd": "guard_mode", "on": True},
    {"cmd": "ability", "ability": "pike_wall_formation"},
]
START_S = 20.0      # after the battle timer starts (deployment is over)
SETTLE_S = 6.0      # after the halt, before the first way
CHECK_S = 15.0      # after a way, before reading the unit
CHANGE_SHARE = 0.1  # a frontage change over this share counts as a new formation


class FormationProbe:
    def __init__(self, ai: int, battle_id: str, link):
        self.ai = ai
        self.unit: int | None = None
        self.step = -1           # -1: halting; i: way i sent
        self.due = 0.0
        self.before: dict | None = None
        self.err: str | None = None  # the game's refusal of the way sent last (from the bridge's applied message)
        self.done = False
        self.link = link  # link.say: the step is shown in the game, so the author can tell which way formed a wall
        self.out = link.runtime / f"probe-{battle_id}.jsonl"

    def on_applied(self, msg: dict) -> None:
        for e in msg.get("errors") or []:
            if e.get("unit") == self.unit and e.get("cmd") in {w["cmd"] for w in WAYS}:
                self.err = str(e.get("err"))

    def _read(self, u: report.U) -> dict:
        return {"w": round(u.w, 1), "men": u.men, "ability": u.ability, "moving": u.moving}

    def _log(self, rec: dict) -> None:
        log.info("formation probe: %s", rec)
        with self.out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")

    def decide(self, battle) -> tuple[list[int], list[dict]] | None:
        state = battle.state
        if state is None or self.done or state["t"] < START_S:
            return None
        t = state["t"]
        units = {u.id: u for u in report.merge(battle.static, state)}
        if self.unit is None:
            spears = [u for u in units.values() if u.alliance == self.ai and u.fighting_fit and u.kind == "inf"
                      and any(s in u.type for s in SPEAR_TYPES)]
            if not spears:
                self._log({"t": t, "result": "no spear unit on the commanded side"})
                self.done = True
                return None
            self.unit = spears[0].id
            self.due = t + SETTLE_S
            self._log({"t": t, "unit": self.unit, "type": spears[0].type, "start": self._read(spears[0])})
            return [self.unit], [{"cmd": "halt", "unit": self.unit}]
        u = units.get(self.unit)
        if u is None or not u.fighting_fit:
            self._log({"t": t, "result": "the probed unit is gone or routing"})
            self.done = True
            return [], []
        if t < self.due:
            return [self.unit], []
        if self.step >= 0:  # read the result of the last way
            after = self._read(u)
            way = WAYS[self.step]
            err = self.err
            change = abs(after["w"] - self.before["w"]) / max(self.before["w"], 1.0)
            works = err is None and change > CHANGE_SHARE
            self._log({"t": t, "way": way, "refused": err, "before": self.before, "after": after,
                       "frontage_change": round(change, 2), "works": works})
            if works:
                self._log({"t": t, "result": f"FOUND: {way}"})
                self.done = True
                return [self.unit], []
        self.step += 1
        if self.step >= len(WAYS):
            self._log({"t": t, "result": "no way changed the frontage"})
            self.done = True
            return [], []
        self.before = self._read(u)
        self.err = None
        self.due = t + CHECK_S
        order = dict(WAYS[self.step], unit=self.unit)
        self.link.say = f"PROBE step {self.step + 1}/{len(WAYS)}: {WAYS[self.step]}"
        return [self.unit], [order]
