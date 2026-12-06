# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What coding agents did, kept for a week: one small record per finished request.

agent_watch keeps only the live picture (the last steps, for hours). This keeps, for each request a Claude Code
or Codex session finished: what was asked, what it said at the end, the files it changed, how the tests stood,
risky steps, how long it worked. "What did my agents do today?", a recap of a request, and the hand-off note
read it.

Stored in ~/Library/Application Support/Mint/agent-history.json (this Mac only). Writes are batched (2 s) and
atomic (tmp + rename). Records older than DAYS or beyond MAX are dropped.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time

log = logging.getLogger("mint.tools.agent_history")

PATH = os.path.expanduser("~/Library/Application Support/Mint/agent-history.json")
DAYS = 7
MAX = 3000
DEBOUNCE = 2.0
HOOK_FLAGS = ("Mint sent it back", "sent back ")      # flags only the Stop hook knows: a log replay can't make them

_lock = threading.Lock()
_items: list | None = None
_mtime = 0.0                  # the file as we last read or wrote it: changed by someone else -> read again
_timer: threading.Timer | None = None
_gen = 0                      # bumped by every record: a write that finds it moved has not saved the newest
_unsaved = False              # records not on disk yet (pending, or a write failed): kept, never dropped


def _same(a: dict, b: dict) -> bool:
    return a.get("key") == b.get("key") and a.get("started") == b.get("started")


def _merge(disk: list, mine: list) -> list:
    """The file as someone else wrote it plus the records not written yet (the newer one of a request stands)."""
    out = [x for x in disk if isinstance(x, dict)]
    for x in mine:
        old = next((y for y in out if _same(x, y)), None)
        if old is None:
            out.append(x)
        elif float(x.get("ended") or 0) > float(old.get("ended") or 0):
            out[out.index(old)] = x
    out.sort(key=lambda x: float(x.get("ended") or 0))
    return out


def _read() -> list:
    try:
        with open(PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        return [x for x in data.get("items", []) if isinstance(x, dict)] if isinstance(data, dict) else []
    except (OSError, ValueError):
        return []


def _load() -> list:
    global _items, _mtime, _unsaved
    try:
        mtime = os.path.getmtime(PATH)
    except OSError:
        mtime = 0.0
    if _items is not None and mtime and mtime != _mtime:
        # changed on disk (another Mint, or cleaned by hand): read again, keeping what is not written yet
        _items = _merge(_read(), _items) if _unsaved else None
        _mtime = mtime
    if _items is None:
        _mtime, _unsaved = mtime, False         # (nothing held: nothing waits to be written)
        _items = _read()
    return _items


def _save() -> bool:
    """Write the records now. -> whether they are on disk."""
    global _timer, _mtime, _unsaved
    with _lock:
        items = list(_load())                   # (a record not written yet is merged into what another copy wrote)
        _timer = None
        gen = _gen
    try:
        os.makedirs(os.path.dirname(PATH), exist_ok=True)
        tmp = f"{PATH}.{os.getpid()}.tmp"                 # (not shared with another copy of Mint writing now)
        with open(tmp, "w", encoding="utf-8", errors="replace") as fh:     # (a lone surrogate half becomes "?")
            json.dump({"version": 1, "items": items}, fh, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, PATH)
        _mtime = os.path.getmtime(PATH)
        with _lock:
            _unsaved = _gen != gen              # (a record made while writing is not in the file yet)
        return not _unsaved
    except Exception:                           # (a full disk, a bad record: the records stay for the next try)
        log.debug("agent history not written", exc_info=True)
        _unsaved = True
        return False


def _later() -> None:
    global _timer
    if _timer is None:
        _timer = threading.Timer(DEBOUNCE, _save)
        _timer.daemon = True
        _timer.start()


def record(s, when: float | None = None) -> None:
    """A session finished a request (agent_watch, on done / failed)."""
    global _unsaved, _gen
    when = when or time.time()
    tests = dict(s.tests) if s.tests else None
    if tests:
        if tests.get("state") == "running":           # still running when it stopped (a background run)
            tests.update(state=tests.get("prev") or "unclear",
                         line=tests.get("prev_line") or "the last test run hadn't finished")
        for key in ("tail", "prev", "prev_line", "step"):
            tests.pop(key, None)
    item = {
        "key": s.key, "app": s.app, "project": s.project, "title": s.title, "cwd": s.cwd,
        "prompt": (s.prompt or "")[:400], "summary": (s.summary or "")[:800], "state": s.state,
        "started": s.turn_started or when, "ended": when, "steps": s.turn_steps,
        "files": list(s.turn_files)[:40], "tests": tests, "flags": list(s.flags),
        "plan": list(s.plan) if s.plan else None, "sent_back": s.sent_back,
    }
    with _lock:
        items = _load()
        old = next((x for x in reversed(items) if _same(x, item)), None)
        if old is not None:
            if float(item["ended"]) < float(old.get("ended") or 0) or (
                    float(item["ended"]) == float(old.get("ended") or 0) and old is not items[-1]):
                return                          # read again from the log by another copy of Mint: already kept
            # the same request again (a Stop hook and the log both said done; sent back and fixed): the later
            # answer stands (its flags too: one put right is gone), and keeps what only the hook knew
            item["sent_back"] = max(int(item["sent_back"] or 0), int(old.get("sent_back") or 0))
            item["flags"] += [f for f in old.get("flags") or [] if f.startswith(HOOK_FLAGS) and f not in item["flags"]]
            items[items.index(old)] = item
        else:
            items.append(item)
        items.sort(key=lambda x: float(x.get("ended") or 0))        # (a replayed older request goes in its place)
        cutoff = time.time() - DAYS * 86400
        keep = [x for x in items if float(x.get("ended") or 0) >= cutoff][-MAX:]
        items[:] = keep
        _unsaved = True
        _gen += 1
        _later()


def items(since: float = 0.0, key: str = "", project: str = "") -> list:
    with _lock:
        out = [dict(x) for x in _load() if float(x.get("ended") or 0) >= since]
    if key:
        out = [x for x in out if x.get("key") == key]
    if project:
        p = project.lower()
        out = [x for x in out if p in str(x.get("project") or "").lower() or p in str(x.get("title") or "").lower()]
    return out


def day_start(now: float | None = None) -> float:
    t = time.localtime(now or time.time())
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


def release() -> None:
    """Write what is pending and let go of the records (up to MAX of them: a few MB). The MCP server calls this
    after each answer: it reads them again from the file when a tool needs them."""
    global _items
    if _unsaved and _items is not None:
        flush()
    with _lock:
        if _timer is None and not _unsaved:         # (not when it could not be written: they stay for the next try)
            _items = None


def flush() -> bool:
    """Write now (tests; quitting)."""
    global _timer
    with _lock:
        timer, _timer = _timer, None
    if timer is not None:
        timer.cancel()
    return _save()
