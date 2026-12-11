# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Shared test setup: nothing a test does is written to the real Mint folder, and nothing it runs can touch the
real system (apps, processes, sound, settings): see system_guard.py."""
import os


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
_HOME = os.path.expanduser("~")
WATCHED = [os.path.join(_HOME, "Library", "Application Support", "Mint"),
           os.path.join(_HOME, "Library", "Application Support", "Hey Mint"),
           os.path.join(_HOME, "Library", "Logs", "Mint"),
           os.path.join(_HOME, ".claude")]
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
                if ".claude" in root and "mint" not in p.lower():
                    continue                       # of ~/.claude only what is Mint's
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                out[p] = (st.st_mtime_ns, st.st_size)
    return out


def _app_written(path: str) -> bool:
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
def _no_real_teams_note(tmp_path, monkeypatch):
    """The note of the Teams switches the speaker timeline turned on: a test never reads or writes the real one (a
    leftover file there would make resume_pending run real Accessibility calls)."""
    from mint.tools import meeting_ax, meetings
    note = tmp_path / "teams-tree-ask.json"
    monkeypatch.setattr(meetings, "NATIVE_NOTE", note)
    monkeypatch.setattr(meeting_ax, "STATE_FILE", note)
    yield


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
    monkeypatch.setattr(extras, "ensure", lambda pack, say=None: False)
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
