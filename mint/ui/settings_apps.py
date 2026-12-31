# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ Mint apps: the parts of Mint that are small apps of their own (windows, switches, files, dictation, the
clipboard, meetings), and what each app says on the page (items). A click opens the app's own page. The page itself is drawn by
settings_apps_store.py; a featured app has a little scene that moves under the pointer.

A new one needs a line in APPS, its page in settings.PAGES, its version and words in core/own_apps.py, and a scene here (one
without gets its symbol). Each can be removed and installed again (core/parts.py): one that isn't there is in "Get
apps" with Install, and its page says what it does.

With them are the apps that were added (tools/mint_apps.py) and, in "Get apps", the ones that can be. Their pages are drawn from
what each says about itself (app_page): nothing in this file knows one by name, but for its scene."""

from __future__ import annotations

import AppKit
import objc
import Quartz

import functools
import threading
import time

from mint.core import hotkeys, own_apps, parts, prefs
from mint.tools import mint_apps
from mint.ui import settings as _sw
from mint.ui import settings_apps_find as find
from mint.ui import settings_apps_store as store
from mint.ui.settings_apps_find import Item

# (page key, what it does, in the order of the page)
APPS = (("windows", "Halves, corners, all windows at once"), ("switches", "Dark mode, keep awake, the Dock"),
        ("files", "Right-click a file for quick actions"), ("speech", "Talk, and it types where you are"),
        ("clipboard", "What you copied, to paste again"), ("meetings", "Notes from your calls"))
TILE_H, SCENE_H, GAP = 146.0, 88.0, 14.0             # (three rows fit the window)
STAGE = (120.0, 72.0)                    # the scene's own points, in the middle of its band
MOVE = 0.42                              # s
WATCHED = ("window_keys_on", "window_keys", "notch_switches", "notch_mode", "shortcuts", "meeting_auto_record", "mint_apps", "assistant_on", parts.PREF,
           *parts.SWITCHED.values())


def status(key: str) -> tuple:
    """(what the tile's corner says, is it on) - from the settings alone, so that the page is there at once."""
    keys = prefs.get("shortcuts") or {}
    if key == "windows":
        from mint.tools import windows
        if prefs.get("window_keys_on") and windows.rectangle_runs():
            return "Waits for Rectangle", False
        return ("⌃⌥ and arrows", True) if prefs.get("window_keys_on") and not prefs.get("window_keys") else \
            ("Shortcuts on", True) if prefs.get("window_keys_on") else ("Shortcuts off", False)
    if key == "switches" and not prefs.assistant():
        return "Rests", False                    # (it is part of the notch)
    if key == "switches":
        return ("Off", False) if not prefs.get("notch_switches") else \
            ("In the notch", True) if prefs.get("notch_mode") else ("Notch is off", False)
    if key in parts.SWITCHED and not parts.on(key):
        return "Off", False
    if key == "files":
        return (hotkeys.display(keys.get("files") or "") or "On", True)
    if key == "speech":
        words = hotkeys.display(keys.get("dictate") or "")
        other = hotkeys.display(keys.get("dictate_toggle") or "")
        return (f"Hold {words}", True) if words else (other, True) if other else ("No shortcut", False)
    if key == "clipboard":
        words = hotkeys.display(keys.get("clipboard") or "")
        return (words, True) if words else ("No shortcut", False)
    if key == "meetings":
        from mint.tools import meeting_needs
        if meeting_needs.missing():
            return "Needs setup", False
        return ("Records by itself", True) if prefs.get("meeting_auto_record") else ("Asks first", True)
    return "", True


# --- the scenes ---------------------------------------------------------------------------------------------------------

class Scene:
    """A few rounded shapes that have two places each: at rest, and under the pointer."""

    def __init__(self, stage) -> None:
        self.stage = stage
        self.moves: list = []                    # (layer, at rest, under the pointer): each (frame, colour, radius)
        self.lines: list = []                    # (layer, at rest, under the pointer, s after the pointer came): each (path, colour)
        self.blinks: list = []                   # eyes: they close once
        self.back = 0.0                          # when it is at rest again

    def add(self, frame, fill=(1, 1, 1, 0.9), radius: float = 3.0, to=None, to_fill=None, border=None, parent=None):
        layer = Quartz.CALayer.layer()
        if border:
            layer.setBorderColor_(Quartz.CGColorCreateSRGB(*border))
            layer.setBorderWidth_(1.5)
        (parent or self.stage).addSublayer_(layer)
        rest = (frame, fill, radius)
        self._place(layer, rest)
        if to is not None or to_fill is not None:
            self.moves.append((layer, rest, (to or frame, to_fill or fill, radius)))
        return layer

    def draw(self, path, color=(1, 1, 1, 0.95), width: float = 3.0, to=None, to_color=None, after: float = 0.0, parent=None):
        """A line with round ends. `to` has the same steps as `path`, so that one becomes the other."""
        layer = Quartz.CAShapeLayer.layer()
        layer.setFillColor_(None)
        layer.setLineWidth_(width)
        layer.setLineCap_(Quartz.kCALineCapRound)
        layer.setLineJoin_(Quartz.kCALineJoinRound)
        (parent or self.stage).addSublayer_(layer)
        rest = (path, color)
        self._trace(layer, rest)
        if to is not None or to_color is not None:
            self.lines.append((layer, rest, (to or path, to_color or color), after))
        return layer

    @staticmethod
    def _trace(layer, state) -> None:
        layer.setPath_(state[0])
        layer.setStrokeColor_(Quartz.CGColorCreateSRGB(*state[1]))

    @staticmethod
    def _place(layer, state) -> None:
        (x, y, w, h), fill, radius = state
        layer.setFrame_(Quartz.CGRectMake(x, y, w, h))
        layer.setCornerRadius_(min(radius, w / 2, h / 2))
        layer.setBackgroundColor_(Quartz.CGColorCreateSRGB(*fill))

    def settle(self) -> None:
        """As it is under the pointer, at once and without a screen: the picture of an icon (mac_icons.py)."""
        for layer, _rest, hover in self.moves:
            self._place(layer, hover)
        for layer, _rest, hover, _after in self.lines:
            self._trace(layer, hover)

    def again(self) -> None:
        """For a scene that is shown as it is in the end: from the start, once more."""
        from mint.ui import kinetics
        if kinetics.reduce_motion():
            return
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setDisableActions_(True)
        for layer, rest, _hover in self.moves:
            self._place(layer, rest)
        for layer, rest, _hover, _after in self.lines:
            self._trace(layer, rest)
        Quartz.CATransaction.commit()
        Quartz.CATransaction.flush()             # (or the move would start from where it ends)
        self.play(True)

    def play(self, on: bool, still: bool = False) -> None:
        """`still`: at once, as it is in the end (a picture on a page)."""
        from mint.ui import kinetics
        if kinetics.reduce_motion():
            return
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setAnimationDuration_(MOVE)
        Quartz.CATransaction.setAnimationTimingFunction_(
            Quartz.CAMediaTimingFunction.functionWithControlPoints____(0.3, 1.25, 0.5, 1.0))
        for layer, rest, hover in self.moves:
            self._place(layer, hover if on else rest)
        Quartz.CATransaction.commit()
        now = Quartz.CACurrentMediaTime()
        waits = on and now >= self.back          # (still on its way back: it turns round at once)
        self.back = now + MOVE if not on else 0.0
        for layer, rest, hover, after in self.lines:
            for key in () if still else ("path", "strokeColor"):      # (a path moves only when it is told to)
                seen = layer.presentationLayer() or layer
                go = Quartz.CABasicAnimation.animationWithKeyPath_(key)
                go.setFromValue_(seen.valueForKey_(key))
                go.setDuration_(MOVE * 0.7)
                go.setBeginTime_(now + (after if waits else 0.0))
                go.setFillMode_(Quartz.kCAFillModeBackwards)
                go.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithName_(Quartz.kCAMediaTimingFunctionEaseOut))
                layer.addAnimation_forKey_(go, key)
            Quartz.CATransaction.begin()
            Quartz.CATransaction.setDisableActions_(True)
            self._trace(layer, hover if on else rest)
            Quartz.CATransaction.commit()
        for layer in self.blinks:
            layer.removeAnimationForKey_("blink")      # (the pointer has gone again before it blinked)
            if not waits or still:
                continue
            shut = Quartz.CAKeyframeAnimation.animationWithKeyPath_("transform.scale.y")
            shut.setValues_([1.0, 0.12, 0.12, 1.0])
            shut.setKeyTimes_([0.0, 0.35, 0.6, 1.0])
            shut.setDuration_(0.26)
            shut.setBeginTime_(now + 0.3)
            layer.addAnimation_forKey_(shut, "blink")


WHITE, SOFT, FAINT = (1, 1, 1, 0.95), (1, 1, 1, 0.62), (1, 1, 1, 0.3)


def _ink(rgb, alpha: float = 0.55) -> tuple:
    return (*(c * 0.62 for c in rgb), alpha)


def _windows(scene: Scene, rgb) -> None:
    """Three windows lying about; then side by side."""
    scene.add((8, 2, 104, 68), (1, 1, 1, 0.16), 7, border=(1, 1, 1, 0.55))
    for rest, there, fill in (((20, 26, 48, 34), (62, 38, 45, 27), FAINT), ((52, 9, 46, 32), (62, 7, 45, 27), SOFT),
                              ((34, 18, 50, 36), (13, 7, 45, 58), WHITE)):
        window = scene.add(rest, fill, 4, to=there)
        for n in range(3):
            scene.add((4 + 5 * n, 4, 3, 3), _ink(rgb), 1.5, parent=window)


def _switches(scene: Scene, rgb) -> None:
    """Three switches; two of them flip."""
    for n, (on, after) in enumerate(((True, False), (False, True), (True, True))):
        track = scene.add((39, 2 + 25 * n, 42, 20), WHITE if on else FAINT, 10, to_fill=WHITE if after else FAINT)
        left, right = (3, 3, 14, 14), (25, 3, 14, 14)
        tint = (*rgb, 1.0)
        scene.add(right if on else left, tint if on else WHITE, 7, to=right if after else left,
                  to_fill=tint if after else WHITE, parent=track)


def _files(scene: Scene, rgb) -> None:
    """A page with the wheel around it, which opens."""
    import math
    for n in range(8):
        angle = math.pi * 2 * n / 8 - math.pi / 2
        fill = WHITE if n in (0, 3) else SOFT if n % 2 else FAINT
        spots = [(60 + r * math.cos(angle) - d / 2, 36 + r * math.sin(angle) - d / 2, d, d) for r, d in ((26, 8), (31, 10))]
        scene.add(spots[0], fill, 5, to=spots[1])
    page = scene.add((49, 21, 22, 30), WHITE, 3)
    for n, w in enumerate((14, 14, 9)):
        scene.add((4, 7 + 6 * n, w, 2.5), _ink(rgb), 1.2, parent=page)


def _speech(scene: Scene, rgb) -> None:
    """Sound, and the words it becomes."""
    for n, (low, high) in enumerate(zip((8, 16, 26, 14, 34, 20, 30, 14, 22, 12, 8), (14, 30, 12, 36, 18, 38, 14, 30, 12, 24, 14))):
        x = 24 + 6.8 * n
        scene.add((x, 24 - low / 2, 4, low), WHITE if 2 < n < 8 else SOFT, 2, to=(x, 24 - high / 2, 4, high))
    scene.add((24, 56, 26, 5), SOFT, 2.5, to=(24, 56, 62, 5))
    scene.add((54, 52, 2, 13), WHITE, 1, to=(90, 52, 2, 13))


def _clipboard(scene: Scene, rgb) -> None:
    """A stack of copies that fans out."""
    for rest, there, fill in (((48, 6, 40, 50), (74, 11, 38, 50), FAINT), ((41, 9, 40, 50), (41, 11, 38, 50), SOFT),
                              ((34, 12, 40, 50), (8, 11, 38, 50), WHITE)):
        card = scene.add(rest, fill, 5, to=there)
        for n, w in enumerate((26, 26, 16)):
            scene.add((7, 10 + 8 * n, w, 3), _ink(rgb, 0.5), 1.5, parent=card)


def _meetings(scene: Scene, rgb) -> None:
    """Two people talk, and it is written down."""
    for y, x, bubble, there, fill in ((6, 10, (32, 5, 44, 22), (32, 5, 66, 22), WHITE),
                                      (42, 92, (52, 41, 34, 22), (22, 41, 64, 22), SOFT)):
        scene.add((x, y + 1, 18, 18), fill, 9)
        words = scene.add(bubble, fill, 7, to=there)
        scene.add((7, 7, bubble[2] - 16, 3), _ink(rgb, 0.5), 1.5, to=(7, 7, there[2] - 16, 3), parent=words)
        scene.add((7, 13, bubble[2] - 24, 3), _ink(rgb, 0.5), 1.5, to=(7, 13, there[2] - 28, 3), parent=words)
    scene.add((104, 4, 8, 8), (1.0, 0.27, 0.23, 1), 6, to=(102, 2, 12, 12))


def _peek(scene: Scene, rgb) -> None:
    """The Dock; over the app under the pointer, its windows come up."""
    scene.add((14, 54, 92, 16), (1, 1, 1, 0.28), 6)
    for n in range(5):
        fill = WHITE if n == 2 else SOFT
        scene.add((21 + 17 * n, 57, 10, 10), fill, 3, to=(20 + 17 * n, 52, 12, 12) if n == 2 else None)
    for n, x in enumerate((20, 64)):
        card = scene.add((x + (12 if n == 0 else -4), 22, 28, 24), SOFT if n == 0 else WHITE, 4, to=(x, 4, 36, 40))
        scene.add((4, 4, 20, 9), _ink(rgb, 0.35), 1.5, to=(5, 6, 26, 19), parent=card)
        scene.add((4, 17, 12, 2.5), _ink(rgb), 1, to=(5, 30, 17, 3), parent=card)


def _path(start, *steps):
    """A line from `start`: two numbers go straight to a point, four in a bend (the pull, then the point)."""
    path = Quartz.CGPathCreateMutable()
    Quartz.CGPathMoveToPoint(path, None, *start)
    for step in steps:
        (Quartz.CGPathAddLineToPoint if len(step) == 2 else Quartz.CGPathAddQuadCurveToPoint)(path, None, *step)
    return path


def _shackle(top: float, left_end: float):
    """The bow of a padlock whose body begins at 33: its right leg always goes in, its left one ends at `left_end`."""
    return _path((90.5, left_end), (90.5, top + 6.5), (90.5, top, 97, top), (103.5, top, 103.5, top + 6.5), (103.5, 38))


def _face(scene: Scene, rgb) -> None:
    """A face between four corners and a closed padlock: the corners settle, it blinks once, the lock opens, and it smiles."""
    soft = (*(c * 0.38 + 0.62 for c in rgb), 1)          # (two bars meet: seen through, the corner would show)
    for right in (False, True):
        for low in (False, True):
            for w, h in ((13, 3.5), (3.5, 13)):
                def spot(inset: float, w=w, h=h, right=right, low=low) -> tuple:
                    x, y, end = 8 + inset, 4 + inset, 64 - 2 * inset
                    return (x + (end - w if right else 0), y + (end - h if low else 0), w, h)
                scene.add(spot(0), soft, 1.7, to=spot(5), to_fill=(1, 1, 1, 1))
    face = scene.add((21, 14, 38, 44), WHITE, 17)
    scene.blinks += [scene.add((x, 14, 5, 8), _ink(rgb, 0.8), 2.5, parent=face) for x in (10, 23)]
    scene.draw(_path((13, 32), (19, 32, 25, 32)), _ink(rgb, 0.8), 3, to=_path((12, 30), (19, 38, 26, 30)), after=0.6, parent=face)
    scene.draw(_shackle(17, 38), (1, 1, 1, 1), 4, to=_shackle(9, 21), after=0.55)
    body = scene.add((83, 33, 28, 22), (1, 1, 1, 1), 5)
    scene.draw(_path((14, 9), (14, 13)), _ink(rgb, 0.8), 3.5, to_color=_ink(rgb, 0), after=0.5, parent=body)
    scene.draw(_path((8.5, 11.5), (12.5, 15.5), (19.5, 7.5)), _ink(rgb, 0), 3, to_color=_ink(rgb, 0.9), after=0.65, parent=body)


SCENES = {"windows": _windows, "switches": _switches, "files": _files, "speech": _speech, "clipboard": _clipboard,
          "meetings": _meetings}
def _widgets(scene: Scene, rgb) -> None:
    """A clock, a month and a list on the desktop, which change places."""
    clock = scene.add((8, 4, 32, 32), WHITE, 16, to=(80, 4, 32, 32))
    scene.add((14.5, 8, 3, 10), _ink(rgb, 0.8), 1.5, parent=clock)
    scene.add((14.5, 15, 10, 3), _ink(rgb), 1.5, parent=clock)
    month = scene.add((46, 4, 66, 32), SOFT, 8, to=(8, 4, 66, 32))
    for n in range(15):
        scene.add((9 + 10 * (n % 5), 7 + 7 * (n // 5), 5, 5), WHITE if n == 7 else _ink(rgb, 0.4), 2.5, parent=month)
    note = scene.add((8, 42, 66, 28), WHITE, 8, to=(46, 42, 66, 28))
    for n, w in enumerate((38, 26)):
        scene.add((8, 7 + 9 * n, 5, 5), _ink(rgb, 0.8), 2.5, parent=note)
        scene.add((18, 8 + 9 * n, w, 3), _ink(rgb, 0.45), 1.5, parent=note)
    scene.add((80, 42, 32, 28), SOFT, 8, to=(8, 42, 32, 28))


def _quit(scene: Scene, rgb) -> None:
    """Two apps with a window; one is closed with its red button, and the app's light in the Dock goes out."""
    def gone(fill) -> tuple:
        return (*fill[:3], 0)
    other = scene.add((52, 2, 50, 36), SOFT, 4, to=(36, 8, 50, 36))
    for n in range(3):
        scene.add((4 + 5 * n, 4, 3, 3), _ink(rgb), 1.5, parent=other)
    window = scene.add((18, 12, 54, 38), WHITE, 4, to=(33, 48, 12, 8), to_fill=gone(WHITE))
    red = (1.0, 0.27, 0.23, 1)
    scene.add((5, 5, 7, 7), red, 3.5, to=(1, 1, 2, 2), to_fill=gone(red), parent=window)
    for n in (1, 2):
        scene.add((5 + 10 * n, 5, 7, 7), _ink(rgb, 0.3), 3.5, to=(1 + 3 * n, 1, 2, 2), to_fill=gone(rgb), parent=window)
    scene.add((26, 56, 68, 14), (1, 1, 1, 0.28), 5)
    for n in range(4):
        scene.add((32 + 16 * n, 58, 8, 8), WHITE if n < 2 else SOFT, 2.5, to_fill=SOFT if n == 0 else None)
    scene.add((34.5, 67, 3, 2), WHITE, 1, to_fill=gone(WHITE))
    scene.add((50.5, 67, 3, 2), WHITE, 1)


def _compress(scene: Scene, rgb) -> None:
    """Three pages over a small packet; they go in, and its zipper closes."""
    for rest, fill, lines in (((27, 12, 26, 34), SOFT, (14, 10)), ((67, 12, 26, 34), SOFT, (16, 12)), ((45, 3, 30, 40), WHITE, (20, 20, 12))):
        page = scene.add(rest, fill, 4, to=(51, 44, 18, 14), to_fill=(1, 1, 1, 0))
        for n, w in enumerate(lines):
            scene.add((5, 7 + 7 * n, w, 3), _ink(rgb, 0.5), 1.5, to=(3, 3 + 3 * n, 8, 1), to_fill=_ink(rgb, 0), parent=page)
    packet = scene.add((22, 34, 76, 36), WHITE, 9, to=(34, 24, 52, 38))
    teeth = _ink(rgb, 0.75)
    for n in range(9):                       # open at rest: two rows apart; closed: they meet
        up = n % 2 == 0
        scene.add((9.5 + 6.5 * n, 6 if up else 14, 5, 3), teeth, 1, to=(7 + 4.3 * n, 13 if up else 16, 4.3, 3), parent=packet)
    pull = scene.add((4, 7.5, 10, 8), (*rgb, 1.0), 2.5, to=(39, 12, 10, 8), parent=packet)
    scene.add((2.5, 6, 5, 12), (*rgb, 1.0), 2.5, parent=pull)


def _video(scene: Scene, rgb) -> None:
    """A strip of film with a picture in it; the film goes by, and the picture lands on a phone and plays."""
    strip = scene.add((8, 11, 104, 52), SOFT, 5, to=(-62, 11, 104, 52), to_fill=(1, 1, 1, 0.2))
    for n in range(8):
        for y in (4, 43):
            scene.add((6 + 12.4 * n, y, 6, 5), _ink(rgb, 0.45), 1.5, parent=strip)
    scene.add((72, 5, 32, 64), (1, 1, 1, 0), 7, to_fill=(1, 1, 1, 0.95))
    picture = scene.add((38, 23, 44, 28), WHITE, 3, to=(75, 10, 26, 50), to_fill=_ink(rgb, 0.85))
    scene.add((82, 63.5, 12, 2.5), _ink(rgb, 0), 1.2, to_fill=_ink(rgb, 0.6))
    scene.draw(_path((18.5, 8.5), (18.5, 19.5), (27.5, 14), (18.5, 8.5)), _ink(rgb, 0.8), 3, to=_path((9.5, 19.5), (9.5, 30.5), (18.5, 25), (9.5, 19.5)),
               to_color=(1, 1, 1, 1), parent=picture)


def _drops(scene: Scene, rgb) -> None:
    """A drop at the top of the screen with what was copied tucked behind it; the cards slide out, and one is picked."""
    scene.add((8, 0, 104, 6), (1, 1, 1, 0.28), 3)
    for n, (x, rest, lines) in enumerate(((8, (20, 27, 32, 38), (20, 14)), (80, (68, 27, 32, 38), (20, 20, 10)), (44, (52, 24, 16, 14), ()))):
        card = scene.add(rest, SOFT if lines else (1, 1, 1, 0), 5, to=(x, 27, 32, 40), to_fill=WHITE if lines else SOFT)
        for m, w in enumerate(lines):
            scene.add((6, 9 + 8 * m, w, 3), _ink(rgb, 0.4), 1.5, to=(6, 9 + 8 * m, w, 3), to_fill=_ink(rgb, 0.5), parent=card)
        if not lines:
            scene.add((3, 3, 10, 8), _ink(rgb, 0), 3, to=(5, 6, 22, 18), to_fill=_ink(rgb, 0.4), parent=card)
    turned = scene.add((45, 13.2, 30, 30), (1, 1, 1, 0))                      # a circle with one corner, standing on it
    turned.setAffineTransform_(Quartz.CGAffineTransformMakeRotation(0.7853981634))
    scene.add((0, 0, 30, 30), (1, 1, 1, 1), 15, to=(0, 0, 11, 11), parent=turned)
    scene.add((0, 0, 15, 15), (1, 1, 1, 1), 1.5, to=(0, 0, 5.5, 5.5), parent=turned)
    scene.add((108, 27, 2, 2), (1, 1, 1, 0), 6.5, to=(103, 22, 13, 13), to_fill=(1, 1, 1, 1))
    scene.add((108, 27, 2, 2), (*rgb, 0), 4.5, to=(105, 24, 9, 9), to_fill=(*rgb, 1))


def _touch(scene: Scene, rgb) -> None:
    """A trackpad: a finger goes up its right edge, and the level beside it rises with it."""
    pad = scene.add((8, 7, 78, 58), SOFT, 9)
    scene.add((68, 6, 4, 46), _ink(rgb, 0.3), 2, parent=pad)
    scene.add((61, 40, 14, 14), _ink(rgb, 0.18), 7, to=(59, 3, 18, 18), parent=pad)
    scene.add((64, 43, 8, 8), WHITE, 4, to=(63, 7, 10, 10), parent=pad)
    scene.add((98, 7, 14, 58), (1, 1, 1, 0.28), 7)
    scene.add((98, 47, 14, 18), WHITE, 7, to=(98, 15, 14, 50))


def _clean(scene: Scene, rgb) -> None:
    """A disk that is nearly full: bubbles rise out of it with what it can do without, and the bar gets short."""
    disk = scene.add((22, 42, 76, 24), WHITE, 7)
    scene.add((8, 9, 46, 6), _ink(rgb, 0.18), 3, parent=disk)
    scene.add((8, 9, 42, 6), _ink(rgb, 0.95), 3, to=(8, 9, 14, 6), parent=disk)
    scene.add((63, 9.5, 5, 5), _ink(rgb, 0.35), 2.5, to_fill=_ink(rgb, 0.95), parent=disk)
    for x, y, d, up in ((34, 40, 5, (28, 20, 13, 13)), (52, 42, 6, (49, 6, 20, 20)), (72, 41, 4, (78, 22, 11, 11)), (62, 43, 3, (70, 9, 7, 7))):
        ball = scene.add((x, y, d, d), (1, 1, 1, 0), 10, to=up, to_fill=(1, 1, 1, 0.34))
        scene.add((d * 0.2, d * 0.2, 1, 1), (1, 1, 1, 0), 4, to=(up[2] * 0.22, up[3] * 0.2, up[2] * 0.24, up[3] * 0.2), to_fill=(1, 1, 1, 0.95), parent=ball)


def _sketch(scene: Scene, rgb) -> None:
    """A picture with a button in it: an arrow draws itself towards the button, and a ring goes round it."""
    page = scene.add((14, 6, 92, 58), WHITE, 6)
    scene.add((8, 8, 34, 5), _ink(rgb, 0.45), 2, parent=page)
    scene.add((8, 18, 22, 3), _ink(rgb, 0.22), 1.5, parent=page)
    scene.add((8, 25, 28, 3), _ink(rgb, 0.22), 1.5, parent=page)
    scene.add((58, 39, 24, 10), _ink(rgb, 0.35), 5, to=(57, 38, 26, 12), to_fill=_ink(rgb, 0.6), parent=page)
    red, none = (1.0, 0.23, 0.27, 1), (1.0, 0.23, 0.27, 0)
    scene.draw(_path((16, 46), (16, 46, 16.5, 46)), none, 3.2, to=_path((16, 46), (26, 26, 49, 40)), to_color=red, after=0.1, parent=page)
    scene.draw(_path((49, 40), (49, 40), (49, 40)), none, 3.2, to=_path((44.5, 32), (50, 40.5), (40.5, 42)), to_color=red, after=0.45, parent=page)
    ring = ((70, 34), (88, 34, 88, 44), (88, 54, 70, 54), (52, 54, 52, 44), (52, 34, 72, 34))
    scene.draw(_path(*ring), none, 2.6, to=_path(*ring), to_color=red, after=0.65, parent=page)


def _studio(scene: Scene, rgb) -> None:
    """A recording: the pointer goes to a button and presses it, and the picture comes closer. A face in a bubble, a red light."""
    screen = scene.add((8, 5, 104, 60), SOFT, 7)
    screen.setMasksToBounds_(True)
    page = scene.add((14, 10, 76, 40), WHITE, 5, to=(-38, -18, 152, 80), parent=screen)
    for n, w in enumerate((34, 24)):
        scene.add((8, 8 + 7 * n, w, 3), _ink(rgb, 0.4), 3, to=(48, 28 + 13 * n, 2 * w, 6), parent=page)
    scene.add((42, 23, 26, 11), _ink(rgb, 0.45), 5, to=(76, 53, 52, 22), to_fill=(*rgb, 1), parent=page)
    arrow = scene.add((40, 38, 14, 18), (1, 1, 1, 0), to=(64, 43, 14, 18), parent=screen)
    scene.add((-1, -1, 2, 2), (1, 1, 1, 0), 9, to=(-9, -9, 18, 18), to_fill=(1, 1, 1, 0.4), parent=arrow)
    outline = _path((0, 0), (0, 14), (3.4, 10.8), (6, 16.4), (8.8, 15.2), (6.2, 9.8), (11, 9.6), (0, 0))
    scene.draw(outline, (1, 1, 1, 1), 3.4, parent=arrow)
    scene.draw(outline, (0.10, 0.12, 0.14, 1), 1.2, parent=arrow).setFillColor_(Quartz.CGColorCreateSRGB(0.10, 0.12, 0.14, 1))
    face = scene.add((13, 42, 20, 20), (1, 1, 1, 0.95), 12, to=(12, 38, 24, 24), to_fill=_ink(rgb, 0.45))
    scene.add((7, 4, 6, 6), _ink(rgb, 0.7), 4, to=(8, 5, 8, 8), to_fill=(1, 1, 1, 1), parent=face)
    scene.add((4, 12, 12, 5), _ink(rgb, 0.7), 3, to=(5, 15, 14, 5), to_fill=(1, 1, 1, 1), parent=face)
    scene.add((100, 10, 7, 7), (1.0, 0.27, 0.23, 1), 5, to=(98, 9, 10, 10))


def _shots(scene: Scene, rgb) -> None:
    """A window; an area is drawn over a part of it with the pointer, and that part flies to the corner as a small card."""
    window = scene.add((10, 5, 84, 58), SOFT, 5)
    for n in range(3):
        scene.add((5 + 6 * n, 4.5, 4, 4), _ink(rgb, 0.45), 2, parent=window)
    for n, w in enumerate((60, 68, 44)):
        scene.add((8, 16 + 9 * n, w, 3.5), _ink(rgb, 0.35), 1.7, parent=window)
    scene.add((30, 24, 4, 4), (1, 1, 1, 0.3), 2, to=(30, 17, 58, 34), to_fill=(1, 1, 1, 0.45))
    for at, to in (((30, 24, 4, 1.6), (30, 17, 58, 1.6)), ((30, 26.4, 4, 1.6), (30, 49.4, 58, 1.6)),
                   ((30, 24, 1.6, 4), (30, 17, 1.6, 34)), ((32.4, 24, 1.6, 4), (86.4, 17, 1.6, 34))):
        scene.add(at, WHITE, 0.8, to=to)
    card = scene.add((92, 60, 6, 4), (1, 1, 1, 0), 4, to=(74, 42, 40, 30), to_fill=(1, 1, 1, 1))
    scene.add((1, 1, 2, 1), _ink(rgb, 0), 2.5, to=(4, 4, 32, 15), to_fill=_ink(rgb, 0.75), parent=card)
    for n in range(3):
        scene.add((1 + n, 2.5, 1, 1), _ink(rgb, 0), 2, to=(5 + 11 * n, 22, 8, 4), to_fill=_ink(rgb, 0.4), parent=card)


def _sound(scene: Scene, rgb) -> None:
    """Three sliders: the music goes down as the call goes up."""
    for y, colour, knob, to in ((8, FAINT, 62, 62), (29, _ink(rgb), 76, 28), (50, _ink(rgb), 30, 84)):
        scene.add((8, y, 104, 14), SOFT, 7)
        scene.add((8, y, knob + 14 - 8, 14), colour, 7, to=(8, y, to + 14 - 8, 14))
        scene.add((knob + 2, y + 2, 10, 10), WHITE, 5, to=(to + 2, y + 2, 10, 10))


def _keyboard(scene: Scene, rgb) -> None:
    """A small keyboard: a word is typed on it, and each key goes down and lights up."""
    case = scene.add((10, 9, 100, 54), SOFT, 9)
    typed = {(0, 3), (1, 1), (1, 5), (2, 2)}
    for y, widths in enumerate(((11,) * 7, (15,) + (11,) * 5 + (7,), (11, 11, 38, 11, 11))):
        x = 5.0
        for n, w in enumerate(widths):
            at, on = (x, 6 + 14.6 * y, w, 12), (y, n) in typed
            scene.add(at, WHITE if on or y == 2 and n == 2 else (1, 1, 1, 0.72), 3, to=(x, at[1] + 2.4, w, 12) if on else at,
                      to_fill=(*rgb, 1) if on else None, parent=case)
            x += w + 2.1


def _ports(scene: Scene, rgb) -> None:
    """Three servers that run, each with a light and its port: one is stopped, and its light goes out."""
    for n, w in enumerate((30, 22, 34)):
        stops = n == 1
        row = scene.add((14, 5 + 21 * n, 92, 18), WHITE, 6, to=(20, 5 + 21 * n, 80, 18) if stops else None, to_fill=(1, 1, 1, 0.5) if stops else None)
        scene.add((7, 6, 6, 6), (0.16, 0.74, 0.52, 1), 3, to_fill=_ink(rgb, 0.3) if stops else None, parent=row)
        scene.add((18, 7, w, 4), _ink(rgb, 0.5), 2, to_fill=_ink(rgb, 0.25) if stops else None, parent=row)
        scene.add((66, 4, 20, 10), _ink(rgb, 0.3), 5, to=(66, 4, 0, 10) if stops else None, to_fill=(*rgb, 0) if stops else (*rgb, 1), parent=row)


ADDED_SCENES = {_sw.ADDED + "peek": _peek, _sw.ADDED + "widgets": _widgets, _sw.ADDED + "quit": _quit,
                _sw.ADDED + "compress": _compress, _sw.ADDED + "video": _video, _sw.ADDED + "drops": _drops,
                _sw.ADDED + "face": _face, _sw.ADDED + "touch": _touch, _sw.ADDED + "clean": _clean,
                _sw.ADDED + "sketch": _sketch, _sw.ADDED + "studio": _studio, _sw.ADDED + "shots": _shots,
                _sw.ADDED + "sound": _sound, _sw.ADDED + "keyboard": _keyboard, _sw.ADDED + "ports": _ports}  # (one without gets its symbol)


# --- the card in the sidebar -------------------------------------------------------------------------------------------------

CARD_H, ICON, ICONS = 88.0, 24.0, 6                  # (as many small icons as fit beside each other)
MINT, SEA = (0.08, 0.60, 0.50), (0.18, 0.45, 0.93)
GUIDE = "https://github.com/shivatmax/hey-mint/blob/main/mint-apps/README.md"
LOOKING, NO_LIST = "Looking for new apps…", "Couldn't get the list of apps. Is the Mac online?"


def here() -> list:
    """What is on this Mac, in the order of the page: [(page key, name, symbol, colour)]."""
    titles = {key: (title, symbol) for key, title, symbol in _sw.PAGES}
    return [(key, *titles[key], _sw.PAGE_TINTS[key]) for key, _ in APPS if parts.has(key)] + \
        [(_sw.ADDED + app.id, app.name, app.symbol, app.tint) for app in mint_apps.installed().values()]


def own_to_get() -> list:
    """Mint's own that can be added: [(page key, what it does)]. Mint Switches lives in the notch: not without it."""
    return [(key, words) for key, words in APPS if not parts.has(key) and (key != "switches" or prefs.assistant())]


def nothing_to_get() -> str:
    """Why the store has only Mint's own apps: there is no list yet. ("": there is one.)"""
    return "" if mint_apps.catalogue() else NO_LIST if mint_apps.no_answer() else LOOKING


def to_get() -> int:
    """How many can be added here, as far as the list of last time says (no network)."""
    return len(own_to_get()) + sum(not mint_apps.why_not(app) for app in mint_apps.more())


class MintAppsCard(_sw._SettingsSideItem):
    """Mint apps, above the other pages: the small apps that are here, and how many more there are."""

    @objc.python_method
    def paint(self, over: bool = False) -> None:
        strength = 1.0 if self._chosen() else 0.26 if over else 0.17
        self.wash.setColors_([Quartz.CGColorCreateSRGB(*rgb, strength) for rgb in (MINT, SEA)])

    def mouseEntered_(self, event):
        self.paint(True)

    def mouseExited_(self, event):
        self.paint()

    def mouseDown_(self, event):
        find.everything(self.owner)          # (from here it is all of them; back from an app's page, what was looked for)
        objc.super(MintAppsCard, self).mouseDown_(event)


# --- the ones that are pinned: rows of their own under the card -----------------------------------------------------------------

PINNED = "mint_apps_pinned"


def pinned(apps: list | None = None) -> list:
    """The pinned ones that are on this Mac, the first pinned on top: as `here`."""
    chosen, have = prefs.get(PINNED), {row[0]: row for row in (here() if apps is None else apps)}
    return [have[key] for key in dict.fromkeys(k for k in chosen if isinstance(k, str)) if key in have] if isinstance(chosen, list) else []


def read(owner) -> list:
    """What is here and what is pinned, once per drawing: the sidebar, the page's title and its tiles all ask."""
    owner._apps_here = here()
    owner._pinned = [row[0] for row in pinned(owner._apps_here)]
    return owner._apps_here


def pin(key: str, on: bool) -> None:
    """(One whose app is gone stays in the list: its row comes back when the app does.)"""
    chosen = prefs.get(PINNED)
    keys = [k for k in dict.fromkeys(k for k in chosen if isinstance(k, str)) if k != key] if isinstance(chosen, list) else []
    prefs.set(PINNED, keys + [key] if on else keys)


def _pin_click(owner, key: str) -> None:
    _sw.cancel_recording()                   # (the page is drawn again: its shortcut field goes)
    pin(key, key not in getattr(owner, "_pinned", ()))
    owner.refresh(keep_scroll=True)


def pins(owner, box, y: float) -> None:
    """The pinned apps, one row each."""
    rows = pinned(owner._apps_here)
    for n, (key, name, symbol, rgb) in enumerate(rows):
        item = _sw._SettingsSideItem.alloc().initWithFrame_(AppKit.NSMakeRect(10, y + n * 29, _sw.SIDEBAR - 20, 28))
        item.owner, item.key, item.anchor, item.found = owner, key, "", False
        item.setWantsLayer_(True)
        item.layer().setCornerRadius_(7)
        on = item._chosen()
        if on:
            item.layer().setBackgroundColor_(_sw._cgc(AppKit.NSColor.controlAccentColor()))
        _sw._symbol_icon(symbol, rgb)(item, 9, 4, 20)
        label = owner._label(item, name, 36, 5, _sw.SIDEBAR - 20 - 36 - 4, h=18, size=13)
        label.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        label.setTextColor_(AppKit.NSColor.whiteColor() if on else AppKit.NSColor.labelColor())
        item.setAccessibilityElement_(True)
        item.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
        item.setAccessibilityLabel_(f"{name}, pinned")
        box.addSubview_(item)


def _pin_look(button, on: bool, size: float) -> None:
    image = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_("pin.fill" if on else "pin", None)
    button.setImage_(image.imageWithSymbolConfiguration_(
        AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, AppKit.NSFontWeightSemibold)))


def pin_button(owner, view, right: float, y: float) -> None:
    """At the top of an app's page, ending at `right`: Pin, or Pinned."""
    key = owner.page_key
    if key not in {row[0] for row in owner._apps_here}:
        return                               # not on this Mac (yet): nothing to pin
    on = key in owner._pinned
    w = 92 if on else 68
    button = owner._button(view, "Pinned" if on else "Pin", right - w, y, w, lambda: _pin_click(owner, key))
    _pin_look(button, on, 11)
    button.setImagePosition_(AppKit.NSImageLeading)
    button.setToolTip_("Take it out of the sidebar" if on else "Keep it in the sidebar")
    button.setAccessibilityLabel_("Unpin" if on else "Pin to the sidebar")


def front_card(owner, box, y: float) -> float:
    """-> the height it takes, with the space below it."""
    w, apps, more = _sw.SIDEBAR - 20, owner._apps_here, to_get()
    card = MintAppsCard.alloc().initWithFrame_(AppKit.NSMakeRect(10, y, w, CARD_H))
    card.owner, card.key, card.anchor, card.found = owner, "mint_apps", "", False
    card.setWantsLayer_(True)
    card.layer().setCornerRadius_(12)
    card.layer().setMasksToBounds_(True)
    card.wash = Quartz.CAGradientLayer.layer()
    card.wash.setFrame_(Quartz.CGRectMake(0, 0, w, CARD_H))
    card.wash.setStartPoint_((0.0, 0.0))
    card.wash.setEndPoint_((1.0, 1.0))
    card.layer().addSublayer_(card.wash)
    card.paint()
    chosen = card._chosen()
    if not chosen:
        card.layer().setBorderWidth_(1.0)
        card.layer().setBorderColor_(Quartz.CGColorCreateSRGB(*MINT, 0.30))
    counts = f"{len(apps)} on your Mac" + (f" · {more} to add" if more else "")
    for words, top, h, size, bold, alpha in (("Mint apps", 9, 18, 14, True, 1.0), (counts, 28, 16, 11, False, 0.65)):
        label = owner._label(card, words, 12, top, w - 24, h=h, size=size, bold=bold, alpha=alpha)
        if chosen:
            label.setTextColor_(AppKit.NSColor.whiteColor().colorWithAlphaComponent_(max(alpha, 0.85)))
    shown = apps if len(apps) <= ICONS else apps[:ICONS - 1]
    step = (w - 24 - ICON) / (ICONS - 1)
    for n, (_key, _name, symbol, rgb) in enumerate(shown):
        _sw._symbol_icon(symbol, rgb)(card, 12 + n * step, 53, ICON)
    if len(shown) < len(apps):
        x = 12 + len(shown) * step - 4                  # (up to the card's edge: room for three figures)
        rest = owner._label(card, f"+{len(apps) - len(shown)}", x, 57, w - x - 2, h=16, size=12, bold=True, alpha=0.7)
        if chosen:
            rest.setTextColor_(AppKit.NSColor.whiteColor())
    card.setAccessibilityElement_(True)
    card.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
    card.setAccessibilityLabel_(f"Mint apps, {counts.replace(' ·', ',')}")
    box.addSubview_(card)
    return CARD_H + 10


# --- the tiles -----------------------------------------------------------------------------------------------------------

class MintAppTile(_sw._SettingsTile):
    """One app: its scene on a band of its colour, its name, what it does, and its shortcut or state."""

    def mouseEntered_(self, event):
        objc.super(MintAppTile, self).mouseEntered_(event)
        if getattr(self, "pin", None) is not None:
            self.pin.setHidden_(False)
        if getattr(self, "scene", None) is not None:
            self.scene.play(True)

    def mouseExited_(self, event):
        objc.super(MintAppTile, self).mouseExited_(event)
        if getattr(self, "pin", None) is not None:
            self.pin.setHidden_(not self.pinned)
        if getattr(self, "scene", None) is not None:
            self.scene.play(False)


def _band(tile, key: str, symbol: str, rgb: tuple, w: float, h: float = SCENE_H, scale: float = 1.0, middle: float | None = None):
    """The tile's upper part, its scene (`scale` times as large) around `middle`. -> its Scene (None: the symbol alone)."""
    middle = w / 2 if middle is None else middle
    band = _sw._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, w, h))
    band.setWantsLayer_(True)
    colours = Quartz.CAGradientLayer.layer()
    colours.setFrame_(Quartz.CGRectMake(0, 0, w, h))
    light = tuple(c + (1 - c) * 0.22 for c in rgb)
    colours.setColors_([Quartz.CGColorCreateSRGB(*light, 1), Quartz.CGColorCreateSRGB(*(c * 0.86 for c in rgb), 1)])
    colours.setStartPoint_((0.0, 0.0))
    colours.setEndPoint_((1.0, 1.0))
    band.layer().addSublayer_(colours)
    tile.addSubview_(band)
    draw = SCENES.get(key) or ADDED_SCENES.get(key)
    if draw is None:
        size = 44 * scale
        picture = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(middle - size / 2, (h - size) / 2, size, size))
        picture.setImage_(AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbol, None))
        if scale != 1.0:
            picture.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
        picture.setContentTintColor_(AppKit.NSColor.whiteColor())
        band.addSubview_(picture)
        return None
    stage = Quartz.CALayer.layer()
    stage.setFrame_(Quartz.CGRectMake(middle - STAGE[0] / 2, (h - STAGE[1]) / 2, *STAGE))
    if scale != 1.0:
        stage.setAffineTransform_(Quartz.CGAffineTransformMakeScale(scale, scale))
    band.layer().addSublayer_(stage)
    scene = Scene(stage)
    draw(scene, rgb)
    return scene


def _tile_pin(owner, tile, key: str, title: str, w: float):
    """The corner of its picture: shows when it is pinned, or while the pointer is on the tile."""
    button = AppKit.NSButton.alloc().initWithFrame_(AppKit.NSMakeRect(w - 34, 8, 26, 26))
    button.setBordered_(False)
    button.setTitle_("")
    _pin_look(button, tile.pinned, 12)
    button.setContentTintColor_(AppKit.NSColor.whiteColor())
    button.setWantsLayer_(True)
    button.layer().setCornerRadius_(13)
    button.layer().setBackgroundColor_(Quartz.CGColorCreateSRGB(0, 0, 0, 0.22))
    button.setToolTip_("Take it out of the sidebar" if tile.pinned else "Keep it in the sidebar")
    button.setAccessibilityLabel_(f"{'Unpin' if tile.pinned else 'Pin'} {title}")
    button.setHidden_(not tile.pinned)
    owner._on(button, lambda _control: _pin_click(owner, key))
    tile.addSubview_(button)
    return button


def row_pin(owner, view, key: str, title: str, x: float, y: float, on: bool):
    """The same, in a row."""
    button = AppKit.NSButton.alloc().initWithFrame_(AppKit.NSMakeRect(x, y, 22, 22))
    button.setBordered_(False)
    button.setTitle_("")
    _pin_look(button, on, 11)
    button.setContentTintColor_(AppKit.NSColor.secondaryLabelColor())
    button.setToolTip_("Take it out of the sidebar" if on else "Keep it in the sidebar")
    button.setAccessibilityLabel_(f"{'Unpin' if on else 'Pin'} {title}")
    owner._on(button, lambda _control: _pin_click(owner, key))
    view.addSubview_(button)
    return button


def _tile(owner, page, n: int, item) -> None:
    """The n-th tile from page.y on."""
    key, title, symbol, words, rgb = item.key, item.title, item.symbol, item.about, item.tint
    w = (page.width - GAP) / 2
    tile = MintAppTile.alloc().initWithFrame_(AppKit.NSMakeRect((n % 2) * (w + GAP), page.y + (n // 2) * (TILE_H + GAP), w, TILE_H))
    tile.setWantsLayer_(True)
    _sw._tint(tile, rgb, 0.08, 0.28)
    tile.layer().setCornerRadius_(14)
    tile.layer().setMasksToBounds_(True)
    tile.scene = _band(tile, key, symbol, rgb, w)
    if key in {row[0] for row in owner._apps_here}:
        tile.pinned = key in owner._pinned
        tile.pin = _tile_pin(owner, tile, key, title, w)
    chip = store.pill(owner, tile, item, w - 12, SCENE_H + 20)
    chip_w = chip.frame().size.width if chip is not None else 0.0
    name = owner._label(tile, title, 14, SCENE_H + 11, w - 14 - 12 - chip_w - 6, h=19, size=14, bold=True)
    name.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
    small = owner._label(tile, words, 14, SCENE_H + 32, w - 26, h=16, size=12, alpha=0.62)
    small.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
    tile.on_click = lambda _tile: owner.select(key)
    tile.setAccessibilityElement_(True)
    tile.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
    tile.setAccessibilityLabel_(f"{title}, {words}, {store.state_words(item)}")
    page.doc.addSubview_(tile)


def _tiles(owner, page, shown: list) -> None:
    """The featured ones that aren't the first: two beside each other, each with its scene."""
    for n, item in enumerate(shown):
        _tile(owner, page, n, item)
    page.gap((len(shown) + 1) // 2 * (TILE_H + GAP))


def items(owner) -> list:
    """Every app as the page shows it: the ones here, then the ones to get."""
    titles = {key: (title, symbol) for key, title, symbol in _sw.PAGES}
    stars, listed, kept = {ident: n for n, ident in enumerate(mint_apps.featured())}, mint_apps.catalogue(), set(owner._pinned)
    made = []

    def own(key: str, words: str, here: bool, state: str, on: bool, act=None) -> None:
        title, symbol = titles[key]
        on = parts.on(key) if here and key in parts.SWITCHED else on        # ("No shortcut" and "Needs setup" aren't "off")
        made.append(Item(key, title, here, own_apps.APPS[key].kind, f"{words} {find.own_words(key)}", symbol, words, _sw.PAGE_TINTS[key],
                         state, on, act, store.opener(owner, key, None) if here else None, store.turner(owner, key) if here else None,
                         pinned=key in kept, star=stars.get(key, find.NO_STAR)))

    def added(app, here: bool, words: str, state: str, on: bool, act=None, update: bool = False) -> None:
        key, there = _sw.ADDED + app.id, listed.get(app.id)
        made.append(Item(key, app.name, here, mint_apps.category(app, there) if here else app.kind, f"{app.about} {app.words}", app.symbol, words,
                         app.tint, state, on, act, store.opener(owner, key, app) if here else None, store.turner(owner, key) if here else None, update,
                         key in kept, stars.get(app.id, find.NO_STAR), there.added if there is not None and mint_apps.is_new(there) else "",
                         app.id in mint_apps.working, "" if here else mint_apps.why_not(app)))
    for key, words in APPS:
        if parts.has(key):
            own(key, words, True, *status(key))
    for app in mint_apps.installed().values():
        fresh, on, doing = mint_apps.update_for(app), mint_apps.is_on(app.id), mint_apps.working.get(app.id)
        failed = mint_apps.errors.get(app.id) if fresh and not doing else ""
        added(app, True, f"Couldn't update: {failed}" if failed else app.about, doing or ("Update" if fresh else _keys(app) if on else "Off"), on,
              functools.partial(get, owner, app.id) if fresh and not doing else None, bool(fresh))
    for key, words in own_to_get():
        own(key, words, False, "Install", False, functools.partial(put_in, owner, key))
    for app in mint_apps.more():
        why, doing, failed = mint_apps.why_not(app), mint_apps.working.get(app.id), mint_apps.errors.get(app.id)
        added(app, False, f"Couldn't install: {failed}" if failed and not doing else app.about, doing or why or "Install", False,
              None if doing or why else functools.partial(get, owner, app.id))
    return made


def page(owner, page) -> None:
    """Settings ▸ Mint apps, below its bar (settings_apps_find.py)."""
    read(owner)
    owner._apps_said = nothing_to_get()
    for key in WATCHED:                      # a change elsewhere (by voice, in the menu) shows here
        owner._drawn[key] = prefs.get(key)
    _look(owner)
    store.page(owner, page, items(owner))


# --- Mint's own: installed, removed, and their versions (core/parts.py, core/own_apps.py) ----------------------------------------------------------------

def put_in(owner, key: str) -> None:
    """Install one: it comes with Mint, so there is nothing to wait for."""
    def work() -> None:
        parts.add(key)
        _sw.AppHelper.callAfter(_again, owner, "mint_apps", key)
    threading.Thread(target=work, daemon=True, name="mint-part").start()


def part_page(owner, page, key: str) -> None:
    """The page of one that isn't installed: what it does, and Install."""
    title, symbol = next((t, s) for k, t, s in _sw.PAGES if k == key)
    tint, app = _sw.PAGE_TINTS[key], own_apps.APPS[key]
    owner._drawn[parts.PREF] = prefs.get(parts.PREF)
    _scene_card(page, key, symbol, tint)
    page.section()
    _sw._tint(page.card, tint, 0.10, 0.30)
    owner._row_buttons(page, title, [("Install", 90, functools.partial(put_in, owner, key), True)],
                       hint="Free, and already part of your download: it is ready at once.")
    page.end()
    page.section("What it does", icon=("sparkles", tint))
    for line in app.features:
        page.row(line)
    asked = "By voice" if prefs.voice() else "From the chat"
    page.end(app.note + (f" {asked} it works without this too." if prefs.assistant() and key in parts.OPTIONAL else ""))
    if key == "clipboard" and prefs.assistant():     # (Mint takes screenshots when it is asked to, with or without it)
        page.section()
        owner._row_popup(page, "screenshot_to", "Screenshots go to", _sw.SCREENSHOTS, w=220)
        page.end()


def sure(title: str, words: str, button: str, also: str = "") -> tuple:
    """Ask before something that can't be undone. `also`: a box to tick. -> (yes?, was the box ticked?)"""
    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_(title)
    alert.setInformativeText_(words)
    alert.addButtonWithTitle_(button)
    alert.addButtonWithTitle_("Cancel")
    if also:
        alert.setShowsSuppressionButton_(True)
        alert.suppressionButton().setTitle_(also)
        alert.suppressionButton().setState_(0)
    yes = alert.runModal() == AppKit.NSAlertFirstButtonReturn
    return yes, bool(also and alert.suppressionButton().state())


def menu_row(owner, page, title: str, hint: str, label: str, items: list) -> None:
    """A row whose button opens a small menu. items: [(words, what it does)]."""
    w = _sw.settings_art.button_width(label, 90)
    card, top, x, h = page.row(title, hint, control_w=w)

    def show(button) -> None:
        menu = AppKit.NSMenu.alloc().initWithTitle_("")
        menu.setAutoenablesItems_(False)
        for words, act in items:
            item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(words, "changed:", "")
            item.setTarget_(owner.target)
            owner._handlers[objc.pyobjc_id(item)] = lambda _c, act=act: act()
            menu.addItem_(item)
        _pop(menu, button)
    button = owner._button(card, label, x, top + (h - 28) / 2, w, lambda: None, icon=None)     # (words: it isn't done with that click)
    button.setAccessibilityLabel_(f"{label}: {title}")
    owner._on(button, show)


def part_remove(owner, page, key: str) -> None:
    """The end of the page of one that is: its version, what that brought, and Remove."""
    app = own_apps.APPS[key]
    title = app.name
    owner._drawn[parts.PREF] = prefs.get(parts.PREF)

    def gone() -> None:
        data = False
        if key in parts.SWITCHED:
            yes, data = sure(f"Remove {title}?", f"It stops at once, and Mint's menu and Settings no longer show it. {app.stays}\n\n"
                             "You can install it again any time, also offline.", "Remove", own_apps.data_words(key))
            if not yes:
                return
        owner.select("mint_apps")

        def work() -> None:
            if not parts.remove(key):
                _sw.AppHelper.callAfter(owner.select, key)       # still there: its page again
                return
            if data:
                parts.forget(key)
            _sw.AppHelper.callAfter(_again, owner, "mint_apps")
        threading.Thread(target=work, daemon=True, name="mint-part").start()
    page.section("About", icon=("info.circle.fill", _sw.PAGE_TINTS[key]))
    page.row(f"{title} {app.version}", "Comes with Mint, and gets its new versions with Mint's updates.")
    if app.news:
        page.row("What's new", "\n".join(app.news))
    icon_rows(owner, page, key, key)
    owner._row_buttons(page, f"Remove {title}", [("Remove", 90, gone)],
                       hint="macOS didn't let its own window dragging be put back, so it is still here. Try again in a moment."
                       if key in parts.refused and prefs.get("window_drag") else "You can install it again any time, with what you chose here.")
    page.end()


# --- as Mac apps (tools/mac_apps.py) ---------------------------------------------------------------------------------------------

ICON_HINT = "Gets its own icon in Applications. Open it with ⌘Space, or drag it to the Dock or the desktop."


_wanted: dict[str, bool] = {}            # {id: the last choice}: on, and off again while its icon is still being drawn
_icons_lock = threading.Lock()


def _icons(owner, change: dict, *pages) -> None:
    """Make ({id: True}) or remove ({id: False}) icons, behind the page; then draw it anew."""
    from mint.tools import mac_apps
    from mint.ui import mac_icons
    names = {ident: name for ident, name in mac_apps.shown().items() if ident in change}
    _wanted.update(change)

    def one(ident: str, name: str) -> None:
        with _icons_lock:                        # (one at a time, and each does what is wanted by now)
            try:
                if _wanted[ident]:
                    if mac_apps.where(ident, name) is None:
                        mac_apps.add(ident, name, mac_icons.icns(ident))
                else:
                    mac_apps.remove(ident, name)
            except mac_apps.Refused:
                pass                             # (kept in errors: the page shows it)
            except Exception:                    # (the others still get theirs)
                _sw.log.warning("the icon of %s", ident, exc_info=True)
                mac_apps.failed(ident, "Mint couldn't draw its icon. Try again")

    def work() -> None:
        for ident, name in names.items():
            one(ident, name)
        _sw.AppHelper.callAfter(_again, owner, *pages)
    threading.Thread(target=work, daemon=True, name="mint-mac-apps").start()


def icon_rows(owner, page, ident: str, key: str) -> None:
    """On an app's page (`key`): its icon in Applications, on or off."""
    from mint.tools import mac_apps
    name = mac_apps.shown().get(ident)
    if name is None:
        return
    there = mac_apps.where(ident, name)
    if there is None and not mac_apps.possible():
        return
    failed = mac_apps.trouble(ident, there is not None)
    card, top, x, h = page.row("Show as a Mac app", f"{failed}." if failed else ICON_HINT, control_w=38)
    owner._switch(card, x, top + (h - 22) / 2, there is not None, lambda on: _icons(owner, {ident: on}, key)) \
        .setAccessibilityLabel_("Show as a Mac app")
    if there is not None:
        def show() -> None:
            AppKit.NSWorkspace.sharedWorkspace().activateFileViewerSelectingURLs_([AppKit.NSURL.fileURLWithPath_(str(there))])
        owner._row_buttons(page, f"{there.stem} is in {there.parent.name}", [("Show in Finder", 120, show)])


def icons_row(owner, page) -> None:
    """On the Mint apps page: all of them at once."""
    from mint.tools import mac_apps
    offered, names = mac_apps.offered(), mac_apps.shown()
    have = {ident for ident, name in names.items() if mac_apps.where(ident, name) is not None}
    if not names or not have and not mac_apps.possible():
        return
    buttons = []                                 # (each for all of them: the other one may still be at it)
    if offered.keys() - have and mac_apps.possible():
        buttons.append(("Add all", 80, lambda: _icons(owner, dict.fromkeys(offered, True), "mint_apps")))
    if have:
        buttons.append(("Take all away", 110, lambda: _icons(owner, dict.fromkeys(names, False), "mint_apps")))
    failed = [f"\n{name}: {why}." for ident, name in names.items() if (why := mac_apps.trouble(ident, ident in have))]
    made = owner._row_buttons(page, "Show as Mac apps", buttons,
                              hint="An icon in Applications for each app, to open it with ⌘Space or from the Dock."
                              + (f" {len(have)} of {len(names)} have one." if have else "") + "".join(failed))
    for button, (words, *_rest) in zip(made, buttons):
        button.setAccessibilityLabel_(f"{words}: Show as Mac apps")


# --- the apps that are added ------------------------------------------------------------------------------------------------

def known(key: str):
    """The app of a page "app:<id>": as it is on this Mac, or in the list."""
    ident = key.partition(":")[2]
    return mint_apps.get(ident) or mint_apps.catalogue().get(ident)


def search_rows() -> list:
    """For the search in Settings."""
    every = {**mint_apps.catalogue(), **mint_apps.installed()}
    return [(_sw.ADDED + app.id, "", f"Mint apps ▸ {app.name}", app.words) for app in every.values()]


def _keys(app) -> str:
    """The corner of a tile that is on: its first shortcut."""
    keys = [hotkeys.display(value) for _, value in mint_apps.shortcuts(app).values()]
    return keys[0] if keys else "On"


def _shows(owner, *keys) -> bool:
    return owner.window is not None and owner.page_key in keys


def _again(owner, *keys) -> None:
    """Main thread: draw the page anew if it is one of these."""
    if _shows(owner, *keys) and _sw._recorder[0] is None:
        for key in keys:
            _sw._FACTS_CACHE.pop(key, None)
        owner.refresh(keep_scroll=True)
    elif owner.window is not None:
        owner._fill_sidebar()                # (its card counts them, whatever page shows)


_followed: dict[str, float] = {}     # app -> until when what it says is followed


def _follow(owner, key: str, ident: str, said: dict, pause: float = 1.5, most: float = 180.0) -> None:
    """Behind the page, after a button of an app was pressed: what the app says may change (you allowed the camera). Draw it then."""
    from mint.app import lite_client
    running = _followed.get(ident, 0.0) > time.monotonic()
    _followed[ident] = time.monotonic() + most
    if running:
        return
    while time.monotonic() < _followed.get(ident, 0.0) and _shows(owner, key):
        time.sleep(pause)
        answer = lite_client.request("mint_apps", 1.5)
        now = (answer.get("apps") or {}).get(ident)
        if _sw._recorder[0] is None and answer.get("ok") and now is not None and now != said:    # (no page is drawn while a shortcut is recorded)
            said = now
            _sw.AppHelper.callAfter(_again, owner, key)
    _followed.pop(ident, None)


def _look(owner) -> None:
    """Behind the page: is there anything new in the list?"""
    key = owner.page_key

    def work() -> None:
        # A page drawn anew looks again: only for a new list, or when the Mint apps page (it alone has these words) says something else now.
        if mint_apps.look() or (owner.page_key == "mint_apps" and nothing_to_get() != getattr(owner, "_apps_said", "")):
            _sw.AppHelper.callAfter(_again, owner, key, "mint_apps")
    threading.Thread(target=work, daemon=True, name="mint-apps-list").start()


def get(owner, ident: str) -> None:
    """Install (or update) one: the tile and the page say how it goes."""
    if ident in mint_apps.working:
        return
    mint_apps.errors.pop(ident, None)
    mint_apps.working[ident] = "Installing…" if mint_apps.get(ident) is None else "Updating…"
    pages = ("mint_apps", _sw.ADDED + ident)

    def work() -> None:
        try:
            mint_apps.install(ident)
        except mint_apps.Refused:
            pass                             # (kept in errors: the page shows it)
        finally:
            mint_apps.working.pop(ident, None)
            _sw.AppHelper.callAfter(_again, owner, *pages)
    threading.Thread(target=work, daemon=True, name=f"mint-app-{ident}").start()
    _again(owner, *pages)


def app_facts(key: str) -> dict:
    """What its program says and what macOS allows (a reader thread)."""
    from mint.app import lite_client
    from mint.core import permissions
    app = known(key)
    if app is None or app.folder is None:
        return {}
    lite = lite_client.request("mint_apps", 1.5)
    ours = [kind for kind in app.needs if kind not in mint_apps.ITS_OWN]
    allowed = permissions.snapshot(kinds=ours, wait=2.0) if ours else {}
    return {"helper": bool(lite.get("ok")), "now": (lite.get("apps") or {}).get(app.id) or {}, "allowed": allowed}


def app_page(owner, page, facts: dict) -> None:
    app = known(owner.page_key)
    if app is None:                          # removed meanwhile (by voice)
        owner.page_key = "mint_apps"
        return globals()["page"](owner, page)
    owner._drawn["mint_apps"] = prefs.get("mint_apps")
    _head(owner, page, app, facts)
    if app.folder is None:
        _before(owner, page, app)
        return
    says = (facts.get("now") or {}).get("needs") or ()
    allowed = {**facts.get("allowed", {}), **{kind: "denied" for kind in mint_apps.ITS_OWN if kind in says}}
    missing = [kind for kind in app.needs if allowed.get(kind) in ("ask", "denied")
               and (kind not in mint_apps.ONCE_USED or kind in says)]
    if missing and mint_apps.is_on(app.id):
        page.section("Needs your OK")
        for kind in missing:
            owner._perm_row(page, kind, allowed[kind], mint_apps.NEEDS[kind] + ".", badge=False)
        own = [kind for kind in missing if kind in mint_apps.ITS_OWN]
        page.end(" ".join(([f"macOS asks for {prefs.name()}: its apps use the same permissions."] if own != missing else [])
                          + ([f"The camera is for {app.name} alone: switch on {app.name} in the list, not {prefs.name()}."] if own else [])))
    for title, note, rows in app.sections:
        page.section(title, icon=(app.symbol, app.tint))
        for row in rows:
            _option(owner, page, app, row, facts)
        page.end(note)
    _from_the_notch(owner, page, app)
    _about(owner, page, app)
    _look(owner)


def _from_the_notch(owner, page, app) -> None:
    """The app takes files that are dragged to the notch (mint/drops/mint_apps)."""
    if not app.files or not prefs.get("notch_mode") or prefs.get("notch_shelf") is False or prefs.get("notch_drag_files") is False:
        return
    from mint import drops
    switch = f"app:{app.id}"
    page.section("Drag to the notch", icon=(app.symbol, app.tint))
    card, top, x, h = page.row("Show it when I drag a file it can open", "Let the file go on its tile in the notch.", control_w=38)
    owner._switch(card, x, top + (h - 22) / 2, drops.is_on(switch), lambda on: drops.turn(switch, on)).setAccessibilityLabel_(
        "Show it when I drag a file it can open")
    page.end()


def _scene_card(page, key: str, symbol: str, tint: tuple) -> None:
    """The top of a page: the picture of its tile, as it is under the pointer."""
    band = _sw._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, page.y, page.width, SCENE_H))
    band.setWantsLayer_(True)
    band.layer().setCornerRadius_(14)
    band.layer().setMasksToBounds_(True)
    page.doc.addSubview_(band)
    scene = _band(band, key, symbol, tint, page.width)
    if scene is not None:
        scene.play(True, still=True)
    page.gap(SCENE_H + 12)


def _head(owner, page, app, facts: dict) -> None:
    """Its picture, what it is, and the one thing to do: install it, or switch it on or off."""
    ident, doing = app.id, mint_apps.working.get(app.id)
    _scene_card(page, _sw.ADDED + ident, app.symbol, app.tint)
    page.section()
    _sw._tint(page.card, app.tint, 0.10, 0.30)
    if app.text:
        page.text(app.text, size=12, alpha=0.8)
    failed = "" if doing else mint_apps.errors.get(ident, "")
    if app.folder is None:
        why = mint_apps.why_not(app)
        size = f"{max(1, round(app.size / 1000)):,} KB" if app.size < 1_000_000 else f"{app.size / 1_000_000:.1f} MB"
        hint = f"Couldn't install it: {failed}." if failed else f"{why}." if why else f"Free. Downloads {size}."
        if doing or why:
            owner._row_badge(page, app.name, doing or why, "info", hint=hint)
        else:
            owner._row_buttons(page, app.name, [("Install", 90, functools.partial(get, owner, ident), True)], hint=hint)
        page.end()
        return
    now, on = facts.get("now") or {}, mint_apps.is_on(ident)
    card, top, x, h = page.row(app.name, _state(app, on, facts), control_w=38, icon=_sw._symbol_icon(app.symbol, app.tint))

    def turned(value: bool) -> None:
        mint_apps.turn(ident, value)
        owner._drawn["mint_apps"] = prefs.get("mint_apps")
        _soon(owner, ident)
    switch = owner._switch(card, x, top + (h - 22) / 2, on, turned)
    switch.setAccessibilityLabel_(app.name)
    if on and now.get("stopped"):
        def again() -> None:
            from mint.app import lite_client
            threading.Thread(target=lambda: lite_client.request("mint_app_again", 2.0, id=ident), daemon=True).start()
            _soon(owner, ident)
        owner._row_buttons(page, "It stopped by itself several times", [("Start again", 110, again, True)])
    fresh = mint_apps.update_for(app)
    if fresh is not None:
        if doing:
            owner._row_badge(page, f"Version {fresh.version}", doing, "info")
        else:
            owner._row_buttons(page, f"Version {fresh.version} is out", [("Update", 90, functools.partial(get, owner, ident), True)],
                               hint=f"Couldn't update it: {failed}." if failed else "")
    page.end()


def _state(app, on: bool, facts: dict) -> str:
    now = facts.get("now") or {}
    if not on:
        return "Off. It takes no memory."
    why = mint_apps.why_not(app)
    if why:
        return why + "."
    if not facts.get("helper", True):
        return f"{prefs.name()}'s helper isn't running: it waits until it is back."
    return str(now.get("text") or "") or ("On." if now.get("ready") or not facts else "Stopped." if now.get("stopped") else "Starting…")


def _soon(owner, ident: str) -> None:
    """Its program starts or stops: look again when it has."""
    def work() -> None:
        time.sleep(1.2)
        _sw.AppHelper.callAfter(_again, owner, _sw.ADDED + ident)
    threading.Thread(target=work, daemon=True, name="mint-app-look").start()


def _before(owner, page, app) -> None:
    """What to know before installing it."""
    if app.features:
        page.section("What it does", icon=("sparkles", app.tint))
        for line in app.features:
            page.row(line)
        page.end()
    page.section("What it may do on your Mac", icon=("hand.raised.fill", app.tint))
    for kind in app.needs:
        from mint.core import permissions
        page.row(permissions.title(kind), mint_apps.NEEDS[kind] + ".", icon=f"perm:{kind}")
    if not app.needs:
        page.row("No permissions", "It can't see your screen or change your windows.")
    page.end(app.privacy)
    _about(owner, page, app)


def _about(owner, page, app) -> None:
    page.section("About", icon=("info.circle.fill", app.tint))
    page.row(f"{app.name} {app.version}", f"By {app.author}. Free and open source." + (f" {app.credits}" if app.credits else ""))
    if app.folder is not None:
        if mint_apps.auto():                 # (off for all of them: that switch is on the page before)
            def updates(on: bool) -> None:
                mint_apps.set_auto(app.id, on)
                owner._drawn["mint_apps"] = prefs.get("mint_apps")
            card, top, x, h = page.row("Update automatically", "A new version goes in while you're away from the Mac.", control_w=38)
            owner._switch(card, x, top + (h - 22) / 2, mint_apps.auto(app.id), updates).setAccessibilityLabel_("Update automatically")

        def gone() -> None:
            owner.select("mint_apps")

            def work() -> None:
                mint_apps.remove(app.id)
                _sw.AppHelper.callAfter(_again, owner, "mint_apps")
            threading.Thread(target=work, daemon=True, name="mint-app-remove").start()
        icon_rows(owner, page, app.id, owner.page_key)
        owner._row_buttons(page, "Remove it from this Mac", [("Remove", 90, gone)],
                           hint="Its settings and what you made in it go too. You can install it again any time.")
    page.end(app.privacy if app.folder is not None else "")


def _option(owner, page, app, row, facts: dict) -> None:
    def keep(value) -> None:
        mint_apps.set_value(app, row.key, value)
        owner._drawn["mint_apps"] = prefs.get("mint_apps")

    if row.kind == "button":
        if not mint_apps.is_on(app.id):
            page.row(row.title, f"Switch {app.name} on first.")
            return

        def ask() -> None:
            from mint.app import lite_client
            def work() -> None:
                lite_client.request("mint_app", 3.0, id=app.id, do=row.command)
                _follow(owner, _sw.ADDED + app.id, app.id, facts.get("now") or {})
            threading.Thread(target=work, daemon=True, name="mint-app-do").start()
        owner._row_buttons(page, row.title, [(row.label, max(90, _sw._text_width(row.label, 13) + 34), ask)], hint=row.hint)
        return
    have = mint_apps.value(app, row.key)
    if row.kind == "switch":
        card, top, x, h = page.row(row.title, row.hint, control_w=38)
        owner._switch(card, x, top + (h - 22) / 2, have, keep).setAccessibilityLabel_(row.title)
    elif row.kind == "choice":
        values = [value for value, _ in row.options]
        w = _sw.settings_art.fit_width(_sw._menu(_sw.settings_art.popup(AppKit.NSMakeRect(0, 0, 160, 26)), row.options), 160,
                                       page.width * 0.55)
        card, top, x, h = page.row(row.title, row.hint, control_w=w)
        popup = _sw._menu(_sw.settings_art.popup(AppKit.NSMakeRect(x, top + (h - 26) / 2, w, 26)), row.options)
        _sw.settings_art.fit(popup, w)
        popup.selectItemAtIndex_(values.index(have))
        popup.setAccessibilityLabel_(row.title)
        owner._on(popup, lambda c: keep(values[c.indexOfSelectedItem()]))
        card.addSubview_(popup)
    elif row.kind == "apps":
        app_list(owner, page, row.title, row.hint, have, keep, mint_apps.APPS_MOST,
                 lambda: _again(owner, _sw.ADDED + app.id))
    else:
        _shortcut(owner, page, app, row, have, facts)


def _app_at(bundle: str) -> str:
    """Where an app is on this Mac ("" = it isn't)."""
    url = AppKit.NSWorkspace.sharedWorkspace().URLForApplicationWithBundleIdentifier_(bundle)
    return str(url.path()) if url is not None else ""


def _app_name(path: str) -> str:
    name = str(AppKit.NSFileManager.defaultManager().displayNameAtPath_(path))
    return name[:-4] if name.endswith(".app") else name


def _app_picture(path: str):
    def draw(card, x, y, size) -> None:
        view = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(x - 2, y - 2, size + 4, size + 4))
        view.setImage_(AppKit.NSWorkspace.sharedWorkspace().iconForFile_(path))
        card.addSubview_(view)
    return draw


def _to_add(have: list) -> list:
    """[(name, bundle, path)] of the apps that can go in a list: those in the usual folders, and any that is open now."""
    from mint.tools import connectors
    found = {bundle: info["path"] for bundle, info in connectors.installed_apps().items()}
    for app in AppKit.NSWorkspace.sharedWorkspace().runningApplications():
        if app.activationPolicy() == AppKit.NSApplicationActivationPolicyRegular and app.bundleIdentifier() and app.bundleURL():
            found.setdefault(str(app.bundleIdentifier()), str(app.bundleURL().path()))
    return sorted(((_app_name(path), bundle, path) for bundle, path in found.items()
                   if bundle not in have and bundle != "com.apple.finder" and mint_apps._BUNDLE.fullmatch(bundle)),
                  key=lambda item: item[0].lower())


def _pop(menu, button) -> None:
    menu.popUpMenuPositioningItem_atLocation_inView_(None, AppKit.NSMakePoint(0, button.frame().size.height + 2), button)


def app_list(owner, page, title: str, hint: str, have: list, keep, most: int, again) -> None:
    """Which apps: each on a row of its own, and a button with the others. (One that is no longer on this Mac stays in the
    list, unseen.)"""
    def change(new: list) -> None:
        keep(new)
        _sw.AppHelper.callAfter(again)

    def add(button) -> None:
        menu = AppKit.NSMenu.alloc().initWithTitle_("")
        menu.setAutoenablesItems_(False)
        for name, bundle, path in _to_add(have):
            item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(name, "changed:", "")
            item.setTarget_(owner.target)
            icon = AppKit.NSWorkspace.sharedWorkspace().iconForFile_(path).copy()
            icon.setSize_(AppKit.NSMakeSize(16, 16))
            item.setImage_(icon)
            owner._handlers[objc.pyobjc_id(item)] = lambda _c, b=bundle: change([*have, b])
            menu.addItem_(item)
        _pop(menu, button)
    here = [(b, path) for b, path in ((b, _app_at(b)) for b in have) if path]
    card, top, x, h = page.row(title, hint or ("" if here else "None yet."), control_w=110)
    if len(have) < most:
        button = owner._button(card, "Add", x, top + (h - 28) / 2, 110, lambda: None)
        button.setAccessibilityLabel_(f"Add to {title}")
        owner._on(button, add)
    for bundle, path in here:
        name = _app_name(path)
        made = owner._row_buttons(page, name, [("Remove", 90, lambda b=bundle: change([o for o in have if o != b]))],
                                  icon=_app_picture(path))
        made[0].setAccessibilityLabel_(f"Remove {name}")


def _shortcut(owner, page, app, row, have: str, facts: dict) -> None:
    from mint.tools import windows
    hint = row.hint
    if have and windows.clashes(have):
        hint = "Mint already uses these keys."
    elif have and row.key in ((facts.get("now") or {}).get("taken") or ()):
        hint = "Something else on this Mac uses these keys."
    card, top, x, h = page.row(row.title, hint, control_w=222)
    button = owner._button(card, "", x, top + (h - 28) / 2, 150, lambda: None)
    button.setTitle_(hotkeys.display(have) or "Not set")

    def change(value: str) -> None:
        _sw.cancel_recording()
        mint_apps.set_value(app, row.key, value)
        owner._drawn["mint_apps"] = prefs.get("mint_apps")
        _sw.AppHelper.callAfter(_again, owner, _sw.ADDED + app.id)
        _soon(owner, app.id)                 # (whether macOS gave the keys is known a moment later)

    def record(_control) -> None:
        def done(value) -> None:
            button.setTitle_(hotkeys.display(have) or "Not set") if value is None else change(value)
        _sw.record_keys(False, button.setTitle_, done)
    owner._on(button, record)
    owner._button(card, "Clear", x + 158, top + (h - 28) / 2, 64, lambda: change(""))
