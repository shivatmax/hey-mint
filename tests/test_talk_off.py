# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
""""Notch and chat" off (settings "assistant_on"): the full Mint never loads, Settings opens on its own, Mint Lite looks after the
rest, and every place that offers something the voice does says so instead. No window, no microphone, no network."""
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("AppKit")
from test_menubar import Bar, make_lite, pref, row, scratch, titles  # noqa: F401
from test_settings_pages import _built, _fake_facts, _press, _texts, _titles, _views, _window, fresh_prefs  # noqa: F401

from mint.app import desk, ear, lite, lite_client, power, upkeep
from mint.core import prefs
from mint.ui import menubar
from mint.ui import settings as settings_window

ROOT = Path(__file__).resolve().parents[1]


def test_it_is_on_unless_somebody_switched_it_off(fresh_prefs):
    assert prefs.DEFAULTS["assistant_on"] is True and prefs.assistant()
    prefs.set("assistant_on", False)
    assert not prefs.assistant()
    assert json.loads(prefs.PATH.read_text())["assistant_on"] is False         # (on disk at once: the launcher reads it there)


# --- the launcher -------------------------------------------------------------------------------------------------------

@pytest.mark.skipif(not shutil.which("swiftc"), reason="no Swift compiler")
def test_what_the_launcher_starts(tmp_path):
    (tmp_path / "main.swift").write_text("""
for talk in [true, false] {
    for reason in ["launch", "settings", "console", "talk", "wake", "say", "files", "automation", "restart", "hover"] {
        print(talk, reason, Start.plan(talk: talk, reason: reason))
    }
}
""")
    done = subprocess.run(["swiftc", "-Onone", str(ROOT / "launcher/ear/Start.swift"), str(tmp_path / "main.swift"), "-o",
                           str(tmp_path / "plan")], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    got = [line.split() for line in subprocess.run([tmp_path / "plan"], capture_output=True, text=True).stdout.splitlines()]
    assert len(got) == 20
    for talk, reason, start in got:
        assert start == ("mint" if talk == "true" else "settings" if reason in ("settings", "console", "talk") else "nothing"), reason


def test_the_launcher_and_python_agree():
    main = (ROOT / "launcher/ear/main.swift").read_text()
    assert int(re.search(r"let switchedCode: Int32 = (\d+)", main)[1]) == power.SWITCHED_CODE
    codes = {power.SWITCHED_CODE, power.RESTART_CODE, ear.UNLOADED, lite.EXIT_ALREADY_RUNNING, 0}
    assert len(codes) == 5, "each code says one thing"
    assert '"mint.app.desk"' in main
    assert 'read()["assistant_on"] as? Bool ?? true' in (ROOT / "launcher/ear/Listener.swift").read_text()


def test_no_listener_while_it_is_off():
    main = (ROOT / "launcher/ear/main.swift").read_text()
    listen = main.split("    func listen() {")[1]
    assert listen.lstrip().startswith("if !Settings.talk() { rest(); return }")
    rest = main.split("    func rest() {")[1].split("\n    }\n")[0]
    assert "stopListener()" in rest and "ui.hide()" in rest and "FileWatcher(" in rest


# --- Settings on its own ------------------------------------------------------------------------------------------------

@pytest.fixture
def table(monkeypatch, scratch):
    """A Desk that notes how it would end instead of ending."""
    me = desk.Desk()
    me.ended = []
    monkeypatch.setattr(me, "leave", me.ended.append)
    me.shown = True
    monkeypatch.setattr(me, "any_window", lambda: me.shown)
    monkeypatch.setattr(desk, "at_work", lambda: "")
    return me


def test_it_goes_soon_after_its_window_is_closed(table):
    assert not table.look(100.0)
    table.shown = False
    assert not table.look(102.0) and not table.look(102.0 + desk.LINGER - 1) and table.ended == []
    assert table.look(102.0 + desk.LINGER) and table.ended == [ear.UNLOADED]


def test_opened_again_it_stays(table):
    table.shown = False
    table.look(100.0)
    table.shown = True
    assert not table.look(100.0 + desk.LINGER + 5)
    table.shown = False
    assert not table.look(140.0), "the wait starts over"


def test_it_does_not_cut_off_what_is_under_way(table, monkeypatch):
    table.shown = False
    busy = ["an update"]
    monkeypatch.setattr(desk, "at_work", lambda: busy[0])
    assert not table.look(100.0) and not table.look(900.0)
    busy[0] = ""
    assert not table.look(901.0), "a moment to read what it says"
    assert table.look(901.0 + desk.LINGER)


def test_it_does_not_wait_for_ever(table, monkeypatch):
    """A sign-in nobody finishes in the browser: Settings was closed long ago."""
    table.shown = False
    monkeypatch.setattr(desk, "at_work", lambda: "Settings is finishing something")
    assert not table.look(100.0) and not table.look(100.0 + desk.MOST - 1)
    assert table.look(100.0 + desk.MOST + 1)


def test_switching_on_waits_for_a_download_but_not_long(table, monkeypatch, fresh_prefs):
    prefs.set("assistant_on", True)
    busy = ["a speech model is downloading"]
    monkeypatch.setattr(desk, "at_work", lambda: busy[0])
    table.hand_over(100.0)
    table.look(110.0)
    assert table.ended == []
    busy[0] = ""
    table.look(112.0)
    assert table.ended == [power.SWITCHED_CODE]
    table.ended.clear()
    table.wanted_since, busy[0] = 0.0, "a speech model is downloading"
    table.hand_over(200.0)
    table.look(200.0 + desk.HAND_OVER + 1)
    assert table.ended == [], "700 MB take longer than that"
    table.look(200.0 + desk.DOWNLOAD + 1)
    assert table.ended == [power.SWITCHED_CODE], "the switch is not dead"
    table.ended.clear()
    table.wanted_since, busy[0] = 0.0, desk.FINISHING           # (a sign-in nobody finishes)
    table.hand_over(200.0)
    table.look(200.0 + desk.HAND_OVER + 1)
    assert table.ended == [power.SWITCHED_CODE]


def test_closed_while_it_waits_it_still_starts_mint(table, monkeypatch, fresh_prefs):
    table.shown = False
    monkeypatch.setattr(desk, "at_work", lambda: "a speech model is downloading")
    table.look(100.0)
    prefs.set("assistant_on", True)
    table.hand_over(200.0)
    table.look(100.0 + desk.MOST + 1)
    assert table.ended == [power.SWITCHED_CODE], "not to rest: it was switched on"


def test_the_page_says_what_mint_waits_for(table, monkeypatch, fresh_prefs):
    """Switched on during a download nothing happened for minutes, and nothing said why."""
    monkeypatch.setattr(desk, "at_work", lambda: "a speech model is downloading")
    prefs.set("assistant_on", False)
    drawn = []
    table.window = SimpleNamespace(refresh=lambda keep_scroll=False: drawn.append(table.starts_after()))
    assert table.starts_after() == ""
    prefs.set("assistant_on", True)
    table.hand_over(100.0)
    table.look(102.0)
    assert drawn == ["a speech model is downloading"], "drawn again once"
    win = _window()
    win.actions = {"starts_after": table.starts_after, "start_now": table.start_now}
    page = _built(win, "clipboard").doc
    assert "Mint starts as soon as this is finished: a speech model is downloading." in _texts(page)
    assert "Start now" in _titles(page)
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: None)
    win._act("start_now")
    assert table.ended == [power.SWITCHED_CODE]
    prefs.set("assistant_on", False)
    assert table.starts_after() == "", "switched back"
    assert not any("starts as soon" in w for w in _texts(_built(win, "clipboard").doc))


def test_switched_back_while_it_waits_nothing_is_asked(table, monkeypatch, fresh_prefs):
    """Mint hasn't started yet: nothing stops, and Settings doesn't close."""
    monkeypatch.setattr(settings_window.AppKit, "NSAlert", None)
    win = _window()
    win.actions = {"starts_after": table.starts_after}
    prefs.set("assistant_on", True)
    win._talk_switched(False)
    assert not prefs.assistant()


def test_a_page_reading_its_facts_is_nothing_to_wait_for(monkeypatch):
    for name in ("mint.app.updater", "mint.voice.local_speech", "mint.tools.mint_apps", "mint.core.extras"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    done = threading.Event()
    reads = threading.Thread(target=done.wait, name="settings-read-general", daemon=True)
    reads.start()
    try:
        assert desk.at_work() == ""
    finally:
        done.set()
        reads.join(5)


def test_leaving_passes_on_the_update(monkeypatch, scratch):
    from mint.app import updater
    ended = []
    monkeypatch.setattr(updater, "asked_for", lambda: 1.0)
    monkeypatch.setattr(desk.os, "_exit", ended.append)
    monkeypatch.setattr(desk.logging, "shutdown", lambda: None)
    upkeep.stamp().touch()
    desk.Desk().leave(75)
    assert ended == [75] and upkeep.due(upkeep.IDLE)


@pytest.fixture
def alone(monkeypatch, tmp_path):
    """The updater as Settings on its own has it: a packaged app, nothing found yet, its waiter driven by the test."""
    from mint.app import updater
    monkeypatch.setattr(updater, "STATE_FILE", tmp_path / "update.json")
    for name, value in {"running_app": lambda: tmp_path, "packaged": lambda app: (True, ""), "current_version": lambda app=None: "1.0.0",
                        "_ensure_waiter": lambda: None, "_requested": 0.0, "_offer": None, "_staged": None, "_failures": 0, "_next_try": 0.0,
                        "_installing": False, "_worker": None, "_state": {"status": "idle", "detail": "", "progress": 0.0}}.items():
        monkeypatch.setattr(updater, name, value)

    def offline(_channel):
        raise OSError("no internet")
    monkeypatch.setattr(updater, "fetch_release", offline)
    return updater


def test_asked_for_while_offline_it_is_not_forgotten(alone, scratch, monkeypatch):
    """ "I'll keep trying", it said - and with its window closed nobody did."""
    assert "keep trying" in alone.request()
    assert alone.at_it()
    monkeypatch.setattr(alone, "_next_try", 0.0)
    assert alone._tick() == "retry" and not alone.at_it(), "offline for hours, it holds nothing in the memory"
    assert alone.asked_for()
    upkeep.stamp().touch()
    assert not upkeep.due(upkeep.IDLE)
    desk.Desk.pass_on()
    assert upkeep.due(upkeep.IDLE), "the next quiet moment"
    monkeypatch.setattr(alone, "_requested", 0.0)
    alone._resume_request()
    assert alone.requested(), "and the full Mint carries on with it too"


def test_nothing_is_passed_on_that_nobody_asked_for(alone, scratch):
    upkeep.stamp().touch()
    desk.Desk.pass_on()
    assert not upkeep.due(upkeep.IDLE)


def _ready(alone, monkeypatch, tmp_path):
    staged = tmp_path / "9.9.9" / "Hey Mint.app"
    staged.mkdir(parents=True)
    for name, value in {"_staged": staged, "_offer": {"version": "9.9.9", "notes": ""}, "verify": lambda *a: {}, "CACHE": tmp_path / "cache",
                        "_trash": lambda *a: None, "_relaunch": lambda *a: None, "_quit": lambda seconds: None}.items():
        monkeypatch.setattr(alone, name, value)


def test_switching_on_never_cuts_off_a_new_mint_going_in(alone, monkeypatch, tmp_path, scratch, fresh_prefs):
    """Ended with the switch's code in these seconds, the launcher went on with the old Mint and the new one never opened."""
    _ready(alone, monkeypatch, tmp_path)
    prefs.set("assistant_on", True)
    me = desk.Desk()
    ended, during = [], []
    monkeypatch.setattr(me, "leave", ended.append)
    monkeypatch.setattr(me, "any_window", lambda: False)

    def press_everything():
        me.start_now()
        me.hand_over(100.0)
        me.look(100.0 + desk.DOWNLOAD + desk.MOST + 1)
        during.append(list(ended))
    monkeypatch.setattr(alone, "_swap", lambda new, app: press_everything() or tmp_path / "old")
    alone.install_now()
    press_everything()                                          # it is in, and quits in a moment
    assert during == [[], []] and desk.at_work()
    monkeypatch.setattr(alone, "_put_in_at", time.monotonic() - alone.PUTTING_IN - 1)
    me.start_now()
    assert ended == [power.SWITCHED_CODE], "a quit that never came doesn't hold it for ever"


def test_switching_off_waits_for_a_new_mint_going_in(alone, monkeypatch):
    left = []
    monkeypatch.setattr(power, "can_restart", lambda: True)
    monkeypatch.setattr(power, "_quitting", threading.Event())
    monkeypatch.setattr(power, "_stop_everything", lambda: left.append("stopped") or [])
    monkeypatch.setattr(power, "_grace", lambda _s: None)
    monkeypatch.setattr(power.logging, "shutdown", lambda: None)
    monkeypatch.setattr(power.os, "_exit", left.append)
    from PyObjCTools import AppHelper

    def saved(save):                                            # (nobody is told that this process ends)
        with contextlib.suppress(ImportError):
            save()
    monkeypatch.setattr(AppHelper, "callAfter", saved)
    monkeypatch.setitem(sys.modules, "AppKit", None)
    monkeypatch.setattr(alone, "_installing", True)
    monkeypatch.setattr(alone, "_put_in_at", time.monotonic())
    assert "update" in power.restart("switched off", code=power.SWITCHED_CODE)
    time.sleep(0.7)
    assert left == [] and not power._quitting.is_set(), "the updater's own quit still works"
    monkeypatch.setattr(alone, "_installing", False)            # it failed: then the switch counts
    end = time.monotonic() + 5
    while len(left) < 2 and time.monotonic() < end:
        time.sleep(0.05)
    assert left == ["stopped", power.SWITCHED_CODE]


def test_an_install_that_fails_does_not_go_on_for_ever(alone, monkeypatch, tmp_path):
    staged = tmp_path / "9.9.9" / "Hey Mint.app"
    staged.mkdir(parents=True)
    monkeypatch.setattr(alone, "_staged", staged)
    monkeypatch.setattr(alone, "_offer", {"version": "9.9.9", "notes": ""})
    monkeypatch.setattr(alone, "verify", lambda *a: {})

    def denied(*_a):
        raise alone.UpdateError("macOS didn't let Hey Mint replace itself")
    monkeypatch.setattr(alone, "_swap", denied)
    with pytest.raises(alone.UpdateError):
        alone.install_now()
    assert alone.progress()["status"] == "error" and "replace itself" in alone.progress()["detail"] and not alone.at_it()


def test_an_update_somebody_asked_for_waits_for_mint_lite(monkeypatch):
    from mint.app import updater
    monkeypatch.setattr(lite_client, "request", lambda command, timeout=2.0, **kw: {"ok": True, "what": "dictating or recording"})
    assert updater._others_busy() == "dictating or recording"
    monkeypatch.setattr(lite_client, "request", lambda command, timeout=2.0, **kw: {"ok": False, "error": "gone"})
    assert updater._others_busy() == "", "a Lite that is gone doesn't hold an update back"


def test_what_counts_as_under_way(monkeypatch):
    for name in ("mint.app.updater", "mint.voice.local_speech", "mint.tools.mint_apps", "mint.core.extras"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    assert desk.at_work() == ""
    monkeypatch.setitem(sys.modules, "mint.tools.mint_apps", SimpleNamespace(working={"peek": 0.4}))
    assert "Mint app" in desk.at_work()
    monkeypatch.setitem(sys.modules, "mint.app.updater", SimpleNamespace(at_it=lambda: True))
    assert "update" in desk.at_work()
    monkeypatch.setitem(sys.modules, "mint.tools.mint_apps", SimpleNamespace(working={}))
    monkeypatch.setitem(sys.modules, "mint.app.updater", SimpleNamespace(at_it=lambda: False))
    assert desk.at_work() == ""
    done = threading.Event()
    waits = threading.Thread(target=done.wait, name="claude-sign-in", daemon=True)
    waits.start()
    try:
        assert desk.at_work()
    finally:
        done.set()
        waits.join(5)


def test_at_work_reads_names_that_exist():
    """It looks into modules only when they are loaded: a renamed name would show up at the worst moment."""
    from mint.app import updater
    from mint.core import extras
    from mint.tools import mint_apps
    from mint.voice import local_speech
    assert updater.at_it() is False
    assert not any(local_speech.downloading(key) for key in list(local_speech._jobs))
    assert not mint_apps.working and not extras._pending


@pytest.fixture
def at_once(monkeypatch):
    from PyObjCTools import AppHelper
    monkeypatch.setattr(AppHelper, "callAfter", lambda call, *args: call(*args))
    monkeypatch.setattr(AppHelper, "callLater", lambda _s, call, *args: call(*args))
    monkeypatch.setattr(prefs, "_notify", prefs._tell)


def _elsewhere(**values):
    """Another process (Mint Lite, a hand edit) writes the settings."""
    now = json.loads(prefs.PATH.read_text()) if prefs.PATH.exists() else {}
    prefs.PATH.write_text(json.dumps({**now, **values}))
    os.utime(prefs.PATH, (time.time() + 5 + len(values), time.time() + 5 + len(values)))


def test_switched_on_it_hands_over_to_mint(table, at_once, fresh_prefs):
    prefs.set("assistant_on", False)
    prefs.on_change(table.changed)
    prefs.set("mic", False)
    assert table.ended == []
    prefs.set("assistant_on", True)
    assert table.ended == [power.SWITCHED_CODE]


def test_switched_on_from_the_menu_bar_while_settings_is_open(table, at_once, fresh_prefs):
    prefs.set("assistant_on", False)
    prefs.on_change(table.changed)
    _elsewhere(assistant_on=True)
    table.look(100.0)
    assert table.ended and set(table.ended) == {power.SWITCHED_CODE}


def test_the_timer_goes_on_firing(monkeypatch, scratch, fresh_prefs):
    """Its block must return nothing: with a value macOS's side raises and the timer is dead, and Settings never left the memory."""
    import AppKit
    looks = []
    me = desk.Desk()
    monkeypatch.setattr(me, "look", lambda: looks.append(1) or False)
    timer = AppKit.NSTimer.scheduledTimerWithTimeInterval_repeats_block_(0.02, True, me.tick)
    end = time.monotonic() + 20             # (three looks end it; a busy Mac gets its time)
    while len(looks) < 3 and time.monotonic() < end:
        AppKit.NSRunLoop.currentRunLoop().runUntilDate_(AppKit.NSDate.dateWithTimeIntervalSinceNow_(0.05))
    timer.invalidate()
    assert len(looks) >= 3
    assert "repeats_block_(LOOK, True, self.tick)" in (ROOT / "mint/app/desk.py").read_text()


def test_others_can_tell_that_it_is_open(scratch):
    def write(pid, start):
        desk.pid_path().write_text(json.dumps({"pid": pid, "pstart": start}))
    assert not desk.running()
    parent = os.getppid()
    write(parent, lite_client.process_start(parent))
    assert desk.running()
    write(parent, 12345.0)
    assert not desk.running(), "that number belongs to another program now"
    write(os.getpid(), lite_client.process_start(os.getpid()))
    assert not desk.running(), "not itself"
    desk.Desk.tidy()
    assert not desk.pid_path().exists()


def test_the_launcher_and_python_read_the_switch_the_same_way(fresh_prefs):
    """Two readings would start Settings, end it and start it again without end."""
    for written, on in (("false", False), ("0", False), ("true", True), ("1", True), ("null", True), ('"no"', True)):
        prefs.PATH.write_text('{"assistant_on": %s}' % written)
        prefs._values.clear()
        prefs._mtime = None
        assert prefs.assistant() is on, written
    prefs.PATH.write_bytes(b'\xef\xbb\xbf{"assistant_on": false}')
    prefs._values.clear()
    prefs._mtime = None
    assert not prefs.assistant(), "a file with a byte order mark"
    main = (ROOT / "launcher/ear/main.swift").read_text()
    assert "if hadOnlySettings && !Settings.talk() { rest(); return }" in main


def test_settings_alone_loads_no_voice():
    """What it saves: neither the Gemini SDK nor the audio, the agents or the notch come with it."""
    code = ("import sys\nfrom mint.app import desk\nfrom mint.ui import settings\nsettings.SettingsWindow({})\n"
            "print(sorted(m for m in ('google.genai', 'sounddevice', 'mint.voice.session', 'mint.agents.runtime', 'mint.ui.notch') "
            "if m in sys.modules))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "[]", out.stdout + out.stderr[-500:]


# --- new versions and old recordings ------------------------------------------------------------------------------------

def test_when_the_upkeep_is_due(scratch):
    now = 1_800_000_000.0
    assert upkeep.due(upkeep.IDLE, now) and not upkeep.due(5.0, now), "never ran: the first quiet moment"
    upkeep.stamp().touch()
    for ago, idle, want in ((60, 9999, False), (upkeep.EVERY - 60, 9999, False), (upkeep.EVERY + 60, 5, False),
                            (upkeep.EVERY + 60, upkeep.IDLE, True), (upkeep.AT_LAST + 60, 0, True), (-3600, upkeep.IDLE, True)):
        os.utime(upkeep.stamp(), (now - ago, now - ago))
        assert upkeep.due(idle, now) is want, (ago, idle)


def test_the_upkeep_does_each_thing_and_a_failure_stops_nothing(monkeypatch, scratch):
    done = []

    def broken():
        raise RuntimeError("no")
    monkeypatch.setattr(upkeep, "steps", lambda: [("a", broken), ("b", lambda: done.append("b"))])
    monkeypatch.setattr(upkeep, "update", lambda pid: done.append(pid))
    upkeep.run(42)
    assert done == ["b", 42]
    monkeypatch.setattr(desk, "running", lambda: True)
    upkeep.run(42)
    assert done == ["b", 42, "b"], "an open Settings has its own Updates page"


def test_every_step_calls_something_that_is_there(monkeypatch):
    from mint.app import updater
    from mint.core import housekeeping
    from mint.knowledge import screen_memory, timeline
    from mint.tools import meeting_context, meeting_window, mint_apps, minutes
    from mint.voice import dictation
    called = []
    for owner, name in ((dictation, "expire_audio"), (meeting_window, "sweep"), (minutes, "update_recent"), (meeting_context, "reindex_all"),
                        (timeline, "prune"), (housekeeping, "run"), (mint_apps, "keep_up")):
        assert callable(getattr(owner, name))
        monkeypatch.setattr(owner, name, lambda *a, n=name: called.append((n, a)))
    monkeypatch.setattr(screen_memory, "DIR", Path("/nonexistent"))
    for _what, call in upkeep.steps():
        call()
    assert [n for n, _ in called] == ["expire_audio", "sweep", "update_recent", "reindex_all", "prune", "run", "keep_up"]
    assert called[-1][1] == (updater.away,)


def test_it_only_ever_stops_its_own_launcher(tmp_path):
    assert upkeep.launcher(0, tmp_path) == upkeep.launcher(1, tmp_path) == upkeep.launcher(os.getpid(), None) == 0
    assert upkeep.launcher(os.getpid(), tmp_path) == 0, "some other program with that number"


@pytest.fixture
def new_mint(monkeypatch, tmp_path, fresh_prefs):
    from mint.app import updater
    said = []
    offer = {"version": "9.9.9", "notes": ""}
    for name, value in {"running_app": lambda: tmp_path, "packaged": lambda app: (True, ""), "sweep_stale": lambda keep="": None,
                        "_load": dict, "asked_for": lambda: 0.0, "check": lambda **kw: said.append("check"), "_offer": offer, "prepare": lambda o, a: said.append("prepare"),
                        "idle_enough": lambda: True, "install_now": lambda relaunch: said.append(("install", relaunch)),
                        "_relaunch": lambda app, pids: said.append(("open again after", pids))}.items():
        monkeypatch.setattr(updater, name, value)
    monkeypatch.setattr(upkeep, "launcher", lambda pid, app: pid)
    monkeypatch.setattr(upkeep.os, "kill", lambda pid, sig: said.append(("stop", pid)))
    monkeypatch.setattr(upkeep.signal, "signal", lambda *a: None)
    monkeypatch.setattr(lite_client, "mint_running", lambda: 0)
    monkeypatch.setattr(lite_client, "read_owner", lambda path=None: None if path else {"pid": 2})
    monkeypatch.setattr(lite_client, "request", lambda command, timeout=2.0, **kw: {"ok": True, "what": ""})
    prefs.set("assistant_on", False)
    prefs.set("auto_update", True)
    return updater, said


def test_a_new_mint_goes_in_and_the_launcher_restarts(new_mint):
    _updater, said = new_mint
    assert upkeep.update(77) == "installed"
    assert said == ["check", "prepare", ("install", False), ("open again after", [77]), ("stop", 77)]


def test_a_new_mint_waits_for_a_quiet_moment(new_mint, monkeypatch):
    updater, said = new_mint
    monkeypatch.setattr(updater, "idle_enough", lambda: False)
    assert upkeep.update(77) == "later" and said == ["check", "prepare"]
    monkeypatch.setattr(updater, "_offer", None)
    assert upkeep.update(77) == "none"
    said.clear()
    prefs.set("auto_update", False)
    assert upkeep.update(77) == "off" and said == [], "Update Mint automatically is off: not even a look"


def test_a_new_mint_that_was_asked_for_goes_in_without_automatic_updates(new_mint, monkeypatch):
    updater, said = new_mint
    saved = []
    monkeypatch.setattr(updater, "asked_for", lambda: 1.0)
    monkeypatch.setattr(updater, "_save", lambda **changes: saved.append(changes))
    prefs.set("auto_update", False)
    assert upkeep.update(77) == "installed" and ("install", False) in said
    monkeypatch.setattr(updater, "_offer", None)
    monkeypatch.setattr(updater, "_state", {"status": "error", "detail": "", "progress": 0.0})
    assert upkeep.update(77) == "later" and saved == [], "offline: tried again in an hour"
    updater._state["status"] = "current"
    assert upkeep.update(77) == "none" and saved == [{"requested": None}]


@pytest.mark.parametrize("meanwhile", ["talk on", "mint runs", "updates off", "settings open", "busy", "no answer"])
def test_what_changed_during_the_download_counts(new_mint, monkeypatch, meanwhile):
    updater, said = new_mint

    def download(_offer, _app):
        if meanwhile == "talk on":
            _elsewhere(assistant_on=True)
        elif meanwhile == "updates off":
            _elsewhere(auto_update=False)
        elif meanwhile == "mint runs":
            monkeypatch.setattr(lite_client, "mint_running", lambda: 4711)
        elif meanwhile == "settings open":
            monkeypatch.setattr(desk, "running", lambda: True)
        else:
            answer = {"ok": True, "what": "working on files"} if meanwhile == "busy" else {"ok": False}
            monkeypatch.setattr(lite_client, "request", lambda command, timeout=2.0, **kw: answer)
    monkeypatch.setattr(updater, "prepare", download)
    assert upkeep.update(77) == "later" and said == ["check"]


def test_a_new_mint_that_had_to_wait_is_tried_again_soon(monkeypatch, scratch):
    monkeypatch.setattr(upkeep, "steps", list)
    monkeypatch.setattr(upkeep, "update", lambda pid: "later")
    upkeep.stamp().touch()
    upkeep.run(42)
    assert not upkeep.due(upkeep.IDLE) and upkeep.due(upkeep.IDLE, time.time() + upkeep.AGAIN + 5)


def test_an_app_removed_or_switched_off_elsewhere_stays_so(monkeypatch, fresh_prefs, tmp_path):
    """The upkeep and Settings are processes of their own: what one wrote is not undone by what the other remembers."""
    from mint.tools import mint_apps
    monkeypatch.setenv("MINT_APPS_DIR", str(tmp_path))
    prefs.set("mint_apps", {"peek": {"on": True}, "quit": {"on": True}})
    _elsewhere(mint_apps={"quit": {"on": False}})
    mint_apps._change("drops", on=True)
    assert prefs.get("mint_apps") == {"quit": {"on": False}, "drops": {"on": True}}

    app = SimpleNamespace(id="quit", needs=(), version="1.0.0")
    fresh = SimpleNamespace(needs=(), version="2.0.0", sha256="x")
    for name, value in {"installed": lambda: {"quit": app}, "update_for": lambda a: fresh, "_list_is_old": lambda: False,
                        "_at_work": lambda ident: False, "_wait": lambda *a: False}.items():
        monkeypatch.setattr(mint_apps, name, value)
    asked = []

    def download(ident, _fresh, still):
        asked.append(still())
        _elsewhere(mint_apps={})
        asked.append(still())
        raise mint_apps.NotNow
    monkeypatch.setattr(mint_apps, "_update", download)
    mint_apps.keep_up(lambda: True)
    assert asked == [True, False]


def test_an_install_under_way_is_not_swept(monkeypatch, tmp_path, fresh_prefs):
    from mint.tools import mint_apps
    monkeypatch.setenv("MINT_APPS_DIR", str(tmp_path))
    monkeypatch.setattr(mint_apps, "_swept", [False])
    for name in (".peek-next", ".quit-next"):
        (tmp_path / name).mkdir()
    old = time.time() - mint_apps.LEFT - 60
    os.utime(tmp_path / ".quit-next", (old, old))
    mint_apps.keep_up(lambda: False)
    assert [p.name for p in tmp_path.glob(".*-next")] == [".peek-next"]


# --- Mint Lite ----------------------------------------------------------------------------------------------------------

@pytest.fixture
def helper(monkeypatch, pref):
    me = make_lite(Bar())
    me.started = []
    monkeypatch.setattr(me.parent, "watching", lambda: True)
    monkeypatch.setattr(me, "activity_wanted", lambda: False)
    monkeypatch.setattr(me, "idle", lambda: upkeep.IDLE + 1)
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: me.started.append((args, kw)) or SimpleNamespace(poll=lambda: me.ended))
    me.ended = None
    return me


def test_lite_starts_the_upkeep_only_while_talk_is_off(helper, pref):
    assert not helper.look_after() and helper.started == []
    pref["assistant_on"] = False
    assert helper.look_after()
    args, how = helper.started[0]
    assert args[1:3] == ["-m", "mint.app.upkeep"] and args[3] == str(helper.parent.parent) and how["start_new_session"]
    assert not helper.look_after(), "it runs"
    helper.ended = 0
    assert not helper.look_after(), "and it ran just now"
    os.utime(upkeep.stamp(), (time.time() - upkeep.EVERY - 5,) * 2)
    assert helper.look_after() and len(helper.started) == 2


def test_quitting_ends_the_upkeep_too(helper, pref):
    ended = []
    helper.upkeep = SimpleNamespace(poll=lambda: None, terminate=lambda: ended.append(1))
    helper.cleanup()
    assert ended == [1]


def test_lite_says_what_it_is_in_the_middle_of(helper, monkeypatch):
    from mint.tools import file_ops, meetings
    assert helper.handlers["work"]({}) == {"ok": True, "what": ""}
    monkeypatch.setattr(helper, "apps", SimpleNamespace(at_work=lambda: False))
    assert helper._work({})["what"] == ""
    monkeypatch.setattr(helper, "apps", SimpleNamespace(at_work=lambda: True))
    assert helper._work({})["what"] == "a Mint app is making files, or paused while it does"
    monkeypatch.setattr(file_ops, "running", lambda: ["a video"])
    assert helper._work({})["what"] == "working on files"
    monkeypatch.setattr(meetings, "busy", lambda: True)
    assert helper._work({})["what"] == "writing meeting notes"
    monkeypatch.setattr(helper, "activity_wanted", lambda: True)
    assert helper._work({})["what"] == "dictating or recording"


def test_lite_starts_no_upkeep_during_a_meeting(helper, pref, monkeypatch):
    pref["assistant_on"] = False
    monkeypatch.setattr(helper, "activity_wanted", lambda: True)
    assert not helper.look_after() and helper.started == []


def test_finders_file_actions_are_answered_by_somebody(helper, pref, monkeypatch):
    calls = []
    monkeypatch.setattr(lite, "_file_ops", lambda: SimpleNamespace(setup=lambda: calls.append("take"), stop_listening=lambda: calls.append("give back")))
    helper.follow_talk()
    pref["assistant_on"] = False
    helper.follow_talk()
    assert calls == ["give back", "take"]


# --- the menu bar -------------------------------------------------------------------------------------------------------

def test_the_menu_without_the_voice(scratch, pref):
    talk, calls = [False], []
    bar = Bar()
    shown = menubar.MenuBarItem({n: (lambda n=n: calls.append(n)) for n in menubar.HOOKS}, bar=bar, talk=lambda: talk[0],
                                mic=lambda: False, paused=lambda: True, work=lambda: {"running": "x", "recent": [], "asks": "y"})
    shown.show()
    rows = titles(bar.items[0])
    assert rows[:2] == ["The notch and chat are off", "Turn on the notch and chat"]
    for gone in ("Talk to Mint", "Pause everything", "Resume everything", "Turn microphone on", menubar.STOP, menubar.ANSWER):
        assert gone not in rows, gone
    for kept in ("Meeting notes", "Record meeting", "Clipboard history", "File actions", "Settings", "Quit Hey Mint"):
        assert kept in rows, kept
    more = [str(i.title()) for i in row(bar.items[0], "More").submenu().itemArray() if not i.isSeparatorItem()]
    assert more[0] == "Open log" and not {"Open chat", "Go to sleep", "Restart Mint"} & set(more)
    shown.target.fire_(row(bar.items[0], "Turn on the notch and chat"))
    assert calls == ["talk_on"]
    talk[0] = True
    shown.refresh()
    shown.fill(bar.items[0].menu)
    assert "Talk to Mint" in titles(bar.items[0]) and "Turn on the notch and chat" not in titles(bar.items[0])


# --- Settings -----------------------------------------------------------------------------------------------------------

def _talk_switch(page):
    import AppKit
    return next(v for v in _views(page.doc) if isinstance(v, AppKit.NSSwitch) and v.accessibilityLabel() == "Notch and chat")


def _flip(monkeypatch, on, answer=None):
    """Press the switch the way a click does; `answer`: the button in the question."""
    import AppKit
    asked = []

    class Alert:
        def __getattr__(self, name):
            return lambda *a: asked.append(a[0]) if a else None

        def runModal(self):
            return answer
    if answer is not None:
        monkeypatch.setattr(settings_window.AppKit, "NSAlert", SimpleNamespace(alloc=lambda: SimpleNamespace(init=Alert)))
    win = _window()
    switch = _talk_switch(_built(win, "general"))
    assert (switch.state() == AppKit.NSControlStateValueOn) is not on
    switch.setState_(AppKit.NSControlStateValueOn if on else AppKit.NSControlStateValueOff)
    _press(win, switch)
    return asked


def test_the_switch_asks_before_it_turns_everything_off(monkeypatch, fresh_prefs):
    import AppKit
    asked = _flip(monkeypatch, False, AppKit.NSAlertSecondButtonReturn)
    assert "Turn off the notch and chat?" in asked and prefs.assistant(), "Cancel leaves it on"
    _flip(monkeypatch, False, AppKit.NSAlertFirstButtonReturn)
    assert not prefs.assistant()
    _flip(monkeypatch, True)                                    # (no question to turn it on)
    assert prefs.assistant()


def test_general_shows_only_what_still_works(fresh_prefs):
    on = _texts(_built(_window(), "general").doc)
    prefs.set("assistant_on", False)
    off = _texts(_built(_window(), "general").doc)
    assert "Notch and chat" in on and "Notch and chat" in off
    assert any(w.startswith("Off, and the voice with it.") for w in off) and "Voice" in on and "Voice" not in off
    assert {"Start Hey Mint when I log in", "Icon in the menu bar", "Quit Hey Mint"} <= set(off)
    assert "Name" in on and "Name" not in off


@pytest.mark.parametrize("key", sorted(settings_window.RESTING_PAGES))
def test_a_page_of_the_voice_offers_to_turn_it_on(key, fresh_prefs):
    prefs.set("assistant_on", False)
    win = _window()
    page = _built(win, key)
    assert "The notch and chat are off" in _texts(page.doc) and "Turn on" in _titles(page.doc)
    button = next(b for b in _views(page.doc) if hasattr(b, "title") and str(b.title()) == "Turn on")
    _press(win, button)
    assert prefs.assistant()


@pytest.mark.parametrize("key", sorted(settings_window.RESTING_NOTES))
def test_a_mixed_page_says_which_part_rests(key, fresh_prefs):
    def notes():
        page = _built(_window(), key)
        assert not any(w.startswith("This page couldn't load") for w in _texts(page.doc))
        return [w for w in _texts(page.doc) if "The notch and chat are off" in w]
    assert notes() == []
    prefs.set("assistant_on", False)
    assert notes() == [settings_window.RESTING_NOTES[key].format(name="Mint")]


def test_no_key_is_asked_for_the_voice(fresh_prefs, monkeypatch):
    from mint.core import gemini_keys
    monkeypatch.setattr(gemini_keys, "keys", list)
    prefs.set("assistant_on", False)
    words = _texts(_built(_window(), "models").doc)
    assert not any("Mint's voice runs on it" in w for w in words) and any("Meeting notes are written with it" in w for w in words)
    prefs.set("assistant_on", True)
    assert any("Required - Mint's voice" in w for w in _texts(_built(_window(), "models").doc))


def test_the_app_pages_are_the_same_either_way(fresh_prefs):
    for key in ("mint_apps", "speech", "files", "meetings"):
        prefs.set("assistant_on", False)
        assert not any("The notch and chat are off" in w for w in _texts(_built(_window(), key).doc)), key


def test_no_meeting_briefs_without_the_voice(fresh_prefs):
    prefs.set("settings_advanced", True)
    assert "Brief me before meetings" in _texts(_built(_window(), "meetings").doc)
    prefs.set("assistant_on", False)
    assert "Brief me before meetings" not in _texts(_built(_window(), "meetings").doc)


def test_nothing_is_offered_that_only_the_voice_could_do(fresh_prefs, monkeypatch):
    prefs.set("settings_advanced", True)
    prefs.set("mint_parts", {"windows": True})
    apps = {"here": {"claude": True, "codex": False}, "hooks": False, "statusline": False, "limits": {},      # (Claude Code is here:
            "mcp": {"claude": False}, "mcp_meetings": {"claude": False}, "mcp_use": {"claude": False}}        # its options are shown)
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_coding", lambda self: dict(apps))

    def words(key):
        views = list(_views(_built(_window(), key).doc))
        return " | ".join(str(said) for v in views for said in (
            v.stringValue() if hasattr(v, "stringValue") else "", v.title() if hasattr(v, "title") else "", v.accessibilityLabel() or "") if said)
    checks = {"help": ["Something stuck?"], "accounts": ["Email control", "Telegram"], "models": ["Let other AI apps use Mint", "Notch pop-ups"],
              "windows": ["Windows in the notch", "You can also say it"], "meetings": ["OK, do it", "turn on copilot"]}
    before = {key: words(key) for key in checks}
    prefs.set("assistant_on", False)
    for key, rows in checks.items():
        after = words(key)
        for gone in rows:
            assert gone in before[key], (key, gone)
            assert gone not in after.replace(settings_window.RESTING_NOTES.get(key, "-").format(name="Mint"), ""), (key, gone)


def test_what_was_connected_can_be_taken_away(fresh_prefs):
    prefs.set("assistant_on", False)
    win = _window()

    def shown(**facts):
        page = settings_window._Page(win, settings_window._SettingsFlipped.alloc().initWithFrame_(((0, 0), (560, 10))), 540)
        win._mcp_state, win._mcp_use_state = facts.get("mcp", {}), facts.get("mcp_use", {})
        win._coding_apps_resting(page, facts.get("mcp_meetings", {}), facts)
        return _texts(page.doc), _titles(page.doc)
    assert shown() == ([], [])
    words, buttons = shown(mcp={"claude": True, "codex": False}, mcp_use={"codex": True}, hooks=True)
    assert {"Claude Code can ask Mint", "Codex can use Mint", "Claude Code asks in the notch"} <= set(words)
    assert buttons == ["Disconnect"] * 3
    pressed = []
    win._toggle_mcp = lambda key, use=False, meetings=False: pressed.append((key, use))
    win._toggle_hooks = lambda: pressed.append("hooks")
    page = settings_window._Page(win, settings_window._SettingsFlipped.alloc().initWithFrame_(((0, 0), (560, 10))), 540)
    win._coding_apps_resting(page, {}, {"hooks": True})
    for view in _views(page.doc):
        if hasattr(view, "title") and str(view.title()) == "Disconnect":
            view.performClick_(None)
    assert pressed == [("claude", False), ("codex", True), "hooks"]


def test_search_leads_to_no_dead_end(fresh_prefs, monkeypatch):
    def labels(words):
        return {label for _p, _a, label in settings_window.search(words)}
    assert "Accounts ▸ Telegram" in labels("telegram")
    prefs.set("assistant_on", False)
    for words in ("telegram", "email control", "personality", "apple shortcuts"):
        assert not labels(words) & settings_window.RESTING_LABELS, words
    assert not labels("safety")
    assert "Ask before deleting or changing" not in _texts(_built(_window(), "general").doc), "nothing asks without the voice"
    opened = []
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda call, *a: opened.append(a))
    win = _window()
    win._opened = {"telegram"}
    _built(win, "accounts")
    assert ("telegram",) not in opened


def test_the_switches_tile_rests_and_is_not_offered(fresh_prefs):
    from mint.ui import settings_apps
    prefs.set("notch_mode", True)
    assert settings_apps.status("switches")[1] is True
    prefs.set("assistant_on", False)
    assert settings_apps.status("switches") == ("Rests", False)
    assert "Mint Switches" not in _texts(_built(_window(), "mint_apps").doc)


def test_the_setup_check_knows(fresh_prefs, monkeypatch):
    from mint.app import doctor
    from mint.core import gemini_keys
    monkeypatch.setattr(gemini_keys, "keys", list)
    monkeypatch.setattr(lite_client, "read_owner", lambda path=None: {"pid": 7})
    assert doctor.check_key()[0] == doctor.BAD
    prefs.set("assistant_on", False)
    assert doctor.check_key()[0] == doctor.WARN
    assert doctor.check_process() == (doctor.OK, "The notch and chat are off; Mint's helper runs (pid 7)", "")


def test_general_says_what_dictation_still_needs(fresh_prefs, monkeypatch):
    from mint.core import gemini_keys
    from mint.voice import local_speech
    have = {"model": False, "keys": []}
    monkeypatch.setattr(local_speech, "ready", lambda *a: have["model"])
    monkeypatch.setattr(gemini_keys, "keys", lambda: have["keys"])

    def shown():
        return "Dictation needs a voice model" in _texts(_built(_window(), "general").doc)
    assert not shown(), "with the voice on, setup asks for the key"
    prefs.set("assistant_on", False)
    assert shown()
    have["model"] = True
    assert not shown()
    have.update(model=False, keys=[("GEMINI_API_KEY", "x")])
    assert not shown()


def test_permissions_are_asked_for_what_is_left(fresh_prefs):
    from mint.core import permissions
    asked = {kind: "ask" for kind, *_ in permissions.ALL}
    assert permissions.missing_important(asked) == list(permissions.IMPORTANT)
    prefs.set("assistant_on", False)
    assert permissions.missing_important(asked) == ["microphone", "accessibility"]
    for kind, *_ in permissions.ALL:
        assert "wake word" not in permissions.loses(kind, "Mint") and "{" not in permissions.loses(kind, "Mint")


def test_meetings_do_not_tell_you_to_talk_to_a_mint_that_is_off(fresh_prefs):
    from mint.tools import meeting_live, meeting_review
    source = (ROOT / "mint/tools/meeting_live.py").read_text()
    name = re.search(r"def (\w+)\([^\n]*\n(?:(?!\ndef ).)*?For after the call", source, re.S)[1]
    say = getattr(meeting_live, name)
    item = {"text": "login bug", "kind": "ticket", "type": "ticket"}
    assert "Say 'OK, do it'" in say(item)
    prefs.set("assistant_on", False)
    assert "Say" not in say(item) and "login bug" in say(item)
    assert "the notch and chat" in meeting_review._do_agent({"n": 1}, None)[2]


def test_search_finds_the_switch():
    hits = [title for page, _a, title, words in settings_window.SEARCH if page == "general" and {"disable", "memory"} <= set(words.split())]
    assert hits == ["General ▸ Voice on or off", "General ▸ Notch and chat on or off"]


# --- setup --------------------------------------------------------------------------------------------------------------

def test_setup_can_be_skipped_for_the_small_apps(monkeypatch, fresh_prefs):
    from mint.ui import onboarding
    seen = []
    monkeypatch.setattr(prefs, "_listeners", [lambda key, value: seen.append((key, value))])
    o = onboarding.Onboarding()
    monkeypatch.setattr(o, "finish", lambda: seen.append("finished"))
    monkeypatch.setattr(prefs, "_notify", prefs._tell)           # (told at once, not on a thread)
    o.apps_only()
    assert seen[0] == "finished" and seen[-1] == ("assistant_on", False), "the switch last: it ends this process"
    assert not prefs.assistant()
    assert onboarding.needed(), "switched on later, the setup with the key and the microphone comes then"


def _links(monkeypatch):
    from mint.ui import onboarding
    made = []
    for name in ("_orb", "_label", "_pill"):
        monkeypatch.setattr(onboarding.Onboarding, name, lambda self, *a, **k: (SimpleNamespace(hop=None, burst=None), None))
    monkeypatch.setattr(onboarding.AppHelper, "callLater", lambda *a: None)
    monkeypatch.setattr(onboarding.Onboarding, "_text_button", lambda self, page, words, *a, **k: made.append(words) or SimpleNamespace(
        setAccessibilityLabel_=lambda w: None))
    onboarding.Onboarding()._page_welcome(None)
    return made


def test_only_a_new_person_is_offered_it_there(monkeypatch, fresh_prefs):
    assert _links(monkeypatch) == ["I only want the small apps"]
    prefs.set("onboarded", True)
    assert _links(monkeypatch) == [], "the tour, opened again from the menu, has no one-click off switch"


# --- the full Mint, told to go ------------------------------------------------------------------------------------------

def test_switching_it_off_ends_the_full_mint_with_its_own_code():
    main = (ROOT / "mint/app/main.py").read_text()
    part = main.split('elif key == "assistant_on":')[1].split("elif key ==")[0]
    assert "if value is False:" in part and "code=power.SWITCHED_CODE" in part
    assert power.restart.__defaults__ == ("", power.RESTART_CODE)
