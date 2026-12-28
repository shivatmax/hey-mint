# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Getting ready while the user still speaks: only what changes nothing, and only for names heard to their end. And holding
still while they use the app Mint works in. No app is started, no browser touched."""
import asyncio
import subprocess
import time
from collections import OrderedDict
from types import SimpleNamespace as NS

import pytest
from test_quick_commands import FRAME, _say, _wait, quick  # noqa: F401  (the fixture)
from test_screen_operator import _shot, rig  # noqa: F401
from test_voice_path import _run, mint  # noqa: F401

from mint.app import early, instant
from mint.core import prefs
from mint.screen import browser_history as bh
from mint.screen import browser_page, ground, hands
from mint.screen import operator as op
from mint.tools import appfinder
from mint.voice import turns


@pytest.fixture(autouse=True)
def apps(monkeypatch):
    monkeypatch.setattr(appfinder, "installed", lambda: {n: f"/Applications/{n}.app" for n in (
        "Brave Browser", "Google Chrome", "Safari", "Slack", "TextEdit", "Notes", "Acme Desk", "Messages", "App Store")})
    monkeypatch.setattr(early, "_done", {})
    monkeypatch.setattr(bh, "_ahead", OrderedDict())
    monkeypatch.setattr(op, "enabled", lambda: True)
    monkeypatch.setattr(op, "at_work", lambda: False)


@pytest.mark.parametrize("heard, app, site", [
    ("Open the Kettle World website on Brave, then open", "Brave Browser", "Kettle World"),
    ("Okay, can you open Slack and tell Alex", "Slack", ""), ("In TextEdit write a", "TextEdit", ""),
    ("Go to the Kettle World site, find the", "", "Kettle World"), ("Open the Acme Desk app and look", "Acme Desk", ""),
    ("Open Google Docs on Safari and write", "Safari", ""), ("Search for flights on Google and", "", ""), ("Open Chrome and go to", "Google Chrome", ""),
    ("Open Brave and go to the Kettle World site and", "Brave Browser", "Kettle World"),
    # what is dictated is no request
    ("Write a note in Notes that the website is down", "", ""), ("Reply to Sam saying I got fired from the Acme site and", "", ""),
    # not heard to its end yet
    ("Open the Kettle World website", "", ""), ("Open the Kettle World website on", "", ""), ("Open the Kettle World website on Brave", "", ""),
    ("Open Slack", "", ""),
    # not to be opened, or not now
    ("Don't open Slack now", "", ""), ("Open Slack, no wait, not", "", ""), ("Remind me to open Slack and", "", ""),
    ("Open Slack tomorrow at nine", "", ""), ("Close Slack and open", "", ""), ("What is the Acme website about", "", ""),
    ("I was in Slack and saw", "", ""), ("On Messages tell Alex hi", "", ""), ("Open this website and", "", ""),
    ("Open the app store and", "", ""), ("", "", "")])
def test_what_the_first_words_need(heard, app, site):
    assert early.wanted(heard) == (app, site)


def test_an_app_is_started_behind_once_and_only_when_it_does_not_run(monkeypatch):
    ran = []
    monkeypatch.setattr(subprocess, "run", lambda command, **k: ran.append(command) or NS(returncode=0))
    monkeypatch.setattr(ground, "running_app", lambda name: None)
    monkeypatch.setattr(browser_page, "ruled_out", lambda name: name == "Slack")
    assert early.ready("In TextEdit write a") == "starting TextEdit" and early.ready("In TextEdit write a letter to") == ""
    assert ran == [["open", "-g", "-a", "/Applications/TextEdit.app"]]           # (never in front)
    assert early.ready("Open Slack and tell Alex") == ""                         # they keep Mint out of it
    monkeypatch.setattr(ground, "running_app", lambda name: NS())
    assert early.ready("Open Safari and go to") == "" and len(ran) == 1
    monkeypatch.setattr(op, "enabled", lambda: False)
    early._done.clear()
    assert early.ready("In TextEdit write a") == ""
    monkeypatch.setattr(op, "enabled", lambda: True)
    monkeypatch.setitem(prefs.DEFAULTS, "start_early", False)
    assert early.ready("In TextEdit write a") == ""


def test_a_site_looked_up_early_is_not_looked_up_again(monkeypatch):
    looks = []

    def way(name, found):
        return lambda asked, *a: looks.append((name, asked)) or found
    page = [("Kettle World", "https://kettle.example/")]
    monkeypatch.setattr(browser_page, "_choose", lambda url, words, working: "brave" if "Brave" in f"{words}{working}" else "chrome")
    monkeypatch.setattr(browser_page, "running", lambda bundle: NS())
    monkeypatch.setattr(ground, "running_app", lambda name: NS())                # (whether or not Brave runs on this Mac)
    monkeypatch.setattr(bh, "search", way("history", page))
    monkeypatch.setattr(bh, "_open_tabs", way("tabs", []))
    monkeypatch.setattr(bh, "_web", way("web", page))
    monkeypatch.setattr(bh, "alive_now", lambda urls: {bh.host_of(u): True for u in urls})
    assert early.ready("Open the Kettle World website on Brave, then") == "looking for Kettle World" and early._done
    said = bh.find("kettleworld website", "", "Brave Browser")
    assert said.count("https://kettle.example/") == 2 and [n for n, _ in looks].count("web") == 1
    assert ("history", "Kettle World") not in looks                              # (that is a page in a tab: not while they speak)
    bh.find("kettleworld website", "", "Brave Browser")                          # asked once more: looked at once more
    assert [n for n, _ in looks].count("web") == 2
    early._done.clear()
    early.ready("Open the Kettle World website on Brave, then")
    bh.find("Kettle World", "", "Google Chrome")                                 # another browser has another history
    end = time.monotonic() + 5                                                   # (the early look, on its own thread, may be last)
    while [n for n, _ in looks].count("web") < 4 and time.monotonic() < end:
        time.sleep(0.01)
    assert [n for n, _ in looks].count("web") == 4
    monkeypatch.setattr(op, "at_work", lambda: True)
    early._done.clear()
    assert early.ready("Open the Kettle World website on Brave, then") == ""     # a job has the browser


def test_a_look_ahead_that_failed_is_done_again(monkeypatch):
    tries = []

    def search(*a):
        tries.append(1)
        if len(tries) == 1:
            raise browser_page.Unavailable("not up yet")
        return [("Kettle World", "https://kettle.example/")]
    monkeypatch.setattr(browser_page, "_choose", lambda *a: "brave")
    monkeypatch.setattr(bh, "search", lambda *a: [])
    monkeypatch.setattr(bh, "_open_tabs", lambda *a: [])
    monkeypatch.setattr(bh, "_web", search)
    monkeypatch.setattr(bh, "alive_now", lambda urls: {bh.host_of(u): True for u in urls})
    bh.look_ahead("Kettle World")
    assert "https://kettle.example/" in bh.find("Kettle World") and len(tries) == 2


def test_the_words_so_far_come_out_while_someone_speaks():
    ears, parts = turns.ShortWords(), []
    for _ in range(round(6 / 0.04)):
        ears.feed(bytes(FRAME), True)
        if part := ears.so_far():
            parts.append(round(len(part) / turns.RATE_BYTES, 1))
    assert parts == [1.2, 2.4, 3.6]                                              # (then it is a long request)
    ears = turns.ShortWords()
    ears.feed(bytes(FRAME), False)
    assert ears.so_far() == b""


def test_a_session_gets_ready_before_the_sentence_is_over(quick, monkeypatch):  # noqa: F811
    m, began = quick, []
    m.words = "Open Slack and tell"
    monkeypatch.setattr(early, "ready", lambda heard: began.append(heard) or "")

    async def scenario():
        m._open_quick_ears()
        m._turn_open, m._next_kind = False, "follow"                             # somebody nearby, perhaps
        await _say(m, seconds=1.4, after=0.5)
        await asyncio.sleep(0.1)
        assert began == []
        m._next_kind = "wake"
        await _say(m, seconds=1.4, after=0)
        assert await _wait(lambda: began) and began == ["Open Slack and tell"] and m.ran == []
        m.asleep = True
        await _say(m, seconds=1.4, after=0)
        await asyncio.sleep(0.1)
        assert len(began) == 1
    _run(m, scenario)


def test_the_early_look_never_costs_a_short_command(quick, monkeypatch):  # noqa: F811
    from mint.voice import local_speech
    m, busy = quick, []

    def hears(pcm, **_):                                     # as the real one: one thing at a time, None while it is busy
        if busy:
            return None
        busy.append(1)
        time.sleep(0.15)
        busy.clear()
        return "next tab"
    monkeypatch.setattr(local_speech, "transcribe_preview", hears)
    monkeypatch.setattr(turns.ShortWords, "PART", 0.6)
    monkeypatch.setattr(instant, "browser_in_front", lambda: True)
    monkeypatch.setattr(instant, "_done", [])
    monkeypatch.setattr(instant, "_model_calls", [])

    async def scenario():
        m._open_quick_ears()
        for loud, frames in ((True, 16), (False, 10)):       # the first look begins just before the end
            for _ in range(frames):
                m._hear_short(bytes(FRAME), loud)
        assert await _wait(lambda: m.ran)
    _run(m, scenario)


def test_closing_a_look_leaves_a_page_opened_meanwhile_in_front(monkeypatch):
    ran = []
    monkeypatch.setattr(browser_page, "running", lambda bundle: NS(processIdentifier=lambda: 5))
    monkeypatch.setattr(browser_page, "ruled_out", lambda name: False)
    monkeypatch.setattr("mint.tools.harness._osascript", lambda script, *a: ran.append(script) or (True, ""))
    look = browser_page.Glance("com.brave.Browser")
    look.at = (1, 22, 3)
    look.close()
    assert ran[0].index("active tab of w) as text) is \"22\"") < ran[0].index("close (first tab") < ran[0].index("if mine then set active tab index of w to 3")


# --- their hands ------------------------------------------------------------------------------------------------

def test_a_click_of_theirs_in_its_app_makes_mint_wait(monkeypatch):
    import Quartz
    run = op.Run("x")
    run.target_pid = 200
    monkeypatch.setattr(op, "_run", run)
    front = [300]
    monkeypatch.setattr(hands, "front_pid", lambda: front[0])

    def event(pid):
        made = Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventLeftMouseDown, (5, 5), 0)
        Quartz.CGEventSetIntegerValueField(made, Quartz.kCGEventSourceUnixProcessID, pid)
        return NS(CGEvent=lambda: made)
    op._on_touch(event(0))
    assert not run.touched                                          # in another app of theirs: Mint works on behind it
    front[0] = 200
    op._on_touch(event(4242))
    assert not run.touched                                          # Mint's own, or another program's
    op._on_touch(event(0))
    assert time.monotonic() - run.touched < 1
    monkeypatch.setattr(op, "_stopped", lambda *a: False)
    monkeypatch.setattr(op, "HOLD", 0.3)
    began = time.monotonic()
    assert op._wait_for_their_hands(run, 0) and 0.2 < time.monotonic() - began < 2 and "waiting" in run.doing
    run.touched = time.monotonic()
    monkeypatch.setattr(op, "_stopped", lambda *a: True)
    assert op._wait_for_their_hands(run, 0) is False


def test_a_step_decided_before_they_touched_it_is_not_done(monkeypatch):
    run, shot = op.Run("x"), _shot()
    monkeypatch.setattr(op, "_run", run)
    run.touched = shot.taken + 0.1
    for step in ({"action": "click", "x": 1, "y": 1}, {"action": "type", "text": "hi"}, {"action": "menu", "path": "File > Save"}):
        with pytest.raises(ValueError, match="the user is using this app"):
            op.act(step, shot)


def test_their_hands_are_no_failure_of_the_job(rig, monkeypatch):  # noqa: F811
    tries = []

    def act(a, shot):
        tries.append(a)
        if len(tries) < 7:
            raise ValueError(op.THEIRS if len(tries) % 2 else hands.THEIR_MOUSE)
        return "did it"
    monkeypatch.setattr(op, "HOLD", 0)
    monkeypatch.setattr(op, "act", act)
    r, _, _ = rig([{"action": "click", "x": 1, "y": 1}] * 7 + [{"action": "done", "answer": "ok"}] * 2)
    assert r.state == "done" and len(tries) == 7, (r.state, r.answer, len(tries), r.steps)


def test_no_real_click_where_they_just_moved_the_pointer(monkeypatch):
    from mint.screen import effect
    posted = []
    monkeypatch.setattr(ground, "_post", lambda kind, *a, **k: posted.append(kind))
    monkeypatch.setattr(effect, "pointer_at", lambda: (400.0, 300.0))
    assert hands._real_click(10, 10, "left", 1) is False and len(posted) == 1        # (only the move)


def test_a_closed_live_brain_leaves_no_open_loop():
    from mint.screen import live_brain
    loop = asyncio.new_event_loop()
    loop.call_soon(loop.stop)
    live_brain._serve(loop)
    assert loop.is_closed()
