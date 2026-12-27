# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Meeting transcripts "On this Mac": Copilot never sends the call's audio to Gemini, and says so when it can't listen."""
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's modules import macOS frameworks")

from mint.core import llm, prefs
from mint.tools import copilot as cp
from mint.tools import meeting_live
from mint.voice import local_speech

PCM = b"\1\0" * 16000


@pytest.fixture
def mac(monkeypatch, tmp_path):
    """The settings, whether the model in use is there, and what went where. No network, no audio, no real state."""
    class Mac:
        values = {"meeting_transcriber": "auto", "speech_language": "auto", "copilot": True}
        ready, speaks = False, True
        gemini, told, spawned = [], [], []
    state = Mac()
    state.values, state.gemini, state.told, state.spawned = dict(Mac.values), [], [], []
    monkeypatch.setattr(prefs, "get", lambda key: state.values.get(key))
    monkeypatch.setattr(prefs, "set", state.values.__setitem__)
    monkeypatch.setattr(local_speech, "ready", lambda *a: state.ready)
    monkeypatch.setattr(local_speech, "speaks", lambda *a: state.speaks)
    monkeypatch.setattr(local_speech, "transcribe", lambda *a, **k: {"text": "on this Mac"})
    monkeypatch.setattr(llm, "generate", lambda *a, **k: (state.gemini.append(a) or "from Gemini", "a model"))
    monkeypatch.setattr(meeting_live, "has_speech", lambda pcm: True)
    monkeypatch.setattr(cp, "_gemini_calls", cp.deque())
    monkeypatch.setattr(cp, "_tell", state.told.append)
    monkeypatch.setattr(cp, "STATE_DIR", tmp_path)
    monkeypatch.setattr(cp, "START_WAIT", 0.1)
    monkeypatch.setattr(cp.subprocess, "Popen", lambda *a, **k: state.spawned.append(a))
    from mint.tools import copilot_profile, meetings
    monkeypatch.setattr(meetings, "worker_log", lambda: tmp_path / "meeting-worker.log")
    monkeypatch.setattr(copilot_profile, "load", lambda: copilot_profile.normalize({"name": "Alex", "done": True}))
    return state


class Audio:
    failed, folder = "", "x"

    def __init__(self):
        self.syncs = 0

    def sync(self):
        self.syncs += 1

    def read(self):
        return b"", PCM

    def close(self):
        pass


class Silent:
    def __init__(self):
        self.heard = []

    def hear(self, who, text, at):
        self.heard.append((who, text))

    def idle(self, at):
        pass

    def stop(self):
        pass


@pytest.mark.parametrize("choice, ready, speaks, gemini", [
    ("local", False, True, False),               # the bug: this one went to Gemini
    ("local", True, True, False), ("local", True, False, False),
    ("auto", True, True, False), ("auto", False, True, True), ("auto", True, False, True),
    ("gemini", True, True, True), ("gemini", False, True, True)])
def test_where_the_calls_audio_goes(mac, choice, ready, speaks, gemini):
    mac.values["meeting_transcriber"], mac.ready, mac.speaks = choice, ready, speaks
    text = cp.transcribe(PCM)
    assert bool(mac.gemini) is gemini
    assert text == ("from Gemini" if gemini else "on this Mac" if ready else "")


def test_on_this_mac_stays_local_when_the_model_check_breaks(mac, monkeypatch):
    mac.values["meeting_transcriber"] = "local"
    monkeypatch.setattr(local_speech, "ready", lambda *a: 1 / 0)
    assert cp.transcribe(PCM) == "" and not mac.gemini
    assert "Settings ▸ Mint apps ▸ Dictation" in cp.no_model()


def test_turning_it_on_without_a_model_says_what_is_needed(mac):
    mac.values.update(meeting_transcriber="local", copilot=False)
    said = cp.tool({"action": "on"})
    assert said.startswith("NOT DONE") and "speech model" in said and "Settings ▸ Mint apps ▸ Dictation" in said
    assert not mac.spawned and mac.values["copilot"] is False
    assert not mac.told                          # by voice the answer itself says it


def test_the_pills_button_shows_why_it_did_not_start(mac):
    mac.values["meeting_transcriber"] = "local"
    said = cp.toggle()
    assert mac.told == [said] and "speech model" in said and not mac.spawned


@pytest.mark.parametrize("choice", ["auto", "gemini"])
def test_the_other_choices_start_as_before(mac, choice):
    mac.values["meeting_transcriber"] = choice
    cp.start()
    assert len(mac.spawned) == 1 and cp.no_model() == ""


def test_a_running_copilot_stops_and_says_why_before_it_records(mac):
    """Changed to On this Mac, or the model removed, during the call: no scratch recording, no audio sent."""
    audio, copilot = Audio(), Silent()
    loop = cp.Loop(copilot, audio, call_active=lambda: True, clock=lambda: 0.0)
    assert loop.step() and copilot.heard == [("Them", "from Gemini")] and audio.syncs == 1
    mac.gemini.clear()
    mac.values["meeting_transcriber"] = "local"
    assert not loop.step()
    assert "speech model" in loop.reason and loop.unasked and not mac.gemini and audio.syncs == 1


def test_it_waits_quietly_until_a_call_starts(mac):
    mac.values["meeting_transcriber"] = "local"
    loop = cp.Loop(Silent(), Audio(), call_active=lambda: False, clock=lambda: 0.0)
    assert loop.step() and not loop.reason and not loop.unasked


def test_a_model_that_arrives_between_two_looks_lets_nothing_through(mac, monkeypatch):
    mac.values["meeting_transcriber"] = "local"
    looks = iter([False, True, True, True])
    monkeypatch.setattr(local_speech, "ready", lambda *a: next(looks))
    assert cp.transcribe(PCM) == "" and not mac.gemini


def test_a_setting_saved_by_another_process_counts_before_the_next_clip(mac, monkeypatch):
    """Settings is another process: the worker looks at the file at every step, not only every five seconds."""
    monkeypatch.setattr(prefs, "check_file", lambda: mac.values.update(meeting_transcriber="local"))
    loop = cp.Loop(Silent(), Audio(), call_active=lambda: True, clock=lambda: 0.0)
    assert not loop.step() and not mac.gemini


def test_no_tips_card_just_before_it_quits(mac):
    mac.values["meeting_transcriber"], opened = "local", []
    loop = cp.Loop(Silent(), Audio(), call_active=lambda: True, clock=lambda: 0.0, on_call_start=lambda: opened.append(1))
    assert not loop.step() and not opened


def test_your_own_track_goes_to_gemini_neither_before_nor_after_a_change(mac):
    class Yours(Audio):
        def read(self):
            return PCM, b""
    mac.values["meeting_transcriber"], mac.ready = "local", True
    copilot = Silent()
    loop = cp.Loop(copilot, Yours(), call_active=lambda: True, clock=lambda: 0.0)
    assert loop.step() and copilot.heard == [("You", "on this Mac")]
    mac.values["meeting_transcriber"] = "gemini"
    assert loop.step() and len(copilot.heard) == 1 and not mac.gemini


def test_the_user_is_told_only_what_they_did_not_ask_for(mac):
    loop = cp.Loop(Silent(), Audio(), call_active=lambda: True, clock=lambda: 0.0)
    loop.reason = "The call ended."
    cp._say_why(loop)
    assert not mac.told
    mac.values["meeting_transcriber"] = "local"
    loop.step()
    cp._say_why(loop)
    assert mac.told == [cp.NO_MODEL]


def test_the_settings_switch_says_it_too(mac, monkeypatch):
    from mint.tools import copilot_profile
    from mint.ui import settings
    asked = []
    monkeypatch.setattr(copilot_profile, "ask_once", lambda: asked.append(1))
    settings.SettingsWindow._copilot_switched(True)
    assert not mac.told
    mac.values["meeting_transcriber"] = "local"
    settings.SettingsWindow._copilot_switched(True)
    settings.SettingsWindow._copilot_switched(False)
    assert mac.told == [cp.NO_MODEL] and len(asked) == 2


def test_a_model_that_keeps_failing_is_told_once(mac, monkeypatch):
    mac.values["meeting_transcriber"], mac.ready = "local", True
    works = []
    monkeypatch.setattr(local_speech, "transcribe", lambda *a, **k: {"text": "hello"} if works else 1 / 0)
    loop = cp.Loop(Silent(), Audio(), you_text=False)
    loop.step(), loop.step()
    assert not mac.told
    works.append(1), loop.step(), works.clear()              # one that worked in between: count again
    loop.step(), loop.step()
    assert not mac.told
    for _ in range(5):
        assert loop.step()
    assert mac.told == [cp.MODEL_FAILS] and not mac.gemini


def test_the_live_transcript_hears_of_on_this_mac_during_the_call(mac, monkeypatch):
    """In Mint Lite it is a process of its own: the choice reaches it only through the settings file."""
    mac.values["meeting_transcriber"] = "gemini"
    monkeypatch.setattr(meeting_live, "_gemini_allowed", lambda now: True)
    monkeypatch.setattr(prefs, "check_file", lambda: None)
    assert meeting_live.transcribe_pcm(PCM, "Them") == "from Gemini"
    monkeypatch.setattr(prefs, "check_file", lambda: mac.values.update(meeting_transcriber="local"))
    mac.gemini.clear()
    assert meeting_live.transcribe_pcm(PCM, "Them") == "on this Mac" and not mac.gemini


def test_silence_between_failures_does_not_hide_them(mac, monkeypatch):
    mac.values["meeting_transcriber"], mac.ready = "local", True
    monkeypatch.setattr(local_speech, "transcribe", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(meeting_live, "has_speech", lambda pcm: pcm == PCM)

    class Both(Audio):
        def read(self):
            return b"\0\0" * 16000, PCM                      # you are quiet, they talk
    loop = cp.Loop(Silent(), Both(), you_text=True)
    for _ in range(4):
        loop.step()
    assert mac.told == [cp.MODEL_FAILS]
