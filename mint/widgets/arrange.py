# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Where each block of a card goes: blocks and a room in, a list of (block, x, y, w, h) out, from the top left.

What doesn't fit is left out from the end, never cut through the middle. Icons and buttons keep their size, words give way.
The width of words comes from the drawing side (`measure(words, size, bold)`), so nothing here imports AppKit.
"""

from __future__ import annotations

from typing import NamedTuple

HEIGHT = {"s": 14.0, "m": 16.0, "l": 22.0, "xl": 32.0}       # of one line of words
FONT = {"s": 10.5, "m": 12.0, "l": 17.0, "xl": 27.0}
ICON = {"s": 14.0, "m": 18.0, "l": 26.0, "xl": 34.0}
BUTTON_H, BUTTON_PAD, SMALL_BUTTON = 24.0, 10.0, 26.0
LINE_H, LINE_SUB_H = 22.0, 32.0
TILE = {"s": 22.0, "m": 32.0, "l": 38.0, "xl": 46.0}
SLIDER_H, BAR_H, RING, PICTURE = 22.0, 6.0, 46.0, 64.0


class Placed(NamedTuple):
    block: dict
    x: float
    y: float
    w: float
    h: float


def guess(words: str, size: str = "m", bold: bool = False) -> float:
    """About how wide words are: for tests, and until the drawing side says."""
    return len(words) * FONT[size] * (0.56 if bold else 0.53)


def _loose(block: dict, across: bool) -> bool:
    """Does it take the room that is left, along a row (across) or down a column?"""
    kind = block["t"]
    if kind == "space":
        return True
    if across:
        return kind in ("slider", "bar", "listing", "grid") or kind in ("column", "row") and any(
            _loose(b, True) for b in block["items"])
    if kind == "row":
        return any(_loose(b, False) for b in block["items"] if b["t"] != "space")
    return kind in ("listing", "grid") or kind == "column" and any(_loose(b, False) for b in block["items"])


def width(block: dict, measure) -> float:
    """The width it would like."""
    kind, size = block["t"], block.get("size", "m")
    if kind == "text":
        return measure(block["words"], size, block.get("bold", False)) + 2
    if kind == "icon":
        return ICON[size] + 2
    if kind == "button":
        words = block.get("title", "")
        if not words:
            return SMALL_BUTTON
        return measure(words, "s", True) + 2 * BUTTON_PAD + (16 if block.get("symbol") or block.get("app") else 0)
    if kind == "tile":
        return TILE[size]
    if kind == "ring":
        return RING
    if kind == "picture":
        return PICTURE
    if kind == "launch":
        return 44 + max(measure(block["title"], "m", True), measure(block.get("sub", ""), "s"))
    if kind == "row":
        return sum(width(b, measure) for b in block["items"]) + block.get("gap", 0) * max(0, len(block["items"]) - 1)
    if kind == "column":
        return max([width(b, measure) for b in block["items"]] or [0.0])
    return 0.0 if kind == "space" else 60.0


def height(block: dict, w: float, measure) -> float:
    """The height it takes when it is `w` wide."""
    kind, size = block["t"], block.get("size", "m")
    if kind == "text":
        most = int(block.get("lines", 1))
        need = 1 if most == 1 else -(-measure(block["words"], size, block.get("bold", False)) * 1.12 // max(1.0, w))
        return HEIGHT[size] * max(1, min(most, int(need)))
    if kind == "row":
        shares = _shares(block, w, measure)
        return max([height(b, share, measure) for b, share in zip(block["items"], shares)] or [0.0])
    if kind == "column":
        return sum(height(b, w, measure) for b in block["items"]) + block.get("gap", 0) * max(0, len(block["items"]) - 1)
    return {"icon": ICON[size], "tile": TILE[size], "button": BUTTON_H if block.get("title") else SMALL_BUTTON, "slider": SLIDER_H, "bar": BAR_H,
            "ring": RING, "picture": PICTURE, "launch": 34.0, "listing": LINE_H, "grid": BUTTON_H, "space": 0.0}.get(kind, 0.0)


def _shares(block: dict, w: float, measure) -> list[float]:
    """The widths of a row's blocks."""
    items, gap = block["items"], block.get("gap", 0)
    room = w - gap * max(0, len(items) - 1)
    loose = [_loose(b, True) for b in items]
    want = [0.0 if free else width(b, measure) for b, free in zip(items, loose)]
    spare = room - sum(want)
    if spare < 0:                                   # words give way, everything else keeps its size
        soft = [not free and b["t"] in ("text", "column", "row") for b, free in zip(items, loose)]
        total = sum(v for v, s in zip(want, soft) if s)
        keep = max(0.0, total + spare)
        want = [v * keep / total if s and total else v for v, s in zip(want, soft)]
        spare = 0.0
    real = [i for i, b in enumerate(items) if loose[i] and b["t"] != "space"]
    takes = real or [i for i, free in enumerate(loose) if free]
    for i in takes:
        want[i] = spare / len(takes)
    return want


def place(block: dict, w: float, h: float, measure=guess, x: float = 0.0, y: float = 0.0) -> list[Placed]:
    kind = block["t"]
    if kind == "row":
        return _row(block, x, y, w, h, measure)
    if kind == "column":
        return _column(block, x, y, w, h, measure)
    if kind == "grid":
        return _grid(block, x, y, w, h, measure)
    if kind == "listing":
        return _listing(block, x, y, w, h)
    if kind == "space":
        return []
    if kind in ("picture", "ring"):
        side = min(w, h)
        return [Placed(block, x + (w - side) / 2, y + (h - side) / 2, side, side)] if side >= 12 else []
    return [Placed(block, x, y, w, h)]


def _row(block, x, y, w, h, measure) -> list[Placed]:
    out, gap = [], block.get("gap", 0)
    items = list(block["items"])
    # A picture takes the row's height, so its width has to be known first.
    shares = _shares({**block, "items": items}, w, measure)
    for i, b in enumerate(items):
        if b["t"] in ("picture", "ring") and shares[i] > h:
            shares = _fixed(block, w, measure, h)
            break
    end = x + w
    for b, share in zip(items, shares):
        if b["t"] not in ("space",) and (share < 8 or x + share > end + 0.5):
            break                                   # no room for it, nor for what comes after
        tall = h if _loose(b, False) or b["t"] in ("picture", "ring") else min(h, height(b, share, measure))
        out += place(b, share, tall, measure, x, y + (h - tall) / 2)
        x += share + gap
    return out


def _fixed(block, w, measure, side) -> list[float]:
    """A row's widths when its square blocks are no higher than the row."""
    squares = [b["t"] in ("picture", "ring") for b in block["items"]]
    rest = {**block, "items": [b for b, square in zip(block["items"], squares) if not square]}
    left = w - sum(squares) * (side + block.get("gap", 0))
    others = iter(_shares(rest, left, measure))
    return [side if square else next(others) for square in squares]


def _column(block, x, y, w, h, measure) -> list[Placed]:
    items, gap = list(block["items"]), block.get("gap", 0)

    def tall(b) -> float:
        return height(b, w, measure)

    def least(b) -> float:
        """Buttons, sliders and the like may give up a little; words don't."""
        full = tall(b)
        return full if full <= HEIGHT["l"] or b["t"] == "text" else full - (full - 18.0) * 0.8
    while items and sum(map(least, items)) + gap * (len(items) - 1) > h + 0.5:
        last = next((i for i in range(len(items) - 1, -1, -1) if items[i]["t"] != "space"), None)
        if last is None or last == 0 and len([b for b in items if b["t"] != "space"]) == 1:
            break                                   # one block and still too high: it gets what there is
        items.pop(last)
    if not items:
        return []
    loose = [i for i, b in enumerate(items) if _loose(b, False)]
    real = [i for i in loose if items[i]["t"] != "space"]
    takes = real or loose
    heights = [min(h, tall(b)) for b in items]
    over, give = sum(heights) + gap * (len(items) - 1) - h, sum(tall(b) - least(b) for b in items)
    if over > 0 and give > 0:
        heights = [high - (tall(b) - least(b)) * min(1.0, over / give) for b, high in zip(items, heights)]
    spare = max(0.0, h - sum(heights) - gap * (len(items) - 1))
    for i in takes:
        heights[i] += spare / len(takes)
    out, at = [], y if takes else y + spare / 2     # nothing to fill the room: in the middle of it
    for b, one in zip(items, heights):
        out += place(b, w, one, measure, x, at)
        at += one + gap
    return out


def _grid(block, x, y, w, h, measure) -> list[Placed]:
    items, gap = block["items"], block.get("gap", 0)
    if not items:
        return []
    cols = int(block.get("cols") or 0) or _best_cols(len(items), w, h, gap)
    lines = -(-len(items) // cols)
    fit = max(1, int((h + gap) // (18 + gap)))      # (a cell lower than 18 can't be read or hit)
    lines = min(lines, fit)
    cw, ch = (w - gap * (cols - 1)) / cols, (h - gap * (lines - 1)) / lines
    out = []
    for i, b in enumerate(items[:cols * lines]):
        r, c = divmod(i, cols)
        out += place(b, cw, ch, measure, x + c * (cw + gap), y + r * (ch + gap))
    return out


def _best_cols(count: int, w: float, h: float, gap: float) -> int:
    """The columns that give the squarest cells."""
    def off(cols: int) -> float:
        lines = -(-count // cols)
        cw, ch = (w - gap * (cols - 1)) / cols, (h - gap * (lines - 1)) / lines
        if cw <= 0 or ch <= 0:
            return 1e9
        return max(cw / ch, 1.4 * ch / cw) + (cols * lines - count) * 0.35
    return min(range(1, count + 1), key=off)


def _listing(block, x, y, w, h) -> list[Placed]:
    items = block["items"]
    if not items:
        return [Placed({"t": "text", "words": block.get("empty") or "Nothing here yet", "dim": True, "size": "s", "align": "center",
                        "lines": 2}, x, y + max(0.0, (h - 28) / 2), w, min(h, 28.0))]
    tall = LINE_SUB_H if any(b.get("sub") for b in items) else LINE_H
    if h < tall:
        tall = LINE_H
    fit = max(1, int((h + 2) // (tall + 2)))
    shown = items[:fit]
    one = min((h - 2 * (len(shown) - 1)) / len(shown), tall + 6)       # (a little air when there is room)
    return [Placed(b, x, y + i * (one + 2), w, one) for i, b in enumerate(shown)]
