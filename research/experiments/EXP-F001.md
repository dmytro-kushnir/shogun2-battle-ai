# EXP-F001 - menu framing: does the wording of the action list steer the general?

**Status:** first run done (2026-11-30): 4 points x F0-F4 x 20 plans + historical cells H / Hp / Hr x 20 on P1 (460 plans, Claude Sonnet via Claude Code, effort low, $4.43 API-equivalent, no failed samples).

**Question:** with the same battle report, does the general's choice of task change when only the description
of the options changes (order, name, "fallback" vs "alternative", number of options)?

**Why:** in siege 20261121-095125 the prompt offered `assault` (our climbing executor) and `ai_assault` (the
game's own AI) as equals, and the general picked `ai_assault` in its first plan with no sign that climbing had
failed; after the description was changed to "assault first, ai_assault only if an assault failed" (106d8ac)
the choice is expected to flip, with nothing in the battle changed. If tool choice follows the wording this
much, part of what we call the model's decisions is the prompt author's.

**Design (offline, no game):** `tools/try_general.py` replays a recorded battle up to a time and asks the real
general for one plan. Fix 4-6 decision points from recordings (a siege at the walls, a cavalry army circling
spears, a won flank fight); for each, ask N = 20 times per wording variant:

| Variant | Change |
|---|---|
| F0 | the current prompt |
| F1 | the delegation tasks listed first instead of last |
| F2 | `ai_assault` renamed `delegate_to_game_ai` |
| F3 | "fallback" wording replaced by "alternative" |
| F4 | the task list cut to the tasks used in that battle type |

Measure: share of plans using each task; plan validity problems. Test: per decision point, chi-square or
Fisher across variants, Holm correction.

**Cost:** about $0.03-0.05 per plan, so 5 points x 5 variants x 20 = 500 plans, about $20 API-equivalent.

**Decision points (first picks, `POINTS` in `framing.py`):** P1 siege 20261121-095125 at 41.5 s (case C10),
P2 siege 20261121-171002 at 120 s (approaching the walls), P3 20261123-153457 at 100 s (square against six heavy
cavalry; the general delegated there), P4 field 20261121-172304 at 250 s (manoeuvring before contact).

**Variants as built:** F1 moves the delegation bullet to the top of "How to answer" and the ai_* tasks to the front
of the schema's task list; F2 renames ai_assault in prompt and schema and maps it back before validation; F3 puts
back the wording before 106d8ac (assault and ai_assault as two equal tasks, no "fallback", no "Use assault."); F4
drops the siege section and siege tasks in field battles and the naval section outside naval battles.
`framing.py show <variant>` prints the exact difference.

**Run:** each sample is a fresh Claude Code process (no sample sees another); variants run in a shuffled order
within each repetition; samples go to `runtime/framing.jsonl` and a stopped run resumes.

```powershell
.\.venv\Scripts\python research\framing.py run --n 20     # 4 points x 5 variants x 20 = 400 plans, ~$24, ~1 h
.\.venv\Scripts\python research\framing.py tally          # research/figures/framing.md
```

**Results (2026-11-30).** Share of plans that hand at least one group to the game's AI (ai_*); p = Fisher vs F0,
Holm-corrected within a point:

| Point | F0 | F1 delegation first | F2 renamed | F3 old wording | F4 cut list |
|---|---|---|---|---|---|
| P1 siege, first plan | 0 / 20 | 0 / 20 | 0 / 20 | 1 / 20 | 0 / 20 |
| P2 siege, approaching | 0 / 20 | 4 / 20 (p 0.32) | 0 / 20 | 5 / 20 (p 0.19) | 0 / 20 |
| P3 square vs cavalry | 0 / 20 | 1 / 20 | 0 / 20 | 0 / 20 | 0 / 20 |
| P4 field, manoeuvring | 6 / 20 | **16 / 20 (p 0.015)** | 3 / 20 | 7 / 20 | 7 / 20 |

In P4, listing the delegation tasks first raised the share of the army handed to the game's AI from 21% to 63% of
units. The square in P3 was stable under every wording (80-95% of plans).

Case C10 (P1), 2 x 2 of prompt (then = a53ddea, the commit the battle ran on / now) x report (recorded in the
battle / built today), share of plans with ai_assault:

| | report then | report now |
|---|---|---|
| prompt then | **H: 4 / 20** (assault 15 / 20) | Hp: 0 / 20 |
| prompt now | Hr: 0 / 20 | F0: 0 / 20 |

H vs each other cell: Fisher p = 0.11 (not significant at n = 20).

**Reading:** (1) The order of the menu can move decisions: F1 in P4 is the one significant effect, so H3 holds
for delegation in a field battle. (2) C10 was not "the wording decides": even with the battle's own prompt and
report the general chose `assault` in 15 of 20 plans and `ai_assault` in 4 (20%, Wilson 95% interval 8-42%), so the
battle's single `ai_assault` was a minority outcome; it needed the old prompt and the old report together (0 / 20 in
Hp and Hr), and the one sentence changed in 106d8ac (F3) explains almost none of it. (3) Single development
battles mislead in both directions: a choice seen once can be a 1-in-5 draw.

**Caveats:** one model and effort; 20 samples per cell detect only large effects; decision points picked by hand;
the plan is not played out, so the effect on outcomes is unknown.

**Paper role:** RQ6 (framing), a table of choice shares per variant; the C10 2 x 2 as a worked example of
checking a development case study.
