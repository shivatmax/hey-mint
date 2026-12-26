# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Window layouts: put the window in front on a half, a quarter or a third of the screen, move it to the next display,
or lay out all the windows of one app (or of every app) together. One list of layouts, used by the keyboard shortcuts and
the drag to a screen edge (mint.app.lite_windows, in Mint Lite), the notch's Windows tab, the menu bar and the voice.

    do(key, app)      from any process: Mint Lite does it when it runs (it remembers where each window was, so "restore" and
                      a repeated shortcut work whichever way the last layout was asked for), else this one
    act(key, ...)     here and now: -> {"ok", "said", "before": [undo steps]}; blocks up to a few seconds: never on the main thread
    front()           what the front app is and how many of its windows are on this display

Frames are (x, y, w, h) in Quartz points: the origin is the top left corner of the main display. The geometry (rect, again,
arrange, resized, zone) knows nothing about macOS and is tested as such; everything that touches it goes through `_mac`.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import dataclass

from mint.core import prefs

log = logging.getLogger("mint.tools.windows")

STEP = 30.0                 # points a press of "larger" / "smaller" changes a side by
SMALLEST = 0.25             # "smaller" stops at this part of the display
CLOSE = 12.0                # a window this near to a layout counts as being in it (terminals size by whole letters)
CASCADE = 32.0              # how far each window of a stack is from the one behind it
AX_WAIT = 1.0               # s an app may take to answer before it is left alone
MANY = 24                   # windows laid out at once, at most


@dataclass(frozen=True)
class Layout:
    key: str
    title: str
    group: str
    part: tuple | None = None       # (x, y, w, h) as parts of the display; None: worked out from the window
    short: str = ""                 # its shortcut until the user changes it
    spectacle: str = ""             # what Rectangle calls it with its other set of shortcuts (rectangle_settings)
    rectangle: str = ""             # Rectangle's name for it


_T = 1 / 3
LAYOUTS = (
    Layout("left_half", "Left half", "Halves", (0, 0, .5, 1), "ctrl+option+left", "option+cmd+left", "leftHalf"),
    Layout("right_half", "Right half", "Halves", (.5, 0, .5, 1), "ctrl+option+right", "option+cmd+right", "rightHalf"),
    Layout("top_half", "Top half", "Halves", (0, 0, 1, .5), "ctrl+option+up", "option+cmd+up", "topHalf"),
    Layout("bottom_half", "Bottom half", "Halves", (0, .5, 1, .5), "ctrl+option+down", "option+cmd+down", "bottomHalf"),
    Layout("center_half", "Centre half", "Halves", (.25, 0, .5, 1), rectangle="centerHalf"),
    Layout("top_left", "Top left", "Corners", (0, 0, .5, .5), "ctrl+option+u", "ctrl+cmd+left", "topLeft"),
    Layout("top_right", "Top right", "Corners", (.5, 0, .5, .5), "ctrl+option+i", "ctrl+cmd+right", "topRight"),
    Layout("bottom_left", "Bottom left", "Corners", (0, .5, .5, .5), "ctrl+option+j", "ctrl+shift+cmd+left", "bottomLeft"),
    Layout("bottom_right", "Bottom right", "Corners", (.5, .5, .5, .5), "ctrl+option+k", "ctrl+shift+cmd+right",
           "bottomRight"),
    Layout("left_third", "First third", "Thirds", (0, 0, _T, 1), "ctrl+option+d", rectangle="firstThird"),
    # (Rectangle has ⌃⌥F here: Mint's File actions wheel had that key first.)
    Layout("center_third", "Centre third", "Thirds", (_T, 0, _T, 1), "ctrl+option+s", rectangle="centerThird"),
    Layout("right_third", "Last third", "Thirds", (2 * _T, 0, _T, 1), "ctrl+option+g", rectangle="lastThird"),
    Layout("left_two_thirds", "First two thirds", "Thirds", (0, 0, 2 * _T, 1), "ctrl+option+e", rectangle="firstTwoThirds"),
    Layout("center_two_thirds", "Centre two thirds", "Thirds", (_T / 2, 0, 2 * _T, 1), "ctrl+option+r",
           rectangle="centerTwoThirds"),
    Layout("right_two_thirds", "Last two thirds", "Thirds", (_T, 0, 2 * _T, 1), "ctrl+option+t", rectangle="lastTwoThirds"),
    Layout("first_fourth", "First quarter", "Quarters", (0, 0, .25, 1), rectangle="firstFourth"),
    Layout("second_fourth", "Second quarter", "Quarters", (.25, 0, .25, 1), rectangle="secondFourth"),
    Layout("third_fourth", "Third quarter", "Quarters", (.5, 0, .25, 1), rectangle="thirdFourth"),
    Layout("last_fourth", "Last quarter", "Quarters", (.75, 0, .25, 1), rectangle="lastFourth"),
    Layout("first_three_fourths", "First three quarters", "Quarters", (0, 0, .75, 1), rectangle="firstThreeFourths"),
    Layout("last_three_fourths", "Last three quarters", "Quarters", (.25, 0, .75, 1), rectangle="lastThreeFourths"),
    Layout("top_left_sixth", "Top left sixth", "Sixths", (0, 0, _T, .5), rectangle="topLeftSixth"),
    Layout("top_center_sixth", "Top centre sixth", "Sixths", (_T, 0, _T, .5), rectangle="topCenterSixth"),
    Layout("top_right_sixth", "Top right sixth", "Sixths", (2 * _T, 0, _T, .5), rectangle="topRightSixth"),
    Layout("bottom_left_sixth", "Bottom left sixth", "Sixths", (0, .5, _T, .5), rectangle="bottomLeftSixth"),
    Layout("bottom_center_sixth", "Bottom centre sixth", "Sixths", (_T, .5, _T, .5), rectangle="bottomCenterSixth"),
    Layout("bottom_right_sixth", "Bottom right sixth", "Sixths", (2 * _T, .5, _T, .5), rectangle="bottomRightSixth"),
    Layout("maximize", "Maximise", "Size", (0, 0, 1, 1), "ctrl+option+return", "option+cmd+f", "maximize"),
    Layout("almost_maximize", "Almost maximise", "Size", (.05, .05, .9, .9), rectangle="almostMaximize"),
    Layout("maximize_height", "Full height", "Size", None, "ctrl+option+shift+up", "ctrl+option+shift+up", "maximizeHeight"),
    Layout("larger", "Larger", "Size", None, "ctrl+option+equal", "ctrl+option+shift+right", "larger"),
    Layout("smaller", "Smaller", "Size", None, "ctrl+option+minus", "ctrl+option+shift+left", "smaller"),
    Layout("center", "Centre", "Size", None, "ctrl+option+c", "option+cmd+c", "center"),
    Layout("restore", "Put it back", "Size", None, "ctrl+option+delete", "ctrl+option+delete", "restore"),
    Layout("move_left", "To the left edge", "Move", rectangle="moveLeft"),
    Layout("move_right", "To the right edge", "Move", rectangle="moveRight"),
    Layout("move_up", "To the top edge", "Move", rectangle="moveUp"),
    Layout("move_down", "To the bottom edge", "Move", rectangle="moveDown"),
    Layout("next_display", "Next display", "Move", None, "ctrl+option+cmd+right", "ctrl+option+cmd+right", "nextDisplay"),
    Layout("previous_display", "Previous display", "Move", None, "ctrl+option+cmd+left", "ctrl+option+cmd+left",
           "previousDisplay"),
    # Several windows at once: the front app's on this display, or every app's.
    Layout("app_grid", "Grid", "All windows of the app", rectangle="tileActiveApp"),
    Layout("app_columns", "Side by side", "All windows of the app"),
    Layout("app_rows", "One above the other", "All windows of the app"),
    Layout("app_main", "Big one and the rest", "All windows of the app"),
    Layout("app_stack", "Stack", "All windows of the app", rectangle="cascadeActiveApp"),
    Layout("all_grid", "Grid", "Every app's windows", rectangle="tileAll"),
    Layout("all_columns", "Side by side", "Every app's windows"),
    Layout("all_stack", "Stack", "Every app's windows", rectangle="cascadeAll"),
)
BY_KEY = {layout.key: layout for layout in LAYOUTS}
GROUPS = tuple(dict.fromkeys(layout.group for layout in LAYOUTS))
NAMES = {"left": "left_half", "right": "right_half", "top": "top_half", "bottom": "bottom_half", "max": "maximize",
         "maximise": "maximize", "full": "maximize", "centre": "center", "almost_maximise": "almost_maximize",
         "centre_third": "center_third", "centre_half": "center_half", "middle_third": "center_third",
         "first_third": "left_third", "last_third": "right_third", "first_two_thirds": "left_two_thirds",
         "last_two_thirds": "right_two_thirds", "undo": "restore", "other_display": "next_display", "bigger": "larger",
         "tile_app": "app_grid", "cascade_app": "app_stack", "app_cascade": "app_stack", "tile_all": "all_grid",
         "cascade_all": "all_stack", "all_cascade": "all_stack", "grid": "app_grid", "columns": "app_columns",
         "rows": "app_rows", "stack": "app_stack", "cascade": "app_stack"}


def named(words: str) -> str:
    """'Left', 'top-half', 'maximise' -> a layout's key, or ''."""
    key = str(words or "").strip().lower().replace(" ", "_").replace("-", "_")
    key = NAMES.get(key, key)
    return key if key in BY_KEY else ""


def many(key: str) -> bool:
    return key.startswith(("app_", "all_"))


def title(key: str) -> str:
    """A layout's name on its own, away from its group: "Grid" of the app's windows says whose."""
    layout = BY_KEY[key]
    return layout.title if not many(key) else f"{layout.title}, {layout.group[0].lower()}{layout.group[1:]}"


# --- geometry: nothing here knows about macOS --------------------------------------------------------------------------

def spaced(frame, area, gap: float):
    """`frame` with the space between windows taken off: a whole gap at the display's edges, half a gap inside (two
    neighbours make one)."""
    if gap <= 0:
        return tuple(float(v) for v in frame)
    x, y, w, h = frame
    ax, ay, aw, ah = area
    left = gap if x - ax < 1 else gap / 2
    top = gap if y - ay < 1 else gap / 2
    right = gap if ax + aw - (x + w) < 1 else gap / 2
    bottom = gap if ay + ah - (y + h) < 1 else gap / 2
    return x + left, y + top, max(40.0, w - left - right), max(40.0, h - top - bottom)


def of(part, area):
    x, y, w, h = part
    ax, ay, aw, ah = area
    return ax + x * aw, ay + y * ah, w * aw, h * ah


# On a display that stands upright: two columns, three rows (the two middle ones are the row between).
_UPRIGHT = {"top_left_sixth": (0, 0), "top_center_sixth": (0, 1), "bottom_left_sixth": (0, 2),
            "top_right_sixth": (1, 0), "bottom_center_sixth": (1, 1), "bottom_right_sixth": (1, 2)}


def _part(key: str, area) -> tuple | None:
    """A layout's part of the display. On a display that stands upright, thirds and quarters go from top to bottom."""
    layout = BY_KEY[key]
    if key in _UPRIGHT and area[3] > area[2]:
        column, row = _UPRIGHT[key]
        return column / 2, row * _T, .5, _T
    if layout.part is not None and area[3] > area[2] and layout.group in ("Thirds", "Quarters"):
        x, y, w, h = layout.part
        return y, x, h, w
    return layout.part


def near(one, other, slack: float = CLOSE) -> bool:
    return all(abs(a - b) <= slack for a, b in zip(one, other))


def inside(frame, area):
    """`frame`, moved (and if it must be, made smaller) so that all of it is on `area`."""
    x, y, w, h = frame
    ax, ay, aw, ah = area
    w, h = min(w, aw), min(h, ah)
    return min(max(x, ax), ax + aw - w), min(max(y, ay), ay + ah - h), w, h


def resized(frame, area, by: float):
    """Larger or smaller around its middle. An edge that touches the display's stays there while another can move."""
    x, y, w, h = frame
    ax, ay, aw, ah = area

    def side(at, size, start, room):
        low, high = at - start <= CLOSE, start + room - (at + size) <= CLOSE
        new = min(room, max(min(size, room * SMALLEST), size + by))
        change = new - size
        if low and not high:
            return start, new
        if high and not low:
            return start + room - new, new
        return at - change / 2, new
    x, w = side(x, w, ax, aw)
    y, h = side(y, h, ay, ah)
    return inside((x, y, w, h), area)


def to_display(frame, old, new, gap: float = 0.0):
    """The same place on another display: a window that filled its part fills it there, one that didn't keeps its size."""
    x, y, w, h = frame
    ox, oy, ow, oh = old
    nx, ny, nw, nh = new
    for layout in LAYOUTS:                        # in a layout here: the same layout there
        if layout.part is not None and near(frame, rect(layout.key, None, old, gap)):
            return rect(layout.key, None, new, gap)
    mid_x, mid_y = (x + w / 2 - ox) / max(1.0, ow), (y + h / 2 - oy) / max(1.0, oh)
    return inside((nx + mid_x * nw - w / 2, ny + mid_y * nh - h / 2, w, h), new)


def rect(key: str, frame, area, gap: float = 0.0):
    """Where the layout `key` puts a window that is at `frame`, on a display whose free part is `area`. None: not a place
    on this display (another display, restore)."""
    part = _part(key, area)
    if part is not None:
        if key == "almost_maximize":
            return of(part, area)
        return spaced(of(part, area), area, gap)
    x, y, w, h = frame
    ax, ay, aw, ah = area
    if key == "center":
        x, y, w, h = inside(frame, area)
        return ax + (aw - w) / 2, ay + (ah - h) / 2, w, h
    if key == "maximize_height":
        return inside((x, ay + gap, w, ah - 2 * gap), area)
    if key in ("larger", "smaller"):
        return resized(frame, area, STEP if key == "larger" else -STEP)
    if key in ("move_left", "move_right", "move_up", "move_down"):
        x, y, w, h = inside(frame, area)
        return {"move_left": (ax + gap, y, w, h), "move_right": (ax + aw - w - gap, y, w, h),
                "move_up": (x, ay + gap, w, h), "move_down": (x, ay + ah - h - gap, w, h)}[key]
    return None


# What a layout becomes when it is asked for again while the window is in it.
_SIZES = {"left_half": ("left_half", "left_two_thirds", "left_third"),
          "right_half": ("right_half", "right_two_thirds", "right_third"),
          "top_half": ((0, 0, 1, .5), (0, 0, 1, 2 * _T), (0, 0, 1, _T)),
          "bottom_half": ((0, .5, 1, .5), (0, _T, 1, 2 * _T), (0, 2 * _T, 1, _T)),
          "top_left": ((0, 0, .5, .5), (0, 0, 2 * _T, .5), (0, 0, _T, .5)),
          "top_right": ((.5, 0, .5, .5), (_T, 0, 2 * _T, .5), (2 * _T, 0, _T, .5)),
          "bottom_left": ((0, .5, .5, .5), (0, .5, 2 * _T, .5), (0, .5, _T, .5)),
          "bottom_right": ((.5, .5, .5, .5), (_T, .5, 2 * _T, .5), (2 * _T, .5, _T, .5))}
_TURNS = (("left_third", "center_third", "right_third"), ("first_fourth", "second_fourth", "third_fourth", "last_fourth"))
OPPOSITE = {"left_half": ("right_half", -1), "right_half": ("left_half", 1)}     # on the display that way
REPEATS = ("size", "display", "none")


def again(key: str, times: int, area, gap: float = 0.0):
    """The frame for pressing `key` for the (times + 1)th time in a row: a half goes on to two thirds and a third, a third to
    the next third. times 0 is the layout itself."""
    turn = next((t for t in _TURNS if key in t), None)
    if turn is not None:
        return rect(turn[(turn.index(key) + times) % len(turn)], (0, 0, 0, 0), area, gap)
    steps = _SIZES.get(key)
    if steps is None or not times:
        return rect(key, (0, 0, 0, 0), area, gap)
    step = steps[times % len(steps)]
    # (On an upright display a "third" is a band across it: a left half still gets narrower there.)
    part = BY_KEY[step].part if isinstance(step, str) else step
    return spaced(of(part, area), area, gap)


def arrange(kind: str, count: int, area, gap: float = 0.0) -> list:
    """Frames for `count` windows on one display: grid, columns, rows, main (a big one and the rest) or stack."""
    if count <= 0:
        return []
    if count == 1 and kind != "stack":
        return [spaced(of((0, 0, 1, 1), area), area, gap)]
    wide = area[2] >= area[3]
    if kind == "stack":
        ax, ay, aw, ah = area
        step = min(CASCADE, (min(aw, ah) * 0.4) / max(1, count - 1)) if count > 1 else 0.0
        w, h = aw * 0.95 - step * (count - 1) - 2 * gap, ah * 0.95 - step * (count - 1) - 2 * gap
        # the first window is the one in front: the last step, lowest and to the right
        return [(ax + gap + step * (count - 1 - n), ay + gap + step * (count - 1 - n), w, h) for n in range(count)]
    if kind == "columns":
        parts = [(n / count, 0, 1 / count, 1) for n in range(count)]
    elif kind == "rows":
        parts = [(0, n / count, 1, 1 / count) for n in range(count)]
    elif kind == "main":
        rest = count - 1
        parts = [(0, 0, .6, 1)] + [(.6, n / rest, .4, 1 / rest) for n in range(rest)] if wide else \
            [(0, 0, 1, .6)] + [(n / rest, .6, 1 / rest, .4) for n in range(rest)]
    else:
        cols = math.ceil(math.sqrt(count))
        rows = math.ceil(count / cols)
        if not wide:
            cols, rows = rows, cols
        parts = []
        for r in range(rows):                     # a last row with fewer windows shares its width
            here = min(cols, count - r * cols)
            parts += [(c / here, r / rows, 1 / here, 1 / rows) for c in range(here)]
    return [spaced(of(part, area), area, gap) for part in parts]


CORNER, SHORT, EDGE = 20.0, 145.0, 5.0      # points: a corner, the end of a side, how near the pointer must be


def zone(point, screen, before: str = "") -> str:
    """The layout for a window let go with the pointer at `point`, on a display whose whole frame is `screen`; '' away
    from its edges. `before`: the layout shown now (along the bottom, from one third to the next makes two)."""
    x, y = point[0] - screen[0], point[1] - screen[1]
    w, h = screen[2], screen[3]
    if not (-1 <= x <= w + 1 and -1 <= y <= h + 1):
        return ""
    left, right, top, bottom = x <= EDGE, x >= w - EDGE, y <= EDGE, y >= h - EDGE
    if not (left or right or top or bottom):
        return ""
    if x <= CORNER and y <= CORNER:
        return "top_left"
    if x >= w - CORNER and y <= CORNER:
        return "top_right"
    if x <= CORNER and y >= h - CORNER:
        return "bottom_left"
    if x >= w - CORNER and y >= h - CORNER:
        return "bottom_right"
    if left or right:
        return "top_half" if y <= SHORT else "bottom_half" if y >= h - SHORT else "left_half" if left else "right_half"
    if top:
        return "maximize"
    if h > w:
        return "left_half" if x < w / 2 else "right_half"
    if x < w / 3:
        return "left_third"
    if x > 2 * w / 3:
        return "right_third"
    return "left_two_thirds" if before in ("left_third", "left_two_thirds") else \
        "right_two_thirds" if before in ("right_third", "right_two_thirds") else "center_third"


def overlap(one, other) -> float:
    w = min(one[0] + one[2], other[0] + other[2]) - max(one[0], other[0])
    h = min(one[1] + one[3], other[1] + other[3]) - max(one[1], other[1])
    return w * h if w > 0 and h > 0 else 0.0


# --- the Mac ----------------------------------------------------------------------------------------------------------

@dataclass
class Display:
    whole: tuple                    # its frame, with the menu bar and the Dock
    free: tuple                     # what windows may use


@dataclass
class Window:
    element: object
    wid: int                        # the window server's number; 0 unknown
    pid: int
    app: str
    title: str
    frame: tuple


class Mac:
    """Everything asked of macOS, in one place (the tests put a fake here)."""

    def trusted(self) -> bool:
        import ApplicationServices as AX
        return bool(AX.AXIsProcessTrusted())

    def displays(self) -> list[Display]:
        """Left to right."""
        import AppKit
        screens = list(AppKit.NSScreen.screens() or [])
        if not screens:
            return []
        top = screens[0].frame().size.height           # (Cocoa counts up from the main display's bottom)

        def flip(r):
            return (float(r.origin.x), float(top - r.origin.y - r.size.height), float(r.size.width), float(r.size.height))
        found = [Display(flip(s.frame()), flip(s.visibleFrame())) for s in screens]
        return sorted(found, key=lambda d: (d.whole[0], d.whole[1]))

    def app(self, name: str = "", pid: int = 0):
        """(pid, name) of the running app called `name`, of `pid`, or of the front one; None without it."""
        import AppKit
        space = AppKit.NSWorkspace.sharedWorkspace()
        if pid:
            app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        elif name:
            app = next((a for a in space.runningApplications() if str(a.localizedName() or "") == name), None)
        else:
            app = space.frontmostApplication()
        return (int(app.processIdentifier()), str(app.localizedName() or "")) if app is not None else None

    def _element(self, pid: int):
        import ApplicationServices as AX
        element = AX.AXUIElementCreateApplication(pid)
        AX.AXUIElementSetMessagingTimeout(element, AX_WAIT)
        return element

    def _window(self, element, pid: int, name: str) -> Window | None:
        import ApplicationServices as AX

        from mint.screen import axkit
        AX.AXUIElementSetMessagingTimeout(element, AX_WAIT)
        frame = axkit.frame(element)
        if frame is None:
            return None
        return Window(element, axkit.window_id(element) or 0, pid, name, str(axkit.attr(element, "AXTitle") or ""),
                      tuple(float(v) for v in frame))

    def focused(self, pid: int, name: str = "") -> Window | None:
        """The app's window in use; else its main one, else its first ordinary one."""
        from mint.screen import axkit
        app = self._element(pid)
        for attribute in ("AXFocusedWindow", "AXMainWindow"):
            element = axkit.attr(app, attribute)
            if element is not None and axkit.attr(element, "AXRole") == "AXWindow":
                window = self._window(element, pid, name)
                if window is not None:
                    return window
        return next(iter(self.windows(pid, name)), None)

    def windows(self, pid: int, name: str = "") -> list[Window]:
        """The app's ordinary windows (no panels, dialogs, minimised or full screen ones)."""
        from mint.screen import axkit
        found = []
        for element in axkit.attr(self._element(pid), "AXWindows") or ():
            if axkit.attr(element, "AXRole") != "AXWindow" or axkit.attr(element, "AXSubrole") != "AXStandardWindow" \
                    or axkit.attr(element, "AXMinimized") or axkit.attr(element, "AXFullScreen"):
                continue
            window = self._window(element, pid, name)
            if window is not None:
                found.append(window)
        return found

    def on_screen(self) -> list[tuple]:
        """(window number, pid, frame) of the ordinary windows on this Space, front to back."""
        import Quartz
        rows = Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID)
        found = []
        for row in rows or ():
            b = row.get("kCGWindowBounds")
            if row.get("kCGWindowLayer", 0) != 0 or not b or float(row.get("kCGWindowAlpha", 1.0)) < 0.05:
                continue
            found.append((int(row["kCGWindowNumber"]), int(row.get("kCGWindowOwnerPID", 0)),
                          (float(b["X"]), float(b["Y"]), float(b["Width"]), float(b["Height"]))))
        return found

    def frame_of(self, wid: int) -> tuple | None:
        import Quartz
        rows = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionIncludingWindow, int(wid))
        b = rows[0].get("kCGWindowBounds") if rows else None
        return (float(b["X"]), float(b["Y"]), float(b["Width"]), float(b["Height"])) if b else None

    def by_id(self, pid: int, wid: int) -> Window | None:
        from mint.screen import axkit
        for element in axkit.attr(self._element(pid), "AXWindows") or ():
            if axkit.window_id(element) == wid:
                app = self.app(pid=pid)
                return self._window(element, pid, app[1] if app else "")
        return None

    def full_screen(self, window: Window) -> bool:
        from mint.screen import axkit
        return bool(axkit.attr(window.element, "AXFullScreen"))

    def put(self, window: Window, frame, area=None) -> tuple:
        """Move and size a window -> where it is now. One that can't take the size stays inside `area` (a window of a fixed
        size goes to the middle of `frame`)."""
        import ApplicationServices as AX
        import Quartz

        from mint.screen import axkit
        app = self._element(window.pid)
        # Chromium and Electron animate each step while this is on: the size then lands on the old place.
        slow = bool(axkit.attr(app, "AXEnhancedUserInterface"))
        if slow:
            AX.AXUIElementSetAttributeValue(app, "AXEnhancedUserInterface", False)

        def move(x, y):
            AX.AXUIElementSetAttributeValue(window.element, "AXPosition",
                                            AX.AXValueCreate(AX.kAXValueCGPointType, Quartz.CGPoint(x, y)))

        def size(w, h):
            AX.AXUIElementSetAttributeValue(window.element, "AXSize",
                                            AX.AXValueCreate(AX.kAXValueCGSizeType, Quartz.CGSize(w, h)))
        try:
            x, y, w, h = frame
            err, can = AX.AXUIElementIsAttributeSettable(window.element, "AXSize", None)
            if err == 0 and not can:
                now = axkit.frame(window.element) or window.frame
                spot = (x + (w - now[2]) / 2, y + (h - now[3]) / 2, now[2], now[3])
                move(*(inside(spot, area) if area else spot)[:2])
                return axkit.frame(window.element) or window.frame
            # Size, place, size again: a window is kept to the display it is on while it is sized, so the first may fall short.
            size(w, h)
            move(x, y)
            size(w, h)
            now = axkit.frame(window.element) or window.frame    # (no answer: not said to have moved)
            if area and (now[2] > w + 1 or now[3] > h + 1):      # it has a smallest size: keep it on the display
                spot = inside(now, area)
                if not near(spot[:2], now[:2], 1):
                    move(*spot[:2])
                    now = axkit.frame(window.element) or spot
            return now
        finally:
            if slow:
                AX.AXUIElementSetAttributeValue(app, "AXEnhancedUserInterface", True)

    def raise_all(self, pid: int) -> None:
        """Bring all the app's windows forward."""
        import AppKit
        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if app is not None:
            app.activateWithOptions_(AppKit.NSApplicationActivateAllWindows | AppKit.NSApplicationActivateIgnoringOtherApps)


_mac = Mac()


# --- doing it ---------------------------------------------------------------------------------------------------------

@dataclass
class _Past:
    before: tuple               # where the window was before Mint first moved it
    after: tuple                # where Mint put it
    key: str = ""
    times: int = 0              # how often in a row the same layout was asked for
    asked: tuple = (0, 0)       # the size asked for then (an app may have a smallest or a largest one)
    dropped: bool = False       # it was dragged there: at an edge, or on the notch


_past: dict[int, _Past] = {}    # window number -> _Past (this process; Mint Lite's is the one that counts)
_busy = threading.Lock()        # one layout at a time
SEVERAL_TIME = 6.0              # s for all windows together
NO_ACCESS = "FAILED: Mint needs Accessibility to move windows: System Settings > Privacy & Security > Accessibility > Hey Mint."


def gap() -> float:
    try:
        return max(0.0, min(60.0, float(prefs.get("window_gap") or 0)))
    except (TypeError, ValueError):
        return 0.0


def repeat() -> str:
    value = prefs.get("window_repeat")
    return value if value in REPEATS else "size"


def display_of(frame, displays: list[Display]) -> Display:
    """The display most of the window is on; the nearest one for a window that is on none."""
    best = max(displays, key=lambda d: overlap(frame, d.whole))
    if overlap(frame, best.whole) > 0:
        return best
    x, y = frame[0] + frame[2] / 2, frame[1] + frame[3] / 2
    return min(displays, key=lambda d: math.hypot(d.whole[0] + d.whole[2] / 2 - x, d.whole[1] + d.whole[3] / 2 - y))


def _step(window: Window, frame) -> dict:
    """The undo step that puts it back there (undo.py: window_frame)."""
    return {"kind": "window_frame", "app": window.app, "title": window.title, "wid": window.wid, "pid": window.pid,
            "x": frame[0], "y": frame[1], "w": frame[2], "h": frame[3]}


def _failed(said: str) -> dict:
    return {"ok": False, "said": f"FAILED: {said}" if not said.startswith("FAILED") else said, "before": []}


def _remember(window: Window, now, key: str, times: int, target, start=None) -> None:
    """`start`: where it was when a drag began (it has been dragged to an edge since: that is no place to go back to)."""
    if not window.wid:
        return
    past = _past.get(window.wid)
    # (a drag is first seen a little after it began: the window may be some points away from its place by then)
    at = start or window.frame
    kept = past is not None and near(at[2:], past.after[2:], 2) and near(at[:2], past.after[:2], 40 if start else 2)
    _past.pop(window.wid, None)                   # (put last: the oldest are dropped first)
    _past[window.wid] = _Past(past.before if kept else tuple(start or window.frame), tuple(now), key, times,
                              tuple(target[2:]), start is not None)
    while len(_past) > 300:
        _past.pop(next(iter(_past)))


def size_before(wid: int, frame) -> tuple | None:
    """For a window dragged out of a layout: the size it had before, while it still has the size Mint gave it."""
    past = _past.get(wid)
    if past is None or not near(past.after[2:], frame[2:], 2) or near(past.before[2:], frame[2:], 2):
        return None
    return past.before[2:]


def was_dropped(wid: int) -> bool:
    """Was the window dragged to the place it has, not put there by a shortcut or a click?"""
    past = _past.get(wid)
    return past is not None and past.dropped


def unsnap(pid: int, wid: int, point) -> None:
    """A window is being dragged out of the place Mint gave it: its old size again, still under the pointer."""
    with _busy:
        window = _mac.by_id(pid, wid)
        size = size_before(wid, window.frame) if window is not None else None
        if size is None:
            return
        x, y, w, h = window.frame
        part = min(1.0, max(0.0, (point[0] - x) / max(1.0, w)))
        _mac.put(window, (point[0] - part * size[0], y, *size))


def forget(wid: int) -> None:
    _past.pop(wid, None)


def act(key: str, app: str = "", pid: int = 0, wid: int = 0, display: Display | None = None, start=None,
        cycle: bool = True) -> dict:
    """Lay out one window (the front one; `app`'s; window `wid` of `pid`) or several. `display`, `start`: a window let go
    at the edge of that display, and where it was before the drag. `cycle`: the same layout again goes on to the next size
    or display (window_repeat); not when it was said by name, which means that place."""
    if key not in BY_KEY:
        return _failed(f"unknown layout '{key}'.")
    with _busy:
        if not _mac.trusted():
            return _failed(NO_ACCESS)
        displays = _mac.displays()
        if not displays:
            return _failed("no display.")
        if key.startswith("all_"):
            return _several(key, displays, None)
        owner = _mac.app(app, pid)
        if owner is None:
            return _failed(f"{app or 'the app'} is not running.")
        if key.startswith("app_"):
            return _several(key, displays, owner)
        window = _mac.by_id(owner[0], wid) if wid else _mac.focused(*owner)
        if window is None:
            return _failed(f"{owner[1] or 'the app in front'} has no window to move.")
        if _mac.full_screen(window):
            return _failed(f"{owner[1]} is in full screen. Leave full screen first.")
        return _one(key, window, displays, display, start, cycle)


def _refused(window: Window, target, now, key: str, area) -> bool:
    """The app kept the window where it was, and that is not as near to `target` as its size lets it be."""
    if not near(now, window.frame, 1) or near(target, window.frame, CLOSE):
        return False
    x, y, w, h = target
    in_place = any(near(now[:2], inside((*spot, *now[2:]), area)[:2], CLOSE)        # (one of a fixed size goes to the middle)
                   for spot in ((x, y), (x + (w - now[2]) / 2, y + (h - now[3]) / 2)))
    past = _past.get(window.wid) if window.wid else None
    # (asked again: it is as near as last time, but only a size it was asked for before can be known to be out of its reach)
    same = past is not None and past.key == key and near(past.after, window.frame, 2) and \
        w <= past.asked[0] + CLOSE and h <= past.asked[1] + CLOSE
    return not (in_place and (same or (now[2] >= w - CLOSE and now[3] >= h - CLOSE)))


def _called(key: str, times: int) -> str:
    """The name of what the (times + 1)th press in a row did."""
    turn = next((t for t in _TURNS if key in t), None)
    if turn is not None:
        return BY_KEY[turn[(turn.index(key) + times) % len(turn)]].title.lower()
    steps = _SIZES.get(key)
    step = steps[times % len(steps)] if steps else key
    if isinstance(step, str):
        return BY_KEY[step].title.lower()
    return BY_KEY[key].title.lower() + ("", ", two thirds", ", a third")[times % len(steps)]


def _one(key: str, window: Window, displays: list[Display], display: Display | None, start, cycle: bool = True) -> dict:
    space, frame = gap(), window.frame
    here = display or display_of(frame, displays)
    past, times = _past.get(window.wid) if window.wid else None, 0
    layout = BY_KEY[key]
    if key == "restore":
        if past is None:
            return _failed("Mint hasn't moved this window, so there is nothing to put back.")
        now = _mac.put(window, past.before, None)
        if near(now, frame, 1) and not near(past.before, frame, CLOSE):
            return _failed(f"{window.app} didn't let Mint move its window.")
        forget(window.wid)
        return {"ok": True, "said": f"{window.app} is back where it was.", "before": [_step(window, frame)]}
    if key in ("next_display", "previous_display"):
        if len(displays) < 2:
            return _failed("there is only one display.")
        there = displays[(displays.index(here) + (1 if key == "next_display" else -1)) % len(displays)]
        target, area = to_display(frame, here.free, there.free, space), there.free
    else:
        same = start is None and past is not None and past.key == key and near(frame, past.after)
        area = here.free
        if cycle and same and layout.part is not None and repeat() != "none":
            times = past.times + 1
            if repeat() == "display" and key in OPPOSITE:
                other, way = OPPOSITE[key]
                at = displays.index(here) + way
                times = 0
                if 0 <= at < len(displays):          # left again goes on to the right half of the display on the left
                    area, key = displays[at].free, other
            elif repeat() == "display" and not any(key in t for t in _TURNS):
                times = 0
        target = again(key, times, area, space) if layout.part is not None else rect(key, frame, area, space)
    now = _mac.put(window, target, area)
    if _refused(window, target, now, key, area):
        for more in (1, 2) if times else ():         # a window with a largest size: the next step it can do
            target = again(key, times + more, area, space)
            now = _mac.put(window, target, area)
            if not near(now, frame, 1):
                times += more
                break
        else:
            return _failed(f"{window.app} didn't let Mint move its window.")
    _remember(window, now, key, times, target, start)
    return {"ok": True, "said": f"{window.app}: {_called(key, times)}.", "before": [_step(window, start or frame)],
            "wid": window.wid}


def _several(key: str, displays: list[Display], owner) -> dict:
    kind = key.partition("_")[2]
    rows = _mac.on_screen()
    order = {wid: n for n, (wid, _, _) in enumerate(rows)}       # front to back, this Space only
    if owner is not None:
        focus = _mac.focused(*owner)
        found = _mac.windows(*owner)
        who = owner[1]
    else:
        front = _mac.app()
        focus = _mac.focused(*front) if front else None
        found = []
        for pid in dict.fromkeys(pid for _, pid, _ in rows):
            app = _mac.app(pid=pid)
            if app is not None:
                found += _mac.windows(*app)
        who = "Every app"
    found = [w for w in found if w.wid in order]
    if not found:
        return _failed(f"{who} has no windows open here." if owner else "no windows are open here.")
    if focus is not None and any(w.wid == focus.wid for w in found):
        here = display_of(focus.frame, displays)
    else:
        found.sort(key=lambda w: order[w.wid])
        focus, here = None, display_of(found[0].frame, displays)
    found = [w for w in found if display_of(w.frame, displays) == here]
    # The window in use first, the rest by age (their numbers), so that asking again changes nothing.
    first = focus.wid if focus is not None else found[0].wid
    found.sort(key=lambda w: (w.wid != first, order[w.wid] if kind == "stack" else w.wid))
    left_out, found = len(found[MANY:]), found[:MANY]
    if owner is not None:
        _mac.raise_all(owner[0])
    before, stuck, began = [], 0, time.monotonic()
    for done, (window, target) in enumerate(zip(found, arrange(kind, len(found), here.free, gap()))):
        if time.monotonic() - began > SEVERAL_TIME:   # (an app that hangs answers each question after a second)
            left_out, found = left_out + len(found) - done, found[:done]
            break
        now = _mac.put(window, target, here.free)
        if _refused(window, target, now, key, here.free):
            stuck += 1
            continue
        _remember(window, now, key, 0, target)
        before.append(_step(window, window.frame))
    if stuck == len(found):
        return _failed(f"{who} didn't let Mint move its windows.")
    count = f"{len(found)} window{'s' if len(found) != 1 else ''}"
    said = f"{who}: {count}, {BY_KEY[key].title.lower()}."
    if stuck:
        said += f" {stuck} didn't move."
    if left_out:
        said += f" {left_out} more stayed where they were."
    return {"ok": True, "said": said, "before": before}


def front() -> dict:
    """{"app", "pid", "title", "count"}: the app in front, its window and how many of its windows a layout for all would take."""
    app = _mac.app()
    if app is None or not _mac.trusted():
        return {"app": "", "pid": 0, "title": "", "count": 0}
    window = _mac.focused(*app)
    here = {wid for wid, pid, _ in _mac.on_screen() if pid == app[0]}
    displays = _mac.displays()
    count = 0
    if window is not None and displays:
        home = display_of(window.frame, displays)
        count = sum(1 for w in _mac.windows(*app) if w.wid in here and display_of(w.frame, displays) == home)
    return {"app": app[1], "pid": app[0], "title": window.title if window is not None else "", "count": count}


# --- from any process -------------------------------------------------------------------------------------------------

LITE_WAIT = 12.0                    # (longer than SEVERAL_TIME and a slow window)


def dropped(drop) -> dict:
    """What act() needs for a window that was dragged and let go, from do()'s `drop` (it came through Lite's socket). {}: none, or
    not a drop at all."""
    try:
        whole, free = (tuple(float(v) for v in part) for part in drop["display"])
        start = tuple(float(v) for v in drop["start"])
        if (len(whole), len(free), len(start)) != (4, 4, 4):
            return {}
        return {"pid": int(drop["pid"]), "wid": int(drop["wid"]), "display": Display(whole, free), "start": start}
    except (KeyError, TypeError, ValueError):
        return {}


def do(key: str, app: str = "", undo: bool = True, cycle: bool = True, drop: dict | None = None) -> str:
    """Lay out windows and note how to undo it. Mint Lite does it when it is there: it remembers what its shortcuts did.
    drop: a window that was let go on this layout: {"pid", "wid", "display": (whole, free), "start": its frame before the drag}."""
    from mint.app import lite_client
    done = None
    if drop is not None and not dropped(drop):
        return "FAILED: that window can't be found any more."
    if lite_client.owns("windows"):
        answer = lite_client.request("window", LITE_WAIT, key=key, app=app, cycle=cycle, **({"drop": drop} if drop else {}))
        if "said" in answer:
            done = answer
        elif not str(answer.get("error", "")).startswith(("FileNotFoundError", "ConnectionRefusedError")):
            log.warning("window layout through Mint Lite: %s", answer.get("error"))
            return "FAILED: the window didn't answer in time."      # (it may still move: never do it twice)
    if done is None:
        done = act(key, app, cycle=cycle, **dropped(drop))
    if done.get("ok") and undo and done.get("before"):
        from mint.tools import undo as journal
        with journal.together("window", str(done["said"]).rstrip(".")):
            for step in done["before"]:
                journal.record("window", str(done["said"]), step)
    return str(done.get("said") or "FAILED: nothing happened.")


# --- coming from Rectangle --------------------------------------------------------------------------------------------

RECTANGLE = "com.knollsoft.Rectangle"
OTHERS = (RECTANGLE,)               # apps that hold the same shortcuts: Mint's stay off while one of them runs


def rectangle_runs() -> bool:
    import AppKit
    return any(AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(ident) for ident in OTHERS)


def quit_rectangle() -> None:
    import AppKit
    for ident in OTHERS:
        for app in AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(ident) or ():
            app.terminate()


_FLAGS = ((1 << 18, "ctrl"), (1 << 19, "option"), (1 << 17, "shift"), (1 << 20, "cmd"))


def rectangle_settings(read=None) -> dict | None:
    """What the user set in Rectangle, as Mint's settings; None when Rectangle was never used on this Mac. `read(name)`:
    one of Rectangle's settings (the tests)."""
    if read is None:
        import CoreFoundation
        CoreFoundation.CFPreferencesAppSynchronize(RECTANGLE)

        def read(name):
            return CoreFoundation.CFPreferencesCopyAppValue(name, RECTANGLE)
    if read("SUHasLaunchedBefore") is None and read("lastVersion") is None:
        return None
    from mint.tools.fastinput import KEYS
    letters = {code: name for name, code in reversed(KEYS.items())}
    keys = {}
    other_set = not read("alternateDefaultShortcuts")
    for layout in LAYOUTS:
        if not layout.rectangle:
            continue
        if other_set:
            keys[layout.key] = layout.spectacle
        own = read(layout.rectangle)
        if own is None:
            continue
        try:
            code, flags = int(own.get("keyCode", -1)), int(own.get("modifierFlags", 0))
        except (AttributeError, TypeError, ValueError):
            continue
        # (Rectangle keeps an emptied shortcut as an empty entry.)
        keys[layout.key] = "+".join([name for bit, name in _FLAGS if flags & bit] + [letters[code]]) if code in letters else ""
    try:
        mode, space = int(read("subsequentExecutionMode") or 0), float(read("gapSize") or 0)
    except (TypeError, ValueError):
        mode, space = 0, 0.0
    snapping = read("windowSnapping")             # 0 not set (on), 1 on, 2 off
    return {"window_keys_on": True, "window_drag": snapping != 2, "window_keys": keys, "window_gap": round(max(0.0, min(60.0, space))),
            "window_repeat": {0: "size", 1: "display", 2: "none", 3: "display"}.get(mode, "size")}


def take_over() -> dict | None:
    """Once: someone who has Rectangle gets the same shortcuts in Mint (they start working when Rectangle quits). -> what was
    taken over, None for nothing. "window_drag" is left to the caller (set_drag: it runs commands, off the main thread)."""
    if prefs.get("window_rectangle_seen") or prefs.is_set("window_keys_on"):
        return None
    found = rectangle_settings()
    if found is None:
        return None
    for key, value in found.items():
        if key != "window_drag":
            prefs.set(key, value)
    prefs.set("window_rectangle_seen", True)
    return found


# --- macOS's own dragging to an edge ----------------------------------------------------------------------------------

TILING = ("EnableTilingByEdgeDrag", "EnableTopTilingByEdgeDrag")


def mac_tiling() -> list:
    """The parts of macOS's own layout of a window dragged to an edge that are on (System Settings ▸ Desktop & Dock)."""
    from mint.tools import switches
    return [key for key in TILING if switches._pref(switches.WINDOWS, key, True)]


def set_drag(on: bool) -> None:
    """Settings: Mint's dragging to an edge on or off. macOS's own steps aside meanwhile (two sheets, and both would move
    the window), and what was on of it comes back with the switch. When macOS refuses, everything is as it was."""
    from mint.tools import switches

    def write(keys, value: bool) -> None:
        done = []
        try:
            for key in keys:
                switches._write(switches.WINDOWS, key, value)
                done.append(key)
        except Exception:
            for key in done:
                try:
                    switches._write(switches.WINDOWS, key, not value)
                except Exception:
                    log.warning("macOS's own dragging: %s stays changed", key, exc_info=True)
            raise
    kept = prefs.get("window_mac_tiling")
    kept = [key for key in TILING if key in kept] if isinstance(kept, list) else []
    if on:
        was_on = mac_tiling()
        if was_on:
            prefs.set("window_mac_tiling", [key for key in TILING if key in kept or key in was_on])
            try:
                write(was_on, False)
            except Exception:
                prefs.set("window_mac_tiling", kept)
                raise
    elif kept:
        write(kept, True)
        prefs.set("window_mac_tiling", [])
    prefs.set("window_drag", bool(on))


_drag = {"on": False}
_drag_lock = threading.Lock()


def want_drag(on: bool, failed=None) -> None:
    """The switch: set_drag on a thread, one at a time, and the last click is what stays. failed(): it could not be done
    (on that thread)."""
    _drag["on"] = bool(on)

    def work() -> None:
        with _drag_lock:
            try:
                set_drag(_drag["on"])
            except Exception:
                log.warning("dragging to an edge", exc_info=True)
                if failed is not None:
                    failed()
    threading.Thread(target=work, daemon=True, name="window-drag").start()


# --- the shortcuts ----------------------------------------------------------------------------------------------------

def shortcut(key: str) -> str:
    """The layout's shortcut ("ctrl+option+left"), '' for none."""
    chosen = prefs.get("window_keys")
    value = chosen.get(key) if isinstance(chosen, dict) else None
    return value if isinstance(value, str) else BY_KEY[key].short


def set_shortcut(key: str, value: str) -> None:
    from mint.core import hotkeys
    chosen = prefs.get("window_keys")
    chosen = dict(chosen) if isinstance(chosen, dict) else {}
    if value:                                     # a shortcut has one job: it leaves the layout that had it
        for other in BY_KEY:
            if other != key and hotkeys.parse(shortcut(other)) == hotkeys.parse(value):    # (⌃⌥↩: "return" or "enter")
                chosen[other] = ""
    chosen[key] = value
    prefs.set("window_keys", chosen)


_pause = {"on": False}
_pause_lock = threading.Lock()


def pause_shortcuts(on: bool) -> None:
    """Settings waits for new keys (or is done): Mint Lite lets go of the window shortcuts meanwhile. Never waits; the last
    call wins, whatever thread gets there first."""
    _pause["on"] = bool(on)

    def tell() -> None:
        from mint.app import lite_client
        with _pause_lock:
            lite_client.request("windows_pause", 1.5, on=_pause["on"])
    threading.Thread(target=tell, daemon=True, name="window-keys-pause").start()


def clashes(value: str) -> str:
    """Mint's own shortcut that already uses these keys ("files"), or ''."""
    from mint.core import hotkeys, parts
    wanted = hotkeys.parse(value or "")
    if wanted is None:
        return ""
    for name, own in (prefs.get("shortcuts") or {}).items():
        part = {"files": "files", "files_all": "files", "clipboard": "clipboard", "dictate": "speech", "dictate_toggle": "speech"}.get(name)
        if own and hotkeys.parse(own) == wanted and (part is None or parts.on(part)):
            return name
    return ""
