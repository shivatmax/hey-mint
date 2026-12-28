# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""After the talk keys are let go: a request with no answer is not left to die in silence."""

import asyncio
import threading
import time
import types

import pytest

from mint.app import session
from mint.voice import listening


class _Session:
    async def send_realtime_input(self, **kwargs):
        pass


def _mint():
    m = session.Mint.__new__(session.Mint)
    m.session = _Session()
    m.printed, m.moved = [], []
    m._print = m.printed.append
    m._move_model = lambda why, **kw: m.moved.append(why)
    m._busy, m._tool_task, m._ptt, m._verdict = False, None, False, None
    m._last_chunk_at, m._unanswered, m._heard, m._seg = 0.0, "", "", 0
    m._dropping = m._suppress_turn = False
    return m


def test_a_held_request_with_nothing_back_moves_to_another_model(monkeypatch):
    """18:37 in the log: keys let go, nothing came, Mint went back to rest and the words were gone."""
    monkeypatch.setattr(session, "STALL_AFTER", 0.2)
    m = _mint()

    async def run():
        m.loop = asyncio.get_running_loop()
        await m._send_clip(m.session, {"pcm": bytes(32000), "sends": 0, "at": time.monotonic()})
        await asyncio.sleep(0.5)
    asyncio.run(run())
    assert m.moved == ["no answer in 0.2 s"]


def test_an_answered_held_request_is_left_alone(monkeypatch):
    monkeypatch.setattr(session, "STALL_AFTER", 0.2)
    m = _mint()

    async def run():
        m.loop = asyncio.get_running_loop()
        await m._send_clip(m.session, {"pcm": bytes(32000), "sends": 0, "at": time.monotonic()})
        m._asked_at = 0.0                  # the answer began (_note_latency)
        await asyncio.sleep(0.5)
    asyncio.run(run())
    assert m.moved == []


def test_mint_does_not_go_back_to_rest_while_a_held_request_or_the_keys_wait(monkeypatch):
    for held, keys in (({"sends": 1, "at": time.monotonic()}, False), (None, True)):
        m = _mint()
        slept = []
        m.go_to_sleep = slept.append
        m._held_clip, m._ptt = held, keys
        m.audio = types.SimpleNamespace(muted=False, playing=False)
        m.audio_in = types.SimpleNamespace(empty=lambda: True)
        m.asleep, m.paused, m.hands_free, m._ptt_turn, m.task = False, True, True, True, None
        m._held, m._answer_task, m._server_at, m._tools_at, m._last_voice = [], None, 0.0, 0.0, 0.0
        m._window = listening.Window(follow_up=1.0)
        m._window.woke(time.monotonic() - 60)
        looks = []

        async def nap():
            looks.append(1)
            if len(looks) > 2:
                raise asyncio.CancelledError
        m._idle_nap = nap
        try:
            asyncio.run(m._idle_loop(0.0))
        except asyncio.CancelledError:
            pass
        assert slept == [], (held, keys)


def test_looking_at_what_is_in_front_does_not_stop_the_sound(monkeypatch):
    """_context_after asks Chrome for its tabs (AppleScript): on the event loop it froze playback and the mic."""
    seen = []
    m = _mint()
    m._context_after = lambda name: seen.append(threading.current_thread()) or ""
    asyncio.run(m._glance("open_url"))
    assert seen and seen[0] is not threading.main_thread()


def test_a_long_hold_that_recorded_nothing_at_all_says_the_microphone_did_not_start(monkeypatch):
    """A 30 s hold with not one byte (the microphone never opened) read like a silent tap."""
    from mint.voice import dictation
    monkeypatch.setattr(dictation.Capture, "_plain_mic_if_needed", lambda self, *a: None)
    monkeypatch.setattr(dictation, "_ring", [])
    for held, told in ((30.0, True), (0.1, False)):
        m = _mint()
        lines = []
        m.ui = types.SimpleNamespace(flash_face=lines.append, action=lines.append, set_state=lambda *a: None)
        m.paused, m.asleep, m._tap_cut, m._tap_kept, m._held_clip = True, True, False, [], None
        m._state = lambda *a: None
        m._ptt = True
        dictation.talk.begin()
        dictation.talk.began -= held
        asyncio.run(m.hold_to_talk(False))
        assert ("microphone did not start" in " ".join(m.printed)) is told
        assert bool(lines) is told


@pytest.mark.parametrize("answering, since, stays", [(True, 20, True), (True, 200, False), (False, 20, False)])
def test_mint_stays_awake_while_the_model_on_this_mac_thinks(answering, since, stays):
    """It may think longer than the window is open; one that hangs doesn't keep Mint awake for ever."""
    m = _mint()
    slept = []
    m.go_to_sleep = slept.append
    m.session = types.SimpleNamespace(local=True, answering=lambda: answering)
    m._held_clip, m._ptt, m._busy = None, False, False
    m._voice_turn = m._turn_open = False
    m.audio = types.SimpleNamespace(muted=False, playing=False)
    m.audio_in = types.SimpleNamespace(empty=lambda: True)
    m.asleep, m.paused, m.hands_free, m.task = False, False, True, None
    m._held, m._answer_task, m._last_voice = [], None, 0.0
    m._server_at = m._tools_at = time.monotonic() - since
    m._window = listening.Window(follow_up=1.0)
    m._window.woke(time.monotonic() - 60)
    looks = []

    async def nap():
        looks.append(1)
        if len(looks) > 2:
            raise asyncio.CancelledError
    m._idle_nap = nap
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(m._idle_loop(0.0))
    assert (slept == []) is stays
