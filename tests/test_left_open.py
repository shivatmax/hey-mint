# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Dictating again while the last one is written, words held before a sleep, and a key release that never came."""

import asyncio
import threading
import time

import pytest

from mint.app import session
from mint.core import hotkeys
from mint.voice import dictation as d

FN, CONTROL = 1 << 23, 1 << 18


class _Rec:
    def __init__(self, clips):
        self.on, self.clips = False, list(clips)

    def begin(self):
        if self.on:
            return False
        self.on = True
        return True

    def end(self):
        if not self.on:
            return b""
        self.on = False
        return self.clips.pop(0)


def test_a_dictation_made_while_the_last_is_still_written_is_kept_and_written_after_it(monkeypatch):
    first, second = b"\x01\x00" * 16000, b"\x02\x00" * 16000
    go, pasted = threading.Event(), []

    def transcribe(pcm, app=""):
        if pcm == first:
            go.wait(5)
            return "one"
        return "two"

    monkeypatch.setattr(d, "_rec", _Rec([first, second]))
    monkeypatch.setattr(d, "_state", {})
    for name, value in (("_front_app", lambda: "Notes"), ("_front_pid", lambda: 1), ("_picker_baseline", lambda: None),
                        ("_live_start", lambda: None), ("_live_stop", lambda: None), ("_live_view", lambda *a: None),
                        ("_spoken", lambda pcm: True), ("engine", lambda: "gemini"), ("transcribe", transcribe),
                        ("_remember", lambda *a, **k: None), ("_paste", lambda text: pasted.append(text) or d.PASTED)):
        monkeypatch.setattr(d, name, value)
    d.start()
    d.finish()
    d.start()                                   # the key again, while "one" is still being written
    assert d._state["mode"] == "recording" and d._rec.on
    d.finish()
    time.sleep(0.1)
    assert pasted == []                         # the second waits its turn
    go.set()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and (len(pasted) < 2 or d._state["mode"] != "done"):
        time.sleep(0.02)
    assert pasted == ["one", "two"] and d._state["text"] == "two"


def test_words_held_just_before_the_mac_slept_are_not_sent_after_it_wakes(monkeypatch):
    sent = []

    class Session:
        async def send_realtime_input(self, **kwargs):
            sent.append(1)

    m = session.Mint.__new__(session.Mint)
    m.session, m.loop, m._ptt, m.paused, m.asleep = Session(), None, False, False, False
    m._print = lambda *a: None
    dropped = []
    m._drop_clip = dropped.append
    # held 5 s ago by the running clock, an hour ago by the wall clock: the Mac slept
    clip = {"pcm": bytes(32000), "sends": 0, "at": time.monotonic() - 5, "wall": time.time() - 3600}

    async def run():
        m._held_clip = clip
        await m._send_held_clip()
        await m._send_clip(m.session, clip)
    asyncio.run(run())
    assert sent == [] and dropped and dropped[0] is clip


def _timers(monkeypatch):
    helper = pytest.importorskip("PyObjCTools.AppHelper")
    queued = []
    monkeypatch.setattr(helper, "callLater", lambda seconds, fn: queued.append(fn))

    def tick(times=1):
        for _ in range(times):
            now, queued[:] = list(queued), []
            for fn in now:
                fn()
    return tick, lambda seconds, fn: queued.append(fn)


class _Event:
    def __init__(self, code, flags):
        self.code, self.flags = code, flags

    def keyCode(self):
        return self.code

    def modifierFlags(self):
        return self.flags


def test_a_talk_hold_whose_release_never_arrived_ends_by_itself(monkeypatch):
    tick, later = _timers(monkeypatch)
    real = [FN | CONTROL]
    monkeypatch.setattr(hotkeys, "real_flags", lambda: real[0], raising=False)
    calls = []
    chord = hotkeys.ModifierChord("fn+ctrl", lambda: calls.append("hold"), lambda: calls.append("release"))
    chord.flags(_Event(59, FN | CONTROL), later)
    tick(4)
    assert calls == ["hold"]                    # still down: it stays
    real[0] = 0                                 # let go, and no event came
    tick(4)
    assert calls == ["hold", "release"] and not chord.holding
    tick(4)
    assert calls == ["hold", "release"]


def test_a_dictation_hold_whose_release_never_arrived_ends_by_itself(monkeypatch):
    tick, _ = _timers(monkeypatch)
    real = [FN]
    monkeypatch.setattr(hotkeys, "real_flags", lambda: real[0], raising=False)
    calls = []
    hold = hotkeys.ModifierHold("fn", lambda: calls.append("hold"), lambda: calls.append("release"))
    hold._flags(_Event(63, FN))
    tick(4)
    real[0] = 0
    tick(4)
    assert calls == ["hold", "release"] and not hold.holding
    hold._flags(_Event(63, 0))                  # the late event, if it comes, does nothing
    assert calls == ["hold", "release"]


def test_a_key_state_that_cannot_be_read_never_ends_a_hold(monkeypatch):
    tick, later = _timers(monkeypatch)
    monkeypatch.setattr(hotkeys, "real_flags", lambda: 0, raising=False)      # never shows the keys at all
    calls = []
    chord = hotkeys.ModifierChord("fn+ctrl", lambda: calls.append("hold"), lambda: calls.append("release"))
    chord.flags(_Event(59, FN | CONTROL), later)
    tick(8)
    assert calls == ["hold"] and chord.holding


def test_a_talk_hold_that_the_mac_slept_through_is_not_acted_on(monkeypatch):
    talk = d.Capture("t")
    monkeypatch.setattr(talk, "_plain_mic_if_needed", lambda gen=None: None)
    talk.begin()
    talk.chunks, talk._bytes = [b"\x00\x20" * 16000], 32000
    talk.began, talk.began_wall = time.monotonic() - 5, time.time() - 3600
    monkeypatch.setattr(d, "talk", talk)
    m = session.Mint.__new__(session.Mint)
    printed, states = [], []
    m._ptt, m._print, m._state = True, printed.append, lambda *a: states.append(a)
    m._play_tapped, m._idle_state = lambda: None, lambda: "sleeping"
    asyncio.run(m.hold_to_talk(False))
    assert states == [("sleeping",)] and "slept" in printed[0]


# --- a second dictation while the first is still written: what the first one may do --------------------------------

class _Board:
    text = None

    def clearContents(self):
        pass

    def setString_forType_(self, text, kind):
        self.text = text


@pytest.fixture
def two(monkeypatch):
    """A dictation being written (job 1, begun in app 111) while a newer one listens."""
    from mint.tools import everyday, fastinput
    from mint.voice import fn_key
    board, told, keys, front = _Board(), [], [], [111]
    monkeypatch.setattr(d, "_general_board", lambda: board)
    monkeypatch.setattr(d, "_tell", lambda title, text: told.append(title))
    monkeypatch.setattr(d, "_front_pid", lambda: front[0])
    monkeypatch.setattr(d, "_live_view", lambda *a: None)
    monkeypatch.setattr(d, "_state", {"job": 2, "mode": "recording", "app_pid": 222})
    monkeypatch.setattr(d._tls, "job", {"job": 1, "app_pid": 111, "mode": "writing"}, raising=False)
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    monkeypatch.setattr(fastinput, "press_key", lambda *a, **k: keys.append(a))
    monkeypatch.setattr(fn_key, "dismiss_picker", lambda *a, **k: None)
    monkeypatch.setattr(everyday, "_Clipboard", lambda: __import__("contextlib").nullcontext(
        type("Clip", (), {"board": _Board()})()))
    return board, told, keys, front


def test_the_first_dictation_never_lands_in_the_app_of_the_second(two):
    board, _told, keys, front = two
    assert d._paste("one") == d.PASTED and keys              # still the same app: pasted
    keys.clear()
    front[0] = 222
    assert d._paste("one") == d.COPIED and keys == [] and board.text == "one"


def test_a_failure_of_the_first_dictation_is_told_and_leaves_the_second_alone(two):
    _board, told, _keys, _front = two
    d._end("failed", error="Couldn't reach Gemini")
    d._end("done", text="one", pasted=False, note="copied")
    d._end("done", text="one", pasted=False)
    d._end("done", text="one", pasted=True)
    assert len(told) == 3 and "clipboard" in told[1] and "clipboard" not in told[2]
    assert d._state["mode"] == "recording"


def test_a_dictation_the_mac_slept_through_is_only_copied(two, monkeypatch):
    board, _told, keys, _front = two
    monkeypatch.setattr(d._tls, "job", {"job": 2, "app_pid": 222, "slept": True})
    assert d._paste("old words") == d.COPIED and keys == [] and board.text == "old words"


def test_mints_own_paste_does_not_drop_the_next_dictation(monkeypatch):
    Quartz = pytest.importorskip("Quartz")
    from mint.tools import fastinput
    tick, _ = _timers(monkeypatch)
    monkeypatch.setattr(hotkeys, "real_flags", lambda: None)
    sent = []
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    monkeypatch.setattr(Quartz, "CGEventPost", lambda tap, event: sent.append(event))
    fastinput.press_key("v", ["command"])
    user = Quartz.CGEventCreateKeyboardEvent(None, 9, True)

    def told(event):
        return type("E", (), {"CGEvent": lambda self: event})()
    calls = []
    hold = hotkeys.ModifierHold("fn", lambda: calls.append("hold"), lambda: None, on_drop=lambda: calls.append("drop"))
    hold._flags(_Event(63, FN))
    hold._key(told(sent[0]))
    tick(2)
    assert calls == ["hold"]
    chord = hotkeys.ModifierChord("fn+ctrl", lambda: calls.append("talk"), lambda: None,
                                  on_drop=lambda: calls.append("drop"))
    chord.flags(_Event(59, FN | CONTROL), lambda s, fn: None)
    chord.key(told(sent[0]))
    assert calls == ["hold"] and not chord.spoiled
    chord.key(told(user))                                    # the user's own key still makes it a shortcut
    assert calls == ["hold", "drop"]


def test_the_key_check_asks_each_key_and_not_the_last_events_flags(monkeypatch, _no_real_keyboard):
    Quartz = pytest.importorskip("Quartz")
    monkeypatch.setattr(Quartz, "CGEventSourceFlagsState", lambda state: 0)
    monkeypatch.setattr(Quartz, "CGEventSourceKeyState", lambda state, code: code in (63, 62))
    assert _no_real_keyboard() == FN | CONTROL
