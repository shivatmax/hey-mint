# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Old files Mint itself made and nothing uses any more, removed once a day in the background.

The bytecode cache: the packaged app's Python writes its .pyc files under ~/Library/Caches/Hey Mint/pycache, in a tree
that mirrors the sources' paths (packaging/build_app.sh). A module removed by an update, another Python version, or a
copy run from a temporary folder left its file there for good. Python rewrites a missing one when it needs it, so
removing one can never break anything. The profiles of profiler.py are removed after PROFILE_DAYS.
"""

from __future__ import annotations

import logging
import os
import re
import sys
import time
from pathlib import Path

from mint.core import config

log = logging.getLogger("mint.core.housekeeping")

PROFILE_DAYS = 14
EVERY = 86400.0
_PYC = re.compile(r"(.+)\.(cpython-\d+t?)(\.opt-\d)?\.pyc")
_PROFILE = re.compile(r"profile-\d{8}-\d{6}\.txt")


def bytecode_folder() -> Path:
    return Path.home() / "Library" / "Caches" / "Hey Mint" / "pycache"


def sweep_bytecode(prefix: Path) -> int:
    """Remove the .pyc files whose source is gone or that another Python wrote, and the folders they leave empty.
    Links are not followed; anything that is not a .pyc stays."""
    removed = 0
    for folder, _, files in os.walk(prefix, topdown=False):
        source = Path("/") / os.path.relpath(folder, prefix)
        for name in files:
            found = _PYC.fullmatch(name)
            if not found:
                continue
            if found[2] == sys.implementation.cache_tag and os.path.exists(source / f"{found[1]}.py"):
                continue
            try:
                os.unlink(os.path.join(folder, name))
                removed += 1
            except OSError:
                pass
        if folder != str(prefix):
            try:
                os.rmdir(folder)              # only succeeds on an empty one
            except OSError:
                pass
    return removed


def sweep_profiles(folder: Path, days: float = PROFILE_DAYS) -> int:
    removed, cutoff = 0, time.time() - days * 86400
    for path in Path(folder).glob("profile-*.txt"):
        try:
            if _PROFILE.fullmatch(path.name) and path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except OSError:
            pass
    return removed


def run() -> None:
    profiles = sweep_profiles(config.PROJECT_ROOT)
    compiled, mine = 0, bytecode_folder()
    if sys.pycache_prefix and Path(sys.pycache_prefix) == mine:
        stamp = mine / ".swept"
        if not stamp.exists() or time.time() - stamp.stat().st_mtime > EVERY:
            compiled = sweep_bytecode(mine)
            stamp.parent.mkdir(parents=True, exist_ok=True)
            stamp.touch()
    if profiles or compiled:
        log.info("removed %d old profiles and %d unused compiled files", profiles, compiled)
