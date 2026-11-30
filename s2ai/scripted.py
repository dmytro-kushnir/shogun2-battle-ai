"""Condition B1: a hand-written rule general on the same primitives as the LLM general.

It answers with the same plan format (plan.py) and is carried out by the same executor, so the difference between
B1 and L1 is the model's choices, not the tactics built into the executor (research/experiments/EXP-B1.md).

The doctrine is short and fixed, written before any B1 run:

1. Against a cavalry army (enemy cavalry share of men at least SQUARE_CAV_SHARE and at least SQUARE_CAV_RATIO times
   ours) with 3+ infantry: everything in one square around the army's centre, fighting only what reaches it;
   kept until the enemy cavalry share falls below half that threshold.
2. Otherwise a line facing the enemy centre: melee infantry in the middle, missile infantry 40 m in front (stepping
   back from melee), cavalry on both flanks, the general behind the middle. The army waits for the enemy while it
   is further than ENGAGE_M and for at most WAIT_S after the battle starts, then:
   - each melee infantry unit attacks its best enemy (nearest weighed by the matchup), the executor re-targets
     when that enemy breaks;
   - missile units close to 80% of their range from the nearest enemy and shoot (stepping back from melee);
     out of ammunition, they attack like infantry;
   - cavalry charges an enemy unit already fighting our infantry (flank or rear), else an enemy missile unit,
     never spearmen by choice; with neither, it stays on its flank;
   - the general stays behind the line and fights only what reaches him.
3. Abilities: the general rallies when one of our units within RALLY_M is routing; a unit in melee uses
   warcry / banzai / stand_firm once ready.

No delegation to the game's AI (as L1 in the main runs).
"""
from __future__ import annotations

import math

from .executor import matchup
from .report import U, bearing, dist

PLAN_S = 10                # re-plan this often (L1: a median of about 20 s between plans)
ENGAGE_M = 150.0           # the line goes forward once an enemy is this close
WAIT_S = 120.0             # ... or this long after the battle starts
CONTACT_M = 35.0           # an enemy this close to one of ours is fighting it
SQUARE_CAV_SHARE = 0.5
SQUARE_CAV_RATIO = 2.0
MISSILE_AHEAD_M = 40.0
MISSILE_REACH = 0.8        # after the advance, missile units close to this share of their range
GENERAL_BEHIND_M = 60.0
FLANK_GAP_M = 50.0
RALLY_M = 120.0
MELEE_ABILITIES = ("warcry", "banzai", "stand_firm")
SPEAR_MATCHUP = 2.0        # executor.matchup above this: cavalry would ride into spears


def _centre(us: list[U]) -> tuple[float, float]:
    return sum(u.x for u in us) / len(us), sum(u.y for u in us) / len(us)


def _offset(x: float, y: float, facing: float, ahead: float, right: float) -> list[float]:
    a, r = math.radians(facing), math.radians(facing + 90)
    return [round(x + math.sin(a) * ahead + math.sin(r) * right, 1),
            round(y + math.cos(a) * ahead + math.cos(r) * right, 1)]


def _group(name: str, units: list[U], task: str, *, target: int | None = None, position=None, facing=None,
           formation: str = "line", engage: float = 0.0, keep: float = 0.0) -> dict:
    return {"name": name, "units": [u.id for u in units], "task": task, "target": target, "building": None,
            "position": position, "via": None, "facing": facing, "formation": formation, "run": task == "attack",
            "engage_within_m": engage, "keep_range_m": keep, "shot": None}


class ScriptedGeneral:
    def __init__(self, ai: int, stats: dict[str, dict] | None = None, abilities: dict[str, list[str]] | None = None):
        self.ai = ai
        self.stats = stats or {}
        self.abilities = abilities or {}   # {unit type: abilities}
        self.advanced = False              # the line has gone forward (it does not go back to waiting)
        self.squared = False               # in a square (kept until the enemy cavalry share halves)

    def describe(self) -> str:
        return "scripted general (B1)"

    def plan(self, units: list[U], t: float, ability_ready=lambda uid, a: True) -> dict:
        ours = [u for u in units if u.alliance == self.ai and u.fighting_fit]
        enemies = [u for u in units if abs(u.alliance) != self.ai and u.alliance > 0 and u.fighting_fit]
        plan = {"intent": "", "reasoning": "", "groups": [], "abilities": [], "next_plan_in_s": PLAN_S, "note": ""}
        if not ours or not enemies:
            plan["intent"] = "Nothing to fight."
            return plan
        cx, cy = _centre(ours)
        ex, ey = _centre(enemies)
        facing = bearing(cx, cy, ex, ey)
        general = [u for u in ours if u.general]
        inf = [u for u in ours if u.kind == "inf" and not u.general]
        melee = [u for u in inf if not u.missile or (u.ammo is not None and u.ammo <= 0)]
        missile = [u for u in inf if u not in melee]
        cav = [u for u in ours if u.kind == "cav" and not u.general]
        other = [u for u in ours if u not in general + inf + cav]  # guns: stay with the line

        plan["abilities"] = self._abilities(ours, enemies, units, ability_ready)
        if self._square(ours, enemies, inf):
            plan["intent"] = "Square against the cavalry army."
            plan["reasoning"] = "Rule 1: the enemy is mostly cavalry."
            plan["groups"] = [_group("square", ours, "hold", position=[round(cx, 1), round(cy, 1)], facing=facing,
                                     formation="square", engage=40.0)]
            return plan

        nearest = min(dist(a, e) for a in ours for e in enemies)
        if not self.advanced and (nearest < ENGAGE_M or t >= WAIT_S):
            self.advanced = True
        groups = []
        if not self.advanced:
            plan["intent"] = "Line up and wait for the enemy."
            plan["reasoning"] = f"Rule 2: the nearest enemy is {nearest:.0f} m away."
            mid = [round(cx, 1), round(cy, 1)]
            if melee or other:
                groups.append(_group("line", melee + other, "hold", position=mid, facing=facing, engage=40.0))
            if missile:
                groups.append(_group("missiles", missile, "hold",
                                     position=_offset(cx, cy, facing, MISSILE_AHEAD_M, 0), facing=facing,
                                     keep=50.0))
        else:
            plan["intent"] = "The line attacks; cavalry hits the flanks."
            plan["reasoning"] = "Rule 2: the enemy is close (or the wait is over)."
            for u in melee:
                e = self._best(u, enemies)
                groups.append(_group(f"inf {u.id}", [u], "attack", target=e.id))
            if missile:
                groups.append(self._shooters(missile, enemies))
            if other:
                groups.append(_group("guns", other, "hold", position=[round(cx, 1), round(cy, 1)], facing=facing))
        groups += self._cavalry(cav, ours, enemies, cx, cy, facing, inf)
        if general:
            groups.append(_group("general", general, "hold",
                                 position=_offset(cx, cy, facing, -GENERAL_BEHIND_M, 0), facing=facing,
                                 engage=30.0))
        plan["groups"] = groups
        return plan

    # ---------------------------------------------------------------- rules
    def _square(self, ours: list[U], enemies: list[U], inf: list[U]) -> bool:
        def cav_share(us):
            men = sum(u.men for u in us)
            return sum(u.men for u in us if u.kind == "cav") / men if men else 0.0
        theirs, mine = cav_share(enemies), cav_share(ours)
        need = SQUARE_CAV_SHARE / 2 if self.squared else SQUARE_CAV_SHARE
        self.squared = len(inf) >= 3 and theirs >= need and theirs >= SQUARE_CAV_RATIO * max(mine, 0.01)
        return self.squared

    def _shooters(self, missile: list[U], enemies: list[U]) -> dict:
        """Missile units stand where they are while an enemy is in range, else close to MISSILE_REACH of their
        range from the nearest enemy (not into the melee in front of the line)."""
        mx, my = _centre(missile)
        e = min(enemies, key=lambda e: math.hypot(e.x - mx, e.y - my))
        reach = min(u.range for u in missile) or 100.0
        d = math.hypot(e.x - mx, e.y - my)
        position = None
        if d > reach:
            back = bearing(e.x, e.y, mx, my)
            position = [round(e.x + math.sin(math.radians(back)) * reach * MISSILE_REACH, 1),
                        round(e.y + math.cos(math.radians(back)) * reach * MISSILE_REACH, 1)]
        return _group("missiles", missile, "hold", position=position, facing=bearing(mx, my, e.x, e.y), keep=50.0)

    def _best(self, u: U, enemies: list[U]) -> U:
        return min(enemies, key=lambda e: (dist(u, e) + 20) * matchup(u, e, self.stats))

    def _cavalry(self, cav: list[U], ours: list[U], enemies: list[U], cx: float, cy: float, facing: float,
                 inf: list[U]) -> list[dict]:
        if not cav:
            return []
        groups = []
        fighting = [e for e in enemies if any(dist(e, a) < CONTACT_M for a in inf)]
        shooters = [e for e in enemies if e.missile]
        half = max(60.0, 25.0 * len(inf))  # rough half-width of the line
        idle = []
        for u in cav:
            if not self.advanced:
                idle.append(u)
                continue
            pool = [e for e in fighting if matchup(u, e, self.stats) <= SPEAR_MATCHUP] or \
                   [e for e in shooters if matchup(u, e, self.stats) <= SPEAR_MATCHUP]
            if pool:
                e = min(pool, key=lambda e: dist(u, e))
                groups.append(_group(f"cav {u.id}", [u], "attack", target=e.id))
            else:
                idle.append(u)
        if idle:
            left = [u for u in idle if _side(u, cx, cy, facing) < 0]
            right = [u for u in idle if u not in left]
            for name, us, sign in (("left cavalry", left, -1), ("right cavalry", right, 1)):
                if us:
                    groups.append(_group(name, us, "hold", position=_offset(cx, cy, facing, 0,
                                                                            sign * (half + FLANK_GAP_M)),
                                         facing=facing, engage=30.0))
        return groups

    def _abilities(self, ours: list[U], enemies: list[U], units: list[U], ready) -> list[dict]:
        out = []
        routing = [u for u in units if u.alliance == self.ai and u.alive and u.routing and not u.shattered]
        for g in (u for u in ours if u.general):
            if "rally" in self.abilities.get(g.type, []) and ready(g.id, "rally") and \
                    any(dist(g, r) < RALLY_M for r in routing):
                out.append({"unit": g.id, "ability": "rally"})
        for u in ours:
            if u.general or not any(dist(u, e) < CONTACT_M for e in enemies):
                continue
            for a in MELEE_ABILITIES:
                if a in self.abilities.get(u.type, []) and ready(u.id, a):
                    out.append({"unit": u.id, "ability": a})
                    break
        return out


def _side(u: U, cx: float, cy: float, facing: float) -> float:
    """< 0: left of the army's centre line (looking along facing)."""
    r = math.radians(facing + 90)
    return (u.x - cx) * math.sin(r) + (u.y - cy) * math.cos(r)
