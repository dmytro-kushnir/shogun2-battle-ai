# Research analysis (living document)

Findings so far, with the battle that showed each one, and the caveats to carry into the paper. Newest phase
last. Numbers come from `runtime/summary-<id>.json` and the recordings unless stated otherwise.

## How to read this document

- **Development phase** findings are case studies: the code, scenario, army and opponent varied from battle to
  battle. They explain how the system came to be as it is and how the general fails; they are not evidence of
  strength.
- **Study** findings (from EXP-PILOT on) come from fixed scenarios, a fixed opponent and one frozen commit.
- "Kill ratio" in the summary table is the player's casualties per AI casualty (above 1: the AI side traded
  better).

## Development-phase numbers (EXP-D000, descriptive only)

| | Value |
|---|---|
| Battles with the LLM general | 25 (Claude Sonnet, effort low, vs the author) |
| Outcome | 11 won, 2 won on points, 3 lost, 1 lost on points, 8 left unfinished |
| Plans per battle | median 14 |
| Plan latency (model time per plan, 423 plans) | median 4.1 s, 90th percentile 5.9 s |
| API-equivalent cost per battle | median $0.90, max $3.31 |

**Interpretation (draft):** a plan every 5-15 s at about 4 s of model time is fast enough for the battle layer
when a deterministic executor handles everything below that time scale; the cost is low enough for repeated
experiments on a subscription.

## Development-phase case studies

Each case: what happened, what it shows about LLM command, and the change it led to (commit).

### C1 - Frontal cavalry charge into a rifle line (battle 20261110-085424, lost)

Samurai army against Boshin marines and guns. The general sent its cavalry straight at the rifle line and fired
`rapid_advance` 400 m out, so the ability ran out before contact. Shows: without geometry in the report, the
model takes the shortest path. Change: enemy formation and flank routes in the report, waypoints (`via`) in the
plan, ability durations from the game's database (083d3fe, 2ee361b). The next battle on the same setup
(20261110-091516) used a flank route and went clearly better.

### C2 - Executor retargets cavalry into spears (battle 20261110-120309, won)

The general targeted guns with its cavalry; when a gun broke, the executor's nearest-enemy retarget sent the
cavalry into the Kyoto Police spears guarding it. Shows: the fast layer can undo a good plan. Change:
matchup-aware retargeting (distance weighted by the unit-type matchup from game data, 528024f).

### C3 - Cavalry caught by the guard, never pulls back (battle 20261110-141245, won)

Cavalry sent at a gun 60 m away was held by the Kyoto Police 16 m away for 44 s and lost about 35 men. The
charge-and-retreat reflex never fired, because it only measured the distance to the *target*. Change: melee means
contact with any enemy, judged by the most dangerous one in contact (9682de8). The battle was still won: the AI
side kept 40% of its men fighting, kill ratio 0.63, 17 plans, $2.13.

### C4 - Fleet battle won (battle 20261110-175931, naval)

First custom naval battle with ship controllers: 5 ships against 6; all 6 of the author's ships lost, 2 of the
AI's; 13 plans, $0.50. The ship API (`attack_ship`, `goto_location(v, "full sail")`) was confirmed in game. A
bug: an attack on a ship sunk meanwhile went to the land handler (fixed, f62d3e5).

### C5 - The ironclad nobody shot at (battle 20261110-190434, naval, lost)

The fleet loaded armour-piercing shells (`change_shot_type` confirmed in game), concentrated fire and sank five
corvettes one by one, but never engaged the enemy ironclad (hull 8000), which sank its own ironclad and then
the fleeing corvettes; the ironclad ended with 5% damage. Two findings: (1) ships vanish from the battle at a
reported hull damage of 10-50%, most around 20-25%, with most of the crew alive, so the model read sinking ships
as healthy; (2) attacks ordered on a ship that sank while the model was thinking made the group hold still,
twice. Changes: "SINKING RISK" at 15%, guidance on big ironclads, and retargeting instead of holding (247f04b).

### C6 - Recurring: orders for units that are already gone

Across battles the model regularly names a target that broke, sank or left while it was thinking (latency about
4 s, plus the time the report took to reach it). Validation turns these into problem messages; since 247f04b an
attack on a gone target is carried out against the best enemy nearby. Shows the cost of planning latency
directly; a candidate measure for the study (plan problems per plan).

### C7 - Sieges: what the API can and cannot do

Castle walls cannot be garrisoned with `defend_building`; units are put on them with `occupy_zone` at the wall
piece. Building handles come from a small engine pool and must never be kept; only the garrisonable list may be
read (reading the full building list broke the battle when it reached scenery). The general defended a castle
successfully (20261110-065551, won), manning the walls with missile units and holding spears in reserve.

## Development-phase 2 numbers (EXP-D001, descriptive only)

| | Value |
|---|---|
| Battles with the LLM general | 35 of 48 recorded (2026-11-13 to 11-23, vs the author) |
| Battle types | 19 siege attacks, 1 siege defence, 15 field |
| Outcome | 10 won, 24 lost, 1 unfinished (siege attacks 6 / 13; field 4 / 10 / 1) |
| Plans per battle | median 24 |
| Plan latency (1258 plans) | median 4.3 s, 90th percentile 6.2 s |
| API-equivalent cost per battle | median $1.88, max $6.74 |

## Development-phase 2 case studies

### C8 - Climbing castles: from one corner to waves (sieges 193825 to 083253)

`climb_building` works for attackers (193825), but the first assaults climbed in one corner (the report listed
the ten nearest wall pieces, all neighbours), stopped between rings, or re-climbed the same piece because a
re-sent climb order makes a unit go down and up again (201310). Pieces reading health 0 were not passable.
The `assault` task (spread climb points per ring, waves that wait below the last ring, a third of the missile
units shooting) gave the best siege so far (110635: cavalry dismounted in the first plan and climbed, twelve
units inside at once, close fight 541 vs 414 men). A wave halt given on top of the outer wall sent four units
back down outside for ten minutes (083253, fixed 3cbc3d8). Shows: the hard part of sieges is execution, not
the decision to assault.

### C9 - A sensor that lies: wall health 0 (sieges 090150, 095125 and others)

About half of some castles read `health() = 0` from the first second, before any gun fired; the same castle
read 1 everywhere in another battle (075843). No unit, ours or the game's, got through or up a piece at 0;
real gun damage reads gradually (0.87 down to 0.07). The report first called them "damaged" and the general
planned through them. Changed to "unusable" (106d8ac). Shows: engine readings must be validated against
behaviour before they enter the report; the engine's meaning of 0 is still unknown.

### C10 - The menu decides (siege 095125)

The prompt listed `assault` (climb) and `ai_assault` (the game's AI) as equal options; the general chose
`ai_assault` in its first plan, and the game's AI walked the whole army through the one intact gate (lost: 775
of 1640 men against 216 of 800). After the wording changed to "assault first" (106d8ac) the general climbs.
Nothing in the battle differed. Basis for EXP-F001 (framing). **Checked (EXP-F001, 2026-11-30):** with the battle's
own prompt and recorded report the general chooses `ai_assault` in 4 of 20 fresh plans (assault in 15); with either
the prompt or the report of today, 0 of 20; the changed sentence alone (F3), 1 of 20. So the battle's choice was a
minority draw that needed the old prompt and report together, not an effect of one sentence. The menu order did
matter elsewhere: delegation listed first raised delegation in a field battle from 6 / 20 to 16 / 20 plans.

### C11 - Planning while nothing can move (siege 090150)

Deployment lasted 460 s; the server's fallback started planning after 120 s, so the general ordered an
assault, saw no movement, and switched to `ai_assault` at 368 s. The bridge's stuck probe raised 9 false
alarms in the same period. Fixed: no plans or probes before the conflict phase (fallback 900 s). Shows: the
model reads "no movement" as "my plan failed" when the cause is the game phase.

### C12 - Reinforcements that ignore every order (battle 080322)

Sixteen infantry units arriving mid-battle accepted 53-75 orders each and never moved after the engine's own
entry walk, with no error; their general and cavalry obeyed. Same in two earlier campaign battles. The report
now hides units still off the map, and a bridge probe tries new controllers; the root cause is open. Shows:
an actuator that silently drops commands; only comparing intended and observed movement reveals it.

### C13 - Delegating to the game's own AI (battles 151644, 153457)

Group planners on the game's AI (`create_ai_unit_planner`, one per group) work: `capture_settlement()` in
sieges (101605: four planners on one alliance), `attack_unit` (151644: the general handed three cavalry units
to the game's AI once, then took them back), `defend_position` (153457). Delegation interacts badly with our
own formations: when the general handed the whole army in a square to `ai_defend`, the units left the square
and milled for 21 s until the next plan took them back. Shows: the game's AI has no "keep this formation";
delegation trades formation for local skill.

### C14 - The general alone, then the square (battles 152116, 153457)

Six spear units and the general against six heavy cavalry units (152116, lost): the spears held lines and
chased riders (the block spread to 315 x 185 m), the general stood 80 m behind them, was charged at 425 s
(40 -> 1 man in 10 s), and the whole army broke with 1000 of 1240 men standing; the cavalry was already down
from 520 to 249. A square primitive was added (d855a45: infantry on the sides of a closed polygon facing out,
the general inside, short engage reflex). Next battle, same set-up (153457, won): the square formed as
designed in game (eight sides at 61-63 m, each facing out), the cavalry circled at 50-80 m for over 200 s
without charging, and the army ended with 1143 of 1600 men against 13 of 520. Caveat: the prompt said when to
form a square (see "Hand-written tactics" below).

### C15 - A false alarm that breaks the plan (battle 153457)

The new "general alone" warning used a 45 m radius; inside an eight-unit square the sides stand 55-63 m
away, so it fired in 12 of 30 reports. The general twice broke its own square to "protect" the general (once
handing the army to `ai_defend`, once sending half the square to attack). Fixed with a ring check (b1c00fa).
Shows: a perception error drives decisions directly; every warning in the report is a lever on behaviour.

### C16 - Capabilities found by probing, not by reading (sieges 102539-105902, 184847)

A text search of the game database missed the boolean `can_dismount` column, so dismounting was believed
impossible; a bridge probe that tried each candidate call found `perform_special_ability("dismount")` works.
The same approach (try each way, log which works) is used for stuck reinforcements and for guns that never
moved (184847: orders accepted, 0 m moved). Shows: for a closed engine, systematic probing is the method.

## Hand-written tactics: a threat to the study's main question

During development the system gained hand-written tactics: assault rings and waves (C8), the square (C14),
warnings (C15), and prompt advice that names the right move for a situation ("against a cavalry army form a
square", "assault first"). Each is reasonable; together they move the system towards a hand-coded AI in which
the model only picks a recipe. A win such as 153457 cannot then be credited to the model.

Rule from 2026-11-23 on:

- **Primitives are allowed** (verbs the model can use: a formation, an assault, a delegation). Without them the
  model cannot carry out its intent.
- **Decision advice is a measured factor**, not a silent improvement: each piece of prompt advice or report
  warning is tagged in its commit and can be switched off (condition L5, minimal prompt).
- **The scripted baseline B1** ([EXP-B1](experiments/EXP-B1.md)) runs on the same primitives; L1 vs B1 is
  what the model adds.

## Opponent probes (EXP-P001, EXP-P002)

- **Field battles work** (EXP-P001): the human's side under the game's AI planner advanced and fought on its own
  in all three battles; in the one even battle (27 vs 28 units) it kept 63% of its men against the built-in
  AI's 38%.
- **Sieges did not** (first attempt, 20261110-220312): told to attack a defender, the attackers marched away
  from the castle. A siege-specific objective is built (ca4fd56) and waits for a test (EXP-P002).

## Open engineering issues

- **Campaign battles crash** (0xc0000374, heap corruption) a few seconds after the battle ends; custom and
  historical battles do not. Campaign battles are excluded from the study.
- **Battle end:** most recordings stop at the victory screen without a `battle_end` message, so the result is
  inferred from the last state. To fix before the pilot: a result must be recorded for every run.
- The API has no terrain, morale or fatigue getters; ships have no "moving" state.

## Caveats to carry into the paper

- Development battles are not evidence of strength (varying code, scenario, opponent; the opponent was the
  author).
- The study's opponent is the game's AI planner, not the built-in battle AI and not people.
- The model's latency is part of the system: results at game speed 1x only.
- Hand-written primitives and prompt advice share credit with the model (see above): report L1 against B1 and
  L5, not only against B0.
- The report is a lever: wording (C10) and false warnings (C15) change decisions; the prompt and report
  version is part of every condition.
