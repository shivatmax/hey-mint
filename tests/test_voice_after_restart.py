# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""11 Dec: "I'm not able to hear the agent... sometimes audio doesn't work". A hold-to-talk reply woke the resting
engine with a rebuild ("audio: restarting (the microphone is on again, or Mint speaks)"); the fresh engine stopped
itself again (its own "configuration changed"), the whole reply was scheduled into the stopped player, and nothing
started it again "while Mint speaks" - 3 s past the last chunk it was thrown away ("no playback for 3 s past the last
chunk"), the text on screen, no sound. Fakes only (see test_audio_teardown): no real audio unit, no sound."""
import asyncio
import logging
import threading
import types

import test_audio_teardown as base
from mint.voice import engine as audio_vp

CHUNK = b"\x01\x00" * 2400                     # 0.1 s of Mint's voice (24 kHz, 16-bit mono)


class _Player:
    """AVAudioPlayerNode: keeps its queue across the engine stopping and starting (only stop() clears it, calling
    the cleared buffers' completions); plays (calls the completions) only when the test says so."""

    def __init__(self):
        self.scheduled, self.queue = [], []    # every buffer ever scheduled; the ones still queued

    def scheduleBuffer_completionHandler_(self, buffer, handler):
        self.scheduled.append((buffer, handler))
        self.queue.append(handler)

    def render(self, count=None):
        """The player plays `count` queued buffers (all by default), in order."""
        todo = self.queue[:count] if count is not None else list(self.queue)
        del self.queue[:len(todo)]
        for handler in todo:
            handler()

    def play(self):
        pass

    def stop(self):
        cleared, self.queue = self.queue, []
        for handler in cleared:
            handler()

    def setVolume_(self, _v):
        pass


class _Buffer:
    def __init__(self, fmt, frames):
        self.data = bytearray(frames * 4)

    def setFrameLength_(self, _n):
        pass

    def floatChannelData(self):
        return [types.SimpleNamespace(as_buffer=lambda n: memoryview(self.data))]


def _make(monkeypatch):
    log, timers = [], []
    engines, clock = base._fakes(monkeypatch, log, timers)
    players = []

    def new_player():
        player = _Player()
        players.append(player)
        return player
    monkeypatch.setattr(audio_vp.A, "AVAudioPlayerNode", types.SimpleNamespace(alloc=lambda: types.SimpleNamespace(
        init=new_player)), raising=False)
    monkeypatch.setattr(audio_vp.A, "AVAudioPCMBuffer", types.SimpleNamespace(alloc=lambda: types.SimpleNamespace(
        initWithPCMFormat_frameCapacity_=_Buffer)), raising=False)
    a = audio_vp.VoiceAudio(echo="on", quiet_asleep=False)     # speakers, echo cancellation: one engine
    a._start()
    a.idles = []
    a._on_idle = lambda: a.idles.append(1)
    a._loop = types.SimpleNamespace(call_soon_threadsafe=lambda fn: fn())
    a.restarts = []
    real = a.restart
    a.restart = lambda reason: (a.restarts.append(reason), real(reason))[1]
    return a, engines, timers, clock, players


def _say(a, chunks):
    """Mint's reply through play(), as the session sends it (the loop thread)."""
    async def go():
        q = asyncio.Queue()
        task = asyncio.ensure_future(a.play(q, on_idle=a._on_idle))
        for chunk in chunks:
            await q.put(chunk)
        for _ in range(50):
            await asyncio.sleep(0.005)
            if q.empty():
                break
        await asyncio.sleep(0.02)
        task.cancel()
    loop = a._loop
    asyncio.run(go())
    a._loop = loop                             # (play() set the real loop; idles are counted by the fake)


def _on_player(players):
    return len(players[-1].scheduled)


def test_a_reply_into_an_engine_that_stopped_is_played_when_the_notice_comes(monkeypatch):
    """The log's case: the engine stopped under the reply; the notice must start it again, not wait for the reply."""
    a, engines, timers, clock, players = _make(monkeypatch)
    _say(a, [CHUNK] * 3)
    assert _on_player(players) == 3
    a.engine.running = False                   # its own "configuration changed": stopped, nothing plays
    a._after_notice("the audio setup changed")
    assert a.engine.running and a._started     # started again (in place: the devices are as built)
    assert not a._restart_after_play           # not put off until a reply that cannot end
    assert _on_player(players) == 6            # the 3 unplayed chunks scheduled again, in order
    assert len(players[-1].queue) == 3         # ... and only once: the old copies are not still queued
    players[-1].render()                       # the replayed ones play
    assert a._pending == 0 and a.playing


def test_a_stopped_engine_is_not_speaking(monkeypatch):
    """The watchdog and the notices leave the engine alone 'while Mint speaks' - but nothing plays when it stopped."""
    a, _, _, clock, players = _make(monkeypatch)
    _say(a, [CHUNK] * 2)
    assert a._speaking()
    a.engine.running = False
    assert not a._speaking()
    assert a._pending == 2 and a.playing       # (not given up: kept for the start that follows)


def test_a_chunk_arriving_while_the_engine_is_stopped_starts_it_first(monkeypatch, caplog):
    a, engines, _, _, players = _make(monkeypatch)
    _say(a, [CHUNK])
    a.engine.running = False                   # stopped right after the rebuild
    with caplog.at_level(logging.WARNING, logger="mint.voice.audio"):
        _say(a, [CHUNK])
    assert a.engine.running
    assert _on_player(players) == 3            # the first chunk again, then the new one
    assert "had stopped as Mint speaks" in caplog.text


def test_right_after_a_rebuild_play_does_not_churn_the_engine_the_stuck_check_does(monkeypatch):
    a, engines, timers, clock, players = _make(monkeypatch)
    a._restarted_at = clock.now                # rebuilt just now (two in quick succession crashed AVFAudio once)
    a.engine.running = False
    _say(a, [CHUNK])
    assert not a.engine.running and _on_player(players) == 1        # left alone, the chunk kept ...
    clock.now += audio_vp.FIRST_BUFFER_FOR + 1
    [t for t in timers if t.fn == a._stall_check][-1].fire()
    assert a.engine.running and _on_player(players) == 2            # ... and played once it was started again


def test_a_rebuild_in_the_middle_of_a_reply_plays_the_rest(monkeypatch):
    a, engines, timers, _, players = _make(monkeypatch)
    _say(a, [CHUNK] * 3)
    players[-1].render(1)                      # one chunk was heard
    a.restart("the audio setup changed")
    assert len(players) == 2 and len(engines) == 2
    assert _on_player(players) == 2            # the two unheard chunks, on the new player
    assert a.idles == [] and a.playing         # not cut: no "idle" until they have played
    players[-1].render()
    for t in [t for t in timers if t.fn == a._maybe_idle]:
        t.fire()
    assert a.idles == [1]


def test_playback_that_makes_no_progress_is_noticed_and_started_again(monkeypatch, caplog):
    """Whatever stopped it (the engine, or a player that does not render): a one-shot check while audio is queued."""
    a, engines, timers, clock, players = _make(monkeypatch)
    _say(a, [CHUNK] * 2)
    checks = [t for t in timers if t.fn == a._stall_check]
    assert len(checks) == 1                    # one timer, not one per chunk
    clock.now += audio_vp.FIRST_BUFFER_FOR + 1
    with caplog.at_level(logging.WARNING, logger="mint.voice.audio"):
        checks[0].fire()
    assert "Mint's voice is stuck" in caplog.text and "playing it now" in caplog.text
    assert _on_player(players) == 4            # the two again, on the started engine
    players[-1].render()
    assert a._pending == 0


def test_a_reply_that_will_not_play_is_given_up_loudly_and_once(monkeypatch, caplog):
    a, _, timers, clock, players = _make(monkeypatch)
    _say(a, [CHUNK])
    with caplog.at_level(logging.WARNING, logger="mint.voice.audio"):
        for _ in range(audio_vp.STALL_TRIES + 1):
            check = [t for t in timers if t.fn == a._stall_check][-1]
            clock.now += audio_vp.FIRST_BUFFER_FOR + 1
            check.fire()
    assert "would not play" in caplog.text
    assert a._pending == 0 and not a.playing and a.idles == [1]
    assert players[-1].queue == []             # the given-up words are not played later (a slow device waking)
    count = len([t for t in timers if t.fn == a._stall_check])
    clock.now += 10
    [t for t in timers if t.fn == a._stall_check][-1].fire()
    assert len([t for t in timers if t.fn == a._stall_check]) == count     # nothing queued: no timer at idle


def test_no_stuck_check_while_it_plays_or_at_idle(monkeypatch):
    a, _, timers, clock, players = _make(monkeypatch)
    _say(a, [CHUNK] * 2)
    check = [t for t in timers if t.fn == a._stall_check][-1]
    clock.now += 0.5
    players[-1].render()                       # it plays
    clock.now += audio_vp.STALL_FOR + 1
    check.fire()
    assert len(players[-1].scheduled) == 2 and not a.restarts       # nothing started again
    assert len([t for t in timers if t.fn == a._stall_check]) == 1  # and no timer left once it is done


def test_a_barge_in_during_a_rebuild_drops_the_kept_reply(monkeypatch):
    a, _, _, _, players = _make(monkeypatch)
    _say(a, [CHUNK] * 2)
    a._keep_unplayed()                         # a rebuild began ...
    a.flush()                                  # ... the user cut in
    assert not a._replay_kept("test") and a._pending == 0


def test_a_call_taking_the_speaker_drops_the_kept_reply(monkeypatch):
    a, _, _, _, players = _make(monkeypatch)
    _say(a, [CHUNK] * 2)
    a._keep_unplayed()
    a.suspend("call")
    assert not a._carry and a.idles == [1]


def test_nothing_is_scheduled_while_a_rebuild_swaps_the_player(monkeypatch):
    """The race: play() (loop thread) and a rebuild (another thread). Before, play() waited at most 4 s for a
    rebuild and then scheduled into whatever player was there - a torn-down one."""
    a, _, _, _, players = _make(monkeypatch)
    lock = a._schedule_lock()
    lock.acquire()                             # a start or rebuild under way
    held, released = [], threading.Event()

    async def go():
        q = asyncio.Queue()
        task = asyncio.ensure_future(a.play(q))
        await q.put(CHUNK)
        await asyncio.sleep(0.2)
        held.append(_on_player(players))
        lock.release()
        released.set()
        for _ in range(100):
            await asyncio.sleep(0.01)
            if _on_player(players):
                break
        task.cancel()
    asyncio.run(go())
    assert released.is_set() and held == [0]   # waited for the rebuild ...
    assert _on_player(players) == 1            # ... then scheduled on the player it left


def test_a_chunk_never_goes_to_the_speaker_a_call_has_taken(monkeypatch):
    """Audit: a call suspends between play()'s check and the scheduling; the chunk must not play after the call."""
    a, _, timers, _, players = _make(monkeypatch)
    a.suspend("call")
    assert not a._schedule(CHUNK)
    a.resume()                                 # the call is over: a rebuild
    assert len(players) == 2 and _on_player(players) == 0


def test_suspend_waits_for_a_schedule_under_way(monkeypatch):
    a, _, _, _, _ = _make(monkeypatch)
    lock = a._schedule_lock()
    lock.acquire()                             # play() is scheduling a chunk
    done = threading.Event()
    worker = threading.Thread(target=lambda: (a.suspend("call"), done.set()), daemon=True)
    worker.start()
    assert not done.wait(0.2)
    lock.release()
    assert done.wait(2.0) and a.suspended


def test_restarts_for_one_reply_are_capped_on_every_path(monkeypatch, caplog):
    """Audit: an engine that keeps stopping must not be started again once a second for a whole reply."""
    a, engines, timers, clock, players = _make(monkeypatch)
    starts = []
    real = a._start
    a._start = lambda: (starts.append(clock.now) if not a._started else None, real())[1]
    with caplog.at_level(logging.WARNING, logger="mint.voice.audio"):
        for _ in range(10):                    # the reply goes on; the engine stops after every start
            a.engine.running = False
            clock.now += audio_vp.RESUME_GAP + 0.1
            _say(a, [CHUNK])                   # (never a buffer finished: none of the starts helped)
        assert len(starts) <= audio_vp.REPLY_RESTARTS
        a.engine.running = False
        _say(a, [CHUNK])                       # the last words, into the stopped engine (not started again)
        assert len(starts) <= audio_vp.REPLY_RESTARTS and a._pending >= 1
        clock.now += audio_vp.FIRST_BUFFER_FOR + 1
        [t for t in timers if t.fn == a._stall_check][-1].fire()     # still stuck: given up, not started again
    assert len(starts) <= audio_vp.REPLY_RESTARTS and a._pending == 0 and not a.playing
    assert "would not play" in caplog.text


def test_the_unduck_timer_does_not_keep_mint_alive(monkeypatch):
    a, _, timers, _, _ = _make(monkeypatch)
    a.restart("test")
    unducks = [t for t in timers if t.fn is audio_vp.audio_devices.unduck]
    assert unducks and all(t.daemon for t in unducks)


def test_the_first_buffer_after_a_start_gets_longer(monkeypatch):
    """A Bluetooth speaker waking up can take a few seconds before the first buffer plays: not 'stuck'."""
    a, _, timers, clock, players = _make(monkeypatch)
    _say(a, [CHUNK])
    clock.now += audio_vp.STALL_FOR + 0.5
    [t for t in timers if t.fn == a._stall_check][-1].fire()
    assert _on_player(players) == 1 and a.engine.running            # left alone
    clock.now += audio_vp.FIRST_BUFFER_FOR
    [t for t in timers if t.fn == a._stall_check][-1].fire()
    assert _on_player(players) == 2                                  # now it is stuck: started again


def _cap_reached(a, clock):
    a._speech_restarts = [clock.now] * audio_vp.REPLY_RESTARTS


def test_a_reply_given_up_in_a_rebuild_reports_idle_once(monkeypatch):
    a, _, _, clock, players = _make(monkeypatch)
    _say(a, [CHUNK] * 2)
    _cap_reached(a, clock)
    a.restart("the audio setup changed")
    assert a.idles == [1] and not a.playing and players[-1].queue == []


def test_a_reply_given_up_in_a_start_in_place_reports_idle_once(monkeypatch):
    a, _, _, clock, players = _make(monkeypatch)
    _say(a, [CHUNK] * 2)
    _cap_reached(a, clock)
    a.engine.running = False
    assert a._resume_engine("the audio setup changed")
    assert a.idles == [1] and not a.playing and players[-1].queue == []


def test_starts_that_led_to_playback_do_not_use_up_the_budget(monkeypatch):
    """A slow but healthy speaker: every reply needs one start, and each one plays. The next still gets one."""
    a, _, _, clock, players = _make(monkeypatch)
    for _ in range(audio_vp.REPLY_RESTARTS + 2):
        _say(a, [CHUNK])
        a.engine.running = False
        a._after_notice("the audio setup changed")       # started again, the chunk replayed ...
        assert a.engine.running and len(players[-1].queue) == 1
        players[-1].render()                              # ... and it played
        clock.now += 1
    assert a._may_restart_for_speech()


def test_a_play_start_that_did_nothing_is_not_counted(monkeypatch):
    a, _, _, clock, players = _make(monkeypatch)
    a._resume_engine = lambda *args, **kw: True          # another thread had already started it
    a.engine.running = False
    _say(a, [CHUNK])
    assert list(a._speech_restarts) == []
