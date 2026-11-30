# EXP-M-SEKIP - main runs: the player's side of historical Sekigahara

**Status:** running (started 2026-11-30).

**Question (RQ2):** on the same scenario and primitives, how much stronger is the LLM general than the game's own
AI commanding the same army?

**Set-up:** as the pilot [EXP-PL1](EXP-PL1.md) (scenario SEKIP; the pilot runs count). Conditions alternated:
**B0** `--side player --commander none --condition B0-SEKIP`, **L1** `--side player --commander general
--no-delegation --condition L1-SEKIP`; **B1** `--side player --commander script --condition B1-SEKIP` (scripted general, [EXP-B1](EXP-B1.md)) and **L1d** (with
delegation). Target **8 runs per condition**.

**Primary outcome:** strength difference = own minus enemy share of starting men still fighting at the end
(fixed after the pilot, before these runs). Tests: exact Mann-Whitney, Holm over the planned comparisons
(B0-L1, L1-B1, L1-L1d). Table: `python research/analyze.py --scenario SEKIP --by condition`.

## Runs

| Run | Condition | Code | Length | Enemy men still fighting | Strength difference | Plans | $ API-equiv | Note |
|---|---|---|---|---|---|---|---|---|
| 20261130-124610 | B0 | 40a6543 | 722 s | 49% | -0.49 | - | - | pilot |
| 20261130-125515 | L1 | 40a6543 | 798 s | 25% | -0.25 | 33 | 3.99 | pilot |
| 20261130-130316 | B0 | 40a6543 | 384 s | 72% | -0.72 | - | - | pilot |
| 20261130-130857 | L1 | 40a6543 | 668 s | 31% | -0.31 | 28 | 3.18 | pilot |
| 20261130-132306 | B0 | 40a6543 | 390 s | 83% | -0.83 | - | - | pilot |
| 20261130-132922 | L1 | 40a6543 | 636 s | 27% | -0.27 | 26 | 3.26 | pilot |
| 20261130-153149 | B0 | df03622 | 546 s | 68% | -0.68 | - | - | |
| 20261130-153926 | L1 | df03622 | 980 s | 7% | -0.07 | 44 | 5.08 | near-even: the enemy kept Ieyasu (40 men) and two naginata units; ours all routing; both sides under 10%, so the summary says "left unfinished" |
| 20261130-160731 | B1 | 0268e5a | 833 s | 27% | -0.27 | 82 | 0 | first B1 run: line until 74 s, then attack; 1 rally |
| 20261130-163645 | B1 | 05826a0 | 601 s | 53% | -0.53 | 60 | 0 | line until 72 s, then attack |
| 20261130-164344 | B0 | 05826a0 | 578 s | 74% | -0.74 | - | - | |
| 20261130-165125 | L1 | 05826a0 | 670 s | 27% | -0.27 | 29 | 3.94 | |
| 20261130-170343 | B1 | aa1e92f | 500 s | 67% | -0.67 | 43 | 0 | |
| 20261130-170954 | L1 | aa1e92f | 794 s | 12% | -0.12 | 37 | 4.54 | |
| 20261130-172054 | B1 | c3ccdce | 952 s | 17% | -0.17 | 93 | 0 | best B1 so far |
| 20261130-172829 | B0 | 939e553 | 400 s | 73% | -0.73 | - | - | |
| 20261130-173356 | L1 | 939e553 | 713 s | 0% | **+0.24** | 31 | 3.96 | **WON**: every enemy unit left routing, Ieyasu routed at 703 s; 24% of our men still fighting |

**Running tally (B0 6, B1 4, L1 7):** B0 median -0.73 (range -0.83 to -0.49); B1 median -0.40 (-0.67 to
-0.17); L1 median -0.25 (-0.31 to +0.24, one win). Exact Mann-Whitney, Holm over the three comparisons: L1 vs B0
p = 0.004, B1 vs B0 p = 0.076, L1 vs B1 p = 0.11 (raw 0.001, 0.038, 0.11). Code changes during the series
(be4812a, 05826a0: probe handlers and comments; aa1e92f: summary writing; 939e553: memory, off unless --memory)
leave the three conditions' behaviour unchanged.

**Summaries:** historical battles send no battle_end, and the server is restarted between runs, so no summary
was written for any run up to 165125; they were written afterwards from the recordings (same function). From
the next run the server writes a running summary every 30 s and a final one on exit.

**Observations so far:**

- **First win (L1, 173356):** the general killed the two raiding cavalry units and the forward matchlocks and
  swords one by one (160-300 s) while the enemy arrived piecemeal. He was ahead by 360-420 s (68% vs 38%) and
  held on through the late waves until Ieyasu routed. The plays that worked are the ones the lessons of the
  offline L1m preview name (EXP-L1m).

- The allied Kobayakawa army is removed by the battle script at about 365 s in every run that lasts that long.
- L1 battles last longer (636-980 s vs 384-722 s) and cost more as they do: the 980 s run took 44 plans, $5.08.
- **Using the uncommanded ally (run 153926, noticed by the author):** at 644 s, with 57 men left, the general
  pulled his remnant back west "to the allies" (Shimazu's cavalry). He held there "behind the allied cavalry"
  and planned "When the enemy hits the allies, charge the flank of 20013 or 20008". When Shimazu engaged
  (745 s), our cavalry hit the flanks of the units fighting him. Over the next 90 s, 20008, 20013, 20024 and
  20027 broke. Caveat: Shimazu also fights in other runs once the enemy reaches him (B0 124610 and 153149,
  L1 125515; untouched in four runs). The new part is that L1 timed its own attacks to his engagement.
  Example for the qualitative section (emergent use of an allied army the general cannot command).
- In the 980 s run the general fought on alone at the end, hunting shattered units and avoiding fresh naginata
  (notes kept: "Keep clear of naginata 20022/20023").

**Paper role:** main table B0 vs L1 (later B1, L1d) for RQ2.
