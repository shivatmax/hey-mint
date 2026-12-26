# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The versions in "Customize your notch" (notch_studio.py), in the place of the gallery.

    Versions   Click one to use it.                                    [Reset v] [Done]
    [ + Save as a new version ] [Work, today 14:05 …] [Before you switched]
    Ready to use
    [Mint's own] [Calm] [Work day] …

Each is a card with a small picture of it: Home on the left, its first board on the right, every widget in its own colour.
What they are and how they are kept: mint/widgets/versions.py.
"""

from __future__ import annotations

import datetime as dt
import math

import AppKit
import objc

from mint import widgets
from mint.ui import gfx
from mint.widgets import boards, home, kit, versions

CARD_W, PIC_H, CARD_H, GAP = 233.0, 62.0, 104.0, 12.0
GREY = (0.62, 0.66, 0.74)


class MintVersionsFlat(AppKit.NSView):
    def isFlipped(self):
        return True


class MintVersionCard(AppKit.NSView):
    """One version: its picture, name and when. A click uses it."""
    press = one = None
    over = on = False

    def isFlipped(self):
        return True

    def acceptsFirstMouse_(self, event):
        return True

    def acceptsFirstResponder(self):
        """With the Tab key, not a click: a click may end a name being typed, and then the cards are drawn anew."""
        event = AppKit.NSApplication.sharedApplication().currentEvent()
        return self.press is not None and (event is None or event.type() != AppKit.NSEventTypeLeftMouseDown)

    def canBecomeKeyView(self):
        return self.press is not None

    def drawFocusRingMask(self):
        AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(self.focusRingMaskBounds(), 12, 12).fill()

    def focusRingMaskBounds(self):
        return AppKit.NSMakeRect(1, 1, self.bounds().size.width - 2, PIC_H - 2)

    def becomeFirstResponder(self):
        self.scrollRectToVisible_(self.bounds())
        return True

    def keyDown_(self, event):
        if self.press is not None and event.charactersIgnoringModifiers() in (" ", "\r", "\x03"):
            self.press()
        elif event.keyCode() == 53:                                 # Esc
            self.window().cancelOperation_(self)
        else:
            objc.super(MintVersionCard, self).keyDown_(event)

    def updateTrackingAreas(self):
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)
        self.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingActiveInKeyWindow, self, None))
        objc.super(MintVersionCard, self).updateTrackingAreas()

    def mouseEntered_(self, event):
        self.over = True
        self.setNeedsDisplay_(True)

    def mouseExited_(self, event):
        self.over = False
        self.setNeedsDisplay_(True)

    def mouseDown_(self, event):
        pass

    def mouseUp_(self, event):
        if self.press is not None and AppKit.NSPointInRect(self.convertPoint_fromView_(event.locationInWindow(), None), self.bounds()):
            self.press()

    def accessibilityPerformPress(self):
        if self.press is not None:
            self.press()
        return True

    def drawRect_(self, rect):
        w = self.bounds().size.width
        frame = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(AppKit.NSMakeRect(1, 1, w - 2, PIC_H - 2), 12, 12)
        if self.one is None:                                        # (Save this version)
            AppKit.NSColor.labelColor().colorWithAlphaComponent_(0.10 if self.over else 0.05).set()
            frame.fill()
            frame.setLineDash_count_phase_([5.0, 4.0], 2, 0)
            AppKit.NSColor.labelColor().colorWithAlphaComponent_(0.35).set()
            frame.setLineWidth_(1.0)
            frame.stroke()
            return
        AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(0.06, 0.06, 0.07, 1).set()
        frame.fill()
        _picture(self.one, 10, 8, w - 20, PIC_H - 16)
        if self.on or self.over:
            (_color(kit.TINTS["mint"], 1.0) if self.on else AppKit.NSColor.labelColor().colorWithAlphaComponent_(0.35)).set()
            frame.setLineWidth_(2.0 if self.on else 1.0)
            frame.stroke()


def _color(rgb, alpha: float):
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*rgb, alpha)


def _block(x: float, y: float, w: float, h: float, color, r: float = 3.0) -> None:
    color.set()
    r = min(r, w / 2, h / 2)
    AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(AppKit.NSMakeRect(x, y, w, h), r, r).fill()


def _cells(packed: list, cols: int, x: float, y: float, w: float, h: float) -> None:
    """Widgets as blocks in their own colour."""
    rows = max([2, *(r + ih for _, _, r, _, ih in packed)])
    cw, ch = (w - (cols - 1) * 2) / cols, (h - (rows - 1) * 2) / rows
    for item, c, r, iw, ih in packed:
        widget = widgets.get(item["w"])
        rgb = kit.rgb(widget.tint, "grey") if widget is not None else GREY
        _block(x + c * (cw + 2), y + r * (ch + 2), iw * cw + (iw - 1) * 2, ih * ch + (ih - 1) * 2, _color(rgb, 0.85))


def _picture(one: dict, x: float, y: float, w: float, h: float) -> None:
    """Home, and the first board beside it."""
    half, made = (w - 12) / 2, one["home"]
    boarded = one["show"]["boards"]
    if not boarded:
        x += half / 2 + 6                                       # (only Home: in the middle)
    white = AppKit.NSColor.whiteColor()
    alone = made["side"] == "none"
    left = x + half / 4 if alone else x                             # (nothing beside Mint: it sits in the middle)
    _block(left + 2, y + 5, 13, 13, _color(kit.TINTS["mint"], 0.95), 7)
    _block(left + 19, y + 7, 22, 3, white.colorWithAlphaComponent_(0.7), 1.5)
    _block(left + 19, y + 13, 16, 3, white.colorWithAlphaComponent_(0.35), 1.5)
    for n in range(len(made["buttons"])):
        _block(left + 2 + n * 6.6, y + h - 9, 5, 5, white.colorWithAlphaComponent_(0.5), 2.5)
    side = x + half / 2 + 2
    if made["side"] == "widgets":
        _cells(boards.pack(made["items"], made["cols"], home.MINT), made["cols"], x, y, half, h)
    elif made["side"] == "calendar":
        for n in range(5):
            _block(side + n * 10, y + 4, 7, 7, _color(kit.TINTS["red"], 0.9) if n == 1 else white.colorWithAlphaComponent_(0.3), 2)
        for n in range(2):
            _block(side, y + 18 + n * 11, half / 2 - 6, 7, white.colorWithAlphaComponent_(0.22), 2)
    elif made["side"] == "battery":
        _block(side + 6, y + 14, 36, 17, _color(kit.TINTS["green"], 0.85), 4)
        _block(side + 43, y + 19, 3, 7, _color(kit.TINTS["green"], 0.85), 1)
    if not boarded:
        return
    _block(x + half + 5.5, y + 4, 1, h - 8, white.colorWithAlphaComponent_(0.15), 0.5)
    board = one["boards"][0]
    _cells(boards.pack(board["items"], board["cols"]), board["cols"], x + half + 12, y, half, h)


def when(at: float, now: dt.datetime | None = None) -> str:
    """"Today 14:05", "Yesterday 9:30", "3 Dec"."""
    if not at:
        return ""
    then, now = dt.datetime.fromtimestamp(at), now or dt.datetime.now()
    clock = f"{then.hour}:{then:%M}"
    days = (now.date() - then.date()).days
    return f"Today {clock}" if days == 0 else f"Yesterday {clock}" if days == 1 else f"{then.day} {then:%b}" + (f" {then.year}" if then.year != now.year else "")


def what(one: dict) -> str:
    if not one["show"]["boards"]:
        return "Home only"
    names = [b["name"] for b in one["boards"]]
    return ", ".join(names[:2]) + (f" and {len(names) - 2} more" if len(names) > 2 else "")


class VersionsPane:
    def __init__(self, studio, w: float, h: float) -> None:
        from mint.ui.notch_studio import _label
        self.studio, self.label = studio, _label
        self.view = MintVersionsFlat.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, w, h))
        self.view.addSubview_(_label("Versions", 18, 4, 80, 20, 14, bold=True))
        self.view.addSubview_(_label("Your boards, Home and what shows with your apps, all together. Click one to use it.", 98, 6, 560, 16, 11.5, dim=True))
        done = self._button("Done", w - 16 - 74, 74, lambda _: studio.show_versions(False))
        self.reset = self._button("Reset", w - 16 - 74 - 6 - 74, 74, lambda c: studio._menu(studio.reset_rows(), c))
        self.reset.setToolTip_("Back to how it came: this one, or everything")
        for one in (done, self.reset):
            self.view.addSubview_(one)
        scroll = self.scroll = AppKit.NSScrollView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 32, w, h - 32))
        scroll.setDrawsBackground_(False)
        scroll.setHasVerticalScroller_(True)
        scroll.setAutohidesScrollers_(True)
        self.sheet = MintVersionsFlat.alloc().initWithFrame_(scroll.bounds())
        scroll.setDocumentView_(self.sheet)
        self.view.addSubview_(scroll)
        self.looks: list[dict] = []
        self.cards: dict = {}                                       # a version's id, or a look's key -> its card
        self.dots: dict = {}                                        # a version's id -> its "more" button
        self.shown, self.like = None, False

    def _button(self, title: str, x: float, w: float, fn):
        button = AppKit.NSButton.buttonWithTitle_target_action_(title, None, None)
        button.setBezelStyle_(AppKit.NSBezelStyleRounded)
        button.setFrame_(AppKit.NSMakeRect(x, 0, w, 28))
        return self.studio._on(button, fn)

    def drop(self) -> None:
        self._clear()
        self.view.removeFromSuperview()
        self.studio = self.reset = None

    def _clear(self) -> None:
        for card in self.cards.values():
            card.press = card.one = None
            for area in list(card.trackingAreas()):
                card.removeTrackingArea_(area)
        self.cards, self.dots = {}, {}
        for view in list(self.sheet.subviews()):
            view.removeFromSuperview()

    # --- drawing

    def draw(self) -> None:
        """As the setting is now. Nothing is drawn anew when nothing of it changed."""
        now, every, self.looks = versions.now(), versions.every(), versions.looks()
        using = versions.in_use()
        on = next((one.get("id") or one["key"] for one in (*([using] if using else []), *(o for o in every if not o["last"]), *self.looks, *every) if versions.same(now, one)), "")
        like = bool(using) and on != using["id"]                      # (it looks like that one, but Save goes on with another)
        shown = every, on, like, self.looks
        if shown == self.shown:
            return
        self.shown, self.like = shown, like
        window = self.view.window()
        here = next((key for key, card in self.cards.items() if window is not None and window.firstResponder() is card), None)
        self._clear()
        y = 4.0
        full = sum(not one["last"] for one in every) >= versions.MOST
        rows = [("save", None, "Save as a new version", f"{versions.MOST} is the most: delete one first" if full else "How your notch is now")]
        rows += [(one["id"], one, one["name"], f"{when(one['at'])} · {what(one)}") for one in every]
        y = self._grid(rows, y, on, full)
        self.sheet.addSubview_(self.label("Ready to use", 18, y + 2, 300, 18, 12.5, bold=True))
        y = self._grid([(look["key"], look, look["name"], look["about"]) for look in self.looks], y + 26, on, full, lines=2)
        self.sheet.setFrameSize_(AppKit.NSMakeSize(self.view.frame().size.width, max(y, self.scroll.frame().size.height)))
        if here in self.cards:                                      # (the keyboard stays where it was)
            window.makeFirstResponder_(self.cards[here])

    def _grid(self, rows: list, y: float, on: str, full: bool, lines: int = 1) -> float:
        high = CARD_H + (lines - 1) * 13
        for n, (key, one, name, under) in enumerate(rows):
            r, c = divmod(n, 4)
            card = MintVersionCard.alloc().initWithFrame_(AppKit.NSMakeRect(16 + c * (CARD_W + GAP), y + r * high, CARD_W, high - 6))
            card.one, card.on = one, key == on
            if one is None:
                card.press = None if full else self.save
                art = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(CARD_W / 2 - 14, PIC_H / 2 - 14, 28, 28))
                art.setImage_(gfx.symbol("plus", 17))
                art.setContentTintColor_(AppKit.NSColor.tertiaryLabelColor() if full else AppKit.NSColor.labelColor())
                card.addSubview_(art)
            else:
                card.press = lambda one=one, name=name: self.studio.use(versions.fresh(one) if "key" in one else one, name)
            own = one is not None and "id" in one
            room = CARD_W - 8 - (30 if own else 0)
            title = self.label(name, 4, PIC_H + 3, room, 16, 12, bold=True)
            card.addSubview_(title)
            state = "Like this now" if self.like else "In use"
            under = f"{state} · {under}" if card.on else under
            words = self.label(under, 4, PIC_H + 20, room, 15, 10.5, dim=True, lines=lines)
            words.setMaximumNumberOfLines_(lines)
            card.addSubview_(words)
            card.setToolTip_(f"{name}\n{under}")
            card.setAccessibilityElement_(True)
            card.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
            card.setAccessibilityLabel_(name if one is None else f"{name}, {state[0].lower()}{state[1:]}" if card.on else f"Use {name}")
            card.setAccessibilityHelp_(under)
            card.setAccessibilityEnabled_(card.press is not None)
            self.sheet.addSubview_(card)
            if own:                                                 # (beside the card, not in it: VoiceOver finds both)
                dots = AppKit.NSButton.buttonWithImage_target_action_(gfx.symbol("ellipsis", 11), None, None)
                dots.setBordered_(False)
                at = card.frame().origin
                dots.setFrame_(AppKit.NSMakeRect(at.x + CARD_W - 30, at.y + PIC_H + 4, 28, 24))
                dots.setAccessibilityLabel_(f"More for {name}")
                self.studio._on(dots, lambda _, i=key: self._more(i))
                self.sheet.addSubview_(dots)
                self.dots[key] = dots
            self.cards[key] = card
        return y + math.ceil(len(rows) / 4) * high + 4

    # --- what can be done with one

    def save(self) -> None:
        self.studio.save_new()

    def _more(self, ident: str) -> None:
        one = versions.get(ident)
        sender = self.dots.get(ident)                               # (something just typed may have drawn the cards anew: it is there now)
        if one is None or sender is None:
            return
        rows = [("Use it", lambda: self.studio.use(one, one["name"]))]
        if one["last"]:
            rows.append(("Keep it as a version", None if versions.full() else lambda: self._keep(ident)))
        else:
            rows += [("Rename", lambda: self.studio.rename_version(ident)), ("Save how it is now here", lambda: self._replace(ident))]
        self.studio._menu([*rows, None, ("Delete", lambda: self._delete(ident))], sender)

    def _keep(self, ident: str) -> None:
        one = versions.get(ident)
        if one is not None:
            self.studio.change_version(ident, {**one, "last": False})
            self.studio.rename_version(ident)

    def _replace(self, ident: str) -> None:
        import time
        one = versions.get(ident)
        if one is not None:
            self.studio.change_version(ident, {**one, **versions.now(), "at": time.time()}, go_on=True)
            self.studio.hint.setStringValue_(f"“{one['name']}” is how the notch is now. ⌘Z takes it back.")

    def _delete(self, ident: str) -> None:
        self.studio.change_version(ident, None)
        self.studio.hint.setStringValue_("Deleted. ⌘Z brings it back.")
