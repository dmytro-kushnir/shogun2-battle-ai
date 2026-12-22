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
- Claude = alliance 1: `--ai-alliance 1 --commander general --no-delegation --enemy script --condition DUEL-B` (not `--side player`: see the second block below)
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

**Second block - meant as DUEL-B, ran as DUEL-A (protocol deviation).** The six runs below were launched with
`--side player`. In a custom battle both armies carry the same handicap (0), so the server could not tell the
player's army, logged an error and fell back to alliance 2 - the same side as the A block. Claude therefore
commanded alliance 2 (south, y = -279) in all 12 duels and the side was never swapped. The meta files were
relabelled DUEL-A (`condition_launched` keeps DUEL-B). The server now refuses `--enemy` with `--side player`;
the side is chosen with `--ai-alliance 1|2`.

| Run | Launched as | Code | Length | Claude's men fighting vs script's | Result for Claude | Strength difference | Plans | $ API-equiv |
|---|---|---|---|---|---|---|---|---|
| 20261201-143536 | DUEL-B | 5f6ae29 | 935 s | 38% vs 0% | **won** | +0.38 | 53 | 5.01 |
| 20261201-144754 | DUEL-B | 5f6ae29 | 1112 s | 26% vs 0% | **won** | +0.26 | 62 | 5.72 |
| 20261201-150025 | DUEL-B | 5f6ae29 | 583 s | 51% vs 0% | **won** | +0.51 | 39 | 3.97 |
| 20261201-151202 | DUEL-B | 5f6ae29 | 726 s | 53% vs 0% | **won** | +0.53 | 47 | 4.72 |
| 20261201-153316 | DUEL-B | 5f6ae29 | 1934 s | 0% vs 41% | lost | -0.41 | 76 | 5.89 |
| 20261201-155145 | DUEL-B | 5f6ae29 | 514 s | 65% vs 0% | **won** | +0.65 | 31 | 3.09 |

The lost run: Claude broke the script's cavalry and pressed its spears (183-367 s), but its own melee wore out
first; from 467 s only the general and a hero were left, and the general held back in the south until the end.

**Results so far (12 duels, all with Claude on alliance 2):** Claude won **11 of 12** (exact binomial,
one-sided, p = 0.003); median strength difference +0.30. Caveat: the side was not swapped, so the result holds
for alliance 2 on this map. The control (4 mirror runs of the script, 2-2) shows no advantage of alliance 2 for
the script, which makes a side effect unlikely but does not rule it out for the LLM.

**DUEL-B (2026-12-21, commit 0fb4deb, Claude on alliance 1, confirmed in the log).** Game speed measured by
the server: 2.8-3.0x mean per battle (the game's 4x setting).

| battle | condition | commit | duration | fighting share (Claude vs script) | result | diff | plans | ~$ |
|---|---|---|---|---|---|---|---|---|
| 20261221-085810 | DUEL-B | 0fb4deb | 554 s | 34% vs 0% | **won** | +0.34 | 22 | 2.20 |
| 20261221-090201 | DUEL-B | 0fb4deb | 732 s | 0% vs 37% | lost | -0.37 | 31 | 2.82 |
| 20261221-090727 | DUEL-B | 0fb4deb | 707 s | 0% vs 45% | lost | -0.45 | 32 | 2.80 |
| 20261221-091220 | DUEL-B | 0fb4deb | 498 s | 0% vs 44% | lost | -0.44 | 20 | 1.81 |
| 20261221-091551 | DUEL-B | 0fb4deb | 1276 s | 3% vs 0% | won (pyrrhic; summary: "left unfinished", both under 10%) | +0.03 | 57 | 4.54 |
| 20261221-092346 | DUEL-B | 0fb4deb | 570 s | 0% vs 42% | lost | -0.42 | 25 | 2.36 |

The server process exited (code 1, no traceback in its log) at 09:27, about 570 s into the last run, with
Claude's side already at 0% fighting; that summary is the running one written at 570 s.

The losses follow one pattern: Claude breaks the flanking cavalry and the swordsmen early, then commits all its
melee, keeps finishing single wounded units, and from about 400-450 s fights with archers alone. The script's
four bow units and general stood about 150 m back unengaged (the script holds its missiles), and Claude never
went for them.

**Results (18 duels):**
- DUEL-A (alliance 2): 11 of 12 won, median +0.30, binomial p = 0.003, Wilcoxon one-sided p = 0.008.
- DUEL-B (alliance 1): 2 of 6 won, median -0.39, binomial p = 0.89, Wilcoxon p = 0.95, Wilson CI 0.10-0.70.
- A+B: 13 of 18, median +0.23, binomial p = 0.048, Wilcoxon p = 0.18.
- A vs B: exact Mann-Whitney p = 0.007. **The side matters.** The caveat above came true: "the LLM beats
  the script" holds for alliance 2 only. Not settled: whether the cause is the
  map (the script's 2-2 mirror control has 4 runs only), a side-dependent part of our pipeline (report frame,
  prompt wording about north/south), or the speed (DUEL-B ran at a measured ~3x; DUEL-A's speed was not measured,
  log spacing says at least 2.6-3x for its first block). **Next:** more free DUEL-SS mirrors (to 10) and a check
  of the report for side-dependent wording, before any claim.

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

## Side control: 6 more mirror runs (2026-12-21, commit b0ab5f5)

Script against script, same settings (Normal difficulty, author's 4x setting; measured 2.1-3.0x).
Alliance 2 minus alliance 1 fighting share:

| battle | result for alliance 2 | diff | duration | measured speed |
|---|---|---|---|---|
| 20261221-095709 | won | +0.14 | 1213 s | 2.07x |
| 20261221-100753 | won | +0.46 | 934 s | 2.22x |
| 20261221-102950 | won | +0.19 | 1221 s | 2.81x |
| 20261221-104918 | lost | -0.35 | 746 s | 2.63x |
| 20261221-105627 | won | +0.28 | 1426 s | 2.77x |
| 20261221-110620 | won | +0.48 | 961 s (running summary; alliance 1 at 0% fighting, server stopped before the end screen) | 3.02x |

**All 10 mirrors:** alliance 2 won 7 of 10, median +0.24 (two-sided binomial p = 0.34, Wilson 0.40-0.89):
not significant alone, but the direction and size match the A/B gap.

**Side-matched comparison** (Claude's diff against the script's diff on the same alliance):
- Claude on alliance 2 (DUEL-A, 12): median +0.30 vs script on alliance 2 +0.24; exact Mann-Whitney p = 0.41.
- Claude on alliance 1 (DUEL-B, 6): median -0.39 vs script on alliance 1 -0.24; p = 0.71.

**Conclusion (replaces "11 of 12" as the duel finding):** on this map, alliance 2 has an advantage that the
script itself shows; once the side is controlled, the LLM general is **not distinguishable** from the scripted
general (no significant difference either way). The 11-of-12 result was mostly the side. Lesson for the
paper: a duel must swap sides (balanced A/B), and the comparison is against a side-matched control, not 0.
Causes of the side advantage are not known (terrain of the deployment zones, or the game's handling of the
player's army vs the AI army); difficulty was Normal (no AI bonuses, checked by the author).

## DUEL-Bm: memory from the north (pre-registered 2026-12-21, before the first run)

Question: does the general, writing lessons after each battle (L1m, `s2ai/memory.py`), learn to use the
northern side's high ground instead of crossing the river? Same settings as DUEL-B (Lowlands, Shimazu mirror,
Normal, 4x setting), commit of this entry, memory `DUEL-north` starting empty (its first battle is a DUEL-B
battle).

    .venv\Scripts\python.exe -m s2ai.server --lan --ai-alliance 1 --commander general --no-delegation --enemy script --memory DUEL-north --condition DUEL-Bm

- **Runs:** 8 in one series, no other battles with this memory in between.
- **Primary:** strength difference vs DUEL-B (6 runs) and vs the script from the north (10 mirror views),
  exact Mann-Whitney, two-sided; trend over battle number (Spearman, one-sided permutation, as in L1m-SEKIP).
- **Process measure (does it hold the ground):** mean y of the LLM's living units at 300 s; the DUEL-B runs
  and mirrors had the northern army at y < 0 (south of the river) by then. Held = mean y > 0.
- **Also reported:** whether the lessons mention the river / high ground, and whether the plans follow them.

### DUEL-Bm results (8 pre-registered runs, 2026-12-21, commit 88fdf00)

Excluded: 20261221-142530 (restarted by the author after 8 s, no plans). A ninth run (20261221-173242) was
started after the series and is not part of it.

| # | battle | diff | north army mean y, 200-600 s | measured speed |
|---|---|---|---|---|
| 1 | 20261221-141156 | +0.00 (3 men vs 0; 2308 s, mutual wipe-out) | +5 | 3.17x |
| 2 | 20261221-142615 | +0.16 | +81 | 3.04x |
| 3 | 20261221-143333 | +0.17 | +168 | 3.08x |
| 4 | 20261221-144052 | +0.18 | +78 | 3.05x |
| 5 | 20261221-145517 | +0.32 | +5 | 3.07x |
| 6 | 20261221-150217 | +0.36 | +206 | 2.56x |
| 7 | 20261221-151132 | +0.35 | +250 | 1.98x |
| 8 | 20261221-152446 | +0.46 | +76 | 2.98x |

- 7 clear wins and one draw-like first battle; median +0.25 (DUEL-B: 2 of 6, median -0.39).
- **Learning trend:** Spearman rho = 0.98 over battle number, one-sided exact permutation p < 0.001.
- **vs DUEL-B** (same side, no memory): exact Mann-Whitney p = 0.020.
- **vs the script from the north** (10 mirror views, median -0.24): p = 0.10, not significant at 0.05.
- **Process:** the northern army stayed north of the centre (mean y > 0 over 200-600 s) in 8 of 8 DUEL-Bm runs,
  1 of 6 DUEL-B, 2 of 10 mirrors. But holding alone does not explain the wins: over all northern armies,
  held vs crossed, median +0.17 vs -0.19, p = 0.64 (the two mirrors that held lost).
- **What the lessons say:** nothing about the river, height or ground. They are the opponent's timetable
  (riders at 175-250 s, samurai and hero from the west at 260-300 s, spears and archers from the south at
  350-450 s) and how to fight each wave in turn (focus fire, banzai on contact, general behind, 3-4 swords per
  target, no chasing). The opening plan after battle 8 even says "advance the compact block to midfield by about
  110 s". Reading: the general learned to beat the scripted general's arrival in waves (defeat in detail),
  which also kept it on its own side; it did not learn the terrain.
- **Caveat:** the scripted general is deterministic, so its timetable is learnable; this is learning against one
  fixed opponent on one map, not general skill. Contrast with L1m-SEKIP, where correct lessons were not acted on:
  here the lessons are a timetable plus an opening plan that the first plans follow.

## Battle settings (from the author's custom-battle screen, 2026-12-21)

Land battle, Lowlands, clan Shimazu both sides, funds Medium, spring, day, no rain, no fog, time limit
unlimited, difficulty Normal, realism mode off. The author's army (alliance 1, north) is the **attacking**
side, the CPU's (alliance 2, south) the **defending** side. The side effect may therefore also be a defender
advantage of the game (deployment zone), not only the river and slope; not tested.

## DUEL-SSx: attacker and defender swapped (pre-registered 2026-12-22, before the first run)

Question: is the southern side's advantage on this map the terrain or the defender's role? In all duels so far
the author's army (alliance 1) attacked and deployed north; the CPU's army (alliance 2) defended and deployed south,
so the two explanations coincide. Here the roles are swapped on the custom-battle screen (the red arrows button):
the author's army **defends**, the CPU's **attacks**. Everything else as in DUEL-SS (Lowlands, Shimazu mirror,
Normal, 4x setting, the same 15 units), the script commanding both armies, commit of this entry.

    .venv\Scripts\python.exe -m s2ai.server --lan --commander script --enemy script --condition DUEL-SSx

- **Runs:** 6, free (no model). Battles that end early through a crash or a mis-click are excluded with the reason.
- **First check (battle 1):** where each army deploys (mean y in deployment). If the zones follow the role (the
  defender still deploys south), the two explanations cannot be separated on this map: the series stops after
  battle 1 and that is the result.
- **If the zones stay** (defender north): primary measure is the number of wins of the **southern** army, now the
  attacker. Compared with the 10 DUEL-SS mirrors (south = defender won 7 of 10) by Fisher's exact test, two-sided;
  strength differences by exact Mann-Whitney. Reading, decided now: south wins about as often as before → terrain;
  north (now the defender) wins most → defender's role; in between → not resolved at this sample size.
- **Also reported:** the northern army's mean y over 200-600 s (does it cross the river, as in DUEL-SS), measured
  game speed.

### DUEL-SSx results (2026-12-22, commit 39170c0)

The author swapped the roles on the custom-battle screen (author's army defending, CPU's attacking). Alliance 1
still deployed north (y = +279) and alliance 2 south (y = -279), but the author's army was now the **southern**
one (the author confirmed it started at the bottom of the minimap). So the deployment zone follows the role: the
defender is south whichever army defends, and on this map terrain and the defender's role **cannot be
separated**. What changed is which army the game treats as the player's: before, the south was the CPU's army;
now it is the author's.

Deviation: the pre-registered rule was to stop after battle 1 if the zones follow the role. The author played the
six battles in one go before the deployment check was confirmed, so all six are reported, as further mirror runs.

| # | battle | winner | strength difference, south - north | battle time | measured speed |
|---|---|---|---|---|---|
| 1 | 20261222-065102 | south | +0.31 | 934 s | 3.31x |
| 2 | 20261222-065740 | south | +0.31 | 484 s | 3.28x |
| 3 | 20261222-070122 | north | -0.43 | 712 s | 3.25x |
| 4 | 20261222-070637 | north | -0.19 | 1114 s | 3.32x |
| 5 | 20261222-071337 | south | +0.29 | 1625 s | 3.30x |
| 6 | 20261222-072254 | south | +0.36 | 480 s, ended by the author (a routing unit stuck at the edge) | 3.25x |

- South won 4 of 6 (median +0.30); in DUEL-SS (south = CPU's army) 7 of 10 (median +0.24). Fisher's exact
  p = 1.0; strength differences, exact Mann-Whitney p = 0.85: no difference.
- The northern army crossed the river as before (mean y over 200-600 s +110 to +171, i.e. it left its start at
  +279 and came south).
- **Reading:** the southern advantage does not depend on which army is the player's, so the engine's treatment of
  the player's army is an unlikely cause. Terrain and the defender's role remain confounded on this map;
  separating them needs a map whose zones are symmetric or a battle type that fixes the zones.
