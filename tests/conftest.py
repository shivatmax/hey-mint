# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Shared test setup: nothing a test does is written to the real Mint folder, and nothing it runs can touch the
real system (apps, processes, sound, settings): see system_guard.py."""
import atexit
import os
import sys


SECRET_NAME = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL")


def ignore_env_secrets(path: str, environ) -> None:
    """A contributor's own .env (their Gemini key...) must not reach the tests: with a key, background checks
    called Google for real (6 Dec). mint/core/config.py never overrides a variable that is already set, so each
    secret named in .env (a name with KEY, TOKEN, SECRET, PASSWORD or CREDENTIAL in it) is set to empty here,
    before any mint module is imported. Other settings (timeouts, thresholds) are left alone: an empty value
    would break their defaults. CI has no .env; this makes a developer's run the same."""
    try:
        lines = open(path).read().splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if line.startswith("export "):
            line = line[len("export "):]
        if line and not line.startswith("#") and "=" in line:
            name = line.split("=", 1)[0].strip()
            if any(word in name.upper() for word in SECRET_NAME):
                environ[name] = ""


ignore_env_secrets(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"), os.environ)


def own_home() -> str:
    """The user's real home folder; from here on HOME is an empty one made for this run, like in `make ci`. Three times
    a test wrote or deleted the user's real files because one path was not redirected (22 Dec: logs, the undo journal,
    the clipboard history): with this, a path nobody thought of is a scratch one too. Set before any mint module is
    imported (they keep Path.home() at import). Workers and child processes inherit it. Checks that need the real Mac
    (MINT_INTEGRATION=1) keep the real home."""
    import tempfile
    real = os.environ.get("MINT_TEST_REAL_HOME") or os.path.expanduser("~")
    inherited = os.environ.get("MINT_TEST_REAL_HOME") and os.environ.get("HOME", "").startswith("/private/tmp/mint-test-home.")
    if os.environ.get("MINT_INTEGRATION") or inherited:
        return real
    home = os.path.realpath(tempfile.mkdtemp(prefix="mint-test-home.", dir="/tmp"))      # short: sockets live in it
    for folder in ("Desktop", "Documents", "Downloads", "Library/Application Support", "Library/Logs", "Library/Preferences"):
        os.makedirs(os.path.join(home, folder))
    os.environ.update(MINT_TEST_REAL_HOME=real, HOME=home)
    _made_home.append(home)
    atexit.register(remove_own_home)
    return real


_made_home: list[str] = []          # only in the process that made it: a worker or a child never removes it


def remove_own_home() -> None:
    import shutil
    while _made_home:
        home = _made_home.pop()
        if home.startswith("/private/tmp/mint-test-home."):
            shutil.rmtree(home, ignore_errors=True)


_HOME = own_home()                          # the user's real one
_RUN_HOME = os.path.expanduser("~")         # this run's (the same with MINT_INTEGRATION=1)

import pytest  # noqa: E402
import system_guard  # noqa: E402

# settings.json: from the very first import (collection loads and migrates it) the run has its own temporary copy, so the
# checkout's (or the user's) file is never written. Each test then gets a fresh one (_prefs_in_tmp below).
import tempfile  # noqa: E402

from mint.core import prefs as _session_prefs  # noqa: E402

_session_prefs.PATH = __import__("pathlib").Path(tempfile.mkdtemp(prefix="mint-test-prefs-")) / "settings.json"
from system_guard import SYSTEM_HITS

# ---------------------------------------------------------------------------------------------------------------
# Real files: the run must not change anything of the user's own Mint (the running app writes some itself: those
# names are allowed). Compared at the start and the end of the session; a difference fails the run.
# ---------------------------------------------------------------------------------------------------------------
# The run's own home is watched too: a path a test forgot to redirect lands there, harmless, and still fails the run.
WATCHED = [os.path.join(home, *part) for home in dict.fromkeys((_HOME, _RUN_HOME)) for part in (
    ("Library", "Application Support", "Mint"), ("Library", "Application Support", "Hey Mint"),
    ("Library", "Logs", "Mint"), (".claude",))]
_SKIP_DIRS = {".venv", "node_modules", "projects", "shell-snapshots", "todos", "statsig", "ide", "cache",
              "file-history", "session-env", "telemetry", "plugins", "downloads", "paste-cache", "sessions",
              "debug", "backups", "history.jsonl", "__pycache__", "models", "speech-models", "meet-chrome",
              "mint", "httpx", "httpcore"}
# Written by the running Mint app itself (not by tests): by file name.
APP_WRITTEN = ("heartbeat", "ear", "timeline", "agents.sock", "dictations", "clipboard", "history.jsonl",
               "claude-account.json", "claude-live-limits.json", "agent-history.json", ".app-build", "memory",
               "tools.log", "mint.log", "app.log", "stderr", "stdout", "greeted.txt", "usage.json",
               "file-requests", "lite.", "meeting-ready.json", "meeting.recording-here", "claude", "codex", "agy", "agy-work", "operator_last",
               "mint.pid", "usage-line")   # the running Mint Lite
_before: dict = {}
_fakes_before = [0]


def _alias_rows() -> int:
    """Rows of usage.json that are a bare alias ("sonnet", "opus", "haiku") with no tokens: what the fake CLIs of
    a test used to leave there. (usage.json itself is written by the running app too, so only these are checked.)"""
    import json
    try:
        with open(os.path.join(WATCHED[0], "usage.json")) as f:
            days = json.load(f)
        return sum(int(r.get("requests", 0)) for rows in days.values() for m, r in rows.items()
                   if m in ("sonnet", "opus", "haiku") and not (r.get("input") or r.get("output")))
    except (OSError, ValueError, AttributeError):
        return 0


def _snapshot() -> dict:
    out = {}
    for root in WATCHED:
        if not os.path.isdir(root):
            continue
        for dirpath, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
            for f in files:
                p = os.path.join(dirpath, f)
                if ".claude" in root and "mint" not in os.path.relpath(p, root).lower():
                    continue                       # of ~/.claude only what is Mint's
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                out[p] = (st.st_mtime_ns, st.st_size)
    return out


def _app_written(path: str) -> bool:
    if _RUN_HOME != _HOME and path.startswith(_RUN_HOME + os.sep):      # no app runs there: only the real CLIs' own files
        return "/Mint/claude/" in path or "/Mint/codex/" in path or "/Mint/agy/" in path
    rel = os.path.relpath(path, _HOME)
    return any(part == name or part.startswith(name) for name in APP_WRITTEN for part in rel.split(os.sep))


SERIAL_FILES = {   # timing / footprint measurements: run alone, never next to other test workers (see `make test`)
    "test_mint_lite.py", "test_mint_lite_meetings.py", "test_mint_lite_stability.py", "test_perf_wakeups.py",
    "test_idle_tickers.py", "test_idle_cost.py", "test_battery_idle.py", "test_clipboard_pictures.py",
    "test_menubar.py", "test_listening_cost.py", "test_notch_standby.py",
}


def _worker(config) -> bool:
    return hasattr(config, "workerinput")          # a pytest-xdist worker (parallel run)


def pytest_ignore_collect(collection_path, config):
    """`pytest -m serial` imports only the serial files: collecting all 130 modules (14 s of imports) to then deselect
    nearly everything made the serial step cost more than its tests."""
    if str(getattr(config.option, "markexpr", "") or "").strip() == "serial":
        return collection_path.name.startswith("test_") and collection_path.name not in SERIAL_FILES
    return None


def pytest_collection_modifyitems(config, items):
    for item in items:
        if item.path.name in SERIAL_FILES:
            item.add_marker(pytest.mark.serial)


def _session_connection_paths() -> None:
    """Connections, the vault and the app map point at a scratch folder for the WHOLE run, not just inside each test.
    A test's background thread (a sign-in that answers later) can outlive the test; once monkeypatch undid the
    per-test paths it wrote the real ~/Library/Application Support/Mint/connections/state.json and posted a real
    notification (CI, 6 Dec: "Acme isn't connected..."). Now what monkeypatch restores is scratch too."""
    import tempfile
    from pathlib import Path
    try:
        try:
            from mint.core import vault
            from mint.tools import app_map, hub
        except ImportError:
            from mint import app_map, hub, vault
    except ImportError:
        return
    base = Path(tempfile.mkdtemp(prefix="mint-test-connections-"))
    vault.DIR, vault.FILE = base, base / "vault.bin"
    hub.DIR, hub.STATE, hub.BUILT_DIR = base, base / "state.json", base / "built"
    app_map.SUPPORT, app_map.MAP_FILE = base, base / "app-map.json"
    app_map.CLEANUP_FLAG = base / "cleanup-v1.json"
    # A sign-in that answers after its test ended tells the outcome with a real notification (osascript): quiet
    # for the whole run - the guard blocked it, but it failed whichever test happened to be running.
    hub._tell = lambda text: None


def pytest_configure(config):
    import tempfile
    config.addinivalue_line("markers", "serial: measures time or memory; run without parallel workers")
    if _worker(config) and os.environ.get("MINT_GUARD_LOG"):
        log = os.environ["MINT_GUARD_LOG"]          # (the controller's: it reads every worker's hits at the end)
    else:
        fd, log = tempfile.mkstemp(prefix="mint-guard-", suffix=".log")
        os.close(fd)
        os.environ["MINT_GUARD_LOG"] = log
    config._mint_guard_log = log
    system_guard.install()
    _session_connection_paths()
    _before.update(_snapshot())
    _fakes_before[0] = _alias_rows()


@pytest.fixture(autouse=True)
def _forgetting_stays_in_tmp(tmp_path, monkeypatch):
    """"Forget conversations" deletes the logs in ~/Library/Logs/Mint and what the operator learned: never in a test
    (22 Dec: one that called it did, on the Mac it ran on)."""
    from mint.knowledge import conversation
    real_files, real_folders = conversation.forgotten_files, conversation.forgotten_folders
    home = os.path.expanduser("~/Library")

    def moved(paths):
        return [tmp_path / "forgotten" / p.name if str(p).startswith(home) else p for p in paths]
    monkeypatch.setattr(conversation, "forgotten_files", lambda: moved(real_files()))
    monkeypatch.setattr(conversation, "forgotten_folders", lambda: moved(real_folders()))
    real_clear = conversation.Memory.clear

    def clear(self):
        assert not str(conversation.HISTORY).startswith(str(conversation.config.PROJECT_ROOT)), \
            "point conversation.HISTORY (and SUMMARY, the memory bank) at tmp first: this would forget for real"
        real_clear(self)
    monkeypatch.setattr(conversation.Memory, "clear", clear)
    from mint.screen import repeat
    monkeypatch.setattr(repeat, "_file", lambda: tmp_path / "forgotten" / "operator-repeats.json")


@pytest.fixture(autouse=True)
def _no_review_left_behind():
    """What a test says to the history leaves the learner a 25 s timer (or a job review waiting for quiet): it then
    called llm.think in the middle of a later test (23 Dec: the meeting notes test counted that call as its own)."""
    yield
    learner = sys.modules.get("mint.knowledge.learner")
    if learner is not None:
        type(learner.learner).forget(learner.learner)


@pytest.fixture(autouse=True)
def _no_clipboard_watcher_left_behind(monkeypatch):
    """Every call of the clipboard tool starts the watcher. One that outlived its test read this Mac's real clipboard into the
    history of a later test (26 Dec). (It asks for monkeypatch, so that it ends while the test's own clipboard is still there.)"""
    yield
    clip = sys.modules.get("mint.tools.clipboard")
    if clip is not None and clip._watch_thread is not None and clip._watch_thread.is_alive():
        clip.stop_watching()


@pytest.fixture(autouse=True)
def _private_agent_history(tmp_path, monkeypatch):
    """Sessions that finish in a test would be recorded in the user's agent-history.json: keep them in tmp."""
    try:
        from mint.tools import agent_history
    except ImportError:
        try:
            from mint import agent_history
        except ImportError:
            yield
            return
    monkeypatch.setattr(agent_history, "PATH", str(tmp_path / "agent-history.json"))
    monkeypatch.setattr(agent_history, "_items", None)
    yield
    timer = agent_history._timer
    if timer is not None:
        timer.cancel()
        agent_history._timer = None


@pytest.fixture(autouse=True)
def _a_us_keyboard(monkeypatch):
    """Key codes come from the keyboard layout: a test never reads this Mac's (the US table is used instead)."""
    from mint.tools import keyboard_layout
    monkeypatch.setattr(keyboard_layout, "_read", lambda: None)
    monkeypatch.setattr(keyboard_layout, "_last", None)


@pytest.fixture(autouse=True)
def _no_live_codex(monkeypatch):
    """Usage limits: never start the real `codex app-server` from a test (and no reading left from another test)."""
    try:
        from mint.tools import agent_watch
    except ImportError:
        try:
            from mint import agent_watch
        except ImportError:
            yield
            return
    monkeypatch.setattr(agent_watch, "codex_live", lambda *a, **k: None)
    monkeypatch.setattr(agent_watch, "LIVE", {})
    monkeypatch.setattr(agent_watch, "_live", {"wanted": 0.0, "at": -1e9, "busy": False, "failed": -1e9})
    yield


@pytest.fixture(autouse=True)
def _a_mac_just_set_up(monkeypatch):
    """Which coding apps are here and what macOS does with the fn key: as on a Mac just set up (and on GitHub's runner), not
    as on this one. 26 Dec: three Settings tests passed only where Claude Code was installed and the fn key was set to
    "Do Nothing", so CI on main was red while `make ci` was green. A test that needs an app or a set key says so itself.
    (Only agent_watch.installed and this process: not the lookups of the claude/codex commands, not a child process.)"""
    from mint.tools import agent_watch
    from mint.voice import fn_key
    monkeypatch.setattr(agent_watch, "_installed", {"at": float("inf"), "apps": {"claude": False, "codex": False}})
    monkeypatch.setattr(fn_key, "current_usage", lambda: None)              # never set: macOS opens Emoji & Symbols
    real = fn_key.dictation_shortcut
    monkeypatch.setattr(fn_key, "dictation_shortcut", lambda hotkeys="read": None if hotkeys == "read" else real(hotkeys))
    yield


@pytest.fixture(autouse=True)
def _nobody_in_front(monkeypatch):
    """The notch follows the app in front: in a test there is none, whatever is in front on this Mac. A test that needs one
    sets notch_follow.follow.app itself."""
    from mint.ui import notch_follow
    monkeypatch.setattr(notch_follow, "_front", lambda: ("", 0))
    monkeypatch.setattr(notch_follow, "follow", notch_follow.Follow())
    notch_follow.follow.watcher = "none in a test"
    yield


@pytest.fixture(autouse=True)
def _no_real_teams_note(tmp_path, monkeypatch):
    """The note of the Teams switches the speaker timeline turned on: a test never reads or writes the real one (a
    leftover file there would make resume_pending run real Accessibility calls)."""
    from mint.tools import meeting_ax, meetings
    note = tmp_path / "teams-tree-ask.json"
    monkeypatch.setattr(meetings, "NATIVE_NOTE", note)
    monkeypatch.setattr(meeting_ax, "STATE_FILE", note)
    yield


@pytest.fixture(autouse=True)
def _no_real_keyboard(monkeypatch):
    """Which modifier keys are down: none, whatever is held on this Mac (25 Dec: fn, for a dictation, while the tests ran:
    two hold-to-talk tests failed). A test sets hotkeys.real_flags itself; one about that function gets it from here."""
    from mint.core import hotkeys
    real = hotkeys.real_flags
    monkeypatch.setattr(hotkeys, "real_flags", lambda: 0)
    yield real


@pytest.fixture(autouse=True)
def _no_real_accessibility(monkeypatch):
    """Whether Mint may read other apps' windows: never asked of this Mac in a test (it would import
    ApplicationServices and call AXIsProcessTrusted). A test that needs "allowed" sets it itself."""
    from mint.tools import meeting_ax
    monkeypatch.setattr(meeting_ax, "trusted", lambda: False)
    yield


@pytest.fixture(autouse=True)
def _no_real_account_name(monkeypatch):
    """The Mac account's full name (the speaker timeline's own-name lookup): never this Mac's."""
    from mint.tools import meeting_ax
    monkeypatch.setattr(meeting_ax, "_account_full_name", lambda: "")
    yield


@pytest.fixture(autouse=True)
def _no_live_chatgpt(tmp_path, monkeypatch):
    """The ChatGPT plan brain (agents/codex_plan.py): a test never starts the real Codex CLI (it is inside the
    ChatGPT app) and never writes its folders under the real Mint folder. Tests that want a CLI bring a fake."""
    try:
        from mint.agents import codex_plan
    except ImportError:
        yield
        return
    monkeypatch.setattr(codex_plan, "SUPPORT", tmp_path / "mint-support")
    monkeypatch.setattr(codex_plan, "binary", lambda: "")
    codex_plan._forget_status()
    codex_plan.clear_pauses()
    yield
    codex_plan._forget_status()
    codex_plan.clear_pauses()


@pytest.fixture(autouse=True)
def _no_live_google(tmp_path, monkeypatch):
    """The Google AI Pro plan brain (agents/agy_plan.py): a test never starts the real Antigravity CLI and never
    writes Mint's agy home under the real Mint folder. Tests that want a CLI bring a fake."""
    try:
        from mint.agents import agy_plan
    except ImportError:
        yield
        return
    monkeypatch.setattr(agy_plan, "SUPPORT", tmp_path / "mint-support")
    monkeypatch.setattr(agy_plan, "binary", lambda: "")
    agy_plan._forget_status()
    agy_plan.clear_pauses()
    yield
    agy_plan._forget_status()
    agy_plan.clear_pauses()


@pytest.fixture(autouse=True)
def _private_claude_limit(tmp_path, monkeypatch):
    """The Claude plan's limit bench (claude_plan.limited): a test's fake limit never benches the real Mint (the file
    in the real Mint folder) and never leaks into the next test."""
    try:
        from mint.agents import claude_plan
    except ImportError:
        yield
        return
    monkeypatch.setattr(claude_plan, "LIMIT_FILE", tmp_path / "claude-limit.json")
    monkeypatch.setattr(claude_plan, "_plan_limit",
                        {"out": {}, "strikes": 0, "windows": {}, "loaded": True})
    monkeypatch.setattr(claude_plan, "_told", {"bench": 0.0, "reserve": {}})
    monkeypatch.setattr(claude_plan, "_tell_user", lambda *a, **k: None)     # no island card from a test
    yield


@pytest.fixture(autouse=True)
def _no_background_pointer(monkeypatch):
    """Mint's own pointer posts real events to real windows: off in tests unless a test fakes the window server."""
    try:
        from mint.screen import bg_pointer
    except ImportError:
        try:
            from mint import bg_pointer
        except ImportError:
            yield
            return
    monkeypatch.setattr(bg_pointer, "_off", {"why": "off in tests"})
    monkeypatch.setattr(bg_pointer, "_no_reach", {})
    monkeypatch.setattr(bg_pointer, "_reached", set())
    yield


@pytest.fixture(autouse=True)
def _clean_agent_hub():
    """The sub-agent hub is one object for the whole process: a report, a queued message or a run left by one test
    made the updater (which waits for a sub-agent's report) refuse to install in every later test on that CI worker."""
    try:
        from mint.agents.runtime import hub
    except ImportError:
        yield
        return
    hub.runs, hub._outbox, hub._finished, hub._flush_handle = {}, [], [], None
    yield
    hub.runs, hub._outbox, hub._finished, hub._flush_handle = {}, [], [], None


@pytest.fixture(scope="session", autouse=True)
def _never_the_users_own_logs(tmp_path_factory):
    """For the whole run: a thread that outlives its test (after the per-test paths are put back) still writes to a
    throwaway folder (22 Dec: 272 fake steps in the user's tools.log, four fake requests in what-worked.json, a fake
    entry in undo.jsonl). Never put back: such a thread may still run when the session ends."""
    folder = tmp_path_factory.mktemp("own-logs")
    try:
        from mint.app import session
        from mint.screen import operator, repeat
        from mint.tools import clipboard, tidy, undo
    except ImportError:                                         # pragma: no cover - the flat private layout
        yield
        return
    session.TRACE = str(folder / "tools.log")
    operator._memory_file = lambda: folder / "what-worked.json"
    repeat._file = lambda: folder / "operator-repeats.json"
    clipboard.STORE = folder / "clipboard"                       # its watcher, once started, runs until the end
    undo.JOURNAL = folder / "undo.jsonl"
    tidy.JOURNALS = folder / "tidy"
    report_folder = operator._report_folder

    def reports(run):
        """Step reports go there too: past 30 the oldest are deleted, and those were the user's real ones."""
        from mint.core import config
        real, config.storage = config.storage, lambda *a, **k: folder
        try:
            return report_folder(run)
        finally:
            config.storage = real
    operator._report_folder = reports
    yield


@pytest.fixture(autouse=True)
def _private_tool_log(tmp_path, monkeypatch):
    """Tool calls run by a test (fake jobs calling web_search "A") went into the user's real
    ~/Library/Logs/Mint/tools.log, mixed in with real requests: keep them in tmp."""
    try:
        from mint.app import session
    except ImportError:
        try:
            from mint import session
        except ImportError:
            yield
            return
    monkeypatch.setattr(session, "TRACE", str(tmp_path / "tools.log"))
    yield


@pytest.fixture(autouse=True)
def _private_undo_log(tmp_path, monkeypatch):
    """Mint's undo journal (tidy, files, settings...) is the user's real one: a test that records an action must not
    add to it (7 Dec: a Desktop-icon test did)."""
    from mint.tools import undo
    monkeypatch.setattr(undo, "JOURNAL", tmp_path / "undo-journal" / "undo.jsonl")


@pytest.fixture(autouse=True)
def _no_background_connector_guides(monkeypatch):
    """A connect flow in a test must not start connector_guide.ensure_later's background thread: it outlives the test
    and calls Gemini inside a later one (make ci, 11 Dec: "guide-tasky" in test_doctor). Tests of ensure_later patch
    in their own."""
    try:
        from mint.tools import connector_guide
    except ImportError:
        yield
        return
    monkeypatch.setattr(connector_guide, "ensure_later", lambda cid: None)
    yield


@pytest.fixture(autouse=True)
def _no_addon_downloads(tmp_path, monkeypatch):
    """Add-ons (mint/core/extras.py: the video add-on, ~75 MB from PyPI) are never fetched by a test, and never
    looked for in the user's real ~/Library/Application Support/Hey Mint/extras. Tests of extras itself call
    the real ensure (test_extras.py keeps a reference to it)."""
    try:
        from mint.core import extras
    except ImportError:
        try:
            from mint import extras
        except ImportError:
            yield
            return
    monkeypatch.setenv("MINT_EXTRAS_DIR", str(tmp_path / "extras"))
    monkeypatch.setenv("MINT_MAC_APPS_DIR", str(tmp_path / "Applications"))      # (never an icon in the real Applications)
    monkeypatch.setenv("MINT_APPS_DIR", str(tmp_path / "mint-apps"))      # (nor the user's Mint apps, nor their list)
    monkeypatch.setattr("mint.tools.mint_apps._looked", [float("inf")])
    monkeypatch.setattr(extras, "ensure", lambda pack, say=None: False)
    if hasattr(extras, "fetch"):                             # the voice model (28 MB from GitHub), likewise
        monkeypatch.setattr(extras, "fetch", lambda item, say=None: False)
        monkeypatch.setattr(extras, "fetch_in_background", lambda *items: None)
    yield


@pytest.fixture(autouse=True)
def _stop_switch_cleared():
    """A test that says "stop" (session.stop_everything) leaves control.stopped() on - in the app it stays on until
    the next request starts. A test is a new request: the switch is cleared after each one, so verify and the screen
    operator in the same process are not told "STOPPED by the user" (11 Dec, a parallel CI run)."""
    yield
    try:
        from mint.app import control
    except ImportError:
        return
    control.resume()


@pytest.fixture(autouse=True)
def _conversation_offline(monkeypatch):
    """The shared conversation memory never summarises in the background during a test (a summary is a Gemini call
    in a thread, landing in whichever test runs then: 11 Dec, test_tool_storm's sessions, then test_never_silent
    with its fake keys, hit the network guard), and what one test's sessions said is not pending in the next.
    Tests of summarising make their own Memory() with their own HISTORY."""
    try:
        from mint.knowledge.conversation import memory
    except ImportError:
        yield
        return
    monkeypatch.setattr(memory, "summarize_in_background", lambda: None)
    yield
    with memory._lock:
        memory._pending, memory._pending_chars = [], 0.0


@pytest.fixture(autouse=True, scope="session")
def _no_real_app_scan():
    """Building the Connectors page starts a deep scan that runs `sdef` (10 s timeout) on every app installed on
    this Mac. On CI (7 Dec) a test that runs threads inline did that scan on the main thread and the 3.12 job hung
    for 15+ minutes, with 17 more scans left running by earlier page builds. Tests never read this Mac's apps'
    scripting dictionaries: whole session, so a thread that outlives its test is covered too. A test that needs
    one patches connectors.scripting_definition itself."""
    try:
        from mint.tools import connectors
    except ImportError:
        yield
        return
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(connectors, "scripting_definition", lambda path: None)
        yield


@pytest.fixture(autouse=True, scope="session")
def _no_real_meeting_state():
    """Meeting detection never reads this Mac for real: who holds the microphone and plays sound (CoreAudio), the
    browsers' tabs (an Apple Event to the user's Chrome), the calendar, and the installed MintRecorder's
    `meeting-status`. With real readings the run depended on the Mac: while the user was in a Google Meet, a lookup
    whose test had ended (its fake undone) asked the real Chrome for its tabs - three guard hits put on
    test_mint_lite_stability on CI-like `make ci` (11 Dec). Whole session, so a thread that outlives its test is
    covered too. Tests of these readers fake what is under them (subprocess, _read_tabs...) themselves."""
    try:
        from mint.tools import meetings
        from mint.voice import devices
    except ImportError:
        yield
        return
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(devices, "mic_users", lambda exclude_pids=None: [])
        mp.setattr(devices, "output_bundles", lambda: set())
        mp.setattr(meetings, "_read_tabs", lambda name: [])
        mp.setattr(meetings, "_calendar_title", lambda: "")
        mp.setattr(meetings, "_recorder_json", lambda *args, timeout=5: {})
        yield


@pytest.fixture(autouse=True, scope="session")
def _chrome_spawn_guarded():
    """meet_call.spawn starts Chrome with posix_spawn through ctypes, past the subprocess guard: the same check here
    (a Chrome of a test needs --use-mock-keychain and its own profile, see system_guard.CHROME_TEST_FLAGS). Mint's own
    web Chrome (cdp) gets the flag for the whole run."""
    try:
        from mint.app import meet_call
        from mint.tools import cdp
    except ImportError:
        yield
        return
    real = meet_call.spawn

    def spawn(args, fds=None):
        system_guard.check_spawn(args)
        return real(args, fds)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(meet_call, "spawn", spawn)
        mp.setattr(cdp, "EXTRA_FLAGS", list(system_guard.CHROME_TEST_FLAGS))
        yield


SESSION_TELEGRAM: dict | None = None


@pytest.fixture(autouse=True, scope="session")
def _private_telegram_session(tmp_path_factory):
    """Between tests too, the bridge saves outside the real Mint folder: a background thread that saves after its
    test has ended (the per-test redirect below already undone) wrote the real telegram.json (make ci, 6 Dec)."""
    global SESSION_TELEGRAM
    try:
        from mint.app import telegram
    except ImportError:
        try:
            from mint import telegram
        except ImportError:
            yield
            return
    folder = tmp_path_factory.mktemp("telegram-session")
    SESSION_TELEGRAM = {"state_path": folder / "telegram.json", "audit_path": folder / "remote.log"}
    with pytest.MonkeyPatch.context() as mp:
        for name, value in SESSION_TELEGRAM.items():
            mp.setattr(telegram.bridge, name, value)
        yield


@pytest.fixture(autouse=True)
def _private_telegram(_private_telegram_session, tmp_path, monkeypatch):
    """The Telegram bridge keeps its pairing state and audit log in tmp, never in the user's real
    ~/Library/Application Support/Mint: on a clean Mac (CI, 6 Dec) a Settings test asked for the pairing code and
    the bridge saved a new telegram.json there."""
    try:
        from mint.app import telegram
    except ImportError:
        try:
            from mint import telegram
        except ImportError:
            yield
            return
    monkeypatch.setattr(telegram.bridge, "state_path", tmp_path / "telegram.json")
    monkeypatch.setattr(telegram.bridge, "audit_path", tmp_path / "remote.log")
    monkeypatch.setattr(telegram.bridge, "_state", {})
    yield


@pytest.fixture(autouse=True)
def _private_connectors(tmp_path, monkeypatch):
    """Connectors (hub.py), their vault and the app map are read from tmp, never from the user's real
    ~/Library/Application Support/Mint/connections: with Linear really connected there, a test of "an app with
    a real connector" saw it connected and a find_tools test got Linear's 90 tools (4 Dec). No Keychain either:
    the vault key is a throwaway one (tests of the Keychain calls fake `security` themselves)."""
    try:
        from mint.core import vault
        from mint.tools import app_map, hub
    except ImportError:
        try:
            from mint import app_map, hub, vault
        except ImportError:
            yield
            return
    from cryptography.fernet import Fernet
    base = tmp_path / "mint-connections"
    monkeypatch.setattr(vault, "DIR", base)
    monkeypatch.setattr(vault, "FILE", base / "vault.bin")
    monkeypatch.setattr(vault, "_cache", None)
    monkeypatch.setattr(vault, "_cache_at", 0)
    monkeypatch.setattr(vault, "_key_cache", Fernet.generate_key())
    monkeypatch.setattr(hub, "DIR", base)
    monkeypatch.setattr(hub, "STATE", base / "state.json")
    monkeypatch.setattr(hub, "BUILT_DIR", base / "built")
    monkeypatch.setattr(app_map, "SUPPORT", tmp_path)
    monkeypatch.setattr(app_map, "MAP_FILE", tmp_path / "app-map.json")
    monkeypatch.setattr(app_map, "CLEANUP_FLAG", base / "cleanup-v1.json")
    # no background rebuild of the app map (app_map.check_later) unless a test starts one itself: its thread
    # outlived a test on CI and saved into the real ~/Library/Application Support/Mint/app-map.json (6 Dec)
    monkeypatch.setattr(app_map, "_last_check", float("inf"))
    # no background re-check of "connected" apps (hub.reverify_later) unless a test starts one itself
    monkeypatch.setattr(hub, "_reverified", {"local": 9e18, "live": 9e18}, raising=False)
    hub.reset()
    yield
    hub.reset()


@pytest.fixture(autouse=True)
def _someone_at_the_mac(monkeypatch):
    """Tickers and loops slow down while the display sleeps or in Low Power Mode (powerstate): pinned to "awake, no
    Low Power Mode" in tests, or a run while the Mac's display dozes (or on battery saver) timed things differently.
    Tests of powerstate itself change it."""
    try:
        from mint.core import powerstate
    except ImportError:
        try:
            from mint import powerstate
        except ImportError:
            yield
            return
    monkeypatch.setattr(powerstate, "_probe", lambda: (False, False))
    monkeypatch.setattr(powerstate, "_state", {"asleep": False, "locked": False, "until": -1e9, "gen": 0,
                                               "lpm": False, "lpm_until": float("inf")})
    monkeypatch.setattr(powerstate, "_wake_fns", [])
    yield


def pytest_unconfigure(config):
    """The run is over and its result is known: end the process now, without the native libraries' own shutdown
    (ONNX Runtime, CoreAudio, AppKit threads). Once in a while one of them aborted the interpreter on its way out
    ("libc++abi: ... recursive_mutex lock failed") after every test had passed - and the release stopped on a
    green run (14 Oct). The exit status is the real one."""
    import os
    import sys
    status = getattr(config, "_mint_exit_status", None)
    if status is None:
        return
    remove_own_home()                   # (os._exit skips atexit)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(int(status))


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session, exitstatus):
    """Fail the run when a test reached the real system or changed the user's real Mint files."""
    if _worker(session.config):                      # parallel: hand the hits to the controller, which checks files
        try:
            with open(session.config._mint_guard_log, "a") as f:
                for test, what in SYSTEM_HITS:
                    f.write(f"{test}: {what}\n")
        except (OSError, AttributeError):
            pass
        session.config._mint_exit_status = int(exitstatus)
        return
    problems = []
    for test, what in SYSTEM_HITS:
        problems.append(f"system guard hit by {test}: {what}")
    try:
        with open(session.config._mint_guard_log) as f:
            problems += [f"system guard hit (checked in a child process) by {line.strip()}" for line in f
                         if line.strip()]
        os.unlink(session.config._mint_guard_log)
    except (OSError, AttributeError):
        pass
    after = _snapshot()
    for p in sorted(set(_before) | set(after)):
        if _before.get(p) != after.get(p) and not _app_written(p):
            problems.append(f"real file changed during the run: {p} ({'new' if p not in _before else 'gone' if p not in after else 'modified'})")
    if _alias_rows() > _fakes_before[0]:
        problems.append("real usage.json gained 0-token alias rows (sonnet/opus/haiku): a test wrote to it")
    if problems:
        print("\n" + "\n".join("!! " + x for x in problems))
        if int(exitstatus) == 0:
            session.exitstatus = exitstatus = 1
    session.config._mint_exit_status = int(exitstatus)


@pytest.fixture(autouse=True)
def _no_live_claude(tmp_path, monkeypatch):
    """Claude's live limits: never run the real `claude -p` (one request on the user's plan), and never read or
    write the real cached reading."""
    try:
        from mint.tools import agent_watch
    except ImportError:
        try:
            from mint import agent_watch
        except ImportError:
            yield
            return
    monkeypatch.setattr(agent_watch, "claude_live", lambda *a, **k: None)
    monkeypatch.setattr(agent_watch, "ACCOUNT_FILE", str(tmp_path / "claude-account.json"))
    monkeypatch.setattr(agent_watch, "claude_account_fetch", lambda *a, **k: {})      # (`claude auth status`)
    monkeypatch.setattr(agent_watch, "_acct", {"data": {}, "at": -1e9, "busy": False,
                                                  "confirmed": False, "signed_out": False, "loaded": False})
    monkeypatch.setattr(agent_watch, "CLAUDE_LIVE_FILE", str(tmp_path / "claude-live-limits.json"))
    monkeypatch.setattr(agent_watch, "_claude_live", {"reading": None, "loaded": False, "busy": False,
                                                      "started": -1e9, "auto": -1e9})
    yield
    # A read this test left running ends while its files are still the temporary ones, not in the next test's time.
    import threading
    for thread in threading.enumerate():
        if thread.name == "claude-account":
            thread.join(5)


@pytest.fixture(autouse=True)
def _private_usage(tmp_path, monkeypatch):
    """Token counts recorded by a test (fake `claude` CLIs: 0-token "sonnet"/"opus" rows, 1466+53 of them) went
    into the user's real ~/Library/Application Support/Mint/usage.json: tmp, with no background save."""
    try:
        from mint.core import usage
    except ImportError:
        try:
            from mint import usage
        except ImportError:
            yield
            return
    monkeypatch.setattr(usage, "PATH", tmp_path / "usage.json")
    monkeypatch.setattr(usage, "_days", {})
    monkeypatch.setattr(usage, "_save_soon", lambda: None)
    yield


@pytest.fixture(autouse=True)
def _meetings_are_set_up(monkeypatch):
    """Whether a call may be recorded depends on this Mac's keys, voice model and plans (meeting_needs.py): in tests all is
    there. tests/test_meeting_needs.py puts the real check back."""
    try:
        from mint.tools import meeting_needs
    except ImportError:
        yield
        return
    monkeypatch.setattr(meeting_needs, "missing", lambda fresh=False, ask=False: "")
    yield


@pytest.fixture(autouse=True)
def _no_real_banners(monkeypatch):
    """everyday.notify() shows a real macOS notification through osascript ("Connected to A." from a connector
    test appeared on the user's screen): off in tests, recorded in `everyday.SHOWN_IN_TESTS`."""
    try:
        from mint.tools import everyday
    except ImportError:
        try:
            from mint import everyday
        except ImportError:
            yield
            return
    real = everyday._osascript
    shown = []

    def osascript(script, timeout=12):
        if str(script).lstrip().startswith("display notification"):
            shown.append(script)
            return True, ""
        return real(script, timeout)
    monkeypatch.setattr(everyday, "_osascript", osascript)
    monkeypatch.setattr(everyday, "SHOWN_IN_TESTS", shown, raising=False)
    yield


@pytest.fixture(autouse=True)
def _no_real_browsers(monkeypatch):
    """No test asks the browsers running on this Mac about their tabs (Apple events, no subprocess to guard)."""
    try:
        from mint.tools import browser_tabs
    except ImportError:
        yield
        return
    monkeypatch.setattr(browser_tabs, "instances", lambda bundle: [])
    monkeypatch.setattr(browser_tabs, "_ask", lambda pid, what: None)
    yield


@pytest.fixture(autouse=True)
def _private_lite_dir(monkeypatch):
    """Mint Lite's files (lite.pid, lite.sock, meeting-ready.json, the recording marker) go to a scratch folder for
    every test, not the package root - a release commits that root. A short /tmp path: a socket path is limited to
    ~100 characters. Tests that set MINT_LITE_DIR themselves override this."""
    import shutil
    import tempfile
    folder = tempfile.mkdtemp(prefix="mlx", dir="/tmp")
    monkeypatch.setenv("MINT_LITE_DIR", folder)
    yield
    shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture(autouse=True)
def _prefs_in_tmp(monkeypatch, tmp_path):
    """No test can write the checkout's (or the user's) settings.json: prefs reads and writes a fresh file in the test's own
    temporary folder, and the cache it keeps is put back afterwards."""
    from mint.core import prefs
    saved_values, saved_mtime = dict(prefs._values), prefs._mtime
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    from mint.app import job_store
    monkeypatch.setattr(job_store, "STORE", tmp_path / "jobs.json")       # nor its jobs.json
    prefs._values.clear()
    prefs._mtime = None
    yield
    prefs._values.clear()
    prefs._values.update(saved_values)
    prefs._mtime = saved_mtime


@pytest.fixture(autouse=True)
def _fresh_settings_cache():
    """Settings keeps each page's last facts (and shapes) for the whole run - a test starts with none of another's."""
    try:
        from mint.ui import settings as settings_window
    except ImportError:
        try:
            from mint import settings_window
        except ImportError:
            yield
            return
    for name in ("_FACTS_CACHE", "_SHAPES"):
        getattr(settings_window, name, {}).clear()
    yield
    for name in ("_FACTS_CACHE", "_SHAPES"):
        getattr(settings_window, name, {}).clear()


@pytest.fixture(autouse=True)
def _ddg_quiet(monkeypatch):
    """DuckDuckGo's spacing and back-off are per process: every test starts unblocked and without the 1 s gap."""
    try:
        from mint.agents import tools as agent_tools
    except Exception:
        return
    monkeypatch.setattr(agent_tools, "_ddg_state", {"last": 0.0, "blocked_until": 0.0})
    monkeypatch.setattr(agent_tools, "DDG_GAP", 0.0)


@pytest.fixture(autouse=True)
def _no_second_look_at_the_real_screen(monkeypatch):
    """Right before a click the operator compares its picture with the screen: a test's picture is made up."""
    from mint.screen import stale
    monkeypatch.setattr(stale, "_grab", lambda shot, area: None)


@pytest.fixture(autouse=True)
def _no_yes_left_from_another_test(monkeypatch):
    """A yes to "may I bring it to the front?" holds for a while: never from one test into the next."""
    from mint.screen import operator
    monkeypatch.setattr(operator, "_space_ok", [-1e9])


@pytest.fixture(autouse=True)
def _no_real_browser_history(monkeypatch):
    """No test reads this Mac's browser history or asks a real site whether it answers: every site does, and there is
    no history to look in. (test_browser_history.py keeps the real functions and hands them a fake browser.)"""
    from mint.screen import browser_history, browser_page

    def none(*_a, **_k):
        raise browser_page.Unavailable("no browser in a test")
    browser_history._let.clear()
    browser_history._answered.clear()
    monkeypatch.setattr(browser_history, "search", none)
    monkeypatch.setattr(browser_history, "_connects", lambda url: True)
    monkeypatch.setattr(browser_history, "_online", lambda: True)
    monkeypatch.setattr(browser_history, "silent", lambda pid: "")
    from mint.tools import page_check
    monkeypatch.setattr(page_check, "_loaded", lambda *a: False)
    monkeypatch.setattr(browser_page, "_has_window", lambda app: True)
    monkeypatch.setattr(browser_page, "_within_reach", lambda app: True)


@pytest.fixture(autouse=True)
def _no_real_live_model_for_jobs(monkeypatch):
    """A job's step also asks a Gemini Live model when the ordinary ones queue (live_chat.py): never a real one in a test.
    (test_live_chat.py keeps the real chat() and hands it a fake session.)"""
    from mint.agents import live_chat

    def none(*_a, **_k):
        raise live_chat.NoAnswer("no Live model in a test")
    monkeypatch.setattr(live_chat, "chat", none)


@pytest.fixture(autouse=True)
def _nothing_said_before(monkeypatch):
    """What the "user" said in an earlier test is not this test's request."""
    from mint.app import live
    monkeypatch.setattr(live, "_text", "")
