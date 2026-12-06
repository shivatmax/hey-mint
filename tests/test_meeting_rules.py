# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Auto-record rules per app / site (meeting_rules.py) and the Settings row model (settings_meetings.py)."""
import json
import os
import stat
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's modules import macOS frameworks")

try:
    from mint.tools import meeting_rules as mr
except ImportError:
    from mint import meeting_rules as mr
try:
    from mint.ui import settings_meetings as sm
except ImportError:
    from mint import settings_meetings as sm


def _read(path):
    with open(path) as f:
        return f.read()


@pytest.fixture(autouse=True)
def store(monkeypatch, tmp_path):
    """In-memory prefs, and the support folder in tmp_path."""
    values: dict = {}
    monkeypatch.setattr(mr.prefs, "get", lambda key: values.get(key, {"meeting_offer": True}.get(key)))
    monkeypatch.setattr(mr.prefs, "set", lambda key, value: values.__setitem__(key, value))
    monkeypatch.setattr(mr, "SUPPORT", str(tmp_path / "Support"))
    return values


# --- key_for ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("app,url,key", [
    ("Slack", None, "slack"), ("com.tinyspeck.slackmacgap", None, "slack"),
    ("Microsoft Teams", None, "teams"), ("com.microsoft.teams2", None, "teams"),
    ("zoom.us", None, "zoom"), ("us.zoom.xos", None, "zoom"),
    ("FaceTime", None, "facetime"), ("avconferenced", None, "facetime"), ("com.apple.avconferenced", None, "facetime"),
    ("WhatsApp", None, "whatsapp"), ("net.whatsapp.WhatsApp", None, "whatsapp"),
    ("Discord", None, "discord"), ("Webex", None, "webex"), ("Cisco-Systems.Spark", None, "webex"),
    ("Telegram", None, "telegram"), ("Skype", None, "skype"), ("Around", None, "around"), ("Tuple", None, "tuple"),
    ("Google Chrome", "https://meet.google.com/abc-defg-hij", "google_meet"),
    ("Safari", "https://teams.microsoft.com/l/meetup-join/x", "teams"),
    ("Google Chrome", "https://teams.live.com/meet/1", "teams"),
    ("Google Chrome", "https://us02web.zoom.us/j/123", "zoom"),
    ("Google Chrome", "https://app.slack.com/huddle/T1/C1", "slack"),
    ("Google Chrome", "https://whereby.com/room", "whereby"),
    ("Google Chrome", "https://meet.jit.si/Room", "jitsi"),
    ("Arc", "https://acme.webex.com/meet/x", "webex"),
    ("Google Chrome", "https://app.example.org/call", "other_site"),
    ("Google Chrome", None, "other_site"),
    ("Some Dialer", None, "other_app"), (None, None, "other_app"), ("", "", "other_app"),
])
def test_key_for_table(app, url, key):
    assert mr.key_for(app, url) == key


def test_custom_site_only_when_the_user_added_a_rule(store):
    assert mr.key_for("Google Chrome", "https://meet.example.com/r/1") == "other_site"
    assert mr.set_rule("meet.example.com", "auto").startswith("DONE")
    assert mr.key_for("Google Chrome", "https://meet.example.com/r/1") == "site:meet.example.com"
    assert mr.key_for("Google Chrome", "https://sub.meet.example.com/x") == "site:meet.example.com"
    assert mr.key_for("Google Chrome", "https://example.com/") == "other_site"


def test_every_contract_key_exists():
    want = {"slack", "teams", "google_meet", "zoom", "whatsapp", "facetime", "discord", "webex", "telegram",
            "skype", "gotomeeting", "ringcentral", "around", "tuple", "jitsi", "whereby", "other_app", "other_site"}
    assert want <= set(mr.KNOWN)


# --- decide -------------------------------------------------------------------------------------------------

def test_default_is_ask_like_today(store):
    assert all(mr.decide(k) == "ask" for k in mr.KNOWN)


def test_old_global_flags_back_compat(store):
    store["meeting_auto_record"] = True
    assert mr.decide("slack") == "auto"
    store["meeting_offer"] = False
    store["meeting_auto_record"] = False
    assert mr.decide("slack") == "never"
    store["meeting_auto_record"] = True
    assert mr.decide("slack") == "auto"          # old behaviour: auto-record is checked before the offer switch


def test_explicit_rule_beats_global_flags(store):
    store["meeting_auto_record"] = True
    mr.set_rule("Teams", "ask")
    assert mr.decide("teams") == "ask"
    assert mr.decide("zoom") == "auto"
    store["meeting_auto_record"] = False
    store["meeting_offer"] = False
    mr.set_rule("Zoom", "auto")
    assert mr.decide("zoom") == "auto"


def test_event_rule_beats_app_rule(store):
    mr.set_rule("Slack", "never")
    mr.add_event_rule("standup", "auto")
    assert mr.decide("slack", {"title": "Daily Standup - team"}) == "auto"
    assert mr.decide("slack", {"title": "Planning"}) == "never"
    mr.set_rule("Zoom", "auto")
    mr.add_event_rule("therapy", "never")
    assert mr.decide("zoom", {"title": "Therapy session"}) == "never"


def test_event_rule_matches_whole_words_case_insensitively(store):
    mr.add_event_rule("standup", "auto")
    assert mr.decide("zoom", {"title": "STANDUP"}) == "auto"
    assert mr.decide("zoom", {"title": "Team stand-up"}) == "ask"
    assert mr.decide("zoom", {"title": "standups review"}) == "ask"
    assert mr.decide("zoom", {"title": ""}) == "ask"
    assert mr.decide("zoom", None) == "ask"


def test_external_attendees_downgrade_auto_to_ask(store):
    mr.set_rule("Zoom", "auto")
    assert mr.decide("zoom", {"title": "Sync", "external": False}) == "auto"
    assert mr.decide("zoom", {"title": "Sync", "external": True}) == "ask"
    mr.add_event_rule("sync", "auto")
    assert mr.decide("zoom", {"title": "Sync", "external": True}) == "ask"
    mr.set_rule("Slack", "never")
    assert mr.decide("slack", {"title": "x", "external": True}) == "never"
    store["meeting_external_ask"] = False
    assert mr.decide("zoom", {"title": "Sync", "external": True}) == "auto"


def test_decide_for_ignored_app_is_never(store):
    assert mr.ignore("Spotify Helper").startswith("DONE")
    assert mr.decide_for("Spotify Helper", None)[1] == "never"
    assert mr.decide_for("Zoom", None) == ("zoom", "ask")


# --- set_rule / forget / list -------------------------------------------------------------------------------

@pytest.mark.parametrize("words,keys", [
    ("Slack", ["slack"]), ("Google Meet", ["google_meet"]), ("gmeet", ["google_meet"]), ("teams", ["teams"]),
    ("slack huddles", ["slack"]), ("zoom calls", ["zoom"]), ("Slack, Teams and Zoom", ["slack", "teams", "zoom"]),
    ("meet.google.com", ["google_meet"]), ("https://meet.example.com/x", ["site:meet.example.com"]),
])
def test_resolve_words(words, keys):
    assert mr.resolve(words) == (keys, [])


def test_set_rule_done_text_and_storage(store):
    out = mr.set_rule("Slack", "always record")
    assert out.startswith("DONE") and "Slack" in out and "automatically" in out
    assert store["meeting_rules"] == {"slack": "auto"}
    assert "never recorded" in mr.set_rule("WhatsApp", "never")
    assert "offered" in mr.set_rule("teams", "ask")
    assert store["meeting_rules"] == {"slack": "auto", "whatsapp": "never", "teams": "ask"}


def test_all_calls_sets_every_known_key(store):
    out = mr.set_rule("all calls", "never")
    assert out.startswith("DONE") and "All calls" in out
    assert set(store["meeting_rules"]) == set(mr.KNOWN)
    assert set(store["meeting_rules"].values()) == {"never"}
    assert mr.set_rule("everything", "ask").startswith("DONE")


def test_unknown_words_fail_with_suggestions_and_change_nothing(store):
    out = mr.set_rule("slak", "auto")
    assert out.startswith("FAILED") and "slack" in out and "Nothing was changed" in out
    assert "meeting_rules" not in store
    out = mr.set_rule("Slack and flurbo", "auto")
    assert out.startswith("FAILED") and "flurbo" in out
    assert "meeting_rules" not in store                      # all or nothing
    assert mr.set_rule("Slack", "sometimes").startswith("FAILED")
    assert mr.set_rule("", "auto").startswith("FAILED")


def test_forget_rule(store):
    mr.set_rule("Slack", "auto")
    assert mr.forget_rule("Slack").startswith("DONE")
    assert store["meeting_rules"] == {}
    assert mr.forget_rule("Slack").startswith("NOT DONE")
    mr.add_event_rule("standup", "auto")
    assert mr.forget_rule("standup").startswith("DONE")
    assert store["meeting_event_rules"] == []
    assert mr.forget_rule("flurbo").startswith("FAILED")


def test_rules_text_lists_everything(store):
    mr.set_rule("Slack", "auto")
    mr.set_rule("meet.example.com", "never")
    mr.add_event_rule("standup", "auto")
    text = mr.rules_text()
    assert "Slack huddles: auto" in text and "meet.example.com: never" in text
    assert '"standup" -> auto' in text and "Microsoft Teams: ask (default)" in text


# --- ignore list --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("app", ["Google Chrome", "Safari", "Arc", "Zoom", "zoom.us", "Slack", "Microsoft Teams",
                                 "FaceTime", "WhatsApp"])
def test_ignore_refuses_browsers_and_call_apps(app, store):
    out = mr.ignore(app)
    assert out.startswith("NOT DONE")
    assert "meeting_ignored_apps" not in store


def test_ignore_and_unignore_roundtrip(store):
    assert mr.ignore("Voice Recorder Pro").startswith("DONE")
    assert mr.is_ignored("Voice Recorder Pro") and mr.is_ignored("voice recorder pro helper")
    assert not mr.is_ignored("Voice")
    assert "already" in mr.ignore("voice recorder pro")
    assert store["meeting_ignored_apps"] == ["voice recorder pro"]
    assert mr.unignore("Voice Recorder Pro").startswith("DONE")
    assert not mr.is_ignored("Voice Recorder Pro")
    assert mr.unignore("Voice Recorder Pro").startswith("NOT DONE")


# --- audit --------------------------------------------------------------------------------------------------

def test_audit_file_is_private_and_readable_back(store):
    mr.audit("auto_started", "slack", "Standup", "auto")
    path = mr.audit_path()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    row = json.loads(_read(path).splitlines()[0])
    assert row["type"] == "auto_started" and row["key"] == "slack" and row["title"] == "Standup"
    mr.audit("offered", "zoom", "Sync", "ask")
    got = mr.recent_audit(5)
    assert [r["type"] for r in got] == ["offered", "auto_started"]       # newest first
    assert len(mr.recent_audit(1)) == 1


def test_audit_rotation_keeps_the_last_2000(store):
    for i in range(mr.AUDIT_MAX + 25):
        mr.audit("tick", "zoom", f"m{i}", "ask")
    lines = _read(mr.audit_path()).splitlines()
    assert len(lines) == mr.AUDIT_MAX
    assert json.loads(lines[-1])["title"] == f"m{mr.AUDIT_MAX + 24}"
    assert json.loads(lines[0])["title"] == "m25"
    assert stat.S_IMODE(os.stat(mr.audit_path()).st_mode) == 0o600


def test_audit_never_raises_and_survives_garbage(store, tmp_path):
    os.makedirs(mr.SUPPORT)
    with open(mr.audit_path(), "w") as f:
        f.write("not json\n")
    mr.audit("x", "slack", "t", "auto")
    assert [r["type"] for r in mr.recent_audit(5)] == ["x"]
    mr.SUPPORT = "/dev/null/nope"
    mr.audit("x")                                                     # no exception
    assert mr.recent_audit() == []
    assert mr.audit_text().startswith("Nothing")


def test_rule_changes_are_logged(store):
    mr.set_rule("Slack", "auto")
    assert mr.recent_audit(1)[0]["type"] == "rule_set"


# --- consent ------------------------------------------------------------------------------------------------

def test_consent_line_and_pref(store):
    assert mr.consent_line() == "Mint is taking notes for me on this call."
    store["assistant_name"] = "Juno"
    assert mr.consent_line().startswith("Juno ")
    assert mr.consent_note_wanted() is False
    store["meeting_consent_note"] = True
    assert mr.consent_note_wanted() is True


# --- tool ---------------------------------------------------------------------------------------------------

def test_tool_handlers(store):
    h = mr.HANDLERS["meeting_rules"]
    assert h({"action": "set", "target": "Slack", "mode": "auto"}).startswith("DONE")
    assert h({"action": "set", "target": "WhatsApp", "mode": "never"}).startswith("DONE")
    assert h({"action": "set", "target": "Teams", "mode": "ask"}).startswith("DONE")
    assert h({"action": "set", "target": "nonsense", "mode": "auto"}).startswith("FAILED")
    assert h({"action": "event_rule", "match": "standup", "mode": "auto"}).startswith("DONE")
    assert "Slack huddles: auto" in h({"action": "list"})
    assert h({"action": "ignore", "app": "Chrome"}).startswith("NOT DONE")
    assert h({"action": "ignore", "app": "Dictaphone"}).startswith("DONE")
    assert h({"action": "unignore", "app": "Dictaphone"}).startswith("DONE")
    assert "rule_set" in h({"action": "audit"})
    assert h({"action": "forget", "target": "Slack"}).startswith("DONE")
    assert h({"action": "bogus"}).startswith("FAILED")
    assert h({}).startswith("Recording rules")


def test_tool_declaration_and_prompt():
    decl = mr.declarations()
    assert decl[0].name == "meeting_rules"
    assert set(decl[0].parameters.properties) >= {"action", "target", "mode", "match", "app"}
    assert "set target=Slack mode=auto" in mr.PROMPT and "event_rule" in mr.PROMPT


# --- settings row model -------------------------------------------------------------------------------------

def test_settings_row_model(store):
    rows = sm.row_models()
    assert [r["key"] for r in rows][:3] == ["slack", "teams", "google_meet"]
    assert all(r["mode"] == "ask" and not r["explicit"] for r in rows)
    sm.apply_change("slack", "auto")
    assert sm.add_site("https://meet.example.com/abc", "never").startswith("DONE")
    rows = {r["key"]: r for r in sm.row_models()}
    assert rows["slack"]["mode"] == "auto" and rows["slack"]["explicit"]
    assert rows["site:meet.example.com"]["custom"] and rows["site:meet.example.com"]["mode"] == "never"
    assert rows["other_site"]["generic"]
    assert sm.mode_title("auto") == "Always record" and sm.mode_title("never") == "Never"
    assert sm.apply_change("slack", "sometimes").startswith("FAILED")
    assert sm.add_site("not a site").startswith("FAILED")
    assert sm.remove_site("meet.example.com").startswith("DONE")
    assert "site:meet.example.com" not in {r["key"] for r in sm.row_models()}


def test_settings_event_rules_and_external_switch(store):
    assert sm.event_rule_rows() == []
    sm.add_event_rule("standup")
    assert sm.event_rule_rows() == [{"match": "standup", "mode": "auto", "title": 'Title has "standup"'}]
    sm.remove_event_rule("standup")
    assert sm.event_rule_rows() == []
    assert sm.external_ask_on() is True
    sm.set_external_ask(False)
    assert sm.external_ask_on() is False
    mr.audit("offered", "zoom", "x", "ask")
    assert sm.log_lines(5)[0].startswith("Recording log")


# --- audit round 2 ------------------------------------------------------------------------------------------

def test_event_rules_most_restrictive_match_wins(store):
    mr.add_event_rule("standup", "auto")
    mr.add_event_rule("private", "never")
    assert mr.decide("zoom", {"title": "Private standup"}) == "never"
    assert mr.event_rule_for({"title": "Private standup"})["mode"] == "never"
    mr.add_event_rule("review", "ask")
    assert mr.decide("zoom", {"title": "standup review"}) == "ask"
    assert mr.decide("zoom", {"title": "standup"}) == "auto"
    assert mr.decide("zoom", {"title": "Review private"}) == "never"


@pytest.mark.parametrize("app", ["Dialpad", "Archive Utility", "Arcade", "Diagrams", "Operations Console",
                                 "Edgewater", "Braveheart", "Orionis"])
def test_apps_starting_with_browser_letters_are_not_browsers(app):
    assert not mr.is_browser(app)
    assert mr.key_for(app, None) == "other_app"


@pytest.mark.parametrize("app", ["Arc", "Dia", "Google Chrome", "com.google.Chrome", "Safari", "Brave Browser",
                                 "com.brave.Browser", "Microsoft Edge", "com.microsoft.edgemac", "Firefox",
                                 "company.thebrowser.Browser", "Opera", "Vivaldi", "Orion"])
def test_real_browsers_still_browsers(app):
    assert mr.is_browser(app)
    assert mr.key_for(app, None) == "other_site"


def test_subdomain_rule_is_its_own_rule(store):
    assert mr.set_rule("example.com", "auto").startswith("DONE")
    assert sm.add_site("a.example.com", "never").startswith("DONE")
    rules = mr._rules()
    assert rules["site:example.com"] == "auto"
    assert rules["site:a.example.com"] == "never"
    assert mr.key_for("Google Chrome", "https://a.example.com/x") == "site:a.example.com"
    assert mr.key_for("Google Chrome", "https://x.a.example.com/x") == "site:a.example.com"
    assert mr.key_for("Google Chrome", "https://b.example.com/x") == "site:example.com"
    assert mr.decide("site:a.example.com") == "never"


def test_naming_the_parent_domain_edits_the_parent(store):
    mr.set_rule("example.com", "auto")
    mr.set_rule("a.example.com", "never")
    mr.set_rule("example.com", "ask")
    assert mr._rules() == {"site:example.com": "ask", "site:a.example.com": "never"}


def test_idn_domains_are_accepted_and_stored_as_punycode(store):
    assert sm.add_site("пример.рф", "never").startswith("DONE")
    assert mr.custom_sites() == ["xn--e1afmkfd.xn--p1ai"]
    assert mr.label("site:xn--e1afmkfd.xn--p1ai") == "пример.рф"
    assert mr.key_for("Google Chrome", "https://пример.рф/call") == "site:xn--e1afmkfd.xn--p1ai"
    assert mr.key_for("Google Chrome", "https://xn--e1afmkfd.xn--p1ai/call") == "site:xn--e1afmkfd.xn--p1ai"
    assert "пример.рф" in {r["title"] for r in sm.row_models()}
    assert sm.remove_site("xn--e1afmkfd.xn--p1ai").startswith("DONE")
    assert mr.custom_sites() == []


def test_punycode_and_junk_hosts(store):
    assert sm.add_site("xn--80ak6aa92e.com", "ask").startswith("DONE")
    assert sm.add_site("bücher.example", "ask").startswith("DONE")
    assert sm.add_site("not a site").startswith("FAILED")
    assert sm.add_site("-bad-.com").startswith("FAILED")


# --- audit round: ignore must never silence a call named by an alias / meeting_caller name -------------------

@pytest.mark.parametrize("name", ["huddle", "meet", "google meet", "Slack huddle", "zoom meeting", "Huddles",
                                  "gmeet", "Microsoft Teams meeting", "ms teams", "whats app"])
def test_ignore_refuses_alias_and_caller_names(name, store):
    assert mr.ignore(name).startswith("NOT DONE")
    assert "meeting_ignored_apps" not in store


@pytest.mark.parametrize("stored", ["huddle", "meet", "google meet", "slack huddle"])
def test_stored_ignore_entry_never_silences_a_call(stored, store):
    store["meeting_ignored_apps"] = [stored]  # e.g. written before the refusal existed
    for caller in ("Slack huddle", "Google Meet", "zoom meeting", "huddle", "meet"):
        assert not mr.is_ignored(caller)
    assert mr.decide_for("Slack huddle")[1] != "never"
    assert mr.decide_for("Google Meet")[1] != "never"


def test_ignore_still_accepts_unrelated_names(store):
    assert mr.ignore("Voice Recorder Pro").startswith("DONE")
    assert mr.ignore("Dictaphone").startswith("DONE")
    assert mr.is_ignored("Voice Recorder Pro helper")


# --- audit round: the recording log must not block the main thread ---------------------------------------------

def _fake_appkit(monkeypatch):
    calls = []

    class Alert:
        @classmethod
        def alloc(cls):
            return cls()

        def init(self):
            return self

        def setMessageText_(self, t):
            pass

        def setInformativeText_(self, t):
            calls.append(("text", t))

        def addButtonWithTitle_(self, t):
            pass

        def runModal(self):
            calls.append(("runModal",))

        def beginSheetModalForWindow_completionHandler_(self, window, handler):
            calls.append(("sheet", window))

    fake = type(sys)("AppKit")
    fake.NSAlert = Alert
    monkeypatch.setitem(sys.modules, "AppKit", fake)
    return calls


class _Win:
    def __init__(self, visible=True):
        self.window = type("W", (), {"isVisible": lambda s: visible})() if visible is not None else None


def test_show_log_reads_off_main_and_presents_a_sheet_not_runmodal(monkeypatch):
    import threading
    calls = _fake_appkit(monkeypatch)
    main = threading.get_ident()
    seen = {}
    done = threading.Event()

    def read(n):
        seen["read_thread"] = threading.get_ident()
        return ["line one", "line two"]

    def on_main(fn, *args):
        seen["handoff"] = True
        fn(*args)
        done.set()

    win = _Win()
    sm.show_log(win, read=read, on_main=on_main)
    assert done.wait(5)
    assert seen["read_thread"] != main and seen["handoff"]
    assert ("sheet", win.window) in calls and ("runModal",) not in calls
    assert ("text", "line one\nline two") in calls


def test_show_log_without_a_window_uses_the_non_modal_panel(monkeypatch):
    import threading
    calls = _fake_appkit(monkeypatch)
    panels = []
    monkeypatch.setattr(sm, "_fallback_panel", panels.append)
    done = threading.Event()
    sm.show_log(_Win(visible=None), read=lambda n: ["x"], on_main=lambda fn, *a: (fn(*a), done.set()))
    assert done.wait(5)
    assert panels == ["x"] and not calls


def test_show_log_does_not_read_on_the_calling_thread(monkeypatch):
    import threading
    _fake_appkit(monkeypatch)
    release = threading.Event()
    started = threading.Event()

    def slow_read(n):
        started.set()
        release.wait(5)
        return []

    sm.show_log(_Win(), read=slow_read, on_main=lambda fn, *a: None)  # returns at once even though read blocks
    assert started.wait(5)
    release.set()
