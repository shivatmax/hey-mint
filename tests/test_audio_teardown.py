# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""8 Dec: Mint crashed (SIGSEGV in AVAudioIOUnit::IOUnitPropertyListener) as it woke from rest. The rebuild freed the
old engine the moment it was replaced, and enabling voice processing destroyed the new engine's plain IO unit while
binding changes from connecting the player were still queued. Fakes only: no real audio unit is ever made."""
import threading
import time
import types
import weakref

from mint.voice import engine as audio_vp


class _Node:
    def __init__(self, log, name):
        self.log, self.name = log, name

    def setVoiceProcessingEnabled_error_(self, on, _err):
        self.log.append(("vp", on))
        return True, None

    def setVoiceProcessingOtherAudioDuckingConfiguration_(self, _cfg):
        pass

    def outputFormatForBus_(self, _bus):
        return types.SimpleNamespace(sampleRate=lambda: 48000.0)

    def removeTapOnBus_(self, _bus):
        pass

    def installTapOnBus_bufferSize_format_block_(self, *_a):
        pass


class _Engine:
    def __init__(self, log):
        self.log = log
        self.input = _Node(log, "input")
        self.running = False

    def inputNode(self):
        return self.input

    def mainMixerNode(self):
        return _Node(self.log, "mixer")

    def attachNode_(self, _node):
        self.log.append(("attach", id(self)))

    def connect_to_format_(self, *_a):
        self.log.append(("connect", id(self)))

    def startAndReturnError_(self, _err):
        self.running = True
        return True, None

    def stop(self):
        self.running = False

    def isRunning(self):
        return self.running


class _Player:
    def play(self):
        pass


class _Center:
    def addObserverForName_object_queue_usingBlock_(self, *_a):
        return object()

    def removeObserver_(self, _o):
        pass


def _fakes(monkeypatch, log, timers):
    engines = []

    def new_engine():
        engine = _Engine(log)
        engines.append(weakref.ref(engine))
        return engine

    fake_a = types.SimpleNamespace(
        AVAudioEngine=types.SimpleNamespace(alloc=lambda: types.SimpleNamespace(init=new_engine)),
        AVAudioPlayerNode=types.SimpleNamespace(alloc=lambda: types.SimpleNamespace(init=_Player)),
        AVAudioEngineConfigurationChangeNotification="change",
        AVAudioFormat=types.SimpleNamespace(alloc=lambda: types.SimpleNamespace(
            initStandardFormatWithSampleRate_channels_=lambda *_a: "fmt")),
    )
    monkeypatch.setattr(audio_vp, "A", fake_a)
    monkeypatch.setattr(audio_vp, "_notification_center", lambda: _Center())
    devices = audio_vp.audio_devices
    monkeypatch.setattr(devices, "default_device", lambda output: 2 if output else 1)
    monkeypatch.setattr(devices, "describe", lambda _d: {"name": "Fake", "transport": "BuiltIn"})
    monkeypatch.setattr(devices, "is_private_listening", lambda _o: False)
    monkeypatch.setattr(devices, "unduck", lambda: None)
    clock = types.SimpleNamespace(now=time.monotonic())
    monkeypatch.setattr(audio_vp, "time", types.SimpleNamespace(
        monotonic=lambda: clock.now, sleep=lambda s: log.append(("settle", s))))

    class _Timer:                              # held, not run: the test fires them
        def __init__(self, wait, fn, args=(), kwargs=None):
            self.wait, self.fn, self.args, self.daemon = wait, fn, args, False

        def fire(self):
            self.fn(*self.args)

        def start(self):
            timers.append(self)

        def cancel(self):
            pass
    monkeypatch.setattr(audio_vp, "threading", types.SimpleNamespace(**{**vars(threading), "Timer": _Timer}))
    return engines, clock


def _audio(monkeypatch, log, timers):
    engines, clock = _fakes(monkeypatch, log, timers)
    a = audio_vp.VoiceAudio(echo="on", quiet_asleep=False)     # speakers, echo cancellation: one engine
    return a, engines, clock


def test_waking_from_rest_keeps_the_old_engine_alive_until_after_the_rebuild(monkeypatch):
    log, timers = [], []
    a, engines, _ = _audio(monkeypatch, log, timers)
    a._start()
    first = engines[0]
    a.rest()
    monkeypatch.setattr(audio_vp.audio_devices, "default_device", lambda output: 4 if output else 3)  # (9 Dec: wake
    a.wake()                                   # only rebuilds when the devices changed; else it starts in place)
    assert len(engines) == 2 and a.engine is engines[1]()
    assert first() is not None                 # not freed while the new engine was being built

    release = [t for t in timers if t.fn == a._release_retired]
    assert release and release[0].wait == audio_vp.RETIRE_FOR
    release[0].fire()
    assert first() is None                     # released afterwards
    assert engines[1]() is a.engine            # the running engine is untouched


def test_release_waits_for_a_build_under_way(monkeypatch):
    log, timers = [], []
    a, engines, _ = _audio(monkeypatch, log, timers)
    a.restart("test")
    first = engines[0]
    timer = next(t for t in timers if t.fn == a._release_retired)
    released = threading.Event()

    def release():
        timer.fire()
        released.set()
    with a._build_lock:                        # a rebuild holds the build lock
        worker = threading.Thread(target=release, daemon=True)
        worker.start()
        assert not released.wait(0.2)
        assert first() is not None             # nothing freed mid-build
    assert released.wait(2.0)
    worker.join(2.0)
    assert first() is None


def test_voice_processing_waits_for_the_new_graph_to_settle(monkeypatch):
    log, timers = [], []
    a, _, _ = _audio(monkeypatch, log, timers)
    assert a.echo_cancelled
    connect = log.index(next(e for e in log if e[0] == "connect"))
    settle = log.index(("settle", audio_vp.VP_SETTLE))
    enable = log.index(("vp", True))
    assert connect < settle < enable           # the plain unit is swapped only after the queued changes ran


def test_plain_microphone_builds_without_the_settle(monkeypatch):
    log, timers = [], []
    _fakes(monkeypatch, log, timers)
    a = audio_vp.VoiceAudio(echo="off")
    assert not a.echo_cancelled
    assert not any(e[0] == "settle" for e in log)


def test_each_timer_frees_only_its_own_engine(monkeypatch):
    log, timers = [], []
    a, engines, _ = _audio(monkeypatch, log, timers)
    a.restart("first")
    a.restart("second")                        # two rebuilds: two old engines held
    first, second = engines[0], engines[1]
    timer_one, timer_two = [t for t in timers if t.fn == a._release_retired]
    timer_one.fire()
    assert first() is None and second() is not None
    timer_two.fire()
    assert second() is None and engines[2]() is a.engine
