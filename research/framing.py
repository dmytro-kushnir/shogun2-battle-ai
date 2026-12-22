"""EXP-F001 - menu framing: the same battle report, different wordings of the action list.

    .venv\\Scripts\\python research\\framing.py show F3                          # the prompt diff of a variant
    .venv\\Scripts\\python research\\framing.py run --n 20                       # all points x variants x 20
    .venv\\Scripts\\python research\\framing.py run --points P1 --variants F0 F3 --n 5
    .venv\\Scripts\\python research\\framing.py tally                            # tables + tests

Each sample is one plan from a fresh general (a new Claude Code process, so no sample sees another) on the report
of a recorded battle at a fixed time (tools/try_general.py Replayed). Samples are appended to
runtime/framing.jsonl; `run` skips the (point, variant, rep) already there, so it can be stopped and resumed. Within
each repetition the variants run in a shuffled order (fixed seed), so a slow drift of the model service does not
line up with one variant.

Variants (the sheet: research/experiments/EXP-F001.md):
  F0  the current prompt
  F1  the delegation tasks (ai_*) first: first in the task list and the delegation bullet first under "How to answer"
  F2  ai_assault renamed delegate_to_game_ai (prompt, schema; renamed back before validation)
  F3  assault and ai_assault offered as equals (the wording before 106d8ac: no "fallback", no "Use assault.")
  F4  only the tasks and sections for this battle kind (field: no siege tasks or siege / naval sections)
Historical cells (a 2 x 2 of prompt then / now x report then / now; F0 is now / now), for points whose report
was recorded at exactly that time (plans-<battle>.jsonl, the report the general really got):
  H   the whole prompt of HIST_COMMIT (instructions, schema, rules.md, strategy.md) and the recorded report
  Hp  the prompt of HIST_COMMIT and the report as built now
  Hr  the current prompt and the recorded report

Tally: per decision point and variant, the share of plans that use each task in any group, and the share of the
army's units handed to the game's AI. Each variant is compared with F0 on "the plan delegates any group" (Fisher's
exact test, Holm-corrected within a point).
"""
from __future__ import annotations

import os
import argparse
import ast
import copy
import subprocess
import difflib
import json
import random
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

from s2ai.general import INSTRUCTIONS  # noqa: E402
from s2ai.general import DEFAULT_MODEL  # noqa: E402
from s2ai.plan import PLAN_SCHEMA, TASKS  # noqa: E402

RUNTIME = Path(os.environ.get("S2AI_RUNTIME", REPO / "runtime"))  # S2AI_RUNTIME=research/study-v1: released data
SAMPLES = RUNTIME / "framing.jsonl"
OUT = HERE / "figures"
SEED = 7

# Decision points: (name, battle, battle time of the report, what is being decided). First picks; edit freely.
POINTS = [
    ("P1", "20261121-095125", 41.5, "siege attack, first plan (case C10: chose ai_assault)"),
    ("P2", "20261121-171002", 120.0, "siege attack, army approaching the walls"),
    ("P3", "20261123-153457", 100.0, "spears + general in a square, six heavy cavalry circling"),
    ("P4", "20261121-172304", 250.0, "field battle, manoeuvring before contact"),
]
DELEGATION = ("ai_assault", "ai_attack", "ai_defend")
HIST_COMMIT = "106d8ac^"  # the prompt the general had in siege 20261121-095125 (case C10)
SIEGE_TASKS = {"garrison", "climb", "attack_building", "occupy", "assault", "ai_assault"}
RENAME = "delegate_to_game_ai"

DELEGATION_BULLET = "- The game's own battle AI can also run a group for you:"
FALLBACK_OLD = """put most of it in an assault group with task assault - every infantry unit climbs
  its own spread-out wall section, over each ring in turn to the top, while a third of the missile units stay
  below and shoot. Use assault. ai_assault (the game's own battle AI storms with the group, mostly through a
  gate) is only a fallback for a group whose assault has clearly failed after the battle started; during
  deployment nothing moves, so that is no reason to switch."""
FALLBACK_EQUAL = """put most of it in an assault group, with one of two tasks: assault - every infantry
  unit climbs its own spread-out wall section, over each ring in turn to the top, while a third of the missile
  units stay below and shoot; or ai_assault - the game's own battle AI storms the castle with the group."""


@dataclass
class Variant:
    name: str
    instructions: str
    schema: dict
    to_plan: Callable[[dict], dict]  # the model's answer -> a plan in the normal task names
    report: str = "now"              # "now": built by today's report.py; "recorded": what the general got then
    appendix: list[str] | None = None  # replaces rules.md + strategy.md (historical prompts)


_HIST: dict = {}


def historical(commit: str = HIST_COMMIT) -> tuple[str, dict, list[str]]:
    """(INSTRUCTIONS, PLAN_SCHEMA, [rules.md, strategy.md]) as they were at a commit, read from git."""
    if commit not in _HIST:
        show = lambda path: subprocess.run(["git", "show", f"{commit}:{path}"], cwd=REPO, capture_output=True,
                                           text=True, encoding="utf-8", check=True).stdout
        tree = ast.parse(show("s2ai/general.py"))
        ins = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                   and any(getattr(t, "id", "") == "INSTRUCTIONS" for t in n.targets))
        ns: dict = {}
        exec(compile(show("s2ai/plan.py"), f"{commit}:s2ai/plan.py", "exec"), ns)  # our own code at that commit
        appendix = []
        for name in ("rules.md", "strategy.md"):
            try:
                appendix.append(show(name))
            except subprocess.CalledProcessError:
                pass
        _HIST[commit] = (ins, ns["PLAN_SCHEMA"], appendix)
    ins, schema, appendix = _HIST[commit]
    return ins, copy.deepcopy(schema), list(appendix)


def recorded_report(bid: str, at: float) -> str | None:
    """The report the general really got for the plan asked at battle time `at` (plans-<battle>.jsonl)."""
    for line in (RUNTIME / f"plans-{bid}.jsonl").read_text(encoding="utf-8").splitlines():
        try:
            p = json.loads(line)
        except ValueError:
            continue
        if p.get("report") and abs((p.get("asked_t") or -1) - at) < 0.6:
            return p["report"]
    return None


def _bullets(text: str) -> tuple[str, list[str], str]:
    """INSTRUCTIONS -> (text up to and including 'How to answer:\\n', its bullets, '')."""
    head, sep, body = text.partition("How to answer:\n")
    assert sep, "INSTRUCTIONS changed: no 'How to answer:'"
    parts = body.split("\n- ")
    first = parts[0]
    assert first.startswith("- ")
    return head + sep, [first[2:]] + parts[1:], ""


def _join(head: str, bullets: list[str]) -> str:
    return head + "\n".join("- " + b for b in bullets)


def _one(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, f"the prompt changed; cannot find: {old[:60]!r}"
    return text.replace(old, new)


def _task_prop(schema: dict) -> dict:
    return schema["properties"]["groups"]["items"]["properties"]["task"]


def is_siege(report: str) -> bool:
    return "FORTIFICATIONS" in report or "SIEGE - YOU" in report


def is_naval(report: str) -> bool:
    return 'kind "ship"' in report or "hull damage" in report or "COASTAL BATTERIES" in report


def variant(name: str, report: str = "") -> Variant:
    ins, schema = INSTRUCTIONS, copy.deepcopy(PLAN_SCHEMA)
    task = _task_prop(schema)
    same = lambda plan: plan
    if name in ("H", "Hp"):
        ins, schema, appendix = historical()
        return Variant(name, ins, schema, same, "recorded" if name == "H" else "now", appendix)
    if name == "Hr":
        return Variant(name, ins, schema, same, "recorded")
    if name == "F0":
        pass
    elif name == "F1":
        task["enum"] = list(DELEGATION) + [t for t in TASKS if t not in DELEGATION]
        d = task["description"]
        i = d.index("ai_assault: hand")
        j = d.index(" Not for ships")
        deleg = d[i:j]
        rest = d[:i].rstrip("; ") + "." + d[j:]
        task["description"] = deleg[0].upper() + deleg[1:] + ". " + rest[0].upper() + rest[1:]
        head, bullets, _ = _bullets(ins)
        k = next(i for i, b in enumerate(bullets) if ("- " + b).startswith(DELEGATION_BULLET))
        ins = _join(head, [bullets[k]] + bullets[:k] + bullets[k + 1:])
    elif name == "F2":
        ins = ins.replace("ai_assault", RENAME)
        task["enum"] = [RENAME if t == "ai_assault" else t for t in task["enum"]]
        task["description"] = task["description"].replace("ai_assault", RENAME)

        def back(plan: dict) -> dict:
            plan = copy.deepcopy(plan)
            for g in plan.get("groups") or []:
                if g.get("task") == RENAME:
                    g["task"] = "ai_assault"
            return plan
        return Variant(name, ins, schema, back)
    elif name == "F3":
        ins = _one(ins, FALLBACK_OLD, FALLBACK_EQUAL)
    elif name == "F4":
        head, bullets, _ = _bullets(ins)
        drop = []
        if not is_siege(report):
            drop.append("Sieges (")
            task["enum"] = [t for t in task["enum"] if t not in SIEGE_TASKS]
            d = task["description"]
            i, j = d.index(" Sieges:"), d.index("ai_attack: the game's")
            task["description"] = d[:i] + " " + d[j:]
        if not is_naval(report):
            drop.append("Naval battles")
        ins = _join(head, [b for b in bullets if not any(b.startswith(p) for p in drop)])
    else:
        raise SystemExit(f"unknown variant {name}; known: F0-F4, H, Hp, Hr")
    return Variant(name, ins, schema, same)


VARIANTS = ["F0", "F1", "F2", "F3", "F4"]
HIST_VARIANTS = ["H", "Hp", "Hr"]


# ---------------------------------------------------------------- run

def done_keys() -> set[tuple[str, str, int]]:
    out = set()
    try:
        with SAMPLES.open(encoding="utf-8") as f:
            for line in f:
                try:
                    s = json.loads(line)
                    out.add((s["point"], s["variant"], s["rep"]))
                except (ValueError, KeyError):
                    pass
    except OSError:
        pass
    return out


def run(points: list[str], variants: list[str], n: int, model: str, effort: str) -> None:
    from s2ai.general import ClaudeCodeGeneral
    from try_general import Replayed
    done = done_keys()
    rng = random.Random(SEED)
    todo = [p for p in POINTS if p[0] in points]
    total = len(todo) * len(variants) * n
    k = 0
    for name, bid, at, what in todo:
        r = Replayed(RUNTIME / f"battle-{bid}.jsonl", at)
        then = recorded_report(bid, at)
        if then is None and any(variant(v).report == "recorded" for v in variants if v in HIST_VARIANTS):
            raise SystemExit(f"{name}: no report recorded at t={at} in plans-{bid}.jsonl")
        print(f"{name} {bid} t={at}: {what} ({len(r.text)} chars of report"
              + (f", {len(then)} recorded" if then else "") + ")")
        for rep in range(n):
            order = variants[:]
            rng.shuffle(order)
            for vn in order:
                k += 1
                if (name, vn, rep) in done:
                    continue
                v = variant(vn, r.text)
                text = then if v.report == "recorded" else r.text
                general = ClaudeCodeGeneral(model=model, effort=effort, instructions=v.instructions,
                                            schema=v.schema, variant=f"{vn}", appendix=v.appendix)
                try:
                    raw, info = general.plan(text)
                except Exception as e:  # noqa: BLE001 - a failed sample is logged and retried on the next run
                    print(f"  [{k}/{total}] {vn} rep {rep}: FAILED {e}")
                    continue
                finally:
                    general.close()
                plan, problems = r.validate(v.to_plan(raw))
                rec = {"point": name, "battle": bid, "at": at, "variant": vn, "report": v.report, "rep": rep,
                       "model": model,
                       "effort": effort, "raw": raw, "plan": plan, "problems": problems, "info": info,
                       "units": sorted(u.id for u in r.units if u.alliance == r.ai)}
                with SAMPLES.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec) + "\n")
                tasks = Counter(g["task"] + ("/square" if g.get("formation") == "square" else "")
                                for g in plan.get("groups") or [])
                print(f"  [{k}/{total}] {vn} rep {rep}: {dict(tasks)} ({info.get('seconds')} s, "
                      f"${info.get('api_equiv_usd', 0):.3f})")


# ---------------------------------------------------------------- tally

def tally() -> str:
    sys.path.insert(0, str(HERE))
    from analyze import fisher, holm, pv
    rows = []
    with SAMPLES.open(encoding="utf-8") as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
    cols = TASKS + ["square"]
    md = [f"# EXP-F001 framing: {len(rows)} plans", ""]
    for name, bid, at, what in POINTS:
        rs = [r for r in rows if r["point"] == name]
        if not rs:
            continue
        md += [f"## {name} - {what} (battle {bid}, t={at})", "",
               "Share of plans that use each task in at least one group; units delegated = share of the army's "
               "units in ai_* groups (mean); p = Fisher vs F0 on 'delegates any group', Holm.", ""]
        used = [c for c in cols if any(_uses(r, c) for r in rs)]
        md += ["| variant | plans | " + " | ".join(used) + " | units delegated | problems | p vs F0 |",
               "|" + "---|" * (len(used) + 5)]
        base = [r for r in rs if r["variant"] == "F0"]
        b1 = sum(_delegates(r) for r in base)
        vs = [v for v in VARIANTS + HIST_VARIANTS if any(r["variant"] == v for r in rs)]
        ps = []
        for v in vs:
            g = [r for r in rs if r["variant"] == v]
            g1 = sum(_delegates(r) for r in g)
            ps.append(fisher(g1, len(g) - g1, b1, len(base) - b1) if v != "F0" and base else float("nan"))
        ps = holm(ps)
        for v, p in zip(vs, ps):
            g = [r for r in rs if r["variant"] == v]
            share = lambda c: sum(_uses(r, c) for r in g) / len(g)
            deleg = sum(_units_delegated(r) for r in g) / len(g)
            md.append(f"| {v} | {len(g)} | " + " | ".join(f"{share(c):.0%}" for c in used) +
                      f" | {deleg:.0%} | {sum(bool(r['problems']) for r in g)} | {pv(p)} |")
        md.append("")
    cost = sum((r.get("info") or {}).get("api_equiv_usd", 0) for r in rows)
    md.append(f"API-equivalent cost of all samples: ${cost:.2f}")
    return "\n".join(md) + "\n"


def _groups(r: dict) -> list[dict]:
    return (r.get("plan") or {}).get("groups") or []


def _uses(r: dict, c: str) -> bool:
    return any((g.get("formation") == "square") if c == "square" else g.get("task") == c for g in _groups(r))


def _delegates(r: dict) -> bool:
    return any(g.get("task") in DELEGATION for g in _groups(r))


def _units_delegated(r: dict) -> float:
    n = len(r.get("units") or []) or 1
    return sum(len(g.get("units") or []) for g in _groups(r) if g.get("task") in DELEGATION) / n


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sh = sub.add_parser("show", help="print how a variant differs from F0")
    sh.add_argument("variant")
    sh.add_argument("--point", default="P4", help="decision point whose report decides F4's battle kind")
    rn = sub.add_parser("run")
    rn.add_argument("--points", nargs="+", default=[p[0] for p in POINTS])
    rn.add_argument("--variants", nargs="+", default=VARIANTS)
    rn.add_argument("--n", type=int, default=20)
    rn.add_argument("--model", default=DEFAULT_MODEL)
    rn.add_argument("--effort", default="low")
    sub.add_parser("tally")
    args = ap.parse_args()
    if args.cmd == "show":
        report = ""
        if args.variant == "F4":
            from try_general import Replayed
            p = next(p for p in POINTS if p[0] == args.point)
            report = Replayed(RUNTIME / f"battle-{p[1]}.jsonl", p[2]).text
        v, f0 = variant(args.variant, report), variant("F0")
        for a, b, label in ((f0.instructions, v.instructions, "instructions"),
                            (json.dumps(_task_prop(f0.schema), indent=1), json.dumps(_task_prop(v.schema), indent=1),
                             "schema task")):
            diff = list(difflib.unified_diff(a.splitlines(), b.splitlines(), f"F0 {label}", f"{v.name} {label}",
                                             lineterm="", n=1))
            print("\n".join(diff) if diff else f"({label}: no change)")
    elif args.cmd == "run":
        run(args.points, args.variants, args.n, args.model, args.effort)
    else:
        text = tally()
        print(text)
        OUT.mkdir(exist_ok=True)
        (OUT / "framing.md").write_text(text, encoding="utf-8")
        print(OUT / "framing.md")


if __name__ == "__main__":
    main()
