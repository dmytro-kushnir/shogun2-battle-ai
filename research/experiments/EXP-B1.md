# EXP-B1 - what does the LLM add over a script on the same primitives?

**Status:** planned (the scripted general is not built yet).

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

**Reading the result:** L1 = B1 means the primitives do the work and the model only picks among them; L1 > B1
shows where the model adds value (adaptation, unusual set-ups, an opponent that changes tactics), to be
traced with case studies.

**Paper role:** RQ2 extended (B0 vs B1 vs L1), the main table of the study.
