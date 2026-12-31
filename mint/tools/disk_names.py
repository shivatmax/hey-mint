# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Every name on the disk, as `find / -iname "*word*"` in Terminal would say, but faster: macOS goes through the disk's own list of
names (searchfs) and never opens a folder.

Spotlight is quicker, but it leaves things out: hidden folders, ~/Library, what programs keep in node_modules, folders the person took out
of it, and files from the last seconds. Nothing is left out here. It takes about 2 seconds for
a million files, and as much again for every 15,000 names found.

    for found in search(["part", "rc"], stop=lambda: False):         # a list every 0.1 s, often an empty one
        for path, kind, changed in found: ...                       # kind: "folder" or "file" (a link is one, too)

Any thread but the main one. No file is touched: what is found may lie in another app's folder, and looking at it could make macOS ask.
"""
from __future__ import annotations

import ctypes
import errno
import functools
import logging
import os
import struct
import unicodedata

log = logging.getLogger("mint.disk_names")

_START, _PARTIAL, _DIRS, _FILES = 0x1, 0x2, 0x4, 0x8             # sys/attr.h SRCHFS_…
_NAME, _FSID, _TYPE, _ID, _CHANGED = 0x1, 0x4, 0x8, 0x20, 0x400  # sys/attr.h ATTR_CMN_…
_LOCAL, _HIDDEN = 0x1000, 0x100000                              # sys/mount.h MNT_LOCAL, MNT_DONTBROWSE
_ITEM = struct.Struct("=I8sIIIqq")                              # size, volume, type, number, generation, changed (s, ns)
_FOLDER = 2                                                     # sys/vnode.h VDIR
_DATA = "/System/Volumes/Data"
_ROUND = 0.1                                                    # seconds: how soon it stops when it is told to
_BUFFER, _MOST = 1 << 18, 4000                                  # for one round
_KNOWN = 200_000                                                # so many names of a disk are remembered, in case it has to begin anew


class _Attrs(ctypes.Structure):
    _fields_ = [("count", ctypes.c_uint16), ("reserved", ctypes.c_uint16), ("common", ctypes.c_uint32), ("volume", ctypes.c_uint32),
                ("folder", ctypes.c_uint32), ("file", ctypes.c_uint32), ("fork", ctypes.c_uint32)]


class _Time(ctypes.Structure):
    _fields_ = [("seconds", ctypes.c_long), ("micros", ctypes.c_int32)]


class _Block(ctypes.Structure):
    _fields_ = [("wanted", ctypes.POINTER(_Attrs)), ("buffer", ctypes.c_void_p), ("size", ctypes.c_size_t), ("most", ctypes.c_ulong),
                ("limit", _Time), ("first", ctypes.c_void_p), ("first_size", ctypes.c_size_t), ("second", ctypes.c_void_p),
                ("second_size", ctypes.c_size_t), ("by", _Attrs)]


_libc = ctypes.CDLL(None, use_errno=True)
_libc.fsgetpath.restype = ctypes.c_ssize_t


def plain(text: str) -> str:
    """Without capitals and accents: "Café" and "cafe" are the same word."""
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))


def volumes() -> list[str]:
    """Where to look: the disk with the home folder, then the system's, then other disks at this Mac (not over the network)."""
    home = os.path.expanduser("~")
    data = _DATA if os.path.isdir(_DATA + "/Users") else "/"
    found = [data, "/"]
    try:
        for name in sorted(os.listdir("/Volumes")):
            place = os.path.join("/Volumes", name)
            flags = _flags(place)
            if os.path.ismount(place) and flags & _LOCAL and not flags & _HIDDEN:
                found.append(place)
    except OSError:
        log.debug("volumes", exc_info=True)
    first = next((v for v in found[2:] if home.startswith(v + "/")), None)
    return list(dict.fromkeys([first, *found] if first else found))


def _flags(place: str) -> int:
    room = ctypes.create_string_buffer(4096)                    # struct statfs: f_flags is behind bsize, iosize, 5 counts, fsid, owner, type
    return struct.unpack_from("=I", room, 64)[0] if _libc.statfs(os.fsencode(place), room) == 0 else 0


def search(words, stop=lambda: False, where=None):
    """Lists of (path, kind, changed) of all whose name has all these words in it, in any order, whatever their capitals.
    The disk is asked for the longest word as it is (it knows capitals and both ways to write an accent, in every script); the others are
    looked at here. As with `find`, "resume" is not "résumé"."""
    words = [w for w in words if w]
    asked = os.fsencode(max(words, key=len, default=""))
    if not asked or b"\0" in asked:
        return
    for place in volumes() if where is None else where:
        yield from _volume(place, asked, [plain(w) for w in words], stop)
        if stop():
            return


def _volume(place: str, asked: bytes, words, stop):
    text = asked + b"\0"
    first = ctypes.create_string_buffer(struct.pack("=IiI", 12 + len(text), 8, len(text)) + text)
    second = ctypes.create_string_buffer(struct.pack("=IiI", 12, 8, 0))
    again, much = 0, 1                                          # much: how much is done in one round
    buffer = ctypes.create_string_buffer(_BUFFER)
    wanted = _Attrs(count=5, common=_FSID | _TYPE | _ID | _CHANGED)
    block = _Block(ctypes.pointer(wanted), ctypes.addressof(buffer), _BUFFER, _MOST, _Time(0, int(_ROUND * 1e6)), ctypes.addressof(first), 12 + len(text),
                   ctypes.addressof(second), 12, _Attrs(count=5, common=_NAME))
    state = ctypes.create_string_buffer(1024)                   # struct searchstate is 556 bytes
    how, count, room = _START | _PARTIAL | _DIRS | _FILES, ctypes.c_ulong(), ctypes.create_string_buffer(4096)
    known: set[int] = set()
    while not stop():
        count.value = 0
        failed = _libc.searchfs(os.fsencode(place), ctypes.byref(block), ctypes.byref(count), 0, how, state)
        why = ctypes.get_errno() if failed else 0
        if why not in (0, errno.EAGAIN):
            if why == errno.EBUSY and again < 8 and len(known) < _KNOWN:
                # An older kind of disk (HFS+) was written to between two rounds and begins anew: with longer rounds, so that it gets through.
                how, much, again = how | _START, min(much * 4, 64), again + 1
                buffer = ctypes.create_string_buffer(_BUFFER * much)
                block.buffer, block.size, block.most = ctypes.addressof(buffer), len(buffer), _MOST * much
                block.limit = _Time(*divmod(int(_ROUND * 1e6) * much, 1_000_000))
                continue
            log.debug("searchfs %s: %s", place, errno.errorcode.get(why, why))
            return
        how &= ~_START
        out, at = [], 0
        for _ in range(count.value):
            size, volume, kind, number, generation, changed, _ns = _ITEM.unpack_from(buffer, at)
            at += size
            if (it := generation << 32 | number) in known:
                continue
            if len(known) < _KNOWN:
                known.add(it)
            path = _path(volume, number, generation, room)
            if path is None or not all(w in plain(os.path.basename(path)) for w in words):
                continue
            out.append((path, "folder" if kind == _FOLDER else "file", float(changed)))
        yield out
        if not failed:
            return


def _path(volume: bytes, number: int, generation: int, room) -> str | None:
    length = _libc.fsgetpath(room, len(room), volume, ctypes.c_uint64(generation << 32 | number))
    if length <= 0:
        return None                                             # (gone since)
    path = os.fsdecode(room.value)
    short = path.removeprefix(_DATA)
    return short if short != path and any(short == top or short.startswith(top + "/") for top in _joined()) else path


@functools.cache
def _joined() -> list[str]:
    """The folders of the Data volume that macOS shows at the top: /Users is /System/Volumes/Data/Users. The others have only the long path."""
    try:
        with open("/usr/share/firmlinks", encoding="utf-8") as f:
            return [line.split("\t")[0] for line in f if line.startswith("/")]
    except OSError:
        return ["/Users", "/Applications", "/Library", "/private", "/opt", "/usr/local", "/Volumes"]
