# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The voice lock's model and the Claude library are not in the app (mint/core/extras.py): fetched for the people who
use them, checksum-pinned, never a half file, and the voice lock stays shut until its model is there. Offline: the
network is a fake."""
import contextlib
import dataclasses
import hashlib
import importlib.util
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import numpy as np
import pytest

from mint.core import config, extras, prefs
from mint.voice import enroll, voicelock

# conftest replaces these in every test so nothing is ever downloaded
REAL_ENSURE, REAL_FETCH, REAL_BACKGROUND = extras.ensure, extras.fetch, extras.fetch_in_background
ROOT = Path(__file__).resolve().parent.parent
DATA = bytes(range(256)) * 400


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(extras, "errors", {})
    monkeypatch.setattr(extras, "_pending", {})
    monkeypatch.setattr(extras, "_listeners", [])
    monkeypatch.setattr(extras, "_thread", None)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


@pytest.fixture
def item():
    return extras.Download("thing", "the test file", ("https://a.example.com/f", "https://b.example.com/f"),
                           hashlib.sha256(DATA).hexdigest(), len(DATA), "models/f.bin")


class Net:
    """httpx.stream. `serve[url]`: bytes, or an exception; `asked` records (url, Range)."""

    def __init__(self, monkeypatch, serve, ranges=True):
        self.serve, self.ranges, self.asked = serve, ranges, []
        monkeypatch.setattr(httpx, "stream", self.stream)

    @contextlib.contextmanager
    def stream(self, method, url, headers=None, **kw):
        wanted = (headers or {}).get("Range", "")
        self.asked.append((url, wanted))
        body = self.serve[url]
        if isinstance(body, Exception):
            raise body
        partial = bool(wanted) and self.ranges
        if partial:
            body = body[int(wanted[6:-1]):]
        yield SimpleNamespace(status_code=206 if partial else 200, raise_for_status=lambda: None,
                              iter_bytes=lambda: iter([body[i:i + 1000] for i in range(0, len(body), 1000)]))


def test_a_file_is_fetched_checked_and_put_in_place_once(item, monkeypatch):
    net = Net(monkeypatch, {item.urls[0]: DATA})
    heard = []
    assert REAL_FETCH(item, heard.append) is True
    assert item.path.read_bytes() == DATA and "one time" in heard[0]
    assert REAL_FETCH(item) is False and len(net.asked) == 1
    assert not list(item.path.parent.glob("*.part"))


def test_the_second_source_is_used_when_the_first_serves_another_file(item, monkeypatch):
    Net(monkeypatch, {item.urls[0]: b"x" * len(DATA), item.urls[1]: DATA})
    assert REAL_FETCH(item) and item.path.read_bytes() == DATA


@pytest.mark.parametrize("ranges", [True, False])
def test_a_cut_off_download_is_carried_on_or_restarted_cleanly(item, monkeypatch, ranges):
    net = Net(monkeypatch, {url: DATA[:5000] for url in item.urls}, ranges=False)
    with pytest.raises(extras.Unavailable):
        REAL_FETCH(item)
    assert not item.path.exists() and item.path.with_name("f.bin.part").stat().st_size == 5000
    net.serve, net.ranges = {url: DATA for url in item.urls}, ranges
    assert REAL_FETCH(item) and item.path.read_bytes() == DATA
    assert net.asked[-1][1] == "bytes=5000-"


def test_offline_or_wrong_bytes_leave_nothing_under_its_name_and_say_why(item, monkeypatch):
    Net(monkeypatch, {url: httpx.ConnectError("no network") for url in item.urls})
    with pytest.raises(extras.Unavailable) as failed:
        REAL_FETCH(item)
    assert "is the Mac online" in str(failed.value) and not item.path.exists()
    Net(monkeypatch, {url: b"y" * len(DATA) for url in item.urls})
    with pytest.raises(extras.Unavailable):
        REAL_FETCH(item)
    assert not item.path.exists() and not list(item.path.parent.glob("*.part"))


def test_the_background_fetch_keeps_trying_then_ends(item, monkeypatch):
    tries, arrived = [], []

    def flaky(thing, say=None):
        tries.append(thing.name)
        if len(tries) < 3:
            raise extras.Unavailable("offline")
        thing.path.parent.mkdir(exist_ok=True)
        thing.path.write_bytes(DATA)
        return True
    monkeypatch.setattr(extras, "fetch", flaky)
    monkeypatch.setattr(extras, "RETRY_AFTER", (0.01,))
    extras.on_fetched(arrived.append)
    REAL_BACKGROUND(item)
    thread = extras._thread
    thread.join(5)
    assert len(tries) == 3 and arrived == ["thing"] and extras._thread is None and not extras._pending
    REAL_BACKGROUND(item)                                      # there now: no thread
    assert extras._thread is None


def test_what_this_user_needs(monkeypatch):
    assert extras.needed() == []
    (config.PROJECT_ROOT / "voiceprint.json").write_text("{}")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-value")
    assert extras.needed() == [extras.VOICE_MODEL, extras.CLAUDE_SDK]


def test_a_new_pin_fetches_again_and_the_old_copy_stands_in_while_offline(monkeypatch):
    pack = dataclasses.replace(extras.CLAUDE_SDK, modules=("json",))
    folder = extras.folder(pack)
    folder.mkdir(parents=True)
    (folder / ".complete").write_text(json.dumps({"specs": ["anthropic==0.1"]}))
    assert extras.outdated(pack)

    def offline(p):
        raise extras.Unavailable("offline")
    monkeypatch.setattr(extras, "install", offline)
    assert REAL_ENSURE(pack) is False                          # still usable
    (folder / ".complete").write_text(json.dumps({"specs": list(pack.specs)}))
    assert not extras.outdated(pack)


def test_the_claude_pin_is_one_checked_wheel():
    (spec,) = extras.CLAUDE_SDK.specs
    assert extras.CLAUDE_SDK.pinned and spec.startswith("anthropic @ https://files.pythonhosted.org/")
    assert len(spec.split("#sha256=")[1]) == 64


def test_claude_with_no_library_and_no_internet_hands_over_to_the_backup(monkeypatch):
    from mint.agents import anthropic_provider as claude

    def offline(pack, say=None):
        raise extras.Unavailable("couldn't download the Claude add-on - is the Mac online?")
    asked = []
    monkeypatch.setattr(extras, "ensure", offline)
    monkeypatch.setattr(extras, "fetch_in_background", lambda *items: asked.extend(items))
    with pytest.raises(claude.AnthropicError) as failed:
        claude.chat("claude-haiku-4-5", "s", [{"role": "user", "content": "hi"}], [])
    assert failed.value.kind == "busy" and "online" in str(failed.value) and asked == [extras.CLAUDE_SDK]


# --- the voice lock without its model: shut, never open ----------------------------------------------------

@pytest.fixture
def no_model(tmp_path, monkeypatch):
    from mint.core import prefs
    monkeypatch.setattr(voicelock, "MODEL", tmp_path / "models" / "campplus.onnx")
    asked = []
    monkeypatch.setattr(extras, "fetch_in_background", lambda *items: asked.extend(items))
    lock = voicelock.VoiceLock(tmp_path / "voiceprint.json")
    lock.centroid = np.ones(512, np.float32) / np.sqrt(512)
    lock.templates = np.vstack([lock.centroid] * 4)
    monkeypatch.setattr(voicelock, "lock", lock)
    monkeypatch.setattr(voicelock, "plain", voicelock.VoiceLock(tmp_path / "plain.json", capture="plain"))
    monkeypatch.setattr(voicelock, "listening_plain", False)
    real = prefs.get
    monkeypatch.setattr(prefs, "get", lambda name, *a: True if name == "voice_lock" else real(name, *a))
    return SimpleNamespace(lock=lock, asked=asked)


def _speech(n=1):
    return (np.random.default_rng(n).normal(0, 0.2, 1600) * 32767).clip(-32768, 32767).astype(np.int16).tobytes()


def test_nothing_is_let_through_while_the_model_is_missing(no_model):
    audio = np.ones(16000, np.float32)
    assert no_model.lock.model_missing() and no_model.lock.score(audio) == 0.0
    assert no_model.lock.wake_verdict(audio)[0] == "no" and extras.VOICE_MODEL in no_model.asked
    gate = voicelock.Gate(no_model.lock)
    events, sent = [], b""
    for i in range(40):
        out, event = gate.feed(_speech(i) if i < 25 else bytes(3200), 0.2 if i < 25 else 0.0)
        sent += out
        events.append(event)
    assert "closed" in events and "open" not in events and not any(sent)


def test_the_gate_cannot_be_forced_open_without_the_model(no_model):
    gate = voicelock.Gate(no_model.lock)
    gate.force_open()
    assert gate.state == "idle"
    assert not any(gate.feed(_speech(), 0.2)[0])


def test_health_says_it_is_getting_the_model_and_why_it_has_not(no_model):
    health = voicelock.health()
    assert (health["state"], health["blocking"]) == ("getting", True) and "Hold to talk" in health["message"]
    extras.errors[extras.VOICE_MODEL.name] = "couldn't download it - is the Mac online?"
    assert "is the Mac online" in voicelock.health()["message"]


def test_a_call_does_not_skip_the_check_while_the_model_is_missing(no_model):
    from mint.app.session import Mint
    said = []
    me = SimpleNamespace(_gate=voicelock.Gate(no_model.lock), _in_call="Zoom", _print=said.append)
    assert Mint._wake_is_user(me) is False and "downloading" in said[0]


def test_a_damaged_model_is_thrown_away_and_fetched_again(no_model):
    voicelock.MODEL.parent.mkdir()
    voicelock.MODEL.write_bytes(b"not a model")
    assert no_model.lock.score(np.ones(16000, np.float32)) == 0.0
    assert not voicelock.MODEL.exists() and extras.VOICE_MODEL in no_model.asked


def test_training_offline_saves_nothing_and_says_so(no_model, monkeypatch):
    def offline(thing, say=None):
        say("Getting the voice lock's model")
        raise extras.Unavailable("couldn't download the voice lock's model - is the Mac online?")
    monkeypatch.setattr(extras, "fetch", offline)
    saved, hints, done = [], [], []
    monkeypatch.setattr(voicelock, "save_recordings", lambda *a, **k: saved.append(a))
    monkeypatch.setattr(enroll, "WAIT_FOR_MODEL", 0.05)
    monkeypatch.setattr(enroll, "RETRY_MODEL", 0.02)
    me = SimpleNamespace(plain=False, sentences=[], wakes=[], _update=hints.append, cancelled=False,
                         on_done=lambda ok, message: done.append((ok, message)))
    me._wait_for_model = lambda: enroll.Enroller._wait_for_model(me)
    enroll.Enroller._train(me)
    assert not saved and hints and done[0][0] is False and "online" in done[0][1]
    assert any("recordings are kept" in h for h in hints)

    tries = []

    def back_online(thing, say=None):
        tries.append(1)
        if len(tries) < 3:
            raise extras.Unavailable("offline")
    monkeypatch.setattr(extras, "fetch", back_online)
    monkeypatch.setattr(enroll, "WAIT_FOR_MODEL", 5)
    me._wait_for_model()                             # the sentences read are not lost to a moment offline
    assert len(tries) == 3


def test_an_old_voiceprint_waiting_for_the_model_keeps_the_lock_shut(no_model, monkeypatch, tmp_path):
    lock = no_model.lock
    monkeypatch.setattr(lock, "stale", True)
    monkeypatch.setattr(lock, "centroid", None)
    monkeypatch.setattr(voicelock, "lock", lock)
    monkeypatch.setattr(voicelock, "RECORDINGS", tmp_path / "recordings.npz")
    assert not voicelock.health()["blocking"]                    # nothing to rebuild from: as before, retrain
    voicelock.RECORDINGS.write_bytes(b"x")
    assert voicelock.waits_to_rebuild() and voicelock.health()["state"] == "getting" and voicelock.health()["blocking"]


@pytest.mark.parametrize("works", [True, False])
def test_the_lock_is_shut_while_the_voiceprint_is_made_anew(works, monkeypatch, tmp_path):
    """Open to everyone for that minute it was; and a rebuild that fails must not shut its owner out for good."""
    from mint.app import session
    from mint.voice import enroll
    during = []

    class Lock:
        stale, enrolled, templates, broken, centroid = True, False, None, "", None

        def model_missing(self):
            return False

        def enroll(self, *recorded, wanted=None):
            during.append((me._gate, voicelock.health()))
            if not works:
                raise ValueError("too short")
            self.stale, self.enrolled, self.templates, self.centroid = False, True, [1], [1]
            return {"consistency": 0.9}
    monkeypatch.setattr(voicelock, "lock", Lock())
    monkeypatch.setattr(voicelock, "RECORDINGS", tmp_path / "recordings.npz")
    voicelock.RECORDINGS.write_bytes(b"x")
    monkeypatch.setattr(voicelock, "load_recordings", lambda *a: ([1], [1]))
    monkeypatch.setattr(voicelock, "Gate", lambda lock: "gate")
    monkeypatch.setattr(enroll, "train_personal_wake", lambda *a: {})
    said = []
    monkeypatch.setattr(session.skills, "notify", lambda title, text: said.append(text))
    monkeypatch.setattr(prefs, "get", lambda key, *a: True if key == "voice_lock" else None)
    started = []
    monkeypatch.setattr(session.threading, "Thread",
                        lambda target, **k: SimpleNamespace(start=lambda: started.append(target)))
    me = SimpleNamespace(_gate=None, loop=None, audio=None, _wake=None, _print=lambda *_: None,
                         _warm_voice_lock=lambda: None, _tell_if_voice_lock_broken=lambda: None)
    me.refresh_voice_lock = lambda **how: session.Mint.refresh_voice_lock(me, **how)
    me.refresh_voice_lock()
    assert me._gate == "gate" and len(started) == 1
    started[0]()
    assert during[0][0] == "gate" and during[0][1]["blocking"] and "renewing" in during[0][1]["message"]
    assert me._gate == ("gate" if works else None) and len(started) == 1 and not voicelock.rebuilding
    assert len(said) == 1 and ("on again" if works else "lock is off") in said[0]
    me.refresh_voice_lock()                                  # another setting changed: not shut and tried once more
    assert len(started) == 1 and me._gate == ("gate" if works else None)


@pytest.fixture
def voice_files(monkeypatch, tmp_path):
    """The voice lock's own files in a scratch folder, and learning that takes no model."""
    from mint.voice import wake
    monkeypatch.setattr(voicelock, "RECORDINGS", tmp_path / "voice" / "enrolment.npz")
    monkeypatch.setattr(voicelock, "RECORDINGS_PLAIN", tmp_path / "voice" / "enrolment-plain.npz")
    monkeypatch.setattr(voicelock, "lock", voicelock.VoiceLock(tmp_path / "voiceprint.json"))
    monkeypatch.setattr(voicelock, "plain", voicelock.VoiceLock(tmp_path / "voiceprint-plain.json", capture="plain"))
    monkeypatch.setattr(wake.MintWake, "PERSONAL", tmp_path / "hey_mint_personal.json")
    now = SimpleNamespace(meanwhile=lambda: None)

    def learn(self, sentences, wakes):
        now.meanwhile()
        return ({"centroid": np.ones(3, np.float32), "thresholds": {1.0: 0.4}, "level": 0.1, "seconds": 20.0},
                {"seconds": 20.0, "consistency": 0.9, "thresholds": {}})
    monkeypatch.setattr(voicelock.VoiceLock, "learn", learn)
    monkeypatch.setattr(enroll, "learn_personal_wake", lambda *a: ((wake.MintWake.PERSONAL, "{}"), {}))
    now.left = lambda: sorted(p.name for p in tmp_path.rglob("*") if p.is_file())
    now.clips = [np.zeros(1600, np.float32)]
    return now


def _enroller(files, plain=False):
    said = []
    me = enroll.Enroller(on_update=lambda *a: None, on_done=lambda *a: said.append(a), on_level=None, plain=plain)
    me.sentences, me.wakes, me._wait_for_model = list(files.clips), list(files.clips), lambda: None
    return me, said


def test_training_saves_everything_at_the_end(voice_files):
    me, _ = _enroller(voice_files)
    me._train()
    assert voice_files.left() == ["enrolment.npz", "hey_mint_personal.json", "voiceprint.json"]
    assert me.step == "test" and voicelock.lock.enrolled and voicelock.VoiceLock(voicelock.lock.path).enrolled


def test_cancel_while_learning_leaves_an_earlier_voiceprint_as_it_was(voice_files):
    me, _ = _enroller(voice_files)
    me._train()
    before = voicelock.lock.path.read_text(), voicelock.lock.centroid, voicelock.RECORDINGS.read_bytes()
    again, said = _enroller(voice_files)
    voice_files.meanwhile = again.cancel
    again._train()
    assert before == (voicelock.lock.path.read_text(), voicelock.lock.centroid, voicelock.RECORDINGS.read_bytes())
    assert not said


def test_forgetting_my_voice_while_it_is_learned_sticks(voice_files):
    me, said = _enroller(voice_files)
    voice_files.meanwhile = voicelock.forget_all
    me._train()
    assert voice_files.left() == [] and not voicelock.lock.enrolled and said[0][0] is False


def test_forgetting_my_voice_while_the_sentences_are_read_sticks(voice_files):
    me, said = _enroller(voice_files)
    voicelock.forget_all()
    me._train()
    assert voice_files.left() == [] and said[0][0] is False
    later, _ = _enroller(voice_files)
    later._train()
    assert voicelock.lock.enrolled
    voicelock.forget_all()                                   # ... and while it is being tried out
    assert "forgotten" in later._summary()


def test_the_voice_lock_is_kept_when_the_wake_word_cannot_be_learned(voice_files, monkeypatch):
    def no_data(*a):
        raise FileNotFoundError("no training data for that name")
    monkeypatch.setattr(enroll, "learn_personal_wake", no_data)
    me, said = _enroller(voice_files)
    me._train()
    assert me.step == "test" and voice_files.left() == ["enrolment.npz", "voiceprint.json"] and not said


@pytest.mark.parametrize("deleted", [True, False])
def test_forgetting_my_voice_while_an_old_voiceprint_is_renewed_sticks(deleted, voice_files, monkeypatch):
    from mint.app import session
    said, started = [], []
    voicelock.save_recordings(voice_files.clips, voice_files.clips)
    voicelock.lock.stale = True
    monkeypatch.setattr(voicelock.VoiceLock, "model_missing", lambda self: False)
    monkeypatch.setattr(session.skills, "notify", lambda title, text: said.append(text))
    monkeypatch.setattr(prefs, "get", lambda key, *a: True if key == "voice_lock" else None)
    monkeypatch.setattr(session.threading, "Thread",
                        lambda target, **k: SimpleNamespace(start=lambda: started.append(target)))
    me = SimpleNamespace(_gate=None, loop=None, audio=None, _wake=None, _print=lambda *_: None,
                         _warm_voice_lock=lambda: None, _tell_if_voice_lock_broken=lambda: None)
    me.refresh_voice_lock = lambda **how: session.Mint.refresh_voice_lock(me, **how)
    me.refresh_voice_lock()
    if deleted:
        voice_files.meanwhile = voicelock.forget_all
        started[0]()
        assert voice_files.left() == [] and not voicelock.lock.enrolled and me._gate is None and not said
        return

    def could_not():
        monkeypatch.setattr(voicelock.VoiceLock, "forget", lambda self: False)
        with pytest.raises(OSError):
            voicelock.forget_all()
    voice_files.meanwhile = could_not
    started[0]()                                             # the files are still there: shut, and renewed once more
    assert me._gate is not None and len(started) == 2 and not said
    voice_files.meanwhile = lambda: None
    started[1]()
    assert voicelock.lock.enrolled and "on again" in said[0]


def test_damaged_recordings_are_no_recordings(voice_files):
    voicelock.save_recordings(voice_files.clips, voice_files.clips)
    assert len(voicelock.load_recordings()[0]) == 1
    whole = voicelock.RECORDINGS.read_bytes()
    for damaged in (whole[:len(whole) // 2], b"", b"not an archive"):
        voicelock.RECORDINGS.write_bytes(damaged)
        assert voicelock.load_recordings() is None
    voicelock.RECORDINGS.unlink()
    assert voicelock.load_recordings() is None


def test_a_renewed_lock_is_on_even_when_the_wake_word_is_not_renewed(voice_files, monkeypatch):
    from mint.app import session
    voicelock.save_recordings(voice_files.clips, voice_files.clips)
    voicelock.lock.stale = True
    said, started = [], []

    def broken(*a):
        raise ValueError("no")
    monkeypatch.setattr(enroll, "train_personal_wake", broken)
    monkeypatch.setattr(voicelock.VoiceLock, "model_missing", lambda self: False)
    monkeypatch.setattr(session.skills, "notify", lambda title, text: said.append(text))
    monkeypatch.setattr(prefs, "get", lambda key, *a: True if key == "voice_lock" else None)
    monkeypatch.setattr(session.threading, "Thread",
                        lambda target, **k: SimpleNamespace(start=lambda: started.append(target)))
    me = SimpleNamespace(_gate=None, loop=None, audio=None, _wake=None, _print=lambda *_: None,
                         _warm_voice_lock=lambda: None, _tell_if_voice_lock_broken=lambda: None)
    me.refresh_voice_lock = lambda **how: session.Mint.refresh_voice_lock(me, **how)
    me.refresh_voice_lock()
    started[0]()
    assert voicelock.lock.enrolled and me._gate is not None and len(said) == 1 and "on again" in said[0]


def test_a_renewed_wake_word_keeps_what_low_power_training_taught_it(voice_files, monkeypatch):
    from mint.app import session
    voicelock.save_recordings(voice_files.clips, voice_files.clips)
    voicelock.save_recordings(voice_files.clips, voice_files.clips * 2, voicelock.RECORDINGS_PLAIN)
    voicelock.lock.stale = True
    heard, started = [], []
    monkeypatch.setattr(enroll, "train_personal_wake", lambda wakes, sentences, wanted: heard.append((len(wakes), len(sentences))))
    monkeypatch.setattr(voicelock.VoiceLock, "model_missing", lambda self: False)
    monkeypatch.setattr(session.skills, "notify", lambda *a: None)
    monkeypatch.setattr(prefs, "get", lambda key, *a: True if key == "voice_lock" else None)
    monkeypatch.setattr(session.threading, "Thread",
                        lambda target, **k: SimpleNamespace(start=lambda: started.append(target)))
    modes = []
    me = SimpleNamespace(_gate=None, loop=None, audio=SimpleNamespace(set_mode=lambda **k: modes.append(k)), _wake=None,
                         enroller=object(), _print=lambda *_: None, _warm_voice_lock=lambda: None,
                         _tell_if_voice_lock_broken=lambda: None, _quiet_asleep_wanted=lambda on: False)
    me.refresh_voice_lock = lambda **how: session.Mint.refresh_voice_lock(me, **how)
    me.refresh_voice_lock()
    started[0]()
    assert heard == [(3, 2)] and not modes                   # (and a training that is open keeps its microphone)
    me.enroller = None
    me.refresh_voice_lock()
    assert len(modes) == 1


def test_a_new_training_is_not_overwritten_by_the_old_recordings(voice_files):
    old = voicelock.as_of(voicelock._epoch)
    me, _ = _enroller(voice_files)
    me._train()
    with pytest.raises(voicelock.Dropped):
        voicelock.lock.enroll(voice_files.clips, voice_files.clips, wanted=old)
    other = voicelock.as_of(voicelock._epoch)
    low, _ = _enroller(voice_files, plain=True)               # the low-power voiceprint leaves the usual one's work be
    low._train()
    assert other() and voicelock.plain.enrolled


def test_training_cancelled_while_it_waits_keeps_nothing(monkeypatch):
    from mint.voice import enroll
    said = []
    monkeypatch.setattr(voicelock, "save_recordings", lambda *a: said.append("saved"))
    me = SimpleNamespace(plain=False, sentences=[], wakes=[], cancelled=False, on_done=lambda *a: said.append(a))

    def cancelled_then_arrived():
        me.cancelled = True
    me._wait_for_model = cancelled_then_arrived
    enroll.Enroller._train(me)

    def cancelled_and_offline():
        raise extras.Unavailable("offline")
    me._wait_for_model = cancelled_and_offline
    enroll.Enroller._train(me)
    assert said == []


def test_a_call_with_no_model_to_be_had_asks_for_it_once(monkeypatch):
    from mint.tools import meeting_speakers, meeting_voices
    asked = []

    def none(audio):
        asked.append(1)
        raise extras.Unavailable("offline")
    monkeypatch.setattr(meeting_voices, "_embed_audio", none)
    monkeypatch.setattr(meeting_voices, "_read_span", lambda *a: np.ones(32000, np.float32))
    monkeypatch.setattr(meeting_voices, "_voiced", lambda audio: audio)
    for kind in (meeting_speakers._Embedder, meeting_speakers._RoomEmbedder):
        asked.clear()
        embed = kind.__new__(kind)
        embed.V, embed.wav, embed.frames, embed.broken, embed.failed = meeting_voices, None, 10 ** 9, False, 0
        assert [embed({"s": i, "e": i + 2}) for i in range(5)] == [None] * 5 and len(asked) == 1


def test_a_disk_error_with_the_claude_library_hands_over_too(monkeypatch):
    from mint.agents import anthropic_provider

    def full(pack, say=None):
        raise PermissionError("no")
    monkeypatch.setattr(extras, "ensure", full)
    with pytest.raises(anthropic_provider.AnthropicError) as error:
        anthropic_provider._sdk()
    assert error.value.kind == "busy"


def test_ready_is_said_only_when_the_lock_works(no_model, monkeypatch):
    from mint.app import session
    said, blocking = [], [True]
    monkeypatch.setattr(session.skills, "notify", lambda *a: said.append(a[1]))
    monkeypatch.setattr(voicelock, "health", lambda: {"blocking": blocking[0]})
    me = SimpleNamespace(_told_broken_lock=True, _gate=object(), loop=None, _print=lambda *_: None,
                         refresh_voice_lock=lambda: None)
    session.Mint._addon_fetched(me, "voice_model")
    assert not said                                             # still shut for another reason
    blocking[0] = False
    session.Mint._addon_fetched(me, "voice_model")
    assert said == ["Your voice lock is ready."]


# --- what keeps them from creeping back ---------------------------------------------------------------------

def test_the_build_leaves_them_out_and_has_a_size_budget():
    build = (ROOT / "packaging" / "build_app.sh").read_text()
    assert 'cp "$CACHE/campplus.onnx"' not in build and 'rm -rf "$SITE/anthropic"' in build
    assert "MAX_APP_MB=" in build and "MAX_DMG_MB=" in (ROOT / "packaging" / "sign_app.sh").read_text() and '"$PY" -I -B ' in build
    spec = importlib.util.spec_from_file_location("check_runtime", ROOT / "packaging" / "check_runtime.py")
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    failed, unmapped = check.check("anthropic>=1.9\n", lambda name: None, lambda name: object())
    assert failed == ["anthropic: in the app again (it is an add-on)"] and not unmapped
    assert check.check("anthropic>=1.9\n", lambda name: sys.exit(1), lambda name: None) == ([], [])
