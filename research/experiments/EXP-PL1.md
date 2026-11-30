# EXP-PL1 - pilot: the player's side of historical Sekigahara

**Status:** done (2026-11-30).

**Question:** does the set-up work end to end, how large is the spread, and how many runs does the main
comparison need?

**Set-up (scenario SEKIP):** the game's historical battle Sekigahara, unchanged (the game fixes map, armies and
deployment). We command the human player's army only (`--side player`: alliance 1, army 1, Ishida Mitsunari,
20 units, 2880 men). Its allied armies stay with the game and the battle script: Shimazu (army 2, 3 units) holds
back all battle; Kobayakawa (army 3, 7 units) is removed by the script at about 365 s in every run (his
defection). The enemy (Tokugawa, alliance 2: Ieyasu's army of 20 units and a second Kobayakawa army of 7, 4200
men) is the game's own battle AI. If the battle lasts about 16 minutes the script adds a reinforcement to our army
(Otani Yoshitsugu, 200 ashigaru; seen once, at 977 s, in main run 20261130-153926). The author starts the battle and does not
command. Code 40a6543 (after the fix of game-AI orders re-sent every tick; run 20261130-123806 had that fault and
is excluded).

Conditions: **B0** `--side player --commander none` (the player's army handed to one game-AI planner) and **L1**
`--side player --commander general --no-delegation` (Claude Sonnet via Claude Code, effort low), alternated.

**Results:**

| Run | Condition | Length | Enemy men still fighting | Enemy casualties | Enemy units lost | Strength difference |
|---|---|---|---|---|---|---|
| 20261130-124610 | B0 | 722 s | 49% | 1864 | 12 | -0.49 |
| 20261130-125515 | L1 | 798 s | 25% | 2403 | 19 | -0.25 |
| 20261130-130316 | B0 | 384 s | 72% | 1145 | 5 | -0.72 |
| 20261130-130857 | L1 | 668 s | 31% | 2237 | 16 | -0.31 |
| 20261130-132306 | B0 | 390 s | 83% | 698 | 3 | -0.83 |
| 20261130-132922 | L1 | 636 s | 27% | 2552 | 17 | -0.27 |

All six battles were lost (the player's army ends with no men fighting). Strength difference (own minus enemy
share of starting men still fighting): B0 median -0.72 (range -0.83 to -0.49), L1 median -0.27 (-0.31 to -0.25);
the groups do not overlap; exact Mann-Whitney p = 0.10, the smallest possible with 3 + 3. L1 cost $3.18-3.99 per
battle (26-33 plans), no failed plans, no usage-limit hits. In two of three L1 runs the general drove an enemy
general (the enemy Kobayakawa; once also Ieyasu) down to one man; B0 never engaged that army.

**Decisions for the main runs:**

- **Primary outcome for SEKIP is the strength difference**, not the win rate: every run of both conditions is a
  loss, so the win rate cannot separate them (fixed before the main runs).
- **Runs:** with complete separation, 5 + 5 gives an exact p of 0.008; with the planned comparisons (B0-L1,
  L1-B1, L1-L1d) under Holm, **8 runs per condition** leave room for overlap. B0 varies most (384-722 s), L1
  little.
- **Budget:** about $3.5 API-equivalent per L1 / L1d run; 16 such runs about $56, several 5-hour sessions.

**Caveats:** one scenario, three runs per arm; the first B0 run was excluded for a code fault; the summary files
were not saved (the server was restarted before the battle-end message); results come from the last recorded
state.

Main runs continue in [EXP-M-SEKIP](EXP-M-SEKIP.md).

**Paper role:** Methods (pilot, outcome choice, sample size); first evidence for RQ2.
