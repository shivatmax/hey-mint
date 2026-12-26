# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The action items panel never acts on a key meant for something else, and never on words still being corrected."""
import json
import sys
from unittest import mock

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's modules import macOS frameworks")

from mint.tools import meeting_items, meeting_review
from mint.ui import meeting_review_window as window


@pytest.fixture
def panel(monkeypatch, tmp_path):
    AppKit = pytest.importorskip("AppKit")
    AppKit.NSApplication.sharedApplication()
    monkeypatch.setattr(meeting_items, "connected_targets", lambda: [])
    (tmp_path / "meta.json").write_text(json.dumps({"title": "Acme sync", "started": "2026-12-07T10:00:00",
                                                    "status": "done"}))
    meeting_items.add(tmp_path, {"text": "Send Sam the deck", "owner": "You", "target": "note"})
    monkeypatch.setattr(window.AppHelper, "callAfter", lambda f, *a: None)
    win = window.ReviewWindow(tmp_path)
    win.build()
    return win


def _views(view):
    yield view
    for child in view.subviews():
        yield from _views(child)


def test_no_button_answers_the_return_key(panel):
    AppKit = pytest.importorskip("AppKit")
    keys = [str(v.keyEquivalent()) for v in _views(panel.panel.contentView()) if isinstance(v, AppKit.NSButton)]
    assert keys and "\r" not in keys


def test_opening_it_does_not_take_the_keyboard(panel):
    panel.panel = mock.MagicMock()
    panel.panel.isVisible.return_value = False
    panel.place = lambda: None
    panel.watcher = mock.MagicMock()
    panel.show()
    assert panel.panel.orderFrontRegardless.called and not panel.panel.makeKeyWindow.called


def test_do_selected_runs_the_words_still_being_typed(monkeypatch, panel):
    ran = []
    monkeypatch.setattr(meeting_review, "run",
                        lambda folder, ids: ran.extend(i["text"] for i in meeting_items.items(folder)) or [])
    field = next(iter(panel.views.values()))["text"]
    assert panel.panel.makeFirstResponder_(field)
    field.currentEditor().setString_("Send Sam the budget")
    panel.do_selected()
    panel._last_thread.join(5)
    for _ in range(100):
        if ran:
            break
        __import__("time").sleep(0.02)
    assert ran == ["Send Sam the budget"]


def test_action_items_from_the_notes_window_are_read_off_the_main_thread(monkeypatch, tmp_path):
    import threading
    import types
    AppKit = pytest.importorskip("AppKit")
    AppKit.NSApplication.sharedApplication()
    from mint.ui import meeting_notes_window as notes
    win = notes._make_window()
    said, done = [], threading.Event()

    def open_review(folder):                       # may ask a model for the items: seconds
        said.append(threading.current_thread() is threading.main_thread())
        done.set()
    monkeypatch.setattr(meeting_review, "open_review", open_review)
    win.model.actionable = lambda: types.SimpleNamespace(path=tmp_path, kind="meeting")
    win.button("review")
    assert done.wait(5) and said == [False]


def test_a_second_press_of_do_waits_for_the_edit_too(monkeypatch, panel):
    import time
    ran = []
    monkeypatch.setattr(meeting_review, "run",
                        lambda folder, ids: ran.extend(i["text"] for i in meeting_items.items(folder)) or [])
    update = meeting_items.update
    monkeypatch.setattr(meeting_items, "update", lambda *a, **k: (time.sleep(0.3), update(*a, **k))[1])
    field = next(iter(panel.views.values()))["text"]
    assert panel.panel.makeFirstResponder_(field)
    field.currentEditor().setString_("Send Sam the budget")
    panel.do_selected()
    panel.do_selected()
    panel._last_thread.join(5)
    for _ in range(100):
        if ran:
            break
        time.sleep(0.02)
    assert ran == ["Send Sam the budget"]
