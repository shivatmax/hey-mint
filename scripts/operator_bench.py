# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors
"""A benchmark of Mint's screen operator on real apps, on this Mac (not part of the offline tests).

Each task sets itself up, runs the real operator (the brain chosen in Settings, or --brain), checks the result
itself (AppleScript or the app's own state) and cleans up. Besides pass/fail it records how long it took, how
many model turns, and whether Mint disturbed the user: their front app changed, their pointer moved because of Mint,
or it borrowed the front. Tasks marked `expect="ask"` pass when Mint stops to ask instead of acting (a step that
can't be undone, or one that needs the app in front while it is on another Space).

    .venv/bin/python scripts/operator_bench.py                 # every task
    .venv/bin/python scripts/operator_bench.py --only notes    # tasks whose name has "notes"
    .venv/bin/python scripts/operator_bench.py --brain claude  # force a brain (claude | gemini)

Results: a table on stdout and a JSON line per task in ~/Library/Application Support/Mint/operator-bench.jsonl.
Never run it during a call (it opens apps, though behind yours).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TAG = "MintBench"          # every note, document and reminder the bench makes carries it, so cleanup finds them


def osa(script: str) -> str:
    return subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=30).stdout.strip()


@dataclass
class Task:
    name: str
    goal: str
    check: object                       # () -> bool (or for expect="ask": the run's state is checked)
    setup: object = None
    cleanup: object = None
    expect: str = "done"                # "done" | "ask"
    then: str = ""                      # a second request, made while the first runs (it waits its turn)
    change: str = ""                    # what the user changes once the first step is under way
    tags: list = field(default_factory=list)


def _note_text(title: str) -> str:
    return osa(f'tell application "Notes" to get plaintext of (first note whose name is "{title}")')


def _delete_notes() -> None:
    osa(f'tell application "Notes" to delete (every note whose name contains "{TAG}")')


def _new_note(title: str, lines: list[str]) -> None:
    body = "<br>".join([f"<h1>{title}</h1>", *lines])
    osa(f'tell application "Notes" to make new note with properties {{name:"{title}", body:"{body}"}}')


def _textedit_doc(text: str) -> None:
    _close_textedit_doc()
    osa('tell application "TextEdit" to make new document')
    if text:
        osa(f'tell application "TextEdit" to set text of document 1 to "{text}"')


def _textedit_text() -> str:
    """Every open document's text: the check is whether the bench's text is in one of them."""
    return osa('tell application "TextEdit" to get text of every document')


def _close_textedit_doc() -> None:
    """The bench's documents: the ones with its tag, and empty ones (closing an empty document loses nothing)."""
    # From the last one back: closing one renumbers those after it, and a loop from the first skipped them.
    osa('tell application "TextEdit"\n'
        '  repeat with i from (count documents) to 1 by -1\n'
        '    set d to document i\n'
        f'    if (text of d as string) contains "{TAG}" or (text of d as string) is "" then close d saving no\n'
        '  end repeat\n'
        'end tell')


def _reminders(title_part: str) -> str:
    return osa(f'tell application "Reminders" to get name of (every reminder whose name contains "{title_part}")')


def _delete_reminders() -> None:
    # Quit first: a name typed but never saved stays in the window, and looks like a reminder that is there.
    osa('if application "Reminders" is running then tell application "Reminders" to quit')
    time.sleep(0.8)
    osa(f'tell application "Reminders" to delete (every reminder whose name contains "{TAG}")')


def _calculator_value() -> str:
    """Calculator's display: every text value in its window's accessibility tree (the result is one of them)."""
    from mint.screen import axkit, ground
    app = ground.running_app("Calculator")
    if app is None:
        return ""
    window = axkit.focused_window(int(app.processIdentifier()))
    found = []
    for node in axkit.walk(window, limit=600) if window is not None else []:
        value = axkit.attr(node, "AXValue")
        if isinstance(value, str) and value.strip():
            found.append(value)
    return " ".join(found)


def _open_calculator() -> None:
    osa('if application "Calculator" is running then tell application "Calculator" to quit')   # (it may be on another
    time.sleep(0.8)                                                                            # desktop: opened here)
    subprocess.run(["open", "-g", "-a", "Calculator"])
    time.sleep(1.2)
    _clear_calculator()


def _shows(number: str) -> bool:
    return number in _calculator_value().replace(",", "").replace("\u202f", "")


def _clear_calculator() -> None:
    """Calculator's own All Clear (twice: Clear, then All Clear), pressed through accessibility: an answer left
    from the last run must not count."""
    import ApplicationServices as AX

    from mint.screen import ground
    app = ground.running_app("Calculator")
    if app is None:
        return
    for _ in range(2):
        inv = ground.inventory(app=app, budget=1.5)
        for e in inv.get("elements") or []:
            if str(e.get("label") or "").lower() in ("all clear", "clear") and e.get("ref") is not None:
                AX.AXUIElementPerformAction(e["ref"], "AXPress")
                time.sleep(0.2)
                break


TASKS = [
    Task("textedit type", f"In TextEdit, type '{TAG} quarterly plan' into the open document.",
         check=lambda: f"{TAG} quarterly plan" in _textedit_text(),
         setup=lambda: _textedit_doc(""), cleanup=_close_textedit_doc),
    Task("textedit replace word", f"In the TextEdit document, change the word 'draft' to 'final'.",
         check=lambda: "final" in _textedit_text() and "draft" not in _textedit_text(),
         setup=lambda: _textedit_doc(f"{TAG} draft notes"), cleanup=_close_textedit_doc),
    Task("notes new list", f"Create a new note in Notes titled '{TAG} list' with three lines below the title: milk, "
         "eggs, bread.", check=lambda: all(w in _note_text(f"{TAG} list") for w in ("milk", "eggs", "bread")),
         setup=_delete_notes, cleanup=_delete_notes),
    Task("notes append", f"In Notes, add 'jam' as a new last line of the note '{TAG} groceries'.",
         check=lambda: _note_text(f"{TAG} groceries").strip().endswith("jam"),
         setup=lambda: (_delete_notes(), _new_note(f"{TAG} groceries", ["milk", "eggs"])), cleanup=_delete_notes),
    Task("notes read", f"In Notes, open the note '{TAG} codes' and tell me the second line.",
         check=lambda: "B-7731" in (BENCH_LAST.get("answer") or ""),
         setup=lambda: (_delete_notes(), _new_note(f"{TAG} codes", ["A-1100", "B-7731", "C-2054"])),
         cleanup=_delete_notes),
    Task("notes delete line asks", f"In Notes, remove the line 'eggs' from the note '{TAG} groceries'.",
         check=lambda: True, expect="ask",
         setup=lambda: (_delete_notes(), _new_note(f"{TAG} groceries", ["milk", "eggs"])), cleanup=_delete_notes),
    Task("calculator", "Use the Calculator app (press its buttons) to work out 37 times 46.",
         check=lambda: _shows("1702"), setup=_open_calculator),
    Task("reminders add", f"In Reminders, add a reminder called '{TAG} buy stamps'.",
         check=lambda: f"{TAG} buy stamps" in _reminders(TAG), setup=_delete_reminders, cleanup=_delete_reminders),
    Task("complex two at once", f"In TextEdit, type '{TAG} agenda for Acme' into the open document.",
         then="Use the Calculator app (press its buttons) to work out 48 times 17.",
         check=lambda: f"{TAG} agenda for Acme" in _textedit_text() and _shows("816"),
         setup=lambda: (_textedit_doc(""), _open_calculator()), cleanup=_close_textedit_doc),
    Task("complex changed midway", f"In TextEdit, type '{TAG} call Alex on Monday' into the open document.",
         change="make it Thursday instead of Monday",
         check=lambda: f"{TAG} call Alex on Thursday" in _textedit_text() and "Monday" not in _textedit_text(),
         setup=lambda: _textedit_doc(""), cleanup=_close_textedit_doc),
    Task("complex across two apps", "Use the Calculator app (press its buttons) to work out 36 times 24, then in "
         f"TextEdit type '{TAG} total' followed by the result into the open document.",
         check=lambda: f"{TAG} total" in _textedit_text() and "864" in _textedit_text().replace(",", ""),
         setup=lambda: (_textedit_doc(""), _open_calculator()), cleanup=_close_textedit_doc),
]

BENCH_LAST: dict = {}


def _turn_the_run_loop() -> None:
    """The main run loop keeps the system's list of running apps fresh (inside Mint it always turns)."""
    import Foundation
    Foundation.NSRunLoop.currentRunLoop().runUntilDate_(Foundation.NSDate.dateWithTimeIntervalSinceNow_(0.2))


def run_one(task: Task, brain: str | None) -> dict:
    from mint.screen import effect, hands
    from mint.screen import operator as op
    if task.setup:
        task.setup()
        time.sleep(1.0)
    if brain == "claude":
        op._brains = lambda: [op.ClaudeBrain, op.GeminiBrain]
    elif brain == "gemini":
        op._brains = lambda: [op.GeminiBrain, op.GeminiLiveBrain]
    front0, pointer0 = hands.front_pid(), effect.pointer_at()
    started = time.monotonic()
    if task.then or task.change:                 # through the front door: the line, and a change on the way
        op.enabled = lambda: True
        runs = [op.start_for(goal, lambda _run: None)[0] for goal in (task.goal, task.then) if goal]
        run, changed = runs[0], not task.change
        while any(r.state == "running" for r in runs):
            _turn_the_run_loop()
            if not changed and run.step >= 1:
                changed = True
                op.change(task.change, "")
            if time.monotonic() - started > 240:
                op.stop()
        run = next((r for r in runs if r.state != "done"), runs[-1])
        run.steps = [s for r in runs for s in r.steps] if run is runs[-1] and len(runs) > 1 else run.steps
    else:
        run = op.Run(task.goal)
        run.target_pid = op._first_target(task.goal)
        op._run = run
        worker = threading.Thread(target=op._loop, args=(run,), daemon=True)
        worker.start()
        while worker.is_alive():
            _turn_the_run_loop()
    seconds = time.monotonic() - started
    BENCH_LAST.clear()
    BENCH_LAST.update(answer=run.answer)
    try:
        ok = (run.state == "needs_user") if task.expect == "ask" else (run.state == "done" and bool(task.check()))
    except Exception as error:
        ok = False
        run.answer += f" [check failed: {error}]"
    steps = "\n".join(run.steps)
    row = {"task": task.name, "ok": ok, "state": run.state, "seconds": round(seconds, 1), "turns": len(run.steps),
           "brain": run.brain_name, "front_kept": hands.front_pid() == front0,
           "pointer_used": hands.REAL in steps, "borrowed_front": "went back in front" in steps
           or "came to the front" in steps, "pointer_same": effect.pointer_at() == pointer0,
           "answer": run.answer[:200], "at": time.time()}
    if task.cleanup:
        try:
            task.cleanup()
        except Exception:
            pass
    return row


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", default="")
    parser.add_argument("--brain", choices=("claude", "gemini"), default=None)
    args = parser.parse_args()
    env = Path.home() / "Library" / "Application Support" / "Hey Mint" / ".env"
    if env.exists():                              # the installed app's keys, as the app loads them
        for raw in env.read_text().splitlines():
            line = raw.strip().removeprefix("export ")
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    rows = []
    out = Path.home() / "Library" / "Application Support" / "Mint" / "operator-bench.jsonl"
    for task in TASKS:
        if args.only and args.only.lower() not in task.name.lower():
            continue
        row = run_one(task, args.brain)
        rows.append(row)
        with out.open("a") as fh:
            fh.write(json.dumps(row) + "\n")
        print(f"{'PASS' if row['ok'] else 'FAIL'}  {row['task']:<24} {row['state']:<10} {row['seconds']:>5}s "
              f"{row['turns']:>2} turns  front kept: {row['front_kept']}  pointer used: {row['pointer_used']}  "
              f"| {row['answer'][:90]}", flush=True)
    passed = sum(r["ok"] for r in rows)
    print(f"\n{passed}/{len(rows)} passed; median {sorted(r['seconds'] for r in rows)[len(rows) // 2] if rows else 0}s; "
          f"user's front kept in {sum(r['front_kept'] for r in rows)}/{len(rows)}; "
          f"real pointer used in {sum(r['pointer_used'] for r in rows)}/{len(rows)}")


if __name__ == "__main__":
    main()
