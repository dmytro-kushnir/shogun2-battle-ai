"""Ask the real general (Claude Code) for one plan on a recorded battle, without the game.

    .venv\\Scripts\\python tools\\try_general.py runtime\\battle-<id>.jsonl [--at 60] [--ai 2] [--model ...]
    .venv\\Scripts\\python tools\\try_general.py runtime\\battle-<id>.jsonl --at 60 --report-only   # no model call
    .venv\\Scripts\\python tools\\try_general.py runtime\\battle-<id>.jsonl --at 60 --prompt-variant F3

Prints the report the model sees, the plan, any validation problems and the orders the executor would send.
--prompt-variant picks a wording of the prompt from research/framing.py (EXP-F001); F0 = the current prompt.
"""
import argparse
import json
import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from s2ai import report  # noqa: E402
from s2ai.executor import Executor  # noqa: E402
from s2ai.gamedata import ability_timings, unit_abilities, unit_stats  # noqa: E402
from s2ai.general import ClaudeCodeGeneral  # noqa: E402
from s2ai.general import DEFAULT_MODEL  # noqa: E402
from s2ai.link import GameLink  # noqa: E402
from s2ai.plan import validate  # noqa: E402
from s2ai.server import guess_ai_alliance  # noqa: E402


class Replayed:
    """A recorded battle replayed up to a time through the same link the server uses (terrain, morale history,
    buildings), with the report the general would have got then."""

    def __init__(self, stream, at: float, ai: int | None = None):
        stream = pathlib.Path(stream)
        link = GameLink.__new__(GameLink)
        link.runtime, link.battle = stream.parent, None
        bid = stream.stem[len("battle-"):]
        start = None
        for line in stream.read_text().splitlines():
            if not line.strip():
                continue
            m = json.loads(line)
            start = start or (m if m["type"] == "battle_start" else None)
            link._absorb(bid, m)
            if m["type"] == "state" and m["t"] >= at:
                break
        b = self.battle = link.battle
        self.bid = bid
        try:  # the side the server recorded wins over a guess from the armies
            recorded = json.loads((stream.parent / f"meta-{bid}.json").read_text(encoding="utf-8")).get("ai")
        except (OSError, ValueError):
            recorded = None
        self.ai = ai or recorded or guess_ai_alliance(start)
        self.abilities = unit_abilities()
        stats = unit_stats()
        self.ex = Executor(self.ai, ability_timings(), stats)
        self.text, self.units = report.build(
            b.static, b.state, self.ai, b.events, None, None, b.buildings, b.terrain, b.morale, self.abilities,
            ability_state=lambda uid, a: self.ex.ability_text(uid, a, b.state["t"]), unit_stats=stats,
            unit_note=self.ex.unit_note)

    def validate(self, raw: dict) -> tuple[dict, list[str]]:
        ai, units = self.ai, self.units
        return validate(raw, {u.id for u in units if u.alliance == ai}, {u.id for u in units if u.alliance != ai},
                        {f["id"] for f in report.fortifications(self.battle.buildings)},
                        {u.id: self.abilities.get(u.type, []) for u in units if u.alliance == ai})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("stream")
    ap.add_argument("--at", type=float, default=60.0, help="battle time (s) of the state to plan on")
    ap.add_argument("--ai", type=int)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--effort", default="low")
    ap.add_argument("--prompt-variant", help="a wording from research/framing.py VARIANTS (EXP-F001)")
    ap.add_argument("--report-only", action="store_true", help="print the report, do not ask the model")
    args = ap.parse_args()

    r = Replayed(args.stream, args.at, args.ai)
    print(r.text)
    if args.report_only:
        return
    print("\n" + "=" * 100)
    back = None
    if args.prompt_variant:
        sys.path.insert(0, str(REPO / "research"))
        import framing
        v = framing.variant(args.prompt_variant, r.text)
        general = ClaudeCodeGeneral(model=args.model, effort=args.effort, instructions=v.instructions,
                                    schema=v.schema, variant=v.name)
        back = v.to_plan
    else:
        general = ClaudeCodeGeneral(model=args.model, effort=args.effort)
    raw, info = general.plan(r.text)
    general.close()
    if back:
        raw = back(raw)
    plan, problems = r.validate(raw)
    state = r.battle.state
    print(f"PLAN ({general.describe()}) in {info['seconds']}s, {info['tokens_in']} in / {info['tokens_out']} out "
          f"tokens, ~${info['api_equiv_usd']:.3f} API-equivalent")
    print(json.dumps(plan, indent=1))
    problems += r.ex.set_plan(plan, r.units, state["t"])
    for p in problems:
        print("PROBLEM:", p)
    take, orders = r.ex.tick(r.units, state["t"])
    print(f"\nexecutor: controls {len(take)} units, sends {len(orders)} orders, e.g.:")
    for o in orders[:8]:
        print("  ", o)


if __name__ == "__main__":
    main()
