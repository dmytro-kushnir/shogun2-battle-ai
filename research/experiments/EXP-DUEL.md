# EXP-DUEL - the LLM general against the scripted general, head to head

**Status:** built (2026-12-01, `--enemy`); runs next.

**Question (RQ2, the open part of M1):** on SEKIP the LLM general beat the scripted general in 77% of pairs, but
with 8 runs each the difference was not significant (p = 0.083). When the two fight each other directly, does
the LLM general win more than half of the battles?

**Why a duel:** each battle compares the two directly, without the noise of a third party (the game's AI) and
without a scenario that every side loses. A decided battle is a win or a loss, so the outcome is simple. Mirror
armies on one map remove the asymmetry of a historical battle; swapping sides between runs removes the side's
own advantage (deployment, ground).

**Set-up:** a custom land battle, two alliances of one army each, **the same army on both sides** (fixed for the
whole experiment, written down below before the first run), one map, the same settings every time. The server
commands both sides; the human starts the battle and does not command.

- Claude = the AI side: `--commander general --no-delegation --enemy script --condition DUEL-A`
- Claude = the player's side: `--side player --commander general --no-delegation --enemy script --condition DUEL-B`
- Control, free: the script against itself, `--commander script --enemy script --condition DUEL-SS`, to see
  whether one side of the map wins by itself.

The first commander's view is the battle's view (summary, map page, "AI men left" = Claude's men). The second
logs to `plans-<battle>-enemy.jsonl`. Both use the same executor and validator as in M1, without delegation.

**Fixed before the first run:**
- Map: sho_mp_lowlands (recognised from unit altitudes; flat, about 11 m of relief where the armies fight)
- Armies (both sides): clan Shimazu, the same army, 15 units, 2120 men (as in run 115127)
- Settings (funds, time of day, weather, difficulty): to confirm with the author

## Runs

| Run | Condition | Code | Length | Units / men, AI side vs player side | Result (AI side) | Note |
|---|---|---|---|---|---|---|
| 20261201-115127 | DUEL-SS | 9c3638d | 822 s | 15 / 2120 vs 15 / 2120 | won, 44% vs 0% fighting | mirror |
| 20261201-115617 | DUEL-SS | 9c3638d | 842 s | 24 / 2600 vs 15 / 2120 | won, 74% vs 2% | **excluded**: armies not the same |
| 20261201-120310 | DUEL-SS | 9c3638d | 474 s | 31 / 3840 vs 15 / 2120 | won, 72% vs 0% | **excluded**: armies not the same |
| 20261201-120719 | DUEL-SS | 9c3638d | 360 s | 27 / 3440 vs 15 / 2120 | ahead, 78% vs 42% | **excluded**: armies not the same, stopped at 360 s |
| 20261201-122106 | DUEL-SS | 1de1649 | 528 s | 15 / 2120 vs 15 / 2120 | lost, 0% vs 58% | mirror |
| 20261201-122539 | DUEL-SS | 1de1649 | 900 s | 15 / 2120 vs 15 / 2120 | won, 39% vs 9% | mirror |
| 20261201-123408 | DUEL-SS | 5792e24 | 775 s | 15 / 2120 vs 15 / 2120 | lost, 0% vs 38% | mirror |

**Control done (4 mirror runs):** the AI side won 2, the player's side 2. No side effect seen; the duels start.

| Run | Condition | Code | Length | Claude's men fighting vs script's | Result for Claude | Strength difference | Plans | $ API-equiv |
|---|---|---|---|---|---|---|---|---|
| 20261201-140215 | DUEL-A | e003d99 | 969 s | 15% vs 0% | **won** | +0.15 | 37 | 3.58 |
| 20261201-140739 | DUEL-A | e003d99 | 762 s | 22% vs 0% | **won** | +0.22 | 27 | 2.60 |
| 20261201-141229 | DUEL-A | e003d99 | 914 s | 22% vs 0% | **won** | +0.22 | 36 | 3.34 |
| 20261201-141739 | DUEL-A | e003d99 | 900 s | 23% vs 0% | **won** | +0.23 | 33 | 3.10 |
| 20261201-142243 | DUEL-A | e003d99 | 482 s | 34% vs 0% | **won** | +0.34 | 17 | 1.65 |
| 20261201-142550 | DUEL-A | e003d99 | 918 s | 34% vs 0% | **won** | +0.34 | 35 | 3.39 |

**DUEL-A block (Claude on the AI side): 6 of 6 won**, every script unit routed or destroyed, Claude kept 15-34% of
his men fighting. The battles were played at a raised game speed (battle ids are minutes apart for 13-16
minutes of battle time); Claude still planned about every 25 s of battle time. A faster game costs the LLM
(its plan takes wall time) and not the script, so the speed works against Claude.

Run 125150 (castle map, no condition) is the author playing against Claude, not part of this experiment.

The map was not drawn on the map page during these runs: the flat map fit with correlation 0.96-0.97, under
the 0.98 threshold. Recognition now also accepts a fit with correlation of at least 0.90 when its error is at
most half that of every other map (lowlands 0.56-0.78 m vs the next map 1.57-1.73 m); Sekigahara and Ehime
are recognised as before.

**Outcome:** primary = Claude's win share over the decided battles, with an exact binomial test against 0.5 (one
sided, the M1 direction). Secondary = strength difference from Claude's side (Wilcoxon signed-rank against 0).
DUEL-SS: the win share of the AI side should be near 0.5; if it is not, report the side effect next to the
duel results.

**Runs:** 4 DUEL-SS first (free). Then 12 duels, 6 DUEL-A then 6 DUEL-B (blocks, decided before the first duel, for ease of set-up; the code and settings stay fixed for all 12, so the order should not matter; about $4 each). If Claude wins 10 of
12, one-sided p = 0.019. With a true win rate of 0.77 (M1), 12 battles find that in about 4 of 10 tries and 20 in
about 6 of 10, so extend to 20 if the first 12 are close.

**Paper role:** RQ2 head to head (LLM vs script on the same primitives).
