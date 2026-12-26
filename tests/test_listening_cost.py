# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""4 Dec (battery): with the voice lock on, voice processing ran all day while Mint only waited for "Hey Mint" -
~25% of a core for its DSP (measured: plain mic 0.8%, voice processing 25%, voice processing bypassed 4.3%), most of
it for a quiet room. Now the DSP is bypassed (a property on the running unit, no rebuild) once the room has been quiet
for a while, and comes back at the first buffer with sound, when Mint speaks, or when Mint is more than idle.

Plus CPU budgets for the per-buffer work of listening, so it can't creep back: the tap's conversion, the wake word's
features on sound, and nothing at all for silence."""
import asyncio
import threading
import time
import types

import numpy as np
import pytest
from cost import cpu_seconds

try:
    from mint.voice import engine as audio_vp
    from mint.voice import wake
except ImportError:
    from mint import audio_vp, wake
try:
    from mint.app import session
except ImportError:
    from mint import session


class Mic:
    def __init__(self):
        self.calls = []

    def setVoiceProcessingBypassed_(self, on):
        self.calls.append(on)


def _audio(**kw):
    a = audio_vp.VoiceAudio.__new__(audio_vp.VoiceAudio)
    a._build_lock, a._lock = threading.RLock(), threading.Lock()
    a.resting = a.suspended = a._closed = a._deferred = False
    a.playing = a.conversation = a._switching = a._restarting = False
    a._pending, a._started, a.echo_cancelled = 0, True, True
    a.idle_ok, a.bypassed, a.unbypassed_at, a.bypass_count, a._bypass_changed = True, False, 0.0, 0, 0.0
    a._quiet_since = a._floor_raw = a._floor_proc = None
    a.mic = Mic()
    for key, value in kw.items():
        setattr(a, key, value)
    return a


def _feed(a, level, seconds, start):
    """100 ms buffers of one level, from `start` (audio time); returns the time after."""
    t = start
    for _ in range(int(round(seconds * 10))):
        t += 0.1
        a._quiet_bypass(level, t)
    return t


def test_a_quiet_room_bypasses_the_dsp_and_any_sound_brings_it_back_at_once():
    a = _audio()
    t = _feed(a, 2.4e-4, audio_vp.QUIET_FOR - 0.5, 1000.0)
    assert not a.bypassed and a.mic.calls == []                # not yet: quiet for less than QUIET_FOR
    t = _feed(a, 2.4e-4, 1.0, t)
    assert a.bypassed and a.mic.calls == [True] and a.bypass_count == 1
    t = _feed(a, 0.7e-4, 2.0, t)                              # bypassed, the raw capsule is quieter: stays so
    assert a.bypassed and a.mic.calls == [True]
    a._quiet_bypass(1e-2, t + 0.1)                             # the first buffer of "Hey Mint"
    assert not a.bypassed and a.mic.calls == [True, False] and a.unbypassed_at == pytest.approx(t + 0.1)


def test_the_buffers_right_after_a_switch_are_not_judged():
    a = _audio()
    _feed(a, 2.4e-4, audio_vp.QUIET_FOR + 0.5, 0.0)
    switched = a._bypass_changed
    assert a.bypassed and switched > 0
    a._quiet_bypass(1e-2, switched + 0.1)                      # in between the two modes: not judged
    assert a.bypassed
    a._quiet_bypass(1e-2, switched + audio_vp.BYPASS_SETTLE + 0.05)
    assert not a.bypassed


def test_speech_in_the_first_bypassed_buffer_is_sound_not_the_floor():
    a = _audio()
    t = 0.0
    while not a.bypassed:                                      # up to the buffer that bypasses
        t = _feed(a, 2.4e-4, 0.1, t)
    assert a._floor_raw is None
    a._quiet_bypass(8e-3, a._bypass_changed + audio_vp.BYPASS_SETTLE + 0.05)
    assert not a.bypassed


def test_a_room_loud_from_the_start_is_never_taken_for_quiet():
    a = _audio()
    _feed(a, 2.5e-3, 20.0, 0.0)                               # a video from the first buffer, under QUIET_MAX
    assert not a.bypassed


def test_steady_fan_noise_counts_as_quiet_but_speech_over_it_does_not():
    a = _audio()
    t = _feed(a, 1e-3, 5.0, 0.0)                              # a steady fan, processed: learnt first
    assert not a.bypassed
    t = _feed(a, 1e-3, 15.0, t)
    assert a.bypassed
    t = _feed(a, 4e-4, 3.0, t)                                 # the same fan, raw
    assert a.bypassed
    a._quiet_bypass(5e-3, t + 0.1)                             # someone talks
    assert not a.bypassed


def test_a_noisy_room_keeps_the_dsp():
    a = _audio()
    _feed(a, 5e-3, 10.0, 0.0)                                  # a video playing: never "quiet"
    assert not a.bypassed and a.mic.calls == []


def test_sound_inside_the_quiet_run_starts_it_over():
    a = _audio()
    t = _feed(a, 2.4e-4, audio_vp.QUIET_FOR - 1.0, 0.0)
    t = _feed(a, 1e-2, 0.2, t)
    t = _feed(a, 2.4e-4, audio_vp.QUIET_FOR - 1.0, t)
    assert not a.bypassed


@pytest.mark.parametrize("change", [
    {"idle_ok": False},          # awake, a pending wake, the mic test, dictation, training...
    {"playing": True},           # Mint speaks: the echo canceller must hear it
    {"_pending": 2},
    {"conversation": True},
    {"_switching": True},
    {"_restarting": True},
    {"echo_cancelled": False},   # the plain mic: nothing to bypass
])
def test_only_while_waiting_for_the_wake_word(change):
    a = _audio(**change)
    _feed(a, 2.4e-4, audio_vp.QUIET_FOR + 2.0, 0.0)
    assert not a.bypassed and a.mic.calls == []


def test_mint_waking_or_speaking_brings_the_dsp_back_even_in_silence():
    a = _audio()
    t = _feed(a, 2.4e-4, audio_vp.QUIET_FOR + 0.5, 0.0)
    assert a.bypassed
    a.idle_ok = False
    a._quiet_bypass(0.7e-4, t + 0.1)                           # still silence, but Mint is listening now
    assert not a.bypassed
    b = _audio()
    _feed(b, 2.4e-4, audio_vp.QUIET_FOR + 0.5, 0.0)
    b.process_now("a hotkey woke Mint")                        # at once, not at the next buffer
    assert not b.bypassed and not b.idle_ok and b.mic.calls == [True, False]


def test_a_rebuild_under_way_wins_and_nothing_waits_for_it():
    a = _audio()
    _feed(a, 2.4e-4, audio_vp.QUIET_FOR + 0.5, 0.0)
    held, release = threading.Event(), threading.Event()

    def rebuild():
        with a._build_lock:
            held.set()
            release.wait(2)
    thread = threading.Thread(target=rebuild)
    thread.start()
    held.wait(2)
    started = time.monotonic()
    assert a._set_bypass(False) is False                       # the audio thread never blocks on a rebuild
    assert time.monotonic() - started < 0.05
    release.set()
    thread.join()


def test_a_failing_unit_is_left_as_it_was():
    a = _audio()

    class Broken(Mic):
        def setVoiceProcessingBypassed_(self, on):
            raise RuntimeError("unit gone")
    a.mic = Broken()
    _feed(a, 2.4e-4, audio_vp.QUIET_FOR + 1.0, 0.0)
    assert not a.bypassed


def test_a_unit_that_refuses_the_bypass_is_asked_again_only_after_a_while():
    a = _audio()
    calls = []

    class Refusing(Mic):
        def setVoiceProcessingBypassed_(self, on):
            calls.append(on)
            raise RuntimeError("not supported")
    a.mic = Refusing()
    _feed(a, 2.4e-4, 13.0, time.monotonic())
    assert calls == [True] and not a.bypassed                  # not ten times a second


def test_a_unit_that_will_not_come_back_from_bypass_is_rebuilt():
    a = _audio()
    _feed(a, 2.4e-4, audio_vp.QUIET_FOR + 0.5, 0.0)
    assert a.bypassed
    restarts = []
    a._schedule_restart = restarts.append

    class Stuck(Mic):
        def setVoiceProcessingBypassed_(self, on):
            raise RuntimeError("unit gone")
    a.mic = Stuck()
    a.process_now("awake")
    for _ in range(50):
        if restarts:
            break
        time.sleep(0.01)
    assert restarts == ["voice processing stuck bypassed"]


# --- the session tells the engine when it only waits for the wake word -----------------------------------------------

class _Wake:
    def __init__(self, fire=False):
        self.fire = fire
        self.last_peak = 0.0

    def heard(self, pcm):
        return self.fire


def _mint(asleep=True):
    m = session.Mint.__new__(session.Mint)
    m.audio = _audio(idle_ok=False)
    m.meet, m.enroller, m._gate = None, None, None
    m._mic_testing = m._ear_feeding = m.paused = m._pending_wake = False
    m.asleep = asleep
    m._call_mic_check = lambda pcm: None
    m._near_miss = lambda fired: None
    m._preroll = wake.PreRoll()
    m._wake = _Wake()
    return m


def test_asleep_frames_let_the_engine_rest_and_a_wake_brings_it_back():
    m = _mint()
    pcm = np.zeros(1600, np.int16).tobytes()
    asyncio.run(m._on_audio(pcm))
    assert m.audio.idle_ok

    m.audio.bypassed = True
    m._wake = _Wake(fire=True)
    m._wake_is_user = lambda: True

    async def wake_up(reason):
        m.asleep = False
    m.wake_up = wake_up
    asyncio.run(m._on_audio(pcm))                              # "Hey Mint": the same frame brings the DSP back
    assert not m.audio.idle_ok and not m.audio.bypassed


def test_a_frame_that_fails_still_hands_the_engine_back(monkeypatch):
    m = _mint()
    m.audio.idle_ok, m.audio.bypassed = True, True
    m.audio.mic.calls.clear()

    async def boom(self, pcm, from_ear):
        raise RuntimeError("routing failed")
    monkeypatch.setattr(session.Mint, "_route_audio", boom)
    with pytest.raises(RuntimeError):
        asyncio.run(m._on_audio(b"\x00\x00"))
    assert not m.audio.idle_ok and not m.audio.bypassed


def test_the_plain_audio_class_is_left_alone(monkeypatch):
    m = _mint()
    m.audio = types.SimpleNamespace()                         # audio.Audio (no voice processing at all)
    asyncio.run(m._on_audio(np.zeros(1600, np.int16).tobytes()))
    assert m.audio.idle_ok is True
    m.asleep = False

    async def route(self, pcm, from_ear):
        pass
    monkeypatch.setattr(session.Mint, "_route_audio", route)
    asyncio.run(m._on_audio(b"\x00\x00"))
    assert m.audio.idle_ok is False


# --- CPU budgets (generous: ~20x what an M-series Mac takes, so a slow CI runner passes and a regression doesn't) ----

def _per_call(fn, n):
    fn()

    def calls():
        for _ in range(n):
            fn()
    return cpu_seconds(calls) / n


@pytest.mark.parametrize("rate", [48000, 44100, 24000, 16000])
def test_the_taps_conversion_is_cheap_at_every_rate(rate):
    """Per 100 ms buffer: level + resample to 16 kHz + int16 (measured 16-35 us; budget 1 ms = 1% of a core)."""
    samples = (np.random.default_rng(0).standard_normal(rate // 10) * 0.01).astype(np.float32)

    def tap():
        float(np.sqrt(np.dot(samples, samples) / samples.size))
        out = audio_vp._resample(samples, rate, 16000)
        (np.clip(out, -1, 1) * 32767).astype(np.int16).tobytes()
    assert _per_call(tap, 300) < 1e-3


def test_the_bypass_decision_is_cheap():
    a = _audio()
    t = [0.0]

    def step():
        t[0] += 0.1
        a._quiet_bypass(2.4e-4, t[0])
    assert _per_call(step, 2000) < 1e-4                        # 100 us per buffer at most


def _wake_or_skip():
    try:
        return wake.MintWake()
    except Exception as error:                                 # the openWakeWord model files are not installed
        pytest.skip(f"wake word models unavailable: {error}")


def test_silence_costs_the_wake_word_nothing():
    w = _wake_or_skip()
    calls = []
    silence = np.zeros(1600, np.int16).tobytes()
    w._features = _Counting(w._features, calls)
    for _ in range(30):                                        # 3 s: past SKIP_AFTER frames
        w.heard(silence)
    calls.clear()
    per_buffer = _per_call(lambda: w.heard(silence), 300)
    assert calls == []                                         # no feature model runs on more silence
    assert per_buffer < 2e-4                                   # measured ~5 us; budget 0.2 ms per 100 ms


class _Counting:
    def __init__(self, real, calls):
        self._real, self._calls = real, calls

    def __call__(self, frame):
        self._calls.append(1)
        return self._real(frame)

    def get_features(self, n=16):
        return self._real.get_features(n)

    def reset(self):
        self._real.reset()


def test_sound_costs_the_wake_word_little():
    w = _wake_or_skip()
    noise = (np.random.default_rng(1).standard_normal(1600) * 800).astype(np.int16).tobytes()
    for _ in range(20):
        w.heard(noise)
    per_buffer = _per_call(lambda: w.heard(noise), 50)
    assert per_buffer < 0.02                                   # measured ~1.5 ms per 100 ms; budget 20 ms (20%)


# --- notch mode unloads too (with an Ear that stands in for the notch) -----------------------------------------------

def _unload_run(monkeypatch, notch_mode, ear_notch, camera_notch=True, gate="", installs=None):
    try:
        from mint.app import ear
        from mint.core import prefs
    except ImportError:
        from mint import ear, prefs
    monkeypatch.setattr(ear, "_camera_notch", lambda: camera_notch)
    monkeypatch.setenv("MINT_EAR_SOCKET", "/tmp/nowhere.sock")
    if ear_notch:
        monkeypatch.setenv("MINT_EAR_NOTCH", "1")
    else:
        monkeypatch.delenv("MINT_EAR_NOTCH", raising=False)
    values = {"notch_mode": notch_mode, "unload_after_minutes": 10}
    monkeypatch.setattr(prefs, "get", lambda key, default=None: values.get(key, default))
    from mint.app import updater
    monkeypatch.setattr(updater, "unload_gate", lambda: gate)
    monkeypatch.setattr(updater, "install_now", lambda *a: (installs if installs is not None else []).append(a))
    m = session.Mint.__new__(session.Mint)
    m.text_mode, m._ever_awake = False, True
    m._last_active = m._last_voice = time.monotonic() - 3600
    m._can_unload = lambda: True
    m._print = lambda text: None
    unloaded = []
    m._unload = lambda: unloaded.append(True)
    real_sleep, looks = asyncio.sleep, []

    async def fast(seconds):
        looks.append(seconds)
        if len(looks) > 3:
            raise asyncio.CancelledError
        await real_sleep(0)
    monkeypatch.setattr(session.asyncio, "sleep", fast)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(m._unload_watch())
    return bool(unloaded), ear


def test_notch_mode_unloads_when_the_ear_can_stand_in_for_the_notch(monkeypatch):
    unloaded, ear = _unload_run(monkeypatch, notch_mode=True, ear_notch=True)
    assert unloaded and ear.stands_in_for_notch()


def test_an_older_ear_keeps_a_notch_mint_loaded(monkeypatch):
    unloaded, ear = _unload_run(monkeypatch, notch_mode=True, ear_notch=False)
    assert not unloaded and not ear.stands_in_for_notch()     # its only stand-in is the orb


def test_notch_mode_without_a_camera_notch_stays_loaded(monkeypatch):
    unloaded, _ = _unload_run(monkeypatch, notch_mode=True, ear_notch=True, camera_notch=False)
    assert not unloaded                                        # Mint's island in the menu bar has no stand-in


def test_orb_mode_unloads_as_before(monkeypatch):
    unloaded, _ = _unload_run(monkeypatch, notch_mode=False, ear_notch=False)
    assert unloaded


# --- Mint Ear (Swift, launcher/ear): waits the way Mint does -----------------------------------------------------------

def _swift(name):
    import pathlib
    path = pathlib.Path(__file__).resolve().parent.parent / "launcher" / "ear" / name
    if not path.exists():
        pytest.skip("launcher sources not here")
    return path.read_text()


def test_the_ear_uses_voice_processing_only_when_the_voice_lock_needs_it():
    audio, listener = _swift("EarAudio.swift"), _swift("Listener.swift")
    # ...and never while another app plays sound (a video, music): voice processing would turn it down (Dec 2026).
    assert "voiceProcessing = lockNeedsProcessing && !media && EarAudio.wantsVoiceProcessing(echo)" in audio
    assert "self.mediaStep()" in audio and "guard idle else { return }" in audio
    assert f"mediaQuiet: TimeInterval = {session.MEDIA_QUIET:g}" in audio
    assert "audio.lockNeedsProcessing = Settings.lockNeedsProcessing(prefs)" in listener
    for needed in ('"quiet_while_waiting"', '"voice_lock"', "/voiceprint.json", "/voiceprint-plain.json"):
        assert needed in listener


def test_the_ear_bypasses_voice_processing_in_quiet_with_mints_numbers():
    audio, listener = _swift("EarAudio.swift"), _swift("Listener.swift")
    assert "input.isVoiceProcessingBypassed = on" in audio
    assert f"quietFor: TimeInterval = {audio_vp.QUIET_FOR}" in audio
    assert f"bypassSettle: TimeInterval = {audio_vp.BYPASS_SETTLE}" in audio
    assert listener.count("audio.processNow()") == 2           # the wake word, and an ARM (console, notch...)


def test_the_ear_has_no_polling_timer_for_its_orb_and_a_notch_in_notch_mode():
    ui, main = _swift("EarUI.swift"), _swift("main.swift")
    assert "withTimeInterval: 0.1" not in ui
    assert "func showNotch()" in ui and 'onOpen?("notch")' in ui
    # Only over a real camera notch (elsewhere it would sit on the menu bar), placed again when displays change.
    assert "NSScreen.screens.first(where: { $0.safeAreaInsets.top > 0 })," in ui
    assert "didChangeScreenParametersNotification" in ui
    assert 'environment["MINT_EAR_NOTCH"] = "1"' in main
    assert 'notchMode: prefs["notch_mode"] as? Bool ?? false' in main


def test_mint_leaves_the_ear_its_own_verdict_on_how_to_wait(tmp_path, monkeypatch):
    try:
        from mint.app import ear
        from mint.core import config
    except ImportError:
        from mint import config, ear
    import json
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    ear.write_waiting(True)
    assert json.loads((tmp_path / "ear" / "waiting.json").read_text()) == {"lock_needs_processing": True}
    ear.write_waiting(False)
    assert json.loads((tmp_path / "ear" / "waiting.json").read_text()) == {"lock_needs_processing": False}
    listener = _swift("Listener.swift")
    assert '"/ear/waiting.json"' in listener and 'object["lock_needs_processing"] as? Bool' in listener


def test_an_update_waiting_for_a_quiet_moment_holds_the_unload(monkeypatch):
    unloaded, _ = _unload_run(monkeypatch, notch_mode=False, ear_notch=False, gate="hold")
    assert not unloaded


def test_a_ready_update_is_installed_instead_of_unloading(monkeypatch):
    installs = []
    unloaded, _ = _unload_run(monkeypatch, notch_mode=False, ear_notch=False, gate="install", installs=installs)
    assert not unloaded and installs
