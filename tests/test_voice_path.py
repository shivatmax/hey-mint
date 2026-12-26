# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Faults in the voice path (22 Dec audit): a cut-off reply that played again, job reports that cancelled tool calls
or talked over the user, voice models benched for network faults, held words thrown away, a deaf Mint during a
reconnect, no end-of-speech without a voice lock, Hindi stop words, the outage message during a call.
No sound, no audio device, no model: fake engines and generated buffers only."""
import asyncio
import time
import types
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import numpy as np
import pytest

from mint.agents import runtime
from mint.app import background, control, session, telegram
from mint.core import config, prefs
from mint.voice import devices, dictation, live_models, local_speech


class _Live:
    def __init__(self):
        self.text, self.audio, self.responses, self.closed = [], [], [], 0

    async def send_realtime_input(self, text=None, audio=None, **_):
        if text is not None:
            self.text.append(text)
        if audio is not None:
            self.audio.append(audio.data)

    async def send_tool_response(self, function_responses=None):
        self.responses.append(function_responses)

    async def close(self):
        self.closed += 1


class _Audio:
    full_duplex, playing, status, on_reconfigure, muted = True, False, "fake", None, False

    def __getattr__(self, name):
        return lambda *a, **k: None


def _msg(**kw):
    base = dict(data=None, tool_call=None, server_content=None, usage_metadata=None, go_away=None,
                session_resumption_update=None, tool_call_cancellation=None)
    base.update(kw)
    return NS(**base)


def _content(**kw):
    base = dict(turn_complete=False, interrupted=False, input_transcription=None, output_transcription=None,
                generation_complete=False)
    base.update(kw)
    return NS(**base)


def _chunk(value=1):
    return _msg(data=bytes([value, 0]) * 2400)


class _Clock:
    """session's and the helpers' clock, so a test can let seconds pass without waiting."""

    def __init__(self):
        self.ahead = 0.0
        self.real = time.monotonic

    def __call__(self):
        return self.real() + self.ahead


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(time, "monotonic", c)
    return c


@pytest.fixture
def mint(monkeypatch):
    import mint.voice.engine as engine
    monkeypatch.setattr(engine, "VoiceAudio", lambda *a, **k: _Audio())
    monkeypatch.setattr(telegram, "on_event", lambda *a, **k: None)
    monkeypatch.setattr(session, "_warm_claude", lambda: None)
    monkeypatch.setattr(local_speech, "ready", lambda *a: False)
    monkeypatch.setattr(local_speech, "warm", lambda *a: None)
    m = session.Mint(text_mode=True)
    m.ui = MagicMock()
    m.session = _Live()
    m.printed = []
    m._print = m.printed.append
    m._start_addressee_check = lambda: None
    m._instant_poke = lambda: None
    m.stir = lambda: None
    return m


def _queued(m) -> list:
    out = []
    while not m.audio_in.empty():
        out.append(m.audio_in.get_nowait())
    return out


def _run(m, scenario):
    async def go():
        m.loop = asyncio.get_running_loop()
        await scenario()
        for task in asyncio.all_tasks():
            if task is not asyncio.current_task():
                task.cancel()
    asyncio.run(go())


# --- 1. a reply the user cut off stays cut off -----------------------------------------------------------------

async def _cut_by(m, how, monkeypatch):
    if how == "keys":
        monkeypatch.setattr(dictation, "talk", MagicMock())
        await m.hold_to_talk(True)
    elif how in ("menu", "typed"):
        await m.stop_everything(how)
    elif how == "barge-in":
        m.audio.playing, m.half_duplex = True, False
        for _ in range(3):
            m._barge_in_check(0.3)
        m.audio.playing = False
    else:                                                   # the voice lock hears the user over Mint
        m.audio.playing, m.half_duplex = True, False
        m._gate = NS(last_score=0.9)
        m._gate_event("open")
        m.audio.playing = False


@pytest.mark.parametrize("how", ["keys", "menu", "typed", "barge-in", "voice lock"])
def test_a_cut_reply_is_dropped_until_its_turn_ends(mint, monkeypatch, how):
    m = mint

    async def scenario():
        await m._handle(_chunk())
        assert _queued(m)
        await _cut_by(m, how, monkeypatch)
        _queued(m)
        await m._handle(_chunk(2))
        await m._handle(_msg(server_content=_content(output_transcription=NS(text="and furthermore"))))
        assert _queued(m) == [] and "furthermore" not in m._said
        m._ptt = False
        await m._handle(_msg(server_content=_content(turn_complete=True)))
        await m._handle(_chunk(3))
        assert _queued(m)                                   # the next reply plays
    _run(m, scenario)


@pytest.mark.parametrize("end", ["interrupted", "reconnect", "typed request", "new words", "silent server"])
def test_the_latch_never_swallows_the_next_reply(mint, monkeypatch, clock, end):
    m = mint

    async def scenario():
        await m._handle(_chunk())
        await m.stop_everything("menu")
        await m._handle(_chunk(2))
        _queued(m)
        if end == "interrupted":
            await m._handle(_msg(server_content=_content(interrupted=True)))
        elif end == "reconnect":
            m._connected(_Live())
        elif end == "typed request":
            clock.ahead += 1.5
            await m.inject_text("open the calendar please")
        elif end == "new words":
            clock.ahead += 1.5
            await m._on_heard("open the calendar")
            m._verdict = "act"                              # (the who-was-that-for check, stubbed here)
        else:                                               # neither interrupted nor turn_complete ever comes
            clock.ahead += 3.0
        await m._handle(_chunk(3))
        assert _queued(m) == [_chunk(3).data]
    _run(m, scenario)


def test_stopped_by_you_still_plays_after_a_stop_during_a_tool_call(mint):
    m = mint

    async def scenario():
        await m._handle(_chunk())
        m._batch = [("c1", "web_answer")]
        m._turn_open = True
        await m._handle(_msg(tool_call=None, data=None))
        m._reply_cut().generating = False                   # a tool call: the server waits for its answer
        await m.stop_everything("menu")
        _queued(m)
        await m._handle(_chunk(4))
        assert _queued(m)
    _run(m, scenario)


def test_stop_before_the_reply_started_drops_it(mint):
    m = mint

    async def scenario():
        m._asked_at = time.monotonic()                      # asked, nothing back yet
        await m.stop_everything("menu")
        await m._handle(_chunk())
        assert _queued(m) == []
    _run(m, scenario)


# --- 2. job reports wait ----------------------------------------------------------------------------------------

def _hub(m, monkeypatch):
    hub = runtime.Hub()
    hub.mint = m
    monkeypatch.setattr(background, "QUIET_WAIT", 0.3)
    return hub


def test_a_report_waits_for_the_pending_tool_call_and_keeps_its_order(mint, monkeypatch):
    m = mint
    hub = _hub(m, monkeypatch)

    async def scenario():
        m._batch = [("id1", "web_answer")]
        await hub.tell_mint("job one done")
        await hub.tell_mint("job two done")
        assert m.session.text == []                         # sending now would cancel the call
        m._batch = []
        await asyncio.sleep(1.0)
        assert m.session.text == ["job one done", "job two done"]
    _run(m, scenario)


def test_a_report_waits_while_the_user_is_speaking(mint, monkeypatch):
    m = mint
    hub = _hub(m, monkeypatch)

    async def scenario():
        m.asleep = False
        m._user_voice_at = time.monotonic()                 # speech heard just now, no transcript yet
        assert not background.quiet(m)
        await hub.tell_mint("job done")
        assert m.session.text == []
        m._user_voice_at = time.monotonic() - 5
        await asyncio.sleep(1.0)
        assert m.session.text == ["job done"]
    _run(m, scenario)


def test_a_timer_note_waits_for_the_tool_call_too(mint, monkeypatch):
    m = mint
    hub = _hub(m, monkeypatch)
    monkeypatch.setattr(runtime, "hub", hub)

    async def scenario():
        m._batch = [("id1", "web_answer")]
        await m.inject_text("(System: the timer is up.)")
        assert m.session.text == []
        m._batch = []
        await asyncio.sleep(1.0)
        assert m.session.text == ["(System: the timer is up.)"]
    _run(m, scenario)


# --- 3. the voice model is not switched away from lightly -------------------------------------------------------

@pytest.fixture
def models(tmp_path, monkeypatch):
    from mint.core import gemini_keys
    for env in gemini_keys.ENVS:
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setattr(gemini_keys, "_bench", {})
    monkeypatch.setattr(live_models, "POOL", ("models/a-live", "models/b-live"))
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    live_models.reset_for_tests(tmp_path / "voice-models.json")
    monkeypatch.setattr(config, "MODEL", "models/a-live")
    yield
    live_models.reset_for_tests(tmp_path / "voice-models.json")


@pytest.mark.parametrize("fault", [
    "[Errno 8] nodename nor servname provided, or not known", "timed out during opening handshake",
    "received 1006 (abnormal closure)", "[Errno 51] Network is unreachable"])
def test_a_network_fault_is_not_the_models_fault(mint, models, monkeypatch, fault):
    async def no_wait(*a):
        pass
    mint._count_down = no_wait
    mint._tell_outage = lambda why: None

    async def scenario():
        for attempt in (1, 2, 3, 4):
            await mint._backoff(OSError(fault), attempt)
    _run(mint, scenario)
    assert live_models.benched("models/a-live") == 0 and config.MODEL == "models/a-live"


def test_no_bench_is_longer_than_an_hour_but_a_refused_model_stays_out(models):
    now = time.time()
    for i in range(8):
        assert live_models.strike("models/a-live", "silent", now=now + i * 7200) <= 3600
    live_models.retire("models/b-live", "1007 invalid argument")
    assert live_models.benched("models/b-live") > 86400


def _stall(m, monkeypatch, after=0.3):
    moved = []
    m._move_model = lambda why, **kw: moved.append(why)
    monkeypatch.setattr(session, "STALL_AFTER", after, raising=False)
    monkeypatch.setattr(session, "SLOW_STALL", after)
    return moved


def test_the_stall_limit_allows_a_slow_answer():
    assert session.STALL_AFTER >= 6


def test_a_model_that_really_goes_silent_is_still_left(mint, monkeypatch):
    moved = _stall(mint, monkeypatch)

    async def scenario():
        mint._asked_at = time.monotonic()
        await mint._stall_watch(mint._asked_at)
    _run(mint, scenario)
    assert moved


@pytest.mark.parametrize("why", ["a tool", "still talking", "a new connection", "keys held"])
def test_a_wait_that_is_explained_is_no_stall(mint, monkeypatch, why):
    m = mint
    moved = _stall(m, monkeypatch)

    async def scenario():
        m._asked_at = asked = time.monotonic()
        watch = asyncio.create_task(m._stall_watch(asked))
        await asyncio.sleep(0.15)
        if why == "a tool":
            m._tool_task = asyncio.create_task(asyncio.sleep(5))
        elif why == "still talking":
            m._last_chunk_at = time.monotonic()
            await asyncio.sleep(0.2)
            assert moved == []                              # the clock starts at their last words
            m._asked_at = 0.0                               # ... and then the answer came
        elif why == "a new connection":
            m.session = _Live()
        else:
            m._ptt = True
        await watch
    _run(m, scenario)
    assert moved == []


# --- 4. held words are not thrown away --------------------------------------------------------------------------

def _speech(seconds=1.5, level=6000):
    t = np.arange(int(16000 * seconds))
    burst = (np.sin(t / 5) * level).astype(np.int16)
    burst[(t // 3200) % 2 == 1] = 0                         # syllables and the quiet between them
    return burst.tobytes()


class _Talk:
    used_plain, on_level = False, None

    def __init__(self, pcm):
        self.pcm = pcm

    def begin(self):
        pass

    def end(self):
        return self.pcm

    def describe(self, pcm):
        return "test"


def _hold(m, monkeypatch, pcm):
    monkeypatch.setattr(dictation, "talk", _Talk(pcm))

    async def go():
        await m.hold_to_talk(True)
        await m.hold_to_talk(False)
    return go()


def _sent_speech(live) -> int:
    return sum(len(a) for a in live.audio if any(a))


def test_words_held_with_no_connection_are_sent_on_the_next_one(mint, monkeypatch, clock):
    m = mint
    real_sleep = asyncio.sleep

    async def fast(seconds, *a):
        if seconds >= session.HELD_FOR:                     # the expiry timer: not this test's business
            await real_sleep(60)
        clock.ahead += seconds
        await real_sleep(0)

    async def scenario():
        m.session = None
        monkeypatch.setattr(asyncio, "sleep", fast)
        monkeypatch.setattr(local_speech, "ready", lambda *a: True)
        monkeypatch.setattr(local_speech, "transcribe", lambda pcm, *a, **k: {"text": "open the calendar"})
        await _hold(m, monkeypatch, _speech())
        for _ in range(20):
            await real_sleep(0.01)
        assert any("open the calendar" in line for line in m.printed)        # what was heard is shown
        assert m._link_needed()
        live = _Live()
        m._connected(live)
        await m._send_held_clip()
        assert _sent_speech(live) > 0
        await m._handle(_msg(data=b"\1\0" * 10))                             # answered: not sent again
        again = _Live()
        m._connected(again)
        await m._send_held_clip()
        assert again.audio == []
    _run(m, scenario)


def test_words_sent_into_a_connection_that_dropped_are_sent_once_more(mint, monkeypatch):
    m = mint

    async def scenario():
        await _hold(m, monkeypatch, _speech())
        assert _sent_speech(m.session) > 0
        second, third = _Live(), _Live()
        m._connected(second)
        await m._send_held_clip()
        m._connected(third)
        await m._send_held_clip()
        assert _sent_speech(second) > 0 and third.audio == []
    _run(m, scenario)


def test_old_words_are_not_acted_on_and_mint_says_so(mint, monkeypatch, clock):
    m = mint

    async def scenario():
        await _hold(m, monkeypatch, _speech())
        clock.ahead += 40
        live = _Live()
        m._connected(live)
        m._held_clip["sends"] = 0                                            # it never reached a connection
        await m._send_held_clip()
        assert live.audio == [] and any("say it again" in line.lower() for line in m.printed)
    _run(m, scenario)


def test_a_loud_hold_is_not_called_nothing_heard(mint, monkeypatch):
    """12 Dec 17:59: 7.7 s held, rms 0.06, "nothing heard" - no quiet in it, so the check saw only a floor."""
    m = mint
    noise = (np.random.default_rng(1).normal(0, 0.06, 16000 * 4) * 32767).clip(-32767, 32767).astype(np.int16).tobytes()
    assert not dictation._spoken(noise)

    async def scenario():
        await _hold(m, monkeypatch, noise)
        assert _sent_speech(m.session) > 0
    _run(m, scenario)


# --- 5. not deaf while reconnecting -----------------------------------------------------------------------------

def _tone(value, frames=1600):
    return (np.full(frames, value, dtype=np.int16)).tobytes()


def test_speech_during_a_reconnect_is_kept_briefly_and_sent_in_order(mint, clock):
    m = mint

    async def scenario():
        m.session, m.asleep, m.hands_free = None, False, True
        await m._route_audio(_tone(2000), False)                             # said too long ago
        clock.ahead += 11
        for value in (3000, 3001, 3002):
            await m._route_audio(_tone(value), False)
        assert m.out_queue.empty()
        m._connected(_Live())
        sent = b""
        while not m.out_queue.empty():
            sent += m.out_queue.get_nowait()
        assert sent == _tone(3000) + _tone(3001) + _tone(3002)
    _run(m, scenario)


def test_the_buffer_is_short_and_silence_is_not_sent(mint):
    m = mint

    async def scenario():
        m.session, m.asleep = None, False
        for _ in range(200):
            await m._route_audio(_tone(3000), False)                         # 20 s of it
        assert m._backlog().size() <= 8 * 32000
        m._connected(_Live())
        while not m.out_queue.empty():
            m.out_queue.get_nowait()
        m.session = None
        for _ in range(10):
            await m._route_audio(_tone(0), False)
        m._connected(_Live())
        assert m.out_queue.empty()
    _run(m, scenario)


def test_the_microphone_is_listened_to_once_across_reconnects(mint, monkeypatch):
    m = mint
    for module, name in (("mint.tools.automations", "start"), ("mint.knowledge.timeline", "start"),
                         ("mint.knowledge.screen_memory", "start"), ("mint.tools.trackers", "start_service"),
                         ("mint.app.telegram", "start"), ("mint.core.usage", "install"),
                         ("mint.app.updater", "start"), ("mint.tools.music", "start_service"),
                         ("mint.tools.clipboard", "start_watching"), ("mint.knowledge.teach", "on_change"),
                         ("mint.knowledge.memory", "tidy_later"), ("mint.knowledge.learner", "curate_later"),
                         ("mint.knowledge.history_index", "ingest_later")):
        monkeypatch.setattr(f"{module}.{name}", lambda *a, **k: None)
    monkeypatch.setattr(runtime.hub, "attach", lambda m: None)
    monkeypatch.delattr("mint.tools.meetings.resume_pending")
    monkeypatch.setenv(config.API_KEY_ENV, "test-key")
    monkeypatch.setattr(session, "_live_config", lambda: NS(session_resumption=None))
    monkeypatch.setattr(live_models, "tune", lambda *a: None)
    monkeypatch.setattr(live_models, "choose", lambda current="", now=None: current)
    lives, listens = [], []
    second = []

    class _Connect:
        def __init__(self, **_):
            self.live = _Live()
            self.live.receive = self.receive

        async def receive(self):
            await asyncio.sleep(60)
            yield None

        async def __aenter__(self):
            lives.append(self.live)
            if len(lives) == 2:
                second.append(True)
            return self.live

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(session, "_client", lambda: NS(aio=NS(live=NS(connect=_Connect))))

    async def listen(handler):
        listens.append(handler)
        while not lives:
            await asyncio.sleep(0.01)
        m.asleep = False
        # The connection drops: these words are said while Mint is reconnecting.
        m.session = None
        for value in (3000, 3001):
            await handler(_tone(value))
        lives[0].drop.set()
        await asyncio.sleep(60)

    async def backoff(error, attempt):
        m.session = None

    async def idle(*a, **k):
        await asyncio.sleep(60)

    async def receive():
        live = m.session
        if live is lives[0]:
            live.drop = asyncio.Event()
            await live.drop.wait()
            raise ConnectionError("dropped")
        await asyncio.sleep(60)

    m.audio.listen = listen
    m._backoff = backoff
    m._receive = receive
    m.text_mode, m.hands_free = False, False
    for name in ("_share_forever", "_date_watch", "_unload_watch", "_prefer_watch", "_read_terminal", "_play"):
        setattr(m, name, idle)

    async def drop_ready():
        while not lives or not hasattr(lives[0], "drop"):
            await asyncio.sleep(0.01)

    original = listen

    async def listen_after(handler):
        await drop_ready()
        await original(handler)
    m.audio.listen = listen_after

    async def go():
        task = asyncio.create_task(m.run())
        for _ in range(400):
            await asyncio.sleep(0.01)
            if second and len(lives[1].audio) and b"".join(lives[1].audio).endswith(_tone(3001)):
                break
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    asyncio.run(go())
    assert len(listens) == 1
    assert b"".join(lives[1].audio) == _tone(3000) + _tone(3001)


# --- 6. without a voice lock, Mint still knows the user finished ------------------------------------------------

def _frames(*parts):
    """parts: (seconds, amplitude) - tone bursts and silence in 100 ms frames."""
    rng = np.random.default_rng(0)
    for seconds, amplitude in parts:
        for _ in range(round(seconds * 10)):
            yield (rng.normal(0, amplitude, 1600) * 32767).clip(-32767, 32767).astype(np.int16).tobytes()


def _feed(m, parts, words="what time is it"):
    ends = []
    m._voice_sent = lambda now: ends.append(now)

    async def scenario():
        m.asleep = False
        m._gate = None
        for i, frame in enumerate(_frames(*parts)):
            if i == 6 and words:                             # the transcript arrives while they talk
                await m._on_heard(words)
            await m._route_audio(frame, False)
    _run(m, scenario)
    return ends


def test_one_end_of_speech_per_utterance(mint):
    assert len(_feed(mint, [(0.5, 0.001), (1.0, 0.1), (0.3, 0.001), (0.6, 0.1), (2.0, 0.001)])) == 1


def test_steady_noise_and_unheard_sound_are_not_speech_ending(mint):
    assert _feed(mint, [(10.0, 0.03)]) == []
    mint._heard, mint._turn_open = "", False               # a new turn
    assert _feed(mint, [(0.5, 0.001), (1.0, 0.1), (5.0, 0.001)], words="") == []


# --- 7. Hindi stop words ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("said,stops", [
    ("ruko", True), ("Ruko!", True), ("Mint, ruko", True), ("ruk jao", True), ("bas karo", True),
    ("rehne do", True), ("रुको", True), ("रुक जाओ", True), ("बस करो।", True), ("रहने दो", True),
    ("ruko zara ye file kholo", False), ("isko ruko mat", False), ("mat ruko", False), ("gaadi ruk jao wali", False),
    ("band karo", False), ("bas karo na yaar", False), ("usko rehne do yahan", False), ("रुको मत", False),
])
def test_hindi_stop_words_count_only_alone(said, stops):
    assert control.is_stop(said) is stops
    assert control.is_stop(said, prefs.DEFAULTS["stop_words"]) is stops


@pytest.mark.parametrize("said,stops", [
    ("Cancel that timer", False), ("cancel the timer", False), ("Cancel my 3pm meeting", False), ("cancel lunch with Alex", False),
    ("please cancel tomorrow's standup", False), ("cancel my", False), ("cancel all my alarms", False), ("cancel all", True), ("cancel all jobs", True), ("cancel my alarms", False),
    ("cancel", True), ("Cancel!", True), ("cancel that", True), ("cancel this", True), ("cancel it", True),
    ("cancel everything", True), ("cancel the job", True), ("cancel the email", True), ("cancel the order", True),
    ("Cancel that, I have a meeting.", True), ("cancel the job, I'm in a meeting", True), ("cancel, I have a meeting", True),
    ("cancel the current task, lunch is here", True), ("cancel all the jobs for the meeting", True), ("cancel that I have a meeting", True),
    ("cancel my meeting, I'm ill", False), ("cancel the 3.30pm meeting", False), ("okay cancel my standup", False),
    ("cancel that email about lunch", True), ("cancel the email about the meeting", True), ("cancel sending the meeting invite", True),
    ("cancel that meeting invite", True), ("cancel stop the meeting invite", True), ("cancel don't send the meeting invite", True),
    ("cancel my 3 p.m. meeting", False), ("cancel the 10 a.m. standup", False), ("cancel my next team meeting", False),
    ("cancel my 3 p.m. meeting no, stop", True), ("cancel my meeting with Alex tomorrow morning stop", True),
    ("can you cancel my meeting. No, wait, stop!", True), ("cancel my meeting with Alex tomorrow, and don't stop the music", False),
    ("cancel my meeting with Alex tomorrow morning at ten", False),
    ("cancel the lunch order", True), ("cancel the dinner reservation", True), ("cancel the appointment booking", True),
    ("cancel that subscription payment", True), ("cancel the meeting reply", True), ("cancel the reminder you're making", True),
    ("cancel the lunch meeting tomorrow", False), ("cancel the reminder to call Alex", False), ("cancel my timers", False),
    ("Can you cancel my reminder to stop smoking", False), ("Could you cancel my meeting at the bus stop", False),
    ("Can you cancel my 3pm meeting so we have enough time", False),
    ("Can you cancel my gym membership before they stop offering refunds", False),
    ("can you cancel the meeting with the hold on list", False), ("cancel my meeting with Alex tomorrow. Stop talking", True),
    ("cancel my meeting with Alex tomorrow no stop talking", True),
    ("No, no, stop!", True), ("wait, no, stop", True), ("Oh no, stop!", True), ("no no don't stop", False),
    ("No, stop!", True), ("no stop", True), ("no, don't stop", False),
    ("cancel that, open Slack", True), ("cancel, and start a meeting", True), ("Mint, cancel", True), ("don't cancel", False)])
def test_cancelling_a_meeting_or_a_timer_is_a_request_not_a_stop(said, stops):
    assert control.is_stop(said) is stops
    assert control.is_stop(said, prefs.DEFAULTS["stop_words"]) is stops


def test_own_stop_words_are_kept():
    assert control.is_stop("freeze", ["freeze"]) and not control.is_stop("ruko", ["freeze"])


# --- 8. the outage message is silent during a call --------------------------------------------------------------

@pytest.mark.parametrize("users,said", [([{"name": "Zoom"}], False), ([], True)])
def test_the_outage_message_does_not_talk_over_a_call(mint, monkeypatch, users, said):
    import subprocess
    spoken = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **k: spoken.append(cmd))
    monkeypatch.setattr(devices, "mic_users", lambda **k: users)
    mint.voice_on, mint.text_mode, mint.meet = True, False, None
    mint._spoke_at, mint._outage_said = time.monotonic(), 0.0
    mint._tell_outage("No connection to the voice service - check the internet")
    assert bool(spoken) is said


def test_an_empty_second_hold_does_not_lose_the_waiting_words(mint, monkeypatch):
    m = mint

    async def scenario():
        m._held_clip = clip = {"pcm": _speech(), "at": time.monotonic(), "sends": 0, "words": ""}
        await _hold(m, monkeypatch, bytes(32000))                            # keys pressed, nothing said
        await asyncio.sleep(0.7)
        assert clip["sends"] == 1 and _sent_speech(m.session) > 0
    _run(m, scenario)


def test_what_follows_an_unsure_wake_is_kept_while_reconnecting(mint):
    m = mint

    async def scenario():
        m.session, m.asleep, m._pending_wake, m._wake_cut = None, True, time.monotonic(), 0
        m._gate = NS(feed=lambda pcm, level: (pcm, "open"), last_score=0.9, force_open=lambda: None)

        async def wake_up(reason):
            m.asleep = False
        m.wake_up = wake_up
        await m._pending_wake_audio(_tone(3000))
        assert m._backlog().size() == len(_tone(3000))
    _run(m, scenario)


def test_the_talk_keys_in_silence_leave_the_drawing_queue_alone(mint, monkeypatch):
    m, stopped = mint, []
    m._stop_drawing = lambda: stopped.append(True)

    async def scenario():
        monkeypatch.setattr(dictation, "talk", MagicMock())
        await m.hold_to_talk(True)
        assert stopped == []
    _run(m, scenario)


def test_speech_judged_not_for_mint_is_no_stall(mint, monkeypatch):
    moved = _stall(mint, monkeypatch)

    async def scenario():
        mint._asked_at = time.monotonic()
        mint._verdict = "ignore"
        await mint._stall_watch(mint._asked_at)
    _run(mint, scenario)
    assert moved == []


def test_a_request_typed_before_the_hold_does_not_drop_the_held_words(mint):
    m = mint

    async def scenario():
        m._held_clip = clip = {"pcm": _speech(), "at": time.monotonic(), "sends": 0, "words": ""}
        await m.inject_text("queued while offline, sent on connect", older=True)
        assert m._held_clip is clip
        m.session = None
        await m.inject_text("typed after the hold, still offline")
        assert m._held_clip is None
    _run(m, scenario)
