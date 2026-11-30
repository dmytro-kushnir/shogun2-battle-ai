# EXP-F001 - menu framing: does the wording of the action list steer the general?

**Status:** tooling built (2026-11-30: `research/framing.py`, `try_general.py --prompt-variant`); a smoke run of 2 plans worked; the full run is not started.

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

**Paper role:** RQ6 (framing), a table of choice shares per variant.
