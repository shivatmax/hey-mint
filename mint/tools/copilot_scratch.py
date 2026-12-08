# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Cleaning up after a Copilot worker that died: its scratch recorder must not go on capturing the call.

Kept apart from copilot.py (which is big) so Mint Lite can sweep at start without importing it.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

SCRATCH_PREFIX = "mint-copilot-"
SCRATCH_STALE = 6 * 3600.0


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _command_of(pid: int) -> str:
    try:
        return subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True,
                              timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _is_recorder(pid: int, folder: Path) -> bool:
    """Is this pid the recorder OF THIS scratch folder (its command line names the folder)? Any other process - a reused
    pid, the user's own meeting recorder - is never touched."""
    return str(folder) in _command_of(pid)


def _is_copilot_worker(pid: int) -> bool:
    return re.search(r"mint\.tools\.copilot(?:\s|$)", _command_of(pid)) is not None


def _newest(folder: Path) -> float:
    """The newest modification time in the folder (the recording's files grow; the folder's own time does not)."""
    newest = 0.0
    with contextlib.suppress(OSError):
        newest = folder.stat().st_mtime
        for f in folder.iterdir():
            with contextlib.suppress(OSError):
                newest = max(newest, f.stat().st_mtime)
    return newest


def _read_pid(path: Path) -> int:
    try:
        return int(path.read_text().strip() or 0)
    except (OSError, ValueError):
        return 0


def sweep_scratch(now: float | None = None) -> int:
    """Stop and delete the scratch recordings of Copilot workers that are gone (killed, crashed) - their recorder would
    otherwise go on capturing the call for hours. A folder whose worker is alive AND is a Copilot worker is never
    touched, whatever its age. The recorder is stopped only when its command line names that folder. -> how many folders
    were removed."""
    now = time.time() if now is None else now
    n = 0
    base = Path(tempfile.gettempdir())
    try:
        entries = list(base.iterdir())
    except OSError:
        return 0
    for d in entries:
        try:
            if not (d.name.startswith(SCRATCH_PREFIX) and d.is_dir()):
                continue
            worker = _read_pid(d / "worker.pid")
            if worker and _alive(worker) and _is_copilot_worker(worker):
                continue
            if not worker and now - _newest(d) < 60:
                continue                                   # being created right now
            recorder = _read_pid(d / "recorder.pid")
            if recorder and _alive(recorder) and _is_recorder(recorder, d):
                with contextlib.suppress(OSError):
                    os.kill(recorder, signal.SIGTERM)
            shutil.rmtree(d, ignore_errors=True)
            n += 1
        except OSError:
            continue
    return n


if __name__ == "__main__":
    print(f"copilot scratch folders removed: {sweep_scratch()}")
