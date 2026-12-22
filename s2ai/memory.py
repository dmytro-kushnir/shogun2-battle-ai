"""Condition L1m: the LLM general with a memory across battles (Reflexion-style; Shinn et al., 2023).

After each battle the general reads a debrief of it (result, the strength of both sides over time, what happened to
generals and allied armies, its own intents and notes) together with its earlier lessons, and REWRITES the lessons:
at most MAX_LESSONS short points plus an opening plan for the next battle on the same field. At the next battle's
start they go into the system prompt. Nothing else changes: same report, schema, executor and model as L1.

    --memory SEKIP          (server) read runtime/memory-SEKIP.json before a battle, debrief and rewrite it after
    python -m s2ai.memory debrief <battle> --memory SEKIP   # the debrief by hand (e.g. the server was killed)
    python -m s2ai.memory show --memory SEKIP

The memory file keeps every version (history) so the learning curve can be read back (research/experiments).
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from . import report
from .general import DEFAULT_MODEL
from .summary import RUNTIME, _jsonl, summarize

log = logging.getLogger("s2ai.memory")

MAX_LESSONS = 12
LESSON_CHARS = 220
PLAN_CHARS = 900
TIMELINE_S = 60          # strength of both sides every this many seconds
MAX_INTENTS = 60         # plan intents shown in the debrief (evenly thinned)

DEBRIEF_INSTRUCTIONS = """You are a Japanese general of the Sengoku era who commanded the battle below through a staff \
that turns your plans into unit orders (Total War: SHOGUN 2). You will fight THIS SAME battle again: same field, same \
armies, same deployment, same enemy. Read the debrief and your earlier lessons, then rewrite your lessons.

Rules for the lessons:
- At most 12 points, each one short sentence, concrete and checkable in the next battle (unit ids, positions, times \
and enemy behaviour you saw), e.g. "The enemy's second army arrives from the north-east at about 300 s".
- Keep earlier lessons that still hold, correct those the battle disproved, drop the vague ones.
- Facts about the field and the enemy first, then what worked, then what failed.
The opening plan: what to do in the first minutes and at the turning points you now know of (where to stand, what to \
strike first, what to keep back), within 900 characters. It is advice to yourself; during the battle you still \
decide from the reports."""

DEBRIEF_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["what_happened", "lessons", "opening_plan"],
    "properties": {
        "what_happened": {"type": "string", "description": "3-5 sentences: how the battle went and why."},
        "lessons": {"type": "array", "items": {"type": "string"}, "maxItems": MAX_LESSONS},
        "opening_plan": {"type": "string"},
    },
}


def path(name: str, runtime: Path = RUNTIME) -> Path:
    return runtime / f"memory-{name}.json"


def load(name: str, runtime: Path = RUNTIME) -> dict:
    try:
        return json.loads(path(name, runtime).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"name": name, "battles": [], "lessons": [], "opening_plan": "", "history": []}


def prompt_block(mem: dict) -> str:
    """The memory as it goes into the system prompt ("" before the first battle: then L1m = L1)."""
    if not mem.get("battles"):
        return ""
    res = "; ".join(f"{b['battle']}: {b['result']}, your men fighting {b['own']:.0%}, enemy {b['enemy']:.0%}"
                    for b in mem["battles"][-5:])
    lines = [f"YOUR MEMORY OF THIS BATTLE - you have fought it {len(mem['battles'])} time(s) before "
             f"(last results: {res}). Your own lessons, written after those battles:"]
    lines += [f"- {x}" for x in mem.get("lessons", [])]
    if mem.get("opening_plan"):
        lines += ["", "YOUR OPENING PLAN for this battle (your own advice; decide from the reports):",
                  mem["opening_plan"]]
    return "\n".join(lines)


def _side_shares(static: dict, state: dict, ai: int, army: int | None,
                 appeared: set[int]) -> tuple[float, float, int, int]:
    """Shares of the starting men still fighting. The starting men count every unit seen so far (`appeared`),
    also those since dropped from the state (destroyed): debriefs 1-4 of the SEKIP series counted only the units
    still listed, which overstated the shares late in a battle (the men counts were right)."""
    def mine(st):
        return st.get("alliance") == ai and (army is None or st.get("army") == army)

    def theirs(st):
        return st.get("alliance") is not None and abs(st["alliance"]) != ai
    own = enemy = 0
    for s in state["units"]:
        st = static.get(s["id"], {})
        fit = s.get("men", 0) if not (s.get("rout") or s.get("shat") or s.get("gone")) else 0
        if mine(st):
            own += fit
        elif theirs(st):
            enemy += fit
    own0 = sum(static.get(i, {}).get("men0") or 0 for i in appeared if mine(static.get(i, {})))
    enemy0 = sum(static.get(i, {}).get("men0") or 0 for i in appeared if theirs(static.get(i, {})))
    return own / own0 if own0 else 0.0, enemy / enemy0 if enemy0 else 0.0, own, enemy


def debrief_text(bid: str, mem: dict, runtime: Path = RUNTIME) -> tuple[str, dict]:
    """-> (the debrief the model reads, the summary)."""
    msgs = _jsonl(runtime / f"battle-{bid}.jsonl")
    meta = json.loads((runtime / f"meta-{bid}.json").read_text(encoding="utf-8"))
    ai, army = meta["ai"], meta.get("army")
    static: dict[int, dict] = {}
    for m in msgs:
        if m.get("type") in ("battle_start", "units"):
            for u in m.get("units", []):
                static.setdefault(u["id"], dict(u))
    if army is not None:  # allied armies of our alliance: neither ours nor enemies
        for u in static.values():
            if u.get("alliance") == ai and u.get("army") != army:
                u["alliance"] = -ai
    states = [m for m in msgs if m.get("type") == "state"]
    sm = summarize(bid, runtime) or {}
    out = [f"DEBRIEF of battle {bid}: {sm.get('result', '?')} after {sm.get('duration_s', '?')} s.",
           f"Your army: {sm.get('ai', {}).get('men_start')} men at the start, "
           f"{sm.get('ai', {}).get('fighting_share', 0):.0%} still fighting at the end; enemy: "
           f"{sm.get('player', {}).get('men_start')} men, {sm.get('player', {}).get('fighting_share', 0):.0%} "
           f"still fighting.", "", "STRENGTH OVER TIME (share of starting men still fighting):"]
    next_t = 0.0
    appeared: set[int] = set()
    for st in states:
        appeared |= {s["id"] for s in st["units"]}
        if st["t"] >= next_t:
            o, e, om, em = _side_shares(static, st, ai, army, appeared)
            out.append(f"  {st['t']:5.0f} s: yours {o:.0%} ({om} men), enemy {e:.0%} ({em} men)")
            next_t += TIMELINE_S
    # what changed on the field: armies appearing or leaving, generals falling
    events: list[tuple[float, str]] = []
    seen: dict[int, float] = {}
    gone_at: dict[int, float] = {}
    gen_state: dict[int, str] = {}
    for st in states:
        ids = {s["id"] for s in st["units"]}
        for s in st["units"]:
            if s["id"] not in seen:
                seen[s["id"]] = st["t"]
            stt = static.get(s["id"], {})
            if str(stt.get("type", "")).startswith(("Gen_", "Genpei_Gen", "Boshin_Gen")):
                now = "dead" if s.get("men", 0) <= 0 or s.get("gone") else "routing" if s.get("rout") else ""
                if now and gen_state.get(s["id"]) != now:
                    side = "YOUR" if stt.get("alliance") == ai else "ALLIED" if stt.get("alliance") == -ai else "ENEMY"
                    events.append((st["t"], f"{side} general {s['id']} ({stt.get('name')}) {now}"))
                gen_state[s["id"]] = now
        for i in list(seen):
            if i not in ids and i not in gone_at and seen[i] < st["t"]:
                gone_at[i] = st["t"]
    first_t = states[0]["t"] if states else 0
    for label, ids in (("arrived", [i for i, t in seen.items() if t > first_t + 5]),
                       ("left the field", list(gone_at))):
        groups: dict[tuple, list[int]] = {}
        for i in ids:
            st = static.get(i, {})
            t = seen[i] if label == "arrived" else gone_at[i]
            groups.setdefault((round(t / 10) * 10, st.get("alliance"), st.get("army")), []).append(i)
        for (t, al, ar), us in sorted(groups.items()):
            side = "your" if al == ai else "an allied" if al == -ai else "an enemy"
            events.append((t, f"{len(us)} unit(s) of {side} army ({ar}) {label}: {us[:8]}"))
    out += ["", "EVENTS (units that left the field: destroyed, fled off the map or removed by the battle's script):"]
    out += [f"  {t:5.0f} s: {x}" for t, x in sorted(events)]
    plans = [p for p in _jsonl(runtime / f"plans-{bid}.jsonl") if "plan" in p]
    if plans:
        step = max(1, len(plans) // MAX_INTENTS)
        out += ["", f"YOUR PLANS ({len(plans)}; intent, and the note you left):"]
        for p in plans[::step]:
            note = p["plan"].get("note")
            out.append(f"  {p['t']:5.0f} s: {p['plan'].get('intent')}" + (f" | note: {note}" if note else ""))
    out += ["", "YOUR LESSONS BEFORE THIS BATTLE:"]
    out += [f"- {x}" for x in mem.get("lessons", [])] or ["(none: this was your first battle here)"]
    if mem.get("opening_plan"):
        out += ["", "YOUR OPENING PLAN FOR THIS BATTLE WAS:", mem["opening_plan"]]
    return "\n".join(out), sm


def debrief(bid: str, name: str, model: str = DEFAULT_MODEL, effort: str = "low", runtime: Path = RUNTIME,
            general=None) -> dict:
    """Ask the model for new lessons after battle `bid`, save the memory file and return it."""
    mem = load(name, runtime)
    if any(b["battle"] == bid for b in mem["battles"]):
        log.info("memory %s: battle %s already debriefed", name, bid)
        return mem
    text, sm = debrief_text(bid, mem, runtime)
    if general is None:
        from .general import ClaudeCodeGeneral
        general = ClaudeCodeGeneral(model=model, effort=effort, instructions=DEBRIEF_INSTRUCTIONS,
                                    schema=DEBRIEF_SCHEMA, variant="debrief", appendix=[], conversation_plans=1)
    try:
        data, info = general.plan(text)
    finally:
        general.close()
    lessons = [str(x)[:LESSON_CHARS] for x in (data.get("lessons") or [])][:MAX_LESSONS]
    mem["battles"].append({"battle": bid, "result": sm.get("result", "?"),
                           "own": sm.get("ai", {}).get("fighting_share", 0.0),
                           "enemy": sm.get("player", {}).get("fighting_share", 0.0)})
    mem["lessons"], mem["opening_plan"] = lessons, str(data.get("opening_plan") or "")[:PLAN_CHARS]
    mem["history"].append({"after": bid, "what_happened": data.get("what_happened", ""), "lessons": lessons,
                           "opening_plan": mem["opening_plan"], "debrief": text, "info": info})
    path(name, runtime).write_text(json.dumps(mem, indent=1, ensure_ascii=False), encoding="utf-8")
    log.info("memory %s: %d lessons after battle %s (~$%.3f)", name, len(lessons), bid, info.get("api_equiv_usd", 0))
    return mem


def catch_up(name: str, model: str = DEFAULT_MODEL, effort: str = "low", runtime: Path = RUNTIME,
             skip: str | None = None) -> int:
    """Debrief every recorded battle fought with this memory that it does not hold yet, oldest first (the server
    may have been closed before its debrief: battle 20261130-174617). -> how many were debriefed."""
    mem = load(name, runtime)
    done = {b["battle"] for b in mem["battles"]}
    todo = []
    for m in sorted(runtime.glob("meta-*.json")):
        bid = m.stem[5:]
        try:
            meta = json.loads(m.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if meta.get("memory") == name and bid not in done and bid != skip:
            plans = [p for p in _jsonl(runtime / f"plans-{bid}.jsonl") if "plan" in p]
            if len(plans) >= 3:
                todo.append(bid)
    for bid in todo:
        log.info("memory %s: battle %s was not debriefed yet: debriefing it now", name, bid)
        debrief(bid, name, model, effort, runtime)
    return len(todo)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["debrief", "show", "text"])
    ap.add_argument("battle", nargs="?")
    ap.add_argument("--memory", required=True)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--effort", default="low")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    if args.what == "show":
        print(prompt_block(load(args.memory)) or "(empty)")
    elif args.what == "text":  # the debrief the model would read, without asking it
        print(debrief_text(args.battle, load(args.memory))[0])
    else:
        print(prompt_block(debrief(args.battle, args.memory, args.model, args.effort)))


if __name__ == "__main__":
    main()
