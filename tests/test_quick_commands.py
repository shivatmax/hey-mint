# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Instant commands: what counts as one, and short ones read on this Mac before Gemini's transcript has them. No
network, no speech model, nothing runs on the Mac."""
import asyncio
import time
from types import SimpleNamespace as NS

import pytest
from test_voice_path import _run, mint  # noqa: F401  (the fixture)

from mint.app import instant, session
from mint.core import prefs
from mint.voice import local_speech, turns

FRAME = 1280                    # 40 ms


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(instant, "_done", [])
    monkeypatch.setattr(instant, "_last", (0.0, "", {}))
    monkeypatch.setattr(instant, "_model_calls", [])
    monkeypatch.setattr(instant, "_running", {})
    monkeypatch.setattr(instant, "_results", {})
    monkeypatch.setattr(instant, "browser_in_front", lambda: True)
    monkeypatch.setattr(instant, "_apps", (time.monotonic(), {"safari": "Safari", "calendar": "Calendar", "acme": "Acme"}))


# --- what is an instant command ---------------------------------------------------------------------------------

@pytest.mark.parametrize("said, tool, args", [
    ("Next tab.", "press_key", {"key": "tab", "modifiers": ["control"]}),
    ("go to the previous tab", "press_key", {"key": "tab", "modifiers": ["control", "shift"]}),
    ("Okay, open a new tab please", "press_key", {"key": "t", "modifiers": ["command"]}),
    ("reopen the closed tab", "press_key", {"key": "t", "modifiers": ["command", "shift"]}),
    ("Go back.", "press_key", {"key": "[", "modifiers": ["command"]}),
    ("zoom in a bit", "press_key", {"key": "equal", "modifiers": ["command"]}),
    ("refresh this page", "press_key", {"key": "r", "modifiers": ["command"]}),
    ("Scroll down.", "scroll", {"direction": "down", "amount": 5}),
    ("scroll up a little", "scroll", {"direction": "up", "amount": 2}),
    ("scroll down a lot", "scroll", {"direction": "down", "amount": 15}),
    ("Hey Mint, open Safari", "open_app", {"name": "Safari"}),
    ("launch the Acme app", "open_app", {"name": "Acme"}),
    ("open the Calendar app", "open_app", {"name": "Calendar"}),
])
def test_commands(said, tool, args):
    assert instant.match(said)[:2] == (tool, args)


@pytest.mark.parametrize("said", [
    "next tab over there", "open the file from yesterday", "scroll down to the pricing part", "don't scroll down",
    "new tab with the weather in Lisbon", "again", "a little more", "open my calendar", "open calendar", "open Globex",
    "I want to go back", "start Safari downloads", "zoom in on the map"])
def test_not_commands(said):
    assert instant.match(said) is None


def test_every_key_exists():
    from mint.tools.fastinput import KEYS
    assert all(key in KEYS for _words, key, _mods, _label in instant._BROWSER_KEYS)


def test_browser_words_need_a_browser(monkeypatch):
    monkeypatch.setattr(instant, "browser_in_front", lambda: False)
    assert instant.match("next tab") is None and instant.match("go back") is None
    assert instant.match("scroll down")


def test_again_repeats_the_last_scroll_or_zoom_only():
    instant.ran("scroll", {"direction": "down", "amount": 5}, "scroll down")
    assert "Already done" in instant.claim("scroll", {"direction": "down"})          # the model's own call for it
    assert instant.match("again")[:2] == ("scroll", {"direction": "down", "amount": 5})
    assert instant.match("a little more")[1]["amount"] == 2
    instant.model_ran("press_key", {"key": "equal", "modifiers": ["command"]})
    assert instant.match("more")[:2] == ("press_key", {"key": "equal", "modifiers": ["command"]})
    instant.model_ran("type_text", {"text": "x"})
    assert instant.match("again") is None                # again what? the model knows
    instant._last = (time.monotonic() - instant.AGAIN_FOR - 1, "scroll", {"direction": "down"})
    assert instant.match("again") is None


def test_the_model_doing_the_same_another_way_is_not_a_second_time():
    keys = {"key": "tab", "modifiers": ["control"]}
    instant.ran("press_key", keys, "next tab")
    assert instant.claim("menu", {"path": "Window > Show Next Tab"}, "next tab and read it to me") is None
    assert instant.claim("menu", {"path": "Window > Show Next Tab"}, "Next tab.")
    instant.ran("press_key", keys, "next tab")
    assert instant.claim("press_key", {"key": "Tab", "modifiers": "ctrl"})
    assert instant.claim("press_key", keys) is None


def test_words_that_often_begin_a_longer_sentence():
    assert all(instant.hesitant(w) for w in ("Next.", "play", "Mint, pause", "open Safari"))
    assert not any(instant.hesitant(w) for w in ("next tab", "scroll down", "volume 30"))


# --- the sound of a short command -------------------------------------------------------------------------------

def _feed(ears, pattern):
    """`pattern`: (seconds, loud) pieces. The utterances that came out, in seconds of sound."""
    out = []
    for seconds, loud in pattern:
        for _ in range(round(seconds / 0.04)):
            whole = ears.feed(bytes(FRAME), loud)
            if whole:
                out.append(len(whole) / turns.RATE_BYTES)
    return out


def test_a_short_utterance_comes_out_once_with_a_little_before_it():
    ears = turns.ShortWords()
    (length,) = _feed(ears, [(2, False), (0.8, True), (2, False)])
    assert 0.8 + ears.QUIET <= length <= 0.8 + ears.QUIET + ears.LEAD + 0.1 and ears.utterance == 1


def test_a_long_request_a_click_and_a_pause():
    assert _feed(turns.ShortWords(), [(6, True), (1, False)]) == []                      # not a command
    assert _feed(turns.ShortWords(), [(1, False), (0.08, True), (1, False)]) == []       # a click
    assert len(_feed(turns.ShortWords(), [(0.6, True), (0.2, False), (0.6, True), (1, False)])) == 1
    ears = turns.ShortWords()
    assert len(_feed(ears, [(6, True), (1, False), (0.6, True), (1, False)])) == 1       # the next one is heard


def test_the_end_of_something_half_heard_is_not_a_command():
    ears = turns.ShortWords()
    ears.skip()
    assert _feed(ears, [(0.6, True), (1, False)]) == []
    assert len(_feed(ears, [(0.6, True), (1, False)])) == 1


# --- in a session ------------------------------------------------------------------------------------------------

@pytest.fixture
def quick(mint, monkeypatch):  # noqa: F811
    """A session awake with a speech model on this Mac that hears `quick.words`."""
    ran, m = [], mint
    m.words, m.took = "next tab", 0.0

    def hears(pcm, **_):
        time.sleep(m.took)
        return m.words

    async def dispatch(name, args):
        ran.append((name, args))
        return "Done.", None
    monkeypatch.setattr(local_speech, "ready", lambda *a: True)
    monkeypatch.setattr(local_speech, "warm", lambda *a: None)
    monkeypatch.setattr(local_speech, "transcribe_preview", hears)
    monkeypatch.setattr(session.tools, "dispatch", dispatch)
    monkeypatch.setitem(prefs.DEFAULTS, "quick_commands", True)
    del m._instant_poke
    m.asleep = m.paused = False
    m.ran = ran
    return m


async def _say(m, seconds=0.8, after=0.5, event=None):
    for loud, length in ((True, seconds), (False, after)):
        for _ in range(round(length / 0.04)):
            m._hear_short(bytes(FRAME), loud, event)
    await asyncio.sleep(0.05)


async def _wait(check, longest=3.0):
    end = time.monotonic() + longest
    while not check() and time.monotonic() < end:
        await asyncio.sleep(0.02)
    return bool(check())


def test_a_command_runs_before_the_transcript_and_not_again_with_it(quick):
    m = quick

    async def scenario():
        m._open_quick_ears()
        began = time.monotonic()
        await _say(m)
        assert await _wait(lambda: m.ran) and time.monotonic() - began < 0.5
        await m._on_heard("Next tab.")
        await asyncio.sleep(instant.QUIET + 0.2)
        assert len(m.ran) == 1
        assert "lready" in instant.claim("press_key", {"key": "tab", "modifiers": ["control"]}, m._heard)
    _run(m, scenario)


def test_said_twice_is_done_twice(quick):
    m = quick

    async def scenario():
        m._open_quick_ears()
        await _say(m)
        assert await _wait(lambda: len(m.ran) == 1)
        instant._done[0] = (instant._done[0][0] - 1.1, *instant._done[0][1:])
        await _say(m)                                            # before the transcript of the first
        assert await _wait(lambda: len(m.ran) == 2)
        for _ in range(2):
            m._heard, m._instant_last = "Next tab.", ("", 0.0)
            m._turn_open = True
            m._instant_poke()
            await asyncio.sleep(instant.QUIET + 0.1)
        assert len(m.ran) == 2
    _run(m, scenario)


@pytest.mark.parametrize("case", ["late", "asleep", "stopped", "longer", "not a command", "no model", "meeting"])
def test_what_is_left_to_the_model(quick, case, monkeypatch):
    m = quick

    async def scenario():
        m._open_quick_ears()
        if case == "late":
            m.took = 1.7
        elif case == "not a command":
            m.words = "next week I am away"
        elif case == "no model":
            m.words = None
        elif case == "meeting":
            m.words = "start a google meet"
            monkeypatch.setattr(m, "_meet_request", lambda **k: m.ran.append("meet"))
        elif case in ("asleep", "stopped", "longer"):
            m.took = 0.2
        await _say(m)
        if case == "asleep":
            m.asleep = True
        elif case == "stopped":
            m._stop_epoch += 1
        elif case == "longer":                                   # "next tab ... and then"
            m._hear_short(bytes(FRAME), True)
        await asyncio.sleep(1.9 if case == "late" else 0.5)
        assert m.ran == []
    _run(m, scenario)


def test_a_word_that_may_go_on_waits_a_little_longer(quick):
    m = quick
    m.words = "Next."

    async def scenario():
        m._open_quick_ears()
        await _say(m, after=0.36)
        await asyncio.sleep(0.1)
        m._hear_short(bytes(FRAME), True)                          # "... week I am away"
        await asyncio.sleep(0.5)
        assert m.ran == []
    _run(m, scenario)


def test_what_cannot_simply_be_undone_waits_for_the_rest_of_the_sentence(quick, monkeypatch):
    m = quick
    m.words = "Lock the screen."

    async def scenario():
        # Its pause is held open here: what is said during it does not race the clock of a busy Mac.
        waits, over = [], asyncio.Event()

        class Held:
            def __getattr__(self, name):
                return getattr(asyncio, name)

            async def sleep(self, delay, *a):
                waits.append(delay)
                await over.wait()
        with monkeypatch.context() as held:
            held.setattr(session, "asyncio", Held())
            m._open_quick_ears()
            await _say(m, after=0.36)
            assert await _wait(lambda: waits, 20)
            assert waits[0] > 0.3                                  # most of instant.PAUSE is still to come
            m._hear_short(bytes(FRAME), True)                      # "... in ten minutes"
            over.set()
            await asyncio.sleep(0.05)
        assert m.ran == []
        m._open_quick_ears()
        await _say(m, after=0.36)
        assert await _wait(lambda: m.ran, 1.5)
    _run(m, scenario)


def test_louder_read_late_is_not_done_twice_but_said_twice_is(monkeypatch):
    monkeypatch.setattr(instant, "_volume_now", lambda: 40)
    monkeypatch.setattr(instant, "_louder", (float("-inf"), True))
    tool, args, _ = instant.match("volume up")
    assert not instant.just_did(tool, args, within=1.0)
    instant.ran(tool, instant.resolve(tool, args), "volume up")
    assert instant.just_did(tool, args, within=1.0)
    assert not instant.just_did(*instant.match("volume down")[:2], within=1.0)
    instant._louder = (time.monotonic() - 1.1, True)
    assert not instant.just_did(tool, args, within=1.0)


def test_the_wake_words_do_not_hide_a_repeat():
    instant.ran("press_key", {"key": "tab", "modifiers": ["control"]}, "Hey Mint, next tab")
    assert instant.claim("menu", {"path": "Window > Show Next Tab"}, "Next tab.")


def test_mints_own_voice_and_other_people_are_not_commands(quick):
    m = quick

    async def scenario():
        m._open_quick_ears()
        m.audio.playing = True
        await _say(m)
        m.audio.playing = False
        await _say(m, event="closed: not your voice")
        assert not await _wait(lambda: m.ran, 0.4)
        await _say(m, seconds=0)
        await _say(m)
        assert await _wait(lambda: m.ran)
    _run(m, scenario)


def test_with_a_voice_lock_it_waits_for_the_verdict(quick):
    m = quick

    async def scenario():
        m._open_quick_ears()
        m._gate = NS(state="pending")
        await _say(m)
        assert not await _wait(lambda: m.ran, 0.3)
        m._gate.state = "open"
        m._hear_short(bytes(FRAME), False, "open: your voice")
        assert await _wait(lambda: m.ran)
        m.ran.clear()
        instant._done.clear()
        m._gate.state = "pending"
        await _say(m)
        m._hear_short(bytes(FRAME), False, "closed: not your voice")
        m._hear_short(bytes(FRAME), False, "open: your voice")
        assert not await _wait(lambda: m.ran, 0.3)
    _run(m, scenario)


def test_stop_is_done_once_and_its_answer_is_not_spoken(quick, monkeypatch):
    m = quick
    m.words, stops, cuts = "Stop.", [], []
    real = m.stop_everything

    async def stop(source):
        stops.append(source)
        await real(source)
    monkeypatch.setattr(m, "stop_everything", stop)
    cut = m._cut_reply
    monkeypatch.setattr(m, "_cut_reply", lambda **k: (cuts.append(k), cut(**k)))

    async def scenario():
        m._open_quick_ears()
        await _say(m)
        assert await _wait(lambda: stops)
        before = len(cuts)
        await m._on_heard("Stop.")
        assert stops == ["voice"] and len(cuts) == before + 1
        m.words = "Don't stop."
        await _say(m)
        assert stops == ["voice"]
    _run(m, scenario)


def test_held_on_the_talk_keys_it_works_with_no_connection(quick):
    m = quick

    async def scenario():
        m._open_quick_ears()
        m.paused, m.session, m._held_clip = True, None, {"pcm": b""}
        await m._quick_check(bytes(FRAME * 20), None)
        assert m.ran and m._held_clip is None
        m.ran.clear()
        instant._done.clear()
        await m._quick_check(bytes(FRAME * 20), 1)               # (from the microphone while paused: no)
        assert not m.ran
    _run(m, scenario)


def test_only_with_a_model_and_enough_memory(quick, monkeypatch):
    m = quick
    assert m._quick_ears()
    monkeypatch.setattr(local_speech, "ready", lambda *a: False)
    assert not m._quick_ears()
    monkeypatch.setattr(local_speech, "ready", lambda *a: True)
    monkeypatch.setitem(prefs.DEFAULTS, "quick_commands", None)
    for gigabytes, expected in ((8, False), (16, True)):
        monkeypatch.setattr(session.os, "sysconf", lambda name, g=gigabytes: 4096 if "SIZE" in name else g * 2 ** 18)
        assert m._quick_ears() is expected
    monkeypatch.setitem(prefs.DEFAULTS, "quick_commands", False)
    assert not m._quick_ears()
