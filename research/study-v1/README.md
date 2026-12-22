# Study data, v1

The released data of the study: every battle of the conditions B0-SEKIP, B1-SEKIP, L1-SEKIP, L1m-SEKIP, DUEL-A,
DUEL-B, DUEL-Bm, DUEL-SS and DUEL-SSx (roles swapped), excluded runs included (their meta gives the reason). Written by
`tools/export_study.py` from the local `runtime/` folder; do not edit by hand.

| File | Content |
|---|---|
| `battles.csv` | one row per battle: id, condition, commander, enemy, commanded alliance, memory, commit, exclude, note |
| `meta-<id>.json` | the run's settings as the server recorded them at the start |
| `summary-<id>.json` | the outcome: strength of each side over time, result, plans, latency, cost, game speed |
| `speed-<id>.json` | measured game speed (battle seconds per wall-clock second, 5 s windows) |
| `plans-<id>.jsonl` | each plan the commander made, with timing, tokens and the battle report it answered |
| `memory-*.json` | the lessons the LLM general wrote between battles (L1m-SEKIP, DUEL-Bm) |
| `analysis.csv`, `order_check.csv` | derived tables (`research/analyze.py`, `research/order_check.py`) |
| `framing.jsonl` | the menu-framing samples (EXP-F001) |

The reports in `plans-*.jsonl` are the server's own text about the battle state. Their UNIT TYPES block, unit
statistics read from the game's database, is removed; nothing else from the game's files is included. Raw
recordings (`battle-<id>.jsonl`, about 1.3 GB) are available from the author on request.

Reproduce the paper's figures and numbers without the game:

```powershell
$env:S2AI_RUNTIME = "research/study-v1"
.\.venv\Scripts\python research\paper_figures.py
```

`research/analyze.py` and `research/order_check.py` need the raw recordings for some columns; their outputs are
included here as `analysis.csv` and `order_check.csv`.
