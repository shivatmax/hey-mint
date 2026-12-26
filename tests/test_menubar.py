# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The menu bar icon (Dec 2026): Mint Lite owns it, so something on screen always says Hey Mint is installed and running.

No window server: the status bar is a fake that hands out real (unattached) NSStatusItem stand-ins, the hooks are fakes,
the full Mint's side is Presence with a fake bar. Nothing is drawn in the user's menu bar.
"""
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

import AppKit
import pytest

try:
    from mint.app import lite, lite_client, main as app_main
    from mint.core import prefs
    from mint.tools import clipboard as clip_tools
    from mint.tools import meetings
    from mint.ui import menubar
    from mint.ui import presence as ui
    from mint.voice import dictation
except ImportError:
    from mint import clip_tools, dictation, lite, lite_client, meetings, menubar, prefs, ui
    from mint import main as app_main

ROOT = Path(lite.__file__).resolve().parents[2 if "app" in Path(lite.__file__).parts[-2:-1] else 1]


class Item:
    def __init__(self):
        self.menu = None
        self._button = AppKit.NSButton.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 30, 24))

    def button(self):
        return self._button

    def setMenu_(self, menu):
        self.menu = menu


class Bar:
    """What NSStatusBar.systemStatusBar() is in these tests."""

    def __init__(self):
        self.items, self.removed = [], []

    def statusItemWithLength_(self, length):
        self.items.append(Item())
        return self.items[-1]

    def removeStatusItem_(self, item):
        self.items.remove(item)
        self.removed.append(item)

    def count(self):
        return len(self.items)


@pytest.fixture(autouse=True)
def scratch(monkeypatch):
    folder = Path(tempfile.mkdtemp(prefix="mb", dir="/tmp"))
    monkeypatch.setenv("MINT_LITE_DIR", str(folder))
    monkeypatch.setattr(lite_client, "_in_lite", [False])
    monkeypatch.setattr(prefs, "name", lambda: "Mint")
    for owner, name in ((dictation, "NO_SDK"), (dictation, "PILL_ALWAYS"), (dictation, "LEVEL_HOOK"), (clip_tools, "LITE"),
                        (meetings, "LITE"), (dictation._rec, "on_change")):          # (Lite.init sets these for good)
        monkeypatch.setattr(owner, name, getattr(owner, name))
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def pref(monkeypatch):
    values = {}
    real = prefs.get

    def get(key):
        return values[key] if key in values else real(key)
    monkeypatch.setattr(prefs, "get", get)
    return values


def titles(item):
    return [i.title() for i in item.menu.itemArray() if not i.isSeparatorItem()]


def row(item, title):
    return next(i for i in item.menu.itemArray() if i.title() == title)


def make_lite(bar, **kw):
    helper = lite.Lite(hotkeys_on=False, menubar_on=True, bar=bar, **kw)
    helper.init()
    return helper


def test_the_icon_defaults_to_on_and_has_a_settings_row():
    assert prefs.DEFAULTS["menubar_icon"] is True
    for name in ("settings_window.py", "settings.py"):
        path = Path(ROOT) / "mint" / ("ui" if name == "settings.py" else "") / name
        if path.exists():
            assert '"menubar_icon"' in path.read_text()
            break
    else:
        pytest.skip("settings source not found")


def test_lite_shows_the_item_when_the_full_mint_is_absent(scratch):
    bar = Bar()
    helper = make_lite(bar)
    try:
        assert bar.count() == 1 and helper.menubar.shown
        item = bar.items[0]
        assert titles(item)[0] == "Mint is resting - say 'Hey Mint'"
        assert titles(item)[1:] == ["Talk to Mint", "Meeting notes", "Record meeting", "Clipboard history",
                                    "File actions", "Pause everything", "Settings", "More", "Quit Hey Mint"]
        assert "menubar" in helper.owned()
        assert "menubar" in lite_client.read_owner()["owns"]          # the full Mint reads this and draws none
        assert item.button().image() is not None                        # the face, not a bare glyph
    finally:
        helper.cleanup()


def test_the_status_line_follows_the_full_mint_on_events_only(scratch):
    bar = Bar()
    helper = make_lite(bar)
    try:
        item = bar.items[0]
        assert helper._face({"state": "awake", "pid": os.getpid()}) == {"ok": True}
        assert helper.mint_pid == os.getpid()
        helper.menubar.fill(item.menu)                                  # (the menu does this each time it opens)
        assert titles(item)[0] == "Listening"
        assert bar.count() == 1                                         # still one icon
        helper.mint_gone(os.getpid())                                   # the kernel's exit event
        helper.menubar.fill(item.menu)
        assert titles(item)[0].startswith("Mint is resting")
    finally:
        helper.cleanup()


def test_the_kernel_watch_notices_the_full_mint_ending(scratch):
    import subprocess
    import sys
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    bar = Bar()
    helper = make_lite(bar)
    try:
        assert helper._face({"state": "thinking", "pid": proc.pid})["ok"]
        assert helper.mint_pid == proc.pid
        proc.kill()
        proc.wait()
        deadline = time.time() + 5
        while helper.mint_pid and time.time() < deadline:
            time.sleep(0.05)
        assert helper.mint_pid == 0
    finally:
        proc.kill()
        helper.cleanup()


def test_a_bad_face_request_is_refused(scratch):
    helper = make_lite(Bar())
    try:
        assert not helper._face({"state": "nonsense", "pid": os.getpid()})["ok"]
        assert not helper._face({"state": "awake", "pid": 1})["ok"]
        assert not helper._face({"state": "awake", "pid": "x"})["ok"]
        assert not helper._face({"state": "awake", "pid": 99999999})["ok"]
        assert helper.mint_pid == 0
    finally:
        helper.cleanup()


def _faces_sent():
    """The threads that tell Lite have finished (however long this Mac took to run them)."""
    for thread in [t for t in threading.enumerate() if t.name == "menubar-face"]:
        thread.join(30)
        assert not thread.is_alive()


def presence_with(bar, monkeypatch, owned):
    monkeypatch.setattr(ui, "_status_bar", lambda: bar)
    p = ui.Presence(show_hud=False)
    p._handler = ui._Handler.alloc().initWithOwner_(p)
    p._lite_owned = frozenset(owned)
    return p


def test_there_is_no_second_icon_when_the_full_mint_is_up(scratch, monkeypatch):
    bar = Bar()
    helper = make_lite(bar)
    try:
        assert bar.count() == 1
        p = presence_with(bar, monkeypatch, lite_client.owned_jobs())
        assert "menubar" in p._lite_owned
        p._sync_item()
        assert bar.count() == 1 and p._item is None                    # Lite's is the only one
    finally:
        helper.cleanup()


def test_the_full_mint_draws_its_own_icon_only_while_no_lite_owns_it(scratch, monkeypatch):
    bar = Bar()
    p = presence_with(bar, monkeypatch, [])
    p._sync_item()
    assert bar.count() == 1 and p._item is not None                    # the fallback: Lite is not running
    p._lite_owned = frozenset({"menubar"})                             # Lite came back
    p._sync_item()
    assert bar.count() == 0 and p._item is None
    p._lite_owned = frozenset()                                        # and went again
    p._sync_item()
    assert bar.count() == 1


def test_the_full_mint_tells_lite_its_state_instead_of_drawing_it(scratch, monkeypatch):
    _faces_sent()                                                      # (an earlier test's thread would tell its state here)
    sent = []
    monkeypatch.setattr(lite_client, "request", lambda cmd, timeout=2.0, path=None, **a: sent.append((cmd, a)) or {"ok": True})
    p = presence_with(Bar(), monkeypatch, ["menubar"])
    p._state = "thinking"
    p._apply_face()
    _faces_sent()
    assert sent == [("face", {"state": "thinking", "pid": os.getpid()})]
    p._apply_face()                                                    # unchanged: nothing more is sent
    _faces_sent()
    assert len(sent) == 1


def test_the_full_mint_keeps_its_own_face_when_it_has_the_icon(scratch, monkeypatch):
    sent = []
    monkeypatch.setattr(lite_client, "request", lambda *a, **k: sent.append(a) or {"ok": True} if a[0] == "face" else {"ok": False})
    bar = Bar()
    p = presence_with(bar, monkeypatch, [])
    p._sync_item()
    p._state = "awake"
    p._apply_face()
    assert bar.items[0].button().image() is not None and sent == []


def test_the_menu_rows_call_the_right_hooks(scratch):
    calls = []
    hooks = {n: (lambda n=n: calls.append(n)) for n in menubar.HOOKS}
    bar = Bar()
    shown = menubar.MenuBarItem(hooks, bar=bar)
    shown.show()
    item = bar.items[0]
    for title, hook in (("Talk to Mint", "talk"), ("Record meeting", "record"), ("Clipboard history", "clipboard"), ("File actions", "files"),
                        ("Meeting notes", "notes"), ("Pause everything", "pause"), ("Settings", "settings"), ("Quit Hey Mint", "quit")):
        calls.clear()
        shown.target.fire_(row(item, title))
        assert calls == [hook], title
    assert not row(item, "Mint is resting - say 'Hey Mint'").isEnabled()           # the status line does nothing


def test_the_real_hooks_ask_the_ear_and_the_windows(scratch, monkeypatch):
    try:
        from mint.tools import file_ops
        from mint.ui import clipboard_window
    except ImportError:
        from mint import clipboard_window, file_ops
    posted, shown = [], []
    monkeypatch.setattr(file_ops, "_post_open", lambda reason: posted.append(reason))
    monkeypatch.setattr(file_ops, "open_settings", lambda page="files": posted.append("settings:" + page))
    monkeypatch.setattr(file_ops, "hotkey", lambda: shown.append("files"))
    monkeypatch.setattr(lite.Lite, "open_notes", staticmethod(lambda: shown.append("notes")))
    monkeypatch.setattr(clipboard_window, "show", lambda: shown.append("clipboard"))
    helper = lite.Lite(hotkeys_on=False, menubar_on=True, bar=Bar())
    hooks = helper.menu_hooks()
    quits = []
    monkeypatch.setattr(helper, "quit_app", lambda: quits.append(1))
    hooks = helper.menu_hooks()
    for name in ("talk", "settings", "clipboard", "files", "notes", "quit"):
        hooks[name]()
    assert posted == ["talk", "settings:general"] and shown == ["clipboard", "files", "notes"] and quits == [1]


@pytest.fixture
def flag(monkeypatch, tmp_path):
    path = tmp_path / "automation-state" / "paused-everything"
    monkeypatch.setattr(lite.Lite, "pause_flag", staticmethod(lambda: path))
    return path


def test_the_notes_window_opens_from_lite_without_the_full_mint(monkeypatch):
    try:
        from mint.ui import meeting_notes_window as notes
    except ImportError:
        from mint import meeting_notes_window as notes
    opened = []
    monkeypatch.setattr(notes, "open_notes", lambda *a, **k: opened.append(1))
    lite.Lite.open_notes()
    assert opened == [1]


def test_pause_everything_writes_the_flag_itself_while_the_full_mint_rests(scratch, flag, monkeypatch):
    try:
        from mint.tools import file_ops
        from mint.tools import automations
    except ImportError:
        from mint import automations, file_ops
    posted = []
    monkeypatch.setattr(file_ops, "_post_open", lambda reason: posted.append(reason))
    bar = Bar()
    helper = make_lite(bar)
    try:
        item = bar.items[0]
        assert not helper.paused() and "Pause everything" in titles(item)
        helper.toggle_pause()
        assert flag.exists() and helper.paused() and posted == []
        helper.menubar.fill(item.menu)
        assert "Resume everything" in titles(item) and "Pause everything" not in titles(item)
        monkeypatch.setattr(automations, "STATE_DIR", flag.parent)           # what automations.refused() reads
        monkeypatch.setattr(automations, "_halted", None)
        assert automations.halted() and "paused" in automations.refused()
        helper.toggle_pause()
        assert not flag.exists() and not helper.paused()
        helper.menubar.fill(item.menu)
        assert "Pause everything" in titles(item)
    finally:
        helper.cleanup()


def test_pause_everything_asks_the_full_mint_when_it_is_up(scratch, flag, monkeypatch):
    try:
        from mint.tools import file_ops
    except ImportError:
        from mint import file_ops
    posted = []
    monkeypatch.setattr(file_ops, "_post_open", lambda reason: posted.append(reason))
    helper = make_lite(Bar())
    try:
        helper._face({"state": "awake", "pid": os.getpid()})
        helper.toggle_pause()
        assert posted == ["pause"] and flag.exists()                       # the flag too: Mint's follow_flag reconciles it
        helper.toggle_pause()
        assert posted == ["pause", "resume"] and not flag.exists()
    finally:
        helper.cleanup()


def test_the_full_mint_answers_pause_and_resume(monkeypatch):
    try:
        from mint.tools import automations
    except ImportError:
        from mint import automations
    calls = []
    monkeypatch.setattr(automations, "halt", lambda on, source="": calls.append((on, source)))
    app_main.halt_from_menu(True)
    app_main.halt_from_menu(False)
    deadline = time.time() + 3
    while len(calls) < 2 and time.time() < deadline:
        time.sleep(0.02)
    assert sorted(calls) == [(False, "menu bar"), (True, "menu bar")]


def test_opening_the_app_again_goes_to_settings():
    calls = []
    assert app_main.reopen_response(False, lambda: calls.append("resume"), lambda a, *r: calls.append(a)) == "settings"
    assert calls == ["open_settings"]
    calls.clear()
    assert app_main.reopen_response(True, lambda: calls.append("resume"), lambda a, *r: calls.append(a)) == "setup"
    assert calls == ["resume"]                                          # unfinished setup first


def swift(name):
    path = ROOT / "launcher" / "ear" / name
    if not path.exists():
        pytest.skip("launcher sources not here")
    return path.read_text()


def test_the_ear_routes_a_reopen_to_settings_and_has_no_icon_of_its_own():
    main, ui_src = swift("main.swift"), swift("EarUI.swift")
    reopen = main[main.index("func applicationShouldHandleReopen"):]
    reopen = reopen[:reopen.index("\n    }\n")]
    assert 'launch(reason: "settings")' in reopen and 'launch(reason: "console")' not in reopen
    assert "local.mint.reopen" in reopen                                 # a running Mint answers with Settings
    assert "func syncItem(wanted: Bool" in ui_src                        # its small icon exists only while Lite owns none


def test_the_pref_off_means_no_icon_anywhere(scratch, pref, monkeypatch):
    pref["menubar_icon"] = False
    bar = Bar()
    helper = make_lite(bar)
    try:
        assert bar.count() == 0 and helper.menubar is None
        assert "menubar" not in helper.owned()
        assert "menubar" not in lite_client.read_owner()["owns"]
        p = presence_with(bar, monkeypatch, [])                         # (and the full Mint draws none either)
        p._sync_item()
        assert bar.count() == 0
        pref["menubar_icon"] = True                                      # switched on in Settings: Lite shows it at once
        helper.sync_menubar()
        assert bar.count() == 1 and "menubar" in lite_client.read_owner()["owns"]
        pref["menubar_icon"] = False
        helper.sync_menubar()
        assert bar.count() == 0 and "menubar" not in lite_client.read_owner()["owns"]
    finally:
        helper.cleanup()


def test_nothing_in_the_menu_bar_code_runs_on_a_timer():
    source = (Path(menubar.__file__)).read_text()
    for banned in ("NSTimer", "threading.Timer", "callLater", "scheduledTimer"):
        assert banned not in source


def test_the_face_is_shared_not_copied():
    assert ui.FACES is menubar.FACES and ui.face_image is menubar.face_image


# --- audit round: restarts, a loading Mint, the old menu's useful rows ---------------------------------------------------

def write_lite_file(folder, pid=None, owns=("dictation", "menubar")):
    import json
    tmp = Path(folder) / "lite.pid.tmp"
    tmp.write_text(json.dumps({"pid": os.getpid() if pid is None else pid, "ppid": 1, "started": time.time(),
                               "owns": list(owns), "pstart": lite_client.process_start(os.getpid())}))
    os.replace(tmp, Path(folder) / "lite.pid")                          # a new file: a new inode, like claim()


def test_a_restarted_lite_gets_the_face_again_though_it_owns_the_same_jobs(scratch, monkeypatch):
    sent = []
    monkeypatch.setattr(lite_client, "request", lambda cmd, timeout=2.0, path=None, **a: sent.append((cmd, a["state"])) or {"ok": True})
    write_lite_file(scratch)
    p = presence_with(Bar(), monkeypatch, ["menubar"])
    p._look_for_lite()
    p._state = "awake"
    p._apply_face()
    deadline = time.time() + 3
    while not sent and time.time() < deadline:
        time.sleep(0.02)
    assert sent == [("face", "awake")]
    write_lite_file(scratch)                                            # Lite restarted: same jobs, new file
    p.watch_lite()
    deadline = time.time() + 3
    while len(sent) < 2 and time.time() < deadline:
        time.sleep(0.02)
    assert sent == [("face", "awake")] * 2


def test_a_failed_face_push_is_tried_again_by_the_poll(scratch, monkeypatch):
    answers = [{"ok": False, "error": "busy"}, {"ok": True}]
    sent = []
    monkeypatch.setattr(lite_client, "request", lambda cmd, timeout=2.0, path=None, **a: sent.append(a["state"]) or answers.pop(0))
    write_lite_file(scratch)
    p = presence_with(Bar(), monkeypatch, ["menubar"])
    p._look_for_lite()
    p._state = "thinking"
    p._apply_face()
    deadline = time.time() + 3
    while not sent and time.time() < deadline:
        time.sleep(0.02)
    time.sleep(0.2)
    assert sent == ["thinking"] and p._face_sent is None
    p.watch_lite()                                                      # the 2 s poll
    deadline = time.time() + 3
    while len(sent) < 2 and time.time() < deadline:
        time.sleep(0.02)
    assert sent == ["thinking", "thinking"]


def test_the_full_mint_leaves_a_pid_file_that_lite_reads_to_know_it_is_up(scratch):
    assert not lite_client.mint_running()
    lite_client.write_mint_pid()
    assert lite_client.mint_running() == os.getpid()
    lite_client.clear_mint_pid()
    assert not lite_client.mint_running()


def test_pause_asks_a_full_mint_that_never_pushed_its_face(scratch, flag, monkeypatch):
    try:
        from mint.tools import file_ops
    except ImportError:
        from mint import file_ops
    posted = []
    monkeypatch.setattr(file_ops, "_post_open", lambda reason: posted.append(reason))
    lite_client.write_mint_pid()                                        # up, but Lite (just restarted) heard nothing yet
    helper = make_lite(Bar())
    try:
        assert helper.mint_pid == 0 or helper.mint_pid == os.getpid()
        helper.mint_pid = 0
        helper.toggle_pause()
        assert posted == ["pause"] and flag.exists()
    finally:
        helper.cleanup()
        lite_client.clear_mint_pid()


def test_a_new_lite_adopts_a_running_full_mint_at_once(scratch):
    lite_client.write_mint_pid()
    bar = Bar()
    helper = make_lite(bar)
    try:
        assert helper.mint_pid == os.getpid()
        helper.menubar.fill(bar.items[0].menu)
        assert not titles(bar.items[0])[0].startswith("Mint is resting")
    finally:
        helper.cleanup()
        lite_client.clear_mint_pid()


def test_the_full_mint_follows_the_pause_flag_file(monkeypatch, tmp_path):
    try:
        from mint.tools import automations
    except ImportError:
        from mint import automations
    monkeypatch.setattr(automations, "STATE_DIR", tmp_path)
    monkeypatch.setattr(automations, "_halted", False)
    calls = []
    monkeypatch.setattr(automations, "halt", lambda on, source="": calls.append(on))
    automations.follow_flag()
    assert calls == []                                                  # nothing changed
    (tmp_path / "paused-everything").write_text("{}")                   # Lite's menu paused while Mint was not asked
    automations.follow_flag()
    assert calls == [True]
    monkeypatch.setattr(automations, "_halted", True)
    (tmp_path / "paused-everything").unlink()
    automations.follow_flag()
    assert calls == [True, False]


def test_lite_publishes_that_it_owns_the_icon_before_it_shows_it(scratch):
    seen = []

    class Spy(Bar):
        def statusItemWithLength_(self, n):
            seen.append(lite_client.read_owner())
            return super().statusItemWithLength_(n)
    helper = make_lite(Spy())
    try:
        assert seen and "menubar" in seen[0]["owns"]
    finally:
        helper.cleanup()


def test_the_full_mint_looks_again_at_who_owns_the_icon_when_it_makes_its_own(scratch, monkeypatch):
    bar = Bar()
    p = presence_with(bar, monkeypatch, [])                             # (its cached look is old)
    monkeypatch.setattr(lite_client, "owned_jobs", lambda: frozenset({"menubar"}))
    p._sync_item()
    assert bar.count() == 0


def test_the_menu_has_the_useful_rows_of_the_old_one_in_a_more_submenu(scratch):
    calls = []
    hooks = {n: (lambda n=n: calls.append(n)) for n in menubar.HOOKS}
    bar = Bar()
    shown = menubar.MenuBarItem(hooks, bar=bar)
    shown.show()
    more = row(bar.items[0], "More").submenu()
    assert [i.title() for i in more.itemArray() if not i.isSeparatorItem()] == ["Open chat", "Open log", "Report a problem", "More in Settings"]
    shown.set_state("awake", True)
    shown.fill(bar.items[0].menu)
    more = row(bar.items[0], "More").submenu()
    assert [i.title() for i in more.itemArray() if not i.isSeparatorItem()] == [
        "Open chat", "Go to sleep", "Restart Mint", "Open log", "Report a problem", "More in Settings"]
    for title, hook in (("Open chat", "chat"), ("Go to sleep", "sleep"), ("Open log", "log"),
                        ("Report a problem", "report")):
        calls.clear()
        shown.target.fire_(next(i for i in more.itemArray() if i.title() == title))
        assert calls == [hook], title


def test_the_status_line_is_the_real_state_label_and_record_shows_the_time(scratch):
    bar = Bar()
    seconds = [None]
    shown = menubar.MenuBarItem({}, bar=bar, recording=lambda: seconds[0])
    shown.show()
    for state, label in (("awake", "Listening"), ("thinking", "Thinking…"), ("paused", "Microphone off"),
                         ("speaking", "Speaking")):
        shown.set_state(state, True)
        shown.fill(bar.items[0].menu)
        assert titles(bar.items[0])[0] == label
    assert "Record meeting" in titles(bar.items[0])
    seconds[0] = 125
    shown.fill(bar.items[0].menu)
    assert "● Stop recording (2:05)" in titles(bar.items[0]) and "Record meeting" not in titles(bar.items[0])


def test_record_meeting_starts_and_stops_through_lites_own_meetings(scratch, monkeypatch):
    helper = make_lite(Bar())
    calls = []
    try:
        monkeypatch.setattr(helper.meetings, "record", lambda: calls.append("start"))
        monkeypatch.setattr(helper.meetings, "cmd_stop", lambda request: calls.append("stop") or {"ok": True})
        monkeypatch.setattr(helper, "recording_seconds", lambda: None)
        helper.toggle_recording()
        monkeypatch.setattr(helper, "recording_seconds", lambda: 5)
        helper.toggle_recording()
        deadline = time.time() + 3
        while len(calls) < 2 and time.time() < deadline:
            time.sleep(0.02)
        assert calls == ["start", "stop"]
    finally:
        helper.cleanup()


def test_the_extra_rows_ask_the_full_mint_through_the_ear(scratch, monkeypatch):
    try:
        from mint.tools import file_ops
    except ImportError:
        from mint import file_ops
    posted = []
    monkeypatch.setattr(file_ops, "_post_open", lambda reason: posted.append(reason))
    hooks = lite.Lite(hotkeys_on=False, menubar_on=True, bar=Bar()).menu_hooks()
    hooks["chat"]()
    hooks["sleep"]()
    assert posted == ["console", "sleep"]


def ms(seconds):
    return int(seconds * 1000)


def test_a_running_mint_answers_chat_and_sleep_and_pending_opens():
    calls = []
    fire = lambda a, *r: calls.append(a)                                 # noqa: E731
    now = time.time()
    lines = [f"{ms(now - 3)} settings", f"{ms(now - 2)} talk", f"{ms(now - 500)} settings", "junk", f"{ms(now - 1)} pause"]
    assert app_main.run_pending_opens(lines, fire, now=now) == ["settings", "talk"]
    assert calls == ["open_settings", "wake"]               # (old and unknown lines are dropped)


def test_pending_opens_replay_each_action_once_and_only_when_fresh():
    calls = []
    fire = lambda a, *r: calls.append(a)                                 # noqa: E731
    now = 10_000.0
    lines = [f"{ms(now - 5)} talk", f"{ms(now - 4)} settings", f"{ms(now - 3)} talk", f"{ms(now - 2)} talk",
             f"{ms(now + 30)} console", f"{ms(now - 121)} settings"]       # a future stamp, and one too old
    assert app_main.run_pending_opens(lines, fire, now=now) == ["settings", "talk"]     # last occurrence order, once each
    assert calls == ["open_settings", "wake"]
    calls.clear()
    assert app_main.run_pending_opens([f"{ms(now - 1)} settings"], fire, now=now, launch_reason="settings") == []   # already open
    assert calls == []
    many = [f"{ms(now - 1)} talk"] * 500 + [f"{ms(now - 1)} settings"]
    assert app_main.run_pending_opens(many, fire, now=now) == ["talk", "settings"]
    calls.clear()
    app_main.run_pending_opens([f"{ms(now - 1)} console"], fire, now=now)
    assert calls == ["console_open"]                                     # opens the chat; never toggles it closed


def test_the_pending_notes_are_one_file_each_and_always_cleared_at_start(tmp_path):
    (tmp_path / "pending-open.001.talk").write_text("1 talk")
    (tmp_path / "pending-open.002.settings").write_text("2 settings")
    (tmp_path / "other").write_text("x")
    assert app_main.take_pending_opens(tmp_path) == ["1 talk", "2 settings"]
    assert [p.name for p in tmp_path.iterdir()] == ["other"]
    assert app_main.take_pending_opens(tmp_path) == []
    for i in range(100):
        (tmp_path / f"pending-open.{i:03d}.talk").write_text(f"{i} talk")
    assert len(app_main.take_pending_opens(tmp_path)) == 20                  # the newest 20
    assert not list(tmp_path.glob("pending-open.*"))


def test_a_note_the_running_observers_also_heard_is_not_replayed():
    calls = []
    fire = lambda a, *r: calls.append(a)                                 # noqa: E731
    since = 100.4                                                          # taken just BEFORE the observers were registered
    lines = [f"{ms(99.9)} talk", f"{ms(100.399)} settings", f"{ms(100.4)} console", f"{ms(100.6)} talk"]
    assert app_main.run_pending_opens(lines, fire, now=101.0, since=since) == ["talk", "settings"]   # before it: replayed
    assert calls == ["wake", "open_settings"]                              # at or after it: the observer heard those live


def test_the_chat_opens_idempotently():
    opened = []
    p = ui.Presence(show_hud=False)

    class Hud:
        console_open = False
    p.hud = Hud()
    p._toggle_console = lambda: opened.append(1)
    p._open_console()
    assert opened == [1]
    p.hud.console_open = True
    p._open_console()
    assert opened == [1]                                                   # already open: left alone


def test_mint_says_its_opens_are_up_first_and_only_then_reads_the_queue():
    source = (ROOT / "mint" / ("app" if (ROOT / "mint" / "app").exists() else "") / "main.py").read_text()
    ready = source.index('"local.mint.opens-ready"')
    for observer in ('"local.mint.open", "talk"', '"local.mint.open", what'):
        assert source.index(observer) < ready, observer
    assert ready < source.index("take_pending_opens(lite_client") < source.index("write_mint_pid()")
    ui_file = ROOT / "mint" / "ui" / "presence.py" if (ROOT / "mint" / "ui").exists() else ROOT / "mint" / "ui.py"
    assert "write_mint_pid" not in ui_file.read_text()


def test_a_lite_that_was_killed_is_noticed_by_the_next_poll(scratch, monkeypatch):
    import subprocess
    import sys
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        write_lite_file(scratch, pid=proc.pid)
        monkeypatch.setattr(lite_client, "process_start", lambda pid: None)
        monkeypatch.setattr(lite_client, "request", lambda *a, **k: {"ok": True})
        bar = Bar()
        p = presence_with(bar, monkeypatch, [])
        p._look_for_lite()
        assert p._lite_has_menubar()
        p._sync_item()
        assert bar.count() == 0
        proc.kill()
        proc.wait()
        p.watch_lite()                                                    # the 2 s poll, long before the 30 s look
        assert not p._lite_has_menubar() and bar.count() == 1             # the fallback icon, not zero icons
    finally:
        proc.kill()


def test_the_log_and_report_rows_do_not_block_the_menu(scratch, monkeypatch):
    gate = threading.Event()
    ran = []
    monkeypatch.setattr(lite.Lite, "open_log", staticmethod(lambda: (gate.wait(3), ran.append("log"))))
    monkeypatch.setattr(lite.Lite, "report_problem", staticmethod(lambda: (gate.wait(3), ran.append("report"))))
    hooks = lite.Lite(hotkeys_on=False, menubar_on=True, bar=Bar()).menu_hooks()
    start = time.time()
    hooks["log"]()
    hooks["report"]()
    assert time.time() - start < 1 and ran == []                          # returned at once; the work is on a thread
    gate.set()
    deadline = time.time() + 3
    while len(ran) < 2 and time.time() < deadline:
        time.sleep(0.02)
    assert sorted(ran) == ["log", "report"]


def test_the_ear_keeps_queueing_until_mint_says_its_opens_are_up_and_restarts_lite_within_10_seconds():
    main, sup = swift("main.swift"), swift("LiteSupervisor.swift")
    assert "opensUp" in main and "local.mint.opens-ready" in main
    observer = main[main.index('Notification.Name("local.mint.open")'):]
    observer = observer[:observer.index("// Restart Mint from a script")]
    assert "!self.opensUp" in observer
    assert "pending-open." in main and ".tmp-pending-open" in main           # one file per note, written aside then renamed
    assert "atomically: true" not in main.split("func queueOpen")[1].split("func clearQueued")[0]
    assert '["settings", "talk", "console"].contains' in main                  # only whitelisted reasons, never the raw string
    import re
    delays = [float(x) for x in re.search(r"static let backoff: \[Double\] = \[([^\]]*)\]", sup).group(1).split(",")]
    assert max(delays) <= 10



def test_the_ear_queues_what_arrives_while_mint_loads_and_maps_talk_to_a_wake():
    main = swift("main.swift")
    observer = main[main.index('Notification.Name("local.mint.open")'):]
    observer = observer[:observer.index("// Restart Mint from a script")]
    assert '"pause"' in observer and '"resume"' in observer and '"sleep"' in observer     # ignored while Mint is not loaded
    assert "pending-open" in main                                           # queued for a Mint that is still loading
    assert 'asked == "talk"' in observer
    reopen = main[main.index("func applicationShouldHandleReopen"):]
    reopen = reopen[:reopen.index("\n    }\n")]
    assert "opensUp" in reopen and "queueOpen" in reopen


# --- round 3 ----------------------------------------------------------------------------------------------------------

def test_lite_announces_the_icon_and_the_full_mint_drops_its_fallback_at_once(scratch, monkeypatch):
    announced = []
    monkeypatch.setattr(lite.Lite, "announce_menubar", lambda self: announced.append(1))
    bar = Bar()
    helper = make_lite(bar)
    try:
        assert announced == [1]                                         # after the icon is shown
    finally:
        helper.cleanup()
    fallback = Bar()
    p = presence_with(fallback, monkeypatch, [])
    p._sync_item()
    assert fallback.count() == 1
    monkeypatch.setattr(lite_client, "owned_jobs", lambda: frozenset({"menubar"}))
    p._lite_took_menubar()                                              # the note arrives: no waiting for the 2 s poll
    assert fallback.count() == 0 and p._lite_has_menubar()
    source = Path(ui.__file__).read_text() + Path(lite.__file__).read_text()
    assert source.count("local.mint.lite-owns-menubar") >= 2


def test_more_has_restart_usage_and_a_way_into_settings(scratch):
    calls = []
    hooks = {n: (lambda n=n: calls.append(n)) for n in menubar.HOOKS}
    bar = Bar()
    shown = menubar.MenuBarItem(hooks, bar=bar, usage=lambda: "Claude 5h 3% · week 36%")
    shown.show()
    names = lambda: [i.title() for i in row(bar.items[0], "More").submenu().itemArray() if not i.isSeparatorItem()]  # noqa: E731
    assert "Restart Mint" not in names() and not any("Claude" in n for n in names())      # resting: neither
    assert names()[-1] == "More in Settings"
    shown.set_state("awake", True)
    shown.fill(bar.items[0].menu)
    assert "Restart Mint" in names() and "Usage used:  Claude 5h 3% · week 36%" in names()
    more = row(bar.items[0], "More").submenu()
    assert not next(i for i in more.itemArray() if i.title().startswith("Usage used")).isEnabled()
    for title, hook in (("Restart Mint", "restart"), ("More in Settings", "more_settings")):
        calls.clear()
        shown.target.fire_(next(i for i in more.itemArray() if i.title() == title))
        assert calls == [hook]


def test_the_usage_line_travels_from_the_full_mint_through_a_file(scratch):
    assert lite_client.read_usage() == ""
    lite_client.write_usage("Claude 5h 3%")
    assert lite_client.read_usage() == "Claude 5h 3%"
    old = time.time() - 3600
    os.utime(lite_client.usage_path(), (old, old))
    assert lite_client.read_usage() == ""                                  # stale: not shown


def test_restart_asks_the_ear_not_the_open_note(scratch, monkeypatch):
    posts = []
    monkeypatch.setattr(lite.Lite, "post_note", staticmethod(lambda name, what=None: posts.append((name, what))))
    hooks = lite.Lite(hotkeys_on=False, menubar_on=True, bar=Bar()).menu_hooks()
    hooks["restart"]()
    hooks["more_settings"]()
    assert posts[0] == ("local.mint.restart", None)


def test_a_full_mint_whose_exit_watch_failed_is_still_noticed_when_the_menu_opens(scratch, monkeypatch):
    import subprocess
    import sys
    bar = Bar()
    helper = make_lite(bar)
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    try:
        helper.mint_pid = proc.pid                                       # (its kqueue never fired)
        helper.mint_state = "awake"
        helper.menubar.set_state("awake", True)
        helper.menubar.fill(bar.items[0].menu)                            # opening the menu looks once (kill(pid, 0))
        assert helper.mint_pid == 0
        assert titles(bar.items[0])[0].startswith("Mint is resting")
    finally:
        helper.cleanup()


def test_the_ear_shows_a_small_icon_only_while_lite_does_not_own_one():
    main, ui_src, sup = swift("main.swift"), swift("EarUI.swift"), swift("LiteSupervisor.swift")
    assert "local.mint.lite-owns-menubar" in main
    assert "liteOwnsMenubar" in main and "syncItem" in main
    assert "NSStatusBar.system.statusItem" in ui_src and " is starting…" in ui_src
    assert "onChange" in sup


def test_the_usage_line_is_refreshed_by_the_existing_poll_behind_its_throttle(scratch, monkeypatch):
    written = []
    monkeypatch.setattr(lite_client, "write_usage", lambda line: written.append(line))
    try:
        from mint.tools import agent_checks
    except ImportError:
        from mint import agent_checks
    monkeypatch.setattr(agent_checks, "limits_line", lambda live=True, fetch_account=True: "Claude 5h 3%")
    write_lite_file(scratch)
    p = presence_with(Bar(), monkeypatch, ["menubar"])
    p._look_for_lite()
    monkeypatch.setattr(lite_client, "request", lambda *a, **k: {"ok": True})
    p.watch_lite()                                                         # the 2 s poll
    deadline = time.time() + 3
    while not written and time.time() < deadline:
        time.sleep(0.02)
    assert written == ["Claude 5h 3%"]
    p.watch_lite()
    time.sleep(0.2)
    assert written == ["Claude 5h 3%"]                                     # the 60 s throttle holds
    p._usage_at -= 61
    p.watch_lite()
    deadline = time.time() + 3
    while len(written) < 2 and time.time() < deadline:
        time.sleep(0.02)
    assert len(written) == 2


def test_an_unchanged_usage_line_is_not_written_again_every_minute(scratch):
    # No writes when idle: the full Mint offers the line every minute, the disk sees it only when the words change or the file
    # is getting old (read_usage trusts it for ten minutes).
    lite_client.write_usage("Claude 5h 3%")
    path = lite_client.usage_path()
    recent = time.time() - 30
    os.utime(path, (recent, recent))
    lite_client.write_usage("Claude 5h 3%")
    assert abs(path.stat().st_mtime - recent) < 1                          # same words, young file: untouched
    lite_client.write_usage("Claude 5h 4%")
    assert path.read_text() == "Claude 5h 4%" and path.stat().st_mtime > recent + 20
    aging = time.time() - lite_client.USAGE_MAX_AGE / 2
    os.utime(path, (aging, aging))
    lite_client.write_usage("Claude 5h 4%")
    assert path.stat().st_mtime > aging + 20                               # same words but half-way to stale: renewed


def test_the_usage_line_refresh_never_starts_a_process(scratch, monkeypatch):
    # Lite's menu line reads caches only: no `claude auth status`, no thread that would start one (that stays on Settings/Refresh).
    import subprocess
    try:
        from mint.tools import agent_checks, agent_watch
    except ImportError:
        from mint import agent_checks, agent_watch
    started = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: started.append(a) or (_ for _ in ()).throw(OSError("no")))
    monkeypatch.setattr(agent_watch, "claude_account_fetch", lambda *a, **k: started.append("fetch") or {})
    monkeypatch.setattr(agent_watch, "_acct", dict(agent_watch._acct, at=-1e9, busy=False, confirmed=False))
    monkeypatch.setattr(agent_watch, "_account_load", lambda: None)
    write_lite_file(scratch)
    p = presence_with(Bar(), monkeypatch, ["menubar"])
    p._push_usage()                                                        # what the 2 s poll starts once a minute
    time.sleep(0.3)
    assert started == []
    assert agent_watch._acct["busy"] is False


def test_the_usage_line_never_lands_relative_to_the_cwd(scratch, monkeypatch, tmp_path):
    elsewhere = tmp_path / "unusual cwd"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    for override in ("relative/dir", ".", ""):
        monkeypatch.setenv("MINT_LITE_DIR", override)
        assert lite_client.usage_path().is_absolute() and lite_client.lite_dir().is_absolute()
        assert not str(lite_client.usage_path()).startswith(str(elsewhere))
    monkeypatch.setenv("MINT_LITE_DIR", str(scratch))
    lite_client.write_usage("")                                          # nothing to say: no 0-byte file either
    assert not lite_client.usage_path().exists()
    lite_client.write_usage("Claude 5h 3%")
    assert lite_client.usage_path().parent == scratch
    assert list(elsewhere.iterdir()) == []
    monkeypatch.setenv("MINT_LITE_DIR", "relative/dir")                  # an unusable override falls back to the project root
    monkeypatch.setattr(lite_client, "write_usage", lite_client.write_usage)
    seen = []
    monkeypatch.setattr(Path, "write_text", lambda self, *a, **k: seen.append(self))
    lite_client.write_usage("x")
    assert all(p.is_absolute() for p in seen) and list(elsewhere.iterdir()) == []


def test_if_the_icon_cannot_show_lite_gives_it_back_to_the_full_mint(scratch, monkeypatch):
    """Audit (0.9.5): owns was published before show(); a failing show() left "menubar" claimed and no icon anywhere."""
    def broken(self):
        raise RuntimeError("no status bar")
    monkeypatch.setattr(menubar.MenuBarItem, "show", broken)
    bar = Bar()
    helper = make_lite(bar)
    try:
        assert helper.menubar is None
        assert "menubar" not in helper.owned()
        assert "menubar" not in lite_client.read_owner()["owns"]        # so the full Mint draws its own
    finally:
        helper.cleanup()
