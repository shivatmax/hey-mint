# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""22 Dec 2026: with earbuds connected, every video and song sounded thin and muffled while Mint was open, and fine once
it quit. Mint listened with the Mac's microphone, but through an AVAudioEngine, whose input takes hold of the default
microphone - the earbuds' own - before another is chosen: the earbuds went into call mode (16 kHz mono) and stayed there.
Measured on a real Mac: 44100 -> 16000 Hz at inputNode() alone. No real audio device is opened here."""
import ctypes
import types
from pathlib import Path

import numpy as np
import pytest

from mint.voice import engine as audio_vp
from mint.voice import plain_mic
from tests.test_audio_teardown import _Engine, _fakes, _Player

BUDS, MAC, SPEAKER = 7, 1, 2


class _Queue:
    """AudioToolbox's queue calls, noted down."""

    def __init__(self):
        self.calls, self.fail, self.callback, self.device = [], "", None, None

    def __getattr__(self, name):
        def call(*args):
            self.calls.append(name)
            if name == "AudioQueueNewInput":
                self.callback = args[1]
                args[6]._obj.value = 99
            if name == "AudioQueueSetProperty":
                self.device = args[1]
            if name == "AudioQueueGetProperty":
                args[2]._obj.value = 1
            return -50 if name == self.fail else 0
        return call


@pytest.fixture
def queue(monkeypatch):
    made = _Queue()
    monkeypatch.setattr(plain_mic, "_at", made)
    monkeypatch.setattr(plain_mic.audio_devices, "sample_rate", lambda device: 48000.0)
    made.told = {}

    def watch(told):
        made.told[id(told)] = told
        return lambda: made.told.pop(id(told), None)
    monkeypatch.setattr(plain_mic.audio_devices, "watch_inputs", watch)
    return made


@pytest.fixture
def buds(monkeypatch, queue):
    """Earbuds connected: the default speaker and the default microphone."""
    log, timers, asked = [], [], []
    engines, clock = _fakes(monkeypatch, log, timers)
    monkeypatch.setattr(_Engine, "inputNode", lambda self: asked.append(self) or self.input)
    monkeypatch.setattr(_Player, "stop", lambda self: None, raising=False)
    world = {BUDS: {"id": BUDS, "uid": "buds", "name": "Alex's Buds", "transport": "Bluetooth", "inputs": 1, "outputs": 1},
             MAC: {"id": MAC, "uid": "mac", "name": "Mac Microphone", "transport": "built-in", "inputs": 1, "outputs": 0},
             SPEAKER: {"id": SPEAKER, "uid": "speaker", "name": "Speakers", "transport": "built-in", "inputs": 0, "outputs": 1}}
    dev = audio_vp.audio_devices
    now = types.SimpleNamespace(mic=BUDS, speaker=BUDS)
    monkeypatch.setattr(dev, "devices", lambda: list(world.values()))
    monkeypatch.setattr(dev, "describe", world.get)
    monkeypatch.setattr(dev, "default_device", lambda output: now.speaker if output else now.mic)
    monkeypatch.setattr(dev, "is_private_listening", lambda device: bool(device) and device["transport"] == "Bluetooth")
    monkeypatch.setattr(dev, "lid_closed", lambda: False)
    monkeypatch.setattr(audio_vp.VoiceAudio, "bluetooth_mic", property(lambda self: False))
    return types.SimpleNamespace(engines=engines, asked=asked, timers=timers, now=now, queue=queue, clock=clock)


def test_waiting_with_earbuds_never_touches_the_earbuds_microphone(buds):
    a = audio_vp.VoiceAudio()
    a._start()
    assert buds.asked == []                                  # no AVAudioEngine input: that alone is call mode
    assert isinstance(a.mic, plain_mic.PlainMic) and a.mic.uid == "mac"
    assert a._engine_running() and a.out_engine is not a.engine
    a.conversation = True                                    # talking to Mint with earbuds: still the Mac's microphone
    a.restart("test")
    assert buds.asked == [] and a.mic.uid == "mac"


def test_the_microphone_is_chosen_before_the_queue_starts(buds):
    a = audio_vp.VoiceAudio()
    a._start()
    calls = buds.queue.calls
    assert calls.index("AudioQueueNewInput") < calls.index("AudioQueueSetProperty") < calls.index("AudioQueueStart")
    assert buds.queue.device == plain_mic._DEVICE


def test_a_long_rest_lets_go_of_the_engine_that_cancels_echo(buds, monkeypatch):
    """A stopped engine that is only kept still holds the default microphone: earbuds connected later would go into call
    mode for it, with Mint's microphone off."""
    buds.now.mic, buds.now.speaker = MAC, SPEAKER
    a = audio_vp.VoiceAudio(echo="on", quiet_asleep=False)
    a._start()
    assert buds.asked and buds.engines[0]() is not None
    buds.asked.clear()
    a.rest()
    next(t for t in reversed(buds.timers) if t.fn == a._release_rest).fire()
    assert a.engine is None and a.mic is None
    for timer in buds.timers:
        if timer.fn == a._release_retired:
            timer.fire()                                     # (kept a moment longer: freeing it at once crashed, 8 Dec)
    assert buds.engines[0]() is None
    a.duck(True)                                             # nothing to turn down: no crash
    a.flush()
    buds.now.mic, buds.now.speaker = BUDS, BUDS
    a.echo_mode = "auto"
    a.wake()                                                 # earbuds connected meanwhile
    assert a._started and a.mic.uid == "mac" and buds.asked == []


def test_a_call_gets_the_microphone_for_real(buds):
    a = audio_vp.VoiceAudio()
    a._start()
    a.suspend("a call")
    assert a.engine is None and "AudioQueueDispose" in buds.queue.calls
    a.resume()
    assert a._started and a.mic.uid == "mac"


def test_another_microphone_is_noticed_also_when_this_one_does_not_start(buds, monkeypatch):
    """Tied to a running microphone, a USB one plugged in after three failed starts went unnoticed: deaf for good."""
    buds.queue.fail = "AudioQueueStart"
    a = audio_vp.VoiceAudio()
    monkeypatch.setattr(audio_vp.time, "sleep", lambda s: None)
    for _ in range(a.MAX_FAILED_ROUNDS):
        a.restart("test")
    assert a.degraded and not a._started
    buds.queue.fail = ""
    buds.now.mic = MAC
    a._built_for = (BUDS, BUDS)
    for tell in list(buds.queue.told.values()):
        tell()
    next(t for t in reversed(buds.timers) if "_schedule_restart" in getattr(t.fn, "__qualname__", "")).fire()
    assert a._started and not a.degraded
    a.close()
    assert buds.queue.told == {}


def test_a_microphone_changed_during_a_rebuild_is_looked_at_after_it(buds, monkeypatch):
    a = audio_vp.VoiceAudio()
    a._start()
    start = a._start

    def meanwhile():                                         # another becomes the default once this rebuild has chosen
        buds.now.mic = MAC
        buds.now.speaker = SPEAKER
        for tell in list(buds.queue.told.values()):
            tell()
        start()
    monkeypatch.setattr(a, "_start", meanwhile)
    before = len(buds.timers)
    a.restart("test")
    monkeypatch.setattr(a, "_start", start)
    checks = [t for t in buds.timers[before:] if "_schedule_restart" in getattr(t.fn, "__qualname__", "")]
    assert len(checks) == 1
    checks[0].fire()
    assert a._built_for == (MAC, SPEAKER)
    before = len(buds.timers)
    a.restart("again")                                       # nothing changed: no loop of rebuilds
    assert not [t for t in buds.timers[before:] if "_schedule_restart" in getattr(t.fn, "__qualname__", "")]


def test_the_watch_does_not_keep_an_old_audio_alive(buds):
    import gc
    a = audio_vp.VoiceAudio(defer=True)
    assert len(buds.queue.told) == 1
    del a
    gc.collect()
    assert buds.queue.told == {}


def test_a_call_starting_as_mint_speaks_does_not_break_the_voice(buds, monkeypatch):
    a = audio_vp.VoiceAudio()
    a._start()
    out = a.out_engine
    out.running = False                                      # paused while idle

    def start(_error):                                       # the call takes the speaker right here
        a.suspend("a call")
        out.running = True
        return True, None
    monkeypatch.setattr(out, "startAndReturnError_", start)
    assert a._ensure_output() is False
    assert not out.running                                   # nothing of Mint's left running in the call
    a.flush()
    a.duck(True)
    assert a._ensure_output() is False


def test_only_real_changes_of_the_microphones_are_told(monkeypatch):
    dev = plain_mic.audio_devices
    now = {"default": 1, "list": [{"uid": "mac", "inputs": 1, "transport": "built-in"}]}
    monkeypatch.setattr(dev, "default_device", lambda output: now["default"])
    monkeypatch.setattr(dev, "devices", lambda: now["list"])
    monkeypatch.setattr(dev, "_input_watchers", {})
    monkeypatch.setattr(dev, "_inputs_seen", [dev._inputs()])
    told = []
    dev._input_watchers[1] = lambda: told.append(1)
    changed = lambda: dev._inputs_changed(1, 1, None, None)     # noqa: E731
    changed()
    now["list"] = now["list"] + [{"uid": "CADefaultDeviceAggregate-1-0", "inputs": 1, "transport": "aggregate"}]
    changed()
    assert told == []                                        # macOS's own helper device, made as Mint starts
    now["list"] = now["list"] + [{"uid": "usb", "inputs": 1, "transport": "USB"}]
    changed()
    now["default"] = 9
    changed()
    changed()
    assert told == [1, 1]


def test_what_the_microphone_hears_reaches_the_tap(queue, monkeypatch):
    monkeypatch.setattr(plain_mic.audio_devices, "describe", lambda device: {"uid": "mac", "name": "Mac"})
    mic, heard = plain_mic.PlainMic(1), []
    mic.installTapOnBus_bufferSize_format_block_(0, 4800, None, lambda buffer, when: heard.append(
        np.frombuffer(buffer.floatChannelData()[0].as_buffer(buffer.frameLength()), np.float32).copy()))
    assert mic.startAndReturnError_(None) == (True, None) and mic.isRunning()
    samples = np.linspace(-1, 1, 4800, dtype=np.float32)
    buffer = plain_mic._Buffer(samples.nbytes, samples.ctypes.data, samples.nbytes, None, 0, None, 0)
    queue.callback(None, None, ctypes.pointer(buffer), None, 0, None)
    assert np.array_equal(heard[0], samples) and queue.calls[-1] == "AudioQueueEnqueueBuffer"
    mic._tap = lambda *a: 1 / 0
    queue.callback(None, None, ctypes.pointer(buffer), None, 0, None)
    assert queue.calls[-1] == "AudioQueueEnqueueBuffer"      # a bad moment never stops the microphone
    mic.stop()
    assert not mic.isRunning() and queue.calls[-2:] == ["AudioQueueStop", "AudioQueueDispose"]


@pytest.mark.parametrize("step", ["AudioQueueNewInput", "AudioQueueSetProperty", "AudioQueueAllocateBuffer", "AudioQueueStart"])
def test_a_microphone_that_does_not_open_says_so_and_leaves_nothing_behind(queue, monkeypatch, step):
    monkeypatch.setattr(plain_mic.audio_devices, "describe", lambda device: {"uid": "mac", "name": "Mac"})
    queue.fail = step
    mic = plain_mic.PlainMic(1)
    ok, error = mic.startAndReturnError_(None)
    assert not ok and "-50" in error and not mic.isRunning()
    assert ("AudioQueueDispose" in queue.calls) == (step != "AudioQueueNewInput")


def test_no_microphone_at_all(queue, monkeypatch):
    monkeypatch.setattr(plain_mic.audio_devices, "describe", lambda device: None)
    assert plain_mic.PlainMic(None).startAndReturnError_(None) == (False, "no microphone")
    assert queue.calls == []


def test_the_ear_makes_an_engine_only_to_cancel_echo():
    source = (Path(__file__).parents[1] / "launcher/ear/EarAudio.swift").read_text()
    assert source.index("guard voiceProcessing else {\n            startPlain()") < source.index("= AVAudioEngine()")
    plain = (Path(__file__).parents[1] / "launcher/ear/PlainMic.swift").read_text()
    code = "\n".join(line.split("//")[0] for line in plain.splitlines())
    assert "AVAudioEngine" not in code
    assert "RemovePropertyListener" not in code                 # (a Swift block can't be taken away again)
    assert code.index("kAudioQueueProperty_CurrentDevice") < code.index("AudioQueueStart(")
