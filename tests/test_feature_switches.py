# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Dictation, Clipboard, Files and Meetings, each on or off (core/parts.py): on unless somebody switched it off; off, its code isn't
loaded, nothing listens or watches, its shortcut and menu rows are gone, and what is asked of it is answered with where to turn it
on. No window, no microphone, no real clipboard."""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("AppKit")
import AppKit
from test_menubar import Bar, make_lite, scratch, titles  # noqa: F401
from test_settings_pages import _built, _fake_facts, _texts, _titles, _views, _window, fresh_prefs  # noqa: F401

from mint.app import lite, lite_client, lite_meetings
from mint.core import own_settings, parts, permissions, prefs
from mint.tools import clipboard as clip_tools
from mint.tools import file_ops, meetings, mint_apps, windows
from mint.ui import clipboard_window, menubar, settings_apps
from mint.ui import settings as settings_window

ROOT = Path(__file__).resolve().parents[1]
FOUR = ("speech", "clipboard", "files", "meetings")
OFF = {pref: False for pref in parts.SWITCHED.values()}


def switch(*keys, on=False):
    for key in keys:
        prefs.set(parts.SWITCHED[key], on)


@pytest.fixture
def store(monkeypatch, tmp_path):
    """The clipboard's history in a scratch folder."""
    folder = tmp_path / "clips"
    folder.mkdir()
    monkeypatch.setattr(clip_tools, "STORE", folder)
    monkeypatch.setattr(clip_tools, "HISTORY", [])
    monkeypatch.setattr(clip_tools, "_loaded", False)
    monkeypatch.setattr(clip_tools, "_pending_label", {})
    monkeypatch.setattr(clip_tools, "_hist_stamp", [None])
    return folder


def test_all_four_are_on_unless_somebody_switched_one_off(fresh_prefs):
    assert set(parts.SWITCHED) == set(FOUR) == set(parts.NAMES)
    for key, pref in parts.SWITCHED.items():
        assert prefs.DEFAULTS[pref] is True and parts.on(key) and parts.has(key)
        prefs.set(pref, False)
        assert not parts.on(key) and parts.has(key), "its page stays"
        assert [k for k in FOUR if not parts.on(k)] == [key], "only that one"
        assert parts.NAMES[key] in parts.off_words(key) and "Settings" in parts.off_words(key)
        prefs.set(pref, True)


# --- Mint Lite ----------------------------------------------------------------------------------------------------------

LOADED = """
import json, sys
from mint.app import lite
from mint.core import prefs
values = json.loads(sys.argv[1])
real = prefs.get
prefs.get = lambda key: values[key] if key in values else real(key)
helper = lite.Lite(hotkeys_on=False, menubar_on=False)
helper.init()
helper.register()
status = helper._status({})
helper.recording_seconds(), helper._work({}), helper.activity_wanted(), helper._close_clipboard({})
print(json.dumps({"mods": sorted(m for m in sys.modules if m.startswith("mint.")), "ok": status["ok"], "owns": status["owns"]}))
helper.cleanup()
"""
CODE = {"speech": "mint.voice.dictation", "clipboard": "mint.tools.clipboard", "files": "mint.tools.file_ops",
        "meetings": "mint.tools.meetings"}


def _loaded(scratch, values):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT)] + sys.path), MINT_LITE_DIR=str(scratch))
    done = subprocess.run([sys.executable, "-c", LOADED, json.dumps(values)], cwd=ROOT, capture_output=True, text=True, timeout=90, env=env)
    assert done.returncode == 0, done.stderr[-1500:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_the_code_of_one_that_is_off_is_not_loaded(scratch):
    got = _loaded(scratch, OFF)
    assert got["ok"] and not set(CODE.values()) & set(got["mods"])
    assert "mint.app.lite_meetings" not in got["mods"] and "mint.voice.local_speech" not in got["mods"]
    assert got["owns"] == list(lite.JOBS), "the full Mint doesn't take over what is off"


def test_with_all_on_all_is_loaded(scratch):
    got = _loaded(scratch, {pref: True for pref in OFF})
    assert set(CODE.values()) <= set(got["mods"])


class Hot:
    def __init__(self):
        self.registered = []

    def register(self, key, callback, on_release=None):
        self.registered.append(key)
        return True

    def clear(self):
        self.registered.clear()


KEYS = {"dictate": "fn", "clipboard": "ctrl+option+v", "files": "ctrl+option+f", "files_all": "ctrl+option+shift+f"}


@pytest.mark.parametrize("off, left", [("clipboard", ["ctrl+option+f", "ctrl+option+shift+f"]), ("files", ["ctrl+option+v"]),
                                       ("speech", ["ctrl+option+v", "ctrl+option+f", "ctrl+option+shift+f"])])
def test_no_shortcut_of_one_that_is_off(scratch, fresh_prefs, monkeypatch, off, left):
    from mint.voice import dictation
    prefs.set("shortcuts", dict(KEYS))
    held = []
    monkeypatch.setattr(dictation, "register", lambda keys, hot=None, guard=None: held.append(1) or SimpleNamespace(stop=lambda: None))
    me = lite.Lite(hotkeys_on=False)
    me.hot = Hot()
    switch(off)
    me.register()
    assert me.hot.registered == left and bool(held) is (off != "speech") and (me.hold is None) is (off == "speech")
    assert me.clip_key_ok and me.files_key_ok, "nothing is waited for"
    switch(off, on=True)
    me.register()
    assert me.hot.registered == ["ctrl+option+v", "ctrl+option+f", "ctrl+option+shift+f"] and me.hold is not None


@pytest.fixture
def steps(monkeypatch, scratch, fresh_prefs):
    """A Lite that notes down what it starts and stops."""
    me, seen = lite.Lite(hotkeys_on=False), []
    monkeypatch.setattr(me, "_start_part", lambda key: seen.append(("start", key)))
    monkeypatch.setattr(me, "_stop_part", lambda key: seen.append(("stop", key)))
    monkeypatch.setattr(me, "trim", lambda force=False: seen.append(("memory", force)))
    return me, seen


def test_lite_starts_what_is_on_and_stops_what_was_switched_off(steps):
    me, seen = steps
    switch("clipboard")
    me.follow_parts()
    assert seen == [("start", "speech"), ("start", "files"), ("start", "meetings")]
    seen.clear()
    me.follow_parts()
    assert seen == [], "nothing twice"
    switch("meetings")
    switch("clipboard", on=True)
    me.follow_parts()
    assert seen == [("start", "clipboard"), ("stop", "meetings"), ("memory", True)]


def test_a_part_that_fails_does_not_hold_up_the_others(steps, monkeypatch):
    me, seen = steps

    def start(key):
        if key == "speech":
            raise OSError("no microphone")
        seen.append(key)
    monkeypatch.setattr(me, "_start_part", start)
    me.follow_parts()
    assert seen == ["clipboard", "files", "meetings"]


def test_the_switch_in_another_process_reaches_lite(steps, monkeypatch):
    from PyObjCTools import AppHelper
    me, seen = steps
    me.follow_parts()
    seen.clear()
    hops = []
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: hops.append(fn))
    switch("speech")
    me._prefs_changed("dictation_on", False)
    until = time.monotonic() + 5
    while ("stop", "speech") not in seen and time.monotonic() < until:
        time.sleep(0.01)
    assert ("stop", "speech") in seen
    assert [fn.__wrapped__ for fn in hops] == [me.register], "its key goes too, on the main thread"


def test_stopping_means_stopping(scratch, fresh_prefs, monkeypatch):
    from mint.voice import dictation, local_speech
    done = []
    me = lite.Lite(hotkeys_on=False)
    monkeypatch.setattr(me, "_on_main", lambda fn: done.append("window") if fn == clipboard_window.window.close else fn())
    monkeypatch.setattr(clip_tools, "stop_watching", lambda: done.append("watcher"))
    monkeypatch.setattr(file_ops, "sync_quick_action", lambda: done.append("finder"))
    monkeypatch.setattr(local_speech._engine, "stop", lambda: done.append("model"))
    monkeypatch.setattr(dictation, "switched_off", lambda: done.append("said"))
    monkeypatch.setattr(dictation, "_state", {"mode": "done"})        # (a dictation of ten minutes ago; nothing resets it here)
    me.meetings = SimpleNamespace(rest=lambda: done.append("calls"))
    for key in FOUR:
        me._stop_part(key)
    assert sorted(done) == ["calls", "finder", "model", "said", "watcher", "window"]
    done.clear()
    monkeypatch.setattr(dictation, "_state", {"mode": "writing"})
    me._stop_part("speech")
    assert done == ["said"], "the model still writes down what was said"


@pytest.fixture
def mic(monkeypatch, fresh_prefs):
    """dictation.py without a microphone, a pill or a picker."""
    from mint.voice import dictation
    rec = SimpleNamespace(on=False, slept=lambda: False)
    rec.begin = lambda: setattr(rec, "on", True) or True
    rec.end = lambda: setattr(rec, "on", False) or b"words"
    wrote = []
    monkeypatch.setattr(dictation, "_rec", rec)
    monkeypatch.setattr(dictation, "_state", {"mode": "idle"})
    monkeypatch.setattr(dictation, "_write", wrote.append)
    monkeypatch.setattr(dictation, "engine", lambda: "gemini")
    for name in ("_live_start", "_live_stop", "_live_view", "_picker_baseline", "_front_app", "_front_pid"):
        monkeypatch.setattr(dictation, name, lambda *a: None)
    return SimpleNamespace(rec=rec, wrote=wrote, dictation=dictation)


def test_what_is_being_said_is_still_typed(mic):
    mic.dictation.start(hands_free=True)
    assert mic.rec.on
    switch("speech")
    mic.dictation.switched_off()
    mic.dictation._writer[0].join(5)
    assert mic.wrote == [b"words"] and not mic.rec.on


def test_words_that_are_just_being_handed_over_are_not_thrown_away(mic, monkeypatch):
    """The key is let go on one thread while the switch is noticed on another."""
    between, go = threading.Event(), threading.Event()
    monkeypatch.setattr(mic.dictation, "_live_stop", lambda: (between.set(), go.wait(5)))
    mic.rec.end = lambda: (b"words" if mic.rec.on else b"", setattr(mic.rec, "on", False))[0]
    mic.dictation.start()
    let_go = threading.Thread(target=mic.dictation.finish)
    let_go.start()
    assert between.wait(5)
    switch("speech")
    threading.Timer(0.1, go.set).start()
    mic.dictation.switched_off()
    let_go.join(5)
    mic.dictation._writer[0].join(5)
    assert mic.wrote == [b"words"] and not mic.rec.on and mic.dictation._handing == [0]


def test_a_key_that_is_just_going_down_leaves_no_open_microphone(mic):
    mic.dictation.prime()
    assert mic.rec.on
    switch("speech")
    mic.dictation.switched_off()
    assert not mic.rec.on
    mic.dictation.start()                                  # (the hold is noticed a moment later)
    assert not mic.rec.on and mic.dictation._state["mode"] == "idle" and not mic.wrote


def test_the_clipboard_window_does_not_open_while_it_is_off(scratch, fresh_prefs, monkeypatch):
    shown, pages = [], []
    monkeypatch.setattr(clipboard_window, "show", lambda: shown.append(1))
    monkeypatch.setattr(file_ops, "open_settings", lambda page="": pages.append(page))
    me = lite.Lite(hotkeys_on=False)
    switch("clipboard")
    answer = me._open_clipboard({})
    assert answer["ok"] is False and "Mint Clipboard is off" in answer["error"] and not shown
    clipboard_window.open_anywhere()
    assert not shown and pages == ["clipboard"], "the page that has its switch"
    switch("clipboard", on=True)
    assert me._open_clipboard({}) == {"ok": True} and shown == [1]


# --- what they keep -----------------------------------------------------------------------------------------------------

def test_nothing_is_noted_down_while_the_clipboard_is_off(store, fresh_prefs, monkeypatch):
    monkeypatch.setattr(clip_tools, "LITE", True)
    monkeypatch.setattr(clip_tools, "_watch_started", False)
    switch("clipboard")
    clip_tools._remember({"kind": "text", "text": "put there by Mint"})
    clip_tools.start_watching()
    assert clip_tools.HISTORY == [] and clip_tools._watch_started is False and not list(store.iterdir())
    switch("clipboard", on=True)
    clip_tools._remember({"kind": "text", "text": "a copy"})
    assert [h["text"] for h in clip_tools.HISTORY] == ["a copy"]


def test_a_watcher_that_was_stopped_stays_stopped_when_it_starts_again(store, fresh_prefs, monkeypatch):
    napping, wake = threading.Event(), threading.Event()
    monkeypatch.setattr(clip_tools, "LITE", True)
    monkeypatch.setattr(clip_tools, "_watch_started", False)
    monkeypatch.setattr(clip_tools, "_screenshots_saved", lambda: None)
    monkeypatch.setattr(clip_tools, "_board", lambda: SimpleNamespace(changeCount=lambda: 1))
    monkeypatch.setattr(clip_tools, "_snapshot", lambda board: None)
    monkeypatch.setattr(clip_tools, "_watch_pause", lambda: (napping.set(), wake.wait(5)))
    clip_tools.start_watching()
    first = clip_tools._watch_thread
    assert napping.wait(5)
    clip_tools.stop_watching(wait=0.01)
    clip_tools.start_watching()
    second = clip_tools._watch_thread
    wake.set()
    first.join(5)
    assert second is not first and not first.is_alive() and second.is_alive()
    clip_tools.stop_watching()


def test_a_watcher_can_be_stopped_while_it_is_being_started(store, fresh_prefs, monkeypatch):
    monkeypatch.setattr(clip_tools, "LITE", True)
    monkeypatch.setattr(clip_tools, "_watch_started", False)
    monkeypatch.setattr(clip_tools, "_board", lambda: SimpleNamespace(changeCount=lambda: 1))
    monkeypatch.setattr(clip_tools, "_snapshot", lambda board: None)
    monkeypatch.setattr(clip_tools, "_screenshots_saved", lambda: None)
    made = []

    class Slow(threading.Thread):
        def start(self):
            clip_tools.stop_watching()                     # (another thread, just now)
            made.append(self)
            super().start()
    monkeypatch.setattr(clip_tools.threading, "Thread", Slow)
    clip_tools.start_watching()
    made[0].join(5)
    assert not made[0].is_alive() and not clip_tools._watch_started


@pytest.fixture
def board(store, fresh_prefs, monkeypatch):
    """A clipboard of our own, looked at all the time."""
    now, looks = SimpleNamespace(count=1, text="before"), [0]
    others = {t for t in threading.enumerate() if t.name == "clipboard-watch"}      # (other tests leave theirs running)

    class Switched(threading.Event):
        def wait(self, seconds=None):
            if threading.current_thread() not in others:
                looks[0] += 1
            return super().wait(seconds)

    def pause():
        if threading.current_thread() not in others:
            looks[0] += 1
        time.sleep(0.01)

    def look():
        if threading.current_thread() in others:
            raise RuntimeError("not this test's watcher")
        return SimpleNamespace(changeCount=lambda: now.count, types=lambda: [])

    def settle(times=3, since=None):
        """The watcher has looked again (however busy this Mac is)."""
        want, until = (looks[0] if since is None else since) + times, time.monotonic() + 20
        while looks[0] < want:
            assert time.monotonic() < until, "the watcher doesn't look any more"
            time.sleep(0.005)
    monkeypatch.setattr(clip_tools, "_watch_started", False)
    monkeypatch.setattr(clip_tools, "_switched", Switched())
    monkeypatch.setattr(clip_tools, "_own_counts", set())
    monkeypatch.setattr(clip_tools, "_folder_seen", {"since": 0.0, "names": set(), "checked": 0.0})
    monkeypatch.setattr(clip_tools, "_screenshots_saved", lambda: None)
    monkeypatch.setattr(clip_tools, "_lite_keeps_history", lambda: False)
    monkeypatch.setattr(clip_tools, "WATCH_LITE_LOOK", 0.01)
    monkeypatch.setattr(clip_tools, "_watch_pause", pause)
    monkeypatch.setattr(clip_tools, "_board", look)
    monkeypatch.setattr(clip_tools, "_front_now", lambda: None)
    monkeypatch.setattr(clip_tools, "_snapshot", lambda board: {"kind": "text", "text": now.text})

    def copy(text, count=None):
        now.text, now.count = text, count or now.count + 1
        if clip_tools._watch_started:
            settle()
        return [h["text"] for h in clip_tools.HISTORY]
    copy.settle, copy.looks = settle, looks
    yield copy
    clip_tools.stop_watching()


def test_what_was_copied_while_it_was_off_is_not_kept_later_either(board, monkeypatch, scratch):
    """The full Mint's watcher sees the switch itself; Mint Lite's is started again."""
    monkeypatch.setattr(clip_tools, "LITE", False)
    clip_tools.start_watching()
    board.settle()
    assert board("one") == ["one", "before"]
    switch("clipboard")
    board.settle()
    assert board("a secret") == ["one", "before"]
    before = time.time()
    switch("clipboard", on=True)
    board.settle()
    assert [h["text"] for h in clip_tools.HISTORY] == ["one", "before"] and clip_tools._folder_seen["since"] >= before - 1
    clip_tools.stop_watching()                             # Mint is started again before anything else is copied
    clip_tools.start_watching()
    board.settle()
    assert [h["text"] for h in clip_tools.HISTORY] == ["one", "before"]
    assert board("two") == ["two", "one", "before"]


def test_after_a_restart_of_the_mac_every_copy_is_kept(board, monkeypatch, scratch):
    monkeypatch.setattr(clip_tools, "LITE", False)
    clip_tools.start_watching(was_off=True)
    board.settle()
    assert not clip_tools.HISTORY and clip_tools._not_kept() == 1
    board("later", count=5)
    clip_tools.stop_watching()
    clip_tools._not_kept(3)                                # (switched off and on at 3, then the Mac counts from 0 again)
    clip_tools.start_watching()
    for number, text in ((1, "a"), (2, "b"), (3, "c")):
        kept = board(text, count=number)
    assert kept == ["c", "b", "a", "later"] and clip_tools._not_kept() is None


def test_the_full_mint_keeps_what_is_copied_right_after_it_is_on(board, monkeypatch, scratch):
    monkeypatch.setattr(clip_tools, "LITE", False)
    monkeypatch.setattr(clip_tools, "WATCH_LITE_LOOK", 15.0)
    switch("clipboard")
    clip_tools.start_watching()
    board.settle(1, since=0)                               # (it naps now)
    switch("clipboard", on=True)
    clip_tools.switched()                                  # (main.py, on the change)
    board.settle()
    assert board("right away") == ["right away"]
    began = time.monotonic()
    seen = board.looks[0]
    switch("clipboard")
    board.settle(1, since=seen)
    clip_tools.stop_watching()
    assert time.monotonic() - began < 2 and not clip_tools._watch_thread.is_alive(), "and its long nap holds nobody up"


@pytest.mark.parametrize("lite_does_it", [False, True])
def test_a_paste_of_mint_does_not_turn_it_into_a_new_copy(board, monkeypatch, scratch, lite_does_it):
    """Mint puts back what was there after a paste: the same text, another count. Then Mint is started again."""
    used = [(False, 0.0)]
    monkeypatch.setattr(lite_client, "clipboard_activity", lambda: used[0])
    monkeypatch.setattr(clip_tools, "LITE", lite_does_it)
    clip_tools.start_watching(was_off=True)
    board.settle()
    if lite_does_it:
        used[0] = (False, time.time() + 0.1)
    else:
        clip_tools._own_counts.add(7)
    assert board("a secret", count=7) == [] and clip_tools._not_kept() == 7
    used[0] = (False, 0.0)
    clip_tools.stop_watching()
    clip_tools._own_counts.clear()
    clip_tools.start_watching()
    board.settle()
    assert not clip_tools.HISTORY and board("new") == ["new"]


def test_nor_when_lite_starts_its_watcher_again(board, monkeypatch, scratch):
    monkeypatch.setattr(lite_client, "clipboard_activity", lambda: (False, 0.0))
    me = lite.Lite(hotkeys_on=False)
    for name in ("load", "_on_main"):
        monkeypatch.setattr(me, name, lambda *a: None)
    monkeypatch.setattr(clip_tools, "LITE", True)
    switch("speech", "files", "meetings")
    me.follow_parts()
    board.settle()
    assert board("one") == ["one", "before"]
    switch("clipboard")
    me.follow_parts()
    assert board("a secret") == ["one", "before"]
    switch("clipboard", on=True)
    me.follow_parts()
    board.settle()
    assert board("two") == ["two", "one", "before"]


def test_the_first_look_still_takes_what_is_there(board, monkeypatch, scratch):
    monkeypatch.setattr(clip_tools, "LITE", False)
    clip_tools.start_watching()
    board.settle()
    assert [h["text"] for h in clip_tools.HISTORY] == ["before"], "(Mint was only started again)"


def test_old_copies_still_go_after_seven_days(store, fresh_prefs, scratch, monkeypatch):
    now = time.time()
    rows = [{"id": "new", "kind": "text", "text": "yesterday", "at": now - 86400, "key": "a"},
            {"id": "old", "kind": "text", "text": "last month", "at": now - 30 * 86400, "key": "b"}]
    history = store / "history.json"
    history.write_text(json.dumps(rows))
    monkeypatch.setattr(lite, "CLIPBOARD_FILE", history)
    monkeypatch.setattr(clip_tools, "LITE", True)
    me = lite.Lite(hotkeys_on=False)
    assert me.old_copies() is False, "on: the watcher sees to it"
    switch("clipboard")
    assert me.old_copies() is True and me.old_copies() is False, "once a day"
    until = time.monotonic() + 5
    while len(json.loads(history.read_text())) != 1 and time.monotonic() < until:
        time.sleep(0.02)
    assert [r["id"] for r in json.loads(history.read_text())] == ["new"]


def test_lite_knows_where_the_history_is():
    # (written down in lite.py so that the clipboard's code isn't loaded to ask)
    source = (ROOT / "mint/tools/clipboard.py").read_text()
    assert 'STORE = Path.home() / "Library" / "Application Support" / "Mint" / "clipboard"' in source and '"history.json"' in source
    assert lite.CLIPBOARD_FILE == Path.home() / "Library" / "Application Support" / "Mint" / "clipboard" / "history.json"


# --- meetings -----------------------------------------------------------------------------------------------------------

class Calls:
    """The meetings module, as far as the service needs it."""
    LITE = False

    def __init__(self):
        self.listeners, self.ended = [], 0

    def on_change(self, listener):
        self.listeners.append(listener)

    def call_ended(self, app_gone=True):
        self.ended += 1

    def switched_off(self):
        self.off = True

    def __getattr__(self, name):
        return lambda *a, **k: None


def test_meetings_can_be_switched_off_and_on_again(scratch, monkeypatch):
    monkeypatch.setattr(lite_meetings, "sweep_copilot", lambda: False)
    looks = []

    class Detector:
        state = {"key": ""}

        def step(self):
            looks.append(threading.current_thread())
            return 0.05

        def busy(self):
            return False

        def forget(self):
            looks.append("forgot")
    rec = Calls()
    service = lite_meetings.Service(meetings=rec, prefs_get=lambda key: True, detector=Detector(), watcher=None)
    monkeypatch.setattr(service, "refresh", lambda: None)

    def wait_for(check):
        until = time.monotonic() + 5
        while not check() and time.monotonic() < until:
            time.sleep(0.01)
        return check()
    service.start()
    first, timer = service.thread, service._timer
    assert wait_for(lambda: first in looks)
    service.rest()
    assert not first.is_alive() and looks[-1] == "forgot" and timer.finished.is_set() and rec.off
    count = len(looks)
    service.start()
    assert wait_for(lambda: service.thread in looks[count:]) and service.thread is not first and not service.stopped.is_set()
    assert len(rec.listeners) == 1, "the pill hears of each change once"
    service.rest()


def test_an_offer_goes_when_meetings_is_switched_off():
    rec = Calls()
    detector = lite_meetings.Detector(on_offer=lambda app: None, meetings=rec, start=lambda: None)
    detector.state.update(key="zoom", offered=True, family="us.zoom.xos")
    detector.forget()
    assert rec.ended == 1 and detector.state["key"] == "" and not detector.state["offered"]
    detector.forget()
    assert rec.ended == 1


@pytest.fixture
def recorder(monkeypatch, tmp_path, fresh_prefs, scratch):
    """The real start() and stop() of meetings.py, with a recorder that only waits until its input ends."""
    program = tmp_path / "MintRecorder"
    program.write_text("#!/bin/sh\necho '{\"event\": \"started\", \"tracks\": {\"you\": true, \"others\": true}}'\nwhile read line; do case \"$line\" in *) exit 0;; esac; done\n")
    program.chmod(0o755)
    monkeypatch.setenv("MINT_RECORDER", str(program))
    monkeypatch.setattr(meetings, "LITE", False)
    monkeypatch.setattr(meetings, "_rec", {})
    monkeypatch.setattr(meetings, "_call", {})
    monkeypatch.setattr(meetings, "_processing", type(meetings._processing)())
    monkeypatch.setattr(meetings, "meetings_root", lambda: tmp_path / "Meetings")
    monkeypatch.setattr(meetings, "lite_owns", lambda: False)
    monkeypatch.setattr(meetings, "guess_title", lambda: "Standup")
    monkeypatch.setattr(meetings, "mark_recording_here", lambda on: None)
    for name in ("_v2_at_start", "_v2_live_start", "_v2_active_start", "_v2_live_stop", "_v2_active_stop"):
        monkeypatch.setattr(meetings, name, lambda *a, **k: None)
    done = []
    monkeypatch.setattr(meetings, "_process_and_tell", lambda folder: done.append(folder))
    yield SimpleNamespace(done=done, root=tmp_path / "Meetings", program=program)
    if meetings.is_recording():
        meetings._stop(None)


def test_switching_off_ends_a_recording_and_its_notes_are_written(recorder):
    assert meetings.start("Standup").startswith(("Recording", "Starting"))
    assert meetings.is_recording()
    switch("meetings")
    meetings.switched_off()
    until = time.monotonic() + 5
    while not recorder.done and time.monotonic() < until:
        time.sleep(0.01)
    assert not meetings.is_recording() and len(recorder.done) == 1
    assert json.loads((recorder.done[0] / "meta.json").read_text())["status"] == "recorded"


@pytest.mark.parametrize("when", ["title", "launch"])
def test_a_recording_that_is_just_starting_does_not_outlive_the_switch(recorder, monkeypatch, when):
    def off(*a):
        switch("meetings")
        meetings.switched_off()                    # (it sees nothing that is recording yet)
        return "Standup"
    if when == "title":
        monkeypatch.setattr(meetings, "guess_title", off)
    else:
        monkeypatch.setattr(meetings, "_mic_args", lambda mic: [] if off() else [])
    assert meetings.start() == parts.off_words("meetings")
    until = time.monotonic() + 5
    while meetings._rec and time.monotonic() < until:
        time.sleep(0.01)
    assert not meetings.is_recording() and not meetings._rec
    if when == "title":
        assert not list(recorder.root.iterdir()), "no empty meeting is left"


def test_copilot_goes_with_meetings(fresh_prefs, monkeypatch, scratch):
    from mint.tools import copilot
    started, stopped = [], []
    monkeypatch.setattr(copilot, "is_on", lambda: bool(started) and not stopped)
    monkeypatch.setattr(copilot.subprocess, "Popen", lambda *a, **k: started.append(1))
    monkeypatch.setattr(copilot, "stop", lambda: stopped.append(1) or "Copilot is off.")
    monkeypatch.setattr(meetings, "lite_owns", lambda: False)
    monkeypatch.setattr(meetings, "is_recording", lambda: False)
    switch("meetings")
    assert copilot.tool({"action": "on"}) == f"NOT DONE: {parts.off_words('meetings')}" and not started
    assert prefs.get("copilot") is prefs.DEFAULTS["copilot"], "nothing was switched on by the way"
    started.append(1)
    prefs.set("copilot", True)
    meetings.switched_off()
    assert stopped == [1]


def test_lite_answers_about_meetings_without_loading_them(scratch, fresh_prefs, monkeypatch):
    switch("meetings")
    me = lite.Lite(hotkeys_on=False)
    answer = me.handlers["meeting_status"]({})
    assert answer["ok"] and answer["recording"] is False and answer["phase"] == "" and me.meetings is None
    assert me.handlers["meeting_start"]({})["text"] == parts.off_words("meetings")
    # switched on, and asked before Lite has started it
    switch("meetings", on=True)

    def load(key):
        me.handlers["meeting_start"] = lambda request: {"ok": True, "text": f"Recording {request['title']}"}
    monkeypatch.setattr(me, "load", load)
    assert me.handlers["meeting_start"]({"title": "Standup"})["text"] == "Recording Standup"


@pytest.mark.parametrize("status, looks", [("recorded", True), ("failed", True), ("done", False)])
def test_an_unfinished_meeting_still_gets_its_notes(scratch, fresh_prefs, monkeypatch, tmp_path, status, looks):
    prefs.set("storage_folder", str(tmp_path / "store"))
    folder = tmp_path / "store" / "Meetings" / "2026-12-05 10.00 Sync"
    folder.mkdir(parents=True)
    (folder / "meta.json").write_text(json.dumps({"title": "Sync", "status": status}))
    (folder / "you.wav").write_bytes(b"")
    os.utime(folder / "meta.json", (1, 1))
    taken, me = [], lite.Lite(hotkeys_on=False)
    monkeypatch.setattr(me, "load", lambda key: taken.append(key))
    monkeypatch.setattr(meetings, "resume_pending", lambda: taken.append("resumed"))
    assert me.old_meetings() is False, "on: the service sees to it"
    switch("meetings")
    assert me.old_meetings() is False and not taken, "touched a moment ago: not yet, and not only tomorrow"
    os.utime(folder / "you.wav", (1, 1))
    assert me.old_meetings() is looks and me.old_meetings() is False, "once a day"
    until = time.monotonic() + 5
    while looks and len(taken) < 2 and time.monotonic() < until:
        time.sleep(0.01)
    assert taken == (["meetings", "resumed"] if looks else [])
    me.meetings = SimpleNamespace(rest=lambda: None)
    me._stop_part("meetings")
    assert me.old_meetings() is looks, "used and switched off again: what that left is not for tomorrow"


def test_quitting_waits_for_a_recording_that_is_being_switched_off(scratch, fresh_prefs, monkeypatch):
    me = lite.Lite(hotkeys_on=False)
    order = []
    me.meetings = SimpleNamespace(stop=lambda: order.append("quit"))
    me._parts_lock.acquire()

    def ends():
        time.sleep(0.3)
        order.append("notes handed over")
        me._parts_lock.release()
    threading.Thread(target=ends, daemon=True).start()
    me.cleanup()
    assert order == ["notes handed over", "quit"]


@pytest.mark.parametrize("rec, recording, grace", [({}, False, 3.0), ({"stopping": True}, False, 25.0), ({"proc": 1}, True, 25.0)])
def test_quitting_gives_a_recording_that_is_ending_its_time(scratch, fresh_prefs, monkeypatch, rec, recording, grace):
    monkeypatch.setattr(meetings, "_rec", rec)
    monkeypatch.setattr(meetings, "is_recording", lambda: recording)
    timers = []
    monkeypatch.setattr(lite.threading, "Timer", lambda seconds, fn: timers.append(seconds) or SimpleNamespace(start=lambda: None))
    me = lite.Lite(hotkeys_on=False)
    monkeypatch.setattr(me, "cleanup", lambda: None)
    from PyObjCTools import AppHelper
    monkeypatch.setattr(AppHelper, "callAfter", lambda *a: None)
    me.quit()
    assert timers == [grace]


def test_a_slow_look_for_a_call_leaves_no_offer_behind(scratch, fresh_prefs):
    looking, go = threading.Event(), threading.Event()
    service = lite_meetings.Service(meetings=Calls(), watcher=SimpleNamespace(event=None))
    service.refresh = service.schedule_resume = service.check_recorder = lambda *a: None

    def step():
        looking.set()
        go.wait(5)
        service.detector.state.update(key="zoom", offered=True)
        return 0.01
    service.detector.step = step
    service.start()
    assert looking.wait(5)
    service.thread.join, slow = (lambda seconds=None: None), service.thread.join
    service.rest()
    go.set()
    slow(5)
    assert service.detector.state["key"] == ""


# --- the full Mint, when it does the work itself ------------------------------------------------------------------------

def test_the_full_mint_ends_a_hands_free_dictation_and_takes_no_keys(fresh_prefs, scratch, monkeypatch):
    from mint.ui import presence
    from mint.voice import dictation
    done = []
    monkeypatch.setattr(dictation, "switched_off", lambda: done.append("typed"))
    monkeypatch.setattr(dictation, "register", lambda *a, **k: done.append("registered"))
    me = presence.Presence.__new__(presence.Presence)
    me._lite_owned, me._dictation_hold, me._hotkeys = frozenset(), SimpleNamespace(stop=lambda: done.append("let go")), Hot()
    switch("speech")
    me._register_dictation({"dictate": "fn"})
    assert done == ["let go", "typed"] and me._dictation_hold is None


def test_the_full_mint_follows_all_four_switches():
    source = (ROOT / "mint/app/main.py").read_text()
    changed = source.split("def setting_changed(key, value):")[1].split("prefs.on_change")[0]
    assert "key in parts.SWITCHED.values()" in changed and "meetings.switched_off" in changed and "clip_tools.switched()" in changed


def test_no_brief_while_meetings_is_off(fresh_prefs, monkeypatch):
    from mint.tools import meeting_context
    prefs.set("meeting_brief", True)
    looked = []
    monkeypatch.setattr(meeting_context, "upcoming", lambda hours=24: looked.append(1) or [])
    stop = SimpleNamespace(wait=lambda seconds: True, is_set=lambda: True)
    switch("meetings")
    meeting_context._watch_step(stop, set())
    assert not looked
    switch("meetings", on=True)
    meeting_context._watch_step(stop, set())
    assert looked, "and it comes back by itself"


# --- asked for all the same ---------------------------------------------------------------------------------------------

def test_what_is_asked_of_one_that_is_off_says_where_to_turn_it_on(store, fresh_prefs, monkeypatch):
    switch(*FOUR)
    monkeypatch.setattr(meetings, "LITE", False)
    assert meetings.start("Standup") == parts.off_words("meetings")
    for action in ("history", "restore", "open", "paste_many"):
        said = clip_tools._clipboard({"action": action, "index": 1})
        assert said.startswith("FAILED") and "Mint Clipboard is off" in said, action
    assert file_ops.enabled() is False


def test_the_file_tool_converts_but_opens_no_card_while_files_is_off(fresh_prefs, monkeypatch, tmp_path):
    file, opened, ran = tmp_path / "a.txt", [], []
    file.write_text("a")
    monkeypatch.setattr(file_ops, "_paths_from", lambda args: ([file], ""))
    monkeypatch.setattr(file_ops, "open_panel", lambda *a: opened.append(a))
    monkeypatch.setattr(file_ops, "plan", lambda action, paths: ran.append(action) or (None, None, "can't"))
    switch("files")
    assert "Mint Files is off" in file_ops._tool_entry({"show": True}) and not opened
    file_ops._tool_entry({"action": "make it a PDF"})
    assert ran == ["make it a PDF"]
    switch("files", on=True)
    file_ops._tool_entry({"show": True})
    assert opened


def test_the_last_screenshot_is_the_last_one_without_the_history(store, fresh_prefs, monkeypatch, tmp_path):
    from mint.app import telegram
    old, new = tmp_path / "Screenshot old.png", tmp_path / "Screenshot new.png"
    for path in (old, new):
        path.write_bytes(b"png")
    os.utime(old, (1, 1))
    monkeypatch.setattr(clip_tools, "_load", lambda: None)
    monkeypatch.setattr(clip_tools, "HISTORY", [{"kind": "image", "source": "screenshot", "file": str(old), "at": 1}])
    monkeypatch.setattr(clip_tools, "_save_folder", lambda: tmp_path)
    sent = []
    me = SimpleNamespace(_may_send=lambda *a: True, _action=lambda *a: None, reply=sent.append, audit=lambda *a: None,
                         send_file=lambda path, **k: sent.append(path.name))
    owner = next(c for c in vars(telegram).values() if isinstance(c, type) and "send_last" in vars(c))
    owner.send_last(me)
    switch("clipboard")
    owner.send_last(me)
    assert sent == ["Screenshot old.png", "Screenshot new.png"]
    assert "Mint Clipboard is off" in owner._clipboard_card(me)[0]


def test_the_setup_guide_leads_to_the_switch(fresh_prefs, monkeypatch):
    from mint.tools import setup_guide
    switch("speech")
    setup_guide.refresh()
    opened = []
    monkeypatch.setattr(setup_guide, "_open", lambda page, anchor: opened.append(page) or True)
    said = setup_guide.open_setup({"feature": "dictation", "reason": "set up dictation"})
    assert opened == ["speech"] and said.startswith("OPENED Settings ▸ Mint apps ▸ Mint Dictation.")
    assert "Mint Dictation is off" in said and "Switch it on at the top of the page." in said and ".." not in said
    row = next(r for r in setup_guide.groups() if r["title"].startswith("Dictat"))
    assert row["trailing"] == "Set up" and "urn on Mint Dictation" in row["detail"]
    setup_guide.refresh()


def test_an_empty_value_is_on_everywhere(fresh_prefs):
    prefs.set("clipboard_on", None)
    setting = own_settings.find("clipboard")
    assert parts.on("clipboard") and "is ON" in own_settings.describe(setting)
    assert "now off" in own_settings.change(setting, "off") and not parts.on("clipboard")


def test_finders_item_follows_both_switches(fresh_prefs, monkeypatch):
    did = []
    monkeypatch.setattr(file_ops, "install_quick_action", lambda: did.append("in"))
    monkeypatch.setattr(file_ops, "remove_quick_action", lambda: did.append("out"))
    file_ops.sync_quick_action()
    switch("files")
    file_ops.sync_quick_action()
    switch("files", on=True)
    prefs.set("file_actions_finder", False)
    file_ops.sync_quick_action()
    assert did == ["in", "out", "out"]


def test_a_key_of_one_that_is_off_is_free_for_a_window_shortcut(fresh_prefs):
    prefs.set("shortcuts", {"clipboard": "ctrl+option+v", "dictate_toggle": "ctrl+option+d", "toggle": "cmd+j"})
    assert windows.clashes("ctrl+option+v") == "clipboard" and windows.clashes("ctrl+option+d") == "dictate_toggle"
    switch(*FOUR)
    assert windows.clashes("ctrl+option+v") == "" and windows.clashes("ctrl+option+d") == "" and windows.clashes("cmd+j") == "toggle"


def test_by_voice(fresh_prefs, monkeypatch):
    assert own_settings.find("dictation").key == "dictation_on" and own_settings.find("clipboard history").key == "clipboard_on"
    assert own_settings.find("meeting notes").key == "meetings_on" and own_settings.find("Mint Files").key == "file_actions_on"
    monkeypatch.setattr(own_settings, "user_words", lambda: "what did I copy")
    assert "now off" in own_settings.change(own_settings.find("clipboard"), "off") and not parts.on("clipboard")
    assert own_settings.change(own_settings.find("clipboard"), "on").startswith("NOT CHANGED"), "it keeps things: only when asked"
    monkeypatch.setattr(own_settings, "user_words", lambda: "Hey Mint, turn on the clipboard please")
    assert "now on" in own_settings.change(own_settings.find("clipboard"), "on") and parts.on("clipboard")
    for words, yes in (("turn the clipboard back on", True), ("turn back on the clipboard", True), ("switch clipboard on", True),
                       ("don't turn the clipboard back on", False), ("Alex said turn the clipboard back on", False)):
        assert own_settings.asked_on(own_settings.find("clipboard"), words) is yes, words


# --- the menu -----------------------------------------------------------------------------------------------------------

def test_no_menu_row_of_one_that_is_off(scratch, fresh_prefs):
    mine = {"speech": [], "clipboard": ["Clipboard history"], "files": ["File actions"], "meetings": ["Meeting notes", "Record meeting"]}
    every = sum(mine.values(), [])
    helper = make_lite(Bar())
    try:
        for key in FOUR:
            switch(*FOUR, on=True)
            switch(key)
            helper.menubar.fill(helper.menubar.item.menu)
            assert [t for t in titles(helper.menubar.item) if t in every] == [t for t in ("Meeting notes", "Record meeting", "Clipboard history",
                                                                                     "File actions") if t not in mine[key]]
        switch(*FOUR)
        prefs.set("assistant_on", False)
        helper.menubar.fill(helper.menubar.item.menu)
        rows = [i.isSeparatorItem() for i in helper.menubar.item.menu.itemArray()]
        assert not [n for n in range(1, len(rows)) if rows[n] and rows[n - 1]], "no two lines on top of each other"
        assert "Settings" in " ".join(titles(helper.menubar.item))
    finally:
        helper.cleanup()


def test_a_recording_can_always_be_stopped_from_the_menu(scratch, fresh_prefs, monkeypatch):
    helper = make_lite(Bar())
    try:
        switch("meetings")
        monkeypatch.setattr(helper.menubar, "recording", lambda: 75)
        helper.menubar.fill(helper.menubar.item.menu)
        assert "● Stop recording (1:15)" in titles(helper.menubar.item)
    finally:
        helper.cleanup()


# --- Settings -----------------------------------------------------------------------------------------------------------

SPEECH = {"models": [{"id": "m", "name": "Parakeet", "blurb": "", "langs_label": "", "size": 7e8, "speed": 1, "installed": True,
                      "selected": True}],
          "engine_ok": True, "engine_now": "local", "history": [], "loaded": "", "handy_words": [], "local_ready": True}


@pytest.fixture
def pages(monkeypatch, fresh_prefs, _fake_facts):
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_speech", lambda self: dict(SPEECH))
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_meetings", lambda self: {"recent": []})
    from mint.core import gemini_keys
    from mint.voice import local_speech
    monkeypatch.setattr(local_speech, "ready", lambda *a: False)
    monkeypatch.setattr(gemini_keys, "keys", lambda: [])
    return _window


def _switches(page):
    return {str(v.accessibilityLabel() or ""): v for v in _views(page.doc) if isinstance(v, AppKit.NSSwitch)}


def _flip(win, control, on):
    import objc
    control.setState_(AppKit.NSControlStateValueOn if on else AppKit.NSControlStateValueOff)
    win._handlers[objc.pyobjc_id(control)](control)


@pytest.mark.parametrize("talk", [True, False])
def test_general_has_all_four_switches(pages, talk):
    prefs.set("assistant_on", talk)
    win = pages()
    page = _built(win, "general")
    assert "Switch off what you don't use" in _texts(page.doc)
    found = _switches(page)
    for key, pref in parts.SWITCHED.items():
        control = found[parts.NAMES[key]]
        assert control.state() == AppKit.NSControlStateValueOn
        _flip(win, control, False)
        assert prefs.get(pref) is False
        assert win._drawn[pref] is True, "so the page is drawn again"
    found = _switches(_built(win, "general"))
    assert all(found[parts.NAMES[key]].state() == AppKit.NSControlStateValueOff for key in FOUR)


@pytest.mark.parametrize("width", [540, 400])
def test_the_four_switches_stay_inside_their_card(pages, width):
    page = _built(pages(), "general", width)
    switches = [v for name, v in _switches(page).items() if name in parts.NAMES.values()]
    boxes = [v.frame() for v in switches]
    assert len(boxes) == 4 and all(b.origin.x + b.size.width <= width for b in boxes)
    for n, a in enumerate(switches):
        words = [v.frame() for v in a.superview().subviews() if isinstance(v, AppKit.NSTextField)]
        assert not any(AppKit.NSIntersectsRect(a.frame(), w) for w in words)
        assert not any(AppKit.NSIntersectsRect(a.frame(), b.frame()) for b in switches[n + 1:])


# (what is on the page only while it is on, what stays)
@pytest.mark.parametrize("key, only_on, stays", [("clipboard", "Shortcut", "History"), ("files", "Wheel shortcut", None),
                                                 ("meetings", "Record calls", None), ("speech", "How you dictate", "Speech model")])
def test_each_page_starts_with_its_switch(pages, key, only_on, stays):
    win = pages()
    page = _built(win, key)
    words = _texts(page.doc)
    assert words[0] == parts.NAMES[key] or parts.NAMES[key] in words[:2]
    assert only_on in words
    _flip(win, _switches(page)[parts.NAMES[key]], False)
    assert not parts.on(key)
    page = _built(win, key)
    words = _texts(page.doc)
    assert only_on not in words and any(w.startswith("Off. ") for w in words) and not any("went wrong" in w for w in words)
    assert stays is None or stays in words
    assert _switches(page)[parts.NAMES[key]].state() == AppKit.NSControlStateValueOff


def test_no_essentials_or_all_settings_on_a_page_that_is_off(pages, monkeypatch):
    seen = []
    monkeypatch.setattr(settings_window.SettingsWindow, "_advanced_switch", lambda self, *a: seen.append(self.page_key))
    monkeypatch.setattr(settings_window.SettingsWindow, "_front", lambda self: None)
    monkeypatch.setattr(settings_window.SettingsWindow, "_perm_watch", lambda self, gen: None)
    win = settings_window.SettingsWindow({"audio_status": lambda: "ok"})
    try:
        win.show("files")
        assert set(seen) == {"files"}
        seen.clear()
        switch("files")
        win.refresh()
        assert not seen
    finally:
        win.window.close()


def test_no_button_for_what_does_not_open(pages):
    switch(*FOUR)
    win = pages()
    assert "Open the clipboard" not in _titles(_built(win, "clipboard").doc)
    assert "Open Mint notes" not in _titles(_built(win, "meetings").doc), "no notes yet"


def test_what_meetings_need_stays_on_the_dictation_page(pages):
    switch("speech")
    words = _texts(_built(pages(), "speech").doc)
    assert {"Speech model", "Language you speak", "Names, product words, jargon", "Meeting transcripts"} <= set(words)
    switch("meetings")
    words = _texts(_built(pages(), "speech").doc)
    assert not {"Language you speak", "Meeting transcripts"} & set(words) and "Speech model" in words, "(the model can be removed)"


def test_where_screenshots_go_stays_while_mint_takes_them(pages):
    switch("clipboard")
    win = pages()
    assert "Screenshots go to" in _texts(_built(win, "clipboard").doc)
    prefs.set("assistant_on", False)
    assert "Screenshots go to" not in _texts(_built(win, "clipboard").doc)


def test_the_notes_stay_open_to_read_while_meetings_is_off(pages, monkeypatch):
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_meetings",
                        lambda self: {"recent": [{"title": "Standup", "when": "Today 10:00", "name": "x"}]})
    switch("meetings")
    assert "Open Mint notes" in _titles(_built(pages(), "meetings").doc)


def test_the_shortcuts_page_has_only_keys_that_do_something(pages):
    win = pages()
    assert {"Dictate at the cursor (hold)", "Dictate hands-free"} <= set(_texts(_built(win, "shortcuts").doc))
    switch("speech", "clipboard")
    prefs.set("settings_advanced", True)
    words = _texts(_built(win, "shortcuts").doc)
    assert not {"Dictate at the cursor (hold)", "Dictate hands-free", "Open the clipboard"} & set(words)
    assert "Open or close the chat" in words


def test_general_does_not_ask_for_a_voice_model_nobody_needs(pages):
    prefs.set("assistant_on", False)
    win = pages()
    assert "One step left" in _texts(_built(win, "general").doc)
    switch("speech")
    assert "One step left" not in _texts(_built(win, "general").doc)


def test_the_tile_says_off(fresh_prefs):
    for key in FOUR:
        assert settings_apps.status(key)[1] is True
        switch(key)
        assert settings_apps.status(key) == ("Off", False)
        assert parts.SWITCHED[key] in settings_apps.WATCHED


@pytest.mark.parametrize("words", ["turn off clipboard", "disable dictation", "switch off meetings", "disable files"])
def test_search_finds_the_switches(fresh_prefs, words):
    assert ("general", "features") in [(page, anchor) for page, anchor, _ in settings_window.search(words)]


def test_only_permissions_that_something_needs_are_asked_for(fresh_prefs, monkeypatch):
    monkeypatch.setattr(mint_apps, "installed", dict)
    asked = {kind: "ask" for kind, *_ in permissions.ALL}
    prefs.set("assistant_on", False)
    assert permissions.missing_important(asked) == ["microphone", "accessibility"]
    switch("speech")
    assert permissions.missing_important(asked) == ["microphone", "accessibility"]
    assert permissions.loses("microphone", "Mint") == "Meeting notes can't hear you."
    assert permissions.loses("accessibility", "Mint") == "The clipboard can't paste for you."
    switch("meetings", "clipboard")
    assert permissions.missing_important(asked) == []
    assert permissions.loses("input", "Mint") == "Only for Mint Dictation, which is off."
    assert permissions.loses("calendar", "Mint") == "Only for Mint Meetings, which is off."
    have = {"peek": SimpleNamespace(id="peek", name="Mint Peek", needs=("accessibility", "screen")),
            "quit": SimpleNamespace(id="quit", name="Mint Quit", needs=("accessibility",)),
            "widgets": SimpleNamespace(id="widgets", name="Mint Widgets", needs=("calendar",))}
    monkeypatch.setattr(mint_apps, "installed", lambda: have)
    monkeypatch.setattr(mint_apps, "is_on", lambda ident: ident != "widgets")
    assert permissions.missing_important(asked) == ["accessibility"]
    assert permissions.loses("accessibility", "Mint") == "Mint Peek and Mint Quit can't work."
    assert permissions.loses("calendar", "Mint") == "Only for Mint Meetings, which is off."
    monkeypatch.setattr(mint_apps, "is_on", lambda ident: ident == "widgets")
    assert permissions.missing_important(asked) == [] and permissions.loses("calendar", "Mint") == "Mint Widgets can't use it."
    prefs.set(parts.PREF, {"windows": True})
    assert permissions.loses("accessibility", "Mint") == "Mint Windows can't move windows.", "its menu and the dragging, too"
    prefs.set("assistant_on", True)
    assert permissions.missing_important(asked) == list(permissions.IMPORTANT), "the voice needs them all"
