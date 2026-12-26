# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""settings.json with two writers and a damaged file."""
import fcntl
import json
import os
import subprocess
import sys
import threading
import time

import pytest

from mint.core import prefs


@pytest.fixture
def fresh_prefs(monkeypatch, tmp_path):
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    monkeypatch.setattr(prefs, "_listeners", [])
    monkeypatch.setattr(prefs, "_damaged", False, raising=False)
    return prefs


def test_saving_keeps_what_another_process_just_wrote(fresh_prefs):
    prefs.set("theme", "blue")
    seen = []
    prefs.on_change(lambda k, v: seen.append((k, v)))
    other = json.loads(prefs.PATH.read_text())              # Mint Lite, or a hand edit, writes
    other["user_name"] = "Alex"
    prefs.PATH.write_text(json.dumps(other))
    stamp = prefs.PATH.stat().st_mtime + 1
    os.utime(prefs.PATH, (stamp, stamp))
    worker = threading.Thread(target=prefs.set, args=("face", False))     # before the 2 s poll saw it; off the
    worker.start()                                                          # main thread listeners run at once
    worker.join(5)
    stored = json.loads(prefs.PATH.read_text())
    assert (stored["user_name"], stored["theme"], stored["face"]) == ("Alex", "blue", False)
    assert ("user_name", "Alex") in seen and ("face", False) in seen


@pytest.mark.parametrize("damage", [b'{"user_name": "Alex",', b"\xff\xfe\x00garbage", b"[1, 2]"])
def test_a_damaged_file_is_kept_before_it_is_written_over(fresh_prefs, damage):
    prefs.PATH.write_bytes(damage)
    assert prefs.get("theme") == "mint"
    prefs.set("theme", "rose")
    assert json.loads(prefs.PATH.read_text())["theme"] == "rose"
    assert prefs.PATH.with_name("settings.json.damaged").read_bytes() == damage


# --- Settings ▸ Permissions & Privacy (issue 15) ------------------------------------------------------------------

def _storage_page(monkeypatch):
    AppKit = pytest.importorskip("AppKit")
    from mint.ui import settings
    AppKit.NSApplication.sharedApplication()
    settings._FACTS_CACHE.clear()
    monkeypatch.setattr(settings.AppHelper, "callAfter", lambda *a: None)
    monkeypatch.setattr(settings.AppHelper, "callLater", lambda *a: None)
    win = settings.SettingsWindow({})
    win.target = settings._SettingsTarget.alloc().initWithOwner_(win)
    win.page_key = "storage"

    def build():
        column = settings._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 560, 10))
        started = time.monotonic()
        win._build_page(column, 560)
        took, seen, todo = time.monotonic() - started, [], [column]
        while todo:
            view = todo.pop()
            todo.extend(view.subviews())
            if isinstance(view, AppKit.NSTextField):
                seen.append(str(view.stringValue()))
        return took, seen
    return win, build


def test_permissions_page_draws_at_once_and_says_checking(fresh_prefs, monkeypatch):
    from mint.core import permissions
    release = threading.Event()

    def stuck(kind, asked=(), wait=0.0):
        release.wait(30)
        return "allowed"
    monkeypatch.setattr(permissions, "status", stuck)
    monkeypatch.setattr(permissions, "_inflight", {})
    monkeypatch.setattr(permissions, "_last_status", {})
    win, build = _storage_page(monkeypatch)
    try:
        build()                                    # the first build also pays for AppKit's own start
        took, seen = build()
        from mint.ui import settings
        assert took < settings.LOAD_WAIT + 0.25, took
        assert "Microphone" in seen and "Automation" in seen and "Checking…" in seen
        assert "Not allowed" not in seen
    finally:
        release.set()
        for thread in list(permissions._inflight.values()):      # they write the shared last answers
            thread.join(5)


def test_a_permission_check_that_hangs_reads_checking_not_refused(fresh_prefs, monkeypatch):
    from mint.core import permissions
    release = threading.Event()

    def status(kind, asked=(), wait=0.0):
        if kind == "automation":
            release.wait(30)
        return "allowed"
    monkeypatch.setattr(permissions, "status", status)
    monkeypatch.setattr(permissions, "_inflight", {})
    monkeypatch.setattr(permissions, "_last_status", {})
    win, build = _storage_page(monkeypatch)
    try:
        build()
        win._jobs["perms_all"]["done"].wait(5)
        _, seen = build()
        assert "7 of 8 allowed" in seen and "Checking…" in seen
        assert "Not allowed" not in seen and "1 to allow" not in seen
        assert permissions.missing_important({"screen": permissions.CHECKING}) == []
    finally:
        release.set()


def test_first_run_window_never_waits_for_the_screen_probe(monkeypatch):
    """The welcome window reads the permissions on the main thread once a second."""
    from mint.core import permissions
    from mint.ui import onboarding
    waits = []
    monkeypatch.setattr(permissions, "status", lambda kind, asked=(), wait=2.0: waits.append(wait) or "allowed")
    window = type("W", (), {"asked": set()})()
    onboarding.Onboarding._status(window, "screen")
    assert waits == [0.0]


@pytest.mark.parametrize("key, value", [("reply_language", "Swahili"), ("follow_up_seconds", 10)])
def test_a_popup_shows_the_value_in_effect_even_off_its_list(fresh_prefs, monkeypatch, key, value):
    AppKit = pytest.importorskip("AppKit")
    from mint.ui import settings
    prefs.set(key, value)                  # by voice ("always answer in Swahili") or a hand edit
    win, _ = _storage_page(monkeypatch)
    options = settings.LANGUAGES if key == "reply_language" else settings.FOLLOW_UP
    view = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 400, 40))
    popup = win._popup(view, key, options, 0, 0, 250)
    assert str(value) in str(popup.titleOfSelectedItem())
    win._changed(popup)                    # choosing what is shown changes nothing
    assert prefs.get(key) == value


def test_an_open_window_redraws_when_something_else_changes_a_switch(fresh_prefs, monkeypatch):
    AppKit = pytest.importorskip("AppKit")
    from mint.ui import settings
    win, _ = _storage_page(monkeypatch)
    monkeypatch.setattr(settings.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    column = settings._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 560, 10))
    page = settings._Page(win, column, 560)
    page.section("x")
    switch = win._row_switch(page, "ui_sounds", "Little sounds")
    redrawn = []
    win.window = type("W", (), {"isVisible": lambda self: True})()
    win.refresh = lambda keep_scroll=False: redrawn.append(1)
    win._watch_prefs()
    switch.setState_(1)
    win._changed(switch)                           # the user's own click: nothing to redraw
    told = threading.Event()                       # the click reaches listeners on a worker: let it get there first
    prefs.on_change(lambda k, v: k == "told" and told.set())
    prefs._notify([("told", True)])
    assert told.wait(5)
    prefs._tell([("ui_sounds", True)])
    assert redrawn == []
    worker = threading.Thread(target=prefs.set, args=("ui_sounds", False))      # by voice
    worker.start()
    worker.join(5)
    assert redrawn == [1]


HOLD = """
import fcntl, json, sys, time
path = sys.argv[1]
handle = open(path + ".lock", "w")
fcntl.flock(handle, fcntl.LOCK_EX)
data = json.load(open(path))
print("held", flush=True)
time.sleep(0.1)
data["user_name"] = "Alex"
open(path, "w").write(json.dumps(data))
"""


def test_two_processes_saving_at_once_lose_nothing(fresh_prefs):
    prefs.set("theme", "blue")
    other = subprocess.Popen([sys.executable, "-c", HOLD, str(prefs.PATH)], stdout=subprocess.PIPE, text=True)
    assert other.stdout.readline().strip() == "held"       # it has read, not yet written
    prefs.set("face", False)
    other.wait(10)
    stored = json.loads(prefs.PATH.read_text())
    assert (stored["user_name"], stored["face"], stored["theme"]) == ("Alex", False, "blue")


def test_a_stuck_or_impossible_lock_never_stops_a_save(fresh_prefs, monkeypatch):
    prefs.set("theme", "blue")
    with open(str(prefs.PATH) + ".lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        started = time.monotonic()
        prefs.set("theme", "rose")
        assert time.monotonic() - started < 1.0
    prefs.PATH.with_name("settings.json.lock").unlink()
    prefs.PATH.with_name("settings.json.lock").mkdir()          # can't be opened
    prefs.set("theme", "mono")
    assert json.loads(prefs.PATH.read_text())["theme"] == "mono"


def test_a_click_never_waits_long_for_the_screen_probe(monkeypatch):
    """The notch's Set up chip asks on the main thread."""
    from mint.core import permissions
    from mint.screen import vision
    release = threading.Event()
    monkeypatch.setattr(vision, "sees_other_apps", lambda: release.wait(20))
    monkeypatch.setattr(permissions.Quartz, "CGPreflightScreenCaptureAccess", lambda: True)
    monkeypatch.setitem(permissions._blind_seen, "at", -1e9)
    monkeypatch.setitem(permissions._blind_job, "thread", None)
    try:
        started = time.monotonic()
        permissions.status("screen")
        assert time.monotonic() - started < 1.0
    finally:
        release.set()
        permissions._blind_job["thread"].join(5)


def test_a_key_pasted_in_settings_goes_to_the_file_read_at_start(monkeypatch, tmp_path, _private_env_file):
    """Settings ▸ Telegram ▸ bot token: saved where the next start looks, not beside the code."""
    pytest.importorskip("AppKit")
    from mint.agents import catalog
    from mint.app import telegram
    from mint.core import config
    from mint.ui import settings

    assert _private_env_file == config.PROJECT_ROOT / ".env"         # what config loads at start
    wrong = []
    monkeypatch.setattr(catalog, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(settings, "_write_env", lambda *a: wrong.append(a), raising=False)
    monkeypatch.setattr(telegram, "refresh", lambda: None)
    monkeypatch.setenv(telegram.TOKEN_ENV, "old")

    class Fake:
        def __getattr__(self, name):
            return Fake()

        def __call__(self, *a):
            return self

        def stringValue(self):
            return " 123:test-token "

        def runModal(self):
            return 1

    class Kit:
        NSAlertFirstButtonReturn = 1
        NSAlert = NSSecureTextField = Fake()

        @staticmethod
        def NSMakeRect(*a):
            return a

    monkeypatch.setattr(settings, "AppKit", Kit)

    class Window:
        def refresh(self):
            pass

    settings.SettingsWindow.__dict__["_change_key"](Window(), telegram.TOKEN_ENV, "Telegram bot")
    assert not wrong
    assert (tmp_path / ".env").read_text() == f"{telegram.TOKEN_ENV}=123:test-token\n"
    assert os.environ[telegram.TOKEN_ENV] == "123:test-token"


def test_add_a_site_says_why_nothing_was_added(monkeypatch):
    """Meetings ▸ Add a site…: a word that is not a site used to vanish without a sign."""
    pytest.importorskip("AppKit")
    from mint.ui import settings, settings_meetings, settings_models

    said, redrawn, press = [], [], []
    monkeypatch.setattr(settings_models, "_confirm", lambda title, text="", only_ok=False: said.append(title))

    class Card:
        def addSubview_(self, view):
            view.setStringValue_("not a site")

    class Page:
        def row(self, *a, **k):
            return Card(), 0, 0, 40

    class Window:
        def _button(self, card, title, x, y, w, action):
            press.append(action)

        def refresh(self, **k):
            redrawn.append(k)

    settings.SettingsWindow.__dict__["_entry_row"](Window(), Page(), "Add a site…", "meet.example.com", "Add",
                                                   settings_meetings.add_site)
    press[0]()
    assert said == ["Type a site like meet.example.com."]
    assert not redrawn                                  # what was typed stays to be corrected


@pytest.mark.parametrize("answer", ["login page", "cut off"])
@pytest.mark.parametrize("check", ["_verify_key", "_verify_jev_key"])
def test_a_hotel_wifi_page_does_not_leave_the_key_check_hanging(monkeypatch, check, answer):
    """The welcome window said "Checking the key…" for ever: the check raised on an answer that wasn't the
    service's (a Wi-Fi sign-in page, a dropped reply) and the key was not saved."""
    pytest.importorskip("AppKit")
    import http.client
    import io
    import urllib.request

    from mint.ui import onboarding

    class Reply(io.BytesIO):
        def read(self, *a):
            if answer == "cut off":
                raise http.client.IncompleteRead(b"")
            return b"<html>Sign in to the Wi-Fi</html>"

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: Reply())
    verdict, words = getattr(onboarding, check)("x" * 30)
    assert verdict == "offline" and words


def test_the_jev_key_added_or_removed_in_settings_counts_at_once(monkeypatch, tmp_path):
    """Jev keeps the key it first saw: a key added in Settings ▸ API keys did nothing until a restart, and a
    removed one went on being used."""
    pytest.importorskip("AppKit")
    from mint.agents import catalog
    from mint.core import jev
    from mint.ui import settings, settings_models

    monkeypatch.setattr(catalog, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setenv("TYPESAFE_API_KEY", "")
    monkeypatch.setattr(jev, "_key", "")                                  # looked once, found none

    class Fake:
        def __getattr__(self, name):
            return Fake()

        def __call__(self, *a):
            return self

        def stringValue(self):
            return "test-key-0123456789"

        def runModal(self):
            return 1

    class Kit:
        NSAlertFirstButtonReturn = 1
        NSAlert = Fake()

    class Window:
        def refresh(self, **k):
            pass

    monkeypatch.setattr(settings_models, "AppKit", Kit)
    monkeypatch.setattr(settings_models, "_secure_field", Fake)
    settings_models._ask_key(Window(), "TYPESAFE_API_KEY", "TypeSafe (Jev)")
    assert jev._api_key() == "test-key-0123456789"
    monkeypatch.setattr(settings, "AppKit", Kit)
    settings.SettingsWindow.__dict__["_remove_key"](Window(), "TYPESAFE_API_KEY", "TypeSafe (Jev)")
    assert jev._api_key() is None
