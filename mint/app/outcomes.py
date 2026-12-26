# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""How things ended, kept where they can be found again: the island's quiet result card and the menu bar's "Recent".

The last few only, in memory (nothing typed, no screen text goes to disk). The menu bar item belongs to Mint Lite,
another process, so the full Mint writes what that menu needs (is something running, is a question waiting, the recent
rows) to a small file next to its other Lite files, only when it changes (publish(), from the UI's own poll)."""

from __future__ import annotations

import logging
import re
import sys
import threading
import time

log = logging.getLogger("mint.app.outcomes")

KEEP = 10
UNSEEN = 600.0               # s a card waits to be seen (an expired question: an hour) before it is only in "Recent"
SHOWS = {"done": 12.0, "stopped": 60.0, "failed": 60.0, "expired": 120.0, "unanswered": 120.0}
WORDS = {"done": "Done", "failed": "Couldn't finish", "stopped": "Stopped", "expired": "No answer",
         "unanswered": "No answer"}
_items: list = []            # newest first
_lock = threading.Lock()
_published: list = [None]


def _short(title: str) -> str:
    """A request's words without what is quoted at length in them (a message's text is content, not a title)."""
    title = " ".join(str(title or "").split())
    title = re.sub(r"([“\"])[^”\"]{25,}([”\"])", r"\1…\2", title)
    return title[:57] + "…" if len(title) > 58 else title


def _away_time() -> float:
    from mint.core import powerstate
    return powerstate.away_time()


def seen(item: dict) -> None:
    """It is on screen: its time runs from now, not while nobody can see the screen."""
    from mint.core import powerstate
    if not powerstate.away():
        item.update(seen=time.time(), away=_away_time())


def add(kind: str, state: str, title: str, answer: str, *, card: bool = True, goal: str = "", folder=None) -> dict:
    item = {"kind": kind, "state": state, "title": _short(title), "answer": " ".join(str(answer or "").split()),
            "at": time.time(), "away": _away_time(), "card": bool(card), "seen": None, "goal": goal, "folder": folder}
    with _lock:
        last = _items[0] if _items else {}
        if all(last.get(k) == item[k] for k in ("kind", "state", "title", "answer")) and item["at"] - last["at"] < 10:
            return last                                    # one ending, told by two paths
        _items.insert(0, item)
        del _items[KEEP:]
    from mint.core import nudge
    nudge.poke()
    if state == "done":
        from mint.app import star
        star.note_done()
    return item


def recent() -> list[dict]:
    with _lock:
        return list(_items)


def card() -> dict | None:
    """The newest ending still to be shown, else None. Read-only apart from letting an old one go."""
    now = time.time()
    for item in recent():
        if not item["card"]:
            continue
        unseen = 3600.0 if item["state"] == "expired" else UNSEEN
        first = item["seen"]
        age = now - (first or item["at"]) - max(0.0, _away_time() - item["away"])
        if age >= (SHOWS.get(item["state"], 60.0) if first else unseen):
            item["card"] = False
            continue
        return item
    return None


def close(item: dict) -> None:
    item["card"] = False
    from mint.core import nudge
    nudge.poke()


def show_again() -> None:
    """The menu's "Show the last result"."""
    items = recent()
    if items:
        items[0].update(card=True, seen=None, at=time.time(), away=_away_time())
        from mint.core import nudge
        nudge.poke()


def clear() -> None:
    with _lock:
        _items.clear()
    _published[0] = None


def menu_rows() -> list[str]:
    return [f"{WORDS.get(i['state'], i['state'])} · {i['title']}" for i in recent()]


def running() -> bool:
    """Is anything of Mint's at work: screen work (running, in line or waiting for an answer) or a background job.
    Loads nothing: what was never imported is not running."""
    operator = sys.modules.get("mint.screen.operator")
    if operator is not None and operator.at_work():
        return True
    runtime = sys.modules.get("mint.agents.runtime")
    return runtime is not None and any(r.active for r in list(runtime.hub.runs.values()))


def on_agent(event: dict, hub) -> None:
    """A hub event (agents/runtime.py): a job or a helper of the user's ended."""
    if event.get("kind") not in ("done", "failed", "stopped"):
        return
    run = hub.runs.get(event.get("run"))
    if run is None or getattr(run, "parent", None) is not None or getattr(run, "on_end", None) is not None \
            or run.agent.get("runner") == "detached":         # (a helper's helper, an automation, a slow tool call)
        return
    state = event["kind"]
    add("job", state, getattr(run, "title", "") or run.task, event.get("text") or WORDS[state])


def publish() -> None:
    """Tell Mint Lite's menu what it needs, when that changed."""
    try:
        from mint.app import lite_client, questions
        now = {"running": running(), "asks": bool(questions.waiting(guard=True)), "recent": menu_rows()}
        if now != _published[0]:
            lite_client.write_work(now)
            _published[0] = now
    except Exception:
        log.debug("publish for the menu", exc_info=True)
