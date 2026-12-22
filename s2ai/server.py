"""The AI server: follows the battle the game streams, decides for the AI side, writes orders back.

    .venv\\Scripts\\python -m s2ai.server                      # the LLM general (Claude via your Claude Code login)
    .venv\\Scripts\\python -m s2ai.server --model opus --effort medium
    .venv\\Scripts\\python -m s2ai.server --commander demo     # no model: every AI unit attacks the nearest enemy
    .venv\\Scripts\\python -m s2ai.server --ai-alliance 1      # which alliance is the AI's (default: guessed)
    .venv\\Scripts\\python -m s2ai.server --model haiku --far-plan-s 20 --conversation-plans 4   # cheaper

Plans that fail are retried with a growing delay; after FAIL_HANDBACK failures in a row, or at once when the
Claude usage limit is reached, the army goes back to the game's own AI (until the limit resets, then planning
resumes). runtime/summary-<battle>.json is written when a battle ends (python -m s2ai.summary: all battles).

Live map: http://127.0.0.1:8765 . Plans are logged to runtime/plans-<battle>.jsonl.
Ctrl+C stops it; the bridge hands every unit back to the game's AI within 15 s.
"""
from __future__ import annotations

import argparse
import atexit
import datetime as dt
import json
import math
import logging
import queue
import re
import subprocess
import threading
import time
import webbrowser
from pathlib import Path

from . import battlemap, memory, report
from .general import DEFAULT_MODEL
from .executor import Executor
from .gamedata import Shogun2Assets, ability_icons, ability_timings, unit_abilities, unit_icons, unit_stats
from .link import GameLink
from .plan import validate
from .summary import side_names, summarize
from .speed import SpeedMeter
from .viewer import Board, lan_addresses, serve

log = logging.getLogger("s2ai")

POLL_S = 0.25
SUMMARY_TICKS = 60  # a running summary every 30 s of battle time
HEARTBEAT_S = 3.0
START_PLANNING_AFTER_S = 900  # if the conflict-phase event never arrives (it came in all 31 battles since
#                               20261113; at 120 s the general planned 9 times during a 460 s deployment, 20261121-090150)
FAIL_HANDBACK = 3             # failed plans in a row before the army goes back to the game's AI
FAR_M = 300.0                 # armies this far apart: plan at most every --far-plan-s


def guess_ai_alliance(start: dict) -> int:
    """The player's army carries the player's difficulty as handicap, every AI army the AI's (Sekigahara: player
    -2, every AI army +2). So the player's army is the one whose handicap no other army shares (with only two
    armies: the lower one), and the AI side is the other alliance - also when an AI ally fights in the player's
    alliance (campaign battle 20261113-185839: enemy +2, player -2, the player's allied army +2). Unknown -> 2."""
    armies = [a for a in start["armies"] if a.get("handicap") is not None]
    hs = [a["handicap"] for a in armies]
    human = [a for a in armies if hs.count(a["handicap"]) == 1]
    if len(human) == 2 and len(armies) == 2:
        human = [min(armies, key=lambda a: a["handicap"])]
    if len(human) == 1:
        others = {a["alliance"] for a in start["armies"]} - {human[0]["alliance"]}
        if len(others) == 1:
            return others.pop()
    return 2


def player_army(start: dict) -> tuple[int, int] | None:
    """(alliance, army) of the human player's army: the army whose handicap no other army shares (see
    guess_ai_alliance); None if that is not clear."""
    armies = [a for a in start["armies"] if a.get("handicap") is not None]
    hs = [a["handicap"] for a in armies]
    human = [a for a in armies if hs.count(a["handicap"]) == 1]
    if len(human) == 2 and len(armies) == 2:
        human = [min(armies, key=lambda a: a["handicap"])]
    return (human[0]["alliance"], human[0]["army"]) if len(human) == 1 else None


def mark_allies(static: dict[int, dict], ai: int, army: int) -> None:
    """Units of our alliance outside the army we command become alliance -ai (allies, see report.is_enemy)."""
    for st in static.values():
        if st.get("alliance") == ai and st.get("army") != army:
            st["alliance"] = -ai


FORWARD_SHARE = 1 / 3   # of the fighting units, for a plan to count as going forward
FORWARD_M = 60.0        # a move this much closer to the enemy's centre counts as an advance


def goes_forward(plan: dict, units, ai: int, siege_attack: bool = False) -> bool:
    """Does the plan send at least FORWARD_SHARE of our fighting units at the enemy (attack, an assault task, or
    a move that takes the group FORWARD_M closer to the enemy's centre)? Attacking a castle, moves do not count:
    siege 20261113-195645 marched columns to staging points for 18 minutes and never climbed."""
    ours = {u.id: u for u in units if u.alliance == ai and u.fighting_fit}
    theirs = [u for u in units if abs(u.alliance) != ai and u.fighting_fit]
    if not ours or not theirs:
        return False
    ex, ey = report.centre(theirs)
    n = 0
    for g in plan.get("groups", []):
        members = [ours[i] for i in g.get("units", []) if i in ours]
        if not members:
            continue
        if g.get("task") in ("attack", "climb", "attack_building", "occupy", "assault", "ai_assault",
                                "ai_attack"):
            n += len(members)
        elif g.get("task") == "move" and g.get("position") and not siege_attack:
            gx, gy = report.centre(members)
            px, py = g["position"][:2]
            if math.hypot(gx - ex, gy - ey) - math.hypot(px - ex, py - ey) >= FORWARD_M:
                n += len(members)
    return n >= FORWARD_SHARE * len(ours)


def conflict(battle) -> bool:
    return battle.phase == "conflict" or (battle.state is not None and battle.state["t"] >= START_PLANNING_AFTER_S)


class DemoCommander:
    """Every AI unit attacks the nearest standing enemy unit; re-targets every RETARGET_S."""

    RETARGET_S = 10.0

    def __init__(self, ai_alliance: int):
        self.ai = ai_alliance
        self.next_at = 0.0

    def decide(self, battle) -> tuple[list[int], list[dict]] | None:
        state = battle.state
        if state is None or state["t"] < self.next_at or not conflict(battle):
            return None
        self.next_at = state["t"] + self.RETARGET_S
        units = report.merge(battle.static, state)
        ours = [u for u in units if u.alliance == self.ai and u.fighting_fit]
        enemies = [u for u in units if abs(u.alliance) != self.ai and u.fighting_fit]
        if not ours or not enemies:
            return None
        orders = [{"cmd": "attack", "unit": u.id, "target": min(enemies, key=lambda e: report.dist(u, e)).id,
                   "run": True} for u in ours]
        return [u.id for u in ours], orders


class NoCommander:
    """Controls nothing: the AI side keeps the game's own battle AI (the baseline in research runs)."""

    def __init__(self, ai_alliance: int):
        self.ai = ai_alliance
        self.sent = False

    def decide(self, battle) -> tuple[list[int], list[dict]] | None:
        if self.sent:
            return None
        self.sent = True
        return [], []


class PlannerCommander:
    """Baseline B0 when we play the player's side: the player's army (only it, not the allies) is handed to one
    game-AI planner that attacks the enemy unit nearest to it, re-sent every GAME_AI_REISSUE_S by the executor."""

    def __init__(self, ai_alliance: int):
        self.ai = ai_alliance
        self.executor = Executor(ai_alliance, ability_timings(), unit_stats())
        self.members: set[int] = set()

    def decide(self, battle) -> tuple[list[int], list[dict]] | None:
        if battle.state is None or not conflict(battle):
            return None
        units = report.merge(battle.static, battle.state)
        ours = {u.id for u in units if u.alliance == self.ai and u.fighting_fit}
        if ours != self.members:
            self.members = ours
            plan, _ = validate({"intent": "the game's AI attacks", "reasoning": "", "abilities": [],
                                "next_plan_in_s": 30, "groups": [{"name": "army", "units": sorted(ours),
                                                                  "task": "ai_attack", "target": None}]},
                               ours, {u.id for u in units if abs(u.alliance) != self.ai})
            self.executor.set_plan(plan, units, battle.state["t"])
        return self.executor.tick(units, battle.state["t"])


class NullBoard:
    """The duel's second commander reports nowhere: the map page shows the first one's plans."""

    def note(self, line: str) -> None:
        pass

    def update(self, **kw) -> None:
        pass


def other_alliance(start: dict, ai: int) -> int | None:
    """The one alliance that is not `ai` (a duel needs exactly two)."""
    others = {a["alliance"] for a in start["armies"]} - {ai}
    return others.pop() if len(others) == 1 else None


def merge_decisions(takes: dict[str, list[int]], decisions: dict[str, tuple | None]) -> tuple | None:
    """Two commanders, one orders file: each keeps its last take; their orders go out together.
    -> (take, orders) or None when neither has anything new."""
    if all(d is None for d in decisions.values()):
        return None
    orders = []
    for k, d in decisions.items():
        if d is not None:
            takes[k] = list(d[0])
            orders += d[1]
    return sorted(set().union(*takes.values())), orders


class ScriptedCommander:
    """Condition B1: the rule general of scripted.py plans every PLAN_S; the same validator and executor as the LLM
    general carry the plan out, and plans are logged in the same format (no cost)."""

    def __init__(self, ai: int, battle_id: str, board: Board, link: GameLink, tag: str = ""):
        from .scripted import PLAN_S, ScriptedGeneral
        self.ai, self.board, self.link, self.tag = ai, board, link, tag
        self.stats = unit_stats()
        self.abilities = unit_abilities()
        self.general = ScriptedGeneral(ai, self.stats, self.abilities)
        self.executor = Executor(ai, ability_timings(), self.stats)
        self.plan_s = PLAN_S
        self.next_plan_t = 0.0
        self.plans = 0
        self.last_intent = ""
        self.plan_log = link.runtime / f"plans-{battle_id}{tag}.jsonl"

    def extra_summary(self) -> dict:
        return {"cavalry_pullbacks": len(self.executor.pullbacks)}

    def decide(self, battle) -> tuple[list[int], list[dict]] | None:
        if battle.state is None or not conflict(battle):
            return None
        t = battle.state["t"]
        units = report.merge(battle.static, battle.state)
        if t >= self.next_plan_t:
            self.next_plan_t = t + self.plan_s
            raw = self.general.plan(units, t, lambda uid, a: self.executor.ability_status(uid, a, t)[0] == "ready")
            ours = {u.id for u in units if u.alliance == self.ai}
            enemies = {u.id for u in units if abs(u.alliance) != self.ai}
            by_id = {u.id: self.abilities.get(u.type, []) for u in units if u.alliance == self.ai}
            plan, problems = validate(raw, ours, enemies, set(), by_id)
            problems += self.executor.set_plan(plan, units, t)
            self.plans += 1
            if not self.tag:
                self.link.say = plan["intent"]
            if plan["intent"] != self.last_intent:
                self.board.note(f"t={t:.0f}s plan #{self.plans}: {plan['intent']}")
            self.last_intent = plan["intent"]
            self.board.update(plan=plan, plans=self.plans)
            with self.plan_log.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"t": t, "asked_t": t, "info": {"seconds": 0.0, "api_equiv_usd": 0.0},
                                    "problems": problems, "plan": plan, "raw": raw, "report": ""}) + "\n")
        if self.executor.plan is None:
            return None
        return self.executor.tick(units, t)


class GameAIOpponent:
    """Research runs: the human's side is handed to the game's AI planner (the one the historical battles script),
    so every condition fights the same opponent. In a field battle, every RETARGET_S it is told to attack the
    commanded side's unit nearest to its own centre; the game's AI does the rest (formations, flanks, missiles).
    In a siege it gets one order for the whole battle: take the castle (attacker) or hold it (defender)."""

    RETARGET_S = 10.0

    def __init__(self, ai_alliance: int):
        self.ai = ai_alliance      # the side we command (the opponent is every other alliance)
        self.next_at = 0.0
        self.siege_sent: set[int] = set()

    def _siege(self, battle, units) -> list[dict] | None:
        """Orders for a siege (None: no castle on the map). Run 220312: attack_unit on a defender sent the
        attackers marching away from the castle."""
        forts = [b for b in (battle.buildings or {}).values()
                 if b.get("mil") and b.get("x") is not None
                 and report.building_kind(b.get("name")) in ("wall", "gate", "tower")]
        if not forts:
            return None
        cx, cy = sum(b["x"] for b in forts) / len(forts), sum(b["y"] for b in forts) / len(forts)
        radius = max(math.hypot(b["x"] - cx, b["y"] - cy) for b in forts) + 20
        orders = []
        for al in sorted({u.alliance for u in units if u.alliance != self.ai} - self.siege_sent):
            targets = [u for u in units if u.alliance == self.ai and u.fighting_fit]
            if not targets:
                continue
            self.siege_sent.add(al)
            if any(b.get("owner") == al for b in forts):
                orders.append({"cmd": "ai_defend", "alliance": al, "x": cx, "y": cy, "radius": radius})
            else:
                t = min(targets, key=lambda e: math.hypot(e.x - cx, e.y - cy))
                orders.append({"cmd": "ai_capture", "alliance": al, "x": cx, "y": cy, "target": t.id})
        return orders

    def decide(self, battle) -> list[dict]:
        state = battle.state
        if state is None or state["t"] < self.next_at or not conflict(battle):
            return []
        self.next_at = state["t"] + self.RETARGET_S
        units = report.merge(battle.static, state)
        if any(u.kind == "ship" for u in units):
            return []  # no planner at sea (not probed yet)
        siege = self._siege(battle, units)
        if siege is not None:
            return siege
        orders = []
        for al in sorted({u.alliance for u in units if u.alliance != self.ai}):
            own = [u for u in units if u.alliance == al and u.fighting_fit]
            targets = [u for u in units if u.alliance == self.ai and u.fighting_fit]
            if not own or not targets:
                continue
            cx, cy = sum(u.x for u in own) / len(own), sum(u.y for u in own) / len(own)
            t = min(targets, key=lambda e: math.hypot(e.x - cx, e.y - cy))
            orders.append({"cmd": "ai_attack", "alliance": al, "target": t.id})
        return orders


class GeneralCommander:
    """The LLM plans in a background thread; the executor carries the latest plan out every tick."""

    def __init__(self, ai: int, general, battle_id: str, board: Board, link: GameLink,
                 min_plan_s: float = 0.0, far_plan_s: float = 0.0, sieges: str = "claude", tag: str = ""):
        self.ai, self.general, self.battle_id, self.board, self.link = ai, general, battle_id, board, link
        self.tag = tag  # "-enemy": the second commander of a duel (its own logs, no text in the game)
        self.min_plan_s, self.far_plan_s = min_plan_s, far_plan_s
        self.sieges = sieges              # "game": a siege is left to the game's own AI; "claude": the general
        self.siege: str | None = None     # "attack" / "defend" once the castle is known to be a siege
        self.timings = ability_timings()  # {ability: {active, recharge, uses}}, from the game's database
        self.stats = unit_stats()         # {unit type: stats}, from the game's database
        self.executor = Executor(ai, self.timings, self.stats)
        self.failures = 0                 # failed plans in a row
        self.paused_until = 0.0           # wall clock: usage limit reached, the game's AI fights until then
        self.handed_back = False          # the army is with the game's AI (no plan to carry out)
        self.results: queue.Queue = queue.Queue()
        self.busy = False
        self.next_plan_t = 0.0
        self.plan_t = 0.0
        self.notes: list[tuple[float, str]] = []  # (battle time, note) the general left for its next plans
        self.forward_t: float | None = None  # when a plan last sent a real share of the army forward
        self.plans = 0
        self.plan_log = link.runtime / f"plans-{battle_id}{tag}.jsonl"
        self.fail_log = link.runtime / f"failures-{battle_id}{tag}.jsonl"
        self.abilities = unit_abilities()  # {unit type: special abilities}, from the game's database (cached)

    def extra_summary(self) -> dict:
        return {"cavalry_pullbacks": len(self.executor.pullbacks),
                "siege": self.siege, "siege_by": ("game" if self.sieges == "game" else "general") if self.siege else None}

    def decide(self, battle) -> tuple[list[int], list[dict]] | None:
        state = battle.state
        if state is None:
            return None
        # The general commands sieges too (default since the assault waves and ring fixes, sieges 20261119-184847
        # and 20261121-083253 were close fights). --sieges game leaves them to the game's own battle AI, which
        # knows its castles (our first six test sieges, 20261113-193825 .. 20261114-101605, went badly).
        if self.siege is None and battle.buildings is not None:
            self.siege = report.siege_side(report.fortifications(battle.buildings), self.ai) or ""
            if self.siege and self.sieges == "game":
                log.info("siege (%s): the game's own AI commands this battle (--sieges claude to change)", self.siege)
                self.board.note(f"siege ({self.siege}): the game's own AI commands")
        if self.siege and self.sieges == "game":
            return [], []  # control nothing: every unit stays with the game's AI
        t = state["t"]
        units = report.merge(battle.static, state)
        # a finished plan?
        try:
            raw, info, report_text, asked_t = self.results.get_nowait()
            self.busy = False
            self._apply(raw, info, report_text, asked_t, units, t, battle)
        except queue.Empty:
            pass
        if self.paused_until and time.time() >= self.paused_until:
            self.paused_until = 0.0
            self.next_plan_t = 0.0
            log.info("usage limit should have reset: asking the general again")
            self.board.note(f"t={t:.0f}s usage limit reset: asking the general again")
        # nothing to command (or nobody left to fight): no point asking the model
        armies_up = any(u.alliance == self.ai and u.fighting_fit for u in units) and \
            any(abs(u.alliance) != self.ai and u.fighting_fit for u in units)
        if not self.busy and not self.paused_until and armies_up and conflict(battle) and t >= self.next_plan_t:
            self._ask(battle, units, t)
        if self.handed_back:
            return [], []  # control nothing: the bridge gives every unit back to the game's AI
        if self.executor.plan is None:
            return None
        self.executor.set_buildings(battle.buildings)
        n, npb = len(self.executor.ability_log), len(self.executor.pullbacks)
        decision = self.executor.tick(units, t)
        if len(self.executor.ability_log) != n:
            for a in self.executor.ability_log[n:]:
                self.board.note(f"t={t:.0f}s {a['unit']} uses {a['ability']}")
            self.board.update(ab_used=list(self.executor.ability_log))
        for pb in self.executor.pullbacks[npb:]:
            self.board.note(f"t={t:.0f}s cavalry {pb['unit']} pulls back from {pb['target']} to charge again")
        return decision

    def _ask(self, battle, units, t) -> None:
        text, _ = report.build(battle.static, battle.state, self.ai, battle.events, self.executor.plan,
                               t - self.plan_t if self.executor.plan else None, battle.buildings, battle.terrain,
                               battle.morale, self.abilities,
                               ability_state=lambda uid, a: self.executor.ability_text(uid, a, t),
                               unit_stats=self.stats, unit_note=self.executor.unit_note,
                               static_info=getattr(self.general, "fresh", True),
                               idle_s=t - self.forward_t if self.forward_t is not None else None,
                               notes=self.notes)
        self.busy = True
        self.board.note(f"t={t:.0f}s asking the general…")

        def work():
            try:
                raw, info = self.general.plan(text)
                self.results.put((raw, info, text, t))
            except Exception as e:  # noqa: BLE001 - report and retry later
                self.results.put((None, {"error": str(e), "resume_at": getattr(e, "resume_at", None)}, text, t))

        threading.Thread(target=work, daemon=True).start()

    def _apply(self, raw, info, report_text, asked_t, units, t, battle) -> None:
        if raw is None:
            self._failed(info, t)
            return
        self.failures = 0
        if self.handed_back:
            log.info("the general is back: taking the army from the game's AI")
            self.board.note(f"t={t:.0f}s the general takes command again")
            self.handed_back = False
        ours = {u.id for u in units if u.alliance == self.ai}
        enemies = {u.id for u in units if abs(u.alliance) != self.ai}
        forts = {f["id"] for f in report.fortifications(battle.buildings)}
        by_id = {u.id: self.abilities.get(u.type, []) for u in units if u.alliance == self.ai}
        plan, problems = validate(raw, ours, enemies, forts, by_id)
        problems += self.executor.set_plan(plan, units, t)
        siege_attack = report.siege_side(report.fortifications(battle.buildings), self.ai) == "attack"
        if self.forward_t is None or goes_forward(plan, units, self.ai, siege_attack):
            self.forward_t = t
        self.plan_t = t
        self.plans += 1
        if plan.get("note"):
            self.notes.append((t, plan["note"]))
        wait = max(plan["next_plan_in_s"], self.min_plan_s)
        if self.far_plan_s and self._far_apart(units):
            wait = max(wait, self.far_plan_s)
        self.next_plan_t = t + wait
        if not self.tag:
            self.link.say = plan["intent"]
        log.info("plan #%d (%.1fs, ~$%.3f API-equivalent): %s", self.plans, info.get("seconds", 0),
                 info.get("api_equiv_usd", 0), plan["intent"])
        for p in problems:
            log.warning("  plan problem: %s", p)
        self.board.note(f"t={t:.0f}s plan #{self.plans} in {info.get('seconds')}s: {plan['intent']}")
        self.board.update(plan=plan, plans=self.plans)
        with self.plan_log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": t, "asked_t": asked_t, "info": info, "problems": problems, "plan": plan,
                                "raw": raw, "report": report_text}) + "\n")

    def _far_apart(self, units) -> bool:
        ours = [u for u in units if u.alliance == self.ai and u.fighting_fit]
        theirs = [u for u in units if abs(u.alliance) != self.ai and u.fighting_fit]
        return bool(ours and theirs) and min(report.dist(a, b) for a in ours for b in theirs) > FAR_M

    def _failed(self, info: dict, t: float) -> None:
        err, resume = info.get("error"), info.get("resume_at")
        self.failures += 1
        with self.fail_log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": t, "error": err, "limit": resume is not None}) + "\n")
        if resume is not None and resume > time.time():
            # nothing to gain by asking every few seconds until the reset (battle 091516: ~200 s of retries)
            self.paused_until = resume
            until = dt.datetime.fromtimestamp(resume).strftime("%H:%M")
            log.warning("usage limit reached (%s): the game's AI commands the army until %s", err, until)
            self.board.note(f"t={t:.0f}s usage limit reached: the game's AI commands the army until {until}")
            self._hand_back(f"The general is out of contact until {until}; the army fights on its own.")
            return
        delay = min(60.0, 5.0 * 2 ** (self.failures - 1))
        self.next_plan_t = t + delay
        log.warning("plan failed (%d in a row, next try in %.0f s): %s", self.failures, delay, err)
        self.board.note(f"t={t:.0f}s plan FAILED ({self.failures} in a row): {err}")
        if self.failures >= FAIL_HANDBACK:
            self._hand_back("The general is out of contact; the army fights on its own.")

    def _hand_back(self, say: str) -> None:
        if not self.handed_back:
            log.info("handing the army back to the game's AI")
            self.handed_back = True
            self.executor.plan = None  # a stale plan must not run on when the general comes back
            if not self.tag:
                self.link.say = say
            self.board.update(plan=None)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--commander", choices=["general", "script", "demo", "none", "probe"], default="general",
                    help="none: the AI side keeps the game's own battle AI (research baseline B0); script: the "
                         "hand-written rule general on the same primitives (baseline B1); probe: a test battle that tries ways to put one spear unit into "
                         "the yari wall (s2ai/probe.py), everything else stays with the game's AI")
    ap.add_argument("--opponent", choices=["human", "gameai"], default="human",
                    help="gameai: the human's side is handed to the game's AI planner (research runs; watch, "
                         "do not command)")
    ap.add_argument("--condition", default="",
                    help="a label for this run's experimental condition, saved with every battle (research runs)")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--effort", default="low", choices=["low", "medium", "high"])
    ap.add_argument("--conversation-plans", type=int, default=6,
                    help="plans per conversation before a fresh one (each plan re-reads the whole conversation)")
    ap.add_argument("--min-plan-s", type=float, default=0.0,
                    help="never plan more often than this (the general asks for 4-30 s)")
    ap.add_argument("--far-plan-s", type=float, default=15.0,
                    help=f"while the armies are over {FAR_M:.0f} m apart, plan at most this often (0 = off)")
    ap.add_argument("--sieges", choices=["claude", "game"], default="claude",
                    help="who commands sieges: the general (default) or the game's own AI (--sieges game)")
    ap.add_argument("--ai-alliance", type=int, help="alliance index (1-based) the server commands")
    ap.add_argument("--side", choices=["ai", "player"], default="ai",
                    help="player: command the human player's army instead of the AI side (research runs on "
                         "historical battles); allied armies stay with the game, the enemy is the game's own "
                         "battle AI. The human watches and does not command")
    ap.add_argument("--no-delegation", action="store_true",
                    help="the general cannot hand groups to the game's AI (no ai_* tasks in prompt or schema)")
    ap.add_argument("--enemy", choices=["none", "script", "general"], default="none",
                    help="duel (custom battles of two alliances): the other alliance gets this commander too - "
                         "script: the rule general (B1); general: a second LLM general. The first commander's "
                         "view is the battle's (summary, map page); the second logs to plans-<battle>-enemy.jsonl")
    ap.add_argument("--memory", metavar="NAME",
                    help="condition L1m: the general reads its lessons from runtime/memory-NAME.json before each "
                         "battle and rewrites them after it (s2ai/memory.py); one NAME per battle set-up")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--lan", action="store_true",
                    help="let other devices on the local network open the map (read-only, no password)")
    ap.add_argument("--no-browser", action="store_true", help="do not open the live map")
    args = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.-]*", args.condition):
        ap.error(f"--condition {args.condition!r}: letters, digits, '-', '_' and '.' only (two runs were once "
                 f"labelled with a table border pasted into the command)")
    if args.enemy != "none" and args.opponent == "gameai":
        ap.error("--enemy commands the other alliance itself: leave out --opponent gameai")
    if args.enemy != "none" and args.side == "player":
        # custom battles give both armies the same handicap, so the player's army cannot be told apart
        ap.error("--enemy: choose Claude's side with --ai-alliance 1 or 2, not --side player")
    if args.memory and args.commander != "general":
        ap.error("--memory needs --commander general")
    if args.side == "player" and args.opponent == "gameai":
        ap.error("--side player fights the game's own battle AI: leave out --opponent gameai (it would hand the "
                 "enemy to the weaker planner)")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")

    board = Board()
    lan = lan_addresses() if args.lan else []
    serve(board, args.port, "0.0.0.0" if args.lan else "127.0.0.1", lan, Shogun2Assets())
    url = f"http://127.0.0.1:{args.port}"
    log.info("battle map: %s", url)
    for ip in lan:
        log.info("battle map on the local network: http://%s:%d", ip, args.port)
    if not args.no_browser:
        webbrowser.open(url)

    general = None
    if args.commander == "general":
        from .general import ClaudeCodeGeneral
        from .general import INSTRUCTIONS, without_delegation
        from .plan import PLAN_SCHEMA
        ins, schema = without_delegation(INSTRUCTIONS, PLAN_SCHEMA) if args.no_delegation else (None, None)
        general = ClaudeCodeGeneral(model=args.model, effort=args.effort,
                                    conversation_plans=args.conversation_plans, instructions=ins, schema=schema,
                                    variant="nodeleg" if args.no_delegation else "")
        log.info("general: %s", general.describe())

    enemy_general = None
    if args.enemy == "general":
        from .general import ClaudeCodeGeneral
        from .general import INSTRUCTIONS, without_delegation
        from .plan import PLAN_SCHEMA
        ins, schema = without_delegation(INSTRUCTIONS, PLAN_SCHEMA) if args.no_delegation else (None, None)
        enemy_general = ClaudeCodeGeneral(model=args.model, effort=args.effort,
                                          conversation_plans=args.conversation_plans, instructions=ins,
                                          schema=schema, variant=("nodeleg-" if args.no_delegation else "") + "enemy")
    threading.Thread(target=unit_icons, daemon=True).start()  # unit pictures for the map, made once
    try:
        ability_icons()  # the game's ability icons for the map, extracted once into runtime/icons
    except OSError as e:
        log.warning("ability icons: %s", e)
    abl = unit_abilities()
    link = GameLink()
    commander = None
    opponent = None
    battle_id = None
    army = None  # --side player: the army we command (the rest of our alliance are allies)
    locator, map_sent = None, True
    enemy, enemy_ai, takes = None, None, {"main": [], "enemy": []}  # --enemy: the duel's second commander
    take: list[int] = []
    last_write = 0.0
    last_tick = -1
    meter, speed_said = SpeedMeter(), None  # game speed: battle time against wall time (s2ai/speed.py)
    log.info("waiting for a battle (runtime: %s)", link.runtime)
    summarized: set[str] = set()

    def write_summary(bid: str | None, final: bool = True) -> None:
        """final: the battle is over (battle_end, the next battle, the server stops); otherwise a running summary
        that later writes replace (historical battles send no battle_end, and the author restarts the server
        between research runs: before this, their summaries were never written)."""
        if not bid or bid in summarized:
            return
        if final:
            summarized.add(bid)
        try:
            gs = meter.summary() if bid == battle_id else None
            if gs:
                (link.runtime / f"speed-{bid}.json").write_text(json.dumps(gs), encoding="utf-8")
            extra = commander.extra_summary() if hasattr(commander, "extra_summary") else {}
            sm = summarize(bid, link.runtime, extra)
            if sm:
                (link.runtime / f"summary-{bid}.json").write_text(json.dumps(sm, indent=1), encoding="utf-8")
            if sm and final and args.memory and general is not None and sm.get("plans", 0) >= 3:
                log.info("memory %s: debriefing battle %s (the general rewrites its lessons; wait)", args.memory, bid)
                try:
                    memory.debrief(bid, args.memory, args.model, args.effort, link.runtime)
                except Exception:  # noqa: BLE001 - the next server start catches up
                    log.exception("memory %s: debrief of %s failed (the next start retries)", args.memory, bid)
            if sm and final:
                log.info("battle %s: %s after %d s; AI kept %.0f%% of its men fighting, the player %.0f%%; "
                         "%d plans, ~$%.2f API-equivalent", bid, sm["result"], sm["duration_s"],
                         100 * sm["ai"]["fighting_share"], 100 * sm["player"]["fighting_share"], sm["plans"],
                         sm["api_equiv_usd"])
        except Exception:  # noqa: BLE001 - a summary must never stop the server
            log.exception("could not summarize battle %s", bid)

    code_commit = git_commit()  # the code this process runs (the repo may move on while it runs)
    if args.memory:  # battles whose debrief never ran (the server was closed first)
        try:
            memory.catch_up(args.memory, args.model, args.effort, link.runtime)
        except Exception:  # noqa: BLE001 - the battle can still be fought; the next start retries
            log.exception("memory %s: catching up on debriefs failed", args.memory)
    atexit.register(lambda: write_summary(battle_id))  # Ctrl+C: the battle on screen gets its summary
    while True:
        for msg in link.poll():
            kind = msg.get("type")
            if kind == "battle_start":
                b = link.battle
                repo_commit = git_commit()
                if repo_commit != code_commit:
                    log.warning("the repository is at %s but this server runs %s: restart it to use the new code",
                                repo_commit, code_commit)
                if battle_id != b.id:
                    write_summary(battle_id)  # the last battle was left without a battle_end
                meter, speed_said = SpeedMeter(), None
                ai = args.ai_alliance or guess_ai_alliance(msg)
                army, side = None, args.side
                if args.side == "player":
                    pa = player_army(msg)
                    if pa is None:
                        side = "ai (player's army unknown)"  # recorded: run 20261201-143536 and on were mislabelled
                        log.error("--side player: cannot tell the player's army (equal handicaps); commanding "
                                  "alliance %d - for a duel pick the side with --ai-alliance", ai)
                    else:
                        ai, army = pa
                        mark_allies(b.static, ai, army)
                battle_id, take, link.say = b.id, [], None
                locator, map_sent = battlemap.Locator(b.id), False  # which preset map (for the battle map page)
                if general is not None:
                    general.close()  # a fresh conversation per battle
                    if args.memory:
                        try:
                            memory.catch_up(args.memory, args.model, args.effort, link.runtime, skip=b.id)
                        except Exception:  # noqa: BLE001
                            log.exception("memory %s: catching up on debriefs failed", args.memory)
                        mem = memory.load(args.memory, link.runtime)
                        general.memory = memory.prompt_block(mem)
                        log.info("memory %s: %d earlier battle(s), %d lessons", args.memory, len(mem["battles"]),
                                 len(mem["lessons"]))
                    commander = GeneralCommander(ai, general, b.id, board, link, args.min_plan_s, args.far_plan_s,
                                                 args.sieges)
                elif args.commander == "none":
                    commander = PlannerCommander(ai) if army is not None else NoCommander(ai)
                elif args.commander == "script":
                    commander = ScriptedCommander(ai, b.id, board, link)
                elif args.commander == "probe":
                    from .probe import FormationProbe
                    commander = FormationProbe(ai, b.id, link)
                else:
                    commander = DemoCommander(ai)
                opponent = GameAIOpponent(ai) if args.opponent == "gameai" else None
                enemy, enemy_ai, takes = None, None, {"main": [], "enemy": []}
                if args.enemy != "none":
                    enemy_ai = other_alliance(msg, ai)
                    if enemy_ai is None:
                        log.error("--enemy: this battle has more than two alliances; the enemy stays with the game")
                    elif args.enemy == "script":
                        enemy = ScriptedCommander(enemy_ai, b.id, NullBoard(), link, tag="-enemy")
                    else:
                        enemy_general.close()
                        enemy = GeneralCommander(enemy_ai, enemy_general, b.id, NullBoard(), link,
                                                 args.min_plan_s, args.far_plan_s, args.sieges, tag="-enemy")
                    if enemy is not None:
                        log.info("duel: alliance %d: %s; alliance %d: %s", ai, args.commander, enemy_ai, args.enemy)
                armies = ", ".join(f"a{a['alliance']}/{a['army']}: {a['units']} units hcp {a['handicap']}"
                                   for a in msg["armies"])
                log.info("battle %s: %d units [%s]; commanding alliance %d", b.id, len(msg["units"]), armies, ai)
                desc = general.describe() if general else f"{args.commander} commander"
                # for the history view: which side we commanded, and with what
                run_meta = {
                    "ai": ai, "army": army, "side": side, "general": desc, "commander": args.commander,
                    "opponent": args.opponent, "no_delegation": args.no_delegation, "memory": args.memory,
                    "enemy": args.enemy if enemy is not None else None, "enemy_ai": enemy_ai if enemy else None,
                    "memory_battles": len(memory.load(args.memory, link.runtime)["battles"]) if args.memory else None,
                    "condition": args.condition, "commit": code_commit,
                    "settings": {k: getattr(args, k) for k in ("model", "effort", "conversation_plans",
                                                                "min_plan_s", "far_plan_s", "sieges")}}
                (link.runtime / f"meta-{b.id}.json").write_text(json.dumps(run_meta))
                board.update(battle=b.id, ai=ai, plan=None, plans=0, orders=[], general=desc, ab_used=[], map=None,
                             timings=ability_timings(), sides=side_names(run_meta))
                board.note(f"battle {b.id} started, commanding alliance {ai}")
            elif kind == "event" and msg.get("name") != "BattleUnitAttacksEnemyUnit":  # too chatty to log
                log.info("event %s%s", msg.get("name"), f" -> phase {msg['phase']}" if "phase" in msg else "")
                board.note(f"t={msg.get('tick', 0) * 0.5:.0f}s {msg.get('name')}")
            elif kind == "applied" and msg.get("errors"):
                if hasattr(commander, "on_applied"):
                    commander.on_applied(msg)
                log.warning("orders %s: %d errors, first: %s", msg.get("seq"), len(msg["errors"]), msg["errors"][0])
                board.note(f"orders {msg.get('seq')}: {len(msg['errors'])} errors, e.g. {msg['errors'][0]}")
            elif kind == "battle_end":
                log.info("battle %s ended", msg.get("battle"))
                board.note("battle ended")
                write_summary(battle_id)
        b = link.battle
        if b is not None and commander is not None and b.id == battle_id and not b.ended and b.state is not None:
            if army is not None:
                mark_allies(b.static, commander.ai, army)  # reinforcements of allied armies too
            if b.state["tick"] != last_tick:
                last_tick = b.state["tick"]
                meter.add(b.state["t"])
                locator.add_state(b.state)
                if locator.done and not map_sent:
                    map_sent = True
                    board.update(map=locator.result)
                try:
                    decision = commander.decide(b)
                except Exception:  # noqa: BLE001 - a bad plan or state must not stop the server mid-battle
                    log.exception("commander failed on tick %s", last_tick)
                    decision = None
                if enemy is not None:
                    try:
                        second = enemy.decide(b)
                    except Exception:  # noqa: BLE001
                        log.exception("duel: the enemy commander failed on tick %s", last_tick)
                        second = None
                    decision = merge_decisions(takes, {"main": decision, "enemy": second})
                if opponent is not None:
                    try:
                        extra = opponent.decide(b)
                    except Exception:  # noqa: BLE001
                        log.exception("opponent failed on tick %s", last_tick)
                        extra = []
                    if extra:
                        decision = (decision[0], decision[1] + extra) if decision is not None else (take, extra)
                now = time.monotonic()
                try:
                    if decision is not None and (decision[1] or decision[0] != take):
                        take, orders = decision
                        link.send(take, orders)
                        last_write = now
                        if orders:
                            board.update(orders=orders)
                            with (link.runtime / f"orders-{b.id}.jsonl").open("a", encoding="utf-8") as f:
                                f.write(json.dumps({"t": b.state["t"], "orders": orders}) + "\n")
                    elif take and now - last_write > HEARTBEAT_S:
                        link.heartbeat(take)
                        last_write = now
                except OSError as e:  # never die mid-battle over a file hiccup; the next tick writes again
                    log.warning("could not write orders: %s", e)
                ai = commander.ai
                units = report.merge(b.static, b.state)
                board.update(t=b.state["t"], phase=b.phase, units=[
                    {"id": u.id, "x": round(u.x, 1), "y": round(u.y, 1), "h": round(u.h), "w": u.w, "men": u.men,
                     "men0": u.men0, "type": u.type,
                     "ai": u.alliance == ai, "kind": u.kind, "missile": u.missile, "gen": u.general,
                     "rout": u.routing or u.shattered, "ctl": u.id in take, "z": round(u.z, 1), "gar": u.garrisoned,
                     "abl": abl.get(u.type) if u.alliance == ai else None}
                    for u in units if u.alive], buildings=map_buildings(b.buildings, ai))
                if last_tick % SUMMARY_TICKS == 0:
                    write_summary(battle_id, final=False)
                if last_tick % 20 == 0:  # every 10 s of battle time: say when the game speed changes
                    v = meter.current()
                    band = None if v is None else round(v * 2) / 2
                    if band is not None and band != speed_said:
                        speed_said = band
                        log.info("game speed: about %.1fx (battle time per wall second)", v)
                if last_tick % 10 == 0:  # every 5 s: the learned ground heights
                    board.update(terrain=b.terrain.cells())
        time.sleep(POLL_S)


def git_commit() -> str:
    """The code version a battle ran with (research runs must name it); "" outside a git checkout."""
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5,
                             cwd=Path(__file__).resolve().parents[1])
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], capture_output=True,
                               text=True, timeout=5, cwd=Path(__file__).resolve().parents[1])
        return out.stdout.strip() + ("-dirty" if dirty.stdout.strip() else "") if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def map_buildings(buildings: dict | None, ai: int) -> list[dict]:
    """Buildings for the map: fortifications with kind / side / health, other buildings as plain shapes."""
    out = []
    for bb in (buildings or {}).values():
        if bb.get("x") is None:
            continue
        kind = report.building_kind(bb.get("name")) if bb.get("mil") else "scenery"
        owner = bb.get("owner") or 0
        out.append({"id": bb["id"], "kind": kind, "x": round(bb["x"], 1), "y": round(bb["y"], 1),
                    "z": round(bb.get("z") or 0, 1), "side": "ai" if owner == ai else "pl" if owner else "",
                    "hp": bb.get("hp"), "gar": bool(bb.get("gar")), "cap": bb.get("cap"), "name": bb.get("name")})
    return out


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
