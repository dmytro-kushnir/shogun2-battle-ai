# EXP-L1m - does the general learn from its earlier battles on the same field?

**Status:** built (2026-11-30, `s2ai/memory.py`, `--memory`); runs after the SEKIP main series (EXP-M-SEKIP).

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

**Caveats:** one series is one learning trajectory; a bad early lesson can carry on. Memory makes the general
specific to this scenario, so it is not a general ability. B0 and B1 do not learn, so the fair comparison is
L1m vs L1. Runs after the SEKIP series, so that series is not touched.

**Paper role:** RQ on adaptation across episodes (extension); qualitative section (lessons as written).
