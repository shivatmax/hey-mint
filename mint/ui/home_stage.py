# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Home on the stage of "Customize your notch" (notch_studio.py): Mint with its words and round buttons where they are in the
notch, and what is beside them when it isn't widgets. The week and the battery are the notch's own views, so they can't differ.

show() draws it, under() and place() tell which round button is at a point and where one let go there belongs.
"""

from __future__ import annotations

import logging

import AppKit

from mint.core import prefs
from mint.ui import gfx, notch
from mint.ui.hud import READY
from mint.widgets import home

log = logging.getLogger("mint.ui.home_stage")

TALL = 150.0
MARGIN = 16.0                            # from the notch's edge to what is in it
ROUND_Y = 111.0                          # the middle of the round buttons, from the top
FACE = notch.FACE * notch.PANE_FACE


class MintHomeStageView(AppKit.NSView):
    def isFlipped(self):
        return True


def wide(side: str) -> float:
    """How wide Home's contents are with this beside Mint (widgets: it depends on them)."""
    return (notch.notch.alone_w() if notch.beside(side) == "none" else notch.HOME_W) - 2 * MARGIN


def _words(x: float, y: float, w: float, h: float, size: float, weight, alpha: float, lines: int = 1):
    label = AppKit.NSTextField.wrappingLabelWithString_("") if lines > 1 else AppKit.NSTextField.labelWithString_("")
    label.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, weight))
    label.setTextColor_(AppKit.NSColor.colorWithWhite_alpha_(1.0, alpha))
    label.setSelectable_(False)
    label.setFrame_(AppKit.NSMakeRect(x, y, w, h))
    return label


class HomeStage:
    def __init__(self) -> None:
        self.view = MintHomeStageView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 10, TALL))
        self.view.setWantsLayer_(True)
        self.view.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua))
        self.pane = MintHomeStageView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, notch.PLAYER_W, TALL))
        self.view.addSubview_(self.pane)
        self.view.setHidden_(True)
        self.orb = self.title = None
        self.rounds: dict = {}                   # key -> its view
        self.side, self.beside = "", None

    def _mint(self) -> None:
        """Mint as it sits there: its face, a title and a line under it."""
        from mint.ui.orb import Orb
        box = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 14, 48, 48))
        box.setWantsLayer_(True)
        self.pane.addSubview_(box)
        self.orb = Orb(box.layer(), (24, 24), FACE)
        for layer in (self.orb.ring, self.orb.spinner, self.orb.progress_ring):
            layer.removeAllAnimations()
            layer.setHidden_(True)
        self.orb.apply_state("awake")
        x = FACE + 14
        title = _words(x, 8, notch.PLAYER_W - x, 22, 15, AppKit.NSFontWeightSemibold, 0.95)
        self.title = title
        line = _words(x, 34, notch.PLAYER_W - x, 32, 11.5, AppKit.NSFontWeightMedium, 0.55, lines=2)
        line.setStringValue_("What Mint says shows here, and the player while music plays.".replace("Mint", prefs.name(), 1))
        self.pane.addSubview_(title)
        self.pane.addSubview_(line)

    def _round(self, key: str):
        symbol = next(symbol for one, symbol, _ in home.BUTTONS if one == key)
        view = MintHomeStageView.alloc().initWithFrame_(AppKit.NSMakeRect(0, ROUND_Y - notch.BTN / 2, notch.BTN, notch.BTN))
        view.setWantsLayer_(True)
        view.layer().setCornerRadius_(notch.BTN / 2)
        view.layer().setBackgroundColor_(gfx.cg((1.0, 1.0, 1.0), 0.15))
        art = AppKit.NSImageView.alloc().initWithFrame_(view.bounds())
        art.setImage_(gfx.symbol(symbol, 14))
        art.setContentTintColor_(AppKit.NSColor.colorWithWhite_alpha_(1.0, 0.96))
        view.addSubview_(art)
        return view

    def show(self, now: dict | None, x: float, y: float, w: float) -> None:
        """now: Home (None: a board is on the stage). x, y, w: where its contents are on the stage."""
        self.view.setHidden_(now is None)
        if now is None:
            return
        if self.orb is None:
            self._mint()
        self.title.setStringValue_("Mic off" if prefs.muted() else "Listening" if prefs.voice() else READY)
        self.view.setFrame_(AppKit.NSMakeRect(x, y, w, TALL))
        self.pane.setFrameOrigin_(AppKit.NSMakePoint((w - notch.PLAYER_W) / 2 if notch.beside(now["side"]) == "none" else 0, 0))
        self.order = home.seen(now)
        for key in set(self.rounds) - set(self.order):
            self.rounds.pop(key).removeFromSuperview()
        for n, key in enumerate(self.order):
            spot = AppKit.NSMakePoint(n * notch.STEP, ROUND_Y - notch.BTN / 2)
            if key not in self.rounds:
                self.rounds[key] = self._round(key)
                self.pane.addSubview_(self.rounds[key])
                self.rounds[key].setFrameOrigin_(spot)
            elif self.rounds[key].frame().origin.x != spot.x:
                self.rounds[key].animator().setFrameOrigin_(spot)
        self._beside(now["side"], w)

    order: list = []

    def _beside(self, side: str, w: float) -> None:
        """The week or the battery, as the notch shows it."""
        from mint.ui import notch_battery, notch_calendar
        side = "none" if side == "widgets" else notch.beside(side)
        if side != self.side:
            if self.beside is not None:
                self.beside.removeFromSuperview()
            self.side, self.beside = side, None
            if side != "none":
                try:
                    self.beside, _ = {"calendar": notch_calendar, "battery": notch_battery}[side].view(notch.SIDE_W, notch.BODY_H - 16)
                    self.view.addSubview_(self.beside)
                except Exception:
                    log.debug("beside Mint", exc_info=True)
        if self.beside is not None:
            self.beside.setFrameOrigin_(AppKit.NSMakePoint(w - notch.SIDE_W, 4))

    # --- the round buttons under the pointer

    def _at(self, x: float, y: float) -> tuple[float, float]:
        a, b = self.view.frame().origin, self.pane.frame().origin
        return x - a.x - b.x, y - a.y - b.y

    def under(self, x: float, y: float) -> str:
        """The round button at this point of the stage ("" = none)."""
        x, y = self._at(x, y)
        n = int(x // notch.STEP)
        return self.order[n] if abs(y - ROUND_Y) <= notch.BTN / 2 + 2 and 0 <= n < len(self.order) and x % notch.STEP <= notch.BTN + 2 else ""

    def place(self, x: float) -> int:
        """The place in their order of one held at x."""
        return max(0, min(len(self.order) - 1, int(self._at(x, 0)[0] // notch.STEP)))

    def spoken(self, move, parent) -> list:
        """For VoiceOver: each round button, to move left and right. move(key, by)."""
        from mint.ui.card_view import MintCardElement
        out, frame, pane = [], self.view.frame(), self.pane.frame().origin
        titles = {key: title for key, _, title in home.BUTTONS}
        for n, key in enumerate(self.order):
            element = MintCardElement.alloc().init()
            element.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
            element.setAccessibilityLabel_(f"{titles[key]}, round button {n + 1} of {len(self.order)}")
            element.setAccessibilityParent_(parent)
            y = frame.origin.y + ROUND_Y - notch.BTN / 2
            element.setAccessibilityFrameInParentSpace_(AppKit.NSMakeRect(
                frame.origin.x + pane.x + n * notch.STEP, parent.bounds().size.height - y - notch.BTN, notch.BTN, notch.BTN))
            element.press = lambda: None
            element.setAccessibilityCustomActions_([
                AppKit.NSAccessibilityCustomAction.alloc().initWithName_handler_(name, lambda k=key, by=by: (move(k, by), True)[1])
                for name, by in (("Move left", -1), ("Move right", 1))])
            out.append(element)
        return out

    def drop(self) -> None:
        for view in (*self.rounds.values(), self.beside):
            if view is not None:
                view.removeFromSuperview()
        self.rounds, self.beside, self.orb = {}, None, None
        self.view.removeFromSuperview()
