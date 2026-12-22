"""Tables and figures across all recorded battles, with confidence intervals and tests.

    .venv\\Scripts\\python research\\analyze.py                  # LLM-general battles, grouped by battle kind
    .venv\\Scripts\\python research\\analyze.py --by phase        # by development phase / experiment condition
    .venv\\Scripts\\python research\\analyze.py --by condition --phase D001
    .venv\\Scripts\\python research\\analyze.py --all             # also battles without plans (B0, probes)

Per battle it reads what the server recorded (summary- or battle-, plans-, meta-<id>) and adds: the battle kind
(field, siege attack, siege defence, naval), the development phase, plan latencies, the tasks the general gave its
groups, square formations, delegations to the game's AI and "general alone" warnings in the reports.

`--saved-only` keeps the battles whose end the server saw; the counts in EXP-D000 / EXP-D001 use that rule.

Writes research/figures/analysis.md (tables), analysis-*.svg/png (figures) and runtime/analysis.csv (one row per
battle); all gitignored, like the recordings they come from. Failure layers (H7) are read from
research/failure_codes.csv when it exists (columns: battle, layer, note; layer = perception, decision,
execution, engine or opponent); `--codes-template` prints the lost battles to start that file.

Statistics: win share with a Wilson 95% interval over decided battles (unfinished ones left out); medians with a
bootstrap 95% interval (2000 resamples, fixed seed); groups compared with the first group by Fisher's exact test
(wins) and Mann-Whitney U (normal approximation, ties corrected), p-values Holm-corrected within each table.
"""
from __future__ import annotations

import os
import argparse
import csv
import json
import itertools
import math
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from s2ai import report  # noqa: E402
from s2ai.summary import _jsonl, all_summaries  # noqa: E402

RUNTIME = Path(os.environ.get("S2AI_RUNTIME", ROOT / "runtime"))  # S2AI_RUNTIME=research/study-v1: released data
OUT = Path(__file__).resolve().parent / "figures"
CODES = Path(__file__).resolve().parent / "failure_codes.csv"

# Development phases by battle date (the experiment sheets in research/experiments). Later battles: "next".
PHASES = [("D000", "20261101", "20261112"), ("D001", "20261113", "20261123")]
KINDS = ["field", "siege attack", "siege defence", "naval"]
LAYERS = ["perception", "decision", "execution", "engine", "opponent"]
# The general's group tasks, folded into the families the paper discusses (fixed order = fixed colour).
TASK_FAMILY = {"move": "line", "hold": "line", "attack": "attack", "withdraw": "withdraw",
               "assault": "siege", "climb": "siege", "garrison": "siege", "attack_building": "siege",
               "occupy": "siege", "ai_assault": "game AI", "ai_attack": "game AI", "ai_defend": "game AI"}
FAMILIES = ["line", "square", "attack", "withdraw", "siege", "game AI"]
# Categorical slots in fixed order (dataviz reference palette, light mode).
SLOTS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
INK, MUTED, GRID = "#1f1f1e", "#6b6a63", "#e4e2da"
SEED, RESAMPLES = 1, 2000
EXACT_SPLITS = 20000  # Mann-Whitney exact up to this many splits (e.g. 8 vs 8 = 12870)


# ---------------------------------------------------------------- statistics

def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if not n:
        return (math.nan, math.nan)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def median(xs: list[float]) -> float:
    s = sorted(xs)
    n = len(s)
    if not n:
        return math.nan
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def quantile(xs: list[float], q: float) -> float:
    s = sorted(xs)
    if not s:
        return math.nan
    i = q * (len(s) - 1)
    lo = math.floor(i)
    return s[lo] + (s[min(lo + 1, len(s) - 1)] - s[lo]) * (i - lo)


def boot_median(xs: list[float]) -> tuple[float, float]:
    if len(xs) < 2:
        return (math.nan, math.nan)
    rng = random.Random(SEED)
    ms = sorted(median(rng.choices(xs, k=len(xs))) for _ in range(RESAMPLES))
    return (ms[int(0.025 * RESAMPLES)], ms[int(0.975 * RESAMPLES) - 1])


def fisher(a: int, b: int, c: int, d: int) -> float:
    """Two-sided Fisher exact test on [[a, b], [c, d]]."""
    r1, c1, n = a + b, a + c, a + b + c + d

    def p(x: int) -> float:
        return math.comb(c1, x) * math.comb(n - c1, r1 - x) / math.comb(n, r1)
    obs = p(a)
    return min(1.0, sum(p(x) for x in range(max(0, r1 + c1 - n), min(r1, c1) + 1) if p(x) <= obs * (1 + 1e-9)))


def mann_whitney(xs: list[float], ys: list[float]) -> float:
    """Two-sided p of Mann-Whitney U: exact (all splits of the pooled values) when there are at most EXACT_SPLITS
    of them, else the normal approximation with tie correction."""
    n1, n2 = len(xs), len(ys)
    if n1 < 2 or n2 < 2:
        return math.nan
    if math.comb(n1 + n2, n1) <= EXACT_SPLITS:
        pooled = xs + ys
        def ustat(idx: tuple[int, ...]) -> float:
            a = [pooled[i] for i in idx]
            b = [pooled[i] for i in range(n1 + n2) if i not in idx]
            return sum((x > y) + 0.5 * (x == y) for x in a for y in b)
        mid = n1 * n2 / 2
        obs = abs(ustat(tuple(range(n1))) - mid)
        splits = list(itertools.combinations(range(n1 + n2), n1))
        return sum(abs(ustat(c) - mid) >= obs - 1e-9 for c in splits) / len(splits)
    allv = sorted([(v, 0) for v in xs] + [(v, 1) for v in ys])
    ranks, ties, i = [0.0] * len(allv), 0.0, 0
    while i < len(allv):
        j = i
        while j + 1 < len(allv) and allv[j + 1][0] == allv[i][0]:
            j += 1
        for k in range(i, j + 1):
            ranks[k] = (i + j) / 2 + 1
        t = j - i + 1
        ties += t ** 3 - t
        i = j + 1
    u = sum(r for r, (_, g) in zip(ranks, allv) if g == 0) - n1 * (n1 + 1) / 2
    n = n1 + n2
    var = n1 * n2 / 12 * ((n + 1) - ties / (n * (n - 1)))
    if var <= 0:
        return 1.0
    z = (abs(u - n1 * n2 / 2) - 0.5) / math.sqrt(var)
    return min(1.0, math.erfc(max(z, 0) / math.sqrt(2)))


def holm(ps: list[float]) -> list[float]:
    idx = sorted((i for i, p in enumerate(ps) if not math.isnan(p)), key=lambda i: ps[i])
    out, run = list(ps), 0.0
    for r, i in enumerate(idx):
        run = max(run, min(1.0, ps[i] * (len(idx) - r)))
        out[i] = run
    return out


# ---------------------------------------------------------------- one row per battle

def phase_of(bid: str) -> str:
    day = bid[:8]
    return next((name for name, a, b in PHASES if a <= day <= b), "next")


def battle_kind(bid: str, row: dict) -> str:
    """From the battle_start units (ships) and the bridge's buildings message (castle owners)."""
    start = bmsg = None
    try:
        with (RUNTIME / f"battle-{bid}.jsonl").open(encoding="utf-8") as f:
            for line in f:
                if start is None and '"battle_start"' in line:
                    start = json.loads(line)
                elif bmsg is None and '"buildings"' in line[:200]:
                    bmsg = json.loads(line)
                if start is not None and bmsg is not None:
                    break
    except (OSError, ValueError):
        pass
    if start and any(u.get("ship") for u in start.get("units", [])):
        return "naval"
    if row.get("siege") in ("attack", "defend"):
        return "siege attack" if row["siege"] == "attack" else "siege defence"
    if "siege" in row:  # recorded by the server: "" = no castle
        return "field"
    side = report.siege_side(report.fortifications(report.buildings_from_message(bmsg)), row.get("ai_alliance") or 2)
    return {"attack": "siege attack", "defend": "siege defence"}.get(side, "field")


def plan_facts(bid: str) -> dict:
    plans = [p for p in _jsonl(RUNTIME / f"plans-{bid}.jsonl") if "plan" in p]
    fam: Counter = Counter()
    for p in plans:
        for g in (p.get("plan") or {}).get("groups") or []:
            f = "square" if g.get("formation") == "square" else TASK_FAMILY.get(g.get("task"), "line")
            fam[f] += 1
    return {
        "plan_s": [p["info"]["seconds"] for p in plans if (p.get("info") or {}).get("seconds")],
        "families": fam,
        "danger_reports": sum(1 for p in plans if "DANGER: your general" in (p.get("report") or "")),
        "plans_delegating": sum(1 for p in plans if any(str(g.get("task", "")).startswith("ai_")
                                                         for g in (p.get("plan") or {}).get("groups") or [])),
    }


def load(include_all: bool, saved_only: bool = False) -> list[dict]:
    rows = []
    for r in all_summaries(RUNTIME):
        bid = r["battle"]
        try:
            meta = json.loads((RUNTIME / f"meta-{bid}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        if meta.get("exclude") and not include_all:  # a run marked invalid (its meta says why, under "note")
            continue
        labelled = bool(r.get("condition"))  # a research run (B0 has no plans but belongs in the table)
        if not include_all and not labelled and (not r.get("plans") or r.get("commander") not in ("general", "")):
            continue
        saved = (RUNTIME / f"summary-{bid}.json").exists()
        if saved_only and not saved:
            continue
        r = {**r, **plan_facts(bid), "saved": saved, "kind": battle_kind(bid, r), "phase": phase_of(bid),
             "group_condition": r.get("condition") or "(none)"}
        res = r.get("result", "")
        r["outcome"] = "won" if res.startswith("won") else "lost" if res.startswith("lost") else "unfinished"
        rows.append(r)
    return rows


# ---------------------------------------------------------------- tables

def fmt(v: float, digits: int = 1, pct: bool = False) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "-"
    return f"{v:.0%}" if pct else f"{v:.{digits}f}"


def ci(lo: float, hi: float, digits: int = 1, pct: bool = False) -> str:
    return f"[{fmt(lo, digits, pct)}, {fmt(hi, digits, pct)}]"


def pv(p: float) -> str:
    return "-" if math.isnan(p) else "<0.001" if p < 0.001 else f"{p:.3f}"


def groups_of(rows: list[dict], by: str) -> dict[str, list[dict]]:
    key = {"kind": "kind", "phase": "phase", "condition": "group_condition", "opponent": "opponent",
           "commander": "commander"}[by]
    out: dict[str, list[dict]] = {}
    order = KINDS if by == "kind" else None
    for r in sorted(rows, key=lambda r: (order.index(r[key]) if order and r[key] in order else 99, str(r[key]))):
        out.setdefault(str(r[key]), []).append(r)
    return out


def strength_diff(r: dict) -> float:
    """Secondary outcome (methodology section 5): own minus opponent share of starting men still fighting."""
    return round(r["ai"]["fighting_share"] - r["player"]["fighting_share"], 3)


def table_outcomes(groups: dict[str, list[dict]]) -> list[str]:
    head = ("| group | battles | won / lost / unfinished | win share [95% CI] | AI men left, median [CI] "
            "| enemy men left, median [CI] | strength difference, median [CI] "
            "| kill ratio, median [CI] | plans, median | $ per battle, median [CI] | $ total |")
    out = [head, "|" + "---|" * 11]
    for name, rs in groups.items():
        c = Counter(r["outcome"] for r in rs)
        dec = c["won"] + c["lost"]
        share = c["won"] / dec if dec else math.nan
        left = [r["ai"]["fighting_share"] for r in rs]
        eleft = [r["player"]["fighting_share"] for r in rs]
        diff = [strength_diff(r) for r in rs]
        kr = [r["loss_ratio"] for r in rs if r.get("loss_ratio") is not None]
        usd = [r.get("api_equiv_usd") or 0 for r in rs]
        out.append(f"| {name} | {len(rs)} | {c['won']} / {c['lost']} / {c['unfinished']} | "
                   f"{fmt(share, pct=True)} {ci(*wilson(c['won'], dec), pct=True)} | "
                   f"{fmt(median(left), pct=True)} {ci(*boot_median(left), pct=True)} | "
                   f"{fmt(median(eleft), pct=True)} {ci(*boot_median(eleft), pct=True)} | "
                   f"{fmt(median(diff), 2)} {ci(*boot_median(diff), 2)} | "
                   f"{fmt(median(kr), 2)} {ci(*boot_median(kr), 2)} | {fmt(median([r['plans'] for r in rs]), 0)} | "
                   f"{fmt(median(usd), 2)} {ci(*boot_median(usd), 2)} | {sum(usd):.0f} |")
    return out


def table_tests(groups: dict[str, list[dict]]) -> list[str]:
    names = list(groups)
    if len(names) < 2:
        return []
    ref = groups[names[0]]
    rw = sum(r["outcome"] == "won" for r in ref)
    rl = sum(r["outcome"] == "lost" for r in ref)
    rows, pw, pk, pd = [], [], [], []
    for n in names[1:]:
        g = groups[n]
        w, lo = sum(r["outcome"] == "won" for r in g), sum(r["outcome"] == "lost" for r in g)
        pw.append(fisher(w, lo, rw, rl) if (w + lo) and (rw + rl) else math.nan)
        pk.append(mann_whitney([r["ai"]["fighting_share"] for r in g], [r["ai"]["fighting_share"] for r in ref]))
        pd.append(mann_whitney([strength_diff(r) for r in g], [strength_diff(r) for r in ref]))
        rows.append(n)
    pw, pk, pd = holm(pw), holm(pk), holm(pd)
    out = [f"Compared with **{names[0]}** (Holm-corrected within each column; Mann-Whitney exact for small groups):",
           "", "| group | wins: Fisher p | AI men left: Mann-Whitney p | strength difference: Mann-Whitney p |",
           "|---|---|---|---|"]
    out += [f"| {n} | {pv(a)} | {pv(b)} | {pv(c)} |" for n, a, b, c in zip(rows, pw, pk, pd)]
    return out


def table_plans(groups: dict[str, list[dict]]) -> list[str]:
    out = ["| group | plans | latency median [CI] s | p90 s | " + " | ".join(FAMILIES) +
           " | plans delegating | reports with DANGER |", "|" + "---|" * (6 + len(FAMILIES))]
    for name, rs in groups.items():
        lat = [s for r in rs for s in r["plan_s"]]
        fam: Counter = sum((r["families"] for r in rs), Counter())
        tot = sum(fam.values()) or 1
        n = sum(r["plans"] for r in rs)
        out.append(f"| {name} | {n} | {fmt(median(lat))} {ci(*boot_median(lat))} | {fmt(quantile(lat, 0.9))} | " +
                   " | ".join(fmt(fam[f] / tot, pct=True) for f in FAMILIES) +
                   f" | {sum(r['plans_delegating'] for r in rs)} | {sum(r['danger_reports'] for r in rs)} |")
    out += ["", "Task columns: share of group assignments over all plans (a plan has several groups)."]
    return out


def read_codes() -> dict[str, dict]:
    try:
        with CODES.open(encoding="utf-8") as f:
            return {r["battle"]: r for r in csv.DictReader(f) if r.get("battle")}
    except OSError:
        return {}


def table_layers(rows: list[dict], codes: dict[str, dict]) -> list[str]:
    lost = [r for r in rows if r["outcome"] == "lost"]
    if not codes or not lost:
        return []
    c = Counter((codes.get(r["battle"]) or {}).get("layer", "") or "(not coded)" for r in lost)
    out = ["| layer | lost battles | share [95% CI] |", "|---|---|---|"]
    for k in LAYERS + ["(not coded)"]:
        if c[k]:
            out.append(f"| {k} | {c[k]} | {fmt(c[k] / len(lost), pct=True)} {ci(*wilson(c[k], len(lost)), pct=True)} |")
    return out


# ---------------------------------------------------------------- figures

def style(ax) -> None:
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["left", "bottom"]].set_color(MUTED)
    ax.tick_params(colors=MUTED, labelsize=8)
    ax.grid(axis="x", color=GRID, lw=0.6)
    ax.set_axisbelow(True)


def save(fig, name: str) -> None:
    OUT.mkdir(exist_ok=True)
    for ext in ("svg", "png"):
        fig.savefig(OUT / f"analysis-{name}.{ext}", dpi=200, bbox_inches="tight")
    plt.close(fig)
    print(OUT / f"analysis-{name}.svg")


def fig_outcomes(groups: dict[str, list[dict]], by: str):
    names = list(groups)
    fig, ax = plt.subplots(figsize=(6, 0.5 + 0.45 * len(names)))
    for i, n in enumerate(names):
        c = Counter(r["outcome"] for r in groups[n])
        dec = c["won"] + c["lost"]
        if not dec:
            continue
        p, (lo, hi) = c["won"] / dec, wilson(c["won"], dec)
        ax.plot([lo, hi], [i, i], color=SLOTS[0], lw=2, solid_capstyle="round")
        ax.plot(p, i, "o", color=SLOTS[0], ms=8, mec="white", mew=2)
        ax.text(1.02, i, f"{c['won']}/{dec}", va="center", fontsize=8, color=MUTED, transform=ax.get_yaxis_transform())
    ax.set_yticks(range(len(names)), names, fontsize=8, color=INK)
    ax.invert_yaxis()
    ax.set_xlim(0, 1)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.set_xlabel("battles won (of decided), 95% Wilson interval", fontsize=8, color=MUTED)
    ax.set_title(f"Win share by {by}", fontsize=9, loc="left", color=INK)
    style(ax)
    fig.tight_layout()
    return fig


def fig_strength(groups: dict[str, list[dict]], by: str):
    """Every battle's strength difference (own minus enemy share of starting men still fighting) per group, with the
    median and its bootstrap interval: the primary outcome where (almost) every battle is lost (SEKIP)."""
    names = list(groups)
    fig, ax = plt.subplots(figsize=(6, 0.7 + 0.5 * len(names)))
    ax.axvline(0, color=MUTED, lw=1)
    for i, n in enumerate(names):
        vals = [strength_diff(r) for r in groups[n]]
        if not vals:
            continue
        lo, hi = boot_median(vals)
        ax.plot([lo, hi], [i, i], color=SLOTS[0], lw=6, alpha=0.25, solid_capstyle="round")
        for k, (v, r) in enumerate(sorted(zip(vals, groups[n]), key=lambda x: x[0])):
            jitter = ((k % 3) - 1) * 0.12
            won = r["outcome"] == "won"
            ax.plot(v, i + jitter, linestyle="none", marker="*" if won else "o", ms=14 if won else 6,
                    color=SLOTS[0], mec=INK if won else "white", mew=0.8 if won else 1.5, alpha=0.9)
        med = median(vals)
        ax.plot([med, med], [i - 0.3, i + 0.3], color=INK, lw=2)
        ax.text(1.02, i, f"{med:+.2f}", va="center", fontsize=8, color=INK, transform=ax.get_yaxis_transform())
    shown = [n.rsplit("-", 1)[0] if n.endswith(("-SEKIP", "-SEKI")) else n for n in names]  # B0-SEKIP -> B0
    ax.set_yticks(range(len(names)), shown, fontsize=8, color=INK)
    ax.invert_yaxis()
    ax.set_xlabel("strength difference at the end: own minus enemy share of starting men still fighting "
                  "(dot = battle, star = won, bar = median, band = 95% CI)", fontsize=7, color=MUTED)
    style(ax)
    ax.grid(axis="x", color=GRID, lw=0.6)
    fig.tight_layout()
    return fig


def fig_latency(rows: list[dict]):
    lat = [s for r in rows for s in r["plan_s"]]
    fig, ax = plt.subplots(figsize=(6, 2.8))
    top = math.ceil(max(10.0, quantile(lat, 0.995))) if lat else 10.0
    ax.hist([min(s, top) for s in lat], bins=2 * top, range=(0, top), color=SLOTS[0], rwidth=0.85)
    for q, label, y in ((0.5, "median", 0.97), (0.9, "p90", 0.85)):
        v = quantile(lat, q)
        ax.axvline(v, color=INK, lw=1, ls="--" if q == 0.9 else "-")
        ax.text(v, y, f" {label} {v:.1f} s", fontsize=8, color=INK, va="top", transform=ax.get_xaxis_transform())
    ax.set_xlabel("model time per plan (s)", fontsize=8, color=MUTED)
    ax.set_ylabel("plans", fontsize=8, color=MUTED)
    ax.set_title(f"Plan latency, {len(lat)} plans in {len(rows)} battles", fontsize=9, loc="left", color=INK)
    style(ax)
    ax.grid(axis="y", color=GRID, lw=0.6)
    fig.tight_layout()
    return fig


def fig_cost(rows: list[dict]):
    fig, ax = plt.subplots(figsize=(6, 3.2))
    for i, k in enumerate(KINDS):
        rs = [r for r in rows if r["kind"] == k]
        if rs:
            ax.scatter([r["duration_s"] / 60 for r in rs], [r.get("api_equiv_usd") or 0 for r in rs], s=40,
                       color=SLOTS[i], edgecolor="white", lw=1.5, label=f"{k} ({len(rs)})", zorder=3)
    ax.set_xlabel("battle length (min)", fontsize=8, color=MUTED)
    ax.set_ylabel("API-equivalent cost ($)", fontsize=8, color=MUTED)
    ax.set_title("Cost per battle against its length", fontsize=9, loc="left", color=INK)
    ax.legend(fontsize=8, frameon=False)
    style(ax)
    ax.grid(axis="y", color=GRID, lw=0.6)
    fig.tight_layout()
    return fig


def fig_tasks(groups: dict[str, list[dict]], by: str):
    names = list(groups)
    fig, ax = plt.subplots(figsize=(7, 0.8 + 0.45 * len(names)))
    for i, n in enumerate(names):
        fam: Counter = sum((r["families"] for r in groups[n]), Counter())
        tot = sum(fam.values())
        left = 0.0
        for j, f in enumerate(FAMILIES):
            w = fam[f] / tot if tot else 0
            if w:
                ax.barh(i, w, left=left, height=0.6, color=SLOTS[j], edgecolor="white", lw=2,
                        label=f if i == 0 or f not in ax.get_legend_handles_labels()[1] else None)
                if w >= 0.08:
                    ax.text(left + w / 2, i, f"{w:.0%}", ha="center", va="center", fontsize=7, color="white")
            left += w
    handles, labels = ax.get_legend_handles_labels()
    keep = {l: h for h, l in zip(handles, labels) if l}
    ax.legend([keep[f] for f in FAMILIES if f in keep], [f for f in FAMILIES if f in keep], fontsize=8,
              frameon=False, ncol=len(keep), loc="lower left", bbox_to_anchor=(0, 1.0))
    ax.set_yticks(range(len(names)), names, fontsize=8, color=INK)
    ax.invert_yaxis()
    ax.set_xlim(0, 1)
    ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.set_title(f"What the general told its groups to do, by {by}", fontsize=9, loc="left", color=INK, pad=22)
    style(ax)
    fig.tight_layout()
    return fig


def fig_layers(rows: list[dict], codes: dict[str, dict]):
    lost = [r for r in rows if r["outcome"] == "lost"]
    c = Counter((codes.get(r["battle"]) or {}).get("layer", "") or "(not coded)" for r in lost)
    keys = [k for k in LAYERS + ["(not coded)"] if c[k]]
    fig, ax = plt.subplots(figsize=(6, 0.6 + 0.4 * len(keys)))
    ax.barh(range(len(keys)), [c[k] for k in keys], height=0.6, color=SLOTS[0])
    for i, k in enumerate(keys):
        ax.text(c[k], i, f" {c[k]}", va="center", fontsize=8, color=INK)
    ax.set_yticks(range(len(keys)), keys, fontsize=8, color=INK)
    ax.invert_yaxis()
    ax.set_xlabel("lost battles", fontsize=8, color=MUTED)
    ax.set_title(f"Where the {len(lost)} losses came from (H7)", fontsize=9, loc="left", color=INK)
    style(ax)
    fig.tight_layout()
    return fig


# ---------------------------------------------------------------- main

def write_csv(rows: list[dict]) -> Path:
    path = RUNTIME / "analysis.csv"
    cols = ["battle", "phase", "kind", "saved", "condition", "commander", "opponent", "commit", "outcome", "result",
            "duration_s", "plans", "api_equiv_usd", "loss_ratio", "plans_delegating", "danger_reports"]
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols + ["ai_men_start", "ai_fighting_share", "player_men_start", "player_fighting_share",
                           "plan_s_median"] + [f"tasks_{x}" for x in FAMILIES])
        for r in rows:
            w.writerow([r.get(c) for c in cols] + [r["ai"]["men_start"], r["ai"]["fighting_share"],
                                                   r["player"]["men_start"], r["player"]["fighting_share"],
                                                   median(r["plan_s"]) if r["plan_s"] else None] +
                       [r["families"][x] for x in FAMILIES])
    return path


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--by", choices=["kind", "phase", "condition", "opponent", "commander"], default="kind")
    ap.add_argument("--phase", nargs="+", help="only these phases (D000, D001, next)")
    ap.add_argument("--kind", nargs="+", choices=KINDS, help="only these battle kinds")
    ap.add_argument("--scenario", nargs="+", help="only runs whose condition ends with -<scenario>, e.g. SEKIP")
    ap.add_argument("--all", action="store_true", help="include battles without plans (B0 runs, probes)")
    ap.add_argument("--saved-only", action="store_true",
                    help="only battles whose end the server saw (summary-<id>.json saved); the rest were stopped")
    ap.add_argument("--no-figures", action="store_true")
    ap.add_argument("--codes-template", action="store_true", help="print lost battles as CSV lines for " + CODES.name)
    args = ap.parse_args()

    rows = load(args.all, args.saved_only)
    if args.phase:
        rows = [r for r in rows if r["phase"] in args.phase]
    if args.kind:
        rows = [r for r in rows if r["kind"] in args.kind]
    if args.scenario:
        rows = [r for r in rows if any(str(r.get("condition", "")).endswith("-" + sc) for sc in args.scenario)]
    if not rows:
        raise SystemExit(f"no matching battles in {RUNTIME}")
    if args.codes_template:
        print("battle,layer,note")
        for r in rows:
            if r["outcome"] == "lost":
                print(f"{r['battle']},,{r['kind']}")
        return

    groups = groups_of(rows, args.by)
    codes = read_codes()
    total = {"all": rows}
    md = [f"# Analysis of {len(rows)} battles, by {args.by}", "",
          f"Filters: phase {args.phase or 'any'}, kind {args.kind or 'any'}, "
          f"{'all battles' if args.all else 'LLM-general battles only'}"
          f"{', ended battles only' if args.saved_only else ''}. "
          f"{sum(not r['saved'] for r in rows)} of them have no saved summary (the session was stopped before the "
          "end; their result is read from the last state).", "",
          "## Outcomes", ""] + table_outcomes({**groups, **total}) + [""] + table_tests(groups) + \
         ["", "## Plans", ""] + table_plans({**groups, **total})
    layers = table_layers(rows, codes)
    if layers:
        md += ["", f"## Failure layers of lost battles (H7, from {CODES.name})", ""] + layers
    text = "\n".join(md) + "\n"
    print(text)
    OUT.mkdir(exist_ok=True)
    (OUT / "analysis.md").write_text(text, encoding="utf-8")
    print(OUT / "analysis.md")
    print(write_csv(rows))
    if not args.no_figures:
        save(fig_outcomes(groups, args.by), f"outcomes-{args.by}")
        save(fig_strength(groups, args.by), f"strength-{args.by}")
        save(fig_tasks(groups, args.by), f"tasks-{args.by}")
        save(fig_latency(rows), "latency")
        save(fig_cost(rows), "cost")
        if codes:
            save(fig_layers(rows, codes), "layers")


if __name__ == "__main__":
    main()
