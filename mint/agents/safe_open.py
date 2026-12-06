# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Opening files in a folder that a coding job controls, without ever being led out of it.

A job (Claude Code or Codex running in a project folder) can plant symlinks, hard links, FIFOs and huge files there.
Whatever Mint itself then opens in that folder - a page to preview, an output to copy to where the user asked - must
not follow any of them. So: walk from a file descriptor of the folder, open every component with O_NOFOLLOW (and the
folders with O_DIRECTORY), and check the final file on its own descriptor (fstat), not by name:
a regular file, no other hard link, not too big. Anything else fails, closed: an OSError, never a guess.
(A legitimate symlink inside the project fails too - that is the price of being sure.)
"""

from __future__ import annotations

import errno
import os
import stat
from pathlib import Path

MAX_SIZE = 50 * 1024 * 1024          # a preview page or a delivered output larger than this is not served or copied

_DIR_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def _parts(relpath) -> list[str]:
    """The components of a relative path; never '..', never a NUL, never empty."""
    if isinstance(relpath, (list, tuple)):
        names = [str(p) for p in relpath]
    else:
        names = str(relpath).split("/")
    names = [n for n in names if n not in ("", ".")]
    if any(n == ".." or "\0" in n or "/" in n for n in names):
        raise OSError(errno.EACCES, "path leaves the folder")
    return names


def open_root(path) -> int:
    """A descriptor for a folder, opened ONCE: its real path walked component by component from / with O_NOFOLLOW
    (a link anywhere on the way fails). Keep it and pass it as `root` below: later requests never resolve the path
    again, so the folder being deleted and replaced by a symlink afterwards changes nothing."""
    fd = os.open("/", _DIR_FLAGS)
    try:
        for name in Path(os.path.realpath(os.fspath(path))).parts[1:]:
            nxt = os.open(name, _DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = nxt
        return fd
    except BaseException:
        os.close(fd)
        raise


def _walk(root, names: list[str], last_flags: int) -> int:
    """A descriptor for root/names..., every step opened without following a link, relative to its parent's own
    descriptor. `root` is a folder descriptor from open_root (preferred: never re-resolved) or a path (resolved now).
    Raises OSError on any problem (and closes what it opened)."""
    fd = os.dup(root) if isinstance(root, int) else os.open(os.fspath(Path(root).resolve()), _DIR_FLAGS)
    try:
        for i, name in enumerate(names):
            flags = last_flags if i == len(names) - 1 else _DIR_FLAGS
            nxt = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = nxt
        return fd
    except BaseException:
        os.close(fd)
        raise


def open_dir_under(root, relpath="") -> int:
    """A descriptor for the folder root/relpath (no link followed anywhere); OSError if it is not one."""
    return _walk(root, _parts(relpath), _DIR_FLAGS)


def open_under(root, relpath, max_size: int | None = None) -> int:
    """A read-only descriptor for the file root/relpath: every component opened with O_NOFOLLOW from the folder's own
    descriptor, and the file itself fstat'ed - a regular file with exactly one hard link and at most `max_size`
    bytes. OSError otherwise. The caller closes the descriptor."""
    cap = MAX_SIZE if max_size is None else max_size
    names = _parts(relpath)
    if not names:
        raise OSError(errno.EISDIR, "no file named")
    fd = _walk(root, names, _FILE_FLAGS)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OSError(errno.EINVAL, "not a regular file")
        if info.st_nlink != 1:
            raise OSError(errno.EPERM, "a hard link (the file may also live somewhere else)")
        if info.st_size > cap:
            raise OSError(errno.EFBIG, "too big")
        os.set_blocking(fd, True)
        return fd
    except BaseException:
        os.close(fd)
        raise


def read_under(root, relpath, max_size: int | None = None) -> bytes:
    """The bytes of root/relpath, read through open_under (so: only a real, lone, regular, not-too-big file)."""
    cap = MAX_SIZE if max_size is None else max_size
    fd = open_under(root, relpath, cap)
    with os.fdopen(fd, "rb") as handle:
        return handle.read(cap + 1)[:cap]


def is_safe_file(root, relpath, max_size: int | None = None) -> bool:
    try:
        os.close(open_under(root, relpath, max_size))
        return True
    except OSError:
        return False
