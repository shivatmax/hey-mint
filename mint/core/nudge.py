# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Something Mint's screen shows has changed: a tool's state (a recording, a download, a call, a dictation...).

The island and the notch rest while nothing moves (gfx.rest_pace) and learn about a change from an event, not by
looking. A producer calls `poke()` where it changes its state (any thread, no UI import: Mint Lite and workers have no
listener, so it costs nothing there); the UI registers `gfx.kick_soon` with `listen()`. `NudgeDict` is a dict that
pokes whenever it changes, for state kept in a module-level dict.

A job that Mint works on by itself says when it starts and ends with `job()`: the chat shows it as a line of its own, in
its place between the replies (Mint's session registers with `on_job()`)."""

from __future__ import annotations

_listeners: list = []


def listen(fn) -> None:
    if fn not in _listeners:
        _listeners.append(fn)


def poke() -> None:
    for fn in list(_listeners):
        try:
            fn()
        except Exception:
            pass


_job_listeners: list = []


def on_job(fn) -> None:
    """fn(key, words, state): state is "running", then "done", "waiting" (for the user's answer), "failed" or
    "stopped"; or, with no "running" before it, "queued" or "refused" (it didn't start)."""
    if fn not in _job_listeners:
        _job_listeners.append(fn)


def no_job(fn) -> None:
    if fn in _job_listeners:
        _job_listeners.remove(fn)


def job(key, words: str, state: str) -> None:
    for fn in list(_job_listeners):
        try:
            fn(key, words, state)
        except Exception:
            pass


class NudgeDict(dict):
    """A dict whose every change pokes (the producers' `_jobs`, `_processing`...)."""

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        poke()

    def __delitem__(self, key):
        super().__delitem__(key)
        poke()

    def pop(self, *args):
        had = bool(args) and args[0] in self
        out = super().pop(*args)
        if had:
            poke()
        return out

    def update(self, *args, **kwargs):
        super().update(*args, **kwargs)
        poke()

    def popitem(self):
        out = super().popitem()
        poke()
        return out

    def __ior__(self, other):
        super().update(other)
        poke()
        return self

    def clear(self):
        super().clear()
        poke()

    def setdefault(self, key, default=None):
        new = key not in self
        out = super().setdefault(key, default)
        if new:
            poke()
        return out
