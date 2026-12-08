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
    assert a._notice_armed and not a._restart_pending and len(timers) == before + 1   # (blocks no reply)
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
    assert not a.restarts and a._switch_deferred and not a._switching   # waiting; a reply must not wait for it
    a.playing = False
    timers[-1].fire()
    assert a.restarts == ["a conversation started"] and not a._switching and not a._switch_deferred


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


def test_a_start_notice_after_waking_does_not_hold_the_reply(monkeypatch):
    a, _, _, _ = _make(monkeypatch)
    a.rest()
    a.wake()
    a._schedule_restart("the audio setup changed", device_change=True)    # the engine's own start notice
    assert not a._restart_pending and not a._restarting and not a._switching   # what play() waits on


def test_barge_in_runs_the_rebuild_that_waited_for_the_last_word(monkeypatch):
    a, engines, timers, _ = _make(monkeypatch)
    _other_devices(monkeypatch)
    a.playing, a._pending = True, 1
    a._after_notice("the audio setup changed")
    assert a._restart_after_play and not a.restarts
    a.player.stop = lambda: None
    a.flush()                                  # the user cut in: nothing will end the reply by itself
    assert not a._restart_after_play
    timers[-1].fire()
    assert a.restarts == ["the audio setup changed"] and len(engines) == 2


def test_a_deferred_rebuild_is_kept_while_backing_off(monkeypatch):
    a, _, timers, _ = _make(monkeypatch)
    a._retry_after = 1e12                      # backing off
    before = len(timers)
    a._schedule_restart("the audio setup changed")
    assert a._restart_after_play == "the audio setup changed" and len(timers) == before


def test_a_start_decided_before_a_rebuild_ran_leaves_the_fresh_engine_alone(monkeypatch):
    a, engines, _, clock = _make(monkeypatch)
    starts = []
    real = a._start
    a._start = lambda: (starts.append(1), real())[1]
    decided = clock.now
    clock.now += 1
    a._restarted_at = clock.now                # a rebuild finished while the caller waited for the lock
    assert a._resume_engine("the microphone went silent", decided) and not starts
    a._restarted_at = 0.0
    a._last_tap = clock.now                    # running, with audio coming in
    assert a._resume_engine("the microphone went silent", clock.now) and not starts


def test_mint_is_not_speaking_for_ever_when_the_completions_never_come(monkeypatch):
    a, _, _, clock = _make(monkeypatch)
    a.playing, a._pending, a._speech_until = True, 2, clock.now + 1
    assert a._speaking()
    clock.now += 1 + audio_vp.SPEAK_GRACE + 1
    assert not a._speaking() and a._pending == 0 and not a.playing


def test_waking_after_the_microphone_format_changed_rebuilds(monkeypatch):
    a, engines, _, _ = _make(monkeypatch)
    a.rest()
    a.mic.outputFormatForBus_ = lambda _b: type("F", (), {"sampleRate": lambda self: 44100.0})()
    a.wake()
    assert a.restarts == ["the microphone is on again, or Mint speaks"] and len(engines) == 2


def test_a_short_rest_resumes_in_place_but_a_long_one_lets_the_engine_go(monkeypatch):
    a, engines, timers, _ = _make(monkeypatch)
    a.rest()
    release = next(t for t in timers if t.fn == a._release_rest)
    assert release.wait == audio_vp.REST_KEEP
    a.wake()                                   # hold-to-talk cadence: in place
    assert not a.restarts and len(engines) == 1
    release.fire()                             # (stale: the rest ended)
    assert not a._graph_dropped
    a.rest()
    next(t for t in timers if t.fn == a._release_rest and t is not release).fire()
    assert a._graph_dropped and a._observers == []
    a.wake()                                   # a long rest: a new engine, the mic surely free meanwhile
    assert a.restarts == ["the microphone is on again, or Mint speaks"] and len(engines) == 2


def test_waking_after_a_call_took_the_mic_during_a_rest_rebuilds(monkeypatch):
    a, engines, _, _ = _make(monkeypatch)
    a.rest()
    a.suspend("call")                          # tears down, observers and all
    a.resume()                                 # resting: nothing starts yet
    a.wake()
    assert a.restarts == ["the microphone is on again, or Mint speaks"] and len(engines) == 2
    assert a._observers                        # the new engine's "setup changed" notices are watched


def test_late_completions_after_the_speaking_timeout_report_idle_once(monkeypatch):
    a, _, timers, clock = _make(monkeypatch)
    idles = []
    a._on_idle, a._loop = object(), type("L", (), {"call_soon_threadsafe": lambda self, fn: idles.append(1)})()
    a.playing, a._pending, a._speech_until = True, 2, clock.now
    a._speech_gen = 5
    clock.now += audio_vp.SPEAK_GRACE + 1
    assert not a._speaking() and idles == [1]       # gave up: idle reported once
    a._finished_one(5)                              # the old completions arrive late
    a._finished_one(5)
    assert idles == [1] and not [t for t in timers if t.fn == a._maybe_idle]


def test_a_barge_in_reports_idle_exactly_once_so_the_session_reopens_the_mic(monkeypatch):
    a, _, timers, _ = _make(monkeypatch)
    idles = []
    a._on_idle, a._loop = object(), type("L", (), {"call_soon_threadsafe": lambda self, fn: idles.append(1)})()
    gen = a._speech_gen
    a.playing, a._pending = True, 2
    a.player.stop = lambda: None
    a.flush()                                  # the user cut in (session._flush_playback -> _done_speaking)
    assert idles == [1] and not a.playing and a._pending == 0
    a._finished_one(gen)                       # the stopped buffers' completions arrive (stale)
    a._finished_one(gen)
    for t in [t for t in timers if t.fn == a._maybe_idle]:
        t.fire()
    assert idles == [1]


def _idle_counter(a):
    idles = []
    a._on_idle, a._loop = object(), type("L", (), {"call_soon_threadsafe": lambda self, fn: idles.append(1)})()
    a.player.stop = lambda: None
    return idles


def test_a_flush_with_nothing_playing_reports_no_idle(monkeypatch):
    a, _, _, _ = _make(monkeypatch)
    idles = _idle_counter(a)
    a.flush()                                  # a stop, a new session, "voice off": no mic unmuting, no follow-up window
    assert idles == []


def test_a_flush_while_speaking_reports_idle_once(monkeypatch):
    a, _, _, _ = _make(monkeypatch)
    idles = _idle_counter(a)
    a.playing, a._pending = True, 1
    a.flush()
    a.flush()                                  # (a second stop right after: nothing playing any more)
    assert idles == [1]


def test_a_rebuild_in_the_middle_of_a_reply_reports_idle_once(monkeypatch):
    a, engines, _, _ = _make(monkeypatch)
    idles = _idle_counter(a)
    a.playing, a._pending = True, 2
    a.restart("settings changed")
    assert idles == [1] and len(engines) == 2 and not a.playing


def test_a_rebuild_when_silent_reports_no_idle(monkeypatch):
    a, _, _, _ = _make(monkeypatch)
    idles = _idle_counter(a)
    a.restart("settings changed")
    assert idles == []


def test_a_call_taking_the_speaker_mid_reply_reports_idle_once(monkeypatch):
    a, _, _, _ = _make(monkeypatch)
    idles = _idle_counter(a)
    a.playing, a._pending = True, 1
    a.suspend("call")
    assert idles == [1]


def test_a_rebuild_between_deciding_and_waking_is_not_torn_down(monkeypatch):
    a, engines, _, clock = _make(monkeypatch)
    a.rest()
    starts = []
    real = a._start
    a._start = lambda: (starts.append(1), real())[1]
    real_reusable = a._reusable
    a._reusable = lambda: (setattr(a, "_restarted_at", clock.now + 1), real_reusable())[1]   # a rebuild in the gap
    a.wake()
    assert not starts and not a.restarts
