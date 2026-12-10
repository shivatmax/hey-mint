# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Meeting detection, the small recorder and auto-end (Dec 2026).

A meeting is offered only for a native call app on the mic, or a browser while one of its tabs is a meeting site -
never voice assistants / dictation / recorders - and only after the mic was held MEETING_DEBOUNCE seconds. CALL_APPS
(where Mint steps aside) is unchanged. A recording ends by itself once the call is gone for meeting_end_grace
seconds. Notes use llm.think.
"""
import threading
import types

import pytest

try:
    from mint.app import session
    from mint.core import llm, prefs
    from mint.tools import meetings
except ImportError:                                  # the flat source tree
    from mint import llm, meetings, prefs, session


def user(bundle, name="x"):
    return {"pid": 1, "bundle": bundle, "name": name}


ALL_RUNNING = {"com.google.Chrome", "com.apple.Safari", "com.brave.Browser"}


def caller(users, table=None, running=ALL_RUNNING, outputs=()):
    return meetings.meeting_caller(users, tabs=tabs_of(table or {}), running=set(running), outputs=set(outputs))


def tabs_of(table):
    return lambda name: table.get(name, ("", ""))


MEET = ("Google Meet", "Weekly sync")


# --- what counts as a meeting ------------------------------------------------------------------

@pytest.mark.parametrize("bundle", ["us.zoom.xos", "com.microsoft.teams2", "com.apple.FaceTime",
                                    "com.tinyspeck.slackmacgap", "com.hnc.Discord", "com.cisco.webexmeetingsapp",
                                    "net.whatsapp.WhatsApp", "ru.keepcoder.Telegram", "com.skype.skype",
                                    "com.logmein.GoToMeeting", "com.ringcentral.glip"])
def test_native_call_apps_are_meetings(bundle):
    found = caller([user(bundle)], outputs={bundle})
    assert found and found["key"]


def test_browser_only_with_a_meeting_tab():
    chrome = user("com.google.Chrome.helper")
    assert caller([chrome], {"Google Chrome": ("", "")}) is None
    found = caller([chrome], {"Google Chrome": MEET})
    assert found and found["name"] == "Google Meet"
    safari = user("com.apple.WebKit.WebContent")
    assert caller([safari], {"Safari": MEET})
    assert caller([safari], {"Google Chrome": MEET}) is None


@pytest.mark.parametrize("bundle", ["com.openai.chat", "com.openai.atlas", "com.openai.atlas.web", "com.anthropic.claudefordesktop",
                                    "ai.perplexity.comet", "com.electron.wispr-flow", "com.superwhisper.mac",
                                    "com.goodsnooze.MacWhisper", "com.raycast.macos", "com.apple.assistant_service",
                                    "com.apple.SpeechRecognitionCore", "com.loom.desktop", "com.obsproject.obs-studio",
                                    "com.apple.QuickTimePlayerX", "com.apple.VoiceMemos"])
def test_voice_assistants_dictation_and_recorders_never(bundle):
    # even if some tab elsewhere happens to be a meeting
    assert caller([user(bundle)], {"Google Chrome": MEET, "Safari": MEET}, outputs={bundle}) is None


def test_chatgpt_tab_in_chrome_is_not_a_meeting():
    # Chrome holds the mic for a ChatGPT voice chat: its tabs are not meeting sites
    assert caller([user("com.google.Chrome.helper")], {"Google Chrome": ("", "ChatGPT")}) is None
    assert not meetings.MEETING_SITES.search("https://chatgpt.com/c/abc")
    assert not meetings.MEETING_SITES.search("https://claude.ai/new")
    assert not meetings.MEETING_SITES.search("https://gemini.google.com/app")
    assert meetings.MEETING_SITES.search("https://meet.google.com/abc-defg-hij")
    assert meetings.MEETING_SITES.search("https://app.slack.com/huddle/T1/C2")


def test_stepping_aside_list_is_unchanged():
    for bundle in ("com.google.Chrome.helper", "com.apple.Safari", "us.zoom.xos", "com.loom.desktop",
                   "com.obsproject.obs-studio", "com.apple.VoiceMemos", "com.apple.QuickTimePlayerX",
                   "org.mozilla.firefox"):
        assert session._is_call_app(bundle, [])
    assert not session._is_call_app("com.openai.chat", [])
    assert session._is_call_app("com.example.extra", ["com.example."])
    assert len(session.CALL_APPS) == 26


def test_browser_tabs_are_cached(monkeypatch):
    reads = []
    monkeypatch.setattr(meetings, "_read_tabs", lambda name: reads.append(name) or [("https://meet.google.com/abc-defg-hij", "x")])
    meetings._tab_cache.clear()
    assert meetings.meeting_tab("Google Chrome")[0] == "Google Meet"
    assert meetings.meeting_tab("Google Chrome")[0] == "Google Meet"
    assert reads == ["Google Chrome"]


# --- debounce and the offer / auto-record ---------------------------------------------------------

def bare_session():
    mint = object.__new__(session.Mint)
    mint.ui = types.SimpleNamespace(action=lambda text: None)
    return mint


def test_debounce_offers_only_after_the_mic_was_held():
    mint = bare_session()
    zoom = {"key": "us.zoom.xos", "name": "zoom.us", "user": user("us.zoom.xos", "zoom.us")}
    d = meetings.MEETING_DEBOUNCE
    assert mint._meeting_watch_step(zoom, 100.0) == ""
    assert mint._meeting_watch_step(zoom, 100.0 + d - 1) == ""
    assert mint._meeting_watch_step(zoom, 100.0 + d) != ""
    assert mint._meeting_watch_step(zoom, 100.0 + d + 5) == ""          # once per call
    assert mint._meeting_watch_step(None, 200.0) == ""                    # brief gap: still the same call
    assert mint._meeting_watch_step(zoom, 205.0) == ""
    assert mint._meeting_watch_step(None, 300.0) == ""
    assert mint._meeting_watch_step(None, 340.0) == ""                    # gone 30 s: the call is over
    assert mint._meeting_watch_step(zoom, 350.0) == ""                    # a new call starts its own debounce
    assert mint._meeting_watch_step(zoom, 350.0 + d) != ""


def test_a_short_mic_use_is_never_offered():
    mint = bare_session()
    zoom = {"key": "k", "name": "Zoom", "user": user("us.zoom.xos", "Zoom")}
    assert mint._meeting_watch_step(zoom, 10.0) == ""
    assert mint._meeting_watch_step(None, 12.0) == ""
    assert mint._meeting_watch_step(None, 50.0) == ""


def patch_prefs(monkeypatch, **values):
    real = prefs.get
    monkeypatch.setattr(prefs, "get", lambda key: values[key] if key in values else real(key))


def test_auto_record_starts_recording(monkeypatch):
    started = threading.Event()
    monkeypatch.setattr(meetings, "start", lambda *a, **k: started.set() or "Recording")
    monkeypatch.setattr(meetings, "call_started", lambda app: None)
    monkeypatch.setattr(meetings, "is_recording", lambda: False)
    monkeypatch.setattr(meetings, "phase", lambda: "")
    patch_prefs(monkeypatch, meeting_auto_record=True, meeting_offer=True)
    bare_session()._offer_meeting_notes("Zoom")
    assert started.wait(2)


def test_offer_only_when_auto_record_is_off(monkeypatch):
    started, told = threading.Event(), []
    monkeypatch.setattr(meetings, "start", lambda *a, **k: started.set() or "Recording")
    monkeypatch.setattr(meetings, "call_started", lambda app: None)
    monkeypatch.setattr(meetings, "is_recording", lambda: False)
    monkeypatch.setattr(meetings, "phase", lambda: "")
    patch_prefs(monkeypatch, meeting_auto_record=False, meeting_offer=True)
    mint = bare_session()
    mint.ui = types.SimpleNamespace(action=told.append)
    mint._offer_meeting_notes("Zoom")
    assert told and not started.wait(0.2)
    patch_prefs(monkeypatch, meeting_auto_record=False, meeting_offer=False)
    told.clear()
    mint._meeting_offered = -1e9
    mint._offer_meeting_notes("Zoom")
    assert not told


# --- auto-end after the grace -------------------------------------------------------------------------

class Eof:
    """rec["eof"]: wait() returns False (a poll went by) `polls` times, then True."""

    def __init__(self, polls):
        self.polls = polls

    def wait(self, timeout):
        self.polls -= 1
        return self.polls < 0


def run_watch(monkeypatch, states, grace=45, step=5):
    clock = {"t": 1000.0}
    monkeypatch.setattr(meetings.time, "time", lambda: clock["t"])
    feed = iter(states)

    def active(pid, state=None):
        clock["t"] += step
        return next(feed)
    monkeypatch.setattr(meetings, "_call_active", active)
    monkeypatch.setattr(meetings, "end_grace", lambda: grace)
    stopped = []
    monkeypatch.setattr(meetings, "_stop", lambda rec, reason="": stopped.append(reason) or "Stopped 'x'")
    monkeypatch.setattr(meetings, "_notify", lambda text: None)
    rec = {"proc": types.SimpleNamespace(pid=7, poll=lambda: None), "eof": Eof(len(states)), "title": "x"}
    monkeypatch.setattr(meetings, "_rec", rec)
    meetings._watch_call(rec)
    return stopped


def test_recording_ends_after_the_grace(monkeypatch):
    # 2 active polls, then silence: stops at the first poll >= 45 s after the last active one
    stopped = run_watch(monkeypatch, [True, True] + [False] * 12)
    assert stopped == ["the call ended"]


def test_not_stopped_before_the_grace_or_if_the_call_returns(monkeypatch):
    assert run_watch(monkeypatch, [True] + [False] * 8) == []                 # 40 s quiet < 45 s
    assert run_watch(monkeypatch, [True] + [False] * 5 + [True] + [False] * 8) == []


def test_in_person_recording_is_never_auto_stopped(monkeypatch):
    assert run_watch(monkeypatch, [False] * 40) == []


def test_unreadable_status_does_not_count_as_quiet(monkeypatch):
    assert run_watch(monkeypatch, [True] + [None] * 30) == []


def test_end_grace_pref(monkeypatch):
    patch_prefs(monkeypatch, meeting_end_grace=90)
    assert meetings.end_grace() == 90
    patch_prefs(monkeypatch, meeting_end_grace=0)
    assert meetings.end_grace() == 5


def test_call_active_needs_a_meeting_tab_for_browsers(monkeypatch):
    info = {"call_likely": False, "browser_on_mic": True, "audio_output_users": []}
    monkeypatch.setattr(meetings, "_recorder_json", lambda *a, **k: info)
    monkeypatch.setattr(meetings, "_running_bundles", lambda: {"com.google.Chrome"})
    monkeypatch.setattr(meetings, "meeting_tabs", lambda name, ttl=0: [])
    assert meetings._call_active(1) is False                                    # ChatGPT voice in a tab
    monkeypatch.setattr(meetings, "meeting_tabs", lambda name, ttl=0: [MEET])
    assert meetings._call_active(1) is True
    assert meetings._call_active.__name__ == "_call_active"
    info.update(browser_on_mic=False, audio_output_users=["com.google.Chrome.helper"])
    assert meetings._call_active(1) is True                                     # muted: the call's sound, tab still live
    info.update(audio_output_users=[], call_likely=True)
    assert meetings._call_active(1) is True


# --- the recorder capsule ------------------------------------------------------------------------------

def test_recorder_view_and_show(monkeypatch):
    monkeypatch.setattr(meetings, "is_recording", lambda: True)
    monkeypatch.setattr(meetings, "elapsed", lambda: 65.0)
    meetings.set_recorder_view("hidden")
    assert meetings.recorder_view() == "hidden"
    assert "showing" in meetings.show_recorder()
    assert meetings.recorder_view() == "full"
    meetings.set_recorder_view("bogus")
    assert meetings.recorder_view() == "full"
    monkeypatch.setattr(meetings, "is_recording", lambda: False)
    monkeypatch.setattr(meetings, "phase", lambda: "")
    assert "No meeting" in meetings.show_recorder()


# --- notes on the user's Claude plan ---------------------------------------------------------------------

def test_write_notes_uses_think(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "think", lambda prompt, models=None, **k: calls.append((models, k)) or ("# Notes\n", "claude-x"))
    text, _model = meetings.write_notes(None, "[0:01] You: hi", {"title": "T", "seconds": 60})
    assert text == "# Notes\n"
    assert calls[0][0] == meetings.NOTES_MODELS and calls[0][1]["kind"] == "meeting notes"


def test_names_are_never_asked_of_a_model_from_the_words_alone(monkeypatch):
    """A name put on a voice from the words ("Sam, can you ...?") went to the wrong voice: names now come from
    evidence (meeting_speakers), and the Gemini prompt never asks for one."""
    assert not hasattr(meetings, "_name_speakers")
    assert "Never put a person's name" in meetings._OTHERS_PROMPT
    assert "addressed by name" not in meetings._OTHERS_PROMPT


# --- notes structure, ready announcement, resume ----------------------------------------------------------

def test_notes_prompt_structure():
    prompt = meetings._NOTES
    for heading in ("## Summary", "## Decisions", "## Action items", "## Open questions", "## Key points"):
        assert heading in prompt
    assert "2-3 short lines" in prompt and "names" in prompt
    assert prompt.index("## Decisions") < prompt.index("## Action items") < prompt.index("## Key points")


def test_summary_line_and_announce(monkeypatch):
    notes = "# T\n**Date:** x\n\n## Summary\nWe agreed to ship Friday.\nMore.\n\n## Decisions\n- a"
    assert meetings._summary_line(notes) == "We agreed to ship Friday."
    sent = []
    try:
        from mint.tools import everyday as skills
    except ImportError:
        from mint import skills
    monkeypatch.setattr(skills, "notify", lambda title, message="": sent.append((title, message)))
    meetings._announce_ready({"folder": "/tmp/x", "title": "Design sync"}, notes)
    assert sent == [("Notes ready: Design sync", "We agreed to ship Friday.")]
    assert meetings.last_ready()["folder"] == "/tmp/x"


def test_resume_pending_picks_up_a_recording_cut_short(monkeypatch, tmp_path):
    import json
    import os
    folder = tmp_path / "2026-12-01 10.00 Design sync"
    folder.mkdir()
    (folder / "meta.json").write_text(json.dumps({"title": "Design sync", "status": "recording"}))
    (folder / "you.wav").write_bytes(b"\0" * 100_000)
    old = 1_700_000_000
    for p in folder.iterdir():
        os.utime(p, (old, old))
    monkeypatch.setattr(meetings, "meetings_root", lambda: tmp_path)
    monkeypatch.setattr(meetings, "_recorder_folders", lambda: set())
    taken = []
    monkeypatch.setattr(meetings, "_resume", lambda todo: taken.extend(todo))
    monkeypatch.setattr(meetings, "sweep_audio", lambda *a, **k: [])
    assert meetings.resume_pending() == [folder.name]
    meetings._processing.clear()


# --- audit round 1 ------------------------------------------------------------------------------------

def _active_world(monkeypatch, info, tab):
    clock = {"t": 5000.0}
    monkeypatch.setattr(meetings.time, "time", lambda: clock["t"])
    monkeypatch.setattr(meetings, "_recorder_json", lambda *a, **k: info)
    monkeypatch.setattr(meetings, "_running_bundles", lambda: {"com.google.Chrome"})
    monkeypatch.setattr(meetings, "meeting_tabs", lambda name, ttl=0: tab["now"] if isinstance(tab["now"], list)
                        else [tab["now"]])
    return clock


def test_finished_call_tab_with_music_does_not_keep_recording(monkeypatch):
    """1: a left/ended meeting page next to a playing video is not an active call."""
    info = {"call_likely": False, "browser_on_mic": False, "audio_output_users": ["com.google.Chrome.helper"]}
    tab = {"now": ("Google Meet", "You left the meeting")}
    _active_world(monkeypatch, info, tab)
    state = {}
    assert meetings._call_active(1, state) is False
    tab["now"] = ("Zoom", "Meeting ended - Zoom")
    assert meetings._call_active(1, state) is False
    info.update(browser_on_mic=True)
    assert meetings._call_active(1, state) is True
    info.update(browser_on_mic=False, audio_output_users=["us.zoom.xos"])      # a native app playing sound still counts
    assert meetings._call_active(1, {}) is True


def test_muted_in_a_browser_call_stays_active_for_a_while(monkeypatch):
    """Round 2: the browser lets go of the mic while muted but the call's sound plays: still the call, for 20 min."""
    info = {"call_likely": False, "browser_on_mic": True, "audio_output_users": ["com.google.Chrome.helper"]}
    tab = {"now": ("Google Meet", "Weekly sync - Meet")}
    clock = _active_world(monkeypatch, info, tab)
    state = {}
    assert meetings._call_active(1, state) is True                 # on the mic
    info.update(browser_on_mic=False)
    clock["t"] += 5 * 60
    assert meetings._call_active(1, state) is True                 # muted 5 min, sound plays
    clock["t"] += 25 * 60
    assert meetings._call_active(1, state) is False                # 25 min with no mic: a forgotten tab + video


def test_every_meeting_tab_counts_not_just_the_first(monkeypatch):
    """Round 3: a left-meeting tab first and a live one second, muted with sound: the call is still on."""
    info = {"call_likely": False, "browser_on_mic": False, "audio_output_users": ["com.google.Chrome.helper"]}
    tab = {"now": [("Google Meet", "You left the meeting"), ("Google Meet", "Meet - abc-defg-hij")]}
    _active_world(monkeypatch, info, tab)
    assert meetings._call_active(1, {}) is True
    tab["now"] = [("Google Meet", "You left the meeting"), ("Zoom", "Meeting ended")]
    assert meetings._call_active(1, {}) is False


def test_meeting_tabs_lists_every_tab(monkeypatch):
    reads = [("https://meet.google.com/aaa-bbbb-ccc", "You left the meeting"),
             ("https://meet.google.com/ddd-eeee-fff", "Meet - live")]
    monkeypatch.setattr(meetings, "_read_tabs", lambda name: reads)
    meetings._tab_cache.clear()
    assert [t for _s, t in meetings.meeting_tabs("Google Chrome")] == ["You left the meeting", "Meet - live"]


def test_browser_helpers_map_exactly():
    """2: canary / other apps' web views are not "Google Chrome" / "Safari"."""
    assert meetings.browser_name("com.google.Chrome.helper") == "Google Chrome"
    assert meetings.browser_name("com.google.Chrome.helper.Renderer") == "Google Chrome"
    assert meetings.browser_name("com.google.Chrome.canary.helper") == ""
    assert meetings.browser_name("com.google.Chrome.app.kjgfgldnnfoeklkmfkjfagphfepbbdan") == ""
    assert meetings.browser_name("com.apple.Safari") == "Safari"


def test_browser_not_running_is_never_asked():
    """2: no tab read (osascript would launch the browser) unless that exact app runs; WebKit needs Safari."""
    asked = []

    def tabs(name):
        asked.append(name)
        return MEET
    chrome = user("com.google.Chrome.helper")
    assert meetings.meeting_caller([chrome], tabs=tabs, running=set(), outputs=set()) is None
    webview = user("com.apple.WebKit.WebContent")
    assert meetings.meeting_caller([webview], tabs=tabs, running={"com.google.Chrome"}, outputs=set()) is None
    assert asked == []
    assert meetings.meeting_caller([webview], tabs=tabs, running={"com.apple.Safari"}, outputs=set())
    assert asked == ["Safari"]


@pytest.mark.parametrize("bundle", ["com.tinyspeck.slackmacgap.helper", "ru.keepcoder.Telegram", "net.whatsapp.WhatsApp",
                                    "com.hnc.Discord.helper"])
def test_chat_apps_need_sound_to_be_a_call(bundle):
    """3: a voice note / clip (mic only) is not a call; two-way audio is."""
    assert caller([user(bundle)]) is None
    assert caller([user(bundle)], outputs={"someone.else"}) is None
    assert caller([user(bundle)], outputs={bundle})
    assert caller([user("us.zoom.xos")])          # a pure call app needs no proof


def test_meeting_check_does_not_stall_the_poll(monkeypatch):
    """4: a slow tab read runs off the loop: the poll gets the last known answer at once."""
    gate = threading.Event()
    monkeypatch.setattr(session, "_meeting_caller", lambda users: gate.wait(5) and None)
    mint = bare_session()
    import time as _t
    t0 = _t.monotonic()
    result = mint._meeting_poll([user("com.google.Chrome.helper")], t0)
    assert result is None and _t.monotonic() - t0 < 1.0
    gate.set()


def test_notes_model_label_is_honest(monkeypatch):
    """5: no claim of Claude when Gemini may have answered."""
    monkeypatch.setattr(llm, "think", lambda *a, **k: ("# N\n", "gemini-3.5-flash"))
    _text, model = meetings.write_notes(None, "x", {"title": "T", "seconds": 60})
    assert model == "gemini-3.5-flash"          # what really answered, not a guess


def test_facetime_agrees_in_python_and_swift():
    """6: avconferenced is a meeting app for the recorder too."""
    import re
    from pathlib import Path
    assert meetings.is_native_call_app("com.apple.avconferenced")
    assert any("com.apple.avconferenced".startswith(b) for b in meetings.MEETING_BUNDLES)
    swift = next((p for p in (Path(__file__).resolve().parents[1] / "launcher/recorder/main.swift",
                              Path(__file__).resolve().parents[3] / "jarvis/launcher/recorder/main.swift") if p.exists()), None)
    if swift is not None:
        assert re.search(r'"com\.apple\.avconferenced":\s*"FaceTime"', swift.read_text())


def test_a_cached_meeting_answer_is_dropped_when_the_mic_user_changes():
    """Low audit item (5 Dec): the answer for Zoom must not be served for 3 s after Chrome took the mic instead."""
    zoom, chrome = [user("us.zoom.xos")], [dict(user("com.google.Chrome.helper"), pid=2)]
    found = {"key": "us.zoom", "name": "Zoom", "user": zoom[0]}
    asked = meetings.mic_set(zoom)
    assert meetings.answer_for(found, asked, zoom) is found
    assert meetings.answer_for(found, asked, chrome) is None
    assert meetings.answer_for(found, asked, zoom + chrome) is None
    assert meetings.answer_for(None, asked, zoom) is None


def test_the_recorder_counts_chat_apps_only_with_sound_like_python():
    """Low audit item (5 Dec): Swift's call_likely mirrors meetings.CHAT_APPS (a voice note holds the mic alone)."""
    import pathlib
    import re
    path = next((p for p in (pathlib.Path(__file__).resolve().parents[i] / "launcher/recorder/main.swift"
                             for i in range(1, 5)) if p.exists()), None)
    if path is None:
        pytest.skip("the recorder source isn't next to the tests")
    src = path.read_text()
    swift = set(re.findall(r'"([^"]+)"', src.split("let chatApps", 1)[1].split("= [", 1)[1].split("]", 1)[0]))
    assert swift == set(meetings.CHAT_APPS)
    assert "chatPrefix(user.bundleID)" in src and 'out["call_likely"] = callApp != nil' in src
