# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Requests for the running Mint from another process of its own: `mint --say "…"`, "Ask Mint" in the notch's search.

The words go in a small file in a folder only this user can open; a distributed notification then says "look", with no words
in it. (The notification used to carry the words themselves: any program on the Mac, one in the App Store's sandbox too, could
post it and so type to Mint, and answer the guard's question.) A folder and not a socket: with Mint unloaded nobody listens yet;
the Ear sees that something waits and starts Mint, which reads it when it is up (launcher/ear/SayBox.swift looks in the same place).

Any program that runs as the user without a sandbox can still run `mint --say`, so what comes this way never answers the guard
(session.inject_text, `scripted`).

    put(text) -> bool     leave a request and say so (any process)
    take() -> list[str]   the requests waiting, oldest first; each is handed out once (the running Mint)
"""

from __future__ import annotations

import logging
import os
import secrets
import stat
import time
from pathlib import Path

log = logging.getLogger("mint.core.say_box")

NOTE = "local.mint.say"                    # "look in the folder"; the Ear listens for it too
# What the note says: nothing. (A launcher from before this passes on whatever is in it, once Mint is up, and ignores an empty one.)
NOTHING = "(System: nothing)"
MAX_AGE = 180.0                            # s: a request nobody read by then is not done later, out of the blue
MAX_BYTES = 64 * 1024
MAX_WAITING = 20
PICKED_UP = 15.0                           # s for a Mint to take it (the Ear may have to start one)
_USER_TEMP = 65537                         # _CS_DARWIN_USER_TEMP_DIR (sys/unistd.h): a sandboxed app has another one


def folder() -> Path:
    """The same for every Mint of this user, whatever $TMPDIR says: a checkout's `--say` reaches the installed app."""
    test = os.environ.get("MINT_LITE_DIR")
    if test and os.path.isabs(test):
        return Path(test) / "say"
    return Path(os.confstr(_USER_TEMP) or "/tmp") / f"hey-mint-say-{os.getuid()}"


def private(path: Path, make: bool = False) -> bool:
    """`path` is a folder of this user that nobody else can open, not a link to somewhere else."""
    try:
        if make:
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = os.lstat(path)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            return False
        if info.st_mode & 0o077:
            os.chmod(path, 0o700)
        return True
    except OSError:
        return False


def leave(box: Path, text: str) -> bool:
    """One request as a file in `box`: written under another name first, so it is never read half."""
    data = text.encode("utf-8", "replace")
    if not text.strip() or len(data) > MAX_BYTES or not private(box, make=True):
        return False
    name = f"{time.time_ns() // 1_000_000:013d}-{secrets.token_hex(4)}"
    part = box / f".{name}"
    try:
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.rename(part, box / f"{name}.txt")
    except OSError:
        log.warning("couldn't leave a request for Mint", exc_info=True)
        return False
    return True


def collect(box: Path, max_age: float = MAX_AGE) -> list[str]:
    """What waits in `box`, oldest first, and it is gone from there. One left too long ago is thrown away."""
    if not private(box):
        return []
    found = []
    for path in sorted(box.glob("*.txt"))[-MAX_WAITING:]:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as f:
                info = os.fstat(f.fileno())
                data = f.read(MAX_BYTES + 1) if stat.S_ISREG(info.st_mode) else b""
            path.unlink()                                          # (only one Mint gets it: a second one's unlink fails)
        except OSError:
            continue
        if info.st_uid == os.getuid() and 0 < len(data) <= MAX_BYTES and -5 <= time.time() - info.st_mtime <= max_age:
            found.append(data.decode("utf-8", "replace"))
    for path in box.glob("*.txt") if len(found) >= MAX_WAITING else ():        # more than anybody typed
        path.unlink(missing_ok=True)
    return found


def notify(name: str = NOTE, said: str | None = NOTHING) -> None:
    from Foundation import NSDistributedNotificationCenter

    NSDistributedNotificationCenter.defaultCenter().postNotificationName_object_userInfo_deliverImmediately_(name, said, None, True)


def put(text: str) -> bool:
    if not leave(folder(), text):
        return False
    notify()
    return True


def taken(wait: float | None = None) -> bool:
    """Nothing waits any more: a running Mint took it. (One from before this folder existed never looks here.)"""
    until = time.monotonic() + (PICKED_UP if wait is None else wait)
    while any(folder().glob("*.txt")):
        if time.monotonic() >= until:
            return False
        time.sleep(0.05)
    return True


def take() -> list[str]:
    return collect(folder())
