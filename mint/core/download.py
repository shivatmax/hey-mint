# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Big files fetched when the user asks for them (models that run on this Mac): resumed where they stopped, checked
against a pinned size and sha256 before they count as there, cancelled at any moment.

    fetch(url, to, size, sha256, job)      blocks; job is a dict the caller shows: done, state, and "cancel" to stop it

    Jobs(folder)                           downloads made of several files, each on its own thread, for Settings

A connection that goes quiet (the Mac changed its network) is dropped after STALL seconds and taken up again: left
alone it stood still for minutes while the line was fine (27 Dec 2026).
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import threading
import time
from pathlib import Path

log = logging.getLogger("mint.core.download")

STALL = 15.0             # s without a byte before the connection is made again
TRIES = 8                # connections in a row that brought nothing before giving up
BLOCK = 1 << 20
SPARE = 2 * 2**30        # bytes a download leaves free on the disk


class Cancelled(Exception):
    pass


_paths: dict[str, threading.Lock] = {}      # one download at a time writes a file: another job that needs it too waits
_paths_lock = threading.Lock()


def fetch(url: str, to: Path, size: int, sha256: str, job: dict, on_change=None, pause=time.sleep) -> None:
    """The file is at `to` and is the right one when this returns; anything else raises."""
    with _paths_lock:
        mine = _paths.setdefault(str(to), threading.Lock())
    while not mine.acquire(timeout=0.25):
        if job.get("cancel"):
            raise Cancelled()
    try:
        _fetch(url, to, size, sha256, job, on_change, pause)
    finally:
        mine.release()


def _fetch(url: str, to: Path, size: int, sha256: str, job: dict, on_change, pause) -> None:
    if to.is_file() and to.stat().st_size == size:
        return
    to.parent.mkdir(parents=True, exist_ok=True)
    part = to.with_name(to.name + ".part")
    start, empty, problem = int(job.get("before") or 0), 0, ""
    while (have := part.stat().st_size if part.exists() else 0) < size:
        if empty >= TRIES:
            raise OSError(problem or "the download stopped")
        try:
            _more(url, part, have, size, job, start, on_change)
        except Cancelled:
            raise
        except Exception as error:
            problem = str(error)[:200]
            log.info("%s: %s at %d of %d", to.name, problem, have, size)
            if getattr(error, "code", 0) in (401, 403, 404, 410):
                raise
        empty = 0 if part.exists() and part.stat().st_size > have else empty + 1
        if empty:
            for _ in range(min(2 * empty, 10) * 4):
                if job.get("cancel"):
                    raise Cancelled()
                pause(0.25)
    job["state"] = "verifying"
    _tell(on_change)
    digest = hashlib.sha256()
    with open(part, "rb") as handle:
        for block in iter(lambda: handle.read(BLOCK * 4), b""):
            if job.get("cancel"):
                raise Cancelled()
            digest.update(block)
    if part.stat().st_size != size or digest.hexdigest() != sha256:
        part.unlink(missing_ok=True)             # a damaged file never counts, and is not resumed
        raise OSError("the download was damaged (checksum) - try again")
    os.replace(part, to)
    job["state"] = "downloading"


def _more(url: str, part: Path, have: int, size: int, job: dict, start: int, on_change) -> None:
    import urllib.request  # (only a download loads it)

    headers = {"User-Agent": "HeyMint", **({"Range": f"bytes={have}-"} if have else {})}
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=STALL) as response:
        if have and response.status != 206:
            have = 0                             # the server ignored the Range: start over
        told = 0.0
        with open(part, "ab" if have else "wb") as out:
            while have < size:
                if job.get("cancel"):
                    raise Cancelled()
                block = response.read(min(BLOCK, size - have))
                if not block:
                    break
                out.write(block)
                have += len(block)
                job["done"] = start + have
                if time.monotonic() - told > 0.5:
                    told = time.monotonic()
                    _tell(on_change)


def _tell(on_change) -> None:
    if on_change is not None:
        try:
            on_change()
        except Exception:
            log.debug("a download's listener failed", exc_info=True)


class Jobs:
    """Downloads by name. A job is {"state": downloading | verifying | done | failed | cancelled, "done", "total",
    "error"}; its files are (url, path, size, sha256)."""

    def __init__(self) -> None:
        self._jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def get(self, name: str) -> dict:
        with self._lock:
            return dict(self._jobs.get(name) or {})

    def busy(self, name: str) -> bool:
        return self.get(name).get("state") in ("downloading", "verifying")

    def cancel(self, name: str) -> None:
        with self._lock:
            if job := self._jobs.get(name):
                job["cancel"] = True

    def settle(self, name: str, wait: float = 5.0) -> bool:
        """Cancel it and wait until it has let go of its files. -> it has."""
        self.cancel(name)
        until = time.monotonic() + wait
        while self.busy(name) and time.monotonic() < until:
            time.sleep(0.05)
        if self.busy(name):
            return False
        with self._lock:
            self._jobs.pop(name, None)
        return True

    def start(self, name: str, files: list[tuple], on_change=None, after=None) -> bool:
        """Fetch `files` in the background, then call after(). False when it is on its way already. on_change() is
        called on the download's thread."""
        with self._lock:
            if (self._jobs.get(name) or {}).get("state") in ("downloading", "verifying"):
                return False
            job = self._jobs[name] = {"state": "downloading", "done": 0, "total": sum(f[2] for f in files),
                                      "cancel": False}
        threading.Thread(target=self._run, args=(name, job, files, on_change, after), daemon=True,
                         name=f"download-{name}").start()
        return True

    def _run(self, name: str, job: dict, files: list[tuple], on_change, after) -> None:
        try:
            _room(files)
            before = 0
            for url, path, size, sha256 in files:
                job["before"] = before
                fetch(url, path, size, sha256, job, on_change)
                before += size
                job["done"] = before
            if after is not None:
                after()
            job["state"] = "done"
            log.info("%s: downloaded", name)
        except Cancelled:
            job["state"] = "cancelled"
        except Exception as error:
            log.info("%s: %s", name, error, exc_info=True)
            job.update(state="failed", error=str(error)[:200])
        _tell(on_change)


def partial(folder: Path) -> int:
    """Bytes that a stopped download left there."""
    return sum(part.stat().st_size for part in folder.glob("**/*.part")) if folder.is_dir() else 0


def _room(files: list[tuple]) -> None:
    def here(path: Path, size: int) -> int:                      # what a stopped download left counts
        part = path.with_name(path.name + ".part")
        return min(size, part.stat().st_size) if part.is_file() else 0
    missing = sum(size - here(path, size) for _url, path, size, _sha in files if not path.is_file())
    where = files[0][1].parent
    while not where.exists():
        where = where.parent
    if missing and shutil.disk_usage(where).free < missing + SPARE:
        raise OSError(f"it needs {(missing + SPARE) / 1e9:.0f} GB of free space on this Mac")
