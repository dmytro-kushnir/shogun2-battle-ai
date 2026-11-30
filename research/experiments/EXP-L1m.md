# EXP-L1m - does the general learn from its earlier battles on the same field?

**Status:** running (series started 2026-11-30, memory `SEKIP`).

**Question:** if the LLM general may write lessons after each battle and read them before the next one on the same
field, does its result improve from battle to battle, and does it end up better than L1 (no memory)?

**Why:** a human player who loses Sekigahara learns where the enemy comes from and when the allies leave. L1
starts every battle fresh. The idea came from the author after the L1 run in which the general used the
uncommanded ally as an anvil (EXP-M-SEKIP, 153926). Related work: Reflexion (Shinn et al., 2023); Voyager's
skill library (Wang et al., 2023).

**Set-up:** L1 on SEKIP plus `--memory SEKIP`:

```powershell
.\.venv\Scripts\python.exe -m s2ai.server --lan --side player --commander general --no-delegation --memory SEKIP --condition L1m-SEKIP
```

- **Before a battle:** the lessons (at most 12 short points) and an opening plan (at most 900 characters) from
  `runtime/memory-SEKIP.json` are appended to the system prompt. Before the first battle the memory is empty, so
  battle 1 of the series is an L1 battle.
- **After a battle** (on Ctrl+C, or when the next battle starts): one extra call to the same model (Sonnet, effort
  low, about $0.04) reads a debrief and rewrites the lessons and the opening plan. The debrief holds the result,
  both sides' strength every 60 s, events (generals routing, armies arriving or leaving the field), the general's
  plan intents and notes, and its previous lessons. The model writes; nothing is filtered by hand.
- Everything else as L1: report, plan schema, executor, no delegation. Each version of the memory is kept
  (`history`), so the lessons can be read back battle by battle.
- `python -m s2ai.memory debrief <battle> --memory SEKIP` repeats the debrief by hand if the server was killed
  before writing it; `python -m s2ai.memory show --memory SEKIP` prints what the next battle will read.

**Design:** one series of 8 battles in a row, memory starting empty, no other runs on that memory. Primary outcome
as in EXP-M-SEKIP (strength difference).
- **Learning:** Spearman correlation of the strength difference with the battle number (1-8). A one-sided
  permutation test of the slope.
- **Against L1:** battles 5-8 of L1m compared with the 8 L1 runs (exact Mann-Whitney).
- **Qualitative:** how the lessons change, and whether the plans follow them (e.g. "the allied Kobayakawa army
  leaves at about 365 s").

**Checked offline:** the debrief of L1 run 153926 gave 11 concrete lessons in 10 s ($0.035). Examples: "the
allied army 10024-10030 left the field at 370 s"; "the second wave arrives from the north at about 370 s"; "keep
the cavalry off the naginata". The opening plan followed from them.

**Offline preview (2026-11-30, memory `SEKIP-offline`, not used in any battle):** the debrief run in turn over
the 7 L1 battles (in the order played, about $0.03 each). After 7 battles the lessons hold a timetable of the
enemy's arrivals (raiders 20002/20003 first, forward matchlocks and swords at 160-300 s, main body at about 300 s,
second wave from the south-east at 330-380 s, naginata from the north at 450-550 s). They also note the allies
vanishing at about 370 s and what worked (swarm isolated units, keep cavalry off spears and naginata). One
lesson is new to every L1 battle: "the long grind from 540 s bled our line; keep reserves fresh for the last
arrivals". Risk seen: the last battle (the win) dominates the rewritten lessons, with its exact times; the
instructions ask to keep older lessons that still hold, and the real series will show whether that is enough.

## Runs

| # | Run | Code | Memory before | Length | Enemy men still fighting | Strength difference | Plans | $ (battle + debrief) | Note |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 20261130-174617 | ace9713 | empty (= L1) | 751 s | 25% | -0.22 | 30 | 3.98 + 0.03 | debrief not run by the server (closed before it); run by hand, 12 lessons. Since 23c9ce3 the server catches up at start |
| 2 | 20261130-180017 | 4ae7267 | 1 battle, 12 lessons | 776 s | 27% | -0.27 | 36 | 4.62 + 0.03 | debrief by the server. The first plan cites the memory ("as the opening plan says": line at x=-500). It still sent everything at Hideaki at 530 s, although lesson 7 said his rout did not end the battle (the strength fell from 48% to 20% at 540-600 s) |
| 3 | 20261130-181702 | 4b75b1e | 2 battles, 12 lessons | 1000 s | 11% | -0.11 | 46 | 5.31 + 0.03 | first plan: line at x=-500 and "keep reserve for 440s"; cavalry held back as a reserve at 234-281 s. Level until 480 s, behind at 540-660 s, ahead again at 780-840 s (28% vs 23%, then 27% vs 14%); Hideaki killed when cut off among our bows (544-610 s) |
| 4 | 20261130-182955 | 348fa21 | 3 battles, 12 lessons | 934 s | 0% | +0.02 | 50 | 5.87 + 0.03 | every enemy unit routing at the end, but ours too except one samurai unit (52 men), so the summary says "left unfinished" (both sides under 10%). ahead of the enemy from 240 s to about 700 s; Ieyasu routed at 924 s |

Battle 20261130-181025 (572 s) is not part of the series: the game recorded it, but no server was attached (no meta, plans or orders), so the game's AI commanded the army.

**Protocol deviation (after battle 4, commit below):** the debrief's strength timeline counted the starting men of the units still listed in the state only, so late in a battle it overstated both shares (battle 4 at 900 s: "yours 10% (52 men)" for 2%). The men counts were right. Fixed before the debrief of battle 5; debriefs 1-4 stay as written.

Started before the SEKIP series was complete (the author's choice). That does not touch the series: the memory is
used only with `--memory`.

**Caveats:** one series is one learning trajectory; a bad early lesson can carry on. Memory makes the general
specific to this scenario, so it is not a general ability. B0 and B1 do not learn, so the fair comparison is
L1m vs L1. Runs after the SEKIP series, so that series is not touched.

**Paper role:** RQ on adaptation across episodes (extension); qualitative section (lessons as written).
