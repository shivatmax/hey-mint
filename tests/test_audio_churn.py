# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""9 Dec: "sometimes audio came, sometimes it breaks". mint.log had 212 "audio: restarting" lines in one evening of
hold-to-talk: the engine was rebuilt when the mic came back for Mint's reply (rest -> wake), on the engine's own
"audio setup changed" notices, and by the silent-mic watchdog while Mint was speaking. A rebuild cuts the mic and
Mint's voice. Fakes only (see test_audio_teardown): no real audio unit, no microphone, no sound."""
import asyncio

import test_audio_teardown as base
from mint.voice import engine as audio_vp


def _make(monkeypatch):
    log, timers = [], []
    engines, clock = base._fakes(monkeypatch, log, timers)
    a = audio_vp.VoiceAudio(echo="on", quiet_asleep=False)
    a._start()
    a.restarts = []
    real = a.restart
    a.restart = lambda reason: (a.restarts.append(reason), real(reason))[1]
    return a, engines, timers, clock


def _other_devices(monkeypatch):
    monkeypatch.setattr(audio_vp.audio_devices, "default_device", lambda output: 8 if output else 7)


def test_waking_for_a_reply_starts_the_engine_again_instead_of_rebuilding(monkeypatch):
    a, engines, _, _ = _make(monkeypatch)
    seen = []
    a.on_reconfigure = seen.append
    a.rest()
    assert a.resting and not a._started and a.engine.running is False
    a.wake()                                   # hold-to-talk: the mic was off, Mint now speaks
    assert not a.restarts and len(engines) == 1
    assert a._started and a.engine.running and not a.resting
    assert seen == [a]                         # the session still hears "reconfigured" (mic reopened)


def test_waking_after_the_devices_changed_still_rebuilds(monkeypatch):
    a, engines, _, _ = _make(monkeypatch)
    a.rest()
    _other_devices(monkeypatch)
    a.wake()
    assert a.restarts == ["the microphone is on again, or Mint speaks"] and len(engines) == 2


def test_a_notice_with_unchanged_devices_and_a_running_engine_is_ignored(monkeypatch):
    a, engines, _, clock = _make(monkeypatch)
    clock.now += 10
    a._schedule_restart("the audio setup changed", device_change=True)
    a._after_notice("the audio setup changed")
    assert not a.restarts and len(engines) == 1 and not a._restart_pending


def test_a_notice_posted_during_settling_is_checked_afterwards_not_dropped(monkeypatch):
    a, _, timers, clock = _make(monkeypatch)
    assert clock.now < a._settle_until         # just started
    before = len(timers)
    a._schedule_restart("the audio setup changed", device_change=True)
    assert a._restart_pending and len(timers) == before + 1
    assert timers[-1].wait >= a._settle_until - clock.now - 1e-6


def test_a_stopped_engine_is_started_in_place_when_nothing_else_changed(monkeypatch):
    a, engines, _, _ = _make(monkeypatch)
    a.engine.running = False                   # what the system does on a configuration change
    a._after_notice("the audio setup changed")
    assert not a.restarts and len(engines) == 1 and a.engine.running and a._started


def test_a_real_device_change_rebuilds(monkeypatch):
    a, engines, _, _ = _make(monkeypatch)
    _other_devices(monkeypatch)
    a._after_notice("the audio setup changed")
    assert a.restarts == ["the audio setup changed"] and len(engines) == 2


def test_no_rebuild_while_mint_speaks_it_waits_for_the_last_word(monkeypatch):
    a, engines, timers, _ = _make(monkeypatch)
    _other_devices(monkeypatch)
    a.playing = True
    a._after_notice("the audio setup changed")
    assert not a.restarts and len(engines) == 1                    # Mint's reply is not cut
    a._pending = 0
    a._maybe_idle()                                                 # the reply ended
    timers[-1].fire()
    assert a.restarts == ["the audio setup changed"] and len(engines) == 2


def test_the_speaker_vanishing_rebuilds_even_while_speaking(monkeypatch):
    a, engines, _, _ = _make(monkeypatch)
    monkeypatch.setattr(audio_vp.audio_devices, "default_device", lambda output: 8 if output else 1)
    monkeypatch.setattr(audio_vp.audio_devices, "describe", lambda d: None if d == 2 else {"name": "x"})
    a.playing = True
    a._after_notice("the audio setup changed")
    assert a.restarts == ["the audio setup changed"]


def test_a_mode_switch_waits_while_mint_speaks(monkeypatch):
    a, engines, timers, _ = _make(monkeypatch)
    a.playing = True
    a.echo_cancelled = False                   # wants echo cancellation (speakers, on) but has none
    a._switch_later("a conversation started")
    timers[-1].fire()
    assert not a.restarts and a._switching     # waiting, another check armed
    a.playing = False
    timers[-1].fire()
    assert a.restarts == ["a conversation started"] and not a._switching


def _run_watchdog(a, monkeypatch, clock, beats):
    async def go():
        async def timeout(coro, timeout):
            coro.close()
            await asyncio.sleep(0.01)
            raise asyncio.TimeoutError
        monkeypatch.setattr(audio_vp.asyncio, "wait_for", timeout)
        task = asyncio.ensure_future(a.listen(lambda pcm: None))
        for _ in range(beats):
            clock.now += 10
            await asyncio.sleep(0.05)
        task.cancel()
    asyncio.run(go())


def test_a_silent_mic_never_rebuilds_while_mint_speaks(monkeypatch):
    a, engines, _, clock = _make(monkeypatch)
    a._pending = 1
    a.playing = True
    _run_watchdog(a, monkeypatch, clock, 4)
    assert not a.restarts and len(engines) == 1


def test_a_silent_mic_is_started_in_place_first_and_rebuilt_only_if_that_did_not_help(monkeypatch):
    a, engines, _, clock = _make(monkeypatch)
    _run_watchdog(a, monkeypatch, clock, 1)
    assert not a.restarts and len(engines) == 1                    # first silence: started again in place
    _run_watchdog(a, monkeypatch, clock, 6)
    assert a.restarts and len(engines) >= 2                        # still silent: now a rebuild
