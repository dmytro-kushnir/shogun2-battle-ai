# EXP-D001 - development log, phase 2 (sieges, delegation, formations)

**Status:** done (2026-11-13 to 2026-11-23).

**Question:** can the general attack castles, handle reinforcements, delegate to the game's own AI and survive
a cavalry army; and how does it fail when it does not?

**What we did:** 48 recorded battles, 35 of them with the LLM general (Claude Sonnet via Claude Code, effort
low) against the author: 19 siege attacks, 1 siege defence, 15 field battles (custom and campaign). As in
EXP-D000 the code changed between almost every battle; each fix names the battle that motivated it.

**Conclusion (recorded):**

- Outcomes against the author: 10 won, 24 lost, 1 left unfinished. Siege attacks 6 won / 13 lost; field
  battles 4 won / 10 lost / 1 unfinished. Results are inferred from the last state when no `battle_end` arrived.
- 1258 plans: model time per plan median 4.3 s, 90th percentile 6.2 s (EXP-D000: 4.1 / 5.9 s). Per battle:
  median 24 plans, median API-equivalent cost $1.88 (max $6.74); all 35 battles $84.
- Engine capabilities confirmed in game: attackers climb walls (`climb_building`), cavalry dismounts through
  `perform_special_ability("dismount")` and then climbs as infantry, several game-AI planners per alliance
  (one per group) with `capture_settlement()`, `attack_unit` and `defend_position` on a group planner.
- Case studies C8-C16 in [research_analysis.md](../research_analysis.md#development-phase-2-case-studies).

**Caveats:** not a result about strength (varying code, armies and opponent; the opponent was the author, who
knows the general's habits and played to test specific weaknesses, e.g. six heavy cavalry units against
spears). The win rate is lower than in EXP-D000 mostly because sieges were added and the author chose hard
set-ups; it says nothing about the system getting worse.

**Paper role:** system section (sieges, delegation, formations), RQ5 case studies, RQ1 descriptive numbers
labelled as development-phase.

**Key artifacts:** `runtime/battle-*`, `plans-*`, `summary-*` for 20261113-* to 20261123-153457; git history
from 9449f6b to b1c00fa.

**See also:** [EXP-D000](EXP-D000.md), [research_analysis.md](../research_analysis.md).
