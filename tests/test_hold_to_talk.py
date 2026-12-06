# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Hold to talk (10 Oct): hold fn+⌃, talk - no "Hey Mint" - let go and Mint works on it. Hold fn alone to dictate.
The two share fn: fn held, then ⌃ joins = talking to Mint, so the dictation that began is cancelled, not typed."""
import asyncio
import types

try:
    from mint.core import hotkeys, prefs
except ImportError:
    from mint import hotkeys, prefs

FN, CTRL = 1 << 23, 1 << 18


class _Event:
    def __init__(self, code, flags):
        self.code, self.flags = code, flags

    def keyCode(self):
        return self.code

    def modifierFlags(self):
        return self.flags


def test_defaults_are_fn_for_dictation_and_fn_ctrl_to_talk():
    keys = prefs.DEFAULTS["shortcuts"]
    assert keys["dictate"] == "fn" and keys["talk_hold"] == "fn+ctrl"
    assert hotkeys.is_chord("fn+ctrl") and not hotkeys.is_chord("ctrl+x") and not hotkeys.is_chord("fn")
    assert hotkeys.display("fn+ctrl") == "fn ⌃"


def test_chord_holds_while_both_are_down_and_releases_when_one_lets_go():
    calls = []
    chord = hotkeys.ModifierChord("fn+ctrl", lambda: calls.append("hold"), lambda: calls.append("release"))
    pending = []
    later = lambda delay, fn: pending.append(fn)                            # noqa: E731
    chord.flags(_Event(63, FN), later)                                    # fn down: not yet
    assert pending == [] and calls == []
    chord.flags(_Event(59, FN | CTRL), later)                             # ⌃ joins: the chord
    pending.pop()()
    assert calls == ["hold"]
    chord.flags(_Event(59, FN), later)                                    # ⌃ up: let go
    assert calls == ["hold", "release"]


def test_a_key_before_the_hold_is_a_shortcut_not_talk():
    calls = []
    chord = hotkeys.ModifierChord("fn+ctrl", lambda: calls.append("hold"), lambda: calls.append("release"))
    pending = []
    chord.flags(_Event(59, FN | CTRL), lambda d, fn: pending.append(fn))
    chord.key(_Event(123, FN | CTRL))                                     # ⌃fn-← quickly
    pending.pop()()
    chord.flags(_Event(59, 0), None)
    assert calls == []


def test_fn_dictation_is_cancelled_when_ctrl_joins(monkeypatch):
    calls = []
    hold = hotkeys.ModifierHold("fn", lambda: calls.append("dictate"), lambda: calls.append("type it"),
                                on_cancel=lambda: calls.append("cancel"))
    try:
        from PyObjCTools import AppHelper
    except ImportError:
        return
    monkeypatch.setattr(AppHelper, "callLater", lambda delay, fn: fn())    # the hold begins at once
    hold._flags(_Event(63, FN))
    assert calls == ["dictate"]
    hold._flags(_Event(59, FN | CTRL))                                    # ⌃ joins: talk to Mint instead
    hold._flags(_Event(59, FN))
    hold._flags(_Event(63, 0))                                            # fn up: nothing is typed
    assert calls == ["dictate", "cancel"]


def test_ctrl_then_fn_never_starts_dictation(monkeypatch):
    calls = []
    hold = hotkeys.ModifierHold("fn", lambda: calls.append("dictate"), lambda: calls.append("type it"))
    try:
        from PyObjCTools import AppHelper
    except ImportError:
        return
    monkeypatch.setattr(AppHelper, "callLater", lambda delay, fn: fn())
    hold._flags(_Event(63, FN | CTRL))                                    # fn pressed with ⌃ already down
    hold._flags(_Event(63, CTRL))
    assert calls == []


def _dictation():
    try:
        from mint.voice import dictation
    except ImportError:
        from mint import dictation
    return dictation


def _voice(seconds=1.5, loud=6000):
    import numpy as np
    t = np.arange(int(16000 * seconds)) / 16000
    return (np.sin(2 * np.pi * 220 * t) * loud * (np.sin(2 * np.pi * 2 * t) > 0)).astype(np.int16).tobytes()


def test_capture_keeps_the_moment_before_the_key_and_skips_engine_zeros(monkeypatch):
    d = _dictation()
    monkeypatch.setattr(d.Capture, "_plain_mic_if_needed", lambda self, *a: None)     # no real microphone in tests
    d._ring.clear()
    d.ring(b"\x01\x00" * 1600)                                               # heard just before the key
    cap = d.Capture("t")
    assert cap.begin() and not cap.begin()
    cap.feed(bytes(3200))                                                    # the engine still starting: zeros
    cap.feed(b"\x02\x00" * 1600)
    pcm = cap.end()
    assert pcm == b"\x01\x00" * 1600 + b"\x02\x00" * 1600 and not cap.on


def test_holding_records_and_letting_go_wakes_mint_and_sends_the_words(monkeypatch):
    try:
        from mint.app import session
        from mint.voice import listening
    except ImportError:
        from mint import session, listening
    d = _dictation()
    monkeypatch.setattr(d.Capture, "_plain_mic_if_needed", lambda self, *a: None)
    monkeypatch.setattr(d, "engine", lambda: "gemini")       # (prime warms the local model: no real one in a test)
    monkeypatch.setattr(d, "_live_start", lambda: None)      # (nor the live preview, which runs the local model)
    monkeypatch.setattr(d, "_live_stop", lambda: None)
    d._ring.clear()

    class Audio:
        playing = False

    class Queue:
        def empty(self):
            return True

    class Live:
        def __init__(self):
            self.chunks = 0

        async def send_realtime_input(self, audio=None, **_):
            self.chunks += 1

    m = session.Mint.__new__(session.Mint)
    log = []
    m.paused, m.asleep, m.hands_free = True, True, True
    m.audio, m.audio_in, m._gate, m.session = Audio(), Queue(), None, Live()
    m._window = listening.Window()
    m._print = log.append
    states = []
    m._state = lambda *a: states.append(a)
    m._idle_state = lambda: "paused"
    m.ui = types.SimpleNamespace(new_exchange=lambda: None, set_level=lambda level: None,
                                 flash_face=lambda *a: None)

    def set_paused(value):
        m.paused = value
        if value:
            m.asleep = True
        log.append(f"paused={value}")
    m.set_paused = set_paused

    async def wake_up(reason):
        m.asleep = False
        log.append(f"wake:{reason}")
    m.wake_up = wake_up

    async def close():
        log.append("end of words")
    m._close_user_audio = close
    asyncio.run(m.hold_to_talk(True))
    assert m.paused and "paused=False" not in log                       # nothing restarts while the keys are down
    assert states[-1] == ("awake", "hold")                               # the notch glows and listens (mic off too)
    d.talk.feed(_voice())                                                 # the user talks
    asyncio.run(m.hold_to_talk(False))
    assert states[-1] == ("thinking",)                                    # at once on letting go
    assert m._window.follow_up == session.PTT_FOLLOW_UP                   # no 6 s of "listening" with the mic off
    # Paused, the microphone stays off (4 Dec): unpausing restarted the audio engine and streamed the room after
    # the words, so the model waited for the end of speech and never answered. The held words are the request.
    assert "paused=False" not in log and m.paused and not m.asleep and m._next_kind == "asked"
    assert any("the microphone stays off" in line for line in log if isinstance(line, str))
    assert m.session.chunks == 3 and log[-1] == "end of words"            # 1.5 s in 0.5 s chunks, then the end
    m._wake, m.meet, m.loop, m.session = None, None, None, None
    m.go_to_sleep("done")                                                 # the request is over: still paused
    assert m.paused and m.asleep and "paused=True" not in log


def test_holding_without_words_does_nothing(monkeypatch):
    try:
        from mint.app import session
    except ImportError:
        from mint import session
    d = _dictation()
    monkeypatch.setattr(d.Capture, "_plain_mic_if_needed", lambda self, *a: None)
    d._ring.clear()
    m = session.Mint.__new__(session.Mint)
    log = []

    class Audio:
        playing = False

    class Queue:
        def empty(self):
            return True
    m.audio, m.audio_in, m.paused = Audio(), Queue(), True
    m._print, m._state, m._idle_state = log.append, (lambda *a: None), (lambda: "paused")
    m.ui = types.SimpleNamespace(set_level=lambda level: None, flash_face=lambda *a: None)
    asyncio.run(m.hold_to_talk(True))
    asyncio.run(m.hold_to_talk(False))
    assert m.paused and "nothing heard" in log[-1]


def test_dictation_key_down_records_before_the_hold_is_sure(monkeypatch):
    d = _dictation()
    monkeypatch.setattr(d.Capture, "_plain_mic_if_needed", lambda self, *a: None)
    monkeypatch.setattr(d, "engine", lambda: "gemini")       # (prime warms the local model: no real one in a test)
    monkeypatch.setattr(d, "_live_start", lambda: None)      # (nor the live preview, which runs the local model)
    monkeypatch.setattr(d, "_live_stop", lambda: None)
    d._ring.clear()
    d._state.clear()
    d._state["mode"] = "idle"
    d.prime()                                                             # fn down
    d.feed(b"\x03\x00" * 1600)                                         # "Hey..." said at once
    d.unprime()                                                           # it was only a tap
    assert not d.capturing()
    d.prime()
    d.feed(b"\x03\x00" * 1600)
    d.start()                                                             # the hold is sure 0.28 s later
    d.feed(b"\x04\x00" * 1600)
    assert d._rec.seconds() == 0.2
    d.cancel()


def test_dictation_tells_a_silent_mic_from_a_quiet_room(capsys):
    try:
        from mint.voice import dictation
    except ImportError:
        from mint import dictation
    dictation._write(bytes(16000 * 2 * 3))                               # 3 s of digital zeros
    assert "only silence" in capsys.readouterr().out and "still starting" in dictation._state["error"]
    import numpy as np
    hiss = (np.random.default_rng(1).normal(0, 30, 16000 * 3)).astype(np.int16).tobytes()
    dictation._write(hiss)                                               # a quiet room: nothing said
    assert "too quiet" in capsys.readouterr().out and dictation._state["error"] == "Didn't hear anything"


def test_the_raw_built_in_mic_is_mixed_and_brought_to_a_speaking_level():
    """4 Dec: with the mic off, hold-to-talk opened a MacBook's 3-capsule built-in mic as 1 channel at 16 kHz -
    one raw capsule, so quiet that real speech was "nothing heard" four times in a row."""
    import numpy as np
    d = _dictation()

    class Stream:
        def read(self, frames, exception_on_overflow=False):
            t = np.arange(frames) / 48000
            capsule = 0.004 * np.sin(2 * np.pi * 220 * t)                     # quiet, as the raw capsules are
            return np.stack([capsule, capsule, capsule], axis=1).astype(np.float32).tobytes()

    class Audio:
        def get_default_input_device_info(self):
            return {"index": 1, "maxInputChannels": 3, "defaultSampleRate": 48000.0}

        def open(self, **kwargs):
            assert kwargs["channels"] == 3 and kwargs["rate"] == 48000          # the device as it is
            return Stream()

    pyaudio = type("P", (), {"paFloat32": 1, "paInt16": 8})
    stream, read, _name = d._open_plain(Audio(), pyaudio)
    block = np.frombuffer(read(), dtype=np.int16)
    assert block.size == 800                                                   # 0.05 s at 16 kHz, mono
    quiet = (np.frombuffer(_voice(), np.int16).astype(np.float32) * 0.03).astype(np.int16).tobytes()  # raw level
    assert not d._spoken(quiet)                                                # (what happened)
    loud = d.level_up(quiet)
    assert d._spoken(loud)                                                     # brought up, it is speech
    level = np.sqrt(np.mean((np.frombuffer(loud, np.int16) / 32768.0) ** 2))
    assert 0.02 < level < 0.2 and np.abs(np.frombuffer(loud, np.int16)).max() < 32767
    room = (np.random.default_rng(1).normal(0, 30, 16000 * 2)).astype(np.int16).tobytes()
    assert not d._spoken(d.level_up(room))                                     # a quiet room stays nothing


def test_a_long_pause_while_holding_is_shortened_but_the_edges_stay():
    """The server's voice detection reads the audio, not the clock: holding through a 2.5 s pause ended the turn
    there (4 Dec, live: "Tell me the capital" answered, "of Japan" lost). Cutting the quiet before the first word
    made the server miss the speech start and never answer - the edges stay."""
    import numpy as np
    d = _dictation()
    quiet = lambda s: (np.random.default_rng(2).normal(0, 20, int(16000 * s))).astype(np.int16).tobytes()  # noqa
    clip = quiet(1.0) + _voice(1.0) + quiet(2.5) + _voice(1.0) + quiet(1.0)
    tight = d.tighten(clip)
    seconds = len(tight) / 2 / 16000
    assert 4.3 < seconds < 5.0                                    # 6.5 s -> the 2.5 s pause is ~0.6 s now
    assert tight[:32000] == clip[:32000]                          # the second before the words: unchanged
    assert tight[-16000:] == clip[-16000:]                        # and the quiet after them
    words_only = _voice(1.5)
    assert d.tighten(words_only) == words_only                    # short pauses (0.25 s): unchanged
    room = quiet(2.0)
    assert d.tighten(room) == room                                # no words: left for the "nothing heard" check


class _FakeAudio:
    def __init__(self, default, others):
        self.default, self.all = default, [default] + others

    def get_default_input_device_info(self):
        return self.default

    def get_device_count(self):
        return len(self.all)

    def get_device_info_by_index(self, index):
        return self.all[index]


def test_the_plain_mic_skips_a_bluetooth_headset_like_mints_engine(monkeypatch):
    d = _dictation()
    try:
        from mint.voice import devices as audio_devices
        from mint.core import prefs
    except ImportError:
        from mint import audio_devices, prefs
    airpods = {"index": 0, "name": "AirPods Pro", "maxInputChannels": 1, "defaultSampleRate": 24000.0}
    mac = {"index": 3, "name": "MacBook Air Microphone", "maxInputChannels": 3, "defaultSampleRate": 48000.0}
    usb = {"index": 5, "name": "Yeti", "maxInputChannels": 2, "defaultSampleRate": 48000.0}
    devices = {7: {"id": 7, "uid": "air", "name": "AirPods Pro", "transport": "Bluetooth", "inputs": 1},
               8: {"id": 8, "uid": "mac", "name": "MacBook Air Microphone", "transport": "built-in", "inputs": 1},
               9: {"id": 9, "uid": "yeti", "name": "Yeti", "transport": "USB", "inputs": 1}}
    monkeypatch.setattr(audio_devices, "default_device", lambda output: 7)
    monkeypatch.setattr(audio_devices, "describe", lambda dev: devices.get(dev))
    monkeypatch.setattr(audio_devices, "builtin_mic", lambda: devices[8])
    monkeypatch.setattr(audio_devices, "device_by_uid", lambda uid: next((v for v in devices.values()
                                                                          if v["uid"] == uid), None))
    values = {"input_device": "", "bluetooth_mic": False}
    monkeypatch.setattr(prefs, "get", lambda key: values.get(key))
    monkeypatch.setattr(audio_devices, "lid_closed", lambda: False)
    audio = _FakeAudio(airpods, [mac, usb])
    assert d._plain_input(audio)["name"] == "MacBook Air Microphone"     # AirPods keep their full sound
    monkeypatch.setattr(audio_devices, "lid_closed", lambda: True)
    assert d._plain_input(audio)["name"] == "AirPods Pro"                # lid shut: the Mac's mic hears nothing
    monkeypatch.setattr(audio_devices, "lid_closed", lambda: False)
    values["bluetooth_mic"] = True
    assert d._plain_input(audio)["name"] == "AirPods Pro"                # asked for: the headset's own mic
    values["input_device"] = "yeti"
    assert d._plain_input(audio)["name"] == "Yeti"                       # the mic chosen in Settings wins
    values["input_device"] = "gone"
    assert d._plain_input(audio)["name"] == "AirPods Pro"                # chosen but unplugged: the default


def test_the_plain_mic_opens_again_when_the_device_goes_away(monkeypatch):
    d = _dictation()
    opened = []

    class Stream:
        def stop_stream(self):
            pass

        def close(self):
            pass

    def open_plain(audio, pyaudio):
        opened.append(1)
        if len(opened) == 1:
            def read():
                raise OSError("Internal PortAudio error")            # AirPods taken out mid-hold
        else:
            reads = []

            def read():
                reads.append(1)
                if len(reads) > 1:
                    cap.on = False                                   # (the keys go up after one block)
                return b"\x05\x00" * 800
        return Stream(), read, f"mic{len(opened)}"

    class PyAudio:
        def terminate(self):
            pass
    monkeypatch.setattr(d, "_open_plain", open_plain)
    import sys
    monkeypatch.setitem(sys.modules, "pyaudio", types.SimpleNamespace(PyAudio=PyAudio))
    monkeypatch.setattr(d.time, "sleep", lambda s: None)
    cap = d.Capture("t")
    levels = []
    cap.on_level = levels.append
    cap.on, cap.real_at, cap.chunks, cap.stream, cap.mic_error = True, 0.0, [], None, ""
    cap._plain_mic_if_needed()
    assert len(opened) == 2 and cap.device == "mic2" and cap.chunks == [b"\x05\x00" * 800]
    assert levels and 0 < levels[0] <= 1.0                                # the notch's bars hear it


def test_the_notch_glows_while_the_keys_are_held():
    try:
        from mint.ui import notch
    except ImportError:
        from mint import notch
    hud = types.SimpleNamespace(_state="awake", _note="hold")
    assert notch._holding(hud)
    hud._note = ""
    assert not notch._holding(hud)                                         # awake by the wake word: as before
    hud._state, hud._note = "thinking", "hold"
    assert not notch._holding(hud)


def test_hidden_until_needed_is_a_setting_and_hiding_remembers_it(monkeypatch):
    try:
        from mint.ui import hud as hud_mod
        from mint.core import prefs
    except ImportError:
        from mint import hud as hud_mod, prefs
    values = {"stay_hidden": False, "shortcuts": {}}
    monkeypatch.setattr(prefs, "get", lambda key: values.get(key))
    monkeypatch.setattr(prefs, "set", lambda key, value: values.__setitem__(key, value))
    h = hud_mod.HUD.__new__(hud_mod.HUD)
    h.hidden, h._peeking, h._state = False, False, "paused"
    h._hide_bubble = lambda: None
    h.set_hidden(True)
    assert h.hidden and values["stay_hidden"] is True                     # ⌃⌥H / Hide: still hidden after a restart
    h.set_hidden(False, peek=True)
    assert not h.hidden and h._peeking and values["stay_hidden"] is True  # out for a moment: the setting stays
    h._state = "paused"
    h._hide_again()                                                       # a hold-to-talk answer ends paused
    assert h.hidden
    h.set_hidden(False)
    assert values["stay_hidden"] is False


def test_softer_words_mid_sentence_are_never_cut():
    """Audit, 4 Dec: a 3x-room-level rule counted 1.5 s of softer speech (an aside) as a pause and cut 0.9 s of it."""
    import numpy as np
    d = _dictation()
    rng = np.random.default_rng(3)
    tone = lambda s, level: (np.sin(2 * np.pi * 180 * np.arange(int(16000 * s)) / 16000) * level * 1.414  # noqa
                             * 32767).astype(np.int16)
    room = lambda s: (rng.normal(0, 0.01 * 32767, int(16000 * s))).astype(np.int16)  # noqa
    clip = np.concatenate([room(0.5), tone(1.0, 0.08), tone(1.5, 0.025), tone(1.0, 0.08), room(0.5)]).tobytes()
    assert d.tighten(clip) == clip


def test_a_hold_to_talk_turn_ends_even_in_a_call_or_without_hands_free():
    """Audit, 4 Dec: go_to_sleep returned before ending the turn when not hands-free or in a call: "thinking" stuck."""
    try:
        from mint.app import session
        from mint.voice import listening
    except ImportError:
        from mint import session, listening
    for hands_free, meet in ((False, None), (True, object())):
        m = session.Mint.__new__(session.Mint)
        states = []
        m.paused, m.asleep, m.hands_free, m.meet, m._ptt_turn = True, False, hands_free, meet, True
        m._window = listening.Window(follow_up=session.PTT_FOLLOW_UP)
        m._print, m._state, m._idle_state = (lambda *a: None), states.append, (lambda: "paused")
        m.go_to_sleep("done")
        assert not m._ptt_turn and m.asleep == hands_free and states == ["paused"]   # no sleep without hands-free
        assert m._window.follow_up == listening.follow_up_seconds()       # the next wake: the usual window


def test_a_plain_mic_thread_from_an_earlier_hold_stops_feeding(monkeypatch):
    """Audit, 4 Dec: let go and held again quickly - the first hold's mic thread kept feeding the new recording."""
    d = _dictation()
    started = []
    monkeypatch.setattr(d.threading, "Thread", lambda target, args=(), **kw: types.SimpleNamespace(
        start=lambda: started.append((target, args))))
    cap = d.Capture("t")
    cap.begin()
    first_gen = started[-1][1][0]
    cap.end()
    cap.begin()
    assert started[-1][1][0] != first_gen
    old_thread, old_args = started[0]
    fed = []
    monkeypatch.setattr(d.time, "sleep", lambda s: None)
    monkeypatch.setattr(cap, "feed", lambda pcm, plain=False: fed.append(pcm))
    old_thread(*old_args)                                         # the first hold's thread runs late
    assert not fed and cap.stream is None                         # it sees its hold is over: no mic, no feeding
    cap.end()


class _Flags:
    def __init__(self, code, flags):
        self._code, self._flags = code, flags

    def keyCode(self):
        return self._code

    def modifierFlags(self):
        return self._flags


def _modifier_hold(monkeypatch, wait):
    try:
        from mint.core import hotkeys
    except ImportError:
        from mint import hotkeys
    from PyObjCTools import AppHelper
    later = []
    monkeypatch.setattr(AppHelper, "callLater", lambda seconds, fn: later.append(fn))
    calls = []
    hold = hotkeys.ModifierHold("fn", lambda: calls.append("hold"), lambda: calls.append("release"),
                                lambda: calls.append("double"), on_cancel=lambda: calls.append("cancel"),
                                on_down=lambda: calls.append("down"), on_drop=lambda: calls.append("drop"))
    hold.wait = wait
    return hold, later, calls


def test_fn_waits_for_ctrl_before_showing_dictation_but_a_short_hold_still_dictates(monkeypatch):
    """4 Dec: fn then ⌃ a moment later showed the dictation bar and took it away. Audit: making the hold itself
    longer would have thrown away short dictations - the bar waits instead, a quick let-go still dictates."""
    FN, CTRL = 1 << 23, 1 << 18
    hold, later, calls = _modifier_hold(monkeypatch, 0.27)
    hold._flags(_Flags(63, FN))                                   # fn down
    later.pop(0)()                                                # 0.28 s: a hold, but nothing shows yet
    assert calls == ["down"]
    hold._flags(_Flags(59, FN | CTRL))                            # ⌃ joins: hold-to-talk, not dictation
    assert calls == ["down", "drop"]                              # no bar shown, none taken away
    later.pop(0)()                                                # the wait ends: nothing
    hold._flags(_Flags(63, CTRL))
    assert "hold" not in calls and "cancel" not in calls
    calls.clear()
    hold._flags(_Flags(63, 0))                                    # (⌃ up)
    later.clear()
    hold._flags(_Flags(63, FN))                                   # fn alone, a short dictation
    later.pop(0)()
    hold._flags(_Flags(63, 0))                                    # let go inside the wait
    assert calls == ["down", "hold", "release"]
    calls.clear()
    later.clear()
    hold._flags(_Flags(63, FN))                                   # a long one
    later.pop(0)()
    later.pop(0)()                                                # the wait ends: the bar shows
    assert calls == ["down", "hold"]


def test_switching_hidden_off_during_a_peek_sticks(monkeypatch):
    """Audit, 4 Dec: hidden, Mint out for a reply, the switch turned off - the peek's end hid it again and turned
    the setting back on."""
    try:
        from mint.ui import hud as hud_mod
        from mint.core import prefs
    except ImportError:
        from mint import hud as hud_mod, prefs
    from PyObjCTools import AppHelper
    values = {"stay_hidden": True, "shortcuts": {}}
    monkeypatch.setattr(prefs, "get", lambda key: values.get(key))
    monkeypatch.setattr(prefs, "set", lambda key, value: values.__setitem__(key, value))
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: fn(*a))
    h = hud_mod.HUD.__new__(hud_mod.HUD)
    h.hidden, h._peeking, h._state = True, False, "paused"
    h._hide_bubble = lambda: None
    h.set_hidden(False, peek=True)                                # a reply: out for the moment
    values["stay_hidden"] = False                                 # the user switches it off in Settings
    hud_mod._follow_hidden_pref(h)("stay_hidden", False)
    h._hide_again()
    assert not h.hidden and values["stay_hidden"] is False


def test_with_mints_stream_off_the_plain_mic_opens_at_once(monkeypatch):
    """Dec 2026, dictation speed: with the mic setting off it waited 0.1 s for frames that never come."""
    d = _dictation()
    slept = []
    monkeypatch.setattr(d.time, "sleep", lambda s: slept.append(s))
    cap = d.Capture("t")
    cap.on, cap.real_at, cap.chunks, cap.stream, cap.gen = False, 0.0, [], None, 1   # (stops right after the wait)
    d._ring_at[0] = 0.0                                                     # Mint's stream silent for ages
    cap._plain_mic_if_needed(1)
    assert slept == []
    d._ring_at[0] = d.time.monotonic()                                      # it is running: wait for its frames
    cap._plain_mic_if_needed(1)
    assert slept == [0.1]


def test_hands_free_double_tap_starts_and_one_tap_ends_it(monkeypatch):
    """User, 5 Dec: tap fn twice for hands-free; while it listens, ONE tap writes it down and pastes (it took another
    double tap). Holding fn still dictates and pastes on release, as before."""
    try:
        from PyObjCTools import AppHelper
    except ImportError:
        return
    dictation = _dictation()
    calls = []
    state = {"hands_free": False}

    def toggle():
        calls.append("hands-free on")
        state["hands_free"] = True

    def tap():
        if state["hands_free"]:
            calls.append("finish")
            state["hands_free"] = False
            return True
        return False
    hold = hotkeys.ModifierHold("fn", lambda: calls.append("hold"), lambda: calls.append("release"), toggle,
                                on_tap=tap)
    monkeypatch.setattr(AppHelper, "callLater", lambda delay, fn: None)   # every press here is a tap, never a hold
    for _ in range(2):                                                    # tap, tap: hands-free
        hold._flags(_Event(63, FN))
        hold._flags(_Event(63, 0))
    assert calls == ["hands-free on"]
    hold._flags(_Event(63, FN))                                           # one tap: done, pasted
    hold._flags(_Event(63, 0))
    assert calls == ["hands-free on", "finish"]
    hold._flags(_Event(63, FN))                                           # a lone tap later does nothing
    hold._flags(_Event(63, 0))
    assert calls == ["hands-free on", "finish"]
    assert "on_tap=" in __import__("inspect").getsource(dictation.register), "the dictation key wires the one-tap finish"


def test_one_tap_finishes_only_a_hands_free_dictation(monkeypatch):
    dictation = _dictation()
    done = []
    monkeypatch.setattr(dictation, "finish", lambda: done.append("finish"))
    monkeypatch.setitem(dictation._state, "mode", "recording")
    monkeypatch.setitem(dictation._state, "hands_free", True)
    assert dictation.tap() is True and done == ["finish"]
    monkeypatch.setitem(dictation._state, "hands_free", False)            # a held dictation: a tap is not its end
    assert dictation.tap() is False and done == ["finish"]
    monkeypatch.setitem(dictation._state, "mode", "idle")
    assert dictation.tap() is False


def test_reaching_for_ctrl_while_hands_free_keeps_the_dictation(monkeypatch):
    """Hands-free runs; fn is held and ⌃ joins (hold-to-talk): the held part is not a dictation, but the hands-free one
    that was already running is kept. A plain held dictation is still dropped."""
    dictation = _dictation()
    dropped = []
    monkeypatch.setattr(dictation, "cancel", lambda: dropped.append("cancel"))
    monkeypatch.setitem(dictation._state, "mode", "recording")
    monkeypatch.setitem(dictation._state, "hands_free", True)
    dictation.cancel_held()
    assert dropped == []
    monkeypatch.setitem(dictation._state, "hands_free", False)
    dictation.cancel_held()
    assert dropped == ["cancel"]
    assert "on_cancel=cancel_held" in __import__("inspect").getsource(dictation.register)
