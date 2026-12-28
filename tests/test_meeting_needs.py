# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A call Mint could not write down is not recorded (25 Dec 2026: without a Gemini key Mint recorded, showed "Writing notes..."
for two minutes and failed with "none of the audio could be transcribed"). It says what is missing: once on a call, once
when recording is turned on, and on the Meetings page as long as it is so."""
import threading
import time
import types

import pytest

from mint.app import lite_meetings
from mint.core import config, gemini_keys, prefs
from mint.tools import file_ops, meeting_needs, meetings
from mint.ui import meeting_pill
from mint.voice import local_speech

SIGNED_IN = meeting_needs._signed_in
REAL = meeting_needs.missing                    # (conftest answers "all there" for every other test)


@pytest.fixture
def mac(monkeypatch, tmp_path):
    """A Mac with nothing set up; the test adds what it needs."""
    here = types.SimpleNamespace(settings={"brain": "gemini"}, model=False, engine=True, speaks=True, signed_in=True,
                                 env=tmp_path / ".env")
    for env in gemini_keys.ENVS:
        monkeypatch.setenv(env, "x")                    # (so that what the test loads from its file is taken out again after it)
        monkeypatch.delenv(env)
    monkeypatch.setattr(config, "env_file", lambda: here.env)
    monkeypatch.setattr(config, "FROM_FILE", {})
    monkeypatch.setattr(prefs, "get", lambda key: here.settings.get(key, prefs.DEFAULTS.get(key)))
    monkeypatch.setattr(prefs, "set", lambda key, value: here.settings.__setitem__(key, value))
    monkeypatch.setattr(prefs, "update", lambda key, change: here.settings.__setitem__(key, change(here.settings.get(key))))
    monkeypatch.setattr(local_speech, "ready", lambda model_id=None: here.model)
    monkeypatch.setattr(local_speech, "engine_available", lambda: here.engine)
    monkeypatch.setattr(local_speech, "speaks", lambda language, model_id=None: here.speaks)
    monkeypatch.setattr(meeting_needs, "_signed_in", lambda brain, ask=False: here.signed_in)
    from mint.agents import agy_plan, claude_plan, codex_plan
    for plan in (agy_plan, claude_plan, codex_plan):                           # no plan's program is ever run
        monkeypatch.setattr(plan, "_status", {"at": -1e9, "data": {}, "gen": 0})
        monkeypatch.setattr(plan, "_refresh_in_background", lambda: None)
    monkeypatch.setattr(meeting_needs, "_kept", [-1e9, ""])
    monkeypatch.setattr(meeting_needs, "missing", REAL)
    return here


@pytest.mark.parametrize("key, model, brain, choice, want", [
    (False, False, "gemini", "auto", "key"),          # a new Mac: one key does both
    (True, False, "gemini", "auto", ""),
    (False, True, "gemini", "auto", "key"),           # a transcript, but nobody writes the notes
    (True, True, "gemini", "auto", ""),
    (False, False, "claude", "auto", "either"),       # Claude writes the notes, nothing hears the call
    (False, True, "claude", "auto", ""),
    (False, True, "chatgpt", "auto", ""),
    (False, True, "google", "auto", ""),
    (True, False, "gemini", "local", "model"),        # chosen: the call stays on this Mac
    (False, False, "gemini", "local", "both"),
    (False, True, "gemini", "local", "key"),
    (True, True, "gemini", "local", ""),
    (False, True, "claude", "gemini", "key"),         # chosen: Gemini writes calls down
    (True, False, "gemini", "gemini", ""),
])
def test_what_is_missing(mac, monkeypatch, key, model, brain, choice, want):
    mac.settings.update(brain=brain, meeting_transcriber=choice)
    mac.model = model
    if key:
        monkeypatch.setenv("GEMINI_API_KEY", "test-key-1")
    assert meeting_needs.missing(fresh=True) == want
    if want:
        assert meeting_needs.words(want) and len(meeting_needs.short(want)) <= 90       # (the menu bar shows 90 letters)
        assert want in meeting_pill.NEEDS


def test_a_plan_counts_only_when_it_is_signed_in_and_used_for_everything(mac):
    mac.model = True
    mac.settings["brain"] = "claude"
    assert meeting_needs.missing(fresh=True) == ""
    mac.settings["claude_for"] = "asked"
    assert meeting_needs.missing(fresh=True) == "key"
    mac.settings["claude_for"] = "everything"
    mac.signed_in = False
    assert meeting_needs.missing(fresh=True) == "signin", "set up once: signing in is the way back"
    assert "sign" in meeting_needs.words("signin").lower() and len(meeting_needs.short("signin")) <= 90
    assert "signin" in meeting_pill.NEEDS and meeting_needs.offers_key("signin")
    mac.model = False
    assert meeting_needs.missing(fresh=True) == "key"


def test_the_words_name_the_half_that_is_missing(mac):
    assert "to write the notes" in meeting_needs.words("key")
    mac.settings.update(brain="claude", meeting_transcriber="gemini")          # Claude writes the notes; Gemini was chosen to listen
    assert "to write calls down" in meeting_needs.words("key") and "the notes" not in meeting_needs.words("key")


def test_a_model_that_does_not_know_the_language_is_not_offered_as_the_way_out(mac):
    mac.settings["brain"] = "claude"
    mac.speaks = False
    assert meeting_needs.missing(fresh=True) == "key"
    mac.speaks, mac.engine = True, False
    assert meeting_needs.missing(fresh=True) == "key"
    assert not meeting_needs.offers_model("key")


def test_a_key_added_or_removed_in_settings_counts_at_once_in_a_running_lite(mac, monkeypatch):
    """Lite's environment is from when it started; Settings, another process, writes the file."""
    assert meeting_needs.missing(fresh=True) == "key"
    mac.env.write_text("OTHER=1\nexport GEMINI_API_KEY='test-key-1'\n")
    assert meeting_needs.missing(fresh=True) == ""
    config._load_dotenv()                             # (started again: from the file)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-1")
    mac.env.write_text("OTHER=1\n")
    assert meeting_needs.missing(fresh=True) == "key", "taken out in Settings"
    monkeypatch.setattr(config, "FROM_FILE", {})
    assert meeting_needs.missing(fresh=True) == "", "a key from the shell has never been in the file"


def test_no_key_is_left_for_the_tests_after_this_file():
    """The one before loads a key from its file: later tests then called Google (the network guard caught it)."""
    assert gemini_keys.keys() == []


def test_when_the_check_itself_fails_the_call_is_recorded(mac, monkeypatch):
    monkeypatch.setattr(meeting_needs, "_look", lambda: 1 / 0)
    assert meeting_needs.missing(fresh=True) == ""


@pytest.mark.parametrize("name, signed_in, signed_out", [
    ("claude", {"loggedIn": True, "authMethod": "claude.ai"}, {"loggedIn": True, "authMethod": "api_key"}),
    ("chatgpt", {"loggedIn": True, "authMethod": "chatgpt"}, {"loggedIn": False}),
    ("google", {"signed_in": True}, {"signed_in": False})])
def test_a_plan_that_could_not_be_checked_is_not_signed_out(monkeypatch, name, signed_in, signed_out):
    from mint.agents import agy_plan, claude_plan, codex_plan
    plan = {"claude": claude_plan, "chatgpt": codex_plan, "google": agy_plan}[name]
    monkeypatch.setattr(plan, "binary", lambda: "/x/app")
    for state, want in ((signed_in, True), (signed_out, False), ({"problem": "unknown"}, True)):
        monkeypatch.setattr(plan, "_cached_or_refresh", lambda assume_ok=False, s=state: s)
        assert meeting_needs._signed_in(name) is want
    monkeypatch.setattr(plan, "binary", lambda: "")
    assert meeting_needs._signed_in(name) is False


@pytest.fixture
def claude(mac, monkeypatch):
    """The voice model and the Claude plan, no key; `claude auth status` answers with claude.says."""
    from mint.agents import claude_plan
    mac.model = True
    mac.settings["brain"] = "claude"
    here = types.SimpleNamespace(plan=claude_plan, says={"loggedIn": True, "authMethod": "claude.ai"}, asked=0, slow=0.0)

    def status(fresh=False):
        if not fresh and time.monotonic() - claude_plan._status["at"] < 60 and claude_plan._status["data"]:
            return dict(claude_plan._status["data"])                            # (a recent answer is kept, as in the real one)
        here.asked += 1
        time.sleep(here.slow)
        claude_plan._status.update(at=time.monotonic(), data=dict(here.says))
        return dict(here.says)
    monkeypatch.setattr(meeting_needs, "_signed_in", SIGNED_IN)
    monkeypatch.setattr(claude_plan, "binary", lambda: "/x/claude")
    monkeypatch.setattr(claude_plan, "status", status)
    monkeypatch.setattr(claude_plan, "_refresh_in_background", lambda: None)
    monkeypatch.setattr(claude_plan, "_status", {"at": -1e9, "data": {}, "gen": 0})
    monkeypatch.setattr(claude_plan, "limited", lambda *a, **k: False)
    monkeypatch.setattr(claude_plan, "auth_paused", lambda: False)
    return here


def test_the_notes_worker_asks_the_plan_before_it_writes(claude, monkeypatch):
    """A new process knows nothing about the sign-in yet, and "unknown" goes to Gemini - which has no key: the call was
    recorded, and its notes failed every time."""
    from mint.core import llm
    monkeypatch.setattr(claude.plan, "think", lambda prompt, system="", model="": "# Sync\n\nThey met.")
    monkeypatch.setattr(llm, "generate", lambda *a, **k: pytest.fail("Gemini was asked"))
    notes, _model = meetings.write_notes(None, "[0:01] **You:** hello", {"title": "Sync"})
    assert notes.startswith("# Sync")


@pytest.mark.parametrize("job", ["live", "review"])
def test_the_other_meeting_workers_ask_the_plan_too(claude, monkeypatch, tmp_path, job):
    seen = []
    monkeypatch.setattr(meetings, "_v2_worker", lambda *a: seen.append(claude.asked) or 0)
    assert meetings._worker_main([job, str(tmp_path)]) == 0 and seen == [1]


def test_starting_asks_the_plan_for_real_an_old_answer_does_not_refuse_a_call(claude):
    claude.plan._status.update(at=-1e9, data={"loggedIn": False})             # (from before the user signed in, in a terminal)
    assert meeting_needs.missing(fresh=True, ask=True) == "" and claude.asked == 1
    claude.says = {"loggedIn": False}
    claude.plan._status["at"] = -1e9
    assert meeting_needs.missing(fresh=True, ask=True) == "signin"
    claude.says = {"loggedIn": True, "authMethod": "claude.ai"}               # signed in a moment ago, in Settings
    assert meeting_needs.missing(fresh=True, ask=True) == "", "a no is asked again, however new"


def test_a_plan_that_answers_slowly_does_not_hold_a_recording_up(claude, monkeypatch):
    monkeypatch.setattr(meeting_needs, "ASK", 0.05)
    claude.slow, claude.says = 0.6, {"loggedIn": False}
    began = time.monotonic()
    assert meeting_needs.missing(fresh=True, ask=True) == ""
    assert time.monotonic() - began < 0.5


def test_a_plan_known_to_work_and_then_signed_out_is_news_again(claude):
    assert meeting_needs.tell_once("call") and not meeting_needs.tell_once("call")
    meeting_needs.missing(fresh=True)                                          # nothing known yet: not a yes
    assert not meeting_needs.tell_once("call")
    meeting_needs.missing(fresh=True, ask=True)
    assert meeting_needs.tell_once("call")


# --- the recorder -------------------------------------------------------------------------------------------------------

def test_nothing_is_recorded_and_no_folder_is_made(mac, monkeypatch, tmp_path):
    root = tmp_path / "Meetings"
    root.mkdir()
    monkeypatch.setattr(meetings, "meetings_root", lambda: root)
    monkeypatch.setattr(meetings, "lite_owns", lambda: False)
    monkeypatch.setattr(meetings, "LITE", False)
    monkeypatch.setattr(meetings, "_rec", {})
    monkeypatch.setattr(meetings.subprocess, "Popen", lambda *a, **k: pytest.fail("the recorder was started"))
    assert meetings.start("Sync") == "Can't record yet: add a free Gemini key in Settings ▸ Mint Meetings."
    assert meetings._rec == {} and list(root.iterdir()) == []


def test_while_the_plan_is_asked_the_recording_is_starting(mac, monkeypatch):
    """The answer can take a few seconds: a Stop in between was told "nothing is being recorded", and then it recorded."""
    monkeypatch.setattr(meetings, "lite_owns", lambda: False)
    monkeypatch.setattr(meetings, "LITE", False)
    monkeypatch.setattr(meetings, "_rec", {})
    seen = []

    def missing(fresh=False, ask=False):
        seen.append((meetings.phase(), meetings.start("Again"), meetings.stop()))
        return "key"
    monkeypatch.setattr(meeting_needs, "missing", missing)
    assert meetings.start("Sync") == meeting_needs.short("key")
    phase, again, stopped = seen[0]
    assert phase == "starting" and again == "Already starting a recording." and "still starting" in stopped
    assert meetings._rec == {}


# --- on a call, in Mint Lite ----------------------------------------------------------------------------------------------

class Meetings:
    MEETING_DEBOUNCE = 0

    def __init__(self):
        self.call = {}
        self.began = 0

    def call_started(self, app):
        self.call = {"app": app, "since": len(app)}

    def call_ended(self, app_gone=True):
        self.call = {}

    def on_call(self):
        return self.call

    def is_recording(self):
        return False

    def phase(self):
        return ""

    def processing(self):
        return {}

    def last_ready(self):
        return {}

    def last_problem(self):
        return {}

    def start(self, *a, **k):
        needs = meeting_needs.missing(fresh=True, ask=True)                    # (as the real one does)
        if needs:
            return meeting_needs.short(needs)
        self.began += 1
        return "ok"


@pytest.fixture
def lite(mac, monkeypatch):
    fake = Meetings()
    service = lite_meetings.Service(meetings=fake, prefs_get=lambda key: prefs.get(key), watcher=None)
    monkeypatch.setattr(service, "refresh", lambda: None)
    monkeypatch.setattr(service, "record", service.run_start)                  # (no thread)
    monkeypatch.setattr(service.detector, "start", lambda: service.run_start(by_hand=False))
    service.fake = fake
    return service


def ring(service, app, at):
    """A call in `app` comes up, `at` seconds after the first."""
    meeting_needs._kept[0] = -1e9
    service.detector.offer(app, 1000.0 + at)


@pytest.mark.parametrize("by_itself", [False, True])
def test_a_call_that_cannot_be_recorded_shows_one_small_pop_up_and_never_records(lite, by_itself):
    prefs.set("meeting_auto_record", by_itself)
    ring(lite, "zoom.us", 0)
    assert lite.state() == {"mode": "needs", "kind": "key"}
    shown = meeting_pill.layout(lite.state())
    assert ("text", "Meetings need a Gemini key", None, meeting_pill.INK) in shown
    assert [b[2] for b in shown if b[0] == "button"] == ["set_up", "close_needs"]
    lite.actions()["close_needs"]()
    assert lite.state() is None, "and no offer to record behind it"
    lite.fake.call_ended()
    ring(lite, "Slack", 7200)
    assert lite.state() is None, "not at every call"
    assert lite.fake.began == 0


def test_a_plan_found_signed_out_at_the_start_shows_set_up_not_try_again(lite):
    """Only starting asks the plan for real: until then it counted as signed in."""
    kind = [""]
    lite.detector.needs = lambda: kind[0]

    def start(*args, **kw):
        kind[0] = "key"
        return meeting_needs.short("key")
    lite.fake.start = start
    lite.record()
    assert lite.state() == {"mode": "needs", "kind": "key"} and lite.problem is None


def watching(service, app="zoom.us", bundle="us.zoom.xos"):
    """The real detector on a call in `app`; -> (look(times), the clock, what the microphone says)."""
    zoom = {"key": bundle, "name": app, "user": {"bundle": bundle, "name": app}}
    det, clock, mic = service.detector, [1000.0], {"call": zoom}
    service.fake.is_native_call_app = lambda b: True
    service.fake.browser_bundle = lambda b: ""
    det.users = lambda: [zoom["user"]] if mic["call"] else []
    det.caller, det.clock = (lambda users: mic["call"]), (lambda: clock[0])

    def look(times=1):
        for _ in range(times):
            meeting_needs._kept[0] = -1e9
            det.step()
            clock[0] += 3
    return look, clock, mic, zoom


def test_a_call_that_ended_unrecorded_does_not_start_a_later_one_early(lite, mac):
    """It was remembered for good: Zoom touched the microphone an hour later and was recorded at once, without the 15 s wait."""
    prefs.set("meeting_auto_record", True)
    lite.fake.MEETING_DEBOUNCE = 15
    look, clock, mic, zoom = watching(lite)
    look(8)
    assert lite.detector.blocked == "us.zoom.xos"
    mic["call"] = None
    look(8)
    assert lite.detector.blocked == ""
    mac.env.write_text("GEMINI_API_KEY=test-key-1\n")
    clock[0] += 3600
    mic["call"] = zoom
    look(2)
    assert lite.fake.began == 0
    look(8)
    assert lite.fake.began == 1


def test_a_recording_stopped_by_hand_is_not_started_again_for_a_call_once_blocked(lite, mac):
    prefs.set("meeting_auto_record", True)
    look, _clock, _mic, _zoom = watching(lite)
    look(3)
    mac.env.write_text("GEMINI_API_KEY=test-key-1\n")
    lite.fake.is_recording = lambda: True                                     # (the user pressed Record before the next look)
    look(1)
    lite.fake.is_recording = lambda: False                                    # ... and Stop
    look(3)
    assert lite.fake.began == 0


def test_recording_by_itself_refused_at_the_start_is_said_once_and_tried_again_when_signed_in(lite):
    """The plan was signed out, and only starting found out."""
    prefs.set("meeting_auto_record", True)
    kind, began = [""], []
    lite.detector.needs = lite.detector.needs_for_sure = lambda: kind[0]

    def start(*args, **kw):
        began.append(kind[0])
        if len(began) == 1:
            kind[0] = "key"
            return meeting_needs.short("key")
        return "ok"
    lite.fake.start = start
    meeting_needs.tell_once("call")                                            # said at an earlier call
    look, *_ = watching(lite)
    look(3)
    assert began == [""] and lite.state() is None, "nobody pressed anything: not again"
    kind[0] = ""
    look(2)
    assert len(began) == 2


def test_the_recording_log_does_not_say_a_blocked_call_was_recorded(lite, monkeypatch):
    from mint.tools import meeting_rules
    logged = []
    monkeypatch.setattr(meeting_rules, "audit", lambda what, *a: logged.append(what))
    prefs.set("meeting_rules", {meeting_rules.key_for("zoom.us", None): "auto"})
    ring(lite, "zoom.us", 0)
    assert lite.state()["mode"] == "needs" and logged == []


def test_the_first_call_after_a_start_asks_the_plan_before_it_offers(claude, lite):
    """Nothing was known yet: it was offered, and the offer went away seconds later without a word."""
    claude.says = {"loggedIn": False}
    ring(lite, "zoom.us", 0)
    assert lite.detector.offers == [] and lite.state() == {"mode": "needs", "kind": "signin"}


def test_an_app_set_to_never_says_nothing(lite, monkeypatch):
    monkeypatch.setattr(lite.detector, "rule_for", lambda app, audit=True: "never")
    ring(lite, "zoom.us", 0)
    assert lite.state() is None and prefs.get(meeting_needs.TOLD) == []


def test_record_pressed_by_hand_always_says_why(lite):
    meeting_needs.tell_once("call")
    lite.record()
    assert lite.fake.began == 0 and lite.state() == {"mode": "needs", "kind": "key"}


def test_the_notes_of_an_earlier_meeting_are_not_hidden_when_no_call_is_on(lite):
    lite.record()
    assert lite.state()["mode"] == "needs"
    lite.fake.processing = lambda: {"/x/Sync": "transcribing"}
    assert lite.state()["mode"] == "writing"
    ring(lite, "zoom.us", 0)
    lite.record()
    assert lite.state()["mode"] == "needs", "on a call it matters now"


def test_the_pop_up_goes_with_its_call_and_when_a_key_is_added_the_call_is_offered(lite, mac):
    ring(lite, "zoom.us", 0)
    lite.fake.call_ended()
    assert lite.state() is None
    prefs.set(meeting_needs.TOLD, [])
    ring(lite, "zoom.us", 7200)
    assert lite.state()["mode"] == "needs"
    mac.env.write_text("GEMINI_API_KEY=test-key-1\n")
    meeting_needs._kept[0] = -1e9
    assert lite.state()["mode"] == "offer"
    assert prefs.get(meeting_needs.TOLD) == [], "if the key goes missing again, that is news"
    lite.record()
    assert lite.fake.began == 1


@pytest.mark.parametrize("by_itself", [False, True])
def test_a_key_added_during_the_call_is_noticed(lite, mac, by_itself):
    prefs.set("meeting_auto_record", by_itself)
    det = lite.detector
    look, *_ = watching(lite)
    look(3)
    assert lite.state()["mode"] == "needs" and lite.fake.began == 0
    mac.env.write_text("GEMINI_API_KEY=test-key-1\n")
    look(3)
    assert lite.fake.began == (1 if by_itself else 0)
    if not by_itself:
        assert det.offers == ["zoom.us"] and lite.state()["mode"] == "offer"
    look(3)
    assert lite.fake.began <= 1 and len(det.offers) == 1, "once"


def test_record_in_lites_menu_says_why(lite, monkeypatch):
    from mint.app import lite as lite_app
    fake = types.SimpleNamespace(meetings=lite, recording_seconds=lambda: None)
    lite_app.Lite.toggle_recording(fake)
    for thread in threading.enumerate():
        if thread.name in ("lite-record", "meeting-start"):
            thread.join(3)
    assert lite.fake.began == 0 and lite.state() == {"mode": "needs", "kind": "key"}


def test_the_pop_up_looks_again_by_itself_and_follows_what_is_missing():
    """With no call on, nothing else redraws it: the key was added, and it stayed."""
    pytest.importorskip("AppKit")
    state = [{"mode": "needs", "kind": "both"}]
    pill = meeting_pill.Pill(lambda: state[0], {})
    built = []
    pill._build = lambda items: built.append(items) or setattr(pill, "panel", types.SimpleNamespace(orderFrontRegardless=lambda: None, orderOut_=lambda s: None))
    pill._place = lambda *a: None
    try:
        pill.visible = True
        pill.update()
        assert pill.timer is not None
        state[0] = {"mode": "needs", "kind": "key"}
        pill.update()
        assert len(built) == 2
        state[0] = None
        pill.update()
        assert pill.timer is None
    finally:
        pill._ticking(False)


def test_no_pill_text_is_cut_off():
    AppKit = pytest.importorskip("AppKit")
    font = AppKit.NSFont.systemFontOfSize_weight_(13, AppKit.NSFontWeightMedium)
    for text in (*meeting_pill.NEEDS.values(), "On a call?", "Writing notes…"):
        label = AppKit.NSTextField.labelWithString_(text)
        label.setFont_(font)
        assert meeting_pill.text_width(text) >= label.fittingSize().width, text


def test_switched_off_nothing_of_it_is_left(lite, monkeypatch):
    """The pop-up stayed, and a call that could not be recorded was taken up at once, without the wait, after off and on."""
    lite.fake.switched_off = lambda: None
    look, *_ = watching(lite)
    look(3)
    lite.record()
    assert lite.detector.blocked and lite.state()["mode"] == "needs"
    lite.rest()
    assert lite.detector.blocked == "" and lite.state() is None
    lite.record()                                                              # (no call on)
    lite.rest()
    assert lite.state() is None


def test_set_up_opens_the_meetings_page(lite, monkeypatch):
    opened = []
    monkeypatch.setattr(file_ops, "open_settings", opened.append)
    ring(lite, "zoom.us", 0)
    lite.actions()["set_up"]()
    assert opened == ["meetings"] and lite.state() is None


# --- the full Mint: its own recorder in the notch ----------------------------------------------------------------------------

def test_the_notch_does_not_offer_and_says_it_once(mac, monkeypatch):
    from mint.app import session
    from mint.ui import island
    monkeypatch.setattr(meetings, "_rec", {})
    monkeypatch.setattr(meetings, "_call", {})
    monkeypatch.setattr(meetings, "_processing", {})
    monkeypatch.setattr(meetings, "_ready", {})
    monkeypatch.setattr(meetings, "lite_owns", lambda: False)
    monkeypatch.setattr(meetings, "record_mode", lambda app, audit=True: "ask")
    said = []
    fake = types.SimpleNamespace(ui=types.SimpleNamespace(action=said.append))
    fake._meet_state = {"key": "us.zoom.xos"}
    fake._offer_meeting_notes = lambda app: again.append(app)
    fake._meeting_needs = types.MethodType(session.Mint._meeting_needs, fake)
    again = []
    session.Mint._offer_meeting_notes(fake, "zoom.us")
    session.Mint._offer_meeting_notes(fake, "zoom.us")
    assert said == [meeting_needs.short("key")]
    session.Mint._offer_blocked_meeting(fake)
    assert again == [], "still nothing to write it down with"
    scene = island.MeetingScene.__new__(island.MeetingScene)
    scene.starting_until = scene.done_until = 0.0
    scene.done_folder, scene.dismissed_call = "", None
    monkeypatch.setattr(meetings, "last_ready", lambda: {})
    assert scene.current(1.0) == ""
    mac.env.write_text("GEMINI_API_KEY=test-key-1\n")
    meeting_needs._kept[0] = -1e9
    assert scene.current(1.0) == "offer"
    session.Mint._offer_blocked_meeting(fake)
    assert again == ["zoom.us"], "set up during the call: the same call is taken up"
    fake._meet_state = {"key": ""}
    session.Mint._offer_blocked_meeting(fake)
    fake._meet_state = {"key": "us.zoom.xos"}
    session.Mint._offer_blocked_meeting(fake)
    assert again == ["zoom.us"], "that call is over: the next one waits its 15 s like any other"


def test_the_full_mint_says_why_when_only_starting_finds_out(mac, monkeypatch):
    from mint.app import session
    from mint.ui import island
    kind, said = [""], []
    monkeypatch.setattr(meeting_needs, "missing", lambda fresh=False, ask=False: kind[0])
    monkeypatch.setattr(meetings, "_rec", {})
    monkeypatch.setattr(meetings, "lite_owns", lambda: False)
    monkeypatch.setattr(meetings, "call_started", lambda app: None)
    monkeypatch.setattr(meetings, "record_mode", lambda app, audit=True: "auto")

    def start(*args, **kw):
        kind[0] = "key"
        return meeting_needs.short("key")
    monkeypatch.setattr(meetings, "start", start)
    fake = types.SimpleNamespace(ui=types.SimpleNamespace(action=said.append), _meet_state={"key": "us.zoom.xos"})
    fake._meeting_needs = types.MethodType(session.Mint._meeting_needs, fake)
    session.Mint._offer_meeting_notes(fake, "zoom.us")
    for thread in threading.enumerate():
        if thread.name == "meeting-auto-record":
            thread.join(3)
    assert said == [meeting_needs.short("key")] and fake._meeting_blocked == ("zoom.us", "us.zoom.xos")
    shown = []
    monkeypatch.setattr(island, "_later", lambda run: run())
    scene = island.MeetingScene.__new__(island.MeetingScene)
    scene.video, scene.mic, scene.starting_until = False, True, 0.0
    monkeypatch.setattr(island, "say", shown.append)
    scene.record()
    assert shown == [meeting_needs.short("key")]


# --- Settings ---------------------------------------------------------------------------------------------------------------

@pytest.fixture
def page(monkeypatch):
    pytest.importorskip("AppKit")
    import test_settings_pages as pages
    monkeypatch.setattr(pages.settings_window.SettingsWindow, "_facts_meetings", lambda self: {"recent": []})
    return pages


from test_settings_pages import _fake_facts, fresh_prefs  # noqa: E402,F401  (their fixtures: no real settings, no real facts)


def test_the_meetings_page_says_it_as_long_as_it_is_so(page, monkeypatch):
    kind = ["key"]
    monkeypatch.setattr(meeting_needs, "missing", lambda fresh=False, ask=False: kind[0])
    monkeypatch.setattr(meeting_needs, "offers_model", lambda needs: True)
    doc = page._built(page._window(), "meetings").doc
    assert "Meetings can't be recorded yet" in page._texts(doc)
    assert {"Add Gemini key", "Get voice model"} <= set(page._titles(doc))
    kind[0] = ""
    doc = page._built(page._window(), "meetings").doc
    assert "Meetings can't be recorded yet" not in page._texts(doc)


def test_a_settings_window_just_opened_asks_the_plan(monkeypatch):
    """It is a process of its own: until it asked, a signed-out plan looked fine and the notice was missing."""
    from mint.ui import brands, settings
    asked = []
    monkeypatch.setattr(meeting_needs, "missing", lambda fresh=False, ask=False: asked.append((fresh, ask)) or "")
    monkeypatch.setattr(meetings, "list_meetings", lambda n: [])
    monkeypatch.setattr(brands, "warm", lambda names: None)
    settings.SettingsWindow._facts_meetings(types.SimpleNamespace())
    assert asked == [(True, True)]


def test_turning_recording_on_says_it_once(page, monkeypatch):
    kind, asked = ["key"], []
    monkeypatch.setattr(meeting_needs, "missing", lambda fresh=False, ask=False: kind[0])
    monkeypatch.setattr(page.settings_window.AppHelper, "callAfter", lambda f, *a: asked.append(a))
    win = page._window()
    win._auto_record_switched(True)
    assert prefs.get("meeting_auto_record") is True
    win._auto_record_switched(False)
    win._auto_record_switched(True)
    assert asked == [("key",)], "the first time only"
    kind[0] = ""
    prefs.set(meeting_needs.TOLD, [])
    win._auto_record_switched(True)
    assert len(asked) == 1


def test_switching_mint_meetings_on_says_it_and_a_page_that_is_off_does_not(page, monkeypatch):
    monkeypatch.setattr(meeting_needs, "missing", lambda fresh=False, ask=False: "key")
    monkeypatch.setattr(meeting_needs, "offers_model", lambda needs: True)
    said, flips = [], []
    win = page._window()
    monkeypatch.setattr(win, "_say_meeting_needs", lambda: said.append(1))
    real = win._switch

    def switch(view, x, y, on, handler):
        control = real(view, x, y, on, handler)
        flips.append((control, handler))
        return control
    monkeypatch.setattr(win, "_switch", switch)
    prefs.set("meetings_on", False)
    doc = page._built(win, "meetings").doc
    assert "Meetings can't be recorded yet" not in page._texts(doc), "off: nothing is meant to be recorded"
    flip = next(handler for control, handler in reversed(flips) if str(control.accessibilityLabel() or "") == "Mint Meetings")
    flip(False)
    assert said == []
    flip(True)
    assert said == [1] and prefs.get("meetings_on") is True


def test_a_calendar_rule_that_records_says_it_too(page, monkeypatch):
    from mint.ui import settings_meetings
    said, saved = [], []
    monkeypatch.setattr(settings_meetings, "add_event_rule", lambda match, mode="auto": saved.append((match, mode)) or "ok")
    win = page._window()
    monkeypatch.setattr(win, "_say_meeting_needs", lambda: said.append(1))
    for mode, times in (("ask", 0), ("never", 0), ("auto", 1)):
        assert win._event_rule("standup", mode) == "ok" and len(said) == times
    assert saved == [("standup", "ask"), ("standup", "never"), ("standup", "auto")]


def test_the_buttons_lead_to_what_is_missing(page, monkeypatch):
    win = page._window()
    went = []
    monkeypatch.setattr(win, "select", went.append)
    monkeypatch.setattr(win, "_add_meeting_key", lambda: went.append("key"))
    monkeypatch.setattr(meeting_needs, "offers_model", lambda needs: needs != "signin")
    for needs, titles in (("key", ["Add Gemini key", "Get voice model"]), ("model", ["Get voice model"]),
                          ("both", ["Get voice model", "Add Gemini key"]),
                          ("signin", ["Sign in", "Add Gemini key"]), ("either", ["Get voice model", "Add Gemini key"])):
        buttons = win._need_buttons(needs)
        assert [b[0] for b in buttons] == titles
        assert [b[3] for b in buttons] == [True] + [False] * (len(buttons) - 1)
    for button in buttons:
        button[2]()
    assert went == ["speech", "key"]


def test_a_key_that_is_not_used_writes_no_notes(mac, monkeypatch):
    """"Mint runs on": This Mac, with a key still saved: a call was recorded, and its notes could never be written."""
    from mint.core import local_brain
    monkeypatch.setattr(local_brain, "supported", lambda: True)
    monkeypatch.setenv(gemini_keys.ENVS[0], "a-key-for-a-test-0000000")
    mac.model = True
    assert meeting_needs.missing(fresh=True) == ""
    mac.settings["runs_on"] = "mac"
    assert meeting_needs.missing(fresh=True) == "key" and "without Gemini" in meeting_needs.short("key") \
        and "add a" not in meeting_needs.words("key") and not meeting_needs.offers_key("key")
    mac.settings["brain"] = "claude"
    assert meeting_needs.missing(fresh=True) == ""


def test_what_is_missing_is_named_though_gemini_is_left_out(mac, monkeypatch):
    from mint.core import local_brain
    monkeypatch.setattr(local_brain, "supported", lambda: True)
    monkeypatch.setenv(gemini_keys.ENVS[0], "a-key-for-a-test-0000000")
    mac.settings.update(runs_on="mac", brain="claude")
    # the plan writes the notes: it is about who listens to the call
    assert "small model" not in meeting_needs.words("key") and "Transcribe with" in meeting_needs.words("key")
    assert "voice model" in meeting_needs.words("either") and "Gemini key" not in meeting_needs.words("either") + meeting_needs.short("either")
    mac.settings["brain"] = "gemini"
    assert "voice model" in meeting_needs.words("both")
