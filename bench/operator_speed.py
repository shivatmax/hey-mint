# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""How fast is Mint's screen work? The real operator loop against a pretend app, offline and repeatable.

`operator._loop` runs as it is (its checks, its parsing, its pauses) with a pretend screen, pretend controls, pretend
hands and a pretend Claude session that writes a scripted reply at a set speed. Time is virtual: nothing sleeps, so a
run takes a second and gives the same numbers every time. Nothing on the Mac is looked at, clicked or written.

    .venv/bin/python bench/operator_speed.py                       # the table
    .venv/bin/python bench/operator_speed.py --json now.json       # ... and the numbers
    .venv/bin/python bench/operator_speed.py --compare old.json    # ... against an earlier run
    .venv/bin/python bench/operator_speed.py --no-stream           # steps only when the reply is complete
    .venv/bin/python bench/operator_speed.py --from-log            # step times of your own real runs (mint.log)

The delays are settings, not measurements of this run: see DELAYS (taken from real step times and from timing
Claude's replies, Dec 2026). So the numbers compare two versions of Mint's loop, not two Macs or two models."""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import statistics
import sys
import tempfile
import time as real_time
import types
from contextlib import nullcontext
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Seconds (or characters a second). Each is varied a little per call, from a fixed seed.
DELAYS = {
    "first_word": 1.30,         # the model, from the request to the first characters of its reply
    "chars_per_s": 800.0,       # ... then how fast it writes
    "chunk": 24,                # characters in one streamed piece
    "capture": 0.07,            # a picture of the window
    "read": 0.20,               # its controls (accessibility)
    "click": 0.25, "type": 0.35, "key": 0.20, "scroll": 0.25, "menu": 0.60, "select": 0.25, "reveal": 0.25,
    "hover": 0.20,
}
STAGES = ("look", "settle", "read", "think", "act")


class Clock:
    """Virtual time: sleep() just moves it on. Stands in for the `time` module inside the operator."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    perf_counter = monotonic

    def time(self) -> float:
        return 1_900_000_000.0 + self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(0.0, float(seconds))

    def until(self, at: float) -> None:
        self.now = max(self.now, at)

    def strftime(self, *args):
        return real_time.strftime(*args)


# --- the jobs ----------------------------------------------------------------------------------------------------

def _say(action: str, **fields) -> dict:
    """A reply in the order Mint asks for: what it thinks, the kind, then the details (steps last)."""
    thought = fields.pop("thought", "I see the window; this is the next thing to do for the request.")
    return {"thought": thought, "plan_step": 1, "action": action, **fields}


def _steps(*steps: dict, **fields) -> dict:
    fields = {"risky": False, **fields}
    return _say("steps", **fields, steps=list(steps))


def _click(element: int, label: str) -> dict:
    return {"action": "click", "element": element, "label": label}


def _type(text: str, **more) -> dict:
    return {"action": "type", "text": text, **more}


FORM = ["First name", "Last name", "Email", "Company", "City"]

JOBS = {
    "fill a form": {
        "goal": "Fill in the Acme contact form for Alex Rivera, alex@example.com, Acme, Pune.",
        "elements": [("AXTextField", f) for f in FORM] + [("AXButton", "Save draft")],
        "turns": [
            _steps(_click(1, "First name"), _type("Alex", at="all"), _click(2, "Last name"), _type("Rivera", at="all"),
                   _click(3, "Email"), _type("alex@example.com", at="all"), {"action": "wait", "seconds": 1},
                   {"action": "verify", "text": "alex@example.com"}, thought="An empty form; fill it in order."),
            _steps(_click(4, "Company"), _type("Acme", at="all"), _click(5, "City"), _type("Pune", at="all"),
                   {"action": "verify", "text": "Pune"}),
            _say("done", answer="The form is filled in."),
        ],
    },
    "search and open": {
        "goal": "Search Files for the Acme invoice and open it.",
        "elements": [("AXSearchField", "Search"), ("AXRow", "Acme invoice March"), ("AXButton", "Open")],
        "turns": [
            _steps(_click(1, "Search"), _type("Acme invoice", enter=True), {"action": "verify", "text": "Acme invoice"}),
            _steps(_click(2, "Acme invoice March"), _click(3, "Open")),
            _say("done", answer="Opened it."),
        ],
    },
    "long list": {
        "goal": "In the list, find the Zurich row and select it.",
        "elements": [("AXRow", f"Office {n}") for n in range(1, 9)] + [("AXRow", "Zurich")],
        "turns": [
            _say("scroll", x=600, y=400, direction="down", amount=8),
            _say("scroll", x=600, y=400, direction="down", amount=12),
            _steps({"action": "reveal", "text": "Zurich"}, {"action": "click", "element": 9, "label": "Zurich"},
                   {"action": "verify", "text": "Zurich"}),
            _say("done", answer="Zurich is selected."),
        ],
    },
    "menu": {
        "goal": "Sort the list by date and check the Date column shows.",
        "elements": [("AXButton", "Date"), ("AXRow", "Report 1")],
        "turns": [
            _say("menu", path="View > Sort By > Date Modified"),
            _steps(_click(1, "Date"), {"action": "key", "keys": "down"}, {"action": "key", "keys": "down"},
                   {"action": "verify", "text": "Date"}),
            _say("done", answer="Sorted by date."),
        ],
    },
    "a step fails": {
        "goal": "Fill the name and city fields.",
        "elements": [("AXTextField", "First name"), ("AXTextField", "City")],
        "turns": [
            _steps(_click(1, "First name"), _type("Alex"), _click(9, "Town"), _type("Pune"),
                   {"action": "verify", "text": "Pune"}),
            _steps(_click(2, "City"), _type("Pune"), {"action": "verify", "text": "Pune"}),
            _say("done", answer="Both are filled in."),
        ],
    },
}


# --- the pretend app, hands and model ----------------------------------------------------------------------------

class World:
    def __init__(self, job: str, clock: Clock, delays: dict, jitter: bool, seed: int) -> None:
        self.job, self.spec, self.clock, self.delays = job, JOBS[job], clock, delays
        # Separate dice for the model and the app: running steps earlier must not change what either takes.
        self.model_dice = random.Random(f"{seed}/{job}/model")
        self.app_dice = random.Random(f"{seed}/{job}/app")
        self.jitter = jitter
        self.turn = 0
        self.screen = 0                 # changes with every action: the picture shows it
        self.typed: list[str] = []
        self.actions: list[tuple[float, str]] = []       # (virtual time it began, kind)
        self.calls = self.pictures = 0

    def takes(self, what: str, dice: random.Random | None = None) -> float:
        base = self.delays[what]
        return base * (dice or self.app_dice).uniform(0.75, 1.35) if self.jitter else base

    def shot(self, op):
        from PIL import Image, ImageDraw
        image = Image.new("RGB", (640, 400), (235, 235, 235))
        draw = ImageDraw.Draw(image)
        draw.rectangle((10, 10, 30 + 7 * (self.screen % 80), 30 + 5 * (self.screen % 60)), fill=(40, 40, 40))
        shot = op.Shot(1, image, (0.0, 0.0), 1.0, image.size, 0, "Acme", "New contact")
        shot.pid = 4242
        return shot

    def elements(self, shot) -> None:
        listed = []
        for n, (role, label) in enumerate(self.spec["elements"], start=1):
            y = 40 + 34 * n
            listed.append((n, role, label, (200, y), {"role": role, "label": label, "box": (150, y - 12, 100, 24),
                                                      "value": " ".join(self.typed)}))
        shot.elements = listed
        shot.inv = {"elements": [e for *_x, e in listed]}

    def did(self, kind: str, text: str = "") -> None:
        self.actions.append((self.clock.now, kind))
        self.clock.sleep(self.takes(kind))
        self.screen += 1
        if text:
            self.typed.append(text)


class Done:
    done, detail = True, ""

    def words(self, what: str) -> str:
        return what + " (confirmed: the app changed)"


class Session:
    """A pretend Claude session: the next scripted reply, written out at the set speed."""
    model = "pretend"

    def __init__(self, world: World) -> None:
        self.world = world

    def alive(self) -> bool:
        return True

    def close(self) -> None:
        pass

    def ask(self, content, timeout, on_text=None) -> str:
        w = self.world
        w.calls += 1
        w.pictures += sum(1 for part in content if isinstance(part, dict) and part.get("type") == "image") \
            if isinstance(content, list) else 0
        turns = w.spec["turns"]
        reply = json.dumps(turns[min(w.turn, len(turns) - 1)])
        w.turn += 1
        start = w.clock.now + w.takes("first_word", w.model_dice)
        speed = w.delays["chars_per_s"] * (w.model_dice.uniform(0.8, 1.2) if w.jitter else 1.0)
        size = int(w.delays["chunk"])
        for at in range(0, len(reply), size):
            piece = reply[at:at + size]
            w.clock.until(start + (at + len(piece)) / speed)     # pieces written while a step ran are waiting
            if on_text is not None:
                on_text(piece)
        w.clock.until(start + len(reply) / speed)
        return reply


class _Front:
    ok, borrowed = True, False

    def __init__(self, pid) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _install(op, world: World, took: list, patch) -> None:
    """Everything of the outside world the loop touches, replaced. patch(owner, name, value)."""
    from mint.agents import claude_plan
    from mint.app import control
    from mint.core import llm
    from mint.screen import browser_page, hands, repeat, stale
    from mint.tools import harness

    clock = world.clock
    patch(op, "time", clock)

    def capture(*a, **k):
        clock.sleep(world.takes("capture"))
        return world.shot(op)

    def read_elements(shot, **k):
        clock.sleep(world.takes("read"))
        world.elements(shot)

    def timed(step, stages):
        took.append(dict(stages))
        return ""

    patch(op, "capture", capture)
    patch(op, "read_elements", read_elements)
    patch(op, "_timed", timed)
    patch(op, "_brains", lambda: [])
    patch(op, "_brain", lambda goal: op.ClaudeBrain(goal))
    patch(op, "_stay_here", lambda brain, run: brain)
    for name in ("_trace", "_journal", "_remember_run", "_note_step", "_write_report", "_follow", "_save_step"):
        patch(op, name, lambda *a, **k: None)
    patch(op, "_my_turn", lambda kind: nullcontext())
    patch(claude_plan, "seeing_session", lambda system, which=None, **k: Session(world))
    patch(control, "stopped", lambda: False)
    patch(control, "generation", lambda: 1)
    patch(repeat, "enabled", lambda: False)
    patch(repeat, "ended", lambda run: None)
    patch(browser_page, "loading", lambda pid: False)
    patch(browser_page, "focused_field", lambda pid: ("", ""))
    patch(llm, "think", lambda *a, **k: {"irreversible": False})
    patch(stale, "check", lambda shot, target, point: types.SimpleNamespace(ok=True, point=point, reason=""))

    def click(*a, **k):
        world.did("click")
        return Done()

    def type_text(text, **k):
        world.did("type", text)
        return Done()

    for name, fake in {"click": click, "type_text": type_text,
                       "keys": lambda *a, **k: (world.did("key"), Done())[1],
                       "scroll": lambda *a, **k: (world.did("scroll"), Done())[1],
                       "hover": lambda *a, **k: (world.did("hover"), Done())[1],
                       "select_text": lambda *a, **k: (world.did("select"), Done())[1],
                       "reveal": lambda *a, **k: (world.did("reveal"), Done())[1],
                       "front_pid": lambda: 4242, "reset": lambda: None, "new_step": lambda pid: None,
                       "needs_front": lambda pid: None, "Front": _Front}.items():
        patch(hands, name, fake)
    patch(harness, "menu", lambda args: (world.did("menu"), f"Chose {args.get('path')}")[1])


def run_job(name: str, stream: bool = True, jitter: bool = True, seed: int = 1, delays: dict | None = None) -> dict:
    """One job through the real loop -> {"total", "first_action", "steps": [stage times], ...}."""
    from mint.core import prefs
    from mint.screen import operator as op

    saved: list = []

    def patch(owner, attr, value):
        saved.append((owner, attr, getattr(owner, attr, None)))
        setattr(owner, attr, value)

    clock = Clock()
    world = World(name, clock, {**DELAYS, **(delays or {})}, jitter, seed)
    took: list[dict] = []
    get = prefs.get
    patch(prefs, "get", lambda key: stream if key == "operator_stream" else get(key))
    _install(op, world, took, patch)
    try:
        for held in (op._paused, op._parked, op._parked_before, op._queue):
            held.clear()
        run = op.Run(world.spec["goal"])
        run.started = started = clock.now
        op._loop(run)
    finally:
        for owner, attr, value in reversed(saved):
            setattr(owner, attr, value)
    return {"job": name, "state": run.state, "answer": run.answer, "total": clock.now - started,
            "first_action": world.actions[0][0] - started if world.actions else None,
            "actions": [kind for _at, kind in world.actions], "typed": world.typed, "lines": run.steps,
            "stages": took, "model_calls": world.calls, "pictures": world.pictures}


# --- the numbers ---------------------------------------------------------------------------------------------------

def percentile(values: list, p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    at = (len(ordered) - 1) * p / 100.0
    low = int(at)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (at - low)


def _spread(values: list) -> dict:
    return {"p50": round(percentile(values, 50), 3), "p95": round(percentile(values, 95), 3), "n": len(values)}


def bench(stream: bool = True, repeats: int = 20, jitter: bool = True) -> dict:
    out: dict = {"stream": stream, "repeats": repeats, "jobs": {}}
    every: dict = {stage: [] for stage in STAGES}
    totals, firsts = [], []
    for name in JOBS:
        runs = [run_job(name, stream=stream, jitter=jitter, seed=seed) for seed in range(1, repeats + 1)]
        stages = {stage: [s[stage] for r in runs for s in r["stages"] if stage in s] for stage in STAGES}
        for stage, values in stages.items():
            every[stage] += values
        totals += [r["total"] for r in runs]
        firsts += [r["first_action"] for r in runs if r["first_action"] is not None]
        out["jobs"][name] = {
            "state": sorted({r["state"] for r in runs}),
            "total": _spread([r["total"] for r in runs]),
            "first_action": _spread([r["first_action"] for r in runs if r["first_action"] is not None]),
            "model_calls": statistics.median(r["model_calls"] for r in runs),
            "pictures": statistics.median(r["pictures"] for r in runs),
            "actions": statistics.median(len(r["actions"]) for r in runs),
            "stages": {stage: _spread(values) for stage, values in stages.items()},
        }
    out["stages"] = {stage: _spread(values) for stage, values in every.items()}
    out["total"] = _spread(totals)
    out["first_action"] = _spread(firsts)
    return out


def table(now: dict, old: dict | None = None) -> str:
    def cell(a: dict, b: dict | None) -> str:
        said = f"{a['p50']:6.2f} /{a['p95']:6.2f}"
        return said + (f"  ({a['p50'] - b['p50']:+.2f} / {a['p95'] - b['p95']:+.2f})" if b else "")

    was = (old or {}).get("jobs", {})
    lines = [f"Screen work, virtual seconds, p50 / p95 over {now['repeats']} runs a job"
             + (" (change from the other run in brackets)" if old else "")
             + ("" if now["stream"] else " - streaming off"), ""]
    lines.append(f"{'stage, per step':<18}p50 /   p95")
    for stage in STAGES:
        lines.append(f"  {stage:<16}{cell(now['stages'][stage], (old or {}).get('stages', {}).get(stage))}")
    lines.append("")
    for name, job in now["jobs"].items():
        b = was.get(name)
        lines.append(f"{name}  [{', '.join(job['state'])}]  model calls {job['model_calls']:g}, "
                     f"pictures {job['pictures']:g}, actions {job['actions']:g}")
        lines.append(f"  {'first action':<16}{cell(job['first_action'], b and b['first_action'])}")
        lines.append(f"  {'finished':<16}{cell(job['total'], b and b['total'])}")
    lines += ["", f"all jobs: first action {cell(now['first_action'], old and old['first_action'])}",
              f"          finished     {cell(now['total'], old and old['total'])}"]
    return "\n".join(lines)


_LOGGED = re.compile(r"(?:operator step \d+ times:|\"took\": \")\s*((?:(?:look|read|think|act|settle) [\d.]+s(?:, )?)+)")


def from_log(paths: list[str]) -> dict:
    """The step times Mint logs in real runs (mint.log "operator step N times: ...", tools.log "took") -> per stage
    p50/p95. Only the times are read."""
    stages: dict = {stage: [] for stage in STAGES}
    for path in paths:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    found = _LOGGED.search(line)
                    if found:
                        for stage, value in re.findall(r"(\w+) ([\d.]+)s", found.group(1)):
                            stages[stage].append(float(value))
        except OSError:
            continue
    return {stage: _spread(values) for stage, values in stages.items()}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repeats", type=int, default=20)
    ap.add_argument("--no-stream", action="store_true", help="steps only once the reply is complete")
    ap.add_argument("--no-jitter", action="store_true", help="every delay exactly as set")
    ap.add_argument("--json", help="write the numbers here")
    ap.add_argument("--compare", help="an earlier --json file to set against")
    ap.add_argument("--from-log", nargs="*", metavar="LOG", help="summarise real runs' step times instead")
    args = ap.parse_args(argv)
    if args.from_log is not None:
        logs = Path.home() / "Library/Logs/Mint"
        found = from_log(args.from_log or [str(p) for p in sorted(logs.glob("tools.log*"))])
        print(f"{'stage':<10}{'p50':>8}{'p95':>8}{'steps':>8}")
        for stage, s in found.items():
            print(f"{stage:<10}{s['p50']:8.2f}{s['p95']:8.2f}{s['n']:8d}")
        return 0
    from mint.core import prefs
    with tempfile.TemporaryDirectory() as scratch:          # never the user's settings
        prefs.PATH = Path(scratch) / "settings.json"
        now = bench(stream=not args.no_stream, repeats=args.repeats, jitter=not args.no_jitter)
    old = json.loads(Path(args.compare).read_text()) if args.compare else None
    print(table(now, old))
    if args.json:
        Path(args.json).write_text(json.dumps(now, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    os.environ.setdefault("MINT_BENCH", "1")
    sys.exit(main())
