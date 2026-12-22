"""Figures for the first manuscript that figures.py and analyze.py do not draw.

    .venv\\Scripts\\python research\\paper_figures.py [--out DIR]

- fig-architecture: the system (game, bridge, server, LLM) and its two time scales (drawn, no data).
- fig-latency: model time per plan and battle time from report to orders, study runs only.
- fig-duel: strength difference per duel (Claude vs the scripted general) and the control (script vs script).

Reads runtime/meta-*.json, summary-*.json and plans-*.jsonl; nothing from the game's files.
"""
from __future__ import annotations

import os
import argparse
import json
import statistics as st
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = Path(os.environ.get("S2AI_RUNTIME", ROOT / "runtime"))  # S2AI_RUNTIME=research/study-v1: released data
INK, MUTED, GRID = "#1f2328", "#6b6f76", "#d9dce1"
BLUE, BLUE_LIGHT, RED = "#2e6fd1", "#cfe0f7", "#c0392b"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": MUTED,
                     "axes.labelcolor": INK, "xtick.color": MUTED, "ytick.color": MUTED})


def _metas() -> dict[str, dict]:
    out = {}
    for p in sorted(RUNTIME.glob("meta-*.json")):
        m = json.loads(p.read_text(encoding="utf-8"))
        if not m.get("exclude"):
            out[p.stem[5:]] = m
    return out


def _summary(bid: str) -> dict | None:
    p = RUNTIME / f"summary-{bid}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def fig_architecture(out: Path) -> None:
    fig, ax = plt.subplots(figsize=(7.2, 3.3))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 46)
    ax.axis("off")

    def box(x, y, w, h, title, lines, fill="#ffffff", edge=MUTED):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.4,rounding_size=1.2", fc=fill, ec=edge,
                                    lw=1.0))
        ax.text(x + w / 2, y + h - 2.4, title, ha="center", va="top", fontsize=8.5, fontweight="bold", color=INK)
        ax.text(x + w / 2, y + h - 6.6, "\n".join(lines), ha="center", va="top", fontsize=7, color=INK,
                linespacing=1.35)

    def arrow(x0, y0, x1, y1, label="", dy=1.4, color=INK, style="-|>"):
        ax.add_patch(FancyArrowPatch((x0, y0), (x1, y1), arrowstyle=style, mutation_scale=9, lw=1.0, color=color))
        if label:
            ax.text((x0 + x1) / 2, (y0 + y1) / 2 + dy, label, ha="center", va="bottom", fontsize=6.8, color=MUTED)

    box(1, 6, 23, 34, "Game (SHOGUN 2)", ["battle engine", "", "Lua bridge", "(battle-script API)", "state every 0.5 s",
                                          "orders -> unit controllers", "", "in-memory patch:",
                                          "every battle loads", "the script"], fill="#f6f7f9")
    box(36, 6, 27, 34, "Server (Python)", ["report: state -> text", "(unit stats, matchups, terrain)", "",
                                          "plan validator (JSON schema)", "", "executor, every 0.5 s:",
                                          "lines, retargeting, charge and", "pull back, missile spacing,",
                                          "abilities, rally"], fill=BLUE_LIGHT, edge=BLUE)
    box(77, 18, 22, 22, "LLM general", ["Claude Sonnet", "(Claude Code CLI)", "", "plan every 4-30 s",
                                        "intent, groups, tasks,", "targets, next plan time"], fill="#ffffff")
    arrow(24.8, 30, 35.2, 30, "state")
    arrow(35.2, 16, 24.8, 16, "unit orders")
    arrow(63.8, 34, 76.2, 34, "battle report")
    arrow(76.2, 24, 63.8, 24, "plan (JSON)")
    ax.text(49.5, 2.2, "fast loop: 0.5 s, deterministic", ha="center", fontsize=7.5, color=BLUE, fontweight="bold")
    ax.text(88, 13.5, "slow loop: ~20 s of battle\ntime between plans", ha="center", fontsize=7.5, color=INK,
            fontweight="bold")
    fig.savefig(out / "fig-architecture.png", dpi=300, bbox_inches="tight")
    fig.savefig(out / "fig-architecture.svg", bbox_inches="tight")
    plt.close(fig)


def study_plans() -> dict[str, list[dict]]:
    """Plans of the study's LLM runs (conditions L1, L1m, DUEL-A, DUEL-B and DUEL-Bm; runs marked with a note are outside a series)."""
    keep = ("L1-SEKIP", "L1m-SEKIP", "DUEL-A", "DUEL-B", "DUEL-Bm")
    out: dict[str, list[dict]] = {}
    for bid, m in _metas().items():
        if m.get("condition") in keep and m.get("commander") == "general" and not (m.get("condition") == "DUEL-Bm" and m.get("note")):
            p = RUNTIME / f"plans-{bid}.jsonl"
            if p.exists():
                out[bid] = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line]
    return out


def fig_latency(out: Path) -> dict:
    rows = [r for plans in study_plans().values() for r in plans]
    model = [r["info"].get("seconds", 0.0) for r in rows]
    lag = [r["t"] - r["asked_t"] for r in rows]
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.6), sharey=True)
    top = 0.0
    for ax, xs, title in ((axes[0], model, "model time per plan (s)"),
                          (axes[1], lag, "battle time from report to orders (s)")):
        hi = sorted(xs)[int(0.99 * len(xs))]
        counts, _, _ = ax.hist([x for x in xs if x <= hi], bins=30, color=BLUE, edgecolor="white", linewidth=0.6)
        top = max(top, max(counts))
        ax.axvline(st.median(xs), color=INK, lw=1.2)
        ax.set_xlabel(title)
        ax.grid(axis="y", color=GRID, lw=0.6)
        ax.set_axisbelow(True)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
    axes[0].set_ylabel("plans")
    axes[0].set_ylim(0, top * 1.2)  # shared y: room above the tallest bar of either panel for the median labels
    for ax, xs in ((axes[0], model), (axes[1], lag)):
        ax.text(st.median(xs), top * 1.06, f" median {st.median(xs):.1f} s", fontsize=7.5, color=INK, va="bottom",
                bbox=dict(fc="white", ec="none", pad=0.6))
    fig.tight_layout()
    fig.savefig(out / "fig-latency.png", dpi=300, bbox_inches="tight")
    fig.savefig(out / "fig-latency.svg", bbox_inches="tight")
    plt.close(fig)
    q = lambda xs, f: sorted(xs)[int(f * len(xs))]  # noqa: E731
    return {"plans": len(rows), "model_median": st.median(model), "model_p90": q(model, 0.9),
            "lag_median": st.median(lag), "lag_p90": q(lag, 0.9)}


def duel_rows() -> list[dict]:
    """One row per duel; diff is from the side of alliance `side` (the LLM's alliance in DUEL-A/B; both sides of a
    mirror DUEL-SS run appear, one row each, diff mirrored)."""
    rows = []
    for bid, m in _metas().items():
        c = m.get("condition", "")
        if not c.startswith("DUEL") or c == "DUEL-SSx":  # the role-swap control is reported on its own
            continue
        s = _summary(bid)
        if not s:
            continue
        diff = s["ai"]["fighting_share"] - s["player"]["fighting_share"]
        main_side = m.get("ai") or 2
        if c == "DUEL-SS":
            for side, d in ((main_side, diff), (3 - main_side, -diff)):
                rows.append({"battle": bid, "condition": c, "side": side, "diff": d})
        else:
            rows.append({"battle": bid, "condition": c, "side": main_side, "diff": diff})
    return rows


def fig_duel(out: Path) -> None:
    """Side-matched duels: per alliance, the scripted general in the mirror control and the LLM general."""
    rows = duel_rows()
    groups = [("DUEL-SS", 2, "script, south (alliance 2)\nmirror control", MUTED),
              ("DUEL-A", 2, "LLM, south (alliance 2)", RED),
              ("DUEL-SS", 1, "script, north (alliance 1)\nmirror control", MUTED),
              ("DUEL-B", 1, "LLM, north (alliance 1)", RED)]
    fig, ax = plt.subplots(figsize=(7.2, 3.2))
    n = len(groups)
    for i, (cond, side, label, color) in enumerate(groups):
        ds = sorted(r["diff"] for r in rows if r["condition"] == cond and r["side"] == side)
        if not ds:
            continue
        y = n - 1 - i
        jitter = [((k % 3) - 1) * 0.09 for k in range(len(ds))]
        ax.scatter(ds, [y + j for j in jitter], s=30, color=color, edgecolor="white", linewidth=0.8, zorder=3)
        med = st.median(ds)
        ax.plot([med, med], [y - 0.28, y + 0.28], color=INK, lw=2, zorder=4)
        wins = sum(d > 0 for d in ds)
        ax.text(1.02, y, f"{wins} of {len(ds)} won, median {med:+.2f}", transform=ax.get_yaxis_transform(),
                va="center", fontsize=7.5, color=INK)
    ax.axhline(1.5, color=GRID, lw=1)
    ax.axvline(0, color=MUTED, lw=1)
    ax.set_yticks(range(n))
    ax.set_yticklabels([g[2] for g in reversed(groups)], fontsize=8)
    ax.set_xlabel("strength difference at the end (own minus opponent share of starting men still fighting)")
    ax.set_xlim(-1, 1)
    ax.set_ylim(-0.6, n - 0.4)
    ax.grid(axis="x", color=GRID, lw=0.6)
    ax.set_axisbelow(True)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    fig.tight_layout()
    fig.savefig(out / "fig-duel.png", dpi=300, bbox_inches="tight")
    fig.savefig(out / "fig-duel.svg", bbox_inches="tight")
    plt.close(fig)


def fig_memory_duel(out: Path) -> None:
    """DUEL-Bm: strength difference per battle of the series, with DUEL-B and the northern mirror for reference."""
    rows = duel_rows()
    metas = _metas()
    series = sorted(bid for bid, m in metas.items() if m.get("condition") == "DUEL-Bm" and not m.get("note"))
    ys = []
    for bid in series:
        s = _summary(bid)
        ys.append(s["ai"]["fighting_share"] - s["player"]["fighting_share"])
    fig, ax = plt.subplots(figsize=(7.2, 2.8))
    ref = [("DUEL-B", 1, "LLM, no memory (DUEL-B)", BLUE_LIGHT), ("DUEL-SS", 1, "script (mirror control)", GRID)]
    for k, (cond, side, label, color) in enumerate(ref):
        ds = [r["diff"] for r in rows if r["condition"] == cond and r["side"] == side]
        med = st.median(ds)
        ax.axhline(med, color=MUTED if k else RED, lw=1, ls="--" if k else ":")
        ax.text(len(ys) + 0.4, med + 0.03, f"{label}, median {med:+.2f}", va="bottom", ha="right", fontsize=7.5,
                color=INK)
    ax.plot(range(1, len(ys) + 1), ys, color=RED, lw=1.5, marker="o", ms=6, zorder=3)
    ax.axhline(0, color=MUTED, lw=0.8)
    ax.set_xticks(range(1, len(ys) + 1))
    ax.set_xlabel("battle of the series (memory starts empty before battle 1)")
    ax.set_ylabel("strength difference")
    ax.set_ylim(-0.6, 0.6)
    ax.set_xlim(0.6, len(ys) + 0.4)
    ax.grid(axis="y", color=GRID, lw=0.6)
    ax.set_axisbelow(True)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    fig.tight_layout()
    fig.savefig(out / "fig-memory-duel.png", dpi=300, bbox_inches="tight")
    fig.savefig(out / "fig-memory-duel.svg", bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "figures")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    fig_architecture(args.out)
    print("latency:", fig_latency(args.out))
    fig_duel(args.out)
    fig_memory_duel(args.out)
    print("duels:", [(r["battle"], r["condition"], r["side"], round(r["diff"], 2)) for r in duel_rows()])
    print("figures in", args.out)


if __name__ == "__main__":
    main()
