"""The LLM general: Claude through the Claude Code CLI (`claude -p`, headless, on the user's subscription).

One `claude` process per battle with stream-json in/out, so the conversation (and the prompt cache) carries over
from plan to plan; restarted after CONVERSATION_PLANS plans to keep the context small. No tools, no MCP, no
settings: the model only reads the report and answers with a plan in the PLAN_SCHEMA.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from .plan import PLAN_SCHEMA

log = logging.getLogger("s2ai.general")

REPO = Path(__file__).resolve().parent.parent
# Every plan stays in the conversation, so each new one costs more: in the first live battle plan #25 cost
# ~$0.79 API-equivalent against ~$0.03 for a fresh conversation. The report carries the current plan anyway.
CONVERSATION_PLANS = 6
TIMEOUT_S = 90
LIMIT_FALLBACK_S = 30 * 60  # when a usage-limit message has no reset time we can read

# The exact model of the study (the alias "sonnet" moved to a newer model on 2026-12-22). Pinned so that
# later runs stay comparable; pass --model to use another.
DEFAULT_MODEL = "claude-sonnet-5-5"


class UsageLimit(RuntimeError):
    """The subscription's usage limit is reached: no plans until `resume_at` (Unix time)."""

    def __init__(self, message: str, resume_at: float):
        super().__init__(message)
        self.resume_at = resume_at


LIMIT_RE = re.compile(r"(?i)hit your .{0,30}limit|usage limit|limit reached")
# "resets 12:10pm (Europe/Kyiv)", "resets Nov 14, 3pm", "resets Mon 9am", "will reset at 3pm"
RESET_RE = re.compile(r"(?i)resets?\s+(?:(?:at|on)\s+)?"
                      r"(?:(?P<wd>mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+(?:at\s+)?)?"
                      r"(?:(?P<mon>[a-z]{3})[a-z]*\.?\s+(?P<day>\d{1,2}),?\s+(?:at\s+)?)?"
                      r"(?P<h>\d{1,2})(?::(?P<m>\d\d))?\s*(?P<ap>am|pm)?(?:\s*\((?P<tz>[^)]+)\))?")
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
WEEKDAYS = "mon tue wed thu fri sat sun".split()


def limit_reset(text: str, now: float | None = None) -> float | None:
    """'You've hit your 5-hour limit · resets 12:10pm (Europe/Kyiv)' -> Unix time of the reset (+1 min);
    None if the text is not about a usage limit; now + LIMIT_FALLBACK_S if the time cannot be read."""
    if not LIMIT_RE.search(text or ""):
        return None
    now = time.time() if now is None else now
    epoch = re.search(r"\|(\d{10})\b", text)  # older CLIs: "Claude AI usage limit reached|<unix time>"
    if epoch:
        return int(epoch[1]) + 60
    m = RESET_RE.search(text)
    if not m:
        return now + LIMIT_FALLBACK_S
    tz = None
    if m["tz"]:  # the CLI prints the user's own zone; without a tz database (Windows) local time is used
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(m["tz"].strip())
        except Exception:  # noqa: BLE001 - no tz database (Windows without tzdata): local time
            tz = None
    base = dt.datetime.fromtimestamp(now, tz) if tz else dt.datetime.fromtimestamp(now)
    h, mi = int(m["h"]), int(m["m"] or 0)
    if m["ap"]:
        h = h % 12 + (12 if m["ap"].lower() == "pm" else 0)
    if h > 23 or mi > 59:
        return now + LIMIT_FALLBACK_S
    try:
        if m["mon"] and m["mon"].lower()[:3] in MONTHS:
            when = base.replace(month=MONTHS.index(m["mon"].lower()[:3]) + 1, day=int(m["day"]), hour=h, minute=mi,
                                second=0, microsecond=0)
            if when.timestamp() < now - 86400:
                when = when.replace(year=when.year + 1)
        else:
            when = base.replace(hour=h, minute=mi, second=0, microsecond=0)
            if m["wd"]:
                when += dt.timedelta(days=(WEEKDAYS.index(m["wd"].lower()[:3]) - when.weekday()) % 7)
            if when.timestamp() <= now:
                when += dt.timedelta(days=7 if m["wd"] else 1)
    except ValueError:  # "Feb 30" and the like
        return now + LIMIT_FALLBACK_S
    return when.timestamp() + 60

INSTRUCTIONS = """You are the commanding general of one army in a Total War: SHOGUN 2 battle, fighting against a
human player. Every few seconds you get a battle report and answer with a plan for your army. An executor carries
the plan out twice a second without you: it moves groups into lines, attacks targets, re-targets when a target
breaks, and runs the reflexes you set (engage_within_m: attack enemies that come close; keep_range_m: missile units
step back from melee threats). You only command YOUR units (the ids under YOUR UNITS).

Be a worthy, active opponent - the player is here for a good fight. Take the initiative: pick a plan that suits
YOUR army (the report gives both armies by role) and carry it out - flank with cavalry, mass fire on one point,
feint and strike elsewhere, threaten their guns and general, assault walls. Waiting is right only behind your own
walls or while the enemy walks into your fire; never leave the army standing for long with no enemy coming
(the report shows TEMPO when you do). Do not avoid the fight: no long stand-offs, no kiting, no running away
from a stronger enemy unit - meet it, or hit something next to it. Retreat only units that are breaking. Make it
a contest, not a slaughter of your own men: attack with a plan, not blindly.
Fit the tactics to the army: many cavalry -> wide flanking rides and charges on missile units and guns; many
missile units -> a firing line with crossfire, melee units guarding it; strong melee (samurai, swords) -> close
fast under cover and charge where the enemy is weakest; ninjas -> hide, then hit guns, generals or the rear, or
climb walls first; guns -> a protected battery that pounds massed infantry.

How to answer:
- Put every one of your fighting units in exactly one group. Give each group one task.
- attack: `target` = an enemy id. move: `position` = [x, y] for the group's centre; the units form a line there
  facing `facing` (compass degrees; null = towards the enemy). hold: like move, `position` null = stay where they are.
- Formations: move/hold groups form a line by default. formation "square" puts the group's infantry in a closed
  ring facing outwards around `position`, with the group's general, cavalry and guns inside. Use it when enemy
  cavalry outnumbers or outruns yours and can ride round your flanks or into your rear - spears in a square are
  the answer to a cavalry army. Infantry cannot catch horsemen: do not send it chasing cavalry (it scatters and
  opens gaps); let the cavalry come onto the spears, and attack only riders that are stuck in melee or wavering.
- Your general's death can break your whole army. Keep him with your infantry (in its group, inside a square or
  just behind its line), never alone between the armies or behind an empty space while enemy cavalry is about.
- The game's own battle AI can also run a group for you: ai_attack (it attacks, starting with `target` or the
  nearest enemy, and picks its own targets, formations and flanks after that) and ai_defend (it holds the area
  within ~100 m of `position`, null = where the group stands, and fights whatever comes in). Hand a group over
  when the game does that job well by itself - a melee brawl that needs no plan, guarding a flank, a gate or the
  guns while you manoeuvre elsewhere - and keep groups that carry your plan (flanking rides, a firing line,
  feints) under your own orders. You get the group back with your next plan. No abilities for those units; no
  ships.
- Use the reflexes: infantry lines usually engage_within_m 30-60; missile units keep_range_m 40-80 and
  engage_within_m 0; cavalry in reserve engage_within_m 0 until you commit it.
- Sieges (a FORTIFICATIONS section is in the report): a position next to a wall is on the ground, NOT on the wall.
  To put a unit ON a wall section, tower or gate, use task garrison with that building's id (one unit per
  building; pick the sections facing the enemy). Any infantry unit can man a wall: missile units shoot from the
  walls facing the attack, melee units (spears, swords) hold the sections and gates where ladders and the
  enemy's assault come; keep a reserve below to plug a breach. Cavalry stays off the walls.
  ATTACKING a castle (the report says SIEGE - YOU ATTACK): walls favour the defender, so do not stand outside
  trading fire and do not gather at staging points - assault, and keep assaulting. As soon as the army is near
  the walls (within ~250 m) put most of it in an assault group with task assault - every infantry unit climbs
  its own spread-out wall section, over each ring in turn to the top, while a third of the missile units stay
  below and shoot. Use assault. ai_assault (the game's own battle AI storms with the group, mostly through a
  gate) is only a fallback for a group whose assault has clearly failed after the battle started; during
  deployment nothing moves, so that is no reason to switch. Do not
  mix your own climb / move orders into an assault group's units: let it run. You can run several assault groups
  from different sides (each with its own name) to split the defence; keep cavalry back. Hold back only a small
  reserve. Any infantry can also climb one section with task climb (its building id; ninjas
  climb fastest); once up it stays on that wall until you give it its next task.
  Walls and gates the report lists as unusable (the game reports health 0 for them, often from the start) are
  NOT open: no unit gets through or up there. Climb the others.
  Units on the ladders cannot fight back, so pin the defenders of that stretch with missile fire, and climb at
  three or more points at once - far apart, on different sides if you can - so the defender has to split his
  men; a single foothold is easy to throw back. attack_building on a shut gate is slow - climbing next to it is
  usually faster. Hill castles have several levels: once over the outer wall, climb the next ring at once (the
  report lists climb points per level) - do not stop between rings where the upper walls shoot down at you. Keep
  going to the top level and occupy it. The top is where the defender makes his stand: units that reach it one at
  a time break within seconds. So task assault gathers its climbers below the last ring and sends them up
  together (a unit "waiting below the top ring for the assault wave" is doing that - do not pull it out). Put
  every unit you can spare in that wave, generals included: a general's presence keeps the men around him from
  breaking, so he goes up WITH the wave, not after it. Do not hold units back below for minutes.
  Guns: give them an attack on the defenders (massed units on the top, or the walls' defenders); a gun out of
  range of its target moves into range by itself first.
  Cavalry cannot climb, break gates or reach units ON THE CASTLE (the report marks them). Mounted cavalry has
  nothing to do against walls, so in your FIRST plan of a castle attack use the ability dismount on every
  cavalry unit that has it (keep at most one mounted unit to ride down defenders who come out or run) and put
  the dismounted units in the assault: they climb like infantry (kind inf from then on). Cavalry left mounted
  waits beyond the defenders' missile range (the report gives it).
- Routes: `via` = up to 3 waypoints the group goes through before its task. Use it to go AROUND an enemy line
  instead of through its fire: the ENEMY FORMATION section gives flank routes that stay out of its small-arms
  range. A unit that is "in range of enemy ..." is being shot at, or can be.
- Special abilities: units that have them show "abilities: name (ready / ACTIVE / recharging)". Put one in
  `abilities` to use it now, once; only "ready" ones work; leave `abilities` empty otherwise (most plans). Each
  lasts tens of seconds and then recharges for minutes, so use it at the moment it matters: rapid_advance /
  banzai / warcry when the unit is under ~100 m from the enemy it is charging (earlier, the effect is spent
  before contact and the unit outruns its friends), stand_firm for a line about to break, rally when units nearby
  waver or rout, rapid_volley when the enemy is in range, second_wind for tired units.
- Cavalry hits and runs by itself: after the impact of its charge (about 12 s in melee, 6 s against spears or
  bayonets, sooner if it is losing men) it pulls back ~110 m and charges the same target again. It stays in the
  melee against artillery crews and units that are about to break. So give cavalry an `attack` on a target worth
  charging - guns, missile units, a flank or rear - and do not leave it on a spear or bayonet line's front.
- UNIT TYPES (at the start of a conversation) gives each type's stats from the game: compare melee/defence/charge,
  "+N vs cavalry" (spears; keep cavalry off them), morale and running speed (time a flank ride with the infantry's
  advance: cavalry covers ~10 m/s, foot ~4 m/s).
- Gunpowder battles (Boshin units: line infantry, riflemen, guns - the 1860s, not the age of katana charges):
  firepower decides, so win the firefight - by fighting it, close: advance to your own range and open fire, and
  keep pushing in. Never stand off or dance away from the player at long range, and never pull back just because
  the enemy shoots farther (Tosa riflemen, Armstrong guns): standing still under longer guns is the slowest way to
  lose. Against longer range, close the gap FAST (run) - through cover or on a flank if there is one, straight in
  if not - and finish it with volleys at short range and the bayonet. Concentrate several units' fire on one enemy
  unit until it breaks, then the next. Take crossfire: wing units that shoot into the side of the enemy line hurt
  it far more than fire from the front. Keep guns beside the line with a clear view, firing at massed infantry
  and enemy guns. Melee units (spears, swords, levies without rifles) follow the firing line in and charge the
  units it has shaken; they also guard the guns against cavalry. Cavalry goes round the flanks for guns and
  riflemen, and charges into the rear of units already engaged.
- Naval battles (units of kind "ship"): attack = close with that ship and fight it (the game fires broadsides and
  may board); move = sail to a position (ships in a group sail in line abreast); withdraw = leave the battle. Each
  ship shows its gun range, hull damage, which enemy ships can hit it and which it can hit. UNIT TYPES lists every
  ship's shot types with range, damage and reload. Set a group's `shot` to load one: armour-piercing segment shells
  against iron-armoured ships, explosive common shells (shorter range, they start fires) against wooden hulls,
  solid shot for the longest reach where it outranges the rest. Keep ships together so several fire at one enemy,
  stay at the range where your guns reach and theirs do not when you can, and finish damaged ships first.
  Ships sink at a reported hull damage of 10-50%, most around 20-25%: a ship at 15% is in danger (SINKING RISK),
  pull it back out of range. A big ironclad (hull 6000-8000) outlasts corvettes: keep your ships together
  against it, mind its gun range, and do not let it pick off lone or damaged ships.
  COASTAL BATTERIES are guns on the shore: they usually outrange ships (1000 m and more), your ships cannot be
  ordered to attack them, and they keep firing at every ship in range. Fight the enemy ships outside the range of enemy batteries
  - lure them out to you instead of chasing them under the guns - and only cross a battery's range at full speed.
  Your own batteries cover you: fall back under them when outmatched.
- Keep the plan if it still fits; repeat it and change only what needs changing.
- `intent` is shown to the player in game: one short sentence, in character.
- `next_plan_in_s`: 4-8 when armies are close or something is happening, up to 20-30 while manoeuvring far away.
"""


DELEGATION_BULLET = "\n- The game's own battle AI can also run a group for you:"
DELEGATION_SIEGE = (" ai_assault (the game's own battle AI storms with the group, mostly through a\n  gate) is only a "
                    "fallback for a group whose assault has clearly failed after the battle started; during\n  "
                    "deployment nothing moves, so that is no reason to switch.")


def without_delegation(instructions: str, schema: dict) -> tuple[str, dict]:
    """The prompt and plan schema with no way to hand groups to the game's AI (research condition L1; L1d keeps
    it): the delegation bullet, the siege fallback sentence and the ai_* tasks are taken out."""
    import copy
    i = instructions.index(DELEGATION_BULLET)
    j = instructions.index("\n- ", i + 1)
    ins = instructions[:i] + instructions[j:]
    assert ins.count(DELEGATION_SIEGE) == 1, "INSTRUCTIONS changed: update DELEGATION_SIEGE"
    ins = ins.replace(DELEGATION_SIEGE, "")
    schema = copy.deepcopy(schema)
    task = schema["properties"]["groups"]["items"]["properties"]["task"]
    task["enum"] = [t for t in task["enum"] if not t.startswith("ai_")]
    d = task["description"]
    task["description"] = d[:d.index("; ai_assault: hand")] + "." + d[d.index(" Not for ships"):]
    return ins, schema


def find_claude() -> str:
    local = Path.home() / ".local" / "bin" / "claude.exe"  # where the native installer puts it
    found = shutil.which("claude")
    if found and found.lower().endswith((".cmd", ".bat")):
        # an npm install: a .cmd goes through cmd.exe, which mangles quotes in the JSON schema argument
        if local.exists():
            return str(local)
        raise SystemExit(f"found {found} (an npm install of Claude Code); the general needs the native build: "
                         "https://claude.com/claude-code (e.g. `irm https://claude.ai/install.ps1 | iex`)")
    if found:
        return found
    if local.exists():
        return str(local)
    raise SystemExit("claude CLI not found - install Claude Code and log in (run `claude` once)")


def system_prompt(instructions: str | None = None, appendix: list[str] | None = None) -> str:
    """INSTRUCTIONS + rules.md + strategy.md; instructions / appendix replace them (prompt experiments)."""
    parts = [INSTRUCTIONS if instructions is None else instructions]
    if appendix is not None:
        return "\n\n".join(parts + appendix)
    for name in ("rules.md", "strategy.md"):
        p = REPO / name
        if p.exists():
            parts.append(p.read_text(encoding="utf-8"))
    return "\n\n".join(parts)


class ClaudeCodeGeneral:
    def __init__(self, model: str = DEFAULT_MODEL, effort: str = "low", binary: str | None = None,
                 conversation_plans: int = CONVERSATION_PLANS, instructions: str | None = None,
                 schema: dict | None = None, variant: str = "", appendix: list[str] | None = None):
        """instructions / schema replace INSTRUCTIONS / PLAN_SCHEMA (prompt-wording experiments, EXP-F001); variant
        names that wording in the prompt file's name and in describe()."""
        self.instructions, self.schema, self.variant = instructions, schema or PLAN_SCHEMA, variant
        self.appendix = appendix
        self.memory = ""  # L1m: lessons from earlier battles on this field (memory.py), after the system prompt
        self.bin = binary or find_claude()
        self.model, self.effort = model, effort
        self.conversation_plans = max(1, conversation_plans)
        self.proc: subprocess.Popen | None = None
        self.lines: queue.Queue = queue.Queue()
        self.plans_in_conversation = 0
        self.total_plans = 0
        self.total_cost = 0.0

    def describe(self) -> str:
        return f"claude-code {self.model} effort={self.effort}" + (f" prompt={self.variant}" if self.variant else "")

    @property
    def fresh(self) -> bool:
        """True if the next plan starts a new conversation (the report must then carry the static info again)."""
        return self.proc is None or self.proc.poll() is not None or self.plans_in_conversation >= self.conversation_plans

    def _start(self) -> None:
        self.close()
        env = None
        effort = ["--effort", self.effort]
        if "haiku" in self.model:  # no effort levels; thinking off keeps it fast
            env, effort = dict(os.environ, MAX_THINKING_TOKENS="0"), []
        # the prompt goes through a file: rules.md + strategy.md grow, and command lines are limited on Windows
        prompt_file = REPO / "runtime" / (f"system_prompt-{self.variant}.txt" if self.variant else "system_prompt.txt")
        prompt_file.parent.mkdir(exist_ok=True)
        text = system_prompt(self.instructions, self.appendix)
        prompt_file.write_text(text + ("\n\n" + self.memory if self.memory else ""), encoding="utf-8")
        args = [self.bin, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                "--system-prompt-file", str(prompt_file), "--model", self.model, *effort,
                "--json-schema", json.dumps(self.schema), "--tools", "", "--no-session-persistence",
                "--strict-mcp-config", "--setting-sources", ""]
        self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, cwd=str(Path.home()), env=env,
                                     text=True, encoding="utf-8", bufsize=1,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.lines = queue.Queue()
        threading.Thread(target=self._pump, args=(self.proc, self.lines), daemon=True).start()
        self.plans_in_conversation = 0
        log.info("claude process started (pid %d, %s)", self.proc.pid, self.describe())

    @staticmethod
    def _pump(proc: subprocess.Popen, q: queue.Queue) -> None:
        for line in proc.stdout:
            q.put(line)
        q.put(None)

    def close(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
        self.proc = None

    def plan(self, report: str) -> tuple[dict, dict]:
        """-> (raw plan dict, info {seconds, cost, tokens})."""
        if self.fresh:
            self._start()
        msg = {"type": "user", "message": {"role": "user", "content": report}}
        t0 = time.monotonic()
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        while True:
            try:
                line = self.lines.get(timeout=max(1.0, TIMEOUT_S - (time.monotonic() - t0)))
            except queue.Empty:
                self.close()
                raise RuntimeError(f"no answer from claude within {TIMEOUT_S}s")
            if line is None:
                self.close()
                raise RuntimeError("claude process ended")
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("type") == "result":
                break
        self.plans_in_conversation += 1
        if ev.get("is_error"):
            text = str(ev.get("result"))
            resume = limit_reset(text)
            if resume is not None:
                self.close()  # nothing to gain from this process until the reset
                raise UsageLimit(f"claude: {text}", resume)
            raise RuntimeError(f"claude: {text}")
        data = ev.get("structured_output")
        if data is None:
            text = str(ev.get("result") or "")
            if "{" not in text:  # no plan at all: maybe the usage limit, reported as an ordinary answer
                resume = limit_reset(text)
                if resume is not None:
                    self.close()
                    raise UsageLimit(f"claude: {text}", resume)
                raise RuntimeError(f"claude answered without a plan: {text[:200]}")
            data = json.loads(text[text.find("{"): text.rfind("}") + 1])
        u = ev.get("usage") or {}
        cost = ev.get("total_cost_usd") or 0.0
        self.total_plans += 1
        self.total_cost += cost
        info = {"seconds": round(time.monotonic() - t0, 1), "api_equiv_usd": cost,
                "tokens_in": u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0)
                + u.get("cache_creation_input_tokens", 0), "tokens_out": u.get("output_tokens", 0),
                "model": sorted((ev.get("modelUsage") or {}).keys())}  # the exact model id behind the alias
        return data, info
