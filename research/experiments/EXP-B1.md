# EXP-B1 - what does the LLM add over a script on the same primitives?

**Status:** built (2026-11-30, `s2ai/scripted.py`, `--commander script`); runs on SEKIP in
[EXP-M-SEKIP](EXP-M-SEKIP.md).

**Question:** with the same executor, report and actions (lines, squares, assault, delegation to the game's
AI), does the LLM general beat a short hand-written rule policy?

**Why:** during development the system gained hand-written tactics (assault rings and waves, the square,
warnings such as "general alone", prompt advice like "against a cavalry army form a square"). A win can then
come from the executor and the prompt rather than from the model. In battle 20261123-153457 the general won
with a square, but the prompt had said when to form one. Without a scripted baseline on the same primitives
we cannot tell the two apart.

**Design:** condition **B1** = a rule general with the same plan format, for example: enemy cavalry share above
ours -> all infantry in one square with the general inside, attack only enemies in contact; otherwise one line
facing the enemy centre, cavalry on the flanks, advance when the enemy stops; siege attack -> one `assault`
group with all infantry. Run B0 (the game's AI), B1 and L1 interleaved on the fixed scenarios (EXP-S001)
against the game's AI opponent.

**Built doctrine (fixed before any B1 run; constants in `s2ai/scripted.py`):** re-plan every 10 s.
(1) Enemy cavalry share of men >= 50% and >= 2x ours, with 3+ infantry: one square, fighting only what reaches
it; kept until that share falls below 25%. (2) Otherwise a line facing the enemy centre: melee infantry in the
middle, missile infantry 40 m ahead, cavalry on both flanks, the general 60 m behind. It waits until an enemy is
within 150 m or 120 s have passed, then each melee infantry unit attacks its best enemy (distance weighed by the
matchup; the executor re-targets when it breaks); missile units close to 80% of their range and shoot, stepping
back from melee; cavalry charges an enemy already fighting our infantry, else an enemy missile unit, never
spearmen; the general holds behind the line and fights only what reaches him. (3) The general rallies when one
of ours within 120 m routes; a unit in melee uses warcry / banzai / stand_firm when ready. No delegation (as L1
in the main runs). Plans go to `plans-<battle>.jsonl` in the L1 format (cost 0), so the viewer, order_check and
analyze.py treat B1 like L1.

**Reading the result:** L1 = B1 means the primitives do the work and the model only picks among them; L1 > B1
shows where the model adds value (adaptation, unusual set-ups, an opponent that changes tactics), to be
traced with case studies.

**Paper role:** RQ2 extended (B0 vs B1 vs L1), the main table of the study.
