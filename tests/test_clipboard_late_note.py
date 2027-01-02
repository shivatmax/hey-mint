# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What the clipboard window put off (the copy icon coming back, the note of a long Save) may come due after the window has
been given back (release()): nothing is left to draw on then."""
from __future__ import annotations

import time

import pytest

pytest.importorskip("AppKit")

from mint.tools import clipboard as clip
from mint.ui import clipboard_window as cw


@pytest.fixture
def win(monkeypatch):
    clip._load()
    monkeypatch.setattr(clip, "HISTORY", [{"id": "a", "at": time.time(), "kind": "text", "text": "one", "label": "one", "source": "you", "key": "a"}])
    later = []
    monkeypatch.setattr(cw.AppHelper, "callLater", lambda delay, does, *a: later.append(does))
    monkeypatch.setattr(cw.AppHelper, "callAfter", lambda does, *a: later.append(lambda: does(*a)))
    monkeypatch.setattr(clip, "_put_back", lambda c: "")
    w = cw.ClipboardWindow()
    w._build()
    w.tick(force=True)
    yield w, later
    w.release()


def test_a_copy_just_before_the_window_goes(win):
    w, later = win
    w.copy_one("a")
    assert w.release() and len(later) >= 2
    for does in later:
        does()


def test_a_save_that_takes_longer_than_the_window_stays(win, monkeypatch):
    w, later = win
    monkeypatch.setattr(clip, "save_clips", lambda clips: w.release() and ([], ["no room"]))
    monkeypatch.setattr(cw.threading, "Thread", lambda target, **_: type("Now", (), {"start": staticmethod(target)}))
    w.selected = ["a"]
    w.save_selection()
    for does in later:
        does()


def test_the_window_works_again_after_a_late_note(win):
    w, later = win
    w.copy_one("a")
    w.release()
    for does in later:
        does()
    w._build()
    w.tick(force=True)
    assert w.shown_ids == ["a"] and w.list.subviews()
