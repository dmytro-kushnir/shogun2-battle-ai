# EXP-F001 - menu framing: does the wording of the action list steer the general?

**Status:** planned.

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

**Needs:** a `--prompt-variant` switch in `try_general.py` (to build).

**Paper role:** RQ6 (framing), a table of choice shares per variant.
