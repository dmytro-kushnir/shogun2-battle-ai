"""Unit tests for the server's own logic - no game, no recorded battle, no model:
usage-limit parsing, plan validation, the executor (waypoints, abilities, cavalry hit-and-run, matchups).

    .venv\\Scripts\\python tools\\test_logic.py      -> ALL OK
"""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from s2ai.executor import Executor  # noqa: E402
from s2ai.general import limit_reset  # noqa: E402
from s2ai.plan import validate  # noqa: E402
from s2ai.report import U  # noqa: E402

# a few unit types with the stats the executor looks at (the real ones come from the game's data.pack)
STATS = {
    "Cav_Sword_Katana_Cavalry": {"melee": 14, "vs_cav": 0},
    "Inf_Spear_Yari_Ashigaru": {"melee": 5, "vs_cav": 20},
    "Boshin_Inf_Spear_Kyoto_Police": {"melee": 8, "vs_cav": 20},
    "Inf_Sword_Katana_Samurai": {"melee": 12, "vs_cav": 0},
    "Boshin_Art_Armstrong_Guns": {"melee": 4, "vs_cav": 0},
}
TIMINGS = {"rapid_advance": {"active": 30.0, "recharge": 180.0, "uses": -1}}


def unit(i, al, x, y, kind="cav", men=80, typ="Cav_Sword_Katana_Cavalry", missile=False):
    return U(id=i, alliance=al, type=typ, kind=kind, missile=missile, general=False, men=men, men0=men, x=x, y=y,
             h=0, w=30, moving=False, running=False, routing=False, shattered=False, gone=False, ammo=None, range=0)


def group(units, task="attack", target=None, engage=0, via=None):
    return {"name": "g", "units": units, "task": task, "target": target, "building": None, "position": None,
            "via": via, "facing": None, "run": True, "engage_within_m": engage, "keep_range_m": 0}


def plan_of(*groups, abilities=()):
    return {"intent": "", "groups": list(groups), "abilities": list(abilities), "next_plan_in_s": 8}


def test_limit_reset():
    now = dt.datetime(2026, 11, 10, 9, 18).timestamp()
    at = lambda s: dt.datetime.fromtimestamp(limit_reset(s, now))  # noqa: E731
    r = at("You've hit your 5-hour limit · resets 12:10pm (Europe/Kyiv)")
    assert (r.hour, r.minute) == (12, 11), r  # a minute's margin
    r = at("You've hit your weekly limit · resets Nov 14, 3pm (Europe/Kyiv)")
    assert (r.month, r.day, r.hour) == (11, 14, 15), r
    r = at("You've hit your 5-hour limit · resets 8am")
    assert (r.day, r.hour) == (11, 8), r  # 8am already passed today: tomorrow
    assert limit_reset("Claude AI usage limit reached|1794000000", now) == 1794000060
    assert 25 * 60 < limit_reset("You've hit your limit", now) - now < 35 * 60  # no time given: wait a while
    assert limit_reset("API Error: 500 overloaded", now) is None
    # other wordings the CLI uses
    r = at("5-hour limit reached ∙ resets 3pm")
    assert (r.day, r.hour) == (10, 15), r
    r = at("Weekly limit reached ∙ resets Mon 9am")  # 2026-11-10 is a Tuesday: next Monday
    assert (r.month, r.day, r.hour) == (11, 16, 9), r
    r = at("Claude usage limit reached. Your limit will reset at 3pm (Europe/Kyiv).")
    assert (r.day, r.hour) == (10, 15), r
    assert 25 * 60 < limit_reset("You've hit your limit · resets Feb 30, 3pm", now) - now < 35 * 60  # no crash


def test_validate_and_waypoints():
    ex = Executor(2, TIMINGS, STATS)
    cav = [unit(1, 2, 0, -300), unit(2, 2, 40, -300)]
    enemy = [unit(9, 1, 0, 300, "inf", 200, "Inf_Sword_Katana_Samurai")]
    raw = plan_of(group([1, 2], target=9, via=[[-300, 280], [-300, 400]]),
                  abilities=[{"unit": 1, "ability": "rapid_advance"}])
    raw["reasoning"] = ""
    plan, probs = validate(raw, {1, 2}, {9}, set(), {1: ["rapid_advance"], 2: []})
    assert plan["groups"][0]["via"] == [[-300, 280], [-300, 400]], plan
    assert not ex.set_plan(plan, cav + enemy, 10)
    _, orders = ex.tick(cav + enemy, 10)
    assert orders[0]["cmd"] == "move" and abs(orders[0]["x"] + 300) < 40 and abs(orders[0]["y"] - 280) < 40, orders
    assert any(o["cmd"] == "ability" for o in orders)
    assert ex.ability_status(1, "rapid_advance", 20)[0] == "active"
    assert ex.ability_status(1, "rapid_advance", 100) == ("recharging", 90.0)
    assert ex.ability_status(1, "rapid_advance", 200)[0] == "ready"
    # the general repeats the plan, ability included: not sent again while active
    probs = ex.set_plan(plan, cav + enemy, 30)
    assert probs and "active" in probs[0], probs
    assert not any(o["cmd"] == "ability" for o in ex.tick(cav + enemy, 30)[1])
    # through waypoint 1 -> on to waypoint 2, and a repeated plan does not send them back
    for u in cav:
        u.x, u.y = ex.via_slots[u.id][0][:2]
    assert all(abs(o["y"] - 400) < 40 for o in ex.tick(cav + enemy, 40)[1] if o["cmd"] == "move")
    ex.set_plan(plan, cav + enemy, 45)
    for u in cav:
        u.y += 60
    assert all(abs(o["y"] - 400) < 40 for o in ex.tick(cav + enemy, 46)[1] if o["cmd"] == "move")
    for u in cav:
        u.x, u.y = ex.via_slots[u.id][1][:2]
    orders = ex.tick(cav + enemy, 60)[1]
    assert orders and all(o["cmd"] == "attack" for o in orders), orders
    # unknown units are dropped with a problem
    _, probs = validate(plan_of(group([1, 20013], target=9)), {1, 2}, {9}, set(), {})
    assert probs and "20013" in probs[0], probs


def test_cavalry_hit_and_run():
    plan = plan_of(group([1], target=9))
    ex = Executor(2, TIMINGS, STATS)
    cav = unit(1, 2, 0, 0)
    spears = unit(9, 1, 0, 20, "inf", 200, "Inf_Spear_Yari_Ashigaru")
    other = unit(8, 1, 60, 60, "inf", 200, "Inf_Sword_Katana_Samurai")
    us = [cav, spears, other]
    ex.set_plan(plan, us, 0)
    assert ex.tick(us, 0)[1][0]["cmd"] == "attack"
    assert not ex.tick(us, 5)[1]                  # charging: same order
    o = ex.tick(us, 6.5)[1]                       # 6.5 s on spears: pull back...
    assert o and o[0]["cmd"] == "move" and o[0]["y"] < -50, o   # ...away from them
    assert "pulling back" in ex.unit_note(1)
    cav.x, cav.y = o[0]["x"], o[0]["y"]
    o = ex.tick(us, 15)[1]
    assert o and o[0]["cmd"] == "attack", o       # back: charge again
    assert ex.unit_note(1) == ""

    # cutting down a gun crew: stays in, unless it loses too many men
    plan = plan_of(group([1], target=7))
    ex = Executor(2, TIMINGS, STATS)
    cav = unit(1, 2, 0, 0)
    gun = unit(7, 1, 0, 15, "art", 40, "Boshin_Art_Armstrong_Guns", True)
    ex.set_plan(plan, [cav, gun], 0)
    for t in range(0, 40, 2):
        assert not any(x["cmd"] == "move" for x in ex.tick([cav, gun], t)[1]), t
    cav.men = 60
    o = ex.tick([cav, gun], 41)[1]
    assert o and o[0]["cmd"] == "move", o

    # battle 141245: sent at a gun 60 m off, caught by the spears guarding it -> pulls back after 6 s
    ex = Executor(2, TIMINGS, STATS)
    cav = unit(1, 2, 0, 0)
    gun = unit(7, 1, 0, 60, "art", 40, "Boshin_Art_Armstrong_Guns", True)
    police = unit(12, 1, 5, 16, "inf", 200, "Boshin_Inf_Spear_Kyoto_Police")
    us = [cav, gun, police]
    ex.set_plan(plan, us, 0)
    assert ex.tick(us, 0)[1][0]["cmd"] == "attack"
    assert not ex.tick(us, 3)[1]
    o = ex.tick(us, 6.5)[1]
    assert o and o[0]["cmd"] == "move", o
    assert ex.pullbacks[-1]["foe"] == 12, ex.pullbacks

    # a new non-attack order ends a pull-back at once
    ex.set_plan(plan_of(group([1], task="hold")), us, 7)
    ex.tick(us, 7)
    assert 1 not in ex.pullback


def test_matchups():
    # the gun breaks; the police spears are nearest, another gun 150 m on: the cavalry takes the gun
    ex = Executor(2, TIMINGS, STATS)
    cav = unit(1, 2, 0, 0)
    gun1 = unit(7, 1, 0, 10, "art", 40, "Boshin_Art_Armstrong_Guns", True)
    gun1.routing = True
    police = unit(12, 1, 30, 30, "inf", 120, "Boshin_Inf_Spear_Kyoto_Police")
    gun2 = unit(6, 1, 0, 160, "art", 40, "Boshin_Art_Armstrong_Guns", True)
    us = [cav, gun1, police, gun2]
    ex.set_plan(plan_of(group([1], target=7)), us, 0)
    o = ex.tick(us, 0)[1]
    assert o[0]["cmd"] == "attack" and o[0]["target"] == 6, o
    # spears with an engage reflex go for cavalry over closer infantry
    sp = unit(30, 2, 0, 0, "inf", 200, "Inf_Spear_Yari_Ashigaru")
    foe_inf = unit(31, 1, 10, 15, "inf", 160, "Inf_Sword_Katana_Samurai")
    foe_cav = unit(32, 1, -25, 25)
    ex = Executor(2, TIMINGS, STATS)
    ex.set_plan(plan_of(group([30], task="hold", engage=50)), [sp, foe_inf, foe_cav], 0)
    assert ex.tick([sp, foe_inf, foe_cav], 0)[1][0]["target"] == 32
    # cavalry does not ride into spears by reflex
    cav = unit(1, 2, 0, 0)
    spears = unit(9, 1, 0, 30, "inf", 200, "Inf_Spear_Yari_Ashigaru")
    ex = Executor(2, TIMINGS, STATS)
    ex.set_plan(plan_of(group([1], task="hold", engage=60)), [cav, spears], 0)
    assert not any(o["cmd"] == "attack" for o in ex.tick([cav, spears], 0)[1])


def test_ship_shot_types():
    ships = [unit(1, 2, 0, 0, "ship", 70, "Boshin_Ironclad_Kotetsu"), unit(9, 1, 0, 800, "ship", 90, "X")]
    raw = plan_of(group([1], target=9))
    raw["groups"][0]["shot"] = "segment_shell"
    plan, _ = validate(raw, {1}, {9}, set(), {})
    assert plan["groups"][0]["shot"] == "segment_shell", plan
    bad, _ = validate({**raw, "groups": [{**raw["groups"][0], "shot": "x; os.exit()"}]}, {1}, {9}, set(), {})
    assert bad["groups"][0]["shot"] is None
    ex = Executor(2, TIMINGS, STATS)
    ex.set_plan(plan, ships, 0)
    o = ex.tick(ships, 0)[1]
    assert {"cmd": "shot_type", "unit": 1, "shot": "segment_shell"} in o, o
    assert not any(x["cmd"] == "shot_type" for x in ex.tick(ships, 1)[1])  # loaded once
    assert "segment_shell" in ex.unit_note(1)
    # battle 190434: the target sank while the model was thinking -> attack the nearest, not hold still
    plan, probs = validate(plan_of(group([1], target=10001)), {1}, {9}, set(), {})
    assert plan["groups"][0]["task"] == "attack" and "nearest" in probs[0], (plan, probs)
    ex = Executor(2, TIMINGS, STATS)
    ex.set_plan(plan, ships, 0)
    assert {"cmd": "attack", "unit": 1, "target": 9} == {k: v for k, v in ex.tick(ships, 0)[1][0].items()
                                                         if k in ("cmd", "unit", "target")}


def test_coastal_batteries():
    from s2ai import report
    from s2ai.gamedata import battery_stats
    # game data: building coastal_batteries_<size> <- crew Boshin_Art_Coastal_Guns_<Size> <- boshin_coastal_cannon_<size>
    stats = {"Boshin_Art_Coastal_Guns_Medium": {"guns": 6}, "Boshin_Art_Coastal_Guns__Large_MP": {"guns": 8}}
    shots = {"boshin_coastal_cannon_medium": ["p_med"], "boshin_coastal_cannon_large_mp": ["p_large"]}
    proj = {"p_med": {"shot": "solid_shot", "range": 1000, "damage": 200, "reload": 8},
            "p_large": {"shot": "solid_shot", "range": 1100, "damage": 300, "reload": 9}}
    bs = battery_stats(stats, shots, proj)
    assert bs["coastal_batteries_medium"] == {"kind": "battery", "guns": 6, "shot": "solid_shot", "range": 1000,
                                              "damage": 200, "reload": 8}, bs
    assert bs["coastal_batteries_large"]["guns"] == 8 and bs["coastal_batteries_large"]["range"] == 1100, bs
    # battle 20261112-192928: the frigate took damage from a battery at 862 m while no ship could reach it
    static = {10001: {"id": 10001, "alliance": 1, "type": "Frigate", "men0": 205, "ship": True},
              20001: {"id": 20001, "alliance": 2, "type": "Corvette", "men0": 80, "ship": True}}
    state = {"t": 130, "phase": "conflict",
             "units": [{"id": 10001, "x": -507, "y": -198, "men": 203, "hull": 0.01},
                       {"id": 20001, "x": -400, "y": 650, "men": 80, "hull": 0}]}
    buildings = {4: {"id": 4, "name": "coastal_batteries_medium", "owner": 2, "x": -87, "y": 555, "hp": 1,
                     "mil": True, "cap": 18},
                 7: {"id": 7, "name": "coastal_batteries_medium_mp", "owner": 1, "x": -500, "y": -900, "hp": 1,
                     "mil": True, "cap": 18},
                 9: {"id": 9, "name": "village_house_01", "owner": 0, "x": 0, "y": 0, "mil": False}}
    text, _ = report.build(static, state, 1, [], None, None, buildings, unit_stats={**bs})
    assert "COASTAL BATTERIES" in text, text
    assert "b4    at (  -87,  555) ENEMY: 6 guns, range 1000m" in text, text
    assert "can hit your 10001 (862m)" in text, text
    assert "IN RANGE OF ENEMY BATTERY b4 862m" in text, text
    assert "b7" in text and "yours" in text and "village" not in text, text
    assert "FORTIFICATIONS" not in text, text   # at sea: no siege section


def test_siege_assault_and_tempo():
    from s2ai import report
    from s2ai.server import goes_forward
    static = {1: {"id": 1, "alliance": 1, "type": "Boshin_Inf_Line_Infantry", "men0": 160, "range": 125, "ammo0": 30},
              2: {"id": 2, "alliance": 1, "type": "Boshin_Cav_Sword_Sabre_Cavalry", "men0": 60, "cav": True},
              3: {"id": 3, "alliance": 1, "type": "Boshin_Inf_Spear_Levy", "men0": 160},
              9: {"id": 9, "alliance": 2, "type": "Boshin_Inf_Line_Red_Bear_Infantry", "men0": 160, "range": 125,
                  "ammo0": 30}}
    state = {"t": 100, "phase": "conflict", "units": [{"id": 1, "x": 0, "y": 400, "men": 160},
                                                       {"id": 2, "x": 30, "y": 420, "men": 60},
                                                       {"id": 3, "x": -30, "y": 400, "men": 160},
                                                       {"id": 9, "x": 0, "y": 150, "men": 160}]}
    walls = {i: {"id": i, "name": f"castle_wall_{i}", "owner": 2, "x": 20 * i - 200, "y": 140, "hp": 1, "mil": True,
                 "cap": 40} for i in range(1, 25)}
    walls[40] = {"id": 40, "name": "castle_gate_02", "owner": 2, "x": 26, "y": 140, "hp": 0, "mil": True, "cap": 68}
    walls[38] = {"id": 38, "name": "castle_gate_01", "owner": 2, "x": 66, "y": 0, "hp": 1, "mil": True, "cap": 68}
    text, units = report.build(static, state, 1, [], None, None, walls, idle_s=120)
    assert "SIEGE - YOU ATTACK" in text and "FORTIFICATIONS" not in text, text
    assert "1 gates / wall pieces are unusable" in text and "no unit gets through" in text, text
    # climb points are spread out (walls here are 20 m apart in a row): 5 points, 60 m+ apart
    pts = [ln for ln in text.splitlines() if " wall  at" in ln]
    assert len(pts) == 5, text
    xs = sorted(int(ln.split("at (")[1].split(",")[0]) for ln in pts)
    assert all(b - a >= 60 for a, b in zip(xs, xs[1:])), xs
    assert "Defenders' missiles reach up to 125 m" in text, text
    # a hill castle: an inner ring 8 m higher is a second level with its own climb points
    walls2 = dict(walls)
    walls2.update({i: {"id": i, "name": f"castle_wall_{i}", "owner": 2, "x": 20 * (i - 100), "y": 60, "z": 8, "hp": 1,
                       "mil": True, "cap": 40} for i in range(100, 106)})
    t2, _ = report.build(static, state, 1, [], None, None, walls2)
    assert "2 levels" in t2 and "top level: climb points" in t2 and "outer level: climb points" in t2, t2
    assert "Your army by role: 1 missile infantry, 1 shock cavalry, 1 spears" in text, text
    assert "TEMPO: no assault" in text and "task assault" in text, text
    for b in walls.values():   # the same castle defended: full list, no tempo nagging
        b["owner"] = 1
    text, _ = report.build(static, state, 1, [], None, None, walls, idle_s=120)
    assert "FORTIFICATIONS" in text and "TEMPO" not in text, text
    assert "TEMPO" not in report.build(static, state, 1, [], None, None, None, idle_s=30)[0]
    # what counts as going forward: a third of the army attacking or advancing 60 m+ toward the enemy
    hold = {"groups": [{"units": [1, 2, 3], "task": "hold", "position": None}]}
    assert not goes_forward(hold, units, 1)
    assert goes_forward({"groups": [{"units": [2], "task": "attack", "target": 9},
                                    {"units": [1, 3], "task": "hold"}]}, units, 1)
    assert goes_forward({"groups": [{"units": [1, 3], "task": "move", "position": [0, 300]}]}, units, 1)
    assert not goes_forward({"groups": [{"units": [1, 3], "task": "move", "position": [0, 430]}]}, units, 1)


def test_assault():
    from s2ai.server import goes_forward
    # a hill castle around (0, 0): outer ring (alt 0) radius 120, inner ring (alt 8) radius 50
    import math as m
    blds = {}
    for i in range(36):
        a = m.radians(i * 10)
        blds[i + 1] = {"id": i + 1, "name": f"castle_wall_{i}", "owner": 1, "x": 120 * m.sin(a), "y": 120 * m.cos(a),
                       "z": 0, "hp": 1}
    for i in range(12):
        a = m.radians(i * 30)
        blds[50 + i] = {"id": 50 + i, "name": f"castle_wall_in_{i}", "owner": 1, "x": 50 * m.sin(a),
                        "y": 50 * m.cos(a), "z": 8, "hp": 1}
    inf = [unit(10 + i, 2, -60 + 30 * i, 220, "inf", 160, "Inf_Spear_Yari_Ashigaru") for i in range(4)]
    bow = unit(20, 2, 0, 260, "inf", 120, "Inf_Missile_Bow_Ashigaru", True)
    cav = unit(21, 2, 50, 280)
    foe = unit(30, 1, 0, 60, "inf", 100, "Inf_Missile_Bow_Ashigaru", True)
    us = inf + [bow, cav, foe]
    # assault (our own): each infantry unit climbs its own spread-out section, ring by ring, then takes the top
    ex = Executor(2, TIMINGS, STATS)
    ex.set_buildings(blds)
    ex.set_plan(plan_of(group([10, 11, 12, 13, 20, 21], task="assault")), us, 0)
    o = {x["unit"]: x for x in ex.tick(us, 0)[1]}
    climbs = [o[i]["building"] for i in (10, 11, 12, 13)]
    assert all(o[i]["cmd"] == "climb" for i in (10, 11, 12, 13)), o
    assert len(set(climbs)) == 4 and all(b <= 36 for b in climbs), climbs  # four different outer sections
    pts = [(blds[b]["x"], blds[b]["y"]) for b in climbs]
    assert all(m.dist(p, q) >= 40 for p in pts for q in pts if p != q), pts  # spread out
    assert o[20]["cmd"] == "attack" and o[20]["target"] == 30, o            # bows shoot the defenders
    assert 21 not in o, o                                                   # cavalry waits
    saved = [(u.x, u.y, u.z) for u in inf[:2]]
    inf[0].x, inf[0].y, inf[0].z = -40, 80, 2   # over the outer ring: climbs the inner one
    inf[1].x, inf[1].y, inf[1].z = 10, 20, 9    # past both: takes the top
    o = {x["unit"]: x for x in ex.tick(us, 1)[1]}
    assert o[10]["cmd"] == "halt" and "wave" in ex.unit_note(10), o   # below the last ring: waits for the wave
    assert o[11]["cmd"] == "attack" and o[11]["target"] == 30, o   # at the top: fights the defender there
    blds[3]["hp"] = 0                           # damaged pieces are no way in (siege 201310)
    o = {x["unit"]: x for x in ex.tick(us, 2)[1]}
    assert 21 not in o and o.get(12, {}).get("cmd") != "occupy", o
    o = {x["unit"]: x for x in ex.tick(us, 48)[1]}
    assert o[10]["cmd"] == "climb" and o[10]["building"] >= 50, o   # waited WAVE_WAIT_MAX_S: goes up anyway
    # cavalry that can dismount (the player's button) is told to, once (bridge probe); other cavalry just waits
    ex3 = Executor(2, TIMINGS, {**STATS, cav.type: {**STATS.get(cav.type, {}), "traits": ["can dismount"]}})
    ex3.set_buildings(blds)
    ex3.set_plan(plan_of(group([21], task="assault")), us, 0)
    assert ex3.tick(us, 0)[1] == [{"cmd": "dismount", "unit": 21}]
    assert ex3.tick(us, 30)[1] == []
    # cavalry sent at a defender up on a wall (siege 103844): dismount once, then a target on the ground or wait
    up = unit(31, 1, blds[1]["x"], blds[1]["y"], "inf", 100, "Inf_Missile_Bow_Ashigaru", True)
    up.z = 6
    ground = unit(32, 1, 0, 160, "inf", 100, "Inf_Spear_Yari_Ashigaru")
    field = [cav, up, ground]
    ex4 = Executor(2, TIMINGS, {**STATS, cav.type: {**STATS.get(cav.type, {}), "traits": ["can dismount"]}})
    ex4.set_buildings(blds)
    ex4.set_plan(plan_of(group([21], target=31)), field, 0)
    assert ex4.tick(field, 0)[1] == [{"cmd": "dismount", "unit": 21}]
    o = ex4.tick(field, 1)[1]
    assert o and o[0]["cmd"] == "attack" and o[0]["target"] == 32, o       # the one on the ground
    raw = plan_of(group([21], task="attack_building"))
    raw["groups"][0]["building"] = 1
    ex4.set_plan(raw, field, 2)
    assert ex4.tick(field, 2)[1] == []                                       # no gate battering on horseback
    # climb points: a unit that does not get up a piece after CLIMB_MAX_SENDS tries another one
    ex5 = Executor(2, TIMINGS, STATS)
    ex5.set_buildings(blds)
    ex5.set_plan(plan_of(group([10], task="assault")), us, 0)
    first = ex5.tick(us, 0)[1][0]["building"]
    sent = [first]
    for k in range(1, 8):
        o = ex5.tick(us, 25 * k)[1]
        sent += [x["building"] for x in o if x["cmd"] == "climb"]
    assert sent.count(first) == 4 and len(set(sent)) >= 2, sent
    blds[3]["hp"] = 1
    for u, (x, y, z) in zip(inf[:2], saved):
        u.x, u.y, u.z = x, y, z
    # ai_assault: the group goes to the game's AI - not under our control, one ai_group order to capture the castle
    ex = Executor(2, TIMINGS, STATS)
    ex.set_buildings(blds)
    raw = plan_of(group([10, 11, 12, 13], task="ai_assault"), group([20], target=30), group([21], task="hold"))
    raw["groups"][0]["name"] = "stormers"
    ex.set_plan(raw, us, 0)
    take, orders = ex.tick(us, 0)
    assert not {10, 11, 12, 13} & set(take) and {20, 21} <= set(take), take
    grp = [o for o in orders if o["cmd"] == "ai_group"]
    assert len(grp) == 1 and grp[0]["group"] == "stormers" and grp[0]["units"] == [10, 11, 12, 13], orders
    assert grp[0]["objective"] == "capture" and abs(grp[0]["x"]) < 1 and abs(grp[0]["y"]) < 1, grp  # the top
    assert not any(o.get("unit") in (10, 11, 12, 13) for o in orders), orders  # no unit orders for them
    assert not [o for o in ex.tick(us, 5)[1] if o["cmd"] == "ai_group"]       # unchanged: not again yet...
    assert [o for o in ex.tick(us, 40)[1] if o["cmd"] == "ai_group"]          # ...but repeated after a while
    inf[3].men = 0                                                              # the group changes: sent at once
    g2 = [o for o in ex.tick(us, 41)[1] if o["cmd"] == "ai_group"]
    assert g2 and g2[0]["units"] == [10, 11, 12], g2
    # abilities for units the game's AI runs are not sent (no controller: siege 110635 had 5 refused)
    ex6 = Executor(2, TIMINGS, STATS)
    ex6.set_buildings(blds)
    probs = ex6.set_plan(plan_of(group([10], task="ai_assault"), abilities=[{"unit": 10, "ability": "rally"}]),
                         us, 0)
    assert probs and "game-AI group" in probs[0], probs
    assert not [o for o in ex6.tick(us, 0)[1] if o["cmd"] == "ability"]
    # a field battle (no castle): the game's AI attacks the nearest enemy with the group
    ex2 = Executor(2, TIMINGS, STATS)
    ex2.set_plan(raw, us, 0)
    g3 = [o for o in ex2.tick(us, 0)[1] if o["cmd"] == "ai_group"]
    assert g3[0]["objective"] == "attack" and g3[0]["target"] == 30, g3
    # a unit up on the wall it climbed is not sent up again (siege 201310: 12 -> 5 -> 12 m for 250 s)
    ex = Executor(2, TIMINGS, STATS)
    ex.set_buildings(blds)
    w = blds[1]
    climber = unit(40, 2, w["x"], w["y"] + 30, "inf", 160, "Inf_Spear_Yari_Ashigaru")
    raw = plan_of(group([40], task="climb"))
    raw["groups"][0]["building"] = 1
    ex.set_plan(raw, [climber, foe], 0)
    assert ex.tick([climber, foe], 0)[1][0]["cmd"] == "climb"
    assert ex.tick([climber, foe], 10)[1] == []          # not yet
    # standing still below its wall for 20 s+: the game dropped the order (siege 102539) -> sent again
    o = ex.tick([climber, foe], 30)[1]
    assert o and o[0]["cmd"] == "climb", o
    climber.y, climber.z = w["y"] + 2, 7                  # up on the wall it was sent to: never again
    assert ex.tick([climber, foe], 60)[1] == [] and ex.tick([climber, foe], 120)[1] == []
    # TEMPO: attacking a castle, marching does not count, assault does
    out = [unit(10 + i, 2, -60 + 30 * i, 220, "inf", 160, "Inf_Spear_Yari_Ashigaru") for i in range(4)] + [foe]
    march = {"groups": [{"units": [10, 11, 12, 13], "task": "move", "position": [0, 130]}]}
    assert goes_forward(march, out, 2) and not goes_forward(march, out, 2, siege_attack=True)
    assert goes_forward({"groups": [{"units": [10, 11, 12, 13], "task": "assault"}]}, out, 2, siege_attack=True)


def test_assault_wave_and_gun_reach():
    import math as m
    # two rings: outer radius 120 (alt 0), inner radius 50 (alt 8)
    blds = {i + 1: {"id": i + 1, "name": f"castle_wall_{i}", "owner": 1, "x": 120 * m.sin(m.radians(i * 10)),
                    "y": 120 * m.cos(m.radians(i * 10)), "z": 0, "hp": 1} for i in range(36)}
    blds.update({50 + i: {"id": 50 + i, "name": f"castle_wall_in_{i}", "owner": 1, "x": 50 * m.sin(m.radians(i * 30)),
                          "y": 50 * m.cos(m.radians(i * 30)), "z": 8, "hp": 1} for i in range(12)})
    # siege 184847: climbers went up the last ring one at a time; now they gather and go together
    inf = [unit(10 + i, 2, 80 * m.sin(m.radians(i * 20)), 80 * m.cos(m.radians(i * 20)), "inf", 160,
                "Inf_Spear_Yari_Ashigaru") for i in range(5)]
    foe = unit(30, 1, 0, 0, "inf", 100, "Inf_Missile_Bow_Ashigaru", True)
    far = unit(14, 2, 0, -300, "inf", 160, "Inf_Spear_Yari_Ashigaru")   # still outside
    us = inf[:4] + [far, foe]
    ex = Executor(2, TIMINGS, STATS)
    ex.set_buildings(blds)
    ex.set_plan(plan_of(group([10, 11, 12, 14], task="assault")), us, 0)
    o = {x["unit"]: x for x in ex.tick(us, 0)[1]}
    assert all(o[i]["cmd"] == "halt" for i in (10, 11, 12)) and o[14]["cmd"] == "climb", o  # 3 of 4: wait
    ex.tick(us, 1)
    assert "3/4" in ex.unit_note(10), ex.unit_note(10)
    us = inf[:4] + [foe]                           # 13, also over the outer ring, joins the group
    ex.set_plan(plan_of(group([10, 11, 12, 13], task="assault")), us, 5)
    o = {x["unit"]: x for x in ex.tick(us, 5)[1]}
    o = o | {x["unit"]: x for x in ex.tick(us, 6)[1]}
    assert all(o[i]["cmd"] == "climb" and o[i]["building"] >= 50 for i in (10, 11, 12, 13)), o  # together
    # a waiting climber fights an enemy that comes up to it instead of standing still
    ex = Executor(2, TIMINGS, STATS)
    ex.set_buildings(blds)
    near = unit(31, 1, inf[0].x + 20, inf[0].y, "inf", 100, "Inf_Spear_Yari_Ashigaru")
    ex.set_plan(plan_of(group([10, 14], task="assault")), [inf[0], far, near], 0)
    o = {x["unit"]: x for x in ex.tick([inf[0], far, near], 0)[1]}
    assert o[10]["cmd"] == "attack" and o[10]["target"] == 31, o
    # siege 20261121-083253: a unit up on the outer wall is not halted (that sent it back down outside), and one
    # that is back outside below the wall climbs the outer ring again, not the inner one
    ex = Executor(2, TIMINGS, STATS)
    ex.set_buildings(blds)
    wall = unit(15, 2, 0, -300, "inf", 160, "Inf_Spear_Yari_Ashigaru")
    ex.set_plan(plan_of(group([15, 14], task="assault")), [wall, far, foe], 0)
    o = {x["unit"]: x for x in ex.tick([wall, far, foe], 0)[1]}
    piece = blds[o[15]["building"]]
    assert o[15]["cmd"] == "climb" and piece["z"] == 0, o
    wall.x, wall.y, wall.z = piece["x"], piece["y"], 6.0          # up on its piece
    o = {x["unit"]: x for x in ex.tick([wall, far, foe], 2)[1]}
    assert 15 not in o and "waiting" in ex.unit_note(15), o
    wall.x, wall.y, wall.z = piece["x"] * 1.15, piece["y"] * 1.15, -3.0   # back down outside
    o = {x["unit"]: x for x in ex.tick([wall, far, foe], 25)[1]}  # the climb is repeated after CLIMB_RETRY_S
    assert o[15]["cmd"] == "climb" and blds[o[15]["building"]]["z"] == 0, o
    # guns out of range of their target move into range first, then fire (siege 184847: 20 min, one shot)
    gun = unit(40, 2, 0, -500, "art", 40, "Boshin_Art_Armstrong_Guns")
    gun.range = 400.0
    tgt = unit(32, 1, 0, -20, "inf", 100, "Inf_Spear_Yari_Ashigaru")
    ex = Executor(2, TIMINGS, STATS)
    ex.set_plan(plan_of(group([40], target=32)), [gun, tgt], 0)
    o = ex.tick([gun, tgt], 0)[1]
    assert o and o[0]["cmd"] == "move" and abs(o[0]["y"] - (-20 - 370)) < 1 and abs(o[0]["x"]) < 1, o
    assert "into range" in ex.unit_note(40)
    gun.y = -380
    o = ex.tick([gun, tgt], 30)[1]
    assert o and o[0]["cmd"] == "attack" and o[0]["target"] == 32, o


def test_dismounted_cavalry_climbs():
    from s2ai import report
    # siege 20261114-104622: perform_special_ability("dismount") worked, but the units stayed "cavalry" for us
    static = {21: {"id": 21, "alliance": 2, "type": "Cav_Sword_Katana_Cavalry_Takeda", "men0": 80, "cav": True}}
    mounted = {"t": 0, "units": [{"id": 21, "x": 0, "y": 300, "men": 80, "cav": True}]}
    on_foot = {"t": 1, "units": [{"id": 21, "x": 0, "y": 300, "men": 80, "cav": False}]}
    old = {"t": 1, "units": [{"id": 21, "x": 0, "y": 300, "men": 80}]}     # recordings without the live flag
    assert report.merge(static, mounted)[0].kind == "cav"
    assert report.merge(static, on_foot)[0].kind == "inf"
    assert report.merge(static, old)[0].kind == "cav"
    blds = {i + 1: {"id": i + 1, "name": f"castle_wall_{i}", "owner": 1, "x": -100 + 20 * i, "y": 100, "z": 0,
                    "hp": 1} for i in range(11)}
    foe = unit(30, 1, 0, 60, "inf", 100, "Inf_Missile_Bow_Ashigaru", True)
    ex = Executor(2, TIMINGS, STATS)
    ex.set_buildings(blds)
    us = report.merge(static, on_foot) + [foe]
    ex.set_plan(plan_of(group([21], task="assault")), us, 1)
    o = ex.tick(us, 1)[1]
    assert o and o[0]["cmd"] == "climb", o


def test_reinforcements_off_the_map():
    from s2ai import report
    # battle 20261121-080322: the arriving army waits on one point behind the player, then marches in
    static = {i: {"id": i, "alliance": 2, "type": "Inf_Spear_Yari_Ashigaru", "men0": 200} for i in (20002, 20003, 20004)}
    static[20001] = {"id": 20001, "alliance": 2, "type": "Gen_Hatamoto", "men0": 60}
    static[10001] = {"id": 10001, "alliance": 1, "type": "Inf_Spear_Yari_Ashigaru", "men0": 200}
    waiting = {"t": 5, "phase": "conflict", "units": [
        {"id": 20001, "x": 0, "y": 271, "men": 60}, {"id": 10001, "x": 0, "y": -275, "men": 200},
        {"id": 20002, "x": -215.8, "y": -640.6, "men": 200}, {"id": 20003, "x": -215.9, "y": -644.4, "men": 200},
        {"id": 20004, "x": -215.6, "y": -643.3, "men": 200}]}
    assert report.reserve_ids(waiting, static) == {20002, 20003, 20004}
    assert [u.id for u in report.merge(static, waiting)] == [20001, 10001]
    text, _ = report.build(static, waiting, 2, [], None, 0)
    assert "REINFORCEMENTS: 3 of your units" in text, text
    arrived = {"t": 40, "phase": "conflict", "units": waiting["units"][:2] + [
        {"id": 20002, "x": 620, "y": 150, "men": 200}, {"id": 20003, "x": 620, "y": 200, "men": 200},
        {"id": 20004, "x": 620, "y": 250, "men": 200}]}
    assert report.reserve_ids(arrived, static) == set() and len(report.merge(static, arrived)) == 5
    # units that bunch up in melee later are not waiting off the map
    melee = {"t": 300, "phase": "conflict", "units": [dict(u, x=100 + k % 2, y=100) for k, u in enumerate(arrived["units"])]}
    assert report.reserve_ids(melee, static) == set()


def test_assault_top_and_dismount_ability():
    import math as m
    from s2ai.gamedata import game_data
    # over every ring: fight the defenders nearby instead of standing to occupy (siege 105902: 140 s idle)
    blds = {i + 1: {"id": i + 1, "name": f"castle_wall_{i}", "owner": 1, "x": 120 * m.sin(m.radians(i * 10)),
                    "y": 120 * m.cos(m.radians(i * 10)), "z": 0, "hp": 1} for i in range(36)}
    top = unit(10, 2, 0, 20, "inf", 160, "Inf_Spear_Yari_Ashigaru")
    foe = unit(30, 1, 40, 0, "inf", 100, "Inf_Missile_Bow_Ashigaru", True)
    ex = Executor(2, TIMINGS, STATS)
    ex.set_buildings(blds)
    ex.set_plan(plan_of(group([10], task="assault")), [top, foe], 0)
    o = ex.tick([top, foe], 0)[1]
    assert o and o[0]["cmd"] == "attack" and o[0]["target"] == 30, o
    foe.x = 400                                   # nobody near: occupy the top
    ex.set_plan(plan_of(group([10], task="assault")), [top, foe], 1)
    assert ex.tick([top, foe], 1)[1][0]["cmd"] == "occupy"
    # dismount is an ability the general can order, once (game data: can_dismount units)
    gd = game_data()
    assert "dismount" in gd["units"].get("Cav_Sword_Katana_Cavalry_Takeda", []), gd["units"].get(
        "Cav_Sword_Katana_Cavalry_Takeda")
    assert gd["timings"]["dismount"]["uses"] == 1


def test_missile_line_width():
    from s2ai.executor import line_width
    gun = unit(1, 2, 0, 0, "inf", 120, "Inf_Missile_Matchlock_Samurai", True)
    gun.w = 20.0                        # siege 20261113-193825: 6 deep
    assert line_width(gun) == 60.0      # two ranks
    gun.men, gun.w = 200, 50.0
    assert line_width(gun) == 80.0      # capped
    spear = unit(2, 2, 0, 0, "inf", 160, "Inf_Spear_Yari_Samurai")
    spear.w = 30.0
    assert line_width(spear) == 30.0    # melee keeps its formation
    ex = Executor(2, TIMINGS, STATS)
    ex.set_plan(plan_of(group([1], task="hold")), [gun], 0)
    o = ex.tick([gun], 0)[1]
    assert o and o[0]["cmd"] == "move" and o[0]["width"] == 80.0, o  # standing in place, but too deep: re-form


def test_sieges_to_game_ai():
    import tempfile
    from pathlib import Path
    from types import SimpleNamespace
    from s2ai.server import GeneralCommander
    board = SimpleNamespace(note=lambda *_: None, update=lambda **_: None)
    link = SimpleNamespace(runtime=Path(tempfile.mkdtemp()), say=None)
    static = {1: {"id": 1, "alliance": 2, "type": "Inf_Spear_Yari_Ashigaru", "men0": 100},
              9: {"id": 9, "alliance": 1, "type": "Inf_Spear_Yari_Ashigaru", "men0": 100}}
    state = {"t": 200.0, "phase": "conflict", "units": [{"id": 1, "x": 0, "y": 300, "men": 100},
                                                         {"id": 9, "x": 0, "y": 0, "men": 100}]}
    castle = {1: {"id": 1, "name": "castle_02_wall_10_01", "mil": True, "x": 0, "y": 50, "owner": 1}}
    siege = SimpleNamespace(static=static, state=state, phase="conflict", buildings=castle, events=[])
    gc = GeneralCommander(2, None, "t", board, link, sieges="game")
    assert gc.decide(siege) == ([], []) and gc.siege == "attack"          # --sieges game: the game's AI keeps all
    assert gc.extra_summary()["siege_by"] == "game"
    early = {**state, "t": 5.0, "phase": "deployment"}   # before planning starts
    field = SimpleNamespace(static=static, state=early, phase="deployment", buildings={}, events=[])
    gc = GeneralCommander(2, None, "t", board, link)
    assert gc.decide(field) is None and gc.siege == ""                    # a field battle: business as usual
    gc = GeneralCommander(2, None, "t", board, link)
    siege.phase, siege.state = "deployment", early
    assert gc.decide(siege) is None and gc.siege == "attack"              # default: the general plans


def test_ai_alliance():
    from s2ai.server import guess_ai_alliance
    arm = lambda *a: {"armies": [{"alliance": al, "army": n, "handicap": h} for al, n, h in a]}
    assert guess_ai_alliance(arm((1, 1, 2), (2, 1, -2))) == 1
    assert guess_ai_alliance(arm((1, 1, -2), (2, 1, 2))) == 2
    # Sekigahara: the player and two allied AI armies against two AI armies
    assert guess_ai_alliance(arm((1, 1, -2), (1, 2, 2), (1, 3, 2), (2, 1, 2), (2, 2, 2))) == 2
    # campaign 20261113-185839: the player's AI ally (+2) made a tie, and the general took the player's army
    assert guess_ai_alliance(arm((1, 1, 2), (2, 1, -2), (2, 2, 2))) == 1
    assert guess_ai_alliance(arm((1, 1, 0), (2, 1, 0))) == 2   # nothing to go by


def test_gameai_opponent():
    from types import SimpleNamespace
    from s2ai.server import GameAIOpponent, NoCommander
    static = {i: {"id": i, "alliance": a, "type": "Inf_Spear_Yari_Ashigaru", "men0": 100}
              for i, a in ((10001, 1), (10002, 1), (20001, 2), (20002, 2))}
    pos = {10001: (0, 0), 10002: (40, 0), 20001: (500, 300), 20002: (60, 200)}
    state = {"t": 30.0, "tick": 60, "units": [{"id": i, "x": x, "y": y, "men": 100} for i, (x, y) in pos.items()]}
    battle = SimpleNamespace(static=static, state=state, phase="conflict", buildings=None)
    opp = GameAIOpponent(2)   # we command alliance 2: the game's AI gets alliance 1
    assert opp.decide(battle) == [{"cmd": "ai_attack", "alliance": 1, "target": 20002}]
    assert opp.decide(battle) == []                  # not again before RETARGET_S
    battle.phase, state["t"] = "deployment", 2.0
    assert GameAIOpponent(2).decide(battle) == []    # nothing while deploying
    # a siege: one order for the whole battle; the human attacks -> take the castle, defends -> hold it
    battle.phase, state["t"] = "conflict", 30.0
    battle.buildings = {1: {"name": "castle_02_gate_02", "mil": True, "x": 60, "y": 200, "owner": 2},
                        2: {"name": "castle_02_wall_10_01", "mil": True, "x": 100, "y": 200, "owner": 2},
                        3: {"name": "village_house_01", "mil": False, "x": 0, "y": 0, "owner": 0}}
    opp = GameAIOpponent(2)
    o = opp.decide(battle)
    assert len(o) == 1 and o[0]["cmd"] == "ai_capture" and o[0]["alliance"] == 1 and o[0]["x"] == 80, o
    state["t"] = 50.0
    assert opp.decide(battle) == []
    for b in battle.buildings.values():
        b["owner"] = 1 if b["owner"] else 0
    o = GameAIOpponent(2).decide(battle)
    assert o[0]["cmd"] == "ai_defend" and o[0]["radius"] == 40, o
    nc = NoCommander(2)
    assert nc.decide(battle) == ([], []) and nc.decide(battle) is None  # releases everything once


def test_game_ai_attack_and_defend():
    # the general can hand any group to the game's AI: ai_attack (its target first) and ai_defend (a point)
    inf = [unit(10 + i, 2, -60 + 30 * i, -200, "inf", 160, "Inf_Spear_Yari_Ashigaru") for i in range(3)]
    cav = unit(20, 2, 200, -200)
    foes = [unit(30, 1, 0, 100, "inf", 100, "Inf_Missile_Bow_Ashigaru", True), unit(31, 1, -300, 300)]
    us = inf + [cav] + foes
    raw = plan_of(group([10, 11], task="ai_attack", target=31), group([12], task="ai_defend"),
                  group([20], target=30))
    raw["groups"][0]["name"], raw["groups"][1]["name"] = "brawl", "guard"
    raw["groups"][1]["position"] = [50, -250]
    plan, probs = validate(raw, {10, 11, 12, 20}, {30, 31}, set(), {})
    assert not probs and plan["groups"][0]["target"] == 31 and plan["groups"][1]["position"] == [50, -250], probs
    ex = Executor(2, TIMINGS, STATS)
    ex.set_plan(plan, us, 0)
    take, orders = ex.tick(us, 0)
    assert set(take) == {20}, take                         # only the cavalry stays under our orders
    grp = {o["group"]: o for o in orders if o["cmd"] == "ai_group"}
    assert grp["brawl"]["objective"] == "attack" and grp["brawl"]["target"] == 31, grp
    assert grp["guard"]["objective"] == "defend" and (grp["guard"]["x"], grp["guard"]["y"]) == (50, -250), grp
    assert not any(o.get("unit") in (10, 11, 12) for o in orders), orders
    # a dead ai_attack target: validate drops it, the game's AI starts with the nearest enemy
    plan2, probs = validate(raw, {10, 11, 12, 20}, {30}, set(), {})
    assert probs and plan2["groups"][0]["target"] is None, probs
    ex.set_plan(plan2, us, 10)
    grp = {o["group"]: o for o in ex.tick(us, 10)[1] if o["cmd"] == "ai_group"}
    assert grp["brawl"]["target"] == 30, grp
    # ai_defend without a position: where the group stands, and that point stays while it fights
    raw["groups"][1]["position"] = None
    plan3, _ = validate(raw, {10, 11, 12, 20}, {30, 31}, set(), {})
    ex3 = Executor(2, TIMINGS, STATS)
    ex3.set_plan(plan3, us, 0)
    g = [o for o in ex3.tick(us, 0)[1] if o.get("group") == "guard"][0]
    assert (g["x"], g["y"]) == (0, -200), g
    inf[2].x, inf[2].y = 40, -150
    ex3.set_plan(plan3, us, 8)
    g = [o for o in ex3.tick(us, 40)[1] if o.get("group") == "guard"][0]
    assert (g["x"], g["y"]) == (0, -200), g
    # no enemies left on the field: a defend group still gets its point
    ex4 = Executor(2, TIMINGS, STATS)
    ex4.set_plan(plan3, inf + [cav], 0)
    assert [o for o in ex4.tick(inf + [cav], 0)[1] if o.get("group") == "guard"]


def test_square_and_lonely_general():
    import math as m
    from s2ai import report
    # battle 20261123-152116: six spear units and the general against six heavy cavalry units
    spears = [unit(20002 + i, 2, -100 + 40 * i, -300, "inf", 200, "Inf_Spear_Yari_Ashigaru") for i in range(6)]
    for s in spears:
        s.w = 47.5
    gen = unit(20001, 2, 0, -340)
    gen.general = True
    cav = [unit(10002 + i, 1, -50 + 30 * i, 300) for i in range(4)]
    us = spears + [gen] + cav
    raw = plan_of(group([u.id for u in spears] + [20001], task="hold", engage=40))
    raw["groups"][0]["position"], raw["groups"][0]["formation"] = [0, -300], "square"
    plan, probs = validate(raw, {u.id for u in spears} | {20001}, {u.id for u in cav}, set(), {})
    assert not probs and plan["groups"][0]["formation"] == "square", probs
    ex = Executor(2, TIMINGS, STATS)
    ex.set_plan(plan, us, 0)
    orders = {o["unit"]: o for o in ex.tick(us, 0)[1] if o["cmd"] == "move"}
    ring = [orders[u.id] for u in spears]
    rs = [m.hypot(o["x"], o["y"] + 300) for o in ring]
    assert max(rs) - min(rs) < 1 and 40 < rs[0] < 60, rs                    # all on one ring around the point
    for o in ring:                                                           # each faces outwards
        out = m.degrees(m.atan2(o["x"], o["y"] + 300)) % 360
        assert abs((o["facing"] - out + 180) % 360 - 180) < 1, (o, out)
    assert len({round(o["facing"]) for o in ring}) == 6 and all(o["width"] > 45 for o in ring), ring
    assert m.hypot(orders[20001]["x"], orders[20001]["y"] + 300) < 5, orders[20001]   # the general inside
    # a horseman 30 m off a side: no unit leaves the ring for it (the reflex reaches only SQUARE_ENGAGE_M)
    for u, o in zip(spears, ring):
        u.x, u.y, u.h = o["x"], o["y"], o["facing"]
    cav[0].x, cav[0].y = ring[0]["x"] + 30 * m.sin(m.radians(ring[0]["facing"])),         ring[0]["y"] + 30 * m.cos(m.radians(ring[0]["facing"]))
    assert not [o for o in ex.tick(us, 5)[1] if o["cmd"] == "attack"]
    # a square needs 3+ infantry units; with fewer the group forms a line; the plan text says "in a square"
    raw2 = plan_of(group([20002, 20003, 20001], task="hold"))
    raw2["groups"][0]["formation"] = "square"
    p2, _ = validate(raw2, {20002, 20003, 20001}, set(), set(), {})
    ex2 = Executor(2, TIMINGS, STATS)
    ex2.set_plan(p2, us, 0)
    assert not ex2.slot_width
    # the general alone with enemies about: a DANGER line in the report
    gen.x, gen.y = 0, -420
    lines = report.general_alone_section(spears + [gen], cav)
    assert lines and "DANGER" in lines[1] and "20001" in lines[1], lines
    gen.y = -330
    assert not report.general_alone_section(spears + [gen], cav)
    # inside a square (sides 60 m off, battle 153457): no warning; behind a line 60 m off: a warning
    for i, s in enumerate(spears):
        s.x, s.y = 60 * m.sin(m.radians(60 * i)), -300 + 60 * m.cos(m.radians(60 * i))
    gen.x, gen.y = 0, -300
    assert not report.general_alone_section(spears + [gen], cav)
    for i, s in enumerate(spears):
        s.x, s.y = -100 + 40 * i, -240
    assert report.general_alone_section(spears + [gen], cav)


def test_replay_marks():
    from s2ai.viewer import marks
    units = {20001: {"ai": True, "gen": True}, 20002: {"ai": True}, 10001: {"ai": False}}

    def fr(t, gen_men, rout2=0, gen=True):
        u = [[20002, 0, 0, 0, 30, 100, rout2, 0], [10001, 50, 0, 0, 30, 80, 0, 0]]
        return {"t": t, "u": u + ([[20001, 5, 5, 0, 20, gen_men, 0, 0]] if gen else [])}
    frames = [fr(0, 40), fr(5, 38), fr(10, 15, rout2=1), fr(11, 15, rout2=1), fr(20, 15), fr(25, 0, gen=False)]
    plans = [{"t": 3, "plan": {"intent": "x", "groups": [{"name": "a", "task": "ai_defend", "units": [20002]},
                                                       {"name": "sq", "task": "hold", "formation": "square"}]},
              "problems": ["bad target"], "report": "line\nDANGER: your general 20001 stands alone\n"}]
    got = [(m["t"], m["kind"]) for m in marks(frames, units, plans)]
    for want in [(3, "plan"), (3, "delegate"), (3, "square"), (3, "problem"), (3, "danger"),
                 (10, "general"), (10, "rout_ai"), (25, "general")]:
        assert want in got, (want, got)
    assert sum(k == "rout_ai" for _, k in got) == 1  # the same rout is marked once


def test_notes_and_fresh_plan():
    from s2ai import report
    static = {1: {"id": 1, "alliance": 1, "type": "Inf_Spear_Yari_Ashigaru", "men0": 160},
              9: {"id": 9, "alliance": 2, "type": "Inf_Spear_Yari_Ashigaru", "men0": 160}}
    state = {"t": 100, "phase": "conflict", "units": [{"id": 1, "x": 0, "y": 0, "men": 160},
                                                       {"id": 9, "x": 0, "y": 300, "men": 160}]}
    raw = {"intent": "hold", "reasoning": "r", "groups": [{"name": "a", "units": [1], "task": "hold"}],
           "abilities": [], "next_plan_in_s": 8, "note": "x" * 500}
    plan, _ = validate(raw, {1}, {9})
    assert len(plan["note"]) == 200
    notes = [(float(t), f"note {t}") for t in range(7)]
    text, _ = report.build(static, state, 1, [], plan, 3.0, notes=notes)
    assert "YOUR NOTES" in text and "note 6" in text and "note 1" not in text, text  # the last 5 only
    assert "may not have started moving" in text
    text, _ = report.build(static, state, 1, [], plan, 20.0)
    assert "may not have started moving" not in text and "YOUR NOTES" not in text


def test_game_ai_attack_not_resent_every_tick():
    # B0 20261130-123806: the group's moving centre was in the order's signature, so attack_unit went out ~every tick
    inf = [unit(10 + i, 2, -60 + 30 * i, -200, "inf", 160, "Inf_Spear_Yari_Ashigaru") for i in range(3)]
    foes = [unit(30, 1, 0, 100), unit(31, 1, 0, 400)]
    us = inf + foes
    plan, _ = validate(plan_of(group([10, 11, 12], task="ai_attack", target=None)), {10, 11, 12}, {30, 31}, set(), {})
    ex = Executor(2, TIMINGS, STATS)
    ex.set_plan(plan, us, 0)
    first = [o for o in ex.tick(us, 0)[1] if o["cmd"] == "ai_group"]
    assert len(first) == 1 and first[0]["target"] == 30, first
    sent = 0
    for k in range(1, 40):  # 20 s of the group advancing; enemy 31 ends up nearer, the target stays 30
        for u in inf:
            u.y += 10
        foes[1].y = 100 - 5 * k
        sent += sum(1 for o in ex.tick(us, k * 0.5)[1] if o["cmd"] == "ai_group")
    assert sent == 0, sent
    assert [o for o in ex.tick(us, 31)[1] if o["cmd"] == "ai_group"][0]["target"] == 30  # re-sent after 30 s


def test_player_side_and_allies():
    from s2ai import report, server
    from s2ai.general import INSTRUCTIONS, without_delegation
    from s2ai.plan import PLAN_SCHEMA
    start = {"armies": [{"alliance": 1, "army": 1, "handicap": -2}, {"alliance": 1, "army": 3, "handicap": 2},
                        {"alliance": 2, "army": 1, "handicap": 2}]}
    assert server.player_army(start) == (1, 1)
    static = {10001: {"id": 10001, "alliance": 1, "army": 1, "type": "Inf_Spear_Yari_Ashigaru", "men0": 160},
              10002: {"id": 10002, "alliance": 1, "army": 3, "type": "Inf_Spear_Yari_Ashigaru", "men0": 160},
              20001: {"id": 20001, "alliance": 2, "army": 1, "type": "Inf_Spear_Yari_Ashigaru", "men0": 160}}
    server.mark_allies(static, 1, 1)
    assert static[10002]["alliance"] == -1 and static[10001]["alliance"] == 1 and static[20001]["alliance"] == 2
    state = {"t": 100, "phase": "conflict", "units": [{"id": 10001, "x": 0, "y": 0, "men": 160},
                                                       {"id": 10002, "x": 50, "y": 0, "men": 160},
                                                       {"id": 20001, "x": 0, "y": 300, "men": 160}]}
    text, units = report.build(static, state, 1, [], None, None)
    assert "ALLIED ARMIES" in text and "Enemy: 1 fighting units" in text, text
    enemy_part = text.split("ENEMY UNITS")[1].split("ALLIED")[0]
    assert "10002" not in enemy_part and "20001" in enemy_part
    ex = Executor(1, {}, {})
    plan, problems = validate({"intent": "x", "reasoning": "", "abilities": [], "next_plan_in_s": 8,
                               "groups": [{"name": "a", "units": [10001, 10002], "task": "attack",
                                           "target": 10002}]},
                              {u.id for u in units if u.alliance == 1},
                              {u.id for u in units if report.is_enemy(u, 1)})
    assert plan["groups"] == [] or 10002 not in plan["groups"][0]["units"], plan  # allies: not ours, not targets
    ins, schema = without_delegation(INSTRUCTIONS, PLAN_SCHEMA)
    assert "ai_" not in ins and not any(t.startswith("ai_") for t in
                                        schema["properties"]["groups"]["items"]["properties"]["task"]["enum"])
    assert "ai_attack" in PLAN_SCHEMA["properties"]["groups"]["items"]["properties"]["task"]["enum"]  # untouched


def test_framing_variants():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "research"))
    import framing
    from s2ai.general import INSTRUCTIONS
    from s2ai.plan import PLAN_SCHEMA
    f0 = framing.variant("F0")
    assert f0.instructions == INSTRUCTIONS and f0.schema == PLAN_SCHEMA
    for name in framing.VARIANTS[1:]:
        for report in ("", "SIEGE - YOU ATTACK. Castle"):
            v = framing.variant(name, report)
            assert v.instructions != INSTRUCTIONS or v.schema != PLAN_SCHEMA, name
    f2 = framing.variant("F2")
    assert "ai_assault" not in f2.instructions and framing.RENAME in f2.schema["properties"]["groups"]["items"][
        "properties"]["task"]["enum"]
    assert f2.to_plan({"groups": [{"task": framing.RENAME}]})["groups"][0]["task"] == "ai_assault"
    field = framing.variant("F4", "").schema
    assert "assault" not in field["properties"]["groups"]["items"]["properties"]["task"]["enum"]
    assert "Sieges (" not in framing.variant("F4", "").instructions
    assert "Sieges (" in framing.variant("F4", "SIEGE - YOU ATTACK").instructions
    assert PLAN_SCHEMA["properties"]["groups"]["items"]["properties"]["task"]["enum"][0] == "attack"  # not mutated


def test_scripted_general():
    from s2ai.scripted import WAIT_S, ScriptedGeneral
    inf = [unit(10001 + i, 1, -100 + 50 * i, 0, kind="inf", men=160, typ="Inf_Spear_Yari_Ashigaru")
           for i in range(4)]
    bows = [unit(10010, 1, 0, 20, kind="inf", men=120, typ="Inf_Bow_Yumi_Ashigaru", missile=True)]
    bows[0].range = 150
    cav = [unit(10020, 1, -250, 0), unit(10021, 1, 250, 0)]
    ally = unit(10030, -1, 0, -100)
    far = [unit(20001 + i, 2, -50 + 50 * i, 600, kind="inf", men=160, typ="Inf_Sword_Katana_Samurai")
           for i in range(3)]
    g = ScriptedGeneral(1, STATS, {})
    units = inf + bows + cav + [ally] + far
    p = g.plan(units, 30)
    tasks = {x["name"]: x["task"] for x in p["groups"]}
    assert tasks.get("line") == "hold" and "missiles" in tasks, p  # waits in a line
    assert all(10030 not in x["units"] for x in p["groups"])  # the ally is not ours
    plan, problems = validate(p, {u.id for u in units if u.alliance == 1}, {u.id for u in far})
    assert not problems and len(plan["groups"]) == len(p["groups"]), problems
    # the wait is over: the infantry attacks one by one, the missile line closes to its range, not into melee
    p = g.plan(units, WAIT_S + 1)
    attacks = [x for x in p["groups"] if x["task"] == "attack"]
    assert {x["units"][0] for x in attacks} >= {u.id for u in inf} and all(x["target"] in {e.id for e in far}
                                                                         for x in attacks), p
    m = next(x for x in p["groups"] if x["name"] == "missiles")
    assert m["position"] is not None and 600 - m["position"][1] > 100, m
    # cavalry army: a square, kept while the enemy cavalry share stays above half the threshold
    horde = [unit(20101 + i, 2, -100 + 40 * i, 300) for i in range(6)]
    g2 = ScriptedGeneral(1, STATS, {})
    p = g2.plan(inf + bows + [ally] + horde, 10)
    assert [x["formation"] for x in p["groups"]] == ["square"], p
    mixed = horde[:3] + [unit(20201 + i, 2, 0, 400, kind="inf", men=160, typ="Inf_Sword_Katana_Samurai")
                         for i in range(2)]  # cavalry 240 of 560 men: under the threshold, over half of it
    assert g2.plan(inf + bows + mixed, 20)["groups"][0]["formation"] == "square"
    assert ScriptedGeneral(1, STATS, {}).plan(inf + bows + mixed, 20)["groups"][0]["formation"] == "line"


def test_memory_debrief():
    import json as _json
    import tempfile
    from s2ai import memory
    rt = Path(tempfile.mkdtemp())
    units = [{"id": 10001, "alliance": 1, "army": 1, "type": "Gen_X", "name": "me", "men0": 40},
             {"id": 10002, "alliance": 1, "army": 2, "type": "Inf_Y", "name": "ally", "men0": 160},
             {"id": 20001, "alliance": 2, "army": 1, "type": "Inf_Z", "name": "foe", "men0": 160}]
    lines = [{"type": "battle_start", "units": units}]
    for t in range(0, 200, 10):
        st = [{"id": 10001, "men": 40, "rout": t > 150}, {"id": 20001, "men": 160 - t // 2}]
        if t < 100:
            st.append({"id": 10002, "men": 160})  # the ally leaves at 100 s
        lines.append({"type": "state", "t": t, "tick": t * 2, "units": st})
    (rt / "battle-b1.jsonl").write_text("\n".join(_json.dumps(x) for x in lines), encoding="utf-8")
    (rt / "meta-b1.json").write_text(_json.dumps({"ai": 1, "army": 1}), encoding="utf-8")
    (rt / "plans-b1.jsonl").write_text(_json.dumps({"t": 5, "plan": {"intent": "hold", "note": "watch"}}),
                                       encoding="utf-8")
    assert memory.prompt_block(memory.load("X", rt)) == ""  # before the first battle L1m = L1
    text, _ = memory.debrief_text("b1", memory.load("X", rt), rt)
    assert "allied army (2) left the field" in text and "YOUR general 10001 (me) routing" in text, text
    assert "hold | note: watch" in text

    class Fake:
        def plan(self, text):
            return {"what_happened": "lost", "lessons": [f"lesson {i}" for i in range(20)],
                    "opening_plan": "x" * 2000}, {"api_equiv_usd": 0.01}

        def close(self):
            pass
    mem = memory.debrief("b1", "X", runtime=rt, general=Fake())
    assert len(mem["lessons"]) == memory.MAX_LESSONS and len(mem["opening_plan"]) == memory.PLAN_CHARS
    again = memory.debrief("b1", "X", runtime=rt, general=Fake())  # a battle is debriefed once
    assert len(again["history"]) == 1
    block = memory.prompt_block(memory.load("X", rt))
    assert "fought it 1 time(s)" in block and "- lesson 0" in block and "OPENING PLAN" in block


def test_duel_merge():
    from s2ai.server import merge_decisions, other_alliance
    assert other_alliance({"armies": [{"alliance": 1}, {"alliance": 2}]}, 2) == 1
    assert other_alliance({"armies": [{"alliance": 1}, {"alliance": 2}, {"alliance": 3}]}, 2) is None
    takes = {"main": [], "enemy": []}
    assert merge_decisions(takes, {"main": None, "enemy": None}) is None
    d = merge_decisions(takes, {"main": ([10001, 10002], [{"cmd": "halt", "unit": 10001}]), "enemy": None})
    assert d == ([10001, 10002], [{"cmd": "halt", "unit": 10001}])
    # the enemy plans later: the first commander's units stay taken, both orders lists go out together
    d = merge_decisions(takes, {"main": None, "enemy": ([20001], [{"cmd": "halt", "unit": 20001}])})
    assert d == ([10001, 10002, 20001], [{"cmd": "halt", "unit": 20001}])
    d = merge_decisions(takes, {"main": ([], []), "enemy": None})  # the first hands its army back
    assert d == ([20001], [])


def test_speed_meter():
    from s2ai.speed import SpeedMeter
    m = SpeedMeter()
    assert m.summary() is None and m.current() is None
    wall, t = 0.0, 0.0
    for _ in range(120):  # 60 s of wall time at 1x, a tick every 0.5 s of battle time
        wall, t = wall + 0.5, t + 0.5
        m.add(t, wall)
    m.add(t, wall)  # the same tick seen twice is ignored
    for _ in range(60):  # 30 s of wall time paused
        wall += 0.5
        m.add(t, wall)
    for _ in range(240):  # 30 s of wall time at 4x
        wall, t = wall + 0.125, t + 0.5
        m.add(t, wall)
    assert abs(m.current() - 4.0) < 0.01
    s = m.summary()
    assert abs(s["mean"] - 2.0) < 0.1, s  # (60 + 120 battle s) / 90 running wall s
    assert 25 <= s["paused_s"] <= 35 and s["max"] == 4.0 and abs(s["share_raised"] - 1 / 3) < 0.05, s
    assert s["battle_s"] == 180, s


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"{name}: ok")
    print("ALL OK")
