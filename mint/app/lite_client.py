# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint Lite, seen from outside (the full Mint, tests, tools): where its files are, who owns the dictation key, and a
small client for its socket. Imports nothing heavy (no AppKit, no Gemini) - lite.py is the process itself.

Files, in the folder the Ear keeps everything in (`MINT_LITE_DIR` overrides; tests use it):
    lite.pid         {"pid", "ppid", "started"}; its modification time is the heartbeat (touched every 30 s)
    lite.sock        AF_UNIX, owner only; one JSON line in, one JSON line out, then closed
    lite.dictating   exists while Lite records a dictation: {"pid"}; the full Mint must not treat that speech as a request
    lite.clipboard   the full Mint writes the time until which it is using the clipboard (BoardLock): Lite's watcher
                     leaves what changed meanwhile alone
lite.pid also says what Lite owns: "owns": ["dictation", "clipboard"] - the full Mint does that job only for what is not.
"""

from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import time
from pathlib import Path

HEARTBEAT = 30.0                # seconds between the owner's heartbeats
STALE = 3 * HEARTBEAT + 5       # a heartbeat older than this: the owner is gone (or frozen) even if the pid lives
DICTATING_MAX = 6 * 60 + 30     # dictation.MAX_SECONDS and a little more: a marker older than this is left over
SOCK_MAX = 100                  # sockaddr_un.sun_path is 104 bytes on macOS


def lite_dir() -> Path:
    override = os.environ.get("MINT_LITE_DIR")
    if override and os.path.isabs(override):          # (a relative one would mean "wherever the cwd happens to be": ignored)
        return Path(override)
    from mint.core import config
    return config.PROJECT_ROOT


def pid_path() -> Path:
    return lite_dir() / "lite.pid"


def dictating_path() -> Path:
    return lite_dir() / "lite.dictating"


def ready_path() -> Path:
    """The notes finished last (the notes worker writes it; Lite's pill and Mint's capsule read it)."""
    return lite_dir() / "meeting-ready.json"


def recording_here_path() -> Path:
    """The full Mint writes this while ITS recorder runs (a recording it started before Lite came back): Lite stays out."""
    return lite_dir() / "meeting.recording-here"


def mint_recording() -> bool:
    try:
        return alive(int(json.loads(recording_here_path().read_text()).get("pid", 0)))
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def mint_path() -> Path:
    """The full Mint writes {"pid", "pstart"} here while it runs, so Lite knows it is up without having been told its state."""
    return lite_dir() / "mint.pid"


def write_mint_pid(pid: int | None = None) -> None:
    pid = os.getpid() if pid is None else pid
    try:
        path = mint_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"pid": pid, "pstart": process_start(pid)}))
    except OSError:
        pass


def clear_mint_pid() -> None:
    try:
        mint_path().unlink()
    except OSError:
        pass


def mint_running() -> int:
    """The pid of the full Mint when it is up (its own pid file, a live process that is the one that wrote it), else 0."""
    try:
        row = json.loads(mint_path().read_text())
        pid = int(row.get("pid", 0))
    except (OSError, ValueError, TypeError, AttributeError):
        return 0
    return pid if pid > 1 and alive(pid) and same_process(row) else 0


USAGE_MAX_AGE = 600.0            # a plan-usage line older than this is not shown


def usage_path() -> Path:
    """The full Mint writes its one-line plan usage here (agent_checks.limits_line, from its cache, refreshed by its 2 s poll at most once a minute) so
    Lite's menu can show it without any network or any usage code of its own."""
    return lite_dir() / "usage-line"


def write_usage(line: str) -> None:
    """An empty line removes the file (never a 0-byte one). The path is always absolute under lite_dir()."""
    try:
        path = usage_path()
        if not line.strip():
            path.unlink(missing_ok=True)
            return
        try:
            if path.read_text() == line and time.time() - path.stat().st_mtime < USAGE_MAX_AGE / 3:
                return                       # unchanged and fresh: no write while idle (renewed before it goes stale)
        except OSError:
            pass
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(line)
    except OSError:
        pass


def read_usage() -> str:
    try:
        path = usage_path()
        if time.time() - path.stat().st_mtime > USAGE_MAX_AGE:
            return ""
        return path.read_text().strip()[:200]
    except OSError:
        return ""


def work_path() -> Path:
    """What Lite's menu shows of the full Mint: {"pid", "running", "asks", "recent": [rows]} (app/outcomes.py)."""
    return lite_dir() / "menu-work.json"


def write_work(state: dict) -> None:
    try:
        path = work_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(dict(state, pid=os.getpid()), f)
    except OSError:
        pass


def read_work() -> dict:
    """The last thing the full Mint wrote; a Mint that is gone runs nothing and asks nothing (its rows stay)."""
    try:
        state = json.loads(work_path().read_text())
        if not isinstance(state, dict):
            return {}
    except (OSError, ValueError):
        return {}
    live = alive(int(state.get("pid") or 0))
    return {"running": live and bool(state.get("running")), "asks": live and bool(state.get("asks")),
            "recent": [str(r)[:80] for r in state.get("recent") or []][:10]}


def busy_path() -> Path:
    return lite_dir() / "lite.clipboard"


def sock_path() -> str:
    path = str(lite_dir() / "lite.sock")
    if len(path.encode()) > SOCK_MAX:           # a very long project folder: the socket goes to the temp folder
        path = os.path.join(tempfile.gettempdir(), f"mint-lite-{os.getuid()}.sock")
    return path


def alive(pid: int) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def process_start(pid: int) -> float | None:
    """When process `pid` started (epoch seconds, libproc), or None when it can't be read."""
    import ctypes

    class BsdInfo(ctypes.Structure):
        _fields_ = [("flags", ctypes.c_uint32), ("status", ctypes.c_uint32), ("xstatus", ctypes.c_uint32),
                    ("pid", ctypes.c_uint32), ("ppid", ctypes.c_uint32), ("uid", ctypes.c_uint32),
                    ("gid", ctypes.c_uint32), ("ruid", ctypes.c_uint32), ("rgid", ctypes.c_uint32),
                    ("svuid", ctypes.c_uint32), ("svgid", ctypes.c_uint32), ("rfu", ctypes.c_uint32),
                    ("comm", ctypes.c_char * 16), ("name", ctypes.c_char * 32), ("nfiles", ctypes.c_uint32),
                    ("pgid", ctypes.c_uint32), ("pjobc", ctypes.c_uint32), ("tdev", ctypes.c_uint32),
                    ("tpgid", ctypes.c_uint32), ("nice", ctypes.c_int32), ("start_sec", ctypes.c_uint64),
                    ("start_usec", ctypes.c_uint64)]
    try:
        info = BsdInfo()
        got = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidinfo(int(pid), 3, 0, ctypes.byref(info), ctypes.sizeof(info))
        return float(info.start_sec) + info.start_usec / 1e6 if got == ctypes.sizeof(info) else None
    except Exception:
        return None


def same_process(row: dict) -> bool:
    """The pid in lite.pid is still the Lite that wrote it (not a pid macOS handed to something else since)."""
    wanted = row.get("pstart")
    if not isinstance(wanted, (int, float)):
        return True                              # an older file: the pid alone
    now = process_start(row.get("pid"))
    return now is None or abs(now - wanted) < 1.5


def read_owner(path: Path | None = None) -> dict | None:
    """lite.pid's content when its process lives and is that Lite. The heartbeat's age does not matter for a live one: a
    Mac asleep for minutes does not beat, and Lite is still there when it wakes (only a dead or reused pid is "gone")."""
    path = path or pid_path()
    try:
        row = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(row, dict) or not alive(row.get("pid")) or not same_process(row):
        return None
    return row


def owns(job: str) -> bool:
    """A live Mint Lite does this job ("dictation", "clipboard")."""
    row = read_owner()
    return row is not None and job in (row.get("owns") or ("dictation",))


def owned_jobs() -> frozenset:
    """What a live Mint Lite does now: a subset of {"dictation", "clipboard"} (empty without one)."""
    row = read_owner()
    return frozenset(row.get("owns") or ("dictation",)) if row is not None else frozenset()


def owns_dictation() -> bool:
    """A live Mint Lite holds the dictation key."""
    return owns("dictation")


def pid_stamp():
    """Changes when lite.pid is replaced or removed (a Lite started or stopped); one stat."""
    try:
        return os.stat(pid_path()).st_ino
    except OSError:
        return None


def dictating() -> bool:
    """Lite is recording a dictation right now. Called for every microphone frame of the full Mint: one failed stat
    when nobody dictates."""
    try:
        path = dictating_path()
        if time.time() - path.stat().st_mtime > DICTATING_MAX:
            return False
        return alive(int(json.loads(path.read_text()).get("pid", 0)))
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def request(command: str, timeout: float = 2.0, path: str | None = None, **args) -> dict:
    """Ask Lite one thing. -> its answer ({"ok": bool, ...}); {"ok": False, "error": ...} when it can't be reached."""
    line = (json.dumps({"cmd": command, **args}) + "\n").encode()
    deadline = time.monotonic() + timeout
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(timeout)
            conn.connect(path or sock_path())
            conn.sendall(line)
            data = b""
            while not data.endswith(b"\n"):
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError("no answer")
                conn.settimeout(left)
                piece = conn.recv(65536)
                if not piece:
                    break
                data += piece
        answer = json.loads(data.decode() or "null")
        return answer if isinstance(answer, dict) else {"ok": False, "error": "bad answer"}
    except (OSError, ValueError) as error:
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}


def ping(timeout: float = 1.0, path: str | None = None) -> bool:
    return bool(request("ping", timeout, path).get("ok"))


def status(timeout: float = 1.0, path: str | None = None) -> dict:
    return request("status", timeout, path)


# --- the clipboard, shared between Lite (its watcher) and the full Mint (its tools) ------------------------------------

GRACE = 1.5                     # seconds after the full Mint lets go of the clipboard that Lite still counts as Mint's
_in_lite = [False]              # lite.py sets it: Lite's own holds of the lock are not marked


def clipboard_activity() -> tuple[bool, float]:
    """-> (the full Mint is using the clipboard now, when it last touched that mark). Lite's watcher asks every look."""
    path = busy_path()
    try:
        until = float(path.read_text() or 0)
        touched = path.stat().st_mtime
    except (OSError, ValueError):
        return False, 0.0
    return time.time() < until, touched


def _mark_clipboard(on: bool) -> None:
    if _in_lite[0] or not owns("clipboard"):
        return
    try:
        busy_path().write_text(repr(time.time() + (30.0 if on else GRACE)))
    except OSError:
        pass


class BoardLock:
    """skills.BOARD_LOCK: one lock for everyone who touches the pasteboard in this process (NSPasteboard is not
    thread-safe). Besides, the outermost hold in the full Mint is written to lite.clipboard while Lite owns the
    clipboard, so Lite's watcher does not record what Mint puts there for a moment (a paste, a restore) as a copy."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._depth = 0

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        if not self._lock.acquire(blocking, timeout):
            return False
        self._depth += 1
        if self._depth == 1:
            _mark_clipboard(True)
        return True

    def release(self) -> None:
        self._depth -= 1
        if self._depth == 0:
            _mark_clipboard(False)
        self._lock.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc) -> None:
        self.release()
