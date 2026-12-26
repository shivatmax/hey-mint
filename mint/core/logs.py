# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Log files that child processes append to (the notes worker, the Chrome bridge): opened for appending, but a file past
`limit` bytes first moves to `<name>.1` (the one before it is dropped), so none of them grows for ever. Owner-only."""
from __future__ import annotations

import os
from pathlib import Path

LIMIT = 2 * 1024 * 1024


def open_capped(path, limit: int = LIMIT):
    """The log opened for appending (binary), rotated first when it is over `limit`."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.stat().st_size > limit:
            os.replace(path, path.with_name(path.name + ".1"))
    except OSError:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.fchmod(fd, 0o600)            # (one that an older version made for everybody to read)
    except OSError:
        pass
    return os.fdopen(fd, "ab")
