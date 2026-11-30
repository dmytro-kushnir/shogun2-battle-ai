"""Carries out the general's plan every state tick (0.5 s) without calling the model.

Per unit it works out the wanted command (group task, then reflexes on top), and only sends it when it changes
or when a stuck order is due to be repeated. Routing / shattered units are left to the game (released).
"""
from __future__ import annotations

import math

from .report import U, bearing, building_kind, castle_levels, dist, on_castle, spread

REISSUE_S = 12.0        # repeat an unchanged command this often if the unit seems to have dropped it
CLIMB_RETRY_S = 20.0    # ... a climb, when the unit stands still and is not up on its wall piece
SPACING_EXTRA_M = 6.0   # gap between units in a line
DEFAULT_WIDTH_M = 30.0
VIA_REACHED_M = 30.0     # a unit counts as through a waypoint this close to it
# Missile infantry fires from its front ranks: in siege 20261113-193825 matchlocks stood 6 deep (120 men on 20 m)
# and bows 4 deep. Formed in a line it gets MISSILE_RANKS ranks, about MAN_FRONTAGE_M per man (start-of-battle
# widths: 200 men in 4 ranks on 47-54 m), at most MISSILE_LINE_MAX_M wide.
MISSILE_RANKS = 2
MAN_FRONTAGE_M = 1.0
MISSILE_LINE_MAX_M = 80.0


ON_WALL_M = 20.0  # a climbing unit this close to its wall piece and ON_WALL_UP_M higher is up on the wall
ON_WALL_UP_M = 3.0

# Our own assault, task assault (siege 20261113-195645: 40 units, 1113 s, not one climb - the general kept
# marching columns to staging points): each infantry unit of the group gets its own climb point, spread out, and
# climbs ring after ring; a third of the missile infantry stays below and shoots.
ASSAULT_SPREAD_M = 45.0  # climb points at least this far apart
ASSAULT_INSIDE_M = 12.0  # a unit this much closer to the castle centre than a ring's piece is past that ring
ASSAULT_OUTSIDE_M = 8.0  # ... and this much farther out, below the wall, is outside it again
ASSAULT_SHOOT_SHARE = 1 / 3  # of the group's missile infantry stays below and shoots
ASSAULT_SHARE_PENALTY_M = 25.0  # inner rings: a piece another unit climbs counts as this much farther
CLIMB_MAX_SENDS = 4      # climb orders to one piece before the unit gives it up and tries another
TOP_FIGHT_M = 150.0      # a unit over every ring attacks defenders this close before it occupies the top
# Waves (siege 20261119-184847: units reached the top one at a time from 221 s to 1077 s, at most 5 at once
# against 6 defenders, and broke 10-50 s after arriving - 2026 of the attackers' 2796 losses were up there): a
# climber below the last ring waits until WAVE_MIN of its group's climbers are there or above, at most
# WAVE_WAIT_MAX_S, then they go up together.
WAVE_MIN = 4
WAVE_WAIT_MAX_S = 45.0
WAVE_FIGHT_M = 40.0  # a waiting climber still fights an enemy this close

# Guns do not walk into range on an attack order (siege 20261119-184847: targets 457-487 m off, range 400, 20 min
# of attack orders, one shot): a gun out of range is moved to GUN_RANGE_MARGIN_M inside its range first.
GUN_RANGE_MARGIN_M = 30.0

# Tasks the game's own tactical AI carries out for a group (one planner per group in the bridge): the general
# chooses units and objective, the game does the pathing, climbing and fighting. Siege 20261114-101605: four
# planners on one alliance, capture_settlement() accepted by each.
# ai_attack / ai_defend: the same planner's attack_unit / defend_position, offered to the general in field
# battles and sieges alike (the bridge has had them since the group planners came in).
GAME_AI_TASKS = {"ai_assault": "capture", "ai_attack": "attack", "ai_defend": "defend"}
GAME_AI_DEFEND_RADIUS_M = 100.0
GAME_AI_REISSUE_S = 30.0  # repeat a group's objective this often (the planner may settle on a target and stop)


def line_width(u: U) -> float | None:
    """The width a unit forms its line at: missile infantry spreads out to MISSILE_RANKS ranks."""
    if u.kind == "inf" and u.missile and u.men > 0:
        return max(u.w or 0.0, min(MISSILE_LINE_MAX_M, u.men / MISSILE_RANKS * MAN_FRONTAGE_M))
    return u.w or None


DEFAULT_TIMING = {"active": 30.0, "recharge": 180.0, "uses": -1}

# Cavalry hit-and-run: a charge does its damage on impact; cavalry that stays in a melee bleeds (battle 091516:
# three units that reached the guns intact went from ~210 men to ~20 in 40 s of melee next to the Marines). So
# cavalry in contact pulls back once the charge is spent and charges again - unless it is cutting down artillery
# crews or a unit that is about to break.
CAV_CONTACT_M = 30.0     # centres this close: in melee
CAV_MELEE_S = 12.0       # pull out after this long in melee...
CAV_MELEE_SPEARS_S = 6.0 # ...or this long against units with a bonus against cavalry (spears, bayonets)
CAV_LOSS_PULL = 0.2      # ...or as soon as it has lost this share of its men in this melee
CAV_STAY_BELOW = 0.35    # stay on a target that is down to this share of its men (it is about to break)
CAV_PULLBACK_M = 110.0   # how far to pull back before charging again
CAV_PULLBACK_S = 20.0    # longest pull-back
RETARGET_REACH_M = 250.0 # a replacement target this much farther than the nearest enemy is still considered


def matchup(a: U, e: U, stats: dict[str, dict]) -> float:
    """How bad a fight attacker `a` picks with enemy `e`, as a factor on the distance (1 = neutral, lower =
    better). Shogun 2 is rock-paper-scissors: spears beat cavalry, cavalry beats missile units, artillery and
    swords caught in the open, swords beat spears. Battle 120309: each time a gun crew broke, the cavalry
    re-targeted the nearest enemy - the Kyoto Police spears (+20 vs cavalry) - and lost ~45 men to them."""
    sa, se = stats.get(a.type, {}), stats.get(e.type, {})
    f = 1.0
    if a.kind == "cav":
        if se.get("vs_cav", 0) > 0:
            f *= 1 + se["vs_cav"] / 5       # pikes / yari (+20): x5; bayonets (+7): x2.4
        elif e.kind == "art":
            f *= 0.5
        elif e.missile:
            f *= 0.6
    elif sa.get("vs_cav", 0) > 0 and e.kind == "cav":
        f *= 0.5                            # spears go for cavalry
    elif not a.missile and a.kind == "inf" and se.get("vs_cav", 0) > 0 and not e.missile and sa.get("melee", 0) > se.get("melee", 0):
        f *= 0.8                            # swords against spears
    if e.missile and not a.missile and e.kind != "art":
        f *= 0.9                            # missile units are weak in melee
    return f


def line_slots(n: int, cx: float, cy: float, facing: float, widths: list[float]) -> list[tuple[float, float]]:
    """n positions side by side, centred on (cx, cy), in a line facing `facing` (compass degrees)."""
    rad = math.radians(facing)
    # right-hand direction of a unit facing `facing`: facing + 90
    rx, ry = math.sin(rad + math.pi / 2), math.cos(rad + math.pi / 2)
    spans = [(w or DEFAULT_WIDTH_M) + SPACING_EXTRA_M for w in widths]
    total = sum(spans)
    slots, offset = [], -total / 2
    for s in spans:
        mid = offset + s / 2
        slots.append((cx + rx * mid, cy + ry * mid))
        offset += s
    return slots


# Square (battle 20261123-152116: six yari ashigaru units and the general against six heavy cavalry units): a
# line of spears is open at the flanks and behind, the cavalry rode round it, and the general, alone behind the
# line, was charged and killed - the whole army broke with 1000 of its 1240 men still standing. In a square the
# infantry units form the sides of a closed ring facing outwards, everyone else of the group (the general,
# cavalry, missile units) stands inside it. The units fight what charges them; the engage reflex only reaches
# SQUARE_ENGAGE_M so nobody leaves the ring to chase horsemen.
SQUARE_MIN_SIDES = 3
SQUARE_DEPTH_M = 4.0     # a side's centre sits this far outside the ring's inner edge (half a unit's depth)
SQUARE_ENGAGE_M = 10.0


def square_slots(n: int, cx: float, cy: float, facing: float, side: float) -> list[tuple[float, float, float]]:
    """n sides of a closed ring (a regular polygon) around (cx, cy), the first one facing `facing`:
    -> [(x, y, outward facing)] clockwise."""
    apothem = side / (2 * math.tan(math.pi / n)) + SQUARE_DEPTH_M
    out = []
    for i in range(n):
        f = (facing + 360.0 * i / n) % 360
        out.append((cx + math.sin(math.radians(f)) * apothem, cy + math.cos(math.radians(f)) * apothem, f))
    return out


def square_members(members: list[U]) -> tuple[list[U], list[U]]:
    """-> (units forming the sides: melee infantry first, then missile infantry; units inside the ring)."""
    sides = [u for u in members if u.kind == "inf" and not u.general]
    sides.sort(key=lambda u: u.missile)
    return sides, [u for u in members if u not in sides]


class Executor:
    def __init__(self, ai: int, timings: dict[str, dict] | None = None, stats: dict[str, dict] | None = None):
        self.ai = ai
        self.timings = timings or {}  # ability -> {active, recharge, uses} from the game's database
        self.stats = stats or {}      # unit type -> stats from the game's database
        self.plan: dict | None = None
        self.plan_t = 0.0
        self.slots: dict[int, tuple[float, float, float]] = {}  # unit -> (x, y, facing) of its group's line
        self.slot_width: dict[int, float] = {}                  # unit -> frontage it forms at (sides of a square)
        self.issued: dict[int, tuple[str, float]] = {}          # unit -> (signature, battle time sent)
        self.engaged: dict[int, int] = {}                      # unit -> enemy it is engaging by reflex
        self.last_orders: list[dict] = []
        self.buildings: dict[int, dict] = {}                   # id -> building (from the bridge), for sieges
        self.pending_abilities: list[dict] = []                # from the latest plan, sent on the next tick
        self.ability_used: dict[tuple[int, str], list[float]] = {}  # (unit, ability) -> battle times sent
        self.ability_log: list[dict] = []                      # every ability sent: {t, unit, ability}
        self.via_slots: dict[int, list[tuple[float, float, float]]] = {}  # unit -> its spots at the group's waypoints
        self.via_reached: dict[int, list[tuple[float, float]]] = {}       # unit -> waypoints it has been through
        self.retarget: dict[int, int] = {}                      # unit -> the enemy it took on when its target broke
        self.melee: dict[int, tuple[float, int, int]] = {}      # cavalry unit -> (in melee since, its men then, target)
        self.pullback: dict[int, tuple[float, float, float, int]] = {}  # cavalry unit -> (x, y, until, target)
        self.pullbacks: list[dict] = []                         # every pull-back: {t, unit, target}
        self.shot: dict[int, str] = {}                          # ship -> shot type we last told it to load
        self.group_issued: dict[str, tuple] = {}  # game-AI group -> (signature, battle time sent, target id)
        self.defend_at: dict[str, tuple[float, float]] = {}     # ai_defend group -> the point it holds
        self.assault_slot: dict[int, int] = {}                  # assaulting unit -> wall piece it climbs
        self.assault_done: dict[int, set[int]] = {}             # assaulting unit -> castle levels it is past
        self.dismount_sent: set[int] = set()                     # cavalry told to dismount (once each)
        self.climb_sends: dict[tuple[int, int], int] = {}       # (unit, wall piece) -> climb orders sent
        self.climb_failed: dict[int, set[int]] = {}             # unit -> pieces it gave up on
        self.wave_wait: dict[int, float] = {}                   # climber -> battle time it began waiting below the top
        self.wave_go: set[int] = set()                          # climbers whose wave has gone up
        self.wave_note: dict[int, str] = {}                     # climber -> what it waits for, for the report
        self.gun_note: dict[int, str] = {}                      # gun -> why it is moving, for the report
        self.now = 0.0

    def set_buildings(self, buildings: dict[int, dict] | None) -> None:
        self.buildings = buildings or {}

    # ---------------------------------------------------------------- special abilities
    # The game does not report which ability is active (current_special_ability() said "none" all through a battle
    # in which units used them), so the state comes from what was sent and the durations in the game's database.
    # Recharge is counted from activation.

    def ability_status(self, uid: int, ability: str, t: float) -> tuple[str, float]:
        """-> ("ready", 0) | ("active", seconds left) | ("recharging", seconds until ready) | ("used up", 0)."""
        used = self.ability_used.get((uid, ability))
        if not used:
            return "ready", 0.0
        tm = self.timings.get(ability, DEFAULT_TIMING)
        age = t - used[-1]
        if age < tm["active"]:
            return "active", tm["active"] - age
        if tm.get("uses", -1) > 0 and len(used) >= tm["uses"]:
            return "used up", 0.0
        if age < tm["recharge"]:
            return "recharging", tm["recharge"] - age
        return "ready", 0.0

    def ability_text(self, uid: int, ability: str, t: float) -> str:
        st, left = self.ability_status(uid, ability, t)
        if st == "active":
            return f"{ability} (ACTIVE, {left:.0f}s left)"
        if st == "recharging":
            return f"{ability} (recharging, ready in {left:.0f}s)"
        if st == "used up":
            return f"{ability} (used up)"
        return f"{ability} (ready)"

    def set_plan(self, plan: dict, units: list[U], t: float) -> list[str]:
        """-> problems (abilities that are not ready are dropped)."""
        self.plan, self.plan_t = plan, t
        self.slots = {}
        self.slot_width = {}
        self.retarget = {}  # a new plan: its targets first, replacements chosen afresh
        problems = []
        self.pending_abilities = []
        game_ai = {i for g in plan["groups"] if g["task"] in GAME_AI_TASKS for i in g["units"]}
        # an ai_defend group without a position keeps the point it was given (re-taking its centre every plan
        # would let the point drift with the fighting); a position from the general always wins
        self.defend_at = {g["name"]: (tuple(g["position"]) if g.get("position") else self.defend_at[g["name"]])
                          for g in plan["groups"] if g["task"] == "ai_defend"
                          and (g.get("position") or g["name"] in self.defend_at)}
        # a new plan chooses targets afresh: a game-AI group keeps its last target only within one plan
        self.group_issued = {k: (v[0], v[1], None) for k, v in self.group_issued.items()}
        for a in plan.get("abilities") or []:
            st, left = self.ability_status(a["unit"], a["ability"], t)
            if a["unit"] in game_ai:
                # the game's AI runs that unit: we hold no controller for it (siege 20261114-110635: 5 refused)
                problems.append(f"ability {a['ability']} on {a['unit']}: the unit is in a game-AI group (the "
                                f"game's AI decides its abilities); not sent")
            elif st == "ready":
                self.pending_abilities.append(a)
            else:
                problems.append(f"ability {a['ability']} on {a['unit']}: {st}"
                                + (f", {left:.0f}s" if left else "") + "; not sent")
        by_id = {u.id: u for u in units}
        enemies = [u for u in units if abs(u.alliance) != self.ai and u.fighting_fit]
        ecx = sum(e.x for e in enemies) / len(enemies) if enemies else 0.0
        ecy = sum(e.y for e in enemies) / len(enemies) if enemies else 0.0
        for g in plan["groups"]:
            if g["task"] not in ("move", "hold"):
                continue
            members = [by_id[i] for i in g["units"] if i in by_id]
            if not members:
                continue
            if g["position"]:
                cx, cy = g["position"]
            else:
                cx, cy = sum(u.x for u in members) / len(members), sum(u.y for u in members) / len(members)
            facing = g["facing"] if g["facing"] is not None else bearing(cx, cy, ecx, ecy)
            if g.get("formation") == "square":
                sides, inside = square_members(members)
                if len(sides) >= SQUARE_MIN_SIDES:
                    side = max((u.w or DEFAULT_WIDTH_M) for u in sides) + SPACING_EXTRA_M / 2
                    ring = square_slots(len(sides), cx, cy, facing, side)
                    # each unit takes the side whose direction from the centre is closest to where it stands now
                    # (tried for every rotation of the ring order, so nobody crosses the square)
                    sides.sort(key=lambda u: bearing(cx, cy, u.x, u.y))
                    best = min(range(len(sides)), key=lambda k: sum(
                        math.hypot(u.x - ring[(i + k) % len(ring)][0], u.y - ring[(i + k) % len(ring)][1])
                        for i, u in enumerate(sides)))
                    for i, u in enumerate(sides):
                        x, y, f = ring[(i + best) % len(ring)]
                        self.slots[u.id] = (x, y, f)
                        self.slot_width[u.id] = side - SPACING_EXTRA_M / 2
                    for u, (sx, sy) in zip(inside, line_slots(len(inside), cx, cy, facing,
                                                              [min(u.w or 20.0, 20.0) for u in inside])):
                        self.slots[u.id] = (sx, sy, facing)
                    continue
            rad = math.radians(facing)
            rx, ry = math.sin(rad + math.pi / 2), math.cos(rad + math.pi / 2)
            # keep left-to-right order as they stand now, so units do not cross each other's paths
            members.sort(key=lambda u: (u.x - cx) * rx + (u.y - cy) * ry)
            for u, (sx, sy) in zip(members, line_slots(len(members), cx, cy, facing,
                                                       [line_width(u) for u in members])):
                self.slots[u.id] = (sx, sy, facing)
        # waypoints: each unit gets its own spot at every waypoint (a line across the direction of travel), so a
        # group goes around a flank side by side instead of piling onto one point
        self.via_slots = {}
        for g in plan["groups"]:
            members = [by_id[i] for i in g["units"] if i in by_id]
            if not g.get("via") or not members:
                continue
            px, py = sum(u.x for u in members) / len(members), sum(u.y for u in members) / len(members)
            for wx, wy in g["via"]:
                travel = bearing(px, py, wx, wy)
                rad = math.radians(travel)
                rx, ry = math.sin(rad + math.pi / 2), math.cos(rad + math.pi / 2)
                members.sort(key=lambda u: (u.x - px) * rx + (u.y - py) * ry)
                for u, (sx, sy) in zip(members, line_slots(len(members), wx, wy, travel, [u.w for u in members])):
                    self.via_slots.setdefault(u.id, []).append((sx, sy, travel))
                px, py = wx, wy
        return problems

    def _via_step(self, u: U, g: dict) -> dict | None:
        """The move to the unit's next waypoint, or None when it has been through all of them. A waypoint counts as
        passed if the unit was ever within VIA_REACHED_M of it - plans are often repeated, and a repeated plan must
        not send units back to a waypoint they already went through."""
        reached = self.via_reached.setdefault(u.id, [])
        for (wx, wy), (sx, sy, travel) in zip(g.get("via") or [], self.via_slots.get(u.id, [])):
            if any(math.hypot(wx - rx, wy - ry) < VIA_REACHED_M * 1.5 for rx, ry in reached):
                continue
            if math.hypot(u.x - sx, u.y - sy) < VIA_REACHED_M:
                reached.append((wx, wy))
                continue
            return {"cmd": "move", "unit": u.id, "x": sx, "y": sy, "facing": travel, "width": u.w or None,
                    "run": g["run"], "_sig": f"via:{round(sx / 5)}:{round(sy / 5)}:{g['run']}"}
        return None

    def _fort_centre(self) -> tuple[float, float]:
        pts = [(b["x"], b["y"]) for b in self.buildings.values()
               if b.get("x") is not None and building_kind(b.get("name")) in ("wall", "tower", "gate")]
        if not pts:
            return 0.0, 0.0
        return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)

    @staticmethod
    def _on_piece(u: U, b: dict | None) -> bool:
        """Up on that wall piece: next to it and higher than its base."""
        return b is not None and b.get("x") is not None and \
            math.hypot(u.x - b["x"], u.y - b["y"]) < ON_WALL_M and u.z >= (b.get("z") or 0) + ON_WALL_UP_M

    def _assault(self, u: U, g: dict, by_id: dict[int, U], enemies: list[U]) -> dict | None:
        """Storm the castle: missile units shoot the best defender in reach, cavalry waits (it cannot climb),
        infantry climbs the next ring at its own spread-out wall piece, then the next ring, then occupies the top.
        Damaged pieces are not used as ways in: in siege 20261113-201310 units sent through pieces at health 0
        stopped 40-70 m short of them for over 100 s - the game found no path."""
        forts = [b for b in self.buildings.values()
                 if b.get("x") is not None and b.get("owner") and b.get("owner") != self.ai
                 and building_kind(b.get("name")) in ("wall", "gate", "tower", "keep")]
        target = self._best_target(u, enemies)
        if not forts:  # no enemy castle (taken, or a field battle): just attack
            return None if target is None else {"cmd": "attack", "unit": u.id, "target": target.id, "run": True,
                                                "_sig": f"attack:{target.id}"}
        forts = [{**b, "kind": building_kind(b.get("name"))} for b in forts]
        levels = castle_levels(forts)
        top = [f for f in forts if f["kind"] == "keep"] or levels[-1]
        cx, cy = sum(f["x"] for f in top) / len(top), sum(f["y"] for f in top) / len(top)
        occupy = {"cmd": "occupy", "unit": u.id, "x": cx, "y": cy, "run": True,
                  "_sig": f"occupy:{round(cx / 5)}:{round(cy / 5)}"}
        broken = lambda f: isinstance(f.get("hp"), (int, float)) and f["hp"] < 0.05
        members = [by_id[i] for i in g["units"] if i in by_id and by_id[i].fighting_fit]
        if u.missile and (u.kind == "cav" or u.id in self._assault_shooters(members)):
            # shoot the defenders while the others climb
            return None if target is None else {"cmd": "attack", "unit": u.id, "target": target.id,
                                                "run": False, "_sig": f"attack:{target.id}"}
        if u.kind == "cav":
            return self._dismount(u)  # cannot climb: it tries to dismount once, otherwise waits
        done = self.assault_done.setdefault(u.id, set())
        ud = math.hypot(u.x - cx, u.y - cy)
        # levels it is past: closer to the centre than that ring's piece next to it, or up on its own piece
        cur = self.buildings.get(self.assault_slot.get(u.id, -1))
        inside = set()  # rings it is past on the ground (not just up on the wall)
        for i, lv in enumerate(levels):
            p = min(lv, key=lambda f: math.hypot(u.x - f["x"], u.y - f["y"]))
            pd = math.hypot(p["x"] - cx, p["y"] - cy)
            if ud < pd - ASSAULT_INSIDE_M:
                done.add(i)
                inside.add(i)
            if cur is not None and any(f["id"] == cur["id"] for f in lv) and self._on_piece(u, cur):
                done.add(i)
            if i in done and ud > pd + ASSAULT_OUTSIDE_M and u.z < (p.get("z") or 0) + ON_WALL_UP_M:
                # back outside, below the wall (siege 20261121-083253: units halted on the outer wall went back
                # down outside, and were then sent at the inner ring - ignored for 10+ minutes): this ring and
                # every one inside it again
                done.difference_update(range(i, len(levels)))
                break
        todo = [i for i in range(len(levels)) if i not in done]
        if not todo:
            # over every ring: fight the defenders up here (siege 20261114-105902: a unit told to occupy stood
            # 140 s at the top with an enemy 52 m away); occupy once none is near
            self.assault_slot.pop(u.id, None)
            near = [e for e in enemies if dist(u, e) < TOP_FIGHT_M]
            if near:
                foe = self._best_target(u, near)
                return {"cmd": "attack", "unit": u.id, "target": foe.id, "run": True, "_sig": f"attack:{foe.id}"}
            return occupy
        last = len(levels) - 1
        self.wave_note.pop(u.id, None)
        if todo == [last] and last > 0 and u.id not in self.wave_go:
            shooters = self._assault_shooters(members)
            climbers = [m for m in members if m.kind != "cav" and m.id not in shooters]
            up = [m for m in climbers
                  if m.id == u.id or all(i in self.assault_done.get(m.id, ()) for i in range(last))]
            need = min(WAVE_MIN, len(climbers))
            since = self.wave_wait.setdefault(u.id, self.now)
            if len(up) < need and self.now - since < WAVE_WAIT_MAX_S:
                self.wave_note[u.id] = (f" | waiting below the top ring for the assault wave ({len(up)}/{need} "
                                        f"ready, goes in {WAVE_WAIT_MAX_S - (self.now - since):.0f}s at the latest)")
                close = [e for e in enemies if dist(u, e) < WAVE_FIGHT_M]
                if close:  # waiting is no reason to stand still in a fight
                    foe = self._best_target(u, close)
                    return {"cmd": "attack", "unit": u.id, "target": foe.id, "run": True, "_sig": f"attack:{foe.id}"}
                if not all(i in inside for i in range(last)):
                    # still up on the wall it climbed: a halt there sends it back down OUTSIDE (siege
                    # 20261121-083253); no new order, it waits up there
                    return None
                return {"cmd": "halt", "unit": u.id, "_sig": "wave"}
            self.wave_go.add(u.id)
            self.wave_wait.pop(u.id, None)
        lv = levels[todo[0]]
        failed = self.climb_failed.setdefault(u.id, set())
        if cur is not None and self.climb_sends.get((u.id, cur["id"]), 0) >= CLIMB_MAX_SENDS:
            failed.add(cur["id"])  # sent there again and again without getting up: try another piece
        if cur is not None and any(f["id"] == cur["id"] for f in lv) and not broken(cur) and cur["id"] not in failed:
            b = cur
        else:
            walls = [f for f in lv if f["kind"] == "wall" and not broken(f) and f["id"] not in failed]
            if not walls:
                return occupy  # nothing (left) to climb on this ring: go for the top
            taken = [self.assault_slot.get(m.id) for m in members if m.id != u.id]
            if todo[0] == 0:
                # outer ring: points spread along the side the group comes from, shared out
                gx, gy = sum(m.x for m in members) / len(members), sum(m.y for m in members) / len(members)
                points = spread(walls, lambda f: math.hypot(f["x"] - gx, f["y"] - gy), max(3, len(members)),
                                ASSAULT_SPREAD_M)
                b = min(points, key=lambda f: (taken.count(f["id"]), math.hypot(u.x - f["x"], u.y - f["y"])))
            else:
                # inner rings: a piece near the unit (siege 20261114-103844: points chosen for the group sent units
                # across the castle, 10-15 tries each), others' pieces cost a little extra so they spread
                b = min(walls, key=lambda f: math.hypot(u.x - f["x"], u.y - f["y"])
                        + ASSAULT_SHARE_PENALTY_M * taken.count(f["id"]))
            self.assault_slot[u.id] = b["id"]
        return {"cmd": "climb", "unit": u.id, "building": b["id"], "run": True, "_sig": f"climb:{b['id']}"}

    def _dismount(self, u: U) -> dict | None:
        """Cavalry that can dismount (89 unit types, unit_stats_land can_dismount; the player's button) and could
        then climb like infantry. The script API has no dismount command: the bridge tries the likely ways and
        logs which the game takes (probe). Once per unit; None when already sent or the unit cannot dismount."""
        if "can dismount" in (self.stats.get(u.type) or {}).get("traits", []) and u.id not in self.dismount_sent:
            self.dismount_sent.add(u.id)
            self.ability_used.setdefault((u.id, "dismount"), []).append(self.plan_t)  # shows as used up
            return {"cmd": "dismount", "unit": u.id, "_sig": "dismount"}
        return None

    def _enemy_forts(self) -> list[dict]:
        return [b for b in self.buildings.values()
                if b.get("x") is not None and b.get("owner") and b.get("owner") != self.ai
                and building_kind(b.get("name")) in ("wall", "gate", "tower", "keep")]

    def _on_castle(self, e: U) -> bool:
        """An enemy up on its castle (on a wall, tower or gate, or garrisoned): cavalry cannot reach it (siege
        20261114-103844: cavalry sent at gunners on a wall, then at a gate)."""
        return on_castle(e, self._enemy_forts())

    def _assault_shooters(self, members: list[U]) -> set[int]:
        """The missile infantry of an assault group that stays below and shoots: a third (at least one), the
        longest-ranged first. The rest climb - in the gunpowder era nearly all infantry has rifles (siege
        20261113-195645: 22 of 40 units), and riflemen climb and fight with the bayonet."""
        missile = sorted((m for m in members if m.missile and m.kind == "inf"), key=lambda m: (-m.range, m.id))
        return {m.id for m in missile[:max(1, round(len(missile) * ASSAULT_SHOOT_SHARE))]} if missile else set()

    def _game_ai_orders(self, ours: list[U], enemies: list[U], t: float) -> list[dict]:
        """One order per group the game's AI runs: its units and objective. Sent when the group changes, and again
        every GAME_AI_REISSUE_S. assault: capture the enemy's castle (its top level's centre); in a field battle,
        where there is none, attack the enemy unit nearest to the group."""
        if self.plan is None:
            return []
        fit = {u.id: u for u in ours}
        forts = [{**b, "kind": building_kind(b.get("name"))} for b in self.buildings.values()
                 if b.get("x") is not None and b.get("owner") and b.get("owner") != self.ai
                 and building_kind(b.get("name")) in ("wall", "gate", "tower", "keep")]
        out = []
        for g in self.plan["groups"]:
            if g["task"] not in GAME_AI_TASKS:
                continue
            members = sorted(i for i in g["units"] if i in fit)
            if not members or (not enemies and g["task"] != "ai_defend"):
                continue
            gx = sum(fit[i].x for i in members) / len(members)
            gy = sum(fit[i].y for i in members) / len(members)
            if g["task"] == "ai_defend":
                (x, y) = self.defend_at.setdefault(g["name"], (gx, gy))
                objective = "defend"
            elif g["task"] == "ai_attack":
                x, y, objective = gx, gy, "attack"
            elif forts:
                top = [f for f in forts if f["kind"] == "keep"] or castle_levels(forts)[-1]
                x, y = sum(f["x"] for f in top) / len(top), sum(f["y"] for f in top) / len(top)
                objective = GAME_AI_TASKS[g["task"]]
            else:
                x, y, objective = gx, gy, "attack"
            by_id = {e.id: e for e in enemies}
            last = self.group_issued.get(g["name"])
            if g["task"] == "ai_attack" and g.get("target") in by_id:
                target = by_id[g["target"]]
            elif objective == "attack" and last is not None and last[2] in by_id:
                target = by_id[last[2]]  # keep the group's target while it fights on (no re-targeting every tick)
            elif enemies:
                target = min(enemies, key=lambda e: math.hypot(e.x - gx, e.y - gy))
            else:
                target = None
            # An attack's order does not depend on where the group stands: with the group's moving centre in the
            # signature the order went out almost every tick (B0 20261130-123806: 560 in 530 s), re-telling the
            # game's planner its target before it could choose its own.
            sig = (f"{objective}:{members}:{target.id if target else ''}" if objective == "attack"
                   else f"{objective}:{members}:{round(x)}:{round(y)}")
            if last is None or last[0] != sig or t - last[1] >= GAME_AI_REISSUE_S:
                self.group_issued[g["name"]] = (sig, t, target.id if target else None)
                out.append({"cmd": "ai_group", "group": g["name"], "units": members, "objective": objective,
                            "x": round(x, 1), "y": round(y, 1), "radius": GAME_AI_DEFEND_RADIUS_M,
                            "target": target.id if target else None})
        return out

    def _group_of(self, uid: int) -> dict | None:
        if self.plan:
            for g in self.plan["groups"]:
                if uid in g["units"]:
                    return g
        return None

    def tick(self, units: list[U], t: float) -> tuple[list[int], list[dict]]:
        """-> (units to control, new orders). Without a plan: control nothing."""
        if self.plan is None:
            return [], []
        self.now = t
        ours = [u for u in units if u.alliance == self.ai and u.fighting_fit]
        enemies = [u for u in units if abs(u.alliance) != self.ai and u.fighting_fit]
        by_id = {u.id: u for u in units}
        orders, take = [], []
        for u in ours:
            g = self._group_of(u.id)
            if g is not None and g["task"] in GAME_AI_TASKS:
                continue  # the game's AI runs it (see _game_ai_orders)
            take.append(u.id)
            want = self._gun_reach(u, self._hit_and_run(u, self._want(u, by_id, enemies), by_id, enemies, t), by_id)
            if want is None:
                continue
            sig = want.pop("_sig")
            last = self.issued.get(u.id)
            stale = last is not None and t - last[1] > REISSUE_S and not u.moving
            if want["cmd"] == "climb":
                # A unit standing on the wall it was sent to is not stuck: a repeat sent it down and up again
                # (siege 20261113-201310: altitude 12 -> 5 -> 12 for 250 s). But a unit fighting on the wall it
                # climbed drops the order for the next ring, and with no repeat it stood there 200-450 s (siege
                # 20261114-102539, every climber). So: repeat after CLIMB_RETRY_S still, unless up on its piece.
                stale = last is not None and t - last[1] > CLIMB_RETRY_S and not u.moving and \
                    not self._on_piece(u, self.buildings.get(want["building"]))
            if last is None or last[0] != sig or stale:
                self.issued[u.id] = (sig, t)
                orders.append(want)
                if want["cmd"] == "climb":
                    k = (u.id, want["building"])
                    self.climb_sends[k] = self.climb_sends.get(k, 0) + 1
        orders.extend(self._game_ai_orders(ours, enemies, t))
        # ships: load the group's shot type when it changes (the game does not report the loaded one)
        for u in ours:
            g = self._group_of(u.id)
            if u.kind == "ship" and g and g.get("shot") and self.shot.get(u.id) != g["shot"]:
                self.shot[u.id] = g["shot"]
                orders.append({"cmd": "shot_type", "unit": u.id, "shot": g["shot"]})
        # special abilities: once per plan, after the unit's movement order, and only when ready (the general
        # often repeats its last plan, abilities included)
        fit = {u.id for u in ours}
        for a in self.pending_abilities:
            if a["unit"] in fit and self.ability_status(a["unit"], a["ability"], t)[0] == "ready":
                self.ability_used.setdefault((a["unit"], a["ability"]), []).append(t)
                self.ability_log.append({"t": t, "unit": a["unit"], "ability": a["ability"]})
                orders.append({"cmd": "ability", "unit": a["unit"], "ability": a["ability"]})
                if a["ability"] == "dismount":
                    self.dismount_sent.add(a["unit"])  # the general did it: no second (toggling) order
        self.pending_abilities = []
        self.last_orders = orders
        return take, orders

    def unit_note(self, uid: int) -> str:
        """What the executor is doing with the unit on its own, for the report."""
        if uid in self.pullback:
            return " | pulling back after its charge, will charge again"
        if uid in self.shot:
            return f" | loaded: {self.shot[uid]}"
        if uid in self.wave_note:
            return self.wave_note[uid]
        if uid in self.gun_note:
            return self.gun_note[uid]
        return ""

    def _gun_reach(self, u: U, want: dict | None, by_id: dict[int, U]) -> dict | None:
        """A gun told to attack a target out of its range moves to GUN_RANGE_MARGIN_M inside it first, on the line
        to the target, facing it; in range, the attack goes out unchanged."""
        self.gun_note.pop(u.id, None)
        if u.kind != "art" or not u.range or want is None or want.get("cmd") != "attack":
            return want
        target = by_id.get(want["target"])
        if target is None:
            return want
        d = dist(u, target)
        if d <= u.range:
            return want
        step = d - (u.range - GUN_RANGE_MARGIN_M)
        facing = bearing(u.x, u.y, target.x, target.y)
        x = u.x + math.sin(math.radians(facing)) * step
        y = u.y + math.cos(math.radians(facing)) * step
        self.gun_note[u.id] = f" | {d:.0f} m from its target, range {u.range:.0f}: moving into range first"
        return {"cmd": "move", "unit": u.id, "x": x, "y": y, "facing": facing, "width": u.w or None, "run": True,
                "_sig": f"gunreach:{target.id}:{round(x / 20)}:{round(y / 20)}"}

    def _hit_and_run(self, u: U, want: dict | None, by_id: dict[int, U], enemies: list[U], t: float) -> dict | None:
        pb = self.pullback.get(u.id)
        if pb is not None and (want is None or want.get("cmd") != "attack"):
            del self.pullback[u.id]  # the general gave it something else to do: that wins
            pb = None
        if pb is not None:
            x, y, until, target = pb
            tgt = by_id.get(target)
            if t < until and math.hypot(u.x - x, u.y - y) > 15 and tgt is not None and tgt.fighting_fit:
                return {"cmd": "move", "unit": u.id, "x": x, "y": y, "facing": bearing(x, y, tgt.x, tgt.y),
                        "run": True, "_sig": f"pullback:{round(x / 10)}:{round(y / 10)}"}
            del self.pullback[u.id]  # back far enough (or the target is gone): charge again
            self.melee.pop(u.id, None)
        if u.kind != "cav" or want is None or want.get("cmd") != "attack":
            self.melee.pop(u.id, None)
            return want
        target = by_id.get(want["target"])
        if target is None:
            return want
        # The melee is with whoever the cavalry is in contact with, which need not be its target: battle 141245,
        # cavalry sent at a gun was caught by the Kyoto Police guarding it (16 m off, the gun 60 m) and lost 35 men
        # in 44 s without ever pulling back, because only the distance to the gun was checked.
        # So the melee runs while it touches any enemy, and is judged by the worst of them (spears first).
        contact = [e for e in enemies if dist(u, e) <= CAV_CONTACT_M]
        m = self.melee.get(u.id)
        if not contact:
            if m is not None and not any(dist(u, e) <= CAV_CONTACT_M * 2 for e in enemies):
                del self.melee[u.id]  # centres jitter in a melee: only a clear gap ends it
            return want
        foe = max(contact, key=lambda e: (self.stats.get(e.type, {}).get("vs_cav", 0), e.id == target.id))
        if m is None:
            self.melee[u.id] = (t, u.men, foe.id)
            return want
        since, men_then, _ = m
        st = self.stats.get(foe.type, {})
        lost = (men_then - u.men) / men_then if men_then else 0.0
        hold = CAV_MELEE_SPEARS_S if st.get("vs_cav", 0) > 0 else CAV_MELEE_S
        if lost < CAV_LOSS_PULL and (foe.kind == "art" or (foe.men0 and foe.men < foe.men0 * CAV_STAY_BELOW)
                                     or t - since < hold):
            return want
        # pull back away from the enemies around it, then charge again
        close = [e for e in enemies if dist(u, e) < 150] or [target]
        cx, cy = sum(e.x for e in close) / len(close), sum(e.y for e in close) / len(close)
        away = math.radians(bearing(cx, cy, u.x, u.y))
        x, y = u.x + math.sin(away) * CAV_PULLBACK_M, u.y + math.cos(away) * CAV_PULLBACK_M
        self.pullback[u.id] = (x, y, t + CAV_PULLBACK_S, target.id)
        self.pullbacks.append({"t": t, "unit": u.id, "target": target.id, "foe": foe.id})
        self.melee.pop(u.id, None)
        return {"cmd": "move", "unit": u.id, "x": x, "y": y, "facing": bearing(x, y, target.x, target.y),
                "run": True, "_sig": f"pullback:{round(x / 10)}:{round(y / 10)}"}

    def _best_target(self, u: U, enemies: list[U], within: float | None = None) -> U | None:
        """The enemy to take on: distance weighed by the matchup. within: only enemies closer than this."""
        if within is not None:
            enemies = [e for e in enemies if dist(u, e) < within]
        if not enemies:
            return None
        nearest = min(dist(u, e) for e in enemies)
        pool = [e for e in enemies if dist(u, e) <= nearest + RETARGET_REACH_M]
        return min(pool, key=lambda e: (dist(u, e) + 20) * matchup(u, e, self.stats))

    def _want(self, u: U, by_id: dict[int, U], enemies: list[U]) -> dict | None:
        g = self._group_of(u.id)
        near = min(enemies, key=lambda e: dist(u, e)) if enemies else None
        d = dist(u, near) if near else 1e9
        # units manning or scaling a wall stay on it: no reflexes pull them off
        reflexes = g is not None and g["task"] not in ("garrison", "climb", "assault")

        # reflex: missile units step back from melee threats
        if reflexes and g["keep_range_m"] > 0 and u.missile and near and not near.missile and d < g["keep_range_m"]:
            away = bearing(near.x, near.y, u.x, u.y)
            step = g["keep_range_m"] - d + 25
            x = u.x + math.sin(math.radians(away)) * step
            y = u.y + math.cos(math.radians(away)) * step
            return {"cmd": "move", "unit": u.id, "x": x, "y": y, "facing": (away + 180) % 360, "run": True,
                    "_sig": f"evade:{near.id}:{round(x / 20)}:{round(y / 20)}"}

        # reflex: engage what comes close (and stay on it until it breaks); a square only fights what reaches it
        engage = g["engage_within_m"] if g is not None else 0.0
        if g is not None and g.get("formation") == "square" and u.id in self.slots:
            engage = min(engage, SQUARE_ENGAGE_M)
        if reflexes and engage > 0:
            cur = by_id.get(self.engaged.get(u.id, -1))
            if cur is not None and cur.fighting_fit and dist(u, cur) < engage * 2:
                return {"cmd": "attack", "unit": u.id, "target": cur.id, "run": True, "_sig": f"attack:{cur.id}"}
            self.engaged.pop(u.id, None)
            pick = self._best_target(u, enemies, within=engage)
            if pick is not None and not (u.kind == "cav" and matchup(u, pick, self.stats) > 2):
                self.engaged[u.id] = pick.id  # (cavalry does not ride into spears by reflex)
                return {"cmd": "attack", "unit": u.id, "target": pick.id, "run": True, "_sig": f"attack:{pick.id}"}

        if g is None:
            return None  # not in the plan: keep its last order
        if g.get("via"):
            step = self._via_step(u, g)
            if step is not None:
                return step
        task = g["task"]
        if u.kind == "cav" and task in ("attack", "climb", "attack_building") and self._enemy_forts():
            # attacking a castle, cavalry cannot climb, break gates or reach units up on the castle: it tries to
            # dismount once (probe), otherwise it takes an enemy on the ground or waits
            wanted = by_id.get(g["target"]) if task == "attack" else None
            if task != "attack" or (wanted is not None and self._on_castle(wanted)):
                d = self._dismount(u)
                if d is not None:
                    return d
                if task != "attack":
                    return None
            if task == "attack":
                ground = [e for e in enemies if not self._on_castle(e)]
                target = wanted if wanted is not None and wanted.fighting_fit and wanted in ground else \
                    self._best_target(u, ground)
                return None if target is None else {"cmd": "attack", "unit": u.id, "target": target.id,
                                                    "run": g["run"] or dist(u, target) < 80,
                                                    "_sig": f"attack:{target.id}"}
        if task == "attack":
            target = by_id.get(g["target"])
            if target is None or not target.fighting_fit:
                # target lost: a new one by distance and matchup, kept until it breaks too
                target = by_id.get(self.retarget.get(u.id, -1))
                if target is None or not target.fighting_fit:
                    target = self._best_target(u, enemies)
                    if target is None:
                        return None
                    self.retarget[u.id] = target.id
            return {"cmd": "attack", "unit": u.id, "target": target.id, "run": g["run"] or dist(u, target) < 80,
                    "_sig": f"attack:{target.id}"}
        if task == "withdraw":
            return {"cmd": "withdraw", "unit": u.id, "run": True, "_sig": "withdraw"}
        if task == "garrison":
            b = self.buildings.get(g["building"])
            if b is not None and b.get("x") is not None and building_kind(b.get("name")) in ("wall", "tower", "gate"):
                # Castle walls are not "defendable" buildings (run 20: defend_building refused every wall piece),
                # and a move to the piece's position leaves the unit at its foot (run 23: 4 m away, 7 m too low).
                # man_wall makes the bridge use climb_building - what the game's own scripts use to put units on
                # walls - and fall back to that move if the game refuses. Facing: away from the castle centre.
                cx, cy = self._fort_centre()
                facing = bearing(cx, cy, b["x"], b["y"])
                return {"cmd": "man_wall", "unit": u.id, "building": g["building"], "x": b["x"], "y": b["y"],
                        "facing": facing, "run": True, "_sig": f"man_wall:{g['building']}"}
            if u.garrisoned:
                return None  # inside
            return {"cmd": "garrison", "unit": u.id, "building": g["building"], "run": True,
                    "_sig": f"garrison:{g['building']}"}
        if task == "climb" and self._on_piece(u, self.buildings.get(g["building"])):
            return None  # up on the wall: it fights there until the general sends it on
        if task in ("climb", "attack_building"):
            return {"cmd": task, "unit": u.id, "building": g["building"], "run": True,
                    "_sig": f"{task}:{g['building']}"}
        if task in GAME_AI_TASKS:
            return None  # the game's AI runs the group
        if task == "assault":
            return self._assault(u, g, by_id, enemies)
        if task == "occupy":
            x, y = g["position"]
            return {"cmd": "occupy", "unit": u.id, "x": x, "y": y, "run": g["run"],
                    "_sig": f"occupy:{round(x / 5)}:{round(y / 5)}"}
        slot = self.slots.get(u.id)
        if slot is None:
            return None
        x, y, facing = slot
        width = self.slot_width.get(u.id) or line_width(u)
        if math.hypot(u.x - x, u.y - y) < 8 and abs(((u.h - facing) + 180) % 360 - 180) < 20 and \
                not (width and u.w and width > u.w + 5):
            return None  # in its slot and formed: nothing to do
        return {"cmd": "move", "unit": u.id, "x": x, "y": y, "facing": facing, "width": width,
                "run": g["run"], "_sig": f"move:{round(x / 5)}:{round(y / 5)}:{round(facing / 10)}:{g['run']}"}
