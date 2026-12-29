# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors
"""Is the target still what the model saw? Asked right before a click or typing into a spot.

The model looks at a picture and thinks for seconds; meanwhile a dialog opens, a list reloads, a row moves.
check(shot, target) looks once more, cheaply:

* an element (an inventory entry): its live role, label and box through accessibility - moved: the new point;
  gone, renamed or greyed out: "changed" - then the pixels around it (something may be drawn over it now);
* a bare screen point: the pixels around it, against a fresh picture of the same windows, forgiving a text
  caret, a hover tint and antialiasing.

It never acts, and it fails open: anything it can't read or compare is "ok".
"""

from __future__ import annotations

import logging
import math
import os
import time
from dataclasses import dataclass

log = logging.getLogger("mint.screen.stale")

OK, MOVED, CHANGED = "ok", "moved", "changed"

PATCH = 48.0               # points: the side of the square compared around the target
BAND = 400.0               # points to each side of a control whose line has nothing else that can be read
LINE_MOST = 12             # texts and controls of its row that are compared
ROW_LEAST = 8.0            # points between two buttons that stand under each other, not side by side
ROW_MOST = 320.0           # the tallest row or card
MOVE_SLACK = 3.0           # points an element may shift and still be "where it was"
AX_TIMEOUT = 0.25          # seconds per accessibility message here (a busy app must not stall the click)
PIXEL_STEP = 32            # a channel this far outside the other picture's 3x3 neighbourhood: a different pixel
TINT = 40                  # an even brightening or darkening up to this (a hover highlight) is taken out first
POINT_SHARE = 0.006        # share of different pixels that means a bare point changed (another short word: ~0.7%)
ELEMENT_SHARE = 0.06       # more for an element: accessibility already says it is the same control
CARET = 3.5                # points: differences no wider than this are a blinking text caret
_DEAD = -25202             # kAXErrorInvalidUIElement: the control no longer exists
_TEXT_INPUT = {"AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"}


@dataclass(frozen=True)
class Check:
    status: str                                    # OK, MOVED or CHANGED
    point: tuple[float, float] | None = None       # OK / MOVED: the screen point to act on
    reason: str = ""                               # CHANGED: plain words for the model
    ms: float = 0.0                                # what the check cost

    @property
    def ok(self) -> bool:
        """Safe to act (at `point`, which for MOVED is the new one)."""
        return self.status != CHANGED


def check(shot, target, point: tuple[float, float] | None = None) -> Check:
    """`target`: an inventory entry ({"ref", "box", "role", "label", ...}) or a screen point (x, y).
    `point`: the screen point about to be used for an element, when it isn't the middle of its box."""
    started = time.perf_counter()
    try:
        if isinstance(target, dict):
            box = target.get("box")
            if point is None and box:
                point = (box[0] + box[2] / 2, box[1] + box[3] / 2)
            found = _element(shot, target, point) if point is not None else Check(OK)
        else:
            point = (float(target[0]), float(target[1]))
            found = _spot(shot, point)
    except Exception:
        log.debug("stale check", exc_info=True)
        found = Check(OK, point)
    ms = (time.perf_counter() - started) * 1000
    log.debug("stale check: %s %s in %.0f ms", found.status, found.reason, ms)
    return Check(found.status, found.point, found.reason, ms)


# --- an element ------------------------------------------------------------------------------------------

def _error(ref) -> int:
    """The AXError of reading the control's role: 0 alive, _DEAD gone, anything else unknown."""
    import ApplicationServices as AX
    return int(AX.AXUIElementCopyAttributeValue(ref, "AXRole", None)[0])


def _clean(value) -> str:
    return " ".join(value.split())[:90] if isinstance(value, str) else ""


def _name(element: dict) -> str:
    label = " ".join(str(element.get("label") or "").split())
    return f"“{label[:60]}”" if label else f"the {element.get('kind') or 'control'}"


def _relabelled(ref, element: dict, role: str) -> str:
    """The control's label now, when it clearly isn't the one the model saw; '' when it is, or can't be told."""
    from mint.screen import axkit
    seen = _clean(element.get("label"))
    if not seen or element.get("hidden"):          # (a hidden input is named by the text drawn over it)
        return ""
    names = [_clean(axkit.attr(ref, a)) for a in ("AXTitle", "AXDescription", "AXPlaceholderValue")]
    value, helped = _clean(axkit.attr(ref, "AXValue")), _clean(axkit.attr(ref, "AXHelp"))
    if seen in names or seen == helped or (role not in _TEXT_INPUT and seen == value):
        return ""
    if any(names):
        return next(n for n in names if n)
    from mint.screen import ground                 # named by its children, a label element or its DOM id
    derived = _clean(ground._control_name(ref, role, value, axkit.attr(ref, "AXChildren") or [],
                                          bool(element.get("in_web_content")), helped))
    if not derived and role == "AXStaticText":
        derived = value
    return derived if derived and derived != seen else ""


def _element(shot, element: dict, point) -> Check:
    from mint.screen import axkit
    ref, old = element.get("ref"), element.get("box")
    name = _name(element)
    if ref is None or not old or getattr(shot, "pid", None) == os.getpid():
        return _spot(shot, point, share=ELEMENT_SHARE)         # (Mint's own controls are never read from here)
    try:
        axkit.bound(ref, AX_TIMEOUT)
        err = _error(ref)
        if err == _DEAD:
            # Web pages rebuild controls that look the same: the picture decides. No picture to ask: gone.
            # Rows with a button of the same name each ("Remove") look alike there: then what stands beside it has to be the same.
            if _differs(shot, point, point, POINT_SHARE) is False and (
                    not _has_twin(shot, element) or _same_line(shot, element, point)):
                return Check(OK, point)
            return Check(CHANGED, reason=f"{name} is gone (the window changed) - look again")
        if err != 0:
            return Check(OK, point)
        role = str(axkit.attr(ref, "AXRole") or "")
        if role and element.get("role") and role != element["role"]:
            return Check(CHANGED, reason=f"something else is where {name} was - look again")
        now = _relabelled(ref, element, role)
        if now:
            return Check(CHANGED, reason=f"{name} now reads “{now[:60]}” - look again")
        if element.get("enabled", True) and axkit.attr(ref, "AXEnabled") is False:
            return Check(CHANGED, reason=f"{name} is greyed out now - look again")
        live = None if element.get("hidden") else axkit.frame(ref)
    finally:
        axkit.bound(ref)                                        # the press that follows keeps its own time
    if live is not None:
        x, y, w, h = old
        lx, ly, lw, lh = live
        same_size = abs(lw - w) <= MOVE_SLACK and abs(lh - h) <= MOVE_SLACK
        inside = lx - MOVE_SLACK <= point[0] <= lx + lw + MOVE_SLACK \
            and ly - MOVE_SLACK <= point[1] <= ly + lh + MOVE_SLACK
        shifted = same_size and (abs(lx - x) > MOVE_SLACK or abs(ly - y) > MOVE_SLACK)
        # A different size is normal for a half-scrolled control (the list holds only its visible part):
        # it counts as moved only when the point about to be clicked is no longer on it.
        if shifted or (not same_size and not inside):
            new = (point[0] + lx - x, point[1] + ly - y) if same_size else (lx + lw / 2, ly + lh / 2)
            if not _shown(shot, new):
                return Check(CHANGED, reason=f"{name} has moved out of view - look again")
            if _differs(shot, point, new, ELEMENT_SHARE):
                return Check(CHANGED, reason=f"{name} has moved and looks different there - look again")
            return Check(MOVED, new)
    if _differs(shot, point, point, ELEMENT_SHARE):
        return Check(CHANGED, reason=f"the screen changed where {name} is (something may be over it) - look again")
    return Check(OK, point)


# --- a bare point ----------------------------------------------------------------------------------------

def _spot(shot, point, share: float = POINT_SHARE) -> Check:
    if _differs(shot, point, point, share):
        return Check(CHANGED, reason="the screen changed at that spot since the picture - look again")
    return Check(OK, point)


def _shown(shot, point) -> bool:
    """Is the screen point inside the area the picture showed?"""
    x, y = shot.origin
    return x <= point[0] <= x + shot.size[0] * shot.scale and y <= point[1] <= y + shot.size[1] * shot.scale


def _has_twin(shot, element: dict) -> bool:
    """Is there another control of the same kind and name in the window?"""
    everything = (getattr(shot, "inv", None) or {}).get("elements") or [f[4] for f in getattr(shot, "elements", None) or []]
    return any(e is not element and isinstance(e, dict) and e.get("role") == element.get("role")
               and _clean(e.get("label")) == _clean(element.get("label")) and e.get("box") != element.get("box") for e in everything)


def _same_line(shot, element: dict, point) -> bool:
    """Do the texts and controls that belong to the element's row look as they did? A picture or a video there may change. A row
    reaches half way to the next button of the same name. What every row says ("Edit") doesn't tell which one it is: with
    nothing in it that is said once, the rows next to it count too, and with none there either a band around the button."""
    everything = (getattr(shot, "inv", None) or {}).get("elements") or []
    mine = _clean(element.get("label"))
    said = [_clean(e.get("label") or e.get("value")) for e in everything]
    away = [abs(e["box"][1] + e["box"][3] / 2 - point[1]) for e, words in zip(everything, said)
            if words == mine and e.get("role") == element.get("role") and e.get("box")]
    row = min(max(min((d for d in away if d > ROW_LEAST), default=PATCH), PATCH), ROW_MOST)
    where: dict[str, list[float]] = {}
    for e, words in zip(everything, said):
        if words and e.get("box"):
            where.setdefault(words, []).append(e["box"][1] + e["box"][3] / 2)
    told = []                                                    # (how far away, where, how wide, how often it is said, does it tell the row)
    for e, words in zip(everything, said):
        box = e.get("box")
        if e is element or not words or words == mine or not box or box[3] > 2 * PATCH:
            continue
        at = (box[0] + box[2] / 2, box[1] + box[3] / 2)
        if _shown(shot, at):
            far = 0.0 if box[1] <= point[1] <= box[1] + box[3] else abs(at[1] - point[1])
            told.append((far, at, box[2] / 2, len(where[words]), all(abs(y - at[1]) <= row / 2 for y in where[words])))     # (a link and its text: once)
    told.sort(key=lambda t: t[0])
    beside = [t for t in told if t[0] <= row / 2]
    if not any(t[4] for t in beside):
        beside = [t for t in told if t[0] <= row]
    if not any(t[4] for t in beside) and _differs(shot, point, point, POINT_SHARE, half_width=BAND) is not False:
        return False
    beside.sort(key=lambda t: t[3])                              # what is said least tells most
    return all(_differs(shot, at, at, POINT_SHARE, half_width=half) is False for _, at, half, *_ in beside[:LINE_MOST])


def _differs(shot, was, now, share: float, half_width: float = 0) -> bool | None:
    """Do the pixels around screen point `now` differ from the picture's around `was`? None: can't tell. A square, or
    `half_width` points to each side."""
    try:
        picture = getattr(shot, "image", None)
        if picture is None or "[no picture" in str(getattr(shot, "title", "")) \
                or str(getattr(shot, "app", "")).startswith("the Desktop"):
            return None
        scale = shot.scale                                       # screen points per picture pixel
        half = max(8, round(PATCH / 2 / scale))
        cx, cy = (was[0] - shot.origin[0]) / scale, (was[1] - shot.origin[1]) / scale
        left, top = max(0, round(cx) - half), max(0, round(cy) - half)
        right, bottom = min(picture.width, round(cx) + half), min(picture.height, round(cy) + half)
        if half_width:
            square, half = right - left, max(8, round(half_width / scale))
            left, right = max(0, round(cx) - half), min(picture.width, round(cx) + half)
            share *= min(1.0, square / max(1, right - left))        # (as many pixels as in the square, not more)
        if right - left < 8 or bottom - top < 8:
            return None
        area = (shot.origin[0] + left * scale + now[0] - was[0], shot.origin[1] + top * scale + now[1] - was[1],
                (right - left) * scale, (bottom - top) * scale)
        fresh = _fresh(shot, area, (right - left, bottom - top))
        if fresh is None:
            return None
        seen = picture.crop((left, top, right, bottom)).convert("RGB")
        return changed_share(seen, fresh, caret=CARET / scale) > share
    except Exception:
        log.debug("compare", exc_info=True)
        return None


def _windows(shot) -> list[int]:
    """The on-screen windows the picture was made of, front to back, as they are now (a new dialog of the same
    app included, Mint's own left out). [] when the working window is not on this screen."""
    import Quartz

    from mint.screen import operator
    rows = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID) or []
    mine = operator._own_pids()
    pid = getattr(shot, "pid", None)
    if pid and getattr(shot, "alone", False):
        wanted = set(operator.app_windows(int(pid))[0])
        if shot.window_id and not any(int(r.get("kCGWindowNumber", 0)) == shot.window_id for r in rows):
            return []                      # on another Space or minimised: no fair picture to compare with
        return [int(r["kCGWindowNumber"]) for r in rows if r.get("kCGWindowOwnerPID") not in mine
                and (r.get("kCGWindowOwnerPID") == pid or int(r.get("kCGWindowNumber", 0)) in wanted)]
    return [int(r["kCGWindowNumber"]) for r in rows if r.get("kCGWindowOwnerPID") not in mine]


def _grab(shot, area):
    """A fresh picture of screen area (x, y, w, h) made of the same windows, at any resolution, or None."""
    from mint.screen import capture as cap
    ids = _windows(shot)
    return cap._cg(ids, area) if ids else None


def _fresh(shot, area, size):
    """The area now, resampled to `size` pixels (the picture's own pixel grid)."""
    import PIL.Image
    x, y, w, h = area
    whole = (math.floor(x), math.floor(y), math.ceil(x + w) - math.floor(x), math.ceil(y + h) - math.floor(y))
    image = _grab(shot, whole)
    if image is None:
        return None
    kx, ky = image.width / whole[2], image.height / whole[3]
    part = ((x - whole[0]) * kx, (y - whole[1]) * ky, (x - whole[0] + w) * kx, (y - whole[1] + h) * ky)
    part = (max(0, part[0]), max(0, part[1]), min(image.width, part[2]), min(image.height, part[3]))
    return image.convert("RGB").resize(size, PIL.Image.LANCZOS, box=part)


def changed_share(seen, now, caret: float = CARET) -> float:
    """The share (0-1) of pixels that really differ between two same-sized RGB pictures. Forgiven: a one
    pixel offset and antialiasing (each pixel is held against the other's 3x3 neighbourhood), an even tint,
    and differences confined to a strip `caret` pixels wide."""
    from PIL import ImageChops, ImageFilter, ImageStat
    tint = [max(-TINT, min(TINT, a - b)) for a, b in zip(ImageStat.Stat(seen).median, ImageStat.Stat(now).median)]
    now = now.point([max(0, min(255, v + int(t))) for t in tint for v in range(256)])

    def outside(a, b):
        low, high = b.filter(ImageFilter.MinFilter(3)), b.filter(ImageFilter.MaxFilter(3))
        return ImageChops.lighter(ImageChops.subtract(a, high), ImageChops.subtract(low, a))

    worst = ImageChops.lighter(outside(seen, now), outside(now, seen))
    r, g, b = worst.split()
    mask = ImageChops.lighter(ImageChops.lighter(r, g), b).point([255 if v > PIXEL_STEP else 0
                                                                  for v in range(256)])
    box = mask.getbbox()
    if box is None or box[2] - box[0] <= max(2.0, caret):
        return 0.0
    return mask.histogram()[255] / (mask.width * mask.height)
