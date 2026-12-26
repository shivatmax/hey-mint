# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Where the pieces of a drawn card go, the hand-drawn strokes that make them, and when each stroke is drawn.

Pure geometry and arithmetic, no AppKit: drawn_card.py turns a Sketch into Core Animation layers, and the tests
check the layout and the pacing without a window.

    layout(card)                  -> Sketch: the card's size, a rect per piece id, and ops (line, fill, text) in the
                                     order a hand would draw them, each tagged with its step
    timeline(says)                -> (start, seconds) per step: a step lasts as long as its spoken line
                                     (CHARS_PER_SECOND), after a short LEAD in which the title is written
    schedule(sketch, says)        -> every op gets begin/seconds inside its step's window, one stroke after another,
                                     finishing as the line ends; reduce=True (Reduce Motion) draws all at once
    lifetime(says, pieces)        -> how long the card stays: the speech, then a moment to read it (HOLD), capped
    paginate(card)                -> [card, ...]: what does not fit one card moves on to the next, step by step
    series(cards)                 -> (offset, lifetime) per card: one card after another, as the lines are said
    zoomed(sketch, z)             -> the same sketch z times bigger (cards are drawn larger on screen to be read)

A card is a column of blocks, in the order their first piece appears: a window (with its buttons inside), boxes
and the arrows between them, a formula, a formula triangle, loose buttons, a checklist (with a progress bar from 2
items), numbered steps and notes. Boxes lay themselves out from their arrows (graph_mode): a chain reads left to
right (a snake on two rows), arrows that loop back make a cycle, one box with branches makes a tree, two or three
boxes with messages back and forth make a sequence (lanes, one message under another), anything else goes in
layers. Arrows bend round the boxes they don't join; their labels go where nothing else is. Rings, underlines,
groups and arrows decorate pieces that are already placed. Coordinates are points, origin top left, y down.
"""

from __future__ import annotations

import math
import random
import zlib
from dataclasses import dataclass, field

W = 420.0                  # the card's width (drawn zoomed on screen: card_desk.zoom_for)
PAD = 18.0
INNER = W - 2 * PAD
TITLE_SIZE = 22.0
CONTENT_TOP = 62.0         # below the title and its underline
GAP = 16.0                 # between blocks
MAX_H = 520.0              # a card never grows past this: what doesn't fit moves to the next card (paginate)
MIN_H = 130.0
MAX_PAGES = 6              # a series with its overflow cards, at most

WINDOW_H = 150.0
BAR_H = 24.0               # a window's title bar
BOX_H = 54.0
BOX_GAP = 34.0             # room for an arrow between two boxes
ROW_GAP = 36.0
BUTTON_H = 30.0
CHECK_H = 30.0
PROGRESS_H = 28.0

CHARS_PER_SECOND = 15.0    # speech: ~15 characters a second
MIN_STEP = 1.2             # a step with a very short line still gets time to be drawn
MAX_STEP = 27.0            # a long line (SAY_MAX) is drawn over all of it
LEAD = 0.8                 # the title is written while the voice starts
DRAW_SHARE = 0.9           # a step's strokes end a little before its line does
PEN_SPEED = 420.0          # points a second: a stroke's natural pace
MAX_PAUSE = 0.8            # longest pause between two strokes of a step
HOLD = 3.0                 # after the last line: time to look at the finished card ...
HOLD_PER_PIECE = 0.25
MAX_HOLD = 8.0
MAX_LIFE = 75.0            # ... and never longer than this altogether


@dataclass
class Op:
    step: int                                           # -1: the title, drawn in the LEAD
    kind: str                                           # "line" (stroked), "fill" (a filled shape), "text"
    points: list = field(default_factory=list)          # line / fill: [(x, y), ...]
    color: str = "ink"
    width: float = 2.2
    alpha: float = 1.0
    text: str = ""
    rect: tuple = (0.0, 0.0, 0.0, 0.0)                  # text: x, y, w, h
    size: float = 16.0
    align: str = "center"
    bold: bool = False
    dash: tuple = ()                                    # line: a dash pattern (a group's edge, a lifeline)
    begin: float = 0.0                                  # seconds from the card's start (schedule)
    seconds: float = 0.0

    def length(self) -> float:
        return sum(math.dist(a, b) for a, b in zip(self.points, self.points[1:]))

    def natural(self) -> float:
        """How long a hand takes to draw it, before fitting it into its step."""
        if self.kind == "text":
            return min(max(0.2 + len(self.text) * 0.035, 0.25), 1.2)
        if self.kind == "fill":
            return 0.25
        return min(max(self.length() / PEN_SPEED, 0.12), 1.0)


@dataclass
class Sketch:
    width: float
    height: float
    ops: list
    rects: dict                                         # piece id -> (x, y, w, h)
    dropped: list                                       # what did not fit, in plain words
    overflow: list = field(default_factory=list)        # pieces left out for want of room (paginate moves them on)
    mode: str = ""                                      # how the boxes sit: flow, cycle, tree, sequence
    arrows: list = field(default_factory=list)          # (from, to, shaft points) of each arrow between pieces


# --- pacing ----------------------------------------------------------------------------------------------------

def step_seconds(say: str) -> float:
    return min(max(len((say or "").strip()) / CHARS_PER_SECOND, MIN_STEP), MAX_STEP)


def timeline(says: list[str], lead: float = LEAD) -> list[tuple[float, float]]:
    out, t = [], lead
    for say in says:
        seconds = step_seconds(say)
        out.append((t, seconds))
        t += seconds
    return out


def hold_seconds(pieces: int) -> float:
    return min(HOLD + HOLD_PER_PIECE * max(pieces, 0), MAX_HOLD)


def lifetime(says: list[str], pieces: int) -> float:
    """MAX_LIFE caps the reading time after the speech, never the speech itself."""
    steps = timeline(says)
    end = steps[-1][0] + steps[-1][1] if steps else LEAD
    return min(end + hold_seconds(pieces), max(MAX_LIFE, end + HOLD))


def series(cards: list[dict]) -> list[tuple[float, float]]:
    """(offset, lifetime) per card of a series, in seconds from the first card: each card opens LEAD before its first
    line (its title is written while the last line of the card before is said), and every card stays until the
    whole series has been said and read - the explanation is one piece, not a card gone while it is still used."""
    offsets, ends, t = [], [], 0.0
    for card in cards:
        says = [step.get("say") or "" for step in card.get("steps") or []]
        offsets.append(t)
        ends.append(t + LEAD + sum(step_seconds(say) for say in says))
        t = ends[-1] - LEAD
    if not cards:
        return []
    final = ends[-1]
    out = []
    for offset, card in zip(offsets, cards):
        pieces = sum(len(step.get("pieces") or []) for step in card.get("steps") or [])
        spoken = final - offset
        out.append((round(offset, 4), round(min(spoken + hold_seconds(pieces), max(MAX_LIFE, spoken + HOLD)), 4)))
    return out


def speech_end(cards: list[dict]) -> float:
    """Seconds from the first card's opening until the last line of the series has been said."""
    if not cards:
        return 0.0
    offset = series(cards)[-1][0]
    last = [step.get("say") or "" for step in cards[-1].get("steps") or []]
    return offset + LEAD + sum(step_seconds(say) for say in last)


def zoomed(sketch: Sketch, z: float) -> Sketch:
    """The sketch z times bigger: points, rects, font sizes and line widths (a copy; the original is untouched)."""
    def pt(p):
        return (p[0] * z, p[1] * z)

    def box(r):
        return tuple(v * z for v in r)
    ops = [Op(op.step, op.kind, [pt(p) for p in op.points], op.color, op.width * z, op.alpha, op.text, box(op.rect),
              op.size * z, op.align, op.bold, tuple(d * z for d in op.dash), op.begin, op.seconds) for op in sketch.ops]
    return Sketch(sketch.width * z, sketch.height * z, ops, {k: box(r) for k, r in sketch.rects.items()},
                  list(sketch.dropped), list(sketch.overflow), sketch.mode,
                  [(a, b, [pt(p) for p in pts]) for a, b, pts in sketch.arrows])


def schedule(sketch: Sketch, says: list[str], reduce: bool = False) -> Sketch:
    """Give every op its begin and length: in its step's window, one after another like a pen; pauses spread
    between strokes when the line is long, strokes sped up when it is short. reduce: everything at once."""
    if reduce:
        for op in sketch.ops:
            op.begin, op.seconds = 0.0, 0.0
        return sketch
    windows = {-1: (0.0, LEAD)}
    for n, (start, seconds) in enumerate(timeline(says)):
        windows[n] = (start, seconds * DRAW_SHARE)
    for step, (start, window) in windows.items():
        ops = [op for op in sketch.ops if op.step == step]
        if not ops:
            continue
        natural = [op.natural() for op in ops]
        total = sum(natural)
        if total > window:
            scale, pause = window / total, 0.0
        else:
            scale, pause = 1.0, min((window - total) / len(ops), MAX_PAUSE)
        t = start
        for op, own in zip(ops, natural):
            op.begin, op.seconds = round(t, 4), round(max(own * scale, 0.04), 4)
            t += op.seconds + pause
    return sketch


# --- hand-drawn strokes ----------------------------------------------------------------------------------------

def hand(points: list, rng: random.Random, wobble: float = 1.1, step: float = 9.0) -> list:
    """A polyline as a hand would draw it: resampled every `step` points and pushed sideways by a smooth, small
    wave (at most `wobble` points), so straight lines are almost straight but never ruler-perfect."""
    if len(points) < 2:
        return list(points)
    total = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
    if total <= 0:
        return list(points)
    f1, f2 = rng.uniform(0.8, 1.6), rng.uniform(2.4, 3.6)
    p1, p2 = rng.random(), rng.random()
    out, walked, last = [], 0.0, len(points) - 2
    for n, (a, b) in enumerate(zip(points, points[1:])):
        seg = math.dist(a, b)
        if seg <= 0:
            continue
        nx, ny = -(b[1] - a[1]) / seg, (b[0] - a[0]) / seg
        pieces = max(1, int(seg / step))
        for i in range(pieces + (1 if n == last else 0)):
            u = i / pieces
            t = (walked + seg * u) / total
            off = wobble * (0.6 * math.sin(2 * math.pi * (f1 * t + p1)) + 0.4 * math.sin(2 * math.pi * (f2 * t + p2)))
            out.append((round(a[0] + (b[0] - a[0]) * u + nx * off, 2), round(a[1] + (b[1] - a[1]) * u + ny * off, 2)))
        walked += seg
    return out


def rounded_rect(x: float, y: float, w: float, h: float, r: float, overshoot: float = 5.0) -> list:
    """Clockwise from the top edge, ending a little past where it began (a pen closing a shape overlaps)."""
    r = max(0.0, min(r, w / 2, h / 2))
    pts = [(x + r, y)]
    corners = ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180))
    for cx, cy, start in corners:
        for i in range(5):
            a = math.radians(start + 90 * i / 4)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    pts.append((x + r + overshoot, y + 0.6))
    return pts


def ellipse(cx: float, cy: float, rx: float, ry: float, rng: random.Random, turns: float = 1.12) -> list:
    """A loop drawn by hand: a little more than once round, the radius breathing a few percent."""
    start = rng.uniform(-2.5, -1.9)                      # from the upper left, like most people start a circle
    phase = rng.random() * 6.28
    n = 60
    pts = []
    for i in range(n + 1):
        t = i / n
        a = start + 2 * math.pi * turns * t
        k = (1 + 0.04 * math.sin(3 * a + phase)) * (1 + 0.035 * t)
        pts.append((round(cx + rx * k * math.cos(a), 2), round(cy + ry * k * math.sin(a), 2)))
    return pts


def wavy(x0: float, x1: float, y: float, amp: float = 1.6) -> list:
    pts, n = [], max(2, int((x1 - x0) / 10))
    for i in range(n + 1):
        x = x0 + (x1 - x0) * i / n
        pts.append((round(x, 2), round(y + (amp if i % 2 else -amp) * (0 < i < n), 2)))
    return pts


def _edge(rect, toward) -> tuple:
    """Where the line from the rect's centre toward `toward` leaves the rect."""
    x, y, w, h = rect
    cx, cy = x + w / 2, y + h / 2
    dx, dy = toward[0] - cx, toward[1] - cy
    if dx == 0 and dy == 0:
        return cx, cy
    sx = (w / 2) / abs(dx) if dx else math.inf
    sy = (h / 2) / abs(dy) if dy else math.inf
    s = min(sx, sy)
    return cx + dx * s, cy + dy * s


def _curve(a, b, bend: float, n: int = 16) -> list:
    """A quadratic curve from a to b, bowed sideways by bend x its length."""
    mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    length = math.dist(a, b) or 1.0
    nx, ny = -(b[1] - a[1]) / length, (b[0] - a[0]) / length
    c = (mx + nx * bend * length, my + ny * bend * length)
    out = []
    for i in range(n + 1):
        t = i / n
        out.append(((1 - t) ** 2 * a[0] + 2 * (1 - t) * t * c[0] + t * t * b[0],
                    (1 - t) ** 2 * a[1] + 2 * (1 - t) * t * c[1] + t * t * b[1]))
    return out


def _head(points: list, size: float = 11.0, spread: float = 0.5) -> list:
    """An arrow head at the end of `points`: one stroke, left tip -> point -> right tip."""
    (x0, y0), (x1, y1) = points[-3] if len(points) > 2 else points[0], points[-1]
    a = math.atan2(y1 - y0, x1 - x0)
    left = (x1 - size * math.cos(a - spread), y1 - size * math.sin(a - spread))
    right = (x1 - size * math.cos(a + spread), y1 - size * math.sin(a + spread))
    return [left, (x1, y1), right]


def _shrink(a, b, by: float):
    length = math.dist(a, b)
    if length <= 2 * by:
        return a, b
    ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    return (a[0] + ux * by, a[1] + uy * by), (b[0] - ux * by, b[1] - uy * by)


# --- layout ----------------------------------------------------------------------------------------------------

FORMULA_H = 50.0
FORMULA_SIZE = 25.0
TRIANGLE_H = 184.0
CAPTION_H = 26.0
NUMBER_H = 34.0
LABEL_H = 18.0             # an arrow's words
LABEL_SIZE = 13.0
LEGEND_BAND = 18.0         # room above the boxes for a group's name
LAYER_GAP = 50.0           # between the columns of a layered flow (its arrows go across)
STACK_GAP = 24.0           # between boxes stacked in one column
NODE_H = 44.0              # boxes in a cycle or a tree
TREE_GAP = 46.0
LANE_H = 40.0              # a sequence's lane headers
MESSAGE_GAP = 38.0         # between two messages of a sequence
LABEL_LINE = 16.0          # a second line of an arrow's words
LABEL_WIDE = 170.0         # an arrow's words beside it, wrapped on two lines: this wide
LABEL_ONE_LINE = 260.0     # ... or on one line, up to this wide, where that fits
FIRST_MESSAGE = 34.0


def text_width(text: str, size: float) -> float:
    """A rough width for the hand font (the renderer measures for real and shrinks to fit)."""
    return len(text) * size * 0.46


def button_width(label: str) -> float:
    return min(max(text_width(label, 14.5) + 28, 60.0), 150.0)


DECORATIONS = ("arrow", "ring", "underline", "group")


def _block_of(piece: dict) -> str | None:
    kind = piece["type"]
    if kind == "button":
        return None if piece.get("in") else "buttons"
    return {"window": "window", "box": "graph", "check": "list", "note": "notes", "formula": "formula",
            "triangle": "triangle", "numbered": "numbers"}.get(kind)


def _note_height(text: str, width: float) -> float:
    per_line = max(8, int((width - 22) / (15 * 0.5)))
    lines = max(1, math.ceil(len(text) / per_line))
    return max(46.0, 22 + lines * 20)


def _overlaps(a, b, gap: float = 0.0) -> bool:
    return (a[0] < b[0] + b[2] + gap and b[0] < a[0] + a[2] + gap
            and a[1] < b[1] + b[3] + gap and b[1] < a[1] + a[3] + gap)


def _inside(rect, outer, inset: float = 0.0) -> bool:
    return (rect[0] >= outer[0] + inset and rect[1] >= outer[1] + inset
            and rect[0] + rect[2] <= outer[0] + outer[2] - inset and rect[1] + rect[3] <= outer[1] + outer[3] - inset)


def _hits(points, rect, inset: float = 2.0) -> bool:
    """Does a polyline pass through the inside of rect (its points, and the middle of each segment)?"""
    x, y, w, h = rect
    x0, y0, x1, y1 = x + inset, y + inset, x + w - inset, y + h - inset
    for a, b in zip(points, points[1:] or points):
        for px, py in (a, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)):
            if x0 < px < x1 and y0 < py < y1:
                return True
    return False


# --- how boxes sit: from the arrows between them ----------------------------------------------------------------

def _is_chain(ids: list, pairs: list) -> bool:
    order = {k: n for n, k in enumerate(ids)}
    return all(abs(order[a] - order[b]) == 1 for a, b in pairs)


def _is_cycle(ids: list, pairs: list) -> bool:
    if len(pairs) != len(ids) or len(ids) < 3:
        return False
    nxt = dict(pairs)
    if len(nxt) != len(ids) or sorted(nxt.values()) != sorted(ids):
        return False
    seen, at = set(), ids[0]
    while at not in seen:
        seen.add(at)
        at = nxt[at]
    return len(seen) == len(ids)


def _tree_levels(ids: list, pairs: list) -> list | None:
    """The levels of a tree (root first, children in their parent's order), or None: not a tree, a plain chain
    (a flow), or too deep / too wide to draw (4 levels, 4 boxes a level)."""
    if len(pairs) != len(ids) - 1:
        return None
    parents: dict = {}
    for a, b in pairs:
        if b in parents:
            return None
        parents[b] = a
    roots = [k for k in ids if k not in parents]
    if len(roots) != 1:
        return None
    children: dict = {}
    for a, b in pairs:
        children.setdefault(a, []).append(b)
    if not any(len(c) >= 2 for c in children.values()):
        return None
    levels, level, seen = [], [roots[0]], {roots[0]}
    while level:
        levels.append(level)
        level = [c for k in level for c in children.get(k, []) if c not in seen]
        seen.update(level)
    if len(seen) != len(ids) or len(levels) > 4 or max(len(lv) for lv in levels) > 4:
        return None
    return levels


def _layers(ids: list, pairs: list) -> list | None:
    """Columns for a flow that is not a chain: a box one column right of the furthest box pointing at it. None when
    the arrows go round in a loop, or it would need more than 3 columns or 3 boxes in one."""
    indeg = {k: 0 for k in ids}
    for _, b in pairs:
        indeg[b] += 1
    layer = {k: 0 for k in ids}
    ready = [k for k in ids if indeg[k] == 0]
    done = 0
    while ready:
        at = ready.pop(0)
        done += 1
        for a, b in pairs:
            if a == at:
                layer[b] = max(layer[b], layer[a] + 1)
                indeg[b] -= 1
                if indeg[b] == 0:
                    ready.append(b)
    if done != len(ids):
        return None
    cols = [[k for k in ids if layer[k] == n] for n in range(max(layer.values()) + 1)]
    if len(cols) > 3 or max(len(c) for c in cols) > 3:
        return None
    return cols


def graph_mode(ids: list, edges: list, hint: str = "") -> str:
    """How boxes sit, from the arrows between them (edges: (from, to), as drawn): 'sequence' (2-3 boxes, messages
    back and forth), 'cycle' (the arrows go round), 'tree' (one box branching), else 'flow'. hint: the card's own
    layout, taken when the boxes can be drawn that way."""
    n = len(ids)
    pairs = list(dict.fromkeys(edges))
    back = any((b, a) in pairs for a, b in pairs) or len(pairs) < len(edges)
    can = {"sequence": 2 <= n <= 3 and bool(edges),
           "cycle": 3 <= n <= 6 and (hint == "cycle" or _is_cycle(ids, pairs)),
           "tree": n >= 3 and _tree_levels(ids, pairs) is not None,
           "flow": True}
    if can.get(hint):
        return hint
    if can["sequence"] and len(edges) >= 3 and back:
        return "sequence"
    if can["cycle"]:
        return "cycle"
    if can["tree"]:
        return "tree"
    return "flow"


def _place_graph(boxes, edges, words, hint, groups, labelled, y, rects, extra) -> tuple[float, str]:
    ids = [b["id"] for b in boxes]
    pairs = list(dict.fromkeys(edges))
    mode = graph_mode(ids, edges, hint)
    top = y + (LEGEND_BAND if groups else 0.0)
    if mode == "sequence":
        height = _place_sequence(ids, edges, words, top, rects, extra)
    elif mode == "cycle":
        height = _place_cycle(ids, top, rects, extra)
    elif mode == "tree":
        height = _place_tree(_tree_levels(ids, pairs), top, rects)
    else:
        cols = None if _is_chain(ids, pairs) else _layers(ids, pairs)
        if cols and len(cols) > 1:
            height = _place_layers(cols, top, rects)
        else:
            top += (LABEL_H + 10) if labelled else 0.0      # words over the arrows of a row: above the boxes
            height = _place_flow(ids, top, rects, snake=bool(pairs) and _is_chain(ids, pairs))
    return top - y + height, mode


def _place_flow(ids, y, rects, snake: bool = False):
    """One row (up to 3), else two; a chain snakes: the second row runs right to left, its first box under the
    first row's last, so every arrow is short and crosses nothing."""
    n = len(ids)
    cols = n if n <= 3 else math.ceil(n / 2)
    rows = 1 if n <= 3 else 2
    width = min(120.0, (INNER - (cols - 1) * BOX_GAP) / cols)
    gap = min(64.0, (INNER - cols * width) / (cols - 1)) if cols > 1 else BOX_GAP   # room left: longer arrows
    full = cols * width + (cols - 1) * gap
    for i, key in enumerate(ids):
        row, col = divmod(i, cols)
        in_row = min(cols, n - row * cols)
        span = in_row * width + (in_row - 1) * gap
        if snake and row == 1:
            x = PAD + (INNER - full) / 2 + (cols - 1 - col) * (width + gap)
        else:
            x = PAD + (INNER - span) / 2 + col * (width + gap)
        rects[key] = (x, y + row * (BOX_H + ROW_GAP), width, BOX_H)
    return rows * BOX_H + (rows - 1) * ROW_GAP


def _place_layers(cols, y, rects):
    k = len(cols)
    width = min(120.0, (INNER - (k - 1) * LAYER_GAP) / k)
    deepest = max(len(c) for c in cols)
    height = deepest * BOX_H + (deepest - 1) * STACK_GAP
    x0 = PAD + (INNER - (k * width + (k - 1) * LAYER_GAP)) / 2
    for ci, col in enumerate(cols):
        own = len(col) * BOX_H + (len(col) - 1) * STACK_GAP
        top = y + (height - own) / 2
        for ri, key in enumerate(col):
            rects[key] = (x0 + ci * (width + LAYER_GAP), top + ri * (BOX_H + STACK_GAP), width, BOX_H)
    return height


def _place_cycle(ids, y, rects, extra):
    """Round an ellipse from the top, clockwise, in the order drawn."""
    n = len(ids)
    bw = 108.0 if n <= 4 else 96.0
    rx = (INNER - bw) / 2 - 4
    ry = {3: 70.0, 4: 84.0, 5: 92.0}.get(n, 100.0)
    cx = W / 2
    spots = []
    for i in range(n):
        a = -math.pi / 2 + 2 * math.pi * i / n
        spots.append((cx + rx * math.cos(a) - bw / 2, ry * math.sin(a) - NODE_H / 2))
    top = min(sy for _, sy in spots)
    for key, (sx, sy) in zip(ids, spots):
        rects[key] = (sx, y + sy - top, bw, NODE_H)
    extra["centre"] = (cx, y - top)
    return max(sy for _, sy in spots) - top + NODE_H


def _place_tree(levels, y, rects):
    for li, level in enumerate(levels):
        k = len(level)
        bw = min(120.0, (INNER - (k - 1) * 16) / k)
        x0 = PAD + (INNER - (k * bw + (k - 1) * 16)) / 2
        for i, key in enumerate(level):
            rects[key] = (x0 + i * (bw + 16), y + li * (NODE_H + TREE_GAP), bw, NODE_H)
    return len(levels) * NODE_H + (len(levels) - 1) * TREE_GAP


def _place_sequence(ids, edges, words, y, rects, extra):
    """Lanes side by side (their names on top, a dashed line down); each message one row lower - lower still when
    its words take two lines."""
    n = len(ids)
    bw = min(130.0, (INNER - (n - 1) * 40) / n)
    centres = [PAD + INNER * f for f in ((0.2, 0.8) if n == 2 else (1 / 6, 0.5, 5 / 6))]
    for key, cx in zip(ids, centres):
        rects[key] = (cx - bw / 2, y, bw, LANE_H)
    lane = dict(zip(ids, centres))
    rows, at = [], y + LANE_H + FIRST_MESSAGE
    for (a, b), text in zip(edges or [("", "")], words or [""]):
        span = abs(lane.get(b, 0.0) - lane.get(a, 0.0)) - 16
        extra_line = LABEL_LINE if text and _label_lines(text, span) > 1 else 0.0
        at += extra_line
        rows.append(at)
        at += MESSAGE_GAP
    extra["lanes"] = dict(zip(ids, centres))
    extra["rows"] = rows
    extra["lane_end"] = rows[-1] + 14
    return extra["lane_end"] - y


def _place_window(pieces, y, rects, buttons_in):
    win = pieces[0]
    rects[win["id"]] = (PAD, y, INNER, WINDOW_H)
    left, top = PAD + 12, y + BAR_H + 10
    right, bottom = PAD + INNER - 12, y + WINDOW_H - 10
    slots: dict[str, list] = {}
    placed: list[tuple] = []
    for button in buttons_in.get(win["id"], []):
        slots.setdefault(button.get("place") or "bottom-right", []).append(button)
    for place, group in slots.items():
        vert, _, horiz = place.partition("-") if "-" in place else (place, "", place)
        if place in ("left", "right"):
            vert = "middle"
        if place in ("top", "bottom"):
            horiz = "center"
        if place == "center":
            vert = horiz = "center"
        rows, row, used = [], [], 0.0                 # as many side by side as fit, then another row
        for button in group:
            width = min(button_width(button["label"]), right - left)
            if row and used + 10 + width > right - left:
                rows.append(row)
                row, used = [], 0.0
            used += (10 if row else 0) + width
            row.append((button, width))
        rows.append(row)
        step = BUTTON_H + 8
        first = {"top": top, "bottom": bottom - BUTTON_H - step * (len(rows) - 1)}.get(
            vert, (top + bottom - BUTTON_H - step * (len(rows) - 1)) / 2)
        for r, items in enumerate(rows):
            by = max(first, top) + r * step
            total = sum(w for _, w in items) + 10 * (len(items) - 1)
            bx = {"left": left, "right": right - total}.get(horiz, (left + right - total) / 2)
            for button, width in items:
                at = by                               # another corner's button is here: a row up (bottom) or down
                while any(_overlaps((bx, at, width, BUTTON_H), other, 4) for other in placed):
                    at += -step if vert == "bottom" else step
                if top - 0.5 <= at and at + BUTTON_H <= bottom + 0.5:   # else no room left: left out (and said)
                    rects[button["id"]] = (bx, at, width, BUTTON_H)
                    placed.append(rects[button["id"]])
                bx += width + 10
    return WINDOW_H


def _place_buttons(buttons, y, rects):
    rows, row, used = [], [], 0.0
    for button in buttons:
        width = button_width(button["label"])
        if row and used + 12 + width > INNER:
            rows.append(row)
            row, used = [], 0.0
        used += (12 if row else 0) + width
        row.append((button, width))
    if row:
        rows.append(row)
    for r, items in enumerate(rows):
        span = sum(w for _, w in items) + 12 * (len(items) - 1)
        x = PAD + (INNER - span) / 2
        for button, width in items:
            rects[button["id"]] = (x, y + r * (BUTTON_H + 10), width, BUTTON_H)
            x += width + 12
    return len(rows) * BUTTON_H + (len(rows) - 1) * 10


def _place_list(checks, y, rects, extra):
    top = y
    if len(checks) >= 2:
        extra["progress"] = (PAD + 4, y, INNER - 8, PROGRESS_H)
        y += PROGRESS_H + 6
    for check in checks:
        rects[check["id"]] = (PAD + 4, y, INNER - 8, CHECK_H - 4)
        y += CHECK_H
    return y - top


def _place_notes(notes, y, rects):
    if len(notes) == 2 and all(len(n["label"]) <= 40 for n in notes):
        width = (INNER - 14) / 2
        height = max(_note_height(n["label"], width) for n in notes)
        for i, note in enumerate(notes):
            rects[note["id"]] = (PAD + i * (width + 14), y, width, height)
        return height
    top = y
    for note in notes:
        height = _note_height(note["label"], INNER)
        rects[note["id"]] = (PAD, y, INNER, height)
        y += height + 10
    return y - 10 - top


def _place_rows(pieces, y, rects, each: float):
    for i, piece in enumerate(pieces):
        rects[piece["id"]] = (PAD, y + i * each, INNER, each - 6)
    return len(pieces) * each - 6


def _place_triangle(pieces, y, rects):
    height = TRIANGLE_H + (CAPTION_H if pieces[0].get("label") else 0.0)
    rects[pieces[0]["id"]] = (W / 2 - 160, y, 320.0, height)
    return height


PLACERS = {"buttons": _place_buttons, "notes": _place_notes}


def layout(card: dict, seed: int | None = None) -> Sketch:
    """Place every piece of a validated card (drawn.validate) and turn it into ops."""
    rng = random.Random(zlib.crc32((card.get("title") or "").encode()) if seed is None else seed)
    flat = [(n, piece) for n, step in enumerate(card.get("steps") or []) for piece in step.get("pieces") or []]
    blocks: dict[str, list] = {}
    buttons_in: dict[str, list] = {}
    for _, piece in flat:
        block = _block_of(piece)
        if block:
            blocks.setdefault(block, []).append(piece)
        if piece["type"] == "button" and piece.get("in"):
            buttons_in.setdefault(piece["in"], []).append(piece)
    box_ids = {p["id"] for p in blocks.get("graph", [])}
    graph_arrows = [p for _, p in flat if p["type"] == "arrow" and p.get("from") in box_ids and p["to"] in box_ids]
    edges = [(p["from"], p["to"]) for p in graph_arrows]
    words = [p.get("label") or "" for p in graph_arrows]
    groups = [p for _, p in flat if p["type"] == "group"]
    rects: dict[str, tuple] = {}
    extra: dict = {}
    dropped: list[str] = []
    overflow: list[str] = []
    mode = ""
    y = CONTENT_TOP
    for block, pieces in blocks.items():
        trial: dict[str, tuple] = {}
        own: dict = {}
        shape = ""
        if block == "window":
            height = _place_window(pieces, y, trial, buttons_in)
            for other in pieces[1:]:
                dropped.append(f"window '{other['label']}' (one window a card)")
        elif block == "graph":
            height, shape = _place_graph(pieces, edges, words, card.get("layout") or "", bool(groups),
                                         any(p.get("label") for p in graph_arrows), y, trial, own)
        elif block == "list":
            height = _place_list(pieces, y, trial, own)
        elif block == "formula":
            height = _place_rows(pieces, y, trial, FORMULA_H + 6)
        elif block == "numbers":
            height = _place_rows(pieces, y, trial, NUMBER_H)
        elif block == "triangle":
            height = _place_triangle(pieces, y, trial)
        else:
            height = PLACERS[block](pieces, y, trial)
        if y + height + PAD > MAX_H:
            dropped += [f"{p['type']} '{p.get('label') or p['id']}' (no room)" for p in pieces]
            overflow += [p["id"] for p in pieces]
            continue
        rects.update(trial)
        extra.update(own)
        mode = shape or mode
        y += height + GAP
    bottom = y - GAP

    ctx = _Ctx(rects, extra, rng, mode)
    ctx.numbers = {p["id"]: n for n, p in enumerate((p for _, p in flat if p["type"] == "numbered"), 1)}
    ctx.labels = {p["id"]: p.get("label") or "" for _, p in flat if p.get("id")}
    ctx.kinds = {p["id"]: p["type"] for _, p in flat if p.get("id")}
    title = card.get("title") or ""
    taken = [(PAD, 10, min(INNER, text_width(title, TITLE_SIZE) + 20), 44)] if title else []
    if "progress" in extra:
        taken.append(extra["progress"])
    for piece in groups:
        _group_region(piece, ctx, dropped)
    ctx.height = max(MIN_H, bottom + PAD)                 # for arrows pointing at a piece from beside it
    _route_arrows(flat, ctx, taken, dropped)
    for piece in groups:
        _group_legend(piece, ctx, taken)
    bottom = max([bottom] + [r[1] + r[3] for r in ctx.label_rects.values()]
                 + [legend[1] + legend[3] for _, legend in ctx.regions.values() if legend])
    height = max(MIN_H, bottom + PAD)
    ctx.height = height

    ops: list[Op] = []
    if title:
        ops.append(Op(-1, "text", text=title, rect=(PAD, 14, INNER, 32), size=TITLE_SIZE, align="left", bold=True))
        end = PAD + min(INNER, text_width(title, TITLE_SIZE) * 0.9 + 8)
        ops.append(Op(-1, "line", hand(wavy(PAD, end, 50, 1.2), rng, 0.6), color="blue", width=2.6))
    ctx.checks = [p for _, p in flat if p["type"] == "check" and p["id"] in rects]
    for step, piece in flat:
        new = _draw(piece, step, ctx)
        if new is not None:
            ops += new
        elif piece["type"] == "button" and piece.get("in"):
            where = "no room" if piece["in"] in rects else "its window is not on the card"
            dropped.append(f"button '{piece['label']}' ({where})")
        elif piece["type"] in ("arrow", "ring", "underline"):
            ref = piece.get("to") or piece.get("target")
            dropped.append(f"{piece['type']} on '{ref}' (that piece is not on the card)")
    for piece in groups:
        if piece.get("id") and id(piece) in ctx.regions:
            rects[piece["id"]] = ctx.regions[id(piece)][0]
    sketch = Sketch(W, height, ops, rects, dropped, overflow, mode, ctx.paths)
    return sketch if title else _lift(sketch, CONTENT_TOP - PAD)


def _lift(sketch: Sketch, dy: float) -> Sketch:
    """A card with no title: everything up by dy, no empty band where the title would be."""
    for op in sketch.ops:
        op.points = [(x, y - dy) for x, y in op.points]
        op.rect = (op.rect[0], op.rect[1] - dy, op.rect[2], op.rect[3])
    sketch.rects = {k: (r[0], r[1] - dy, r[2], r[3]) for k, r in sketch.rects.items()}
    sketch.arrows = [(a, b, [(x, y - dy) for x, y in pts]) for a, b, pts in sketch.arrows]
    sketch.height = max(MIN_H, sketch.height - dy)
    return sketch


class _Ctx:
    """What drawing a piece needs to know about the others."""

    def __init__(self, rects, extra, rng, mode):
        self.rects, self.extra, self.rng, self.mode = rects, extra, rng, mode
        self.height = MAX_H
        self.shafts: dict = {}           # id(arrow piece) -> its points
        self.label_rects: dict = {}      # id(arrow piece) -> where its words go
        self.regions: dict = {}          # id(group piece) -> (region, legend rect or None)
        self.paths: list = []            # (from, to, points)
        self.pointers: dict = {}         # id(arrow piece with only `to`) -> its path
        self.numbers: dict = {}
        self.checks: list = []
        self.labels: dict = {}
        self.kinds: dict = {}


def _group_region(piece, ctx, dropped) -> None:
    members = [ctx.rects[k] for k in piece["items"] if k in ctx.rects]
    name = piece.get("label") or ", ".join(piece["items"])
    if not members:
        dropped.append(f"group '{name}' (its boxes are not on the card)")
        return
    x0 = max(min(r[0] for r in members) - 8, PAD / 3)
    y0 = min(r[1] for r in members) - 8
    x1 = min(max(r[0] + r[2] for r in members) + 8, W - PAD / 3)
    y1 = max(r[1] + r[3] for r in members) + 8
    region = (x0, y0, x1 - x0, y1 - y0)
    others = [r for k, r in ctx.rects.items() if k not in piece["items"] and ctx.kinds.get(k) != "window"
              and r not in members]
    if any(_overlaps(region, r) for r in others):
        dropped.append(f"group '{name}' (its boxes are not side by side)")
        return
    ctx.regions[id(piece)] = (region, None)


def _group_legend(piece, ctx, taken) -> None:
    """A group's name on its top edge: left, middle or right, wherever no arrow's words are."""
    found = ctx.regions.get(id(piece))
    if found is None or not piece.get("label"):
        return
    (x0, y0, w, h), _ = found
    tw = min(w - 16, text_width(piece["label"], 13) + 12)
    xs = (x0 + 10, x0 + (w - tw) / 2, x0 + w - tw - 10)
    spots = [(x, y0 - 9, tw, 17) for x in xs] + [(x, y0 + h - 8, tw, 17) for x in xs]    # top edge, else bottom
    solid = [r for k, r in ctx.rects.items() if ctx.kinds.get(k) != "window"]
    legend = next((r for r in spots if not any(_overlaps(r, t, 2) for t in taken + solid)), spots[0])
    taken.append(legend)
    ctx.regions[id(piece)] = (found[0], legend)


def _label_lines(text: str, width: float) -> int:
    return 1 if text_width(text, LABEL_SIZE) + 12 <= width else 2


def _route_arrows(flat, ctx, taken, dropped) -> None:
    """Every arrow between two pieces: its path (round the pieces it doesn't join) and where its words go."""
    rects, extra = ctx.rects, ctx.extra
    solid = [r for k, r in rects.items() if ctx.kinds.get(k) != "window"]
    message = 0
    pairs: dict = {}
    for _, piece in flat:
        if piece["type"] == "arrow" and piece.get("from"):
            key = frozenset((piece["from"], piece["to"]))
            pairs[key] = pairs.get(key, 0) + 1
    for _, piece in flat:
        if piece["type"] == "arrow" and not piece.get("from") and piece["to"] in rects:
            _place_pointer(piece, ctx, solid, taken, dropped)
            continue
        if piece["type"] != "arrow" or not piece.get("from"):
            continue
        start, end = rects.get(piece["from"]), rects.get(piece["to"])
        if start is None or end is None:
            continue
        lanes = extra.get("lanes") or {}
        if ctx.mode == "sequence" and piece["from"] in lanes and piece["to"] in lanes:
            rows = extra["rows"]
            row = rows[min(message, len(rows) - 1)]
            message += 1
            a, b = lanes[piece["from"]], lanes[piece["to"]]
            sign = 1 if b > a else -1
            pts = [(a + sign * 5, row), (b - sign * 6, row)]
            ctx.shafts[id(piece)] = pts
            ctx.paths.append((piece["from"], piece["to"], pts))
            if piece.get("label"):
                span = abs(b - a) - 16
                tw = min(span, text_width(piece["label"], LABEL_SIZE) + 12)
                th = LABEL_H + (LABEL_LINE if _label_lines(piece["label"], span) > 1 else 0.0)
                spot = ((a + b) / 2 - tw / 2, row - th - 3, tw, th)
                ctx.label_rects[id(piece)] = spot
                taken.append(spot)
            continue
        others = [r for r in solid if r not in (start, end)]
        pts = _route(start, end, others, ctx, twin=pairs[frozenset((piece["from"], piece["to"]))] > 1)
        ctx.shafts[id(piece)] = pts
        ctx.paths.append((piece["from"], piece["to"], pts))
        if piece.get("label"):
            spot = _label_spot(pts, piece["label"], solid, taken, [s for s in ctx.shafts.values()], ctx)
            if spot is None:
                dropped.append(f"the words '{piece['label']}' on an arrow (no room beside it)")
            else:
                ctx.label_rects[id(piece)] = spot
                taken.append(spot)


TWIN_GAP = 7.0             # an arrow and its way back: this far to each side


def _place_pointer(piece, ctx, solid, taken, dropped) -> None:
    """An arrow pointing at a piece from beside it ("click here"), and its words by its tail where nothing is."""
    tail, tip = _pointer(ctx.rects[piece["to"]], ctx.height)
    shaft = _curve(tail, tip, 0.18 if tail[0] < tip[0] else -0.18)
    ctx.pointers[id(piece)] = shaft
    if not piece.get("label"):
        return
    tw = min(140.0, text_width(piece["label"], 14) + 14)
    th = 20.0
    level = max(tail[1] - th / 2, CONTENT_TOP - 4)        # beside the tail, but under the title
    spots = [(tail[0] - tw / 2, tail[1] - th - 2), (tail[0] - tw / 2, tail[1] + 2),
             (tail[0] - tw - 6, level), (tail[0] + 6, level), (tail[0] - tw - 6, level + th + 4),
             (tail[0] + 6, level + th + 4)]
    for x, y in spots:
        x = min(max(x, 4.0), W - tw - 4)
        spot = (x, y, tw, th)
        if y < CONTENT_TOP - 4 or y + th > MAX_H - PAD:
            continue
        if any(_overlaps(spot, r, 2) for r in solid + taken) or _hits(shaft, spot, 0):
            continue
        ctx.label_rects[id(piece)] = spot
        taken.append(spot)
        return
    dropped.append(f"the words '{piece['label']}' on an arrow (no room beside it)")


def _route(start, end, others, ctx, twin: bool = False) -> list:
    """A gently bowed line from one piece's edge to the other's; bowed further, or the other way, when it would
    run through a piece in between. In a cycle it bows outward, round the ring."""
    fc = (start[0] + start[2] / 2, start[1] + start[3] / 2)
    tc = (end[0] + end[2] / 2, end[1] + end[3] / 2)
    a, b = _shrink(_edge(start, tc), _edge(end, fc), 5.0)
    first = ctx.rng.choice((-1, 1)) * ctx.rng.uniform(0.05, 0.1)
    if ctx.mode == "cycle" and "centre" in ctx.extra:
        cx, cy = ctx.extra["centre"]
        length = math.dist(a, b) or 1.0
        nx, ny = -(b[1] - a[1]) / length, (b[0] - a[0]) / length
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        first = 0.16 if (mx - cx) * nx + (my - cy) * ny > 0 else -0.16
    tries = [first, -first, 0.22, -0.22, 0.34, -0.34, 0.48, -0.48]
    if twin:                                               # there and back between the same two: side by side
        length = math.dist(a, b) or 1.0
        nx, ny = -(b[1] - a[1]) / length * TWIN_GAP, (b[0] - a[0]) / length * TWIN_GAP
        a, b = (a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny)
        tries = [0.0, 0.12, -0.12, 0.26, -0.26]
    for bend in tries:
        pts = _curve(a, b, bend)
        inside = all(PAD / 3 <= x <= W - PAD / 3 and CONTENT_TOP - 8 <= y <= MAX_H for x, y in pts)
        if inside and not any(_hits(pts, r) for r in others):
            return pts
    return _curve(a, b, first)


def _label_spot(points, text, solid, taken, shafts, ctx):
    """A place for an arrow's words beside it, clear of every piece, other words and other arrows: on one line (up to
    LABEL_ONE_LINE wide) where that fits, else wrapped on two."""
    wide = text_width(text, LABEL_SIZE) + 12
    shapes = [(wide, LABEL_H)] if wide <= LABEL_ONE_LINE else []
    if wide > LABEL_WIDE:
        shapes.append((LABEL_WIDE, LABEL_H + LABEL_LINE))
    elif not shapes:
        shapes.append((wide, LABEL_H))
    mid = points[len(points) // 2]
    a, b = points[0], points[-1]
    length = math.dist(a, b) or 1.0
    nx, ny = -(b[1] - a[1]) / length, (b[0] - a[0]) / length
    sides = [(nx, ny), (-nx, -ny)]
    centre = ctx.extra.get("centre")
    if centre and (mid[0] - centre[0]) * nx + (mid[1] - centre[1]) * ny < 0:
        sides.reverse()                                    # a cycle's words go outside the ring first
    elif ny > 0:
        sides.reverse()                                    # else above before below
    near = (3.0, 8.0, 14.0, 22.0, 30.0, 34.0, 38.0, 44.0)
    tries = [(d, sides[0]) for d in near] + [(d, sides[1]) for d in near] + [(52.0, side) for side in sides]
    for d, (sx, sy) in tries:                              # the first side right up to the boxes' edge, then the other
        for tw, th in shapes:
            ext = abs(sx) * tw / 2 + abs(sy) * th / 2
            cx, cy = mid[0] + sx * (d + ext), mid[1] + sy * (d + ext)
            spot = (cx - tw / 2, cy - th / 2, tw, th)
            if not (PAD / 3 <= spot[0] and spot[0] + tw <= W - PAD / 3 and CONTENT_TOP - 4 <= spot[1]
                    and spot[1] + th <= MAX_H - PAD):
                continue
            if any(_overlaps(spot, r, 2) for r in solid) or any(_overlaps(spot, r, 2) for r in taken):
                continue
            if any(_hits(s, spot, 0) for s in shafts):
                continue
            if any(_overlaps(spot, r, 5) and not _inside(spot, r, 3) for r, _ in ctx.regions.values()):
                continue                                   # astride a group's edge
            return spot
    return None


# --- the pieces as ops -----------------------------------------------------------------------------------------

def _label_rect(rect, inset: float = 6.0):
    x, y, w, h = rect
    return (x + inset, y + inset, w - 2 * inset, h - 2 * inset)


def _pointer(target, height):
    """(tail, tip) of an arrow pointing at `target` from beside it, from the side with the most room. A narrow
    target (a button, a box) is pointed at from its left or right; a wide one (a window, a note) from above or
    below, near its middle."""
    x, y, w, h = target
    cx, cy = x + w / 2, y + h / 2
    options = []
    for sx in (-1, 1):
        for sy in (1, -1):
            if w < 200:
                tip = (x - 4 if sx < 0 else x + w + 4, cy)
            else:
                tip = (cx + sx * 40, y + h + 4 if sy > 0 else y - 4)
            tail = (tip[0] + sx * 78, tip[1] + sy * 52)
            room = min(tail[0] - 8, W - 8 - tail[0], tail[1] - (CONTENT_TOP - 6), height - 8 - tail[1])
            options.append((room, tip, tail))
    _, tip, tail = max(options, key=lambda o: o[0])
    tail = (min(max(tail[0], 8.0), W - 8), min(max(tail[1], CONTENT_TOP - 6), height - 8))
    return tail, tip


def _draw(piece, step, ctx) -> list | None:
    kind = piece["type"]
    color = piece.get("color") or ""
    rects, rng = ctx.rects, ctx.rng
    if kind == "group":
        found = ctx.regions.get(id(piece))
        if found is None:
            return []                                      # left out when placed (and said)
        (x, y, w, h), legend = found
        ops = [Op(step, "line", hand(rounded_rect(x, y, w, h, 12, 0), rng, 0.6), color or "blue", 1.6, alpha=0.75,
                  dash=(7.0, 5.0))]
        if legend:
            lx, ly, lw, lh = legend
            ops.append(Op(step, "fill", [(lx - 3, ly), (lx + lw + 3, ly), (lx + lw + 3, ly + lh), (lx - 3, ly + lh)],
                          "paper"))
            ops.append(Op(step, "text", text=piece["label"], rect=legend, size=13, color=color or "blue"))
        return ops
    if kind in ("box", "button", "window", "check", "note", "formula", "triangle", "numbered"):
        rect = rects.get(piece["id"])
        if rect is None:
            return None
        return _draw_placed(piece, kind, color, rect, step, ctx)
    if kind == "arrow":
        to = rects.get(piece.get("to"))
        if to is None:
            return None
        if piece.get("from"):
            shaft = ctx.shafts.get(id(piece))
            if shaft is None:
                return None
            shaft = hand(shaft, rng, 0.6 if ctx.mode == "sequence" else 0.7)
            ink = color or "ink"
            ops = [Op(step, "line", shaft, ink, 2.4), Op(step, "line", _head(shaft), ink, 2.4)]
            spot = ctx.label_rects.get(id(piece))
            if spot:
                ops.append(Op(step, "text", text=piece["label"], rect=spot, size=LABEL_SIZE, color=color or "muted"))
            return ops
        path = ctx.pointers.get(id(piece))
        if path is None:
            return None
        shaft = hand(path, rng, 0.7)
        ops = [Op(step, "line", shaft, color or "red", 2.8), Op(step, "line", _head(shaft, 13), color or "red", 2.8)]
        spot = ctx.label_rects.get(id(piece))
        if spot:
            ops.append(Op(step, "text", text=piece["label"], rect=spot, size=14, color=color or "red"))
        return ops
    target = rects.get(piece.get("target"))
    if target is None:
        return None
    x, y, w, h = target
    x, w = _words_span(target, ctx.kinds.get(piece["target"]), ctx.labels.get(piece["target"], ""))
    if kind == "ring":
        cx, cy = x + w / 2, y + h / 2
        rx = min(w / 2 + 12, (min(cx, W - cx) - 4) / 1.08)
        ry = min(h / 2 + 10, (min(cy - CONTENT_TOP + 14, ctx.height - cy) - 4) / 1.08)
        return [Op(step, "line", ellipse(cx, cy, rx, ry, rng), color or "red", 3.0)]
    if kind == "underline":
        line_y = min(y + h / 2 + 13, y + h - 3)
        return [Op(step, "line", hand(wavy(x, x + w, line_y), rng, 0.5), color or "orange", 3.0)]
    return None


def _draw_placed(piece, kind, color, rect, step, ctx) -> list:
    rng = ctx.rng
    x, y, w, h = rect
    if kind == "box":
        ops = [Op(step, "line", hand(rounded_rect(x, y, w, h, 10), rng), color or "ink", 2.4),
               Op(step, "text", text=piece["label"], rect=_label_rect(rect), size=16)]
        lane_end = ctx.extra.get("lane_end")
        if ctx.mode == "sequence" and piece["id"] in (ctx.extra.get("lanes") or {}) and lane_end:
            cx = x + w / 2
            ops.append(Op(step, "line", hand([(cx, y + h + 3), (cx, lane_end)], rng, 0.4), "muted", 1.4,
                          dash=(5.0, 5.0)))
        return ops
    if kind == "button":
        return [Op(step, "fill", rounded_rect(x, y, w, h, 9, 0), color or "blue", alpha=0.10),
                Op(step, "line", hand(rounded_rect(x, y, w, h, 9), rng, 0.8), color or "blue", 2.2),
                Op(step, "text", text=piece["label"], rect=_label_rect(rect, 4), size=14.5)]
    if kind == "window":
        dots = [Op(step, "fill", ellipse(x + 14 + 13 * i, y + BAR_H / 2, 4, 4, rng, 1.0), c, alpha=0.9)
                for i, c in enumerate(("dot_red", "dot_yellow", "dot_green"))]
        return [Op(step, "line", hand(rounded_rect(x, y, w, h, 10), rng), color or "ink", 2.4),
                Op(step, "line", hand([(x + 2, y + BAR_H), (x + w - 2, y + BAR_H)], rng, 0.6), "muted", 1.6),
                *dots,
                Op(step, "text", text=piece["label"], rect=(x + 60, y + 3, w - 120, BAR_H - 4), size=13,
                   color="muted")]
    if kind == "check":
        return _draw_check(piece, color, rect, step, ctx)
    if kind == "formula":
        span = min(w, text_width(piece["label"], FORMULA_SIZE) + 16)
        mark = y + h / 2 + 7
        return [Op(step, "line", hand([(W / 2 - span / 2, mark), (W / 2 + span / 2, mark)], rng, 0.8), "note", 15.0),
                Op(step, "text", text=piece["label"], rect=(x, y + 2, w, h - 4), size=FORMULA_SIZE, bold=True,
                   color=color or "ink")]
    if kind == "numbered":
        n = ctx.numbers.get(piece["id"], 1)
        cy = y + h / 2
        ink = color or "blue"
        return [Op(step, "line", ellipse(x + 15, cy, 12, 12, rng, 1.05), ink, 2.0),
                Op(step, "text", text=str(n), rect=(x + 3, cy - 10, 24, 20), size=14, bold=True, color=ink),
                Op(step, "text", text=piece["label"], rect=(x + 36, y, w - 36, h), size=15.5, align="left")]
    if kind == "triangle":
        return _draw_triangle(piece, color, rect, step, rng)
    # note: a sticky note, a touch crooked
    tilt = rng.uniform(-0.012, 0.012) * w
    outline = [(x, y + tilt), (x + w, y - tilt), (x + w, y + h - tilt), (x, y + h + tilt), (x + 4, y + tilt)]
    return [Op(step, "fill", outline[:4], "note"),
            Op(step, "line", hand(outline, rng, 0.7), color or "orange", 1.8),
            Op(step, "text", text=piece["label"], rect=(x + 11, y + 9, w - 22, h - 14), size=15, align="left")]


def _draw_check(piece, color, rect, step, ctx) -> list:
    rng, extra, checks = ctx.rng, ctx.extra, ctx.checks
    x, y, w, h = rect
    ops = []
    if checks and piece is checks[0] and "progress" in extra:
        px, py, pw, ph = extra["progress"]
        done = sum(1 for c in checks if c.get("done"))
        bar = (px, py + 4, pw - 110, 12)
        ops.append(Op(step, "line", hand(rounded_rect(*bar, 6), rng, 0.5), "muted", 1.6))
        if done:
            end = bar[0] + 4 + (bar[2] - 8) * done / len(checks)
            ops.append(Op(step, "line", hand([(bar[0] + 5, bar[1] + 6), (end, bar[1] + 6)], rng, 0.4), "green", 7.0))
        ops.append(Op(step, "text", text=f"{done} of {len(checks)} done", rect=(px + pw - 104, py, 104, 22),
                      size=14, align="right", color="muted"))
    box = (x + 2, y + (h - 18) / 2, 18, 18)
    ops.append(Op(step, "line", hand(rounded_rect(*box, 3, 3), rng, 0.5), color or "ink", 2.0))
    ops.append(Op(step, "text", text=piece["label"], rect=(x + 30, y + 1, w - 30, h - 2), size=15,
                  align="left", color="muted" if piece.get("done") else "ink"))
    if piece.get("done"):
        bx, by = box[0], box[1]
        tick = [(bx + 3, by + 9), (bx + 8, by + 15), (bx + 21, by - 3)]
        ops.append(Op(step, "line", hand(tick, rng, 0.4, 4.0), "green", 3.0))
    return ops


def _draw_triangle(piece, color, rect, step, rng) -> list:
    """A formula triangle: the top word over the two bottom ones (top = left x right; cover one to see how to get
    it from the other two)."""
    x, y, w, _ = rect
    cx, top, base = x + w / 2, y + 4, y + TRIANGLE_H - 4
    half = w / 2 - 6
    cut = top + (base - top) * 0.5
    cut_half = half * 0.5
    ink = color or "ink"
    outline = [(cx, top), (cx + half, base), (cx - half, base), (cx, top), (cx + 6, top + 10)]
    one, two, three = piece["items"]
    word = 23.0
    ops = [Op(step, "line", hand(outline, rng, 0.9), ink, 2.6),
           Op(step, "line", hand([(cx - cut_half, cut), (cx + cut_half, cut)], rng, 0.6), ink, 2.2),
           Op(step, "line", hand([(cx, cut), (cx, base)], rng, 0.6), ink, 2.2),
           Op(step, "text", text=one, rect=(cx - 52, cut - 40, 104, 32), size=word, bold=True, color="blue"),
           Op(step, "text", text=two, rect=(cx - half * 0.5 - 56, cut + 22, 104, 34), size=word, bold=True,
              color="red"),
           Op(step, "text", text=three, rect=(cx + half * 0.5 - 48, cut + 22, 104, 34), size=word, bold=True,
              color="green")]
    if piece.get("label"):
        ops.append(Op(step, "text", text=piece["label"], rect=(PAD, base + 6, INNER, CAPTION_H - 6), size=14.5,
                      color="muted"))
    return ops


def _words_span(rect, kind, label) -> tuple[float, float]:
    """(x, width) of a piece's words, for a ring or underline on a wide piece (a checklist line, a note): around
    its words, not the whole width of the card."""
    x, _, w, _ = rect
    if kind == "check":
        return x + 26, min(w - 26, text_width(label, 15) + 12)
    if kind == "numbered":
        return x + 32, min(w - 32, text_width(label, 15.5) + 12)
    if kind == "formula":
        span = min(w - 8, text_width(label, FORMULA_SIZE) + 16)
        return x + (w - span) / 2, span
    if kind in ("box", "button", "triangle") or w <= 160:
        return x + 4, w - 8
    span = min(w - 8, text_width(label, 15) + 16)
    return (x + 8, span) if kind == "note" else (x + (w - span) / 2, span)


# --- a card too full for one sheet: the rest on the next ------------------------------------------------------

def _restrict(steps: list) -> list:
    """Steps on a card of their own: arrows, rings, underlines and groups that use a piece from another card are
    left out; a button whose window is elsewhere becomes a loose button."""
    have: set = set()
    out = []
    for step in steps:
        pieces = []
        for piece in step["pieces"]:
            kind = piece["type"]
            if kind == "arrow" and (piece["to"] not in have or (piece.get("from") and piece["from"] not in have)):
                continue
            if kind in ("ring", "underline") and piece["target"] not in have:
                continue
            if kind == "group":
                items = [k for k in piece["items"] if k in have]
                if not items:
                    continue
                piece = {**piece, "items": items}
            if kind == "button" and piece.get("in") and piece["in"] not in have:
                piece = {k: v for k, v in piece.items() if k != "in"}
            if piece.get("id") and kind not in DECORATIONS:
                have.add(piece["id"])
            pieces.append(piece)
        out.append({"say": step["say"], "pieces": pieces})
    return out


def paginate(card: dict) -> list[dict]:
    """The card as one or more cards: as many whole steps on each as fit (a step's line and its drawing stay
    together, so the pacing holds); the next card goes on from there - "Title (2)". MAX_PAGES at most."""
    steps = card.get("steps") or []
    pages: list[dict] = []
    start = 0
    while start < len(steps) and len(pages) < MAX_PAGES:
        end = start + 1
        while end < len(steps) and not layout({**card, "steps": _restrict(steps[start:end + 1])}).overflow:
            end += 1
        part = _restrict(steps[start:end])
        if pages and not any(s["pieces"] for s in part):
            pages[-1]["steps"] += part                     # only lines left: they go with the card before
        else:
            page = {**card, "steps": part}
            if pages and card.get("title"):
                page["title"] = f"{card['title']} ({len(pages) + 1})"
            pages.append(page)
        start = end
    return pages
