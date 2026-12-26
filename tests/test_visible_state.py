# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Hey Mint must never look broken when it is not: the helpers are found from Lite, the menu says why nothing is
happening (microphone off, everything paused), an unload is not a restart, an install is not a crash, old update
downloads go, and Settings' plans page does not wait for `agy`. No window server, no real app, no network."""
import os
import subprocess
import time
import types
from pathlib import Path

import pytest

from mint.app import updater
from mint.core import config, prefs
from mint.tools import meetings, screenrec
from mint.ui import menubar

ROOT = Path(__file__).resolve().parents[1]


def _fake_app(base: Path, name: str = "Hey Mint.app", binaries=("MintRecorder", "MintScreen")) -> Path:
    app = base / name
    macos = app / "Contents" / "MacOS"
    macos.mkdir(parents=True)
    for binary in binaries:
        (macos / binary).write_text("#!/bin/sh\n")
        (macos / binary).chmod(0o755)
    return app


# --- 1. the helpers are found from Lite -------------------------------------------------------------------------

@pytest.fixture
def no_env(monkeypatch, tmp_path):
    for name in ("MINT_APP_PATH", "MINT_RECORDER", "MINT_SCREEN", "MINT_ENGINE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path / "nothing")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    monkeypatch.setattr(config, "app_bundles", lambda: _bundles(tmp_path))
    return tmp_path


def _bundles(tmp_path):
    return [tmp_path / "Applications" / "Hey Mint.app", tmp_path / "home" / "Applications" / "Hey Mint.app"]


def test_the_recorder_is_found_in_the_installed_app_without_MINT_APP_PATH(no_env):
    assert meetings.recorder_path() is None
    app = _fake_app(no_env / "Applications")
    assert meetings.recorder_path() == app / "Contents" / "MacOS" / "MintRecorder"
    assert screenrec.helper_path() == app / "Contents" / "MacOS" / "MintScreen"


def test_recorder_resolves_in_lite_with_only_MINT_LITE_set(monkeypatch, tmp_path):
    """The 11:16 Google Meet auto-record: Lite had no MINT_APP_PATH, so the recorder was "not installed"."""
    for name in ("MINT_APP_PATH", "MINT_RECORDER", "MINT_SCREEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MINT_LITE", "1")
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path / "nothing")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    app = _fake_app(tmp_path / "Apps")
    # 1. the Python lives inside the .app: walk up from sys.executable
    monkeypatch.setattr(config.sys, "executable", str(app / "Contents" / "Resources" / ".venv" / "bin" / "python"))
    assert meetings.recorder_path() == app / "Contents" / "MacOS" / "MintRecorder"
    # 2. the runtime lives in Application Support: the install folders (/Applications/Hey Mint.app first)
    monkeypatch.setattr(config.sys, "executable", str(tmp_path / "Support" / "Hey Mint" / ".venv" / "bin" / "python"))
    found = config.app_bundles()
    assert Path("/Applications/Hey Mint.app") in found and found.index(Path("/Applications/Hey Mint.app")) < found.index(
        tmp_path / "home" / "Applications" / "Hey Mint.app")
    monkeypatch.setattr(config, "app_bundles", lambda: [app])
    assert meetings.recorder_path() == app / "Contents" / "MacOS" / "MintRecorder"


def test_app_bundles_lists_the_env_app_first_then_the_install_folders(monkeypatch, tmp_path):
    monkeypatch.setenv("MINT_APP_PATH", str(tmp_path / "Somewhere" / "Hey Mint.app"))
    found = config.app_bundles()
    assert found[0] == tmp_path / "Somewhere" / "Hey Mint.app"
    assert Path("/Applications/Hey Mint.app") in found and len(found) == len(set(found))


def test_bundled_binary_needs_an_executable_file(monkeypatch, tmp_path):
    app = _fake_app(tmp_path, binaries=())
    (app / "Contents" / "MacOS" / "MintRecorder").write_text("x")          # present but not executable
    monkeypatch.setattr(config, "app_bundles", lambda: [app])
    assert config.bundled_binary("MintRecorder") is None
    (app / "Contents" / "MacOS" / "MintRecorder").chmod(0o755)
    assert config.bundled_binary("MintRecorder") == app / "Contents" / "MacOS" / "MintRecorder"


def test_the_updater_finds_the_installed_app_for_lite(monkeypatch, tmp_path):
    app = tmp_path / "Hey Mint.app"
    (app / "Contents").mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_bytes(b"x")
    monkeypatch.delenv("MINT_APP_PATH", raising=False)
    monkeypatch.setattr(config, "app_bundles", lambda: [app])
    monkeypatch.setattr(updater.os.path, "realpath", lambda p: "/usr/bin/python3")
    monkeypatch.setattr(updater, "_packaged_runtime", lambda: True)          # Lite runs from the installed runtime
    assert updater.running_app() == app


def test_a_checkout_run_never_takes_the_installed_app_as_its_own(monkeypatch, tmp_path):
    """Audit: a dev run (python -m mint from a checkout) got /Applications/Hey Mint.app back, so the auto-updater
    could stage and install over the user's app from a process that isn't that app."""
    app = tmp_path / "Hey Mint.app"
    (app / "Contents").mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_bytes(b"x")
    monkeypatch.delenv("MINT_APP_PATH", raising=False)
    monkeypatch.setattr(config, "app_bundles", lambda: [app])
    monkeypatch.setattr(updater.os.path, "realpath", lambda p: "/usr/bin/python3")
    monkeypatch.setattr(updater, "_packaged_runtime", lambda: False)
    assert updater.running_app() is None


def test_the_ear_gives_lite_the_app_path():
    source = (ROOT / "launcher" / "ear" / "LiteSupervisor.swift").read_text()
    assert 'environment["MINT_APP_PATH"] = Bundle.main.bundlePath' in source


# --- 2, 3, 5. the menu says why nothing is happening ----------------------------------------------------------------

def test_status_lines_say_what_is_wrong_in_plain_words():
    f = menubar.status_lines
    assert f(False) == ["Mint is resting - say 'Hey Mint'"]
    assert f(False, mic=False) == ["Microphone off - Hey Mint can't hear you"]
    assert f(False, paused=True) == ["Paused - automations off"]
    assert f(False, mic=False, paused=True) == ["Microphone off - Hey Mint can't hear you", "Paused - automations off"]
    assert f(False, mic=False, hidden=True) == ["Mint is hidden and the microphone is off"]      # one hint line
    assert f(True, "thinking", mic=False, paused=True) == ["Thinking…"]                           # real work wins
    assert f(True, "awake", mic=False) == ["Microphone off - Hey Mint can't hear you"]
    assert menubar.status_line(False, mic=False) == "Microphone off - Hey Mint can't hear you"


class _Button:
    def __init__(self):
        self.alpha, self.tip, self.title = 1.0, "", ""

    def setAlphaValue_(self, value):
        self.alpha = value

    def setToolTip_(self, text):
        self.tip = text

    def setTitle_(self, text):
        self.title = text

    def setImage_(self, image):
        pass

    def setImagePosition_(self, position):
        pass


class _Item:
    def __init__(self):
        self.b = _Button()

    def button(self):
        return self.b


def _shown(mic=True, paused=False, hidden=False):
    state = {"mic": mic, "paused": paused, "hidden": hidden}
    bar = menubar.MenuBarItem({}, mic=lambda: state["mic"], paused=lambda: state["paused"], hidden=lambda: state["hidden"])
    bar.item = _Item()
    bar.view = menubar.FaceView(bar.item.button())
    bar.view.apply = lambda face, dim=False: setattr(bar.view, "last", (face, dim)) or menubar.FaceView.apply(
        types.SimpleNamespace(button=bar.item.button(), dim=bar.view.dim, key=None, _faces={}, _show_dot=lambda *a: None),
        face, dim)
    return bar, state


def test_the_menu_has_a_turn_microphone_on_row_only_while_the_mic_is_off():
    import AppKit
    for mic, expect in ((False, True), (True, False)):
        bar, _ = _shown(mic=mic)
        menu = AppKit.NSMenu.alloc().init()
        bar.fill(menu)
        titles = [i.title() for i in menu.itemArray()]
        assert ("Turn microphone on" in titles) is expect
        if not mic:
            assert titles[0] == "Microphone off - Hey Mint can't hear you"


def test_everything_paused_dims_the_icon_and_the_tooltip_says_so():
    bar, state = _shown(paused=True)
    bar.refresh()
    assert bar.view.last[1] is True and "Paused - automations off" in bar.item.button().tip
    state["paused"] = False
    bar.refresh()
    assert bar.view.last[1] is False


def test_a_resting_icon_with_the_mic_off_shows_the_grey_face():
    bar, _ = _shown(mic=False)
    bar.refresh()
    assert bar.view.last[0] == "paused"


def test_lite_turns_the_microphone_on_the_way_settings_does(monkeypatch):
    from mint.app import lite
    saved = {}
    monkeypatch.setattr(prefs, "set", lambda key, value: saved.update({key: value}))
    helper = lite.Lite.__new__(lite.Lite)
    helper.menubar = None
    helper.mic_on()
    assert saved == {"mic": True}
    assert "mic_on" in menubar.HOOKS


def test_lite_reads_the_mic_and_hidden_prefs(monkeypatch):
    from mint.app import lite
    values = {"mic": False, "stay_hidden": True}
    monkeypatch.setattr(prefs, "get", lambda key: values.get(key))
    assert lite.Lite.mic_enabled() is False and lite.Lite.stay_hidden() is True


# --- 4. the resting notch is visible (source checks: AppKit view code needs a window server) -----------------------

def test_the_resting_notch_has_a_dot_a_mic_off_look_and_tooltips_and_no_timer():
    source = (ROOT / "launcher" / "ear" / "EarUI.swift").read_text()
    notch = source[source.index("private func showNotch"):source.index("// --- ⌘J")]
    assert "styleNotch" in notch and "notchMicOff" in notch and "Microphone off" in notch
    assert "Timer" not in notch and "CABasicAnimation" not in notch      # no timers, nothing animated at rest


# --- 6. restarts that looked like crashes --------------------------------------------------------------------------

def _mint(**kw):
    from mint.app import session
    m = session.Mint.__new__(session.Mint)
    for name, value in dict(asleep=True, _busy=False, _timers=set(), _ringing=set(), enroller=None, _pending_text=None, _pending_wake=None,
                            _ear_feeding=False, ui=types.SimpleNamespace(hud=None)).items():
        setattr(m, name, kw.get(name, value))
    return m


def test_no_unload_while_a_window_is_open_or_was_just_closed(monkeypatch):
    from mint.app import session
    from mint.agents import runtime
    monkeypatch.setattr(runtime.hub, "runs", {})
    monkeypatch.setattr(runtime.hub, "_finished", [])
    monkeypatch.setattr(runtime.hub, "_outbox", [])
    m = _mint()
    state = {"open": True}
    monkeypatch.setattr(session.Mint, "_window_open", lambda self: (state["open"] and setattr(
        self, "_window_seen", time.monotonic()) is None) or state["open"])
    assert m._can_unload() is False                      # Settings is open
    state["open"] = False
    assert m._can_unload() is False                      # closed a moment ago
    m._window_seen = time.monotonic() - session.Mint.WINDOW_GRACE - 1
    assert m._can_unload() is True                       # long enough ago
    m._ringing.add(object())
    assert m._can_unload() is False                      # a timer that is over is being announced


def test_a_reload_after_an_unload_prints_no_started_banner(monkeypatch, tmp_path):
    import sys

    from mint.app import main
    monkeypatch.setattr(main, "LOG_DIR", tmp_path)
    monkeypatch.setattr(sys, "stdout", sys.stdout)                 # (monkeypatch puts both back after _log_to_file)
    monkeypatch.setattr(sys, "stderr", sys.stderr)
    for reload, banner in (("unload", False), ("", True)):
        (tmp_path / "mint.log").unlink(missing_ok=True)
        monkeypatch.setenv("MINT_EAR_RELOAD", reload)
        main._log_to_file()
        text = (tmp_path / "mint.log").read_text()
        assert ("==== Mint started" in text) is banner and ("reloaded" in text) is (not banner)


def test_the_ear_logs_why_it_quits_and_marks_reloads_after_an_unload():
    source = (ROOT / "launcher" / "ear" / "main.swift").read_text()
    assert 'Log.write("[ear] quitting: \\(why)")' in source and "SIGTERM (an install" in source
    assert 'environment["MINT_EAR_RELOAD"] = "unload"' in source and "unloadedBefore = true" in source


def test_dev_install_stops_with_sigterm_and_waits_instead_of_a_hard_kill():
    script = (ROOT / "scripts" / "dev_install.sh").read_text()
    assert "kill -TERM" in script and "kill -0" in script and "5 s" in script
    assert "kill -9" not in script and "KILL" not in script
    assert subprocess.run(["bash", "-n", str(ROOT / "scripts" / "dev_install.sh")]).returncode == 0


# --- 7. the updater cleans up after itself -------------------------------------------------------------------------

def test_old_update_folders_are_swept_at_start(monkeypatch, tmp_path):
    monkeypatch.setattr(updater, "current_version", lambda a=None: "0.9.7")
    cache = tmp_path / "updates"
    for name in ("0.8.4", "0.9.7", "0.9.8", "1.0.0"):
        (cache / name / "mnt").mkdir(parents=True)
    (cache / "stray.part").write_text("x")
    old = time.time() - 5 * 86400
    os.utime(cache / "1.0.0", (old, old))                 # a download nobody finished
    removed = updater.sweep_stale(keep="", cache=cache)
    assert sorted(removed) == ["0.8.4", "0.9.7", "1.0.0", "stray.part"]
    assert [p.name for p in cache.iterdir()] == ["0.9.8"]         # newer and recent: may be the one being fetched
    assert updater.sweep_stale(keep="0.9.8", cache=tmp_path / "missing") == []


def test_a_failed_download_leaves_no_folder_behind(monkeypatch, tmp_path):
    monkeypatch.setattr(updater, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(updater, "_set", lambda *a, **k: None)

    def broken(offer, folder):
        (folder / "x.part").write_text("half")
        raise updater.UpdateError("the download stopped")
    monkeypatch.setattr(updater, "_download", broken)
    with pytest.raises(updater.UpdateError):
        updater._prepare({"version": "9.9.9", "dmg": "x.dmg", "size": 0}, tmp_path / "Hey Mint.app")
    assert not (tmp_path / "cache" / "9.9.9").exists()


def test_a_failed_extract_removes_the_folder_too(monkeypatch, tmp_path):
    monkeypatch.setattr(updater, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(updater, "_set", lambda *a, **k: None)
    def download(offer, folder):
        (folder / "x.dmg").write_text("d")
        return folder / "x.dmg"
    monkeypatch.setattr(updater, "_download", download)

    def extract(dmg, folder):
        raise updater.UpdateError("couldn't open the DMG")
    monkeypatch.setattr(updater, "_extract", extract)
    with pytest.raises(updater.UpdateError):
        updater._prepare({"version": "9.9.9", "dmg": "x.dmg", "size": 0}, tmp_path / "Hey Mint.app")
    assert not (tmp_path / "cache" / "9.9.9").exists()


# --- 8. the plans page does not wait for the CLIs ------------------------------------------------------------------

def test_quick_plan_facts_run_no_command_and_say_checking(monkeypatch):
    from mint.agents import agy_plan, claude_plan, codex_plan
    from mint.ui import settings_models as models

    def boom(*a, **k):
        raise AssertionError("a command ran on the page's path")
    for module, names in ((agy_plan, ("_usage_raw", "_cli", "limits", "status")), (claude_plan, ("status", "run_group")),
                          (codex_plan, ("status", "_rpc"))):
        for name in names:
            monkeypatch.setattr(module, name, boom)
    for module in (agy_plan, claude_plan, codex_plan):
        monkeypatch.setattr(module, "binary", lambda: "/bin/echo")
        monkeypatch.setattr(module, "_cached_or_refresh", lambda assume_ok=False: {})
    started = time.monotonic()
    facts = models.plan_facts(quick=True)
    assert time.monotonic() - started < 1 and facts["checking"] is True
    assert models.plan_state("google", facts["google"])["words"] == "Checking…"
    assert models.plan_state("claude", facts["claude"])["words"] == "Checking…"
    assert not models.plan_state("chatgpt", facts["chatgpt"])["connected"]


def test_quick_plan_facts_use_what_is_cached(monkeypatch):
    from mint.agents import agy_plan, claude_plan, codex_plan
    from mint.ui import settings_models as models
    monkeypatch.setattr(agy_plan, "binary", lambda: "/bin/echo")
    monkeypatch.setattr(agy_plan, "_cached_or_refresh", lambda assume_ok=False: {"signed_in": True, "plan": "Pro"})
    monkeypatch.setattr(agy_plan, "limits_cached", lambda: {"5h": 3.0})
    monkeypatch.setattr(claude_plan, "binary", lambda: "")
    monkeypatch.setattr(codex_plan, "binary", lambda: "")
    facts = models.plan_facts(quick=True)
    assert models.plan_state("google", facts["google"])["connected"] and facts["google"]["limits"] == {"5h": 3.0}
    assert facts["checking"] is False


def test_the_settings_plans_part_returns_the_quick_facts_and_fills_in_behind(monkeypatch):
    import threading

    from mint.ui import settings, settings_models
    release = threading.Event()
    full = {"claude": {"installed": True, "status": {"loggedIn": True}}, "checking": False}
    quick = {"claude": {"installed": True, "status": {}, "checking": True}, "checking": True}

    def plan_facts(quick=False):
        if quick:
            return globals_quick
        release.wait(5)
        return full
    globals_quick = quick
    monkeypatch.setattr(settings_models, "plan_facts", plan_facts)
    arrived = []
    monkeypatch.setattr(settings.AppHelper, "callAfter", lambda fn, *a: arrived.append((fn, a)))
    win = settings.SettingsWindow.__new__(settings.SettingsWindow)
    started = time.monotonic()
    got = win._facts_plans()
    assert got is quick and time.monotonic() - started < 0.5          # not waiting for the slow read
    release.set()
    deadline = time.monotonic() + 3
    while not arrived and time.monotonic() < deadline:
        time.sleep(0.01)
    assert arrived and arrived[0][1] == (full,)
