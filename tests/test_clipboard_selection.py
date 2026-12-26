# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The clipboard forgets an old pick: pasting or copying clears the selection, and every open starts with nothing
selected. Before, clips picked for one paste stayed picked, so the next paste carried them along again."""
import threading

from mint.tools import clipboard as clip_tools
from mint.ui import clipboard_window


def _window(monkeypatch, clips):
    w = clipboard_window.ClipboardWindow()
    monkeypatch.setattr(w, "_find", lambda i: clips.get(i))
    monkeypatch.setattr(w, "close", lambda: None)
    monkeypatch.setattr(w, "rebuild", lambda: None)
    monkeypatch.setattr(w, "_flash", lambda text: None)
    return w


def test_pasting_clears_the_pick(monkeypatch):
    clips = {"a": {"id": "a", "kind": "text", "text": "one"}, "b": {"id": "b", "kind": "text", "text": "two"}}
    w = _window(monkeypatch, clips)
    started = []
    monkeypatch.setattr(threading.Thread, "start", lambda self: started.append(self.name))
    w.selected = ["a", "b"]
    w.paste(list(w.selected))
    assert started == ["clipboard-paste"]
    assert w.selected == []


def test_copying_clears_the_pick(monkeypatch):
    clips = {"a": {"id": "a", "kind": "text", "text": "one"}, "b": {"id": "b", "kind": "text", "text": "two"}}
    w = _window(monkeypatch, clips)
    put = []
    monkeypatch.setattr(clip_tools, "_put_text", lambda text: put.append(text))
    w.selected = ["a", "b"]
    w.copy_selection()
    assert put == ["one\n\ntwo"]
    assert w.selected == []


def test_opening_starts_with_nothing_selected(monkeypatch):
    from unittest import mock
    w = clipboard_window.ClipboardWindow()
    w.panel = mock.MagicMock()                         # no real window on the screen during the tests
    for name in ("_morph", "_orb_alpha", "_ticking", "_place_x", "tick"):
        monkeypatch.setattr(w, name, lambda *a, **k: None)
    monkeypatch.setattr(w, "_frame", lambda: (clipboard_window.AppKit.NSMakeRect(0, 0, 10, 10), None))
    monkeypatch.setattr(clipboard_window.AppKit, "NSApp", lambda: mock.MagicMock())
    monkeypatch.setattr(clip_tools, "_load", lambda: None)
    w.selected, w.anchor = ["old1", "old2"], "old1"
    w.show()
    assert w.selected == [] and w.anchor is None
