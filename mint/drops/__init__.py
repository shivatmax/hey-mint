# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What can be done with files dragged to the notch: one folder here for each. README.md in this folder is the guide.

A folder's __init__.py ends with `DROP = AirDrop()`. Nothing has to be registered. One that can't be loaded, or that fails, is left out
and logged: the others and the shelf still work.
"""

from __future__ import annotations

import importlib
import logging
import pkgutil
import re

from mint.core import prefs
from mint.drops.kit import Choice, Drop

log = logging.getLogger("mint.drops")

OFF = "notch_drops_off"
MOST = 12                           # tiles in the notch: three rows of four
_ID = re.compile(r"[a-z][a-z0-9_]{1,31}")
_found: dict[str, Drop | None] = {}


def ids() -> list[str]:
    return sorted(m.name for m in pkgutil.iter_modules(__path__) if m.ispkg and _ID.fullmatch(m.name))


def get(ident: str) -> Drop | None:
    if ident not in _found:
        drop = None
        try:
            drop = importlib.import_module(f"{__name__}.{ident}").DROP
            if not isinstance(drop, Drop) or drop.id != ident or not drop.title or not drop.about or type(drop.order) is not int:
                log.warning("the drop %s is left out: DROP needs the folder's name as its id, a title, a line about it and a whole "
                            "number as its order", ident)
                drop = None
        except Exception:
            log.warning("the drop %s can't be loaded", ident, exc_info=True)
        _found[ident] = drop
    return _found[ident]


def every() -> list[Drop]:
    return sorted(filter(None, map(get, ids())), key=lambda d: (d.order, d.id))


def is_on(ident: str) -> bool:
    off = prefs.get(OFF)
    return ident not in (off if isinstance(off, list) else [])


def turn(ident: str, on: bool) -> None:
    off = prefs.get(OFF)
    rest = [i for i in (off if isinstance(off, list) else []) if i != ident]
    prefs.set(OFF, rest if on else [*rest, ident])


def switches() -> list[tuple[str, str, str]]:
    """The check boxes in Settings: (id, title, about)."""
    out = []
    for drop in every():
        try:
            out += drop.switches()
        except Exception:
            log.warning("the drop %s: switches() failed", drop.id, exc_info=True)
    return out


def offers(paths: list[str]) -> list[tuple[Drop, Choice]]:
    """The tiles for these files, at most MOST. Too many: the drop with the most gives some up, but keeps its last one ("All actions")."""
    out: list[tuple[Drop, Choice]] = []
    for drop in every() if paths else ():
        if is_on(drop.id):
            try:
                out += [(drop, choice) for choice in drop.choices(list(paths)) if isinstance(choice, Choice)]
            except Exception:
                log.warning("the drop %s: choices() failed", drop.id, exc_info=True)
    while len(out) > MOST:
        ids = [drop.id for drop, _ in out]
        longest = max(dict.fromkeys(ids), key=ids.count)
        mine = [n for n, ident in enumerate(ids) if ident == longest]
        if len(mine) < 2:
            return out[:MOST]
        del out[mine[-2]]
    return out
