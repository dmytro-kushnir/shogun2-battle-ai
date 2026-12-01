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

**Fixed before the first run** (to fill in):
- Map:
- Armies (both sides):
- Settings (funds, time of day, weather, difficulty):

**Outcome:** primary = Claude's win share over the decided battles, with an exact binomial test against 0.5 (one
sided, the M1 direction). Secondary = strength difference from Claude's side (Wilcoxon signed-rank against 0).
DUEL-SS: the win share of the AI side should be near 0.5; if it is not, report the side effect next to the
duel results.

**Runs:** 4 DUEL-SS first (free). Then 12 duels, A and B alternated (6 each, about $4 each). If Claude wins 10 of
12, one-sided p = 0.019. With a true win rate of 0.77 (M1), 12 battles find that in about 4 of 10 tries and 20 in
about 6 of 10, so extend to 20 if the first 12 are close.

**Paper role:** RQ2 head to head (LLM vs script on the same primitives).
