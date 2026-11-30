"""Intended against observed movement (H5): did the units go where the executor sent them?

    .venv\\Scripts\\python research\\order_check.py                    # all LLM-general battles: tables + figure
    .venv\\Scripts\\python research\\order_check.py --phase D001 --saved-only
    .venv\\Scripts\\python research\\order_check.py 20261121-080322     # one battle: every order segment

An order segment is one order to one unit (runtime/orders-<id>.jsonl; the executor sends an order only when it
changes), followed until the next order to the same unit (any order that replaces where it goes, including halt,
withdraw and handing it to a game-AI group), at most WINDOW_S seconds. Movement comes from the
recorded states (runtime/battle-<id>.jsonl). Goal: the move / occupy point, the attacked unit's current position,
or the building of a climb / garrison / attack_building order (castle pieces from the bridge's buildings list).

Each segment gets one outcome:
  already there   the unit stood within NEAR_M of the goal when the order came
  reached         came within NEAR_M (climb: also when it rose CLIMB_RISE_M or more; a missile unit's attack:
                  within its range + RANGE_SLACK_M, since it attacks by shooting)
  progressing     got PROGRESS_SHARE of the way (and at least PROGRESS_MIN_M) closer, not yet there
  drifted         moved, but not towards the goal
  ignored         moved less than STILL_M in the whole segment though the goal was farther than NEAR_M
  in contact      an enemy stood within CONTACT_M at the order (the engine keeps units in melee; not counted)
  routing         the unit routed during the segment (not counted)
  superseded      the next order came within MIN_SEGMENT_S (not counted)
Orders given before the conflict phase (deployment) are left out.

Writes research/figures/order_check.md, order_check-*.svg/png and runtime/order_check.csv (one row per segment).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import analyze  # noqa: E402
from analyze import KINDS, OUT, RUNTIME, SLOTS, INK, MUTED, fmt, ci, wilson  # noqa: E402

from s2ai.summary import _jsonl  # noqa: E402

WINDOW_S = 60.0
MIN_SEGMENT_S = 4.0
NEAR_M = 15.0
NEAR_ATTACK_M = 25.0
CLIMB_RISE_M = 4.0
STILL_M = 5.0
PROGRESS_SHARE, PROGRESS_MIN_M = 0.3, 10.0
CONTACT_M = 35.0          # between unit centres: two units in melee stand about this close
RANGE_SLACK_M = 10.0
SIDE_CMDS = {"ability", "shot_type", "dismount", "man_wall"}  # orders that do not replace where a unit goes
GOAL_CMDS = {"move", "occupy", "attack", "climb", "garrison", "attack_building"}
COUNTED = ["already there", "reached", "progressing", "drifted", "ignored"]
SKIPPED = ["in contact", "routing", "superseded"]
UNIT_KINDS = ["inf", "cav", "art", "ship"]


def load_battle(bid: str):
    """-> (times, positions {t index: {uid: (x, y, z, rout)}}, static {uid: unit}, buildings {id: b}, conflict_t)"""
    times, pos, static, buildings, conflict = [], [], {}, {}, None
    with (RUNTIME / f"battle-{bid}.jsonl").open(encoding="utf-8") as f:
        for line in f:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            ty = m.get("type")
            if ty in ("battle_start", "units"):
                for u in m.get("units", []):
                    static.setdefault(u["id"], u)
            elif ty == "buildings":
                for b in m.get("buildings", []):
                    buildings[b["id"]] = b
            elif ty == "state":
                if conflict is None and m.get("phase") not in (None, "deployment"):
                    conflict = m["t"]
                times.append(m["t"])
                pos.append({u["id"]: (u["x"], u["y"], u.get("z") or 0.0, bool(u.get("rout") or u.get("shat")))
                            for u in m["units"] if u.get("x") is not None and not u.get("gone")})
    return times, pos, static, buildings, conflict


def unit_kind(st: dict) -> str:
    return "ship" if st.get("ship") else "art" if st.get("art") else "cav" if st.get("cav") else "inf"


def segments(bid: str, ai: int) -> list[dict]:
    times, pos, static, buildings, conflict = load_battle(bid)
    if not times:
        return []
    orders = []
    for o in _jsonl(RUNTIME / f"orders-{bid}.jsonl"):
        for c in o.get("orders", []):
            if c.get("cmd") in SIDE_CMDS:
                continue
            for uid in [c["unit"]] if c.get("unit") is not None else c.get("units") or []:
                orders.append((o["t"], uid, c))
    orders.sort(key=lambda x: x[0])
    nxt: dict[int, float] = {}
    out = []
    for t0, uid, c in reversed(orders):  # walk backwards to know when the next order to the same unit came
        t_end = min(nxt.get(uid, math.inf), t0 + WINDOW_S, times[-1])
        nxt[uid] = t0
        if c.get("cmd") not in GOAL_CMDS:  # halt, withdraw, a game-AI group ...: ends the previous segment only
            continue
        st = static.get(uid) or {}
        seg = {"battle": bid, "t": t0, "unit": uid, "kind": unit_kind(st), "cmd": c["cmd"],
               "length_s": round(t_end - t0, 1)}
        if conflict is None or t0 < conflict:
            continue
        i0 = next((i for i, t in enumerate(times) if t >= t0), None)
        if i0 is None or uid not in pos[i0]:
            continue
        idx = [i for i in range(i0, len(times)) if times[i] <= t_end]

        def goal(i):
            if c["cmd"] in ("move", "occupy") and c.get("x") is not None:
                return c["x"], c["y"]
            if c["cmd"] == "attack":
                p = pos[i].get(c.get("target"))
                return (p[0], p[1]) if p else None
            b = buildings.get(c.get("building"))
            return (b["x"], b["y"]) if b and b.get("x") is not None else None
        near = NEAR_ATTACK_M if c["cmd"] == "attack" else NEAR_M
        if c["cmd"] == "attack" and (st.get("range") or 0) > 0 and (st.get("ammo0") or 0) > 0:
            near = max(near, st["range"] + RANGE_SLACK_M)  # a missile unit attacks by shooting from range
        g0 = goal(i0)
        if g0 is None:
            continue
        x0, y0, z0, _ = pos[i0][uid]
        d0 = math.hypot(g0[0] - x0, g0[1] - y0)
        side = st.get("alliance")
        enemies = [p for k, p in pos[i0].items() if (static.get(k) or {}).get("alliance") not in (None, side)]
        contact = any(math.hypot(p[0] - x0, p[1] - y0) < CONTACT_M for p in enemies)
        moved, dmin, rise, routed, last = 0.0, d0, 0.0, False, (x0, y0)
        for i in idx:
            p = pos[i].get(uid)
            if not p:
                continue
            routed |= p[3]
            moved += math.hypot(p[0] - last[0], p[1] - last[1])
            last = (p[0], p[1])
            rise = max(rise, p[2] - z0)
            g = goal(i)
            if g:
                dmin = min(dmin, math.hypot(g[0] - p[0], g[1] - p[1]))
        if d0 < near:
            outcome = "already there"
        elif dmin <= near or (c["cmd"] == "climb" and rise >= CLIMB_RISE_M):
            outcome = "reached"
        elif routed:
            outcome = "routing"
        elif contact:
            outcome = "in contact"
        elif seg["length_s"] < MIN_SEGMENT_S:
            outcome = "superseded"
        elif d0 - dmin >= max(PROGRESS_MIN_M, PROGRESS_SHARE * d0):
            outcome = "progressing"
        elif moved < STILL_M:
            outcome = "ignored"
        else:
            outcome = "drifted"
        out.append({**seg, "dist_m": round(d0), "closest_m": round(dmin), "moved_m": round(moved),
                    "outcome": outcome})
    return sorted(out, key=lambda s: (s["t"], s["unit"]))


# ---------------------------------------------------------------- tables and figure

def table(rows: list[dict], key: str, keys: list[str]) -> list[str]:
    out = [f"| {key} | segments counted | " + " | ".join(COUNTED) + " | ignored [95% CI] | not counted (" +
           ", ".join(SKIPPED) + ") |", "|" + "---|" * (len(COUNTED) + 4)]
    for k in keys + ["all"]:
        rs = [s for s in rows if k == "all" or s[key] == k]
        c = Counter(s["outcome"] for s in rs)
        n = sum(c[o] for o in COUNTED)
        if not rs:
            continue
        out.append(f"| {k} | {n} | " + " | ".join(fmt(c[o] / n, pct=True) if n else "-" for o in COUNTED) +
                   f" | {ci(*wilson(c['ignored'], n), pct=True)} | " + " / ".join(str(c[o]) for o in SKIPPED) + " |")
    return out


def figure(rows: list[dict]):
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter
    keys = [k for k in UNIT_KINDS if any(s["kind"] == k for s in rows)]
    fig, ax = plt.subplots(figsize=(7, 0.8 + 0.5 * len(keys)))
    labelled = set()
    for i, k in enumerate(keys):
        c = Counter(s["outcome"] for s in rows if s["kind"] == k)
        n = sum(c[o] for o in COUNTED)
        left = 0.0
        for j, o in enumerate(COUNTED):
            w = c[o] / n if n else 0
            if w:
                ax.barh(i, w, left=left, height=0.6, color=SLOTS[[0, 2, 6, 3, 7][j]], edgecolor="white", lw=2,
                        label=None if o in labelled else o)
                labelled.add(o)
                if w >= 0.07:
                    ax.text(left + w / 2, i, f"{w:.0%}", ha="center", va="center", fontsize=7, color="white")
            left += w
        ax.text(1.01, i, f"n={n}", va="center", fontsize=8, color=MUTED, transform=ax.get_yaxis_transform())
    h, lab = ax.get_legend_handles_labels()
    order = [lab.index(o) for o in COUNTED if o in lab]
    ax.legend([h[i] for i in order], [lab[i] for i in order], fontsize=8, frameon=False, ncol=5, loc="lower left",
              bbox_to_anchor=(0, 1.0))
    names = {"inf": "infantry", "cav": "cavalry", "art": "artillery", "ship": "ships"}
    ax.set_yticks(range(len(keys)), [names[k] for k in keys], fontsize=8, color=INK)
    ax.invert_yaxis()
    ax.set_xlim(0, 1)
    ax.xaxis.set_major_formatter(PercentFormatter(1.0))
    ax.set_title("Did the unit go where it was sent? (orders followed up to 60 s)", fontsize=9, loc="left",
                 color=INK, pad=22)
    analyze.style(ax)
    fig.tight_layout()
    return fig


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("battle", nargs="?", help="one battle id: list its segments")
    ap.add_argument("--phase", nargs="+")
    ap.add_argument("--kind", nargs="+", choices=KINDS)
    ap.add_argument("--saved-only", action="store_true")
    ap.add_argument("--worst", type=int, default=15, help="list this many ignored segments (largest distance)")
    args = ap.parse_args()

    if args.battle:
        meta = {}
        try:
            meta = json.loads((RUNTIME / f"meta-{args.battle}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        segs = segments(args.battle, meta.get("ai", 2))
        print("| t | unit | kind | cmd | dist m | closest m | moved m | s | outcome |\n|---|---|---|---|---|---|---|---|---|")
        for s in segs:
            print(f"| {s['t']:.0f} | {s['unit']} | {s['kind']} | {s['cmd']} | {s['dist_m']} | {s['closest_m']} | "
                  f"{s['moved_m']} | {s['length_s']:.0f} | {s['outcome']} |")
        print("\n" + "\n".join(table(segs, "kind", UNIT_KINDS)))
        return

    battles = analyze.load(False, args.saved_only)
    if args.phase:
        battles = [r for r in battles if r["phase"] in args.phase]
    if args.kind:
        battles = [r for r in battles if r["kind"] in args.kind]
    rows = []
    for r in battles:
        for s in segments(r["battle"], r.get("ai_alliance") or 2):
            rows.append({**s, "battle_kind": r["kind"], "phase": r["phase"]})
    if not rows:
        raise SystemExit("no order segments")
    worst = sorted((s for s in rows if s["outcome"] == "ignored"), key=lambda s: -s["dist_m"])[:args.worst]
    md = [f"# Orders followed in {len(battles)} battles ({len(rows)} segments)", "",
          f"Filters: phase {args.phase or 'any'}, kind {args.kind or 'any'}"
          f"{', ended battles only' if args.saved_only else ''}. Window {WINDOW_S:.0f} s, near {NEAR_M:.0f} m "
          f"(attack {NEAR_ATTACK_M:.0f} m), still < {STILL_M:.0f} m.", "",
          "## By unit kind", ""] + table(rows, "kind", UNIT_KINDS) + \
         ["", "## By battle kind", ""] + table(rows, "battle_kind", KINDS) + \
         ["", "## By order", ""] + table(rows, "cmd", sorted(GOAL_CMDS)) + \
         ["", f"## Largest ignored orders (case-study candidates; open with viewer ?replay=<battle>&t=<t>)", "",
          "| battle | t | unit | kind | cmd | dist m | moved m |", "|---|---|---|---|---|---|---|"] + \
         [f"| {s['battle']} | {s['t']:.0f} | {s['unit']} | {s['kind']} | {s['cmd']} | {s['dist_m']} | {s['moved_m']} |"
          for s in worst]
    text = "\n".join(md) + "\n"
    print(text)
    OUT.mkdir(exist_ok=True)
    (OUT / "order_check.md").write_text(text, encoding="utf-8")
    print(OUT / "order_check.md")
    path = RUNTIME / "order_check.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(path)
    fig = figure(rows)
    for ext in ("svg", "png"):
        fig.savefig(OUT / f"order_check-kind.{ext}", dpi=200, bbox_inches="tight")
    print(OUT / "order_check-kind.svg")


if __name__ == "__main__":
    main()
