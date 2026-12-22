"""Export the study's data for release: research/study-v1/ (or --out).

    .venv\\Scripts\\python tools\\export_study.py            # writes research/study-v1/
    .venv\\Scripts\\python tools\\export_study.py --check    # only list what would be written

Copies, for every battle of a study condition (excluded runs too; their meta says why):
  meta-<id>.json, summary-<id>.json, speed-<id>.json   as recorded
  plans-<id>.jsonl                                    each plan with the report it answered, minus the report's
                                                      UNIT TYPES block (unit statistics read from the game's
                                                      database); everything else in the report is the server's
                                                      own text about the battle state
the lesson files written by the general (memory-*.json), the derived tables analysis.csv and order_check.csv,
the menu-framing samples (framing.jsonl), plus battles.csv (one row per battle).
Raw recordings (battle-<id>.jsonl, 1.3 GB) and order logs stay local; nothing from the game's files is copied.
The analysis scripts read this folder with S2AI_RUNTIME=research/study-v1.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime"
STUDY = ("B0-SEKIP", "B1-SEKIP", "L1-SEKIP", "L1m-SEKIP", "DUEL-A", "DUEL-B", "DUEL-Bm", "DUEL-SS", "DUEL-SSx")
MEMORIES = ("memory-SEKIP.json", "memory-DUEL-north.json")
# derived tables and the menu-framing samples (EXP-F001; plans only, no reports)
EXTRA = ("analysis.csv", "order_check.csv", "framing.jsonl")
UNIT_TYPES = re.compile(r"\nUNIT TYPES \(.*?(?=\n\n|\Z)", re.S)


def strip_report(text: str) -> str:
    return UNIT_TYPES.sub("\nUNIT TYPES: omitted from the released data (statistics from the game's database).", text)


def study_battles() -> list[tuple[str, dict]]:
    out = []
    for p in sorted(RUNTIME.glob("meta-*.json")):
        m = json.loads(p.read_text(encoding="utf-8"))
        if m.get("condition") in STUDY:
            out.append((p.stem[len("meta-"):], m))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=ROOT / "research" / "study-v1")
    ap.add_argument("--check", action="store_true", help="list, do not write")
    a = ap.parse_args()
    battles = study_battles()
    if a.check:
        for bid, m in battles:
            print(bid, m.get("condition"), "EXCLUDE" if m.get("exclude") else "", m.get("note", ""))
        print(len(battles), "battles")
        return 0
    a.out.mkdir(parents=True, exist_ok=True)
    for old in a.out.iterdir():  # README.md is written by hand and kept
        if old.is_file() and old.name != "README.md":
            old.unlink()
    rows, stripped = [], 0
    for bid, m in battles:
        for name in (f"meta-{bid}.json", f"summary-{bid}.json", f"speed-{bid}.json"):
            if (RUNTIME / name).exists():
                shutil.copy2(RUNTIME / name, a.out / name)
        src = RUNTIME / f"plans-{bid}.jsonl"
        if src.exists():
            with src.open(encoding="utf-8") as f, (a.out / src.name).open("w", encoding="utf-8", newline="\n") as g:
                for line in f:
                    r = json.loads(line)
                    if isinstance(r.get("report"), str):
                        new = strip_report(r["report"])
                        stripped += new != r["report"]
                        r["report"] = new
                    g.write(json.dumps(r, ensure_ascii=False) + "\n")
        s = {}
        if (RUNTIME / f"summary-{bid}.json").exists():
            s = json.loads((RUNTIME / f"summary-{bid}.json").read_text(encoding="utf-8"))
        rows.append({"battle": bid, "condition": m.get("condition"), "commander": m.get("commander"),
                     "enemy": m.get("enemy") or "", "ai_alliance": m.get("ai"), "memory": m.get("memory") or "",
                     "commit": m.get("commit"), "exclude": m.get("exclude") or "", "note": m.get("note") or "",
                     "has_summary": bool(s)})
    for name in MEMORIES + EXTRA:
        if (RUNTIME / name).exists():
            shutil.copy2(RUNTIME / name, a.out / name)
    with (a.out / "battles.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    # nothing from the game's database may remain
    left = [p.name for p in a.out.glob("plans-*.jsonl") if "\nUNIT TYPES (" in p.read_text(encoding="utf-8")]
    if left:
        print("UNIT TYPES left in", left, file=sys.stderr)
        return 1
    print(f"{len(rows)} battles -> {a.out} ({stripped} reports had UNIT TYPES removed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
