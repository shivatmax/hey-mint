# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Showing what a question is about: a small picture round the control, and its outline on the screen.

The screen operator pauses before a risky click. Its "Needs you" card then shows the part of the picture it was
already looking at (never a new capture), the control outlined, and the real control is outlined for as long as
the question is open and it stays in view where it was. The guard's card has no picture to use, so it only outlines the control it can find.

The picture lives in memory with the open question and goes with it. No picture is made when a password field is
in that part of the window, or when that can't be ruled out.
"""

from __future__ import annotations

import io
import logging
import threading
import time
from dataclasses import dataclass

log = logging.getLogger("mint.screen.ask_picture")

WIDTH, HEIGHT = 308, 112          # points on the card
SCALE = 2
ROW_MOST = 440                    # the widest row shown (its words get smaller as it grows)
INK, HALO = (255, 69, 58), (255, 255, 255)
TICK = 0.5

_held = threading.local()         # the step the run on this thread is asking about, until it parks


@dataclass
class Picture:
    png: bytes                    # WIDTH x HEIGHT points at SCALE, the control outlined
    name: str                     # the control, for VoiceOver
    box: tuple                    # the control on screen (points)
    pid: int | None = None
    ref: object = None            # its Accessibility element, to see that it is still there


def note(a: dict, shot) -> None:
    """operator._ask_words: the step being put into words."""
    _held.step = (a, shot)


def claim() -> Picture | None:
    """operator._park: the picture for the step just asked about (made now, the shot then let go)."""
    step = getattr(_held, "step", None)
    _held.step = None
    if step is None:
        return None
    try:
        return build(*step)
    except Exception:
        log.debug("no picture for the question", exc_info=True)
        return None


def _click_step(a: dict, shot) -> dict | None:
    """The click or drag being asked about. In a batch that is its first risky step: when that is a menu command or
    a key, a picture of some other click would show the wrong thing, so there is none."""
    if str(a.get("action") or "").lower() != "steps":
        return a if str(a.get("action") or "").lower() in ("click", "drag") else None
    from mint.screen import operator
    steps = [s for s in a.get("steps") or [] if isinstance(s, dict)]
    risky = [s for n, s in enumerate(steps) if operator._risk_words_one(dict(s), shot, first=not n)]
    about = risky or (steps if len(steps) == 1 else [])
    return about[0] if about and str(about[0].get("action") or "").lower() in ("click", "drag") else None


def _secure(e: dict) -> bool:
    return "AXSecureTextField" in (e.get("subrole"), e.get("role"))


def _meets(a: tuple, b: tuple) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def with_row(box: tuple, elements: list) -> tuple:
    """`box` widened to the nearest words on its row, when they are close enough to stay readable: which of
    three "Delete" buttons this is, is said beside it."""
    x, y, w, h = box
    best = None
    for e in elements:
        ex, ey, ew, eh = e["box"]
        if not e.get("label") or not y - 4 <= ey + eh / 2 <= y + h + 4 or (ex < x + w and x < ex + ew):
            continue
        left, right = min(x, ex), max(x + w, ex + ew)
        if right - left <= ROW_MOST and (best is None or right - left < best[2]):
            best = (left, y, right - left, h)
    return best or box


def area_for(box: tuple, bounds: tuple, room: float = 180) -> tuple | None:
    """The part of the screen to show round `box`: the card's shape, inside `bounds`."""
    x, y, w, h = box
    bx, by, bw, bh = bounds
    cw = max(min(w + room, 620), WIDTH * 0.9)
    ch = max(h + 56, cw * HEIGHT / WIDTH)
    cw = ch * WIDTH / HEIGHT
    if cw > bw:
        cw, ch = bw, bw * HEIGHT / WIDTH
    if ch > bh:
        cw, ch = bh * WIDTH / HEIGHT, bh
    if cw < 40 or ch < 20 or w > cw or h > ch:
        return None
    left = min(max(x + w / 2 - cw / 2, bx), bx + bw - cw)
    top = min(max(y + h / 2 - ch / 2, by), by + bh - ch)
    return left, top, cw, ch


def build(a: dict, shot) -> Picture | None:
    from PIL import Image, ImageDraw

    from mint.screen import operator
    step = _click_step(a, shot)
    inv = getattr(shot, "inv", None)
    # Without a whole reading of the window a password field can't be ruled out.
    if step is None or not inv or inv.get("truncated") or inv.get("web_pending") or not inv.get("window"):
        return None
    if not getattr(shot, "alone", False):             # other apps in the picture: not read, so not shown
        return None
    sx, sy, label = operator._point(shot, step)
    element = operator._element_of(shot, step, sx=sx, sy=sy) or {}
    box = element.get("box") or (sx - 14, sy - 14, 28, 28)
    ox, oy = shot.origin
    seen = (ox, oy, shot.size[0] * shot.scale, shot.size[1] * shot.scale)
    wx, wy, ww, wh = inv["window"]
    left, top = max(seen[0], wx), max(seen[1], wy)
    bounds = (left, top, min(seen[0] + seen[2], wx + ww) - left, min(seen[1] + seen[3], wy + wh) - top)
    row = with_row(box, inv["elements"])
    area = area_for(box, bounds) if row == box else area_for(row, bounds, room=28)
    if area is None or _secure(element) or any(_secure(e) and _meets(e["box"], area) for e in inv["elements"]):
        return None
    px, py = shot.to_pixels(area[0], area[1])
    pw, ph = area[2] / shot.scale, area[3] / shot.scale
    out = (WIDTH * SCALE, HEIGHT * SCALE)
    image = shot.image.crop((round(px), round(py), round(px + pw), round(py + ph))).convert("RGB")
    image = image.resize(out, Image.LANCZOS)
    k = out[0] / area[2]
    rect = [(box[0] - area[0]) * k - 4, (box[1] - area[1]) * k - 4,
            (box[0] - area[0] + box[2]) * k + 4, (box[1] - area[1] + box[3]) * k + 4]
    draw = ImageDraw.Draw(image)
    radius = 6 * SCALE
    draw.rounded_rectangle([rect[0] - 3, rect[1] - 3, rect[2] + 3, rect[3] + 3], radius + 3, outline=HALO, width=3)
    draw.rounded_rectangle(rect, radius, outline=INK, width=3 * SCALE)
    png = io.BytesIO()
    image.save(png, format="PNG")
    name = " ".join(str(label or element.get("label") or "").split())[:60]
    return Picture(png.getvalue(), name, tuple(box), shot.pid, element.get("ref"))


# --- on the screen ---------------------------------------------------------------------------

_outline = 0                      # which outline is up (a newer one replaces it)


def visible(box: tuple, pid, ref=None) -> bool:
    """Can the user see that control where it was: its app's window on top there, and it has not moved."""
    from mint.screen import axkit, ground
    x, y, w, h = box
    if pid and ground.owner_at(x + w / 2, y + h / 2) != pid:
        return False
    if ref is not None:
        now = axkit.frame(ref)
        if now is None or abs(now[0] - x) > 3 or abs(now[1] - y) > 3:
            return False
    return True


def outline(box: tuple, pid, ref, open_) -> None:
    """Outline the control for as long as `open_()` says the question is open and it is still to be seen there.
    One without an Accessibility element can't be followed when the window scrolls, so it has only the card's picture."""
    global _outline
    from mint.ui.effects import fx
    if not fx.built or ref is None or not visible(box, pid, ref):
        return
    _outline += 1
    mine = _outline
    fx.ask_outline(box)

    def watch() -> None:
        try:
            while mine == _outline and open_() and visible(box, pid, ref):
                time.sleep(TICK)
        except Exception:
            log.debug("watching the outline", exc_info=True)
        if mine == _outline:
            fx.clear_ask_outline()

    threading.Thread(target=watch, daemon=True, name="ask-outline").start()


def find(args: dict) -> tuple | None:
    """(box, pid, ref) of the control a guarded ui_act / click_text call names, if exactly one is certain.
    Read only: nothing is brought forward or scrolled."""
    from mint.screen import ground, numbers
    choice, n = numbers.current(), args.get("_number")
    if choice is not None and n and 1 <= n <= len(choice.items):
        element = choice.items[n - 1][0]
        return element["box"], choice.pid, element.get("ref")
    wanted = str(args.get("app") or "")
    app = ground.running_app(wanted) if wanted else ground.front_app()
    if app is None or ground.is_own(app):
        return None
    inv = ground.inventory(app, budget=0.8)
    chosen, _ = ground.choose_by_text(str(args.get("target") or args.get("text") or ""),
                                      ground.candidates(inv, "click"), inv.get("window"))
    if chosen is None:
        return None
    return chosen["box"], inv.get("pid"), chosen.get("ref")


def outline_call(name: str, args: dict, open_) -> None:
    """The guard's question about a click: outline what it is about. Never raises."""
    from mint.ui.effects import fx
    if name not in ("ui_act", "click_text") or not fx.built:
        return
    try:
        found = find(args or {})
        if found:
            outline(*found, open_)
    except Exception:
        log.debug("outline for the guard", exc_info=True)
