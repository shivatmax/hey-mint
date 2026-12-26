# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What was chosen for Mint Clipboard (Settings ▸ Mint apps ▸ Mint Clipboard): how long copies are kept, how many, what is never
kept, and how its window behaves. tools/clipboard.py and ui/clipboard_window.py ask here each time, so a change counts at once and in
both of Mint's processes. A value that isn't one of the choices (a hand edit) counts as the default - for how much is kept as the
most there is, so that a typing mistake deletes nothing. No AppKit."""

from __future__ import annotations

import time

from mint.core import parts, prefs

FOREVER = 0
DAYS = ((1, "1 day"), (7, "7 days"), (14, "14 days"), (30, "30 days"), (90, "3 months"), (365, "1 year"), (FOREVER, "Until I delete it"))
MOST = ((150, "150 clips"), (500, "500 clips"), (1000, "1,000 clips"), (3000, "3,000 clips"))
SPACE = ((250, "250 MB"), (500, "500 MB"), (1000, "1 GB"), (3000, "3 GB"), (10000, "10 GB"))         # MB of pictures
SECRETS = ((0, "Never"), (5, "5 minutes"), (15, "15 minutes"), (60, "1 hour"))
CLICK = (("pick", "Picks it"), ("paste", "Pastes it"), ("copy", "Copies it"))
PLACE = (("mint", "Beside Mint"), ("pointer", "At the pointer"), ("center", "In the middle"))
SIZE = (("normal", "Normal"), ("tall", "Tall"))
KINDS = {"text": "clipboard_text", "image": "clipboard_pictures", "files": "clipboard_files"}
SKIP_MOST = 100                                      # apps in "Never keep from"


def _one_of(key: str, choices: tuple):
    value = prefs.get(key)
    return value if not isinstance(value, bool) and any(value == v for v, _ in choices) else prefs.DEFAULTS[key]


def _limit(key: str, choices: tuple):
    value = prefs.get(key)
    if prefs.lost() or isinstance(value, bool) or all(value != v for v, _ in choices):
        return prefs.KEEP_ALL[key]
    return value


def days() -> int:
    """How long a copy is kept (FOREVER = until it is deleted)."""
    return _limit("clipboard_days", DAYS)


def days_words(value: int | None = None) -> str:
    value = days() if value is None else value
    return "until you delete them" if value == FOREVER else "for " + dict(DAYS)[value]


def oldest() -> float:
    """Copies from before this time go."""
    return time.time() - days() * 86400 if days() != FOREVER else float("-inf")


def most() -> int:
    return _limit("clipboard_most", MOST)


def space() -> int:
    """Bytes the kept pictures may use together."""
    return _limit("clipboard_space", SPACE) * 1_000_000


def secret_minutes() -> int:
    """How long a copied key or token stays in the list, in memory only (0: it never shows)."""
    return _one_of("clipboard_secret_minutes", SECRETS)


def keeps(kind: str) -> bool:
    return prefs.is_on(KINDS[kind]) if kind in KINDS else True


def skipped_apps() -> list:
    """Bundle identifiers: what is copied in these isn't kept."""
    chosen = prefs.get("clipboard_skip_apps")
    return [b for b in chosen if isinstance(b, str) and b][:SKIP_MOST] if isinstance(chosen, list) else []


def formatted() -> bool:
    """Bold, links and tables are kept with a text, and pasted with it."""
    return prefs.get("clipboard_formatting") is True


def click() -> str:
    return _one_of("clipboard_click", CLICK)


def place() -> str:
    return _one_of("clipboard_place", PLACE)


def size() -> str:
    return _one_of("clipboard_size", SIZE)


# --- pausing ------------------------------------------------------------------------------------------------------------------------

PAUSES = ((15, "15 minutes"), (60, "1 hour"), (480, "8 hours"))
LONGEST = 86400.0                                    # s: a pause that ends later than this isn't one (the Mac's clock was changed)


def paused() -> float:
    """Seconds until copies are kept again (0: they are now)."""
    until = prefs.get("clipboard_paused_until")
    if not isinstance(until, (int, float)) or isinstance(until, bool):
        return 0.0
    left = until - time.time()
    return left if 0 < left <= LONGEST else 0.0


def pause(minutes: float) -> None:
    """(0: go on.)"""
    prefs.set("clipboard_paused_until", time.time() + minutes * 60 if minutes else 0)


def keeping() -> bool:
    """Is what is copied now kept?"""
    return parts.on("clipboard") and not paused()
