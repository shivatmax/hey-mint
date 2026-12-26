# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint Lite (L1 + L1b, Dec 2026): the small resident helper that owns dictation and the clipboard history, so the full
Mint only loads when the user talks to it.

No sound, no microphone, no real pasteboard, no real Mint: capture, model, paste and pasteboard are fakes, the files are
in a scratch folder (MINT_LITE_DIR), the Swift Ear is read as text.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

import numpy as np
import pytest

try:
    from mint.app import lite, lite_client
    from mint.core import hotkeys, prefs, safe_paths
    from mint.tools import clipboard as clip_tools
    from mint.tools import everyday as skills
    from mint.tools import file_ops
    from mint.tools import harness as harness_tools
    from mint.ui import clipboard_window
    from mint.ui import presence as ui
    from mint.voice import dictation, dictation_live
except ImportError:
    from mint import (clip_tools, clipboard_window, dictation, dictation_live, file_ops, harness_tools, hotkeys, lite,
                      lite_client, prefs, safe_paths, skills, ui)

ROOT = Path(lite.__file__).resolve().parents[2 if "app" in Path(lite.__file__).parts[-2:-1] else 1]


@pytest.fixture(autouse=True)
def scratch(monkeypatch, tmp_path):
    """Lite's files, the dictation history and the clipboard history all live in a scratch folder."""
    folder = Path(tempfile.mkdtemp(prefix="ml", dir="/tmp"))          # short: a socket path is limited to ~100 characters
    monkeypatch.setenv("MINT_LITE_DIR", str(folder))
    monkeypatch.setattr(dictation, "HISTORY", tmp_path / "dictations.jsonl")
    monkeypatch.setattr(dictation, "RECORDINGS", tmp_path / "dictations")
    monkeypatch.setattr(clip_tools, "STORE", tmp_path / "clipboard")
    monkeypatch.setattr(clip_tools, "_loaded", False)
    monkeypatch.setattr(clip_tools, "LITE", False)
    monkeypatch.setattr(clip_tools, "_watch_started", False)
    monkeypatch.setattr(clip_tools, "_hist_stamp", [None])
    monkeypatch.setattr(lite_client, "_in_lite", [False])
    monkeypatch.setattr(clip_tools, "HISTORY", [])
    for owner, name in ((dictation, "NO_SDK"), (dictation, "PILL_ALWAYS"), (dictation, "LEVEL_HOOK"), (dictation._rec, "on_change")):
        monkeypatch.setattr(owner, name, getattr(owner, name))       # (Lite.load sets these for good)
    monkeypatch.setattr(dictation, "PILL_ALWAYS", False)
    yield folder
    clip_tools.stop_watching()
    shutil.rmtree(folder, ignore_errors=True)


OWNS = ("dictation", "clipboard", "clipboard_key", "files", "meetings", "menubar", "windows")


def write_owner(folder, pid=None, age=0.0, owns=OWNS):
    path = Path(folder) / "lite.pid"
    path.write_text(json.dumps({"pid": os.getpid() if pid is None else pid, "ppid": 1, "started": time.time(),
                                "owns": list(owns)}))
    if age:
        old = time.time() - age
        os.utime(path, (old, old))
    return path


# --- import budget -----------------------------------------------------------------------------------------------------

BUDGET = """
import json, os, resource, sys, tempfile, time
from pathlib import Path
os.environ["MINT_LITE_DIR"] = sys.argv[1]
try:
    from mint.app import lite
except ImportError:
    from mint import lite
try:
    from mint.voice import dictation
    from mint.tools import clipboard as clip_tools
except ImportError:
    from mint import dictation, clip_tools
scratch = Path(sys.argv[1]) / "data"
dictation.HISTORY = scratch / "d.jsonl"; dictation.RECORDINGS = scratch / "dd"      # (not the user's files)
clip_tools.STORE = scratch / "clip"
import AppKit


class _Item:
    def __init__(self): self._b = AppKit.NSButton.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 30, 24))
    def button(self): return self._b
    def setMenu_(self, menu): self.menu = menu


class _Bar:                                     # (a real status item would flash in the user's menu bar for the test)
    def statusItemWithLength_(self, n): return _Item()
    def removeStatusItem_(self, item): pass


helper = lite.Lite(hotkeys_on=False, menubar_on=True, bar=_Bar()).init()      # with its menu bar icon: it is part of the budget
try:
    from mint.ui import file_panel
except ImportError:
    from mint import file_panel          # (the panel: loaded on its first ⌃⌥F, here to be counted)
after_init = sorted(sys.modules)
# The meeting detector runs for real below, in a process without the tests' system guard: it must not read this Mac
# (who holds the mic) nor, in a call, ask the user's browser for its tabs or start the installed recorder.
from mint.tools import meetings
from mint.voice import devices
devices.mic_users = lambda exclude_pids=None: []
devices.output_bundles = lambda: set()
meetings._read_tabs = lambda name: []
meetings._recorder_json = lambda *args, timeout=5: {}
helper.start_background()                       # the watcher, the meeting detector, the heartbeat, the settings watch
time.sleep(2.5)
rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576
names = sorted(sys.modules)
print(json.dumps({"heavy": lite.heavy_loaded(), "genai": "google.genai" in sys.modules, "mint": [n for n in names if n.startswith("mint")],
                  "all": names, "after_init": after_init, "rss": rss, "footprint": lite.footprint_mb(),
                  "owner": open(os.path.join(sys.argv[1], "lite.pid")).read()}))
helper.cleanup()
"""

LITE_ADDS_MB = 20          # what Lite may add to a bare `import AppKit, Quartz` (see the comment in the test)
DENY = ("numpy", "PIL", "httpx", "google", "requests", "pydantic", "websockets", "pyaudio")
# The network stack (urllib.request pulls http.client, email and ssl: ~2 MB of the ~13 MB Lite adds) and difflib (meetings'
# echo filter) are loaded by the one call that needs them, not at start-up.
DENY_MODULES = ("urllib.request", "http.client", "ssl", "difflib",
                "mint.tools.mint_apps", "zipfile")           # (only with an app that was added)


BASELINE = """
import ctypes, os
import AppKit, Quartz
buf = (ctypes.c_uint64 * 40)()
ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage(os.getpid(), 2, buf)
print(round(buf[9] / 1048576, 1))
"""


def test_lite_imports_only_what_dictation_and_the_clipboard_need(scratch):
    # Measured the way the app runs: from compiled bytecode (the build ships it; compiling the sources in the process costs
    # ~10 MB that nobody ever pays). A shell with PYTHONDONTWRITEBYTECODE would otherwise count the compiler: so the first run
    # fills a scratch bytecode cache and the second, measured one reads it.
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}
    env.update(PYTHONPATH=os.pathsep.join([str(ROOT)] + sys.path), PYTHONPYCACHEPREFIX=str(scratch / "pyc"))
    for _ in range(2):
        done = subprocess.run([sys.executable, "-c", BUDGET, str(scratch)], cwd=ROOT, capture_output=True, text=True,
                              timeout=90, env=env)
        assert done.returncode == 0, done.stderr[-800:]
        (scratch / "lite.pid").unlink(missing_ok=True)
    report = json.loads(done.stdout.strip().splitlines()[-1])
    assert report["genai"] is False and report["heavy"] == [], report["heavy"]
    names = " ".join(report["mint"])
    for heavy in ("session", "notch", "vision", "registry", "harness", "island", "hud", "orb", "skillbook", "llm"):
        assert not any(n.rsplit(".", 1)[-1].startswith(heavy) for n in report["mint"]), (heavy, names)
    for needed in ("dictation", "hotkeys", "clip_tools" if "clip_tools" in names else "clipboard", "lite_client",
                   "file_ops", "file_panel"):
        assert needed in names, needed
    for stage in ("after_init", "all"):                  # at init, and after the watcher, detector and heartbeat have run
        loaded = {n.split(".")[0] for n in report[stage]}
        assert not loaded & set(DENY), (stage, sorted(loaded & set(DENY)))
        assert not set(report[stage]) & set(DENY_MODULES), (stage, sorted(set(report[stage]) & set(DENY_MODULES)))
    # Memory as Activity Monitor counts it (phys_footprint), against a bare `import AppKit, Quartz` in the same Python: the
    # PyObjC bridge alone is ~90 MB on macOS 27 (it was ~40 MB earlier - the OS decides), so the budget is what LITE ADDS
    # on top of it: ~10 MB measured on the 99 MB floor (menu bar icon included), 120 in all. On macOS 27.2, where the bare import
    # reads ~27 MB, the same Lite reads 13.7-15.4 MB above it (v0.9.9 40.7 MB, v1.0.0+ 42.1-42.4 MB; the same 284 modules, so
    # nothing new is imported: allocator/OS drift), so 15 failed on a clean main. The precise guard against a heavier Lite is the
    # module deny-lists above; this number only catches a big leak or an import that slipped past them, so it is floor + 20.
    # Peak resident also counts the shared frameworks: capped loosely.
    base = subprocess.run([sys.executable, "-c", BASELINE], capture_output=True, text=True, timeout=60)
    floor = float(base.stdout.strip().splitlines()[-1])
    assert report["footprint"] is not None and report["footprint"] - floor < LITE_ADDS_MB and report["footprint"] < 120, (report["footprint"], floor)   # (with the menu bar icon: ~10)
    assert report["rss"] < 125 + max(0.0, floor - 50), report["rss"]      # (the icon's drawing frameworks: ~5 MB shared)
    assert json.loads(report["owner"])["owns"] == list(OWNS)
    assert not (scratch / "lite.pid").exists(), "cleanup removes the ownership file"


def test_clip_tools_and_the_declarations_load_genai_only_when_asked():
    code = ("import sys\ntry:\n    from mint.tools import clipboard as c\nexcept ImportError:\n    from mint import clip_tools as c\n"
            "assert 'google.genai' not in sys.modules\nc.declarations()\nassert 'google.genai' in sys.modules\nprint('ok')")
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60,
                          env=dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT)] + sys.path)))
    assert done.stdout.strip() == "ok", done.stderr[-600:]


def test_the_guards_are_one_list_for_mint_and_lite():
    assert harness_tools._blocked is safe_paths._blocked
    assert harness_tools._SECRET_NAMES is safe_paths._SECRET_NAMES
    assert harness_tools._password_field is safe_paths._password_field
    assert safe_paths._blocked(Path.home() / ".ssh" / "id_rsa")
    assert not safe_paths._blocked(Path.home() / "Downloads" / "notes.txt")
    assert safe_paths.has_secret("password: hunter2") and not safe_paths.has_secret("hello")


# --- ownership: one owner of the dictation key and of the clipboard ---------------------------------------------------

class Hold:
    stopped = 0

    def stop(self):
        self.stopped += 1


class Hot:
    def __init__(self):
        self.registered = []
        self.callbacks = {}

    def register(self, key, callback, on_release=None):
        if not key:
            return False
        self.registered.append(key)
        self.callbacks[key] = callback
        return True

    def clear(self):
        self.registered.clear()
        self.callbacks.clear()


def presence(monkeypatch):
    """A stand-in for ui.Presence (its methods run on it unbound): records what gets registered."""
    me = types.SimpleNamespace(_hotkeys=Hot(), _dictation_hold=None, hud=None, calls=[])
    monkeypatch.setattr(dictation, "register", lambda keys, hot=None, guard=None: me.calls.append(("dictation", guard))
                        or Hold())
    for name in ("_look_for_lite", "_register_dictation", "watch_lite", "register_shortcuts"):
        setattr(me, name, types.MethodType(getattr(ui.Presence, name), me))
    me._register_talk_hold = lambda keys: None
    me._lite_has_menubar = lambda: False
    me.refresh_usage = lambda: None
    me._face_sent = me._face_want = None
    me._sync_item = lambda: None                                    # (the menu bar icon: test_menubar.py)
    me.fire = lambda *a: None
    monkeypatch.setattr(ui.prefs, "get", lambda key: {"toggle": "", "dictate": "fn", "clipboard": "ctrl+option+v",
                                                   "files": "ctrl+option+f"} if key == "shortcuts" else None)
    return me


def test_mint_leaves_the_dictation_key_and_the_clipboard_to_a_live_lite(monkeypatch, scratch):
    write_owner(scratch)
    me = presence(monkeypatch)
    me.register_shortcuts()
    assert me.calls == [], "Lite holds the dictation key: Mint does not register it"
    assert me._hotkeys.registered == [], "... nor the clipboard shortcut"
    assert me._lite_owned == set(OWNS)
    assert "ctrl+option+f" not in me._hotkeys.registered, "... nor File Actions' key"


def test_mint_registers_all_three_itself_when_lite_is_gone(monkeypatch, scratch):
    me = presence(monkeypatch)
    me.register_shortcuts()
    assert [c[0] for c in me.calls] == ["dictation"]
    assert "ctrl+option+v" in me._hotkeys.registered and "ctrl+option+f" in me._hotkeys.registered


@pytest.mark.parametrize("how", ["stale", "dead"])
def test_a_stale_or_dead_lite_does_not_own_anything(monkeypatch, scratch, how):
    if how == "stale":                                               # (a reused pid: alive, but not the Lite that wrote it)
        path = write_owner(scratch, age=lite_client.STALE + 5)
        row = json.loads(path.read_text())
        row["pstart"] = lite_client.process_start(os.getpid()) - 9999
        path.write_text(json.dumps(row))
        os.utime(path, (time.time() - lite_client.STALE - 5,) * 2)
    else:
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        write_owner(scratch, pid=dead.pid)
    me = presence(monkeypatch)
    me.register_shortcuts()
    assert [c[0] for c in me.calls] == ["dictation"] and "ctrl+option+v" in me._hotkeys.registered


def test_a_lite_that_only_does_the_clipboard_leaves_dictation_to_mint(monkeypatch, scratch):
    write_owner(scratch, owns=("clipboard", "files", "meetings"))
    me = presence(monkeypatch)
    me.register_shortcuts()
    assert [c[0] for c in me.calls] == ["dictation"]
    assert "ctrl+option+v" in me._hotkeys.registered, "(the key is its own job: clipboard_key)"
    write_owner(scratch, owns=("dictation", "clipboard", "meetings"))
    me = presence(monkeypatch)
    me.register_shortcuts()
    assert "ctrl+option+v" in me._hotkeys.registered and "ctrl+option+f" in me._hotkeys.registered


def test_the_handoff_follows_lite_both_ways(monkeypatch, scratch):
    me = presence(monkeypatch)
    me.register_shortcuts()
    assert len(me.calls) == 1                                        # no Lite: Mint holds the key
    write_owner(scratch)                                             # Lite starts: the pid file appears
    me.watch_lite()
    assert me._lite_owned == set(OWNS)
    assert len(me.calls) == 1 and me._hotkeys.registered == [], "Mint stepped aside (the dictation hold was stopped)"
    (scratch / "lite.pid").unlink()                                  # Lite exits: the file goes
    me.watch_lite()
    assert me._lite_owned == frozenset()
    assert len(me.calls) == 2 and {"ctrl+option+v", "ctrl+option+f"} <= set(me._hotkeys.registered), \
        "Mint is the fallback again"


def test_a_killed_lite_is_noticed_by_the_slow_look(monkeypatch, scratch):
    """kill -9 leaves lite.pid behind (same file, fresh heartbeat): the 30 s look finds the pid dead."""
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    path = write_owner(scratch)                                      # alive (this process) ...
    me = presence(monkeypatch)
    me.register_shortcuts()
    assert me._lite_owned
    inode = path.stat().st_ino
    row = json.loads(path.read_text())
    row["pid"] = dead.pid                                            # ... then it dies; the file stays (same inode)
    with open(path, "r+") as f:
        f.seek(0)
        f.truncate()
        f.write(json.dumps(row))
    assert path.stat().st_ino == inode
    me.watch_lite()
    assert me._lite_owned, "the file did not change and 30 s have not passed: no look yet"
    me._lite_look = (lite_client.pid_stamp(), time.monotonic() - ui.LITE_LOOK_EVERY - 1)
    me.watch_lite()
    assert me._lite_owned == frozenset() and len(me.calls) == 1      # (Mint registered dictation itself, now)


def test_the_fallback_key_does_nothing_once_lite_is_back(monkeypatch, scratch):
    """Both could hold the key for a moment (Lite back, Mint not yet stepped aside): Mint's handlers ignore the key."""
    started = []
    fake = types.SimpleNamespace(start=lambda *a: started.append("start"), finish=lambda: None,
                                 toggle=lambda: started.append("toggle"), cancel=lambda: None,
                                 prime=lambda: started.append("prime"), unprime=lambda: None)
    holds = []
    taps = []

    class Hold:
        HOLD = 0.28
        SHARED_WAIT = 0.1
        FN_HOLD = 0.2

        def __init__(self, name, on_hold, on_release, on_double_tap=None, on_cancel=None, on_down=None, on_drop=None,
                     on_tap=None):
            holds.append((on_hold, on_double_tap, on_down))
            taps.append(on_tap)

        def start(self):
            pass
    monkeypatch.setattr(hotkeys, "ModifierHold", Hold)
    for name in ("start", "finish", "toggle", "cancel", "prime", "unprime"):
        monkeypatch.setattr(dictation, name, getattr(fake, name))
    allowed = [True]
    dictation.register({"dictate": "fn"}, Hot(), guard=lambda: allowed[0])
    on_hold, on_double, on_down = holds[0]
    on_down()
    on_hold()
    on_double()
    assert started == ["prime", "start", "toggle"]
    monkeypatch.setattr(dictation, "tap", lambda: started.append("tap") or True)
    assert taps[0]() is True and started[-1] == "tap"
    allowed[0] = False
    on_down()
    on_hold()
    on_double()
    assert taps[0]() is False, "the one-tap finish is gated too"
    assert started == ["prime", "start", "toggle", "tap"]


def test_mint_does_not_answer_what_lite_is_dictating(scratch):
    assert lite_client.dictating() is False
    path = scratch / "lite.dictating"
    path.write_text(json.dumps({"pid": os.getpid()}))
    assert lite_client.dictating() is True
    path.write_text(json.dumps({"pid": 99999999}))                   # a Lite that died mid-dictation: left over
    assert lite_client.dictating() is False
    path.write_text(json.dumps({"pid": os.getpid()}))
    old = time.time() - lite_client.DICTATING_MAX - 5
    os.utime(path, (old, old))
    assert lite_client.dictating() is False


def test_a_live_lite_stays_the_owner_after_the_mac_slept(scratch):
    """Audit: a Mac asleep for 95 s+ made a live Lite look stale; Mint took the keys back and an fn press dictated twice."""
    write_owner(scratch, age=lite_client.STALE + 600)                   # (this process: alive; no start time recorded)
    assert lite_client.owns_dictation()
    path = scratch / "lite.pid"
    row = json.loads(path.read_text())
    row["pstart"] = lite_client.process_start(os.getpid())
    path.write_text(json.dumps(row))
    old = time.time() - 3600
    os.utime(path, (old, old))
    assert lite_client.owns_dictation(), "alive, and really the same process: whatever the heartbeat says"
    row["pstart"] = row["pstart"] - 5000                                # a pid that was reused by another process
    path.write_text(json.dumps(row))
    os.utime(path, (old, old))
    assert not lite_client.owns_dictation()


def test_lite_records_its_own_start_time_and_beats_on_wake(scratch, monkeypatch):
    monkeypatch.setattr(lite.Lite, "quit", lambda self: None)
    me = lite.Lite(hotkeys_on=False)
    me.claim()
    row = json.loads((scratch / "lite.pid").read_text())
    assert abs(row["pstart"] - lite_client.process_start(os.getpid())) < 1.5
    old = time.time() - 4000
    os.utime(scratch / "lite.pid", (old, old))
    me.on_wake()
    assert time.time() - (scratch / "lite.pid").stat().st_mtime < 5, "the wake notification beats at once"


# --- the socket -------------------------------------------------------------------------------------------------------

@pytest.fixture
def helper(monkeypatch, scratch):
    """A Lite with its socket up (no run loop, no hotkeys, no threads but the server's)."""
    monkeypatch.setattr(lite.Lite, "quit", lambda self: None)
    me = lite.Lite(hotkeys_on=False)
    me.claim()
    me.server = lite.Server(lite_client.sock_path(), me.handlers)
    me.server.start()
    yield me
    me.server.close()


def test_socket_ping_and_status(helper):
    path = helper.server.path
    assert oct(os.stat(path).st_mode & 0o777) == "0o600"
    assert lite_client.ping(path=path) is True
    status = lite_client.status(path=path)
    assert status["ok"] and status["pid"] == os.getpid()
    assert status["dictating"] is False and status["model_loaded"] is False
    assert status["owns"] == list(OWNS) and status["clipboard_window"] is False
    dictation._rec.on = True
    try:
        assert lite_client.status(path=path)["dictating"] is True
    finally:
        dictation._rec.on = False


def test_socket_errors_and_timeouts(helper):
    path = helper.server.path
    assert lite_client.request("nope", path=path) == {"ok": False, "error": "unknown command 'nope'"}
    raw = lambda data: _raw(path, data)       # noqa: E731
    assert raw(b"not json\n")["ok"] is False
    assert raw(b"[1]\n")["ok"] is False
    assert lite_client.request("ping", path="/tmp/does-not-exist.sock")["ok"] is False      # nobody there: an answer, fast
    helper.handlers["slow"] = lambda request: time.sleep(1.0) or {"ok": True}
    started = time.monotonic()
    assert lite_client.request("slow", timeout=0.2, path=path)["ok"] is False
    assert time.monotonic() - started < 0.8
    helper.handlers["boom"] = lambda request: 1 / 0
    assert "ZeroDivisionError" in lite_client.request("boom", path=path)["error"]
    assert lite_client.ping(path=path), "one bad request does not stop the server"


def _raw(path, data):
    import socket
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(2)
        conn.connect(path)
        conn.sendall(data)
        return json.loads(conn.makefile().readline())


def test_open_clipboard_over_the_socket(helper, monkeypatch):
    opened = []
    monkeypatch.setattr(clipboard_window, "show", lambda: opened.append("show"))
    assert lite_client.request("open_clipboard", path=helper.server.path)["ok"]
    assert opened == ["show"]


def test_mint_opens_the_clipboard_through_lite_when_it_owns_it(helper, monkeypatch):
    asked, local = [], []
    monkeypatch.setattr(clipboard_window, "show", lambda: local.append("show"))
    real = lite_client.request
    monkeypatch.setattr(lite_client, "request", lambda cmd, timeout=2.0, path=None, **a:
                        asked.append(cmd) or real(cmd, timeout, helper.server.path))
    assert clipboard_window.open_anywhere()
    assert asked == ["open_clipboard"] and local == ["show"] * 1       # (Lite's own handler ran the patched show)
    # Lite gone: the window opens here
    (Path(os.environ["MINT_LITE_DIR"]) / "lite.pid").unlink()
    asked.clear()
    local.clear()
    assert clipboard_window.open_anywhere()
    assert asked == [] and local == ["show"]


# --- the helper's own life ----------------------------------------------------------------------------------------------

def test_claim_refuses_a_second_live_lite_and_cleanup_leaves_the_new_ones_files(scratch, monkeypatch):
    monkeypatch.setattr(lite.Lite, "quit", lambda self: None)
    first = lite.Lite(hotkeys_on=False)
    first.claim()
    assert lite_client.owns_dictation()
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
    try:
        write_owner(scratch, pid=other.pid)                          # another live Lite has the file
        second = lite.Lite(hotkeys_on=False)
        with pytest.raises(lite.AlreadyRunning):
            second.claim()
        first.cleanup()
        assert (scratch / "lite.pid").exists(), "a Lite that was replaced does not remove its successor's file"
    finally:
        other.kill()
        other.wait()


def test_the_heartbeat_touches_the_file_and_puts_it_back(scratch, monkeypatch):
    monkeypatch.setattr(lite.Lite, "quit", lambda self: None)
    me = lite.Lite(hotkeys_on=False)
    me.claim()
    path = scratch / "lite.pid"
    old = time.time() - 80
    os.utime(path, (old, old))
    me.heartbeat()
    assert time.time() - path.stat().st_mtime < 5
    path.unlink()
    me.heartbeat()
    assert json.loads(path.read_text())["pid"] == os.getpid()


def test_lite_stops_when_its_parent_is_gone(scratch, monkeypatch):
    stopped = []
    monkeypatch.setattr(lite.Lite, "quit", lambda self: stopped.append("quit"))
    parent = [4242]
    me = lite.Lite(hotkeys_on=False, getppid=lambda: parent[0], parent=4242)
    me.claim()
    assert me.parent.gone() is False
    me.heartbeat()
    assert stopped == []
    parent[0] = 1                                                    # the Ear died: launchd adopts Lite
    assert me.parent.gone() is True
    me.heartbeat()
    me.heartbeat()
    assert stopped == ["quit"], "once"
    assert lite.ParentWatch(lambda: None, parent=1).watching() is False, "started by launchd: nobody to follow"


def test_the_parent_exit_is_a_kernel_event_not_a_poll():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.4)"])
    fired = threading.Event()
    watch = lite.ParentWatch(fired.set, parent=child.pid, getppid=lambda: child.pid)
    watch.start()
    assert not fired.wait(0.15)
    child.wait()
    assert fired.wait(3.0), "kqueue NOTE_EXIT woke the watcher"
    gone = threading.Event()                                         # a parent that is already gone: at once
    lite.ParentWatch(gone.set, parent=child.pid, getppid=lambda: child.pid).start()
    assert gone.wait(3.0)


def test_settings_watch_wakes_on_a_write_and_a_replace(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{}")
    seen = []
    lite.FileWatch(path, lambda: seen.append(time.monotonic())).start()
    time.sleep(0.3)
    path.write_text('{"a": 1}')
    deadline = time.time() + 3
    while not seen and time.time() < deadline:
        time.sleep(0.05)
    assert seen, "a write was seen"
    seen.clear()
    replacement = tmp_path / "new.json"
    replacement.write_text('{"a": 2}')
    os.replace(replacement, path)
    deadline = time.time() + 3
    while not seen and time.time() < deadline:
        time.sleep(0.05)
    assert seen, "an atomic replace was seen"
    seen.clear()
    time.sleep(0.5)
    path.write_text('{"a": 3}')
    deadline = time.time() + 3
    while not seen and time.time() < deadline:
        time.sleep(0.05)
    assert seen, "... and the new file is watched too"


# --- dictation in Lite: fake capture, model and paste -----------------------------------------------------------------------

def speech(seconds=1.5):
    t = np.arange(int(seconds * 16000)) / 16000
    loud = np.sin(2 * np.pi * 220 * t) * 0.3
    loud[: len(t) // 3] *= 0.01
    return (loud * 32767).astype(np.int16).tobytes()


def test_a_dictation_in_lite_shows_the_pill_marks_itself_and_pastes(monkeypatch, scratch):
    me = lite.Lite(hotkeys_on=False)
    monkeypatch.setattr(dictation, "PILL_ALWAYS", True)
    monkeypatch.setattr(dictation._rec, "on_change", me._marker)
    monkeypatch.setattr(dictation.Capture, "_plain_mic_if_needed", lambda self, gen=None: None)    # no microphone
    monkeypatch.setattr(dictation, "engine", lambda: "gemini")           # (no live words: the pill is shown anyway)
    monkeypatch.setattr(dictation, "_front_app", lambda: "")
    monkeypatch.setattr(dictation, "prefs_get", lambda key: None)
    monkeypatch.setattr(dictation, "transcribe", lambda pcm, app="": "hello from lite")
    pasted = []
    monkeypatch.setattr(dictation, "_paste", lambda text: pasted.append(text) or True)
    hops = []
    monkeypatch.setattr(dictation_live.AppHelper, "callAfter", lambda fn, *a: hops.append(fn))
    monkeypatch.setattr(dictation_live, "_view", dictation_live._View())
    dictation._state.clear()
    dictation._state.update(mode="idle")
    dictation._rec.end()

    marker = scratch / "lite.dictating"
    dictation.prime()                                                    # the key went down
    assert marker.exists() and lite_client.dictating(), "Mint is told: do not answer this speech"
    dictation.start()
    dictation._rec.feed(speech(), plain=True)                            # the fake microphone
    assert dictation.snapshot()["mode"] == "recording"
    dictation.finish()
    deadline = time.time() + 5
    while dictation._state.get("mode") != "done" and time.time() < deadline:
        time.sleep(0.02)
    assert dictation._state["mode"] == "done" and pasted == ["hello from lite"]
    assert not marker.exists(), "the marker goes when the key is up"
    assert dictation.history(1)[0]["text"] == "hello from lite", "the history Mint's tools read"
    assert len(hops) >= 3, "show, working, done: every window touch hops to the main thread"
    assert dictation_live._view.panel is None, "nothing built or drawn off the main thread"


def test_cancel_removes_the_marker_and_a_tap_too(monkeypatch, scratch):
    me = lite.Lite(hotkeys_on=False)
    monkeypatch.setattr(dictation._rec, "on_change", me._marker)
    monkeypatch.setattr(dictation.Capture, "_plain_mic_if_needed", lambda self, gen=None: None)
    monkeypatch.setattr(dictation, "_live_view", lambda *a: None)
    monkeypatch.setattr(dictation, "_front_app", lambda: "")
    monkeypatch.setattr(dictation, "engine", lambda: "gemini")
    dictation._state.clear()
    dictation._state.update(mode="idle")
    dictation._rec.end()
    dictation.prime()
    assert (scratch / "lite.dictating").exists()
    dictation.unprime()                                                  # it was a tap
    assert not (scratch / "lite.dictating").exists()
    dictation.prime()
    dictation.start()
    dictation.cancel()
    assert not (scratch / "lite.dictating").exists() and not dictation._rec.on


def test_the_pill_is_shown_without_live_words_only_in_lite(monkeypatch):
    calls = []
    monkeypatch.setattr(dictation, "_live_view", lambda call, *a: calls.append(call))
    monkeypatch.setattr(dictation, "engine", lambda: "gemini")
    monkeypatch.setattr(dictation, "prefs_get", lambda key: False if key == "dictation_live_text" else None)
    dictation._live_start()
    assert calls == ["skip"], "the full Mint, live words off: the island shows it"
    calls.clear()
    monkeypatch.setattr(dictation, "PILL_ALWAYS", True)
    dictation._live_start()
    assert calls == ["show"], "Lite has no island: the pill"
    dictation._live_stop()


def test_lite_registers_dictation_and_the_clipboard_key_and_follows_the_settings(monkeypatch, scratch):
    keys = {"dictate": "fn", "clipboard": "ctrl+option+v", "files": "ctrl+option+f"}
    registered = []
    monkeypatch.setattr(dictation, "register", lambda k, hot=None, guard=None: registered.append((k, guard)) or Hold())
    monkeypatch.setattr(prefs, "get", lambda key: keys if key == "shortcuts" else None)
    me = lite.Lite(hotkeys_on=False)
    me.hot = Hot()
    me.register()
    assert registered and registered[0][1] is None, "Lite's key is never gated"
    assert me.hot.registered == ["ctrl+option+v", "ctrl+option+f"] and me.clip_key_ok and me.files_key_ok
    assert me.hot.callbacks["ctrl+option+f"].__wrapped__ is file_ops.hotkey
    keys["clipboard"] = ""
    me.register()
    assert me.hot.registered == ["ctrl+option+f"], "a key cleared in Settings is let go"
    # the settings hop: a changed "shortcuts" value re-registers on the main thread
    hops = []
    from PyObjCTools import AppHelper
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: hops.append(fn))
    me._prefs_changed("theme", "blue")
    assert hops == []
    me._prefs_changed("shortcuts", keys)
    assert len(hops) == 1 and hops[0].__wrapped__ == me.register


def test_taken_keys_are_retried_a_few_times_and_never_touch_dictation(monkeypatch, scratch):
    """Audit: each retry scheduled two timers and reset the count - unbounded, and every one re-created the dictation hold."""
    class Taken(Hot):
        def __init__(self):
            super().__init__()
            self.attempts = 0

        def register(self, key, callback, on_release=None):
            self.attempts += 1
            return False
    holds = []
    monkeypatch.setattr(dictation, "register", lambda k, hot=None, guard=None: holds.append(Hold()) or holds[-1])
    monkeypatch.setattr(prefs, "get", lambda key: {"dictate": "fn", "clipboard": "ctrl+option+v",
                                                   "files": "ctrl+option+f"} if key == "shortcuts" else None)
    timers = []

    class FakeTimer:
        def __init__(self, delay, fn):
            self.delay, self.fn, self.daemon, self.cancelled = delay, fn, False, False
            timers.append(self)

        def start(self):
            pass

        def cancel(self):
            self.cancelled = True
    monkeypatch.setattr(lite.threading, "Timer", FakeTimer)
    from PyObjCTools import AppHelper
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: fn())
    me = lite.Lite(hotkeys_on=False)
    me.hot = Taken()
    me.register()
    assert me.clip_key_ok is False and me.files_key_ok is False
    assert [t.delay for t in timers] == [lite.KEY_RETRY[0]]
    for _ in range(12):                                       # the timers fire, one after another
        live = [t for t in timers if not t.cancelled]
        if not live:
            break
        timers.remove(live[-1])
        live[-1].fn()
    assert me.hot.attempts <= 2 + 2 * len(lite.KEY_RETRY), "capped: two keys, the first try and each retry"
    assert len(holds) == 1 and holds[0].stopped == 0, "the dictation hold was never recreated by a retry"
    assert not [t for t in timers if not t.cancelled], "no timer left pending after the last retry"


def test_a_retry_registers_only_the_keys_that_failed(monkeypatch, scratch):
    monkeypatch.setattr(dictation, "register", lambda k, hot=None, guard=None: Hold())
    monkeypatch.setattr(prefs, "get", lambda key: {"dictate": "fn", "clipboard": "ctrl+option+v",
                                                   "files": "ctrl+option+f"} if key == "shortcuts" else None)
    monkeypatch.setattr(lite.threading, "Timer", lambda delay, fn: types.SimpleNamespace(
        daemon=False, start=lambda: None, cancel=lambda: None))
    class OneTaken(Hot):
        taken = {"ctrl+option+f"}

        def register(self, key, callback, on_release=None):
            if key in self.taken:
                return False
            return super().register(key, callback, on_release)
    me = lite.Lite(hotkeys_on=False)
    me.hot = OneTaken()
    me.register()
    assert me.hot.registered == ["ctrl+option+v"] and me.clip_key_ok and not me.files_key_ok
    OneTaken.taken = set()
    me.retry_keys()
    assert me.hot.registered == ["ctrl+option+v", "ctrl+option+f"] and me.files_key_ok
    assert me.hold is not None and me.hold.stopped == 0


# --- the clipboard: history, watcher, window ---------------------------------------------------------------------------

class Board:
    """A fake pasteboard: text only."""

    def __init__(self):
        self.count = 1
        self.text = ""

    def put(self, text):
        self.text = text
        self.count += 1

    def changeCount(self):
        return self.count

    def types(self):
        return ["public.utf8-plain-text"] if self.text else []

    def stringForType_(self, kind):
        return self.text or None

    def dataForType_(self, kind):
        return None

    def readObjectsForClasses_options_(self, classes, options):
        return []


def wait_for(check, seconds=4.0):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if check():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def watcher(monkeypatch, scratch):
    board = Board()
    monkeypatch.setattr(clip_tools, "_board", lambda: board)
    monkeypatch.setattr(clip_tools, "_watch_pause", lambda: time.sleep(0.03))
    monkeypatch.setattr(clip_tools, "_screenshots_saved", lambda: None)
    monkeypatch.setattr(clip_tools, "_own_counts", set())
    return board


def test_lite_watcher_records_copies(watcher, monkeypatch, scratch):
    monkeypatch.setattr(clip_tools, "LITE", True)
    monkeypatch.setattr(lite_client, "_in_lite", [True])
    clip_tools.start_watching()
    watcher.put("first copy")
    assert wait_for(lambda: [h["text"] for h in clip_tools.HISTORY] == ["first copy"])
    watcher.put("second copy")
    assert wait_for(lambda: [h["text"] for h in clip_tools.HISTORY] == ["second copy", "first copy"])
    def saved():                                       # the history is saved a moment after it changes in memory
        try:
            return [r["text"] for r in json.loads((clip_tools.STORE / "history.json").read_text())]
        except (OSError, ValueError):
            return None
    assert wait_for(lambda: saved() == ["second copy", "first copy"]), f"the file the full Mint reads: {saved()}"
    watcher.put("a" * 4 + "token: sk-abcdefghijklmnopqrstuvwx")        # a key: shown masked, never written
    assert wait_for(lambda: clip_tools.HISTORY[0].get("secret"))
    assert "sk-abcdef" not in (clip_tools.STORE / "history.json").read_text()


def test_what_the_full_mint_puts_on_the_clipboard_is_not_a_copy(watcher, monkeypatch, scratch):
    """Mint borrows the clipboard under BOARD_LOCK (a paste, a restore): written to a file, so Lite's watcher skips it."""
    monkeypatch.setattr(clip_tools, "LITE", True)
    monkeypatch.setattr(lite_client, "_in_lite", [True])
    clip_tools.start_watching()
    watcher.put("real copy")
    assert wait_for(lambda: len(clip_tools.HISTORY) == 1)
    # the full Mint, a different process in life, is using the clipboard: its lock writes this file (BoardLock, tested below)
    marker = scratch / "lite.clipboard"
    marker.write_text(repr(time.time() + 30))
    watcher.put("temporary paste text")
    time.sleep(0.3)
    assert lite_client.clipboard_activity()[0] is True
    marker.write_text(repr(time.time() + lite_client.GRACE))
    watcher.put("restored user clip")                                   # (Mint's restore, inside the grace after release)
    time.sleep(0.5)
    assert [h["text"] for h in clip_tools.HISTORY] == ["real copy"], "neither the paste nor the restore was recorded"
    time.sleep(lite_client.GRACE + 0.3)
    watcher.put("a later real copy")
    assert wait_for(lambda: clip_tools.HISTORY and clip_tools.HISTORY[0]["text"] == "a later real copy")


def test_the_full_mints_watcher_waits_while_lite_keeps_the_history(watcher, monkeypatch, scratch):
    monkeypatch.setattr(clip_tools, "WATCH_LITE_LOOK", 0.05)
    write_owner(scratch)
    clip_tools.start_watching()                                         # (the full Mint: LITE is False)
    watcher.put("copied while Lite owns it")
    time.sleep(0.4)
    assert clip_tools.HISTORY == [], "Mint's watcher stays out of it"
    (scratch / "lite.pid").unlink()                                     # Lite is gone: Mint takes over
    assert wait_for(lambda: [h["text"] for h in clip_tools.HISTORY] == ["copied while Lite owns it"])


def test_two_processes_share_one_history_file(monkeypatch, scratch):
    clip_tools._load()
    clip_tools._remember({"kind": "text", "text": "from lite", "label": "from lite"})
    version = clip_tools.VERSION[0]
    path = clip_tools.STORE / "history.json"
    rows = json.loads(path.read_text())
    rows.insert(0, {"id": "other1", "at": time.time() + 1, "kind": "text", "text": "from mint", "label": "from mint",
                    "source": "mint", "key": "x"})
    time.sleep(0.01)
    path.write_text(json.dumps(rows))                                   # the other process wrote
    clip_tools._load()
    assert [h["text"] for h in clip_tools.HISTORY] == ["from mint", "from lite"] and clip_tools.VERSION[0] > version
    clip_tools._remember({"kind": "text", "text": "newer", "label": "newer"})   # ... and this one does not drop its row
    assert [r["text"] for r in json.loads(path.read_text())] == ["newer", "from mint", "from lite"]
    # a key copied here stays in memory through a reload by someone else's write
    clip_tools._remember({"kind": "text", "text": "sk-abcdefghijklmnopqrstuvwxyz", "label": "Secret", "secret": True})
    rows = json.loads(path.read_text())
    time.sleep(0.01)
    path.write_text(json.dumps(rows + [{"id": "z", "at": 1.0, "kind": "text", "text": "old", "label": "old", "key": "y"}]))
    clip_tools._load()
    assert any(h.get("secret") for h in clip_tools.HISTORY)


def test_a_copy_mint_just_noted_keeps_its_label_when_lite_sees_it(monkeypatch, scratch):
    clip_tools._load()
    clip_tools._remember({"kind": "text", "text": "Mint copied this", "label": "Mint copied this", "source": "mint"})
    clip_tools._remember({"kind": "text", "text": "Mint copied this", "label": "Mint copied this"})     # Lite's snapshot
    assert len(clip_tools.HISTORY) == 1 and clip_tools.HISTORY[0]["source"] == "mint"


def test_mints_pasteboard_lock_marks_the_file_only_for_a_live_lite(scratch):
    lock = lite_client.BoardLock()
    with lock:
        assert not (scratch / "lite.clipboard").exists(), "no Lite: nothing to tell"
    write_owner(scratch)
    with lock:
        with lock:                                                       # (re-entrant)
            assert lite_client.clipboard_activity()[0] is True
        assert lite_client.clipboard_activity()[0] is True
    busy, touched = lite_client.clipboard_activity()
    assert busy is True and time.time() - touched < 2, "still Mint's for a moment after it let go"
    time.sleep(lite_client.GRACE + 0.2)
    assert lite_client.clipboard_activity()[0] is False
    lite_client._in_lite[0] = True                                       # Lite's own holds are never marked
    (scratch / "lite.clipboard").unlink()
    with lock:
        assert not (scratch / "lite.clipboard").exists()


def test_skills_pasteboard_lock_is_the_marking_one():
    assert isinstance(skills.BOARD_LOCK, lite_client.BoardLock)
    assert skills.BOARD_LOCK.acquire(blocking=False)
    skills.BOARD_LOCK.release()


def test_the_clipboard_window_in_lite_loads_no_orb_island_or_notch_and_ticks_only_while_shown():
    src = Path(clipboard_window.__file__).read_text()
    assert "if not clip_tools.LITE" in src and "self.ticker = None" in src
    assert "scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_" in src.split("def _ticking")[1].split("def _notch")[0]
    build = src.split("def _build")[1].split("# --- showing")[0]
    assert "scheduledTimer" not in build, "no 20 Hz timer from the moment the window is built"
    window = clipboard_window.ClipboardWindow()
    assert window._hud() is None or not clip_tools.LITE
    clip_tools.LITE = True
    try:
        assert window._hud() is None
    finally:
        clip_tools.LITE = False


def test_every_ear_start_restart_and_stop_of_lite_is_in_the_swift_ear():
    here = Path(__file__).resolve()
    ear = next((root / sub for root in (here.parents[1], here.parents[3]) for sub in ("launcher/ear", "jarvis/launcher/ear")
                if (root / sub / "main.swift").exists()), None)
    if ear is None:
        pytest.skip("the Swift sources are not in this tree")
    main = (ear / "main.swift").read_text()
    sup = (ear / "LiteSupervisor.swift").read_text()
    assert "let lite = LiteSupervisor()" in main
    launch = main.split("func applicationDidFinishLaunching")[1].split("func applicationShouldHandleReopen")[0]
    assert "lite.start()" in launch and launch.index("lite.start()") < launch.index('launch(reason: "launch")')
    assert "lite.stop()" in main.split("func quitAll(")[1].split("func askRestart")[0]
    assert "lite.stop()" in main.split("func applicationWillTerminate")[1].split("// --- Mint Ear")[0]
    assert "static let backoff: [Double] = [1, 5, 10, 10]" in sup
    assert 'Bundled.root + "/.venv/bin/python"' in sup and "mint.app.lite" in sup
    assert "currentDirectoryURL = URL(fileURLWithPath: Bundled.root)" in sup
    assert 'environment["PYTHONUNBUFFERED"] = "1"' in sup and 'environment["MINT_LITE"] = "1"' in sup
    assert "terminationHandler" in sup and "scheduleRestart()" in sup and "guard !stopping" in sup
    assert "process.terminate()" in sup
    assert "healthy" in sup, "a Lite that ran a while starts the backoff over"
    assert "Log.write(" in sup
    # Mint's own launch and unload flow is as before
    assert ': ["-m", "mint"] + Bundled.arguments' in main and "unloadedCode" in main


def test_lite_exits_with_a_code_the_ear_understands():
    assert lite.EXIT_ALREADY_RUNNING == 78
    assert lite.JOBS == ("dictation", "clipboard", "clipboard_key", "files", "meetings", "menubar", "windows")


# --- audit round 2 -----------------------------------------------------------------------------------------------------

def test_a_key_that_could_not_be_registered_is_given_up_in_the_ownership_file(monkeypatch, scratch):
    """Audit: lite.pid claimed the keys although Lite's registration had failed: Mint stayed off, the key was dead."""
    class Taken(Hot):
        def register(self, key, callback, on_release=None):
            return False
    monkeypatch.setattr(dictation, "register", lambda k, hot=None, guard=None: Hold())
    monkeypatch.setattr(prefs, "get", lambda key: {"dictate": "fn", "clipboard": "ctrl+option+v",
                                                   "files": "ctrl+option+f"} if key == "shortcuts" else None)
    timers = []
    monkeypatch.setattr(lite.threading, "Timer", lambda delay, fn: timers.append(fn) or types.SimpleNamespace(
        daemon=False, start=lambda: None, cancel=lambda: None))
    from PyObjCTools import AppHelper
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: fn())
    me = lite.Lite(hotkeys_on=False)
    me.claim()
    me.hot = Taken()
    me.register()
    owned = lambda: json.loads((scratch / "lite.pid").read_text())["owns"]     # noqa: E731
    assert "clipboard_key" in owned() and "files" in owned(), "claimed while the retries run: Mint steps aside to let go of it"
    while timers:
        timers.pop(0)()
    assert "clipboard_key" not in owned() and "files" not in owned(), "after the last retry: Mint holds them again"
    assert "dictation" in owned() and "clipboard" in owned() and "meetings" in owned()


def test_lite_re_arms_its_key_monitors_when_accessibility_is_granted_later(monkeypatch, scratch):
    """Audit: the Ear starts Lite before the welcome window grants Accessibility; monitors made before never got events."""
    trusted = [False]
    registered = []
    monkeypatch.setattr(dictation, "register", lambda k, hot=None, guard=None: registered.append(1) or Hold())
    monkeypatch.setattr(prefs, "get", lambda key: {"dictate": "fn"} if key == "shortcuts" else None)
    monkeypatch.setattr(lite.Lite, "quit", lambda self: None)
    me = lite.Lite(hotkeys_on=False, trusted=lambda: trusted[0])
    me.claim()
    me.hot = Hot()
    me.register()
    assert registered == [1] and me.untrusted is True
    me.heartbeat()
    assert registered == [1], "still not trusted: nothing to do"
    trusted[0] = True
    me.on_trust_change()                                                # the "com.apple.accessibility.api" notification
    assert registered == [1, 1] and me.untrusted is False
    me.heartbeat()
    me.on_trust_change()
    assert registered == [1, 1], "once: trusted keys are not re-armed again"
    trusted[0] = False
    me2 = lite.Lite(hotkeys_on=False, trusted=lambda: trusted[0])
    me2.hot = Hot()
    me2.register()
    trusted[0] = True
    me2.heartbeat()                                                     # the notification missed: the heartbeat finds it
    assert registered == [1, 1, 1, 1]


def test_lite_has_the_edit_menu_so_paste_works_in_its_windows():
    try:
        from mint.ui import editmenu
    except ImportError:
        from mint import editmenu
    import AppKit
    app = AppKit.NSApplication.sharedApplication()
    old = app.mainMenu()
    try:
        editmenu.install(app)
        edit = next(i.submenu() for i in app.mainMenu().itemArray() if i.submenu() is not None
                    and str(i.submenu().title()) == "Edit")
        keys = {str(i.title()): str(i.keyEquivalent()) for i in edit.itemArray() if not i.isSeparatorItem()}
        assert keys["Paste"] == "v" and keys["Copy"] == "c" and keys["Select All"] == "a" and keys["Undo"] == "z"
    finally:
        app.setMainMenu_(old)
    import inspect
    assert "editmenu.install" in inspect.getsource(lite.Lite.init)
    assert "editmenu.install" in inspect.getsource(ui.Presence) or "editmenu" in inspect.getsource(ui)


def test_a_failed_dictation_tells_the_user_why_in_the_pill(monkeypatch):
    """Audit: under Lite's pill a failure only cancelled it - "Didn't hear anything" was never shown."""
    calls = []
    monkeypatch.setattr(dictation, "_live_view", lambda call, *a: calls.append((call,) + a))
    dictation._state.clear()
    dictation._state.update(mode="writing")
    dictation._end("failed", error="Didn't hear anything", why="too quiet")
    assert calls == [("failed", "Didn't hear anything")]
    calls.clear()
    dictation._state.update(mode="recording")
    dictation.cancel()                                                  # Esc / the ✕: a plain cancel
    assert [c[0] for c in calls] == ["cancel"]
    # the view: the reason replaces the hint for ~3.5 s, then it folds
    view = dictation_live._View()
    view._build()
    view.visible, view.generation = True, 1
    timers = []
    monkeypatch.setattr(dictation_live.threading, "Timer", lambda delay, fn: timers.append(delay) or
                        types.SimpleNamespace(start=lambda: None))
    view._failed(1, "Didn't hear anything")
    assert view.hint.stringValue() == "Didn't hear anything" and view.mode == "failed"
    assert timers == [dictation_live.ERROR_SECONDS]
    assert dictation_live.ERROR_SECONDS >= 3.0


# --- audit round 3 ------------------------------------------------------------------------------------------------------------

def test_a_gemini_dictation_in_lite_never_loads_the_sdk(scratch):
    code = """
import io, json, os, sys, wave
os.environ["GEMINI_API_KEY"] = "test-key-not-real"
try:
    from mint.voice import dictation
except ImportError:
    from mint import dictation
import urllib.request
dictation.NO_SDK = True
seen = []

class Reply(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False

def fake(request, timeout=None):
    body = json.loads(request.data)
    seen.append((request.full_url, request.headers.get("X-goog-api-key"), body["contents"][0]["parts"]))
    text = "so, hello" if len(seen) == 1 else "So, hello."
    return Reply(json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}}]}).encode())
urllib.request.urlopen = fake
import numpy as np
t = np.arange(16000) / 16000
pcm = (np.sin(2 * np.pi * 220 * t) * 9000).astype(np.int16).tobytes()
out = dictation.transcribe(pcm, "Mail")
print(json.dumps({"out": out, "calls": len(seen), "urls": [s[0].split("/models/")[1] for s in seen],
                  "key": seen[0][1], "audio": "inline_data" in seen[0][2][0], "google": [m for m in sys.modules if m.startswith("google")]}))
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60,
                          env=dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT)] + sys.path)))
    assert done.returncode == 0, done.stderr[-800:]
    report = json.loads(done.stdout.strip().splitlines()[-1])
    assert report["out"] == "So, hello." and report["calls"] == 2
    assert report["urls"][0].endswith(":generateContent") and report["key"] == "test-key-not-real"
    assert report["audio"] is True
    assert report["google"] == [], "google.* stays unloaded: a Gemini dictation costs Lite no 70 MB"


def test_the_sdk_path_stays_in_the_full_mint(monkeypatch):
    assert dictation.NO_SDK is False
    try:
        from mint.core import llm
    except ImportError:
        from mint import llm
    calls = []
    monkeypatch.setattr(llm, "generate", lambda contents, models=None, **k: calls.append(models) or ("hello", "m"))
    monkeypatch.setattr(dictation, "prefs_get", lambda key: None)
    assert dictation._generate_text("x", ["m"]) == ("hello", "m") and calls == [["m"]]


def test_a_second_lite_refuses_before_importing_anything_heavy(scratch):
    holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        write_owner(scratch, pid=holder.pid)
        code = "import sys\ntry:\n    from mint.app import lite\nexcept ImportError:\n    from mint import lite\nrc = lite.main([])\nprint(rc, 'AppKit' in sys.modules, 'mint.app.dictation' in sys.modules)"
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60,
                              env=dict(os.environ, MINT_LITE_DIR=str(scratch), PYTHONPATH=os.pathsep.join([str(ROOT)] + sys.path)))
        assert done.stdout.split() == ["78", "False", "False"], (done.stdout, done.stderr[-400:])
    finally:
        holder.kill()
        holder.wait()


def test_the_heartbeat_is_a_main_run_loop_timer_so_a_wedged_lite_stops_beating(scratch, monkeypatch):
    monkeypatch.setattr(lite.Lite, "quit", lambda self: None)
    me = lite.Lite(hotkeys_on=False)
    me.claim()
    timer = me.start_heartbeat()
    try:
        assert float(timer.timeInterval()) == lite_client.HEARTBEAT
        assert float(timer.tolerance()) >= 5
        assert not hasattr(me, "_beat_loop"), "no thread beats for a main thread that is stuck"
    finally:
        timer.invalidate()


def test_the_ear_does_not_respawn_a_lite_that_exited_78_while_the_holder_lives_and_kills_a_wedged_one():
    here = Path(__file__).resolve()
    ear = next((root / sub for root in (here.parents[1], here.parents[3]) for sub in ("launcher/ear", "jarvis/launcher/ear")
                if (root / sub / "main.swift").exists()), None)
    if ear is None:
        pytest.skip("the Swift sources are not in this tree")
    sup = (ear / "LiteSupervisor.swift").read_text()
    assert "status == 78" in sup and "kill(pid, 0)" in sup, "exit 78: wait for the holder's pid to go, don't respawn"
    assert "/lite.pid" in sup and "attributesOfItem" in sup, "the beat is lite.pid's modification time"
    assert "SIGKILL" in sup and "didWakeNotification" in sup and "CGDisplayIsAsleep" in sup, \
        "a wedged Lite is killed - never right after a wake, never while the display sleeps"
    assert "timer.tolerance" in sup


def test_lite_registers_files_all_beside_files_and_neither_when_file_actions_are_off(monkeypatch, scratch):
    keys = {"dictate": "fn", "files": "ctrl+option+f", "files_all": "ctrl+option+shift+f"}
    flags = {"file_actions_on": True}
    monkeypatch.setattr(dictation, "register", lambda k, hot=None, guard=None: Hold())
    monkeypatch.setattr(prefs, "get", lambda key: keys if key == "shortcuts" else flags.get(key))
    monkeypatch.setattr(lite.threading, "Timer", lambda delay, fn: types.SimpleNamespace(
        daemon=False, start=lambda: None, cancel=lambda: None))
    me = lite.Lite(hotkeys_on=False)
    me.hot = Hot()
    me.register()
    assert me.hot.registered == ["ctrl+option+f", "ctrl+option+shift+f"] and me.files_key_ok
    assert me.hot.callbacks["ctrl+option+f"].__wrapped__ is file_ops.hotkey
    assert me.hot.callbacks["ctrl+option+shift+f"].__wrapped__ is file_ops.hotkey_all
    flags["file_actions_on"] = False
    me.register()
    assert me.hot.registered == [], "File Actions off: neither key"
    flags["file_actions_on"] = True
    # one of them taken: only that one is retried, and the claim is for the job as a whole
    class OneTaken(Hot):
        taken = {"ctrl+option+shift+f"}

        def register(self, key, callback, on_release=None):
            return False if key in self.taken else super().register(key, callback, on_release)
    me.hot = OneTaken()
    me.register()
    assert me.hot.registered == ["ctrl+option+f"] and not me.files_key_ok
    OneTaken.taken = set()
    me.retry_keys()
    assert me.hot.registered == ["ctrl+option+f", "ctrl+option+shift+f"] and me.files_key_ok


def test_the_second_file_key_is_file_ops_hotkey_all():
    assert not hasattr(lite, "files_all")


def test_mints_fallback_registers_both_file_keys_unless_lite_owns_them_or_file_actions_are_off(monkeypatch, scratch):
    me = presence(monkeypatch)
    flags = {"file_actions_on": True}
    shortcuts = {"toggle": "", "dictate": "fn", "files": "ctrl+option+f", "files_all": "ctrl+option+shift+f"}
    monkeypatch.setattr(ui.prefs, "get", lambda key: shortcuts if key == "shortcuts" else flags.get(key))
    me.register_shortcuts()
    assert {"ctrl+option+f", "ctrl+option+shift+f"} <= set(me._hotkeys.registered)
    flags["file_actions_on"] = False
    me._hotkeys.registered.clear()
    me.register_shortcuts()
    assert "ctrl+option+f" not in me._hotkeys.registered and "ctrl+option+shift+f" not in me._hotkeys.registered
    flags["file_actions_on"] = True
    write_owner(scratch)
    me._hotkeys.registered.clear()
    me.register_shortcuts()
    assert "ctrl+option+f" not in me._hotkeys.registered, "Lite owns File Actions"


# --- audit round 4 -----------------------------------------------------------------------------------------------------------

def test_turning_file_actions_back_on_re_arms_the_keys_in_lite_and_mint(monkeypatch):
    hops = []
    from PyObjCTools import AppHelper
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: hops.append(fn))
    me = lite.Lite(hotkeys_on=False)
    me._prefs_changed("file_actions_on", True)
    assert len(hops) == 1 and hops[0].__wrapped__ == me.register, "Lite registers again when the File actions switch changes"
    try:
        from mint.app import main as main_module
    except ImportError:
        from mint import main as main_module
    assert 'key == "shortcuts" or key in parts.SWITCHED.values()' in Path(main_module.__file__).read_text(), \
        "Mint's fallback registers again on the same change"


def test_gemini_failures_say_what_went_wrong(monkeypatch):
    try:
        from mint.core import gemini_rest
    except ImportError:
        from mint import gemini_rest
    reason = dictation.gemini_reason
    assert reason(gemini_rest.GeminiError("no_key", "x")) == "Add your Gemini key in Settings"
    assert reason(KeyError("GEMINI_API_KEY")) == "Add your Gemini key in Settings"
    assert reason(gemini_rest.GeminiError("busy", "429")) == "Gemini is busy - try again in a minute"
    assert reason(RuntimeError("429 RESOURCE_EXHAUSTED quota")) == "Gemini is busy - try again in a minute"
    assert reason(gemini_rest.GeminiError("refused", "403")) == "Your Gemini key was refused"
    assert reason(RuntimeError("403 PERMISSION_DENIED")) == "Your Gemini key was refused"
    assert reason(gemini_rest.GeminiError("network", "timed out")) == "Couldn't reach Gemini"
    assert reason(OSError("boom")) == "Couldn't reach Gemini"


def test_gemini_rest_raises_typed_errors(monkeypatch):
    try:
        from mint.core import gemini_keys, gemini_rest
    except ImportError:
        from mint import gemini_keys, gemini_rest
    import urllib.error
    for var in gemini_keys.ENVS:
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(gemini_rest.GeminiError) as none:
        gemini_rest.generate(["x"], ["m"])
    assert none.value.kind == "no_key"
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    for code, kind in ((429, "busy"), (403, "refused"), (401, "refused")):
        def boom(request, timeout=None, code=code):
            raise urllib.error.HTTPError("u", code, "x", {}, None)
        monkeypatch.setattr(gemini_rest.urllib.request, "urlopen", boom)
        monkeypatch.setattr(gemini_keys, "_bench", {})
        with pytest.raises(gemini_rest.GeminiError) as caught:
            gemini_rest.generate(["x"], ["m"])
        assert caught.value.kind == kind, code
    monkeypatch.setattr(gemini_rest.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("down")))
    with pytest.raises(gemini_rest.GeminiError) as caught:
        gemini_rest.generate(["x"], ["m"])
    assert caught.value.kind == "network"


def test_the_full_mint_stays_loaded_by_default_so_the_notch_answers_a_hover_at_once():
    """Dec 2026: Never is the default (an asleep, loaded Mint costs almost nothing); 5-60 minutes stay choices."""
    assert prefs.DEFAULTS["unload_after_minutes"] == 0


# --- memory that Lite must give back (7 Dec 2026: 167 MB after an hour, 108 fresh) -----------------------------------------

PICTURES = """
import os, sys, threading
os.environ["HOME"] = sys.argv[1]
from pathlib import Path
import AppKit
from mint.tools import clipboard as clip
from mint.core import pools
import ctypes
buf = (ctypes.c_uint64 * 40)()
def footprint():
    ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage(os.getpid(), 2, buf)
    return buf[9] / 1048576
clip.STORE = Path(sys.argv[1]) / "clip"
board = AppKit.NSPasteboard.pasteboardWithUniqueName()          # (a private board: the user's clipboard is never touched)
image = AppKit.NSImage.alloc().initWithSize_((1200, 800))
image.lockFocus(); AppKit.NSColor.redColor().set(); AppKit.NSRectFill(((0, 0), (600, 400))); image.unlockFocus()
tiff = image.TIFFRepresentation()
sizes = []
def run():
    for i in range(10):
        board.clearContents(); board.setData_forType_(tiff, "public.tiff")
        with pools.pool():                                 # (what the watcher does on every look)
            entry = clip._snapshot(board)
        assert entry["kind"] == "image" and entry["label"].startswith("image "), entry
        sizes.append(footprint())
t = threading.Thread(target=run); t.start(); t.join()
print(max(sizes[5:]) - max(sizes[:5]))                       # peaks: one reading in five or so dips by 44 MB
"""


def test_copying_pictures_does_not_pile_up_memory(scratch):
    """A picture copied to the clipboard was read through an NSImage + TIFFRepresentation: ~50 MB of decoded pixels stayed
    behind per retina picture, pool or none (a scratch process grew 450 MB over 9 copies). Read straight from the TIFF it
    levels off after the first copies."""
    done = subprocess.run([sys.executable, "-c", PICTURES, str(scratch)], cwd=ROOT, capture_output=True, text=True, timeout=90,
                          env={**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT)] + sys.path)})
    assert done.returncode == 0, done.stderr[-800:]
    assert float(done.stdout.strip().splitlines()[-1]) < 40, done.stdout


def test_the_clipboard_watcher_looks_inside_an_autorelease_pool(watcher, monkeypatch, scratch):
    """Every look is made on a thread of its own, which has no pool: what AppKit autoreleased (30,000 looks = 11 MB, far more
    with a picture) was never freed. Each look runs inside `pools.pool()`."""
    entered = []

    class Counting:
        def __enter__(self):
            entered.append(1)

        def __exit__(self, *exc):
            return False
    monkeypatch.setattr(clip_tools.pools, "pool", lambda: Counting())
    monkeypatch.setattr(clip_tools, "LITE", True)
    monkeypatch.setattr(lite_client, "_in_lite", [True])
    clip_tools.start_watching()
    assert wait_for(lambda: len(entered) >= 3)
    watcher.put("one more")
    assert wait_for(lambda: [h["text"] for h in clip_tools.HISTORY][:1] == ["one more"])


def test_every_new_thread_runs_in_a_pool_once_lite_has_started(monkeypatch):
    from mint.core import pools
    entered = []

    class Counting:
        def __enter__(self):
            entered.append(1)

        def __exit__(self, *exc):
            return False
    monkeypatch.setattr(pools, "pool", lambda: Counting())
    pools.install_thread_pools()
    pools.install_thread_pools()                           # (twice, or after another test's Lite: still one wrapper)
    ran = []
    t = threading.Thread(target=lambda: ran.append(1))
    t.start()
    t.join()
    assert ran == [1] and entered == [1]


def test_png_size_comes_from_the_header():
    assert clip_tools._png_size(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + (640).to_bytes(4, "big") + (480).to_bytes(4, "big")) == "640x480"
    assert clip_tools._png_size(b"not a png") == "?"


def test_the_pill_and_the_clipboard_card_are_given_back_when_hidden(monkeypatch):
    """Both windows were built once and kept for ever (~10 MB and ~30 MB of Lite's footprint): hidden for a while, they go."""
    class Win:
        def __init__(self, visible=False):
            self.visible, self.closed = visible, 0

        def isVisible(self):
            return self.visible

        def orderOut_(self, _):
            self.visible = False

        def close(self):
            self.closed += 1
    card = clipboard_window.ClipboardWindow()
    card.panel, card.preview = Win(), Win()
    panel = card.panel
    card._hidden_gen = 4
    assert card.release(3) is False and card.panel is panel, "a show() since: the old timer does nothing"
    card.panel.visible = True
    assert card.release(4) is False, "on screen: kept"
    card.panel.visible = False
    assert card.release(4) is True and card.panel is None and card.preview is None and panel.closed == 1
    assert card.release(4) is False, "already released"

    from mint.voice import dictation_live
    view = dictation_live._View()
    view.panel, view.xpanel, view.generation = Win(), Win(), 7
    view.rows, view.bars = [1], [2]
    view.visible = True
    view._release(7)
    assert view.panel is not None, "visible: kept"
    view.visible = False
    view._release(6)
    assert view.panel is not None, "a newer dictation: kept"
    view._release(7)
    assert view.panel is None and view.xpanel is None and view.rows == [] and view.bars == []


def test_importing_copilot_pulls_no_models_or_speech_engine():
    """Mint Lite (and the worker, before a question is heard) must not load the model stack just by importing Copilot."""
    code = ("import sys\nimport mint.tools.copilot, mint.tools.copilot_scratch\n"
            "try:\n    import mint.ui.copilot_card\nexcept ImportError:\n    pass\n"
            "bad = [m for m in ('google.genai', 'mint.voice.local_speech', 'mint.core.llm', 'urllib.request', 'ssl') "
            "if m in sys.modules]\nprint(','.join(bad))")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT)] + sys.path))
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60, env=env)
    assert done.returncode == 0, done.stderr[-600:]
    assert done.stdout.strip() == "", done.stdout


def test_lite_starts_over_once_in_the_memory_saving_mode(monkeypatch):
    from mint.app import lite
    seen = []
    monkeypatch.setattr(lite.os, "execve", lambda *a: seen.append(a))
    monkeypatch.setattr(lite.sys, "orig_argv", ["/x/python3", "-m", "mint.app.lite", "--flag"])
    monkeypatch.delenv(lite.SPARE, raising=False)
    monkeypatch.delenv(lite.AGAIN, raising=False)
    monkeypatch.setenv("MINT_LITE", "1")
    lite.spare_memory()
    [(program, argv, env)] = seen
    assert program == sys.executable and argv == ["/x/python3", "-m", "mint.app.lite", "--flag"]
    assert env[lite.SPARE] == "1" and env["MINT_LITE"] == "1"
    for lost in ((), (lite.SPARE,)):                      # even if macOS took its own variable away: never twice
        for name in (lite.SPARE, lite.AGAIN):
            if name not in lost:
                monkeypatch.setenv(name, env[name])
        lite.spare_memory()
        assert len(seen) == 1
        assert lite.SPARE not in os.environ and lite.AGAIN not in os.environ      # its helpers start as ever


def test_lite_goes_on_when_it_cannot_start_over(monkeypatch):
    from mint.app import lite
    monkeypatch.delenv(lite.SPARE, raising=False)
    monkeypatch.delenv(lite.AGAIN, raising=False)
    monkeypatch.setattr(lite.os, "execve", lambda *a: (_ for _ in ()).throw(OSError("no")))
    lite.spare_memory()


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS")
def test_lite_really_starts_over_with_the_same_pid_and_command():
    code = ("import os, sys\nfrom mint.app import lite\n"
            "print(os.getpid(), sys.argv[1:], 'AGAIN' if os.environ.get(lite.AGAIN) else 'first', flush=True)\n"
            "lite.spare_memory()\nprint('goes on', lite.SPARE in os.environ, flush=True)")
    env = {k: v for k, v in os.environ.items() if k not in ("MallocSpaceEfficient", "MINT_LITE_AGAIN")}
    run = subprocess.Popen([sys.executable, "-c", code, "a b"], stdout=subprocess.PIPE, text=True, cwd=ROOT, env=env)
    out = run.communicate(timeout=60)[0].splitlines()
    assert out == [f"{run.pid} ['a b'] first", f"{run.pid} ['a b'] AGAIN", "goes on False"]


def test_running_lite_starts_over_before_anything_else(monkeypatch):
    import runpy

    def again(*a):
        raise SystemExit("starts over")
    monkeypatch.setattr(os, "execve", again)
    monkeypatch.delenv(lite.SPARE, raising=False)
    monkeypatch.delenv(lite.AGAIN, raising=False)
    monkeypatch.setattr(sys, "argv", ["lite"])

    def too_late(*a, **k):                                             # main()'s first step: a real Lite never starts here
        raise AssertionError("main() came first")
    monkeypatch.setattr(lite_client, "read_owner", too_late)
    with pytest.raises(SystemExit, match="starts over"):
        runpy.run_path(lite.__file__, run_name="__main__")
