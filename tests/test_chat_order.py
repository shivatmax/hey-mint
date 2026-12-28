# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The chat shows things in the order they happened: words, a job's line, words. (28 Dec: "On it. I couldn't find it. I am
now on the task. I opened it." was one bubble, with "Operate" above it.)"""
import types

import pytest

AppKit = pytest.importorskip("AppKit")

from mint.core import nudge  # noqa: E402
from mint.ui import chat, hud  # noqa: E402


@pytest.fixture
def screen(monkeypatch):
    """A HUD with a real chat, whose clock the test moves."""
    monkeypatch.setattr(chat, "AppHelper", types.SimpleNamespace(callAfter=lambda fn, *a: fn(*a)))
    monkeypatch.setattr(hud, "AppHelper", types.SimpleNamespace(callAfter=lambda fn, *a: None))   # (the orb: not here)
    panel = chat.ChatPanel(lambda *a: None, lambda: None)
    panel._doc = chat._Flipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, chat.W, 10))
    panel._scroll = AppKit.NSScrollView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, chat.W, 200))
    panel._scroll.setDocumentView_(panel._doc)
    panel._empty = AppKit.NSTextField.labelWithString_("")
    panel.window = panel._scroll                                  # (it only gives the colours here)
    clock = [100.0]
    monkeypatch.setattr(hud, "time", types.SimpleNamespace(monotonic=lambda: clock[0]))
    view = hud.HUD.__new__(hud.HUD)
    view.__dict__.update(_built=True, chat=panel, _reply_over=0.0, _reply_words="", _action_seq=0, clock=clock)
    return view


def _rows(view):
    return [(r["kind"], r["text"].strip()) for r in view.chat._rows]


def _reply(view, *words, later=3.0):
    view.clock[0] += later
    for word in words:
        view.assistant_said(word)
    view.reply_done()


def test_words_a_job_and_words_come_in_their_order(screen):
    screen.user_said("open the Acme site", new_turn=True)
    screen.activity_start("operate", {"goal": "open the Acme site"})
    screen.chat.job(1, "open the Acme site", "running")
    _reply(screen, "On ", "it.")
    screen.chat.job(1, "open the Acme site", "waiting")
    _reply(screen, "I couldn't find it. ", "Shall I try the address?")
    screen.chat.job(2, "open the Acme site", "running")
    _reply(screen, "Trying the address.")
    screen.chat.job(2, "open the Acme site", "done")
    _reply(screen, "It is open.")
    assert _rows(screen) == [
        ("user", "open the Acme site"), ("mint", "On it."), ("ok", "Paused, asks you · open the Acme site"),
        ("mint", "I couldn't find it. Shall I try the address?"),
        ("ok", "Worked on it · open the Acme site"), ("mint", "Trying the address."), ("mint", "It is open.")]
    bottoms = [r["view"].frame().origin.y for r in screen.chat._rows]
    assert bottoms == sorted(bottoms)                            # drawn in that order too


def test_two_replies_are_two_bubbles_and_a_late_word_stays_with_its_own(screen):
    screen.user_said("remind me", new_turn=True)
    _reply(screen, "I set a reminder", later=0)
    screen.clock[0] += 0.3
    screen.assistant_said(" for noon.")                          # it came just after the reply was called complete
    _reply(screen, "Your tea is ready.")
    assert _rows(screen)[1:] == [("mint", "I set a reminder for noon."), ("mint", "Your tea is ready.")]
    _reply(screen, "And the bread too.", later=0.2)              # soon after a whole sentence: another reply all the same
    assert len(_rows(screen)) == 4


def test_a_job_that_fails_or_is_stopped_says_so(screen):
    for state, kind, word in (("failed", "fail", "Couldn't finish"), ("stopped", "fail", "Stopped")):
        screen.chat.job(state, "x" * 90, "running")
        screen.chat.job(state, "x" * 90, state)
        assert _rows(screen)[-1][0] == kind and _rows(screen)[-1][1].startswith(word) and _rows(screen)[-1][1].endswith("…")


def test_only_what_is_said_as_the_job_begins_goes_above_its_line(screen, monkeypatch):
    now = [50.0]
    monkeypatch.setattr(chat, "time", types.SimpleNamespace(monotonic=lambda: now[0]))
    screen.user_said("open the Acme site", new_turn=True)
    screen.chat.job(1, "open the Acme site", "running")
    now[0] += 60
    _reply(screen, "Your tea is ready.")                          # a timer, a minute into the job
    assert [kind for kind, _ in _rows(screen)] == ["user", "action", "mint"]


def test_a_job_that_waits_its_turn_or_cannot_start_is_shown_too(screen, monkeypatch):
    from mint.screen import operator
    monkeypatch.setattr(nudge, "_job_listeners", [screen.chat.job])
    monkeypatch.setattr(operator, "_no_brain_here", lambda: "")
    monkeypatch.setattr(operator, "_run", types.SimpleNamespace(state="running", goal="write to Sam", source="", step=1))
    monkeypatch.setattr(operator, "_queue", [])
    monkeypatch.setattr(operator, "_in_line", lambda *_a: "next")
    monkeypatch.setattr(operator, "_first_target", lambda _goal: None)
    from mint.tools import fastinput
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    operator.start("open the Acme site")
    assert _rows(screen) == [("note", "Next in line · open the Acme site")]
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: False)
    operator.start("open the shop")
    assert _rows(screen)[1:] == [("fail", "Couldn't start · open the shop")]


def test_a_job_put_in_line_does_not_split_what_is_being_said(screen):
    screen.user_said("also open the shop", new_turn=True)
    screen.assistant_said("Sure, I'll ")
    screen.chat.job(1, "open the shop", "queued")
    screen.chat.job(2, "write to Sam", "queued")
    screen.assistant_said("do that next.")
    assert _rows(screen)[1:] == [("mint", "Sure, I'll do that next."), ("note", "Next in line · open the shop"),
                                 ("note", "Next in line · write to Sam")]


@pytest.mark.parametrize("state, told", [("done", "done"), ("needs_user", "waiting"), ("failed", "failed"), ("stopped", "stopped")])
def test_the_screen_operator_tells_when_it_starts_and_how_it_ended(monkeypatch, state, told):
    from mint.screen import operator
    got = []
    monkeypatch.setattr(nudge, "_job_listeners", [lambda key, words, now: got.append((key, words, now))])
    for name in ("_escape_stops", "_cue", "_finish", "_next"):
        monkeypatch.setattr(operator, name, lambda *a, **k: None)
    monkeypatch.setattr(operator, "_run", None)
    monkeypatch.setattr(operator, "_loop", lambda run, *a: setattr(run, "state", state))
    monkeypatch.setattr(operator.threading, "Thread", lambda target, **_k: types.SimpleNamespace(start=target))
    operator._launch(operator.Run("open the Acme site"))
    assert [(words, now) for _, words, now in got] == [("open the Acme site", "running"), ("open the Acme site", told)]
    assert got[0][0] == got[1][0]
    got.clear()
    operator._launch(operator.Run("a job's own", on_end=lambda _run: None))        # a background job has its own line
    assert not got


def test_a_search_that_is_refused_sends_the_job_to_the_browser_not_to_the_user(monkeypatch):
    from mint.screen import browser_history as bh

    def refused(_asked):
        raise RuntimeError("blocked by a bot check (HTTP 202)")
    monkeypatch.setattr(bh, "_web", refused)
    said = bh.find("Acme", look=False)
    assert "Search in the browser" in said and "no need to ask the user" in said
