# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Where drawn cards go on screen, and which stay open. Pure arithmetic, no AppKit (drawn_card.py does the windows).

    pick_screen(frames, pointer)          the screen the user is on: the one with the pointer (else the first)
    zoom_for(visible, width, heights)     how much bigger than the sketch to draw cards, to be read from a distance
    arrange(visible, sizes, top)          origins for the open cards: one in the middle; several side by side when
                                          they fit, else cascaded (each older one up and left, its title showing)
    Desk                                  the open cards, oldest first: at most MAX_OPEN (opening one more closes the
                                          oldest); a card the user dragged stays where they put it
    drag(origin, start, now, size, frames)   a card's origin while dragged, kept where it can be grabbed again
    is_drag(start, now)                   a press that moved more than DRAG_SLOP: a drag, not a click

Frames are Cocoa's: (x, y, width, height), y up; `visible` is a screen's visibleFrame (below the menu bar, beside the
Dock) and `top`, when given, is a lower ceiling (Mint's island under the notch).
"""

from __future__ import annotations

import math

EDGE = 14.0                # from the visible frame's edges (and under the menu bar, the notch)
GAP = 24.0                 # between cards side by side
CASCADE = (44.0, 44.0)     # each older card this much left and up of the next
MIN_ZOOM = 0.8             # a small screen: a little smaller than the sketch, never cut off
MAX_ZOOM = 1.45
SCREEN_SHARE_H = 0.8       # a card at most this much of the screen's height ...
SCREEN_SHARE_W = 0.6       # ... and of its width
MAX_OPEN = 3
GRIP = 48.0                # this much of a dragged card stays on a screen, to grab it back
DRAG_SLOP = 4.0


def pick_screen(frames: list, pointer) -> int:
    if not frames:
        return -1
    px, py = pointer
    for n, (x, y, w, h) in enumerate(frames):
        if x <= px < x + w and y <= py < y + h:
            return n
    return 0


def zoom_for(visible, width: float, heights: list) -> float:
    """One zoom for every card of a series (so they match): as big as reads well, never taller than SCREEN_SHARE_H of
    the screen nor wider than SCREEN_SHARE_W of it."""
    _, _, vw, vh = visible
    tallest = max([h for h in heights if h > 0] or [1.0])
    z = min(MAX_ZOOM, SCREEN_SHARE_H * vh / tallest, SCREEN_SHARE_W * vw / max(width, 1.0))
    return max(MIN_ZOOM, math.floor(z * 1000) / 1000)


def arrange(visible, sizes: list, top: float | None = None) -> list:
    """Origins (x, y) for cards of `sizes` (oldest first), on the visible frame and under `top`."""
    if not sizes:
        return []
    vx, vy, vw, vh = visible
    ceiling = min(vy + vh, top if top is not None else math.inf) - EDGE
    floor = vy + EDGE
    cx, cy = vx + vw / 2, vy + vh / 2
    total = sum(w for w, _ in sizes) + GAP * (len(sizes) - 1)
    out = []
    if total <= vw - 2 * EDGE:
        row_top = min(cy + max(h for _, h in sizes) / 2, ceiling)
        x = cx - total / 2
        for w, h in sizes:
            out.append((x, max(row_top - h, floor)))
            x += w + GAP
        return out
    newest = len(sizes) - 1
    for n, (w, h) in enumerate(sizes):
        back = newest - n
        x = cx - w / 2 - CASCADE[0] * back
        y = cy - h / 2 + CASCADE[1] * back
        x = min(max(x, vx + EDGE), vx + vw - EDGE - w)
        y = min(max(y, floor), ceiling - h)
        out.append((x, y))
    return out


class Desk:
    """The open cards, oldest first."""

    def __init__(self, limit: int = MAX_OPEN) -> None:
        self.limit = limit
        self._order: list = []
        self._sizes: dict = {}
        self._moved: set = set()

    def open(self, key, size) -> list:
        """Add a card; -> the keys to close now (the oldest, past the limit)."""
        self._order.append(key)
        self._sizes[key] = size
        gone = self._order[:-self.limit] if len(self._order) > self.limit else []
        for old in gone:
            self.close(old)
        return gone

    def trial(self, key, size) -> Desk:
        """A copy with `key` opened: where everything would go, before the card is really there (the real open,
        which closes the oldest, only once the new card is on screen)."""
        other = Desk(self.limit)
        other._order, other._sizes, other._moved = list(self._order), dict(self._sizes), set(self._moved)
        other.open(key, size)
        return other

    def close(self, key) -> None:
        if key in self._sizes:
            self._order.remove(key)
            del self._sizes[key]
            self._moved.discard(key)

    def moved(self, key) -> None:
        if key in self._sizes:
            self._moved.add(key)

    def keys(self) -> list:
        return list(self._order)

    def placed(self, visible, top: float | None = None) -> dict:
        """{key: origin} for the cards the user has not moved, arranged among themselves."""
        keys = [k for k in self._order if k not in self._moved]
        return dict(zip(keys, arrange(visible, [self._sizes[k] for k in keys], top)))


def drag(origin, start, now, size, frames: list) -> tuple:
    """The origin of a card dragged from `start` to `now` (pointer positions): it follows the pointer, but GRIP of it
    stays on a screen, and its top never goes above the screens (its title is where it is grabbed)."""
    x = origin[0] + now[0] - start[0]
    y = origin[1] + now[1] - start[1]
    if not frames:
        return (x, y)
    w, h = size
    left = min(f[0] for f in frames)
    right = max(f[0] + f[2] for f in frames)
    bottom = min(f[1] for f in frames)
    top = max(f[1] + f[3] for f in frames)
    x = min(max(x, left - w + GRIP), right - GRIP)
    y = min(max(y, bottom - h + GRIP), top - h)
    return (x, y)


def is_drag(start, now) -> bool:
    return math.dist(start, now) > DRAG_SLOP
