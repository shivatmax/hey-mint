# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What was running when Mint quit.

Background jobs and the screen operator's requests live in memory: a quit, a crash or an update ended them and nobody
was told. Here each one is noted while it runs (jobs.json, readable by the user only) and taken off when it ends. What
is still there when Mint starts again was cut off: the next session is told, so "carry on" starts it again - knowing
what it had done. Never by itself: half of it may be done already (a mail sent, a file moved)."""

from __future__ import annotations

import json
import logging
import os
import threading
import time

from mint.core import config

log = logging.getLogger("mint.app.job_store")

STORE = config.PROJECT_ROOT / "jobs.json"
TELL_FOR = 600               # s a new cut-off job is brought up by Mint itself; after that only when asked
KEEP = 86400                 # a job cut off longer ago than this is not brought up any more
STEPS = 20                   # its last steps kept (what kind of step, never what was typed or what a tool returned)
UNKNOWN = " (begun - unknown whether it went through)"       # noted before a step: a quit in the middle of it
FAILED = " (didn't work)"
_lock = threading.RLock()
_mine = f"{os.getpid()}-{int(time.time())}"      # this run of Mint


def _load() -> list[dict]:
    try:
        rows = json.loads(STORE.read_text())
        return [r for r in rows if isinstance(r, dict) and r.get("task")] if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


def _save(rows: list[dict]) -> None:
    try:
        if not rows:
            STORE.unlink(missing_ok=True)
            return
        tmp = STORE.with_suffix(".tmp")
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(rows, f, ensure_ascii=False)
        os.replace(tmp, STORE)
    except OSError:
        log.debug("jobs.json not written", exc_info=True)


def _is(row: dict, task: str) -> bool:
    """Is it that task? (Compared as it is stored: cut to the same length.)"""
    return " ".join(str(row["task"]).lower().split()) == " ".join(str(task or "")[:1500].lower().split())


def begin(kind: str, key: str, task: str, context: str = "") -> None:
    """A job (kind "job") or a screen request ("screen") starts. One an earlier run of Mint was cut off in, started
    again: what was done then stays with it, for the next restart."""
    with _lock:
        rows, before, context = [], [], str(context or "")
        for r in _load():
            if r.get("by") == _mine and r.get("key") == key:
                continue
            if r.get("by") != _mine and _is(r, task):
                before += list(r.get("before") or []) + list(r.get("steps") or [])
                was = str(r.get("context") or "")
                context = context if was in context else "\n".join(c for c in (was, context) if c)
                continue
            rows.append(r)
        rows.append({"by": _mine, "kind": kind, "key": key, "task": str(task)[:1500], "context": context[:1500],
                     "at": time.time(), "before": before[-2 * STEPS:], "steps": []})
        _save(rows[-20:])


def step(key: str, what: str, state: str = "done") -> None:
    """`state`: "begun" just before it runs (it reads as unknown until it is told again), then "done" or "failed"."""
    what = " ".join(str(what or "").split())[:160]
    if not what:
        return
    with _lock:
        rows = _load()
        row = next((r for r in rows if r.get("by") == _mine and r.get("key") == key), None)
        if row is None:
            return
        steps = list(row.get("steps") or [])
        if state != "begun" and what + UNKNOWN in steps:
            steps.remove(what + UNKNOWN)
        said = what + {"begun": UNKNOWN, "failed": FAILED}.get(state, "")
        if not steps or steps[-1] != said:
            steps.append(said)
        row["steps"] = steps[-STEPS:]
        _save(rows)


def add(key: str, words: str) -> None:
    """The user added to it, or changed it, while it ran."""
    with _lock:
        rows = _load()
        for r in rows:
            if r.get("by") == _mine and r.get("key") == key:
                r["context"] = "\n".join(c for c in (str(r.get("context") or ""), f"The user added later: {words}")
                                         if c)[-1500:]
                _save(rows)
                return


def end(key: str) -> None:
    with _lock:
        rows = _load()
        left = [r for r in rows if not (r.get("by") == _mine and r.get("key") == key)]
        if len(left) != len(rows):
            _save(left)


def cut_off() -> list[dict]:
    """The jobs an earlier run of Mint left unfinished, newest first."""
    now = time.time()
    with _lock:
        rows = _load()
        fresh = [r for r in rows if r.get("by") == _mine or now - float(r.get("at") or 0) < KEEP]
        if len(fresh) != len(rows):
            _save(fresh)
    return sorted((r for r in fresh if r.get("by") != _mine), key=lambda r: -float(r.get("at") or 0))


def earlier(task: str) -> str:
    """For a job started again: what the cut-off one had done ('' when it isn't one)."""
    found = next((r for r in cut_off() if _is(r, task)), None)
    if found is None:
        return ""
    done = "; ".join(list(found.get("before") or []) + list(found.get("steps") or [])) or "nothing yet"
    return ((f"{found['context']}\n" if found.get("context") else "")
            + f"(This job was started before and cut off when Mint restarted. Its last steps then: {done}. Check what is "
            "already done before doing anything again - never send, post or create the same thing twice.)")


def forget(task: str = "") -> int:
    """Drop cut-off jobs (one by its words, or all). -> how many."""
    words = " ".join(str(task or "").lower().split())
    with _lock:
        rows = _load()
        left = [r for r in rows if r.get("by") == _mine or (words and words not in str(r["task"]).lower())]
        if len(left) != len(rows):
            _save(left)
        return len(rows) - len(left)


def prompt_text() -> str:
    """For a new session's instructions ('' when nothing was cut off). A session is made anew many times a day: Mint
    brings a cut-off job up by itself only in the first minutes, then only when asked."""
    now = time.time()
    with _lock:
        rows = cut_off()[:3]
        if not rows:
            return ""
        new = [r for r in rows if now - float(r.get("told") or now) < TELL_FOR]
        if any(not r.get("told") for r in rows):
            keys = {(r["by"], r.get("key")) for r in rows}
            _save([dict(r, told=r.get("told") or now) if (r.get("by"), r.get("key")) in keys else r for r in _load()])
    lines = "\n".join(f"- {'on the screen' if r.get('kind') == 'screen' else 'in the background'}: \"{r['task'][:300]}\""
                      for r in rows)
    how = ("Say so once, in one short sentence, when the user next talks to you, and offer to start again" if new else
           "Bring it up only if the user asks or says to carry on")
    return (f"Cut off when Mint last quit (not finished, not running now). {how}. To start one again: background_task (or "
            "operate, for one on the screen) with exactly these words; it is told what was done before. If they don't "
            f"want it: task action=abandon, which = its words.\n{lines}")
