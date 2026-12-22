# Results

Where every result lives and how it is produced. Recordings never go into git (they are the game's state as
recorded by our bridge, but they are large and tied to the author's machine); derived tables and figures are
committed only when frozen for the manuscript.

| Artifact | Where | Produced by |
|---|---|---|
| Battle stream (state every 0.5 s, events, applied orders) | `runtime/battle-<id>.jsonl` | the bridge, in game |
| Plans (report sent, raw and validated plan, latency, tokens, cost, problems) | `runtime/plans-<id>.jsonl` | the server |
| Failed plans | `runtime/failures-<id>.jsonl` | the server |
| Orders sent | `runtime/orders-<id>.jsonl` | the server |
| Run metadata (commander, opponent, condition, model settings, commit) | `runtime/meta-<id>.json` | the server, at battle start |
| Per-battle summary | `runtime/summary-<id>.json` | the server at battle end (or next battle start); `s2ai/summary.py` |
| All battles in one table | `runtime/battles.csv` | `python -m s2ai.summary` |
| Figures | `research/figures/*.svg, *.png` | `research/figures.py` |
| Condition tables with intervals and tests | `research/tables/` *(planned)* | `research/analyze.py` *(planned)* |
| Engine log of the bridge | `runtime/bridge.log` | the bridge |

## Frozen result sets

`research/study-v1/`: the study battles' meta, summaries, speed records, plans (reports without the game's unit
statistics), the general's lessons and the derived tables, written by `tools/export_study.py`. The paper's
figures render from it with `S2AI_RUNTIME=research/study-v1` (see its [README](study-v1/README.md)). Tag the
commit that contains it `study-v1`.
