"""Shared test setup: nothing a test does is written to the real Mint folder."""
import pytest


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
    monkeypatch.setattr(app_map, "MAP_FILE", tmp_path / "app-map.json")
    monkeypatch.setattr(app_map, "CLEANUP_FLAG", base / "cleanup-v1.json")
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
