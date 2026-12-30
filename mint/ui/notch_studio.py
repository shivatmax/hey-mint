# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Customize your notch: a window with the notch as it opens, to arrange with the pointer.

    ┌──────────────── the notch, live ────────────────┐      drag a widget to move it, its corner to resize it,
    │  music …      next events …                     │      × or out of the notch to take it off;
    │  clock  timer  sound                            │◢     the notch's own corner makes it wider and taller
    └─────────────────────────────────────────────────┘
     [Home|Boards|With apps]  Everyday  Work  +  ···         the boards, or what Home shows with which apps     [Versions] [Save]
     [gallery: every widget, drawn as it looks]  [options of the one that is picked]      (or the versions: notch_versions.py)

What is changed is in the real notch at once (notch_board listens to the setting); ⌘Z takes it back. Save keeps all of it as a version
under a name. The boards, and following the apps, each have a switch: off, the window says so and offers nothing to arrange.
The preview is notch_board.Board, so it can't look different from the notch. Home is on the stage like a board, with Mint and its
round buttons drawn where they are (home_stage.py); so is a group of apps (mint/widgets/moments.py), which is Home with its own
widgets. A click on "Add a link" in a card, or on a quick link of a widget that is picked already, opens the link's box (link_editor.py).
Several widgets can take turns in one place (studio_place.py): the dots on it go from one to the next.
Nothing runs while the window is closed.
"""

from __future__ import annotations

import logging
import math
import time

import AppKit
import objc
import Quartz
from PyObjCTools import AppHelper

from mint import widgets
from mint.core import prefs
from mint.ui import gfx, home_stage, kinetics, look, notch_board
from mint.ui.card_view import MintCardView
from mint.ui.notch_board import CELL_H, GAP, SIDE, TOP, Board, Item, board_height, board_width, cell_of
from mint.ui.notch_versions import VersionsPane
from mint.ui.studio_ask import Ask
from mint.ui.studio_place import SIZE_WORDS, Place, join, leave, link_hours, never, title
from mint.widgets import boards, home, kit, moments, versions

log = logging.getLogger("mint.ui.notch_studio")

W, STAGE_H, BAR_H, LOW_H = 1000.0, 396.0, 46.0, 262.0
H = STAGE_H + BAR_H + LOW_H
HEAD = 40.0                              # the notch's header row, above a board
INSPECT_W = 316.0
KINDS = (("ask", "Ask Mint"), ("shortcut", "Run a shortcut"), ("link", "Open a link"), ("app", "Open an app"))
SYMBOLS = (("sparkles", "Sparkles"), ("sun.max.fill", "Sun"), ("bolt.fill", "Bolt"), ("link", "Link"), ("house.fill", "House"),
           ("envelope.fill", "Letter"), ("phone.fill", "Phone"), ("doc.text.fill", "Page"), ("folder.fill", "Folder"),
           ("cart.fill", "Shopping"), ("music.note", "Music"), ("gamecontroller.fill", "Games"), ("heart.fill", "Heart"),
           ("lightbulb.fill", "Light"), ("camera.fill", "Camera"), ("rectangle.3.group", "Windows"), ("star.fill", "Star"))
UNDO = 60
NO_ROOM = {"calendar": "There is no room for your calendar with these. Take one off, then add Your week.",
           "battery": "There is no room for the battery with these. Take one off, then add Battery."}
FULL_HOME = "Home is full. Take something off, or make it wider."
FULL_BEFORE = "No room with the widgets you had here before. See them with Beside {}: Widgets you pick."
SWITCHES = {"boards": "Boards in the notch", "apps": "Follow the app I use"}
OFF = {"boards": ("Your boards are off", "The notch shows Home, without the tab for boards. What you made is kept."),
       "apps": ("The notch doesn’t follow your apps", "Home is the same with every app. Turned on, it shows the sound with Spotify, your agents with the Terminal, and so on.")}
VERSIONS, APPS = "versions", "apps"      # open_studio(board=...): the window with the versions, or the first group of apps


class MintStudioFlat(AppKit.NSView):
    def isFlipped(self):
        return True


class MintStudioWindow(AppKit.NSWindow):
    owner = None

    def canBecomeKeyWindow(self):
        return True

    def cancelOperation_(self, sender):
        if self.owner is not None:
            self.owner.escape()

    def sendEvent_(self, event):
        # A click anywhere else ends what is being typed, also one on nothing: first, so that it lands on what is there then.
        if event.type() == AppKit.NSEventTypeLeftMouseDown and self.owner is not None and self.owner.clicked_away(event):
            self.owner.put_in()
        objc.super(MintStudioWindow, self).sendEvent_(event)

    def performKeyEquivalent_(self, event):
        keys = event.modifierFlags() & AppKit.NSEventModifierFlagDeviceIndependentFlagsMask
        letter = (event.charactersIgnoringModifiers() or "").lower()
        if keys & AppKit.NSEventModifierFlagCommand and self.owner is not None:
            if letter == "z" and self.owner.asking is None and not isinstance(self.firstResponder(), AppKit.NSTextView):
                self.owner.undo(bool(keys & AppKit.NSEventModifierFlagShift))
                return True
            if letter == "w":
                self.performClose_(None)
                return True
        return objc.super(MintStudioWindow, self).performKeyEquivalent_(event)


class MintStudioAct(AppKit.NSObject):
    """A control's target: calls a function with the control."""

    def fire_(self, sender):
        try:
            self.fn(sender)
        except Exception:
            log.exception("studio")

    def controlTextDidEndEditing_(self, note):
        self.fire_(note.object())


class MintStudioKeeper(AppKit.NSObject):
    """The window's delegate."""

    def windowWillClose_(self, note):
        self.studio.closed()

    def windowDidDeminiaturize_(self, note):
        self.studio.board.live.fresh()          # (nothing was read meanwhile)

    def appShown_(self, note):
        if self.studio.window is not None:
            self.studio.board.live.fresh()


class MintStageCatcher(AppKit.NSView):
    """Lies over the board on the stage: the widgets are arranged here, not pressed."""
    studio = None

    def isFlipped(self):
        return True

    def acceptsFirstResponder(self):
        return True

    def acceptsFirstMouse_(self, event):
        return True

    def updateTrackingAreas(self):
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)
        self.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingMouseMoved
            | AppKit.NSTrackingActiveInKeyWindow | AppKit.NSTrackingInVisibleRect, self, None))
        objc.super(MintStageCatcher, self).updateTrackingAreas()

    @objc.python_method
    def spot(self, event):
        at = self.convertPoint_fromView_(event.locationInWindow(), None)
        return at.x, at.y

    def mouseMoved_(self, event):
        self.studio.pointed(*self.spot(event))

    def mouseExited_(self, event):
        self.studio.pointed(-1, -1)

    def mouseDown_(self, event):
        self.window().makeFirstResponder_(self)
        self.studio.down(*self.spot(event))

    def mouseDragged_(self, event):
        self.studio.dragged(*self.spot(event))

    def mouseUp_(self, event):
        self.studio.up(*self.spot(event))

    def viewDidChangeEffectiveAppearance(self):
        if self.studio is not None and self.studio.window is not None:
            self.studio.paint_sky()

    def scrollWheel_(self, event):
        self.studio.board.view.scrollWheel_(event)
        self.studio.marks()

    def keyDown_(self, event):
        code = event.keyCode()
        if code in (51, 117):
            self.studio.take_off(self.studio.picked)
        elif code in (123, 126):
            self.studio.nudge(-1)
        elif code in (124, 125):
            self.studio.nudge(1)
        elif code == 53:
            self.studio.escape()
        else:
            objc.super(MintStageCatcher, self).keyDown_(event)

    def drawRect_(self, rect):
        self.studio.draw_marks()

    def isAccessibilityElement(self):
        return False

    def accessibilityChildren(self):
        return self.studio.spoken()


class MintGalleryTile(AppKit.NSView):
    """A widget in the gallery: its picture and name. Click adds it, dragging puts it where it is let go."""

    def isFlipped(self):
        return True

    def acceptsFirstMouse_(self, event):
        return True

    def hitTest_(self, point):
        return self if objc.super(MintGalleryTile, self).hitTest_(point) is not None else None

    def updateTrackingAreas(self):
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)
        self.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingActiveInKeyWindow, self, None))
        objc.super(MintGalleryTile, self).updateTrackingAreas()

    def mouseEntered_(self, event):
        self.plus.setHidden_(False)

    def mouseExited_(self, event):
        self.plus.setHidden_(True)

    def mouseDown_(self, event):
        self.from_ = event.locationInWindow()
        self.moving = False

    def mouseDragged_(self, event):
        if self.studio is None:
            return                                          # (the gallery was drawn anew under the pointer)
        at = event.locationInWindow()
        if not self.moving and math.hypot(at.x - self.from_.x, at.y - self.from_.y) > 5:
            self.moving = True
            self.studio.lift(self.widget, self.card)
        if self.moving:
            self.studio.carry(at)

    def mouseUp_(self, event):
        if self.studio is None:
            pass
        elif self.moving:
            self.studio.put(event.locationInWindow())
        else:
            self.studio.put_on(self.widget)
        self.moving = False

    def accessibilityPerformPress(self):
        self.studio.put_on(self.widget)
        return True


def _label(words: str, x: float, y: float, w: float, h: float = 16, size: float = 12, bold: bool = False, dim: bool = False,
           lines: int = 1):
    label = AppKit.NSTextField.wrappingLabelWithString_(words) if lines != 1 else AppKit.NSTextField.labelWithString_(words)
    label.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, AppKit.NSFontWeightSemibold if bold else AppKit.NSFontWeightRegular))
    label.setTextColor_(AppKit.NSColor.secondaryLabelColor() if dim else AppKit.NSColor.labelColor())
    label.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail if lines == 1 else AppKit.NSLineBreakByWordWrapping)
    label.setSelectable_(False)
    if lines != 1:
        label.setPreferredMaxLayoutWidth_(w)
        h = label.cell().cellSizeForBounds_(AppKit.NSMakeRect(0, 0, w, 1000)).height
    label.setFrame_(AppKit.NSMakeRect(x, y, w, h))
    return label


def _share(wide: list[float], room: float) -> float:
    """The most a name may be wide so that they all fit: short ones keep their width, only the longest are cut."""
    wide, left = sorted(wide), len(wide)
    for w in wide:
        if w * left > room:
            return max(34.0, room / left)
        room, left = room - w, left - 1
    return math.inf


class Studio:
    def __init__(self) -> None:
        self.window = None
        self.on = ""                             # the id of the board on the stage (home.ID: Home), or of a group of apps
        self.versions = None                     # the versions, while they show instead of the gallery
        self.asking = None                       # the question for a name, while it is there
        self.saved = False                       # is the notch as it is now kept as a version?
        self.shown = None                        # what the stage shows: _outside() at that moment
        self.past, self.future = [], []
        self._picked = self.over = ""            # item ids: places on the board
        self.which = ""                          # the widget whose options show, of those that take turns in the picked place
        self.peek = None                         # (a place, the moment it shows): while the line of the day is dragged
        self.held = None                         # what is being dragged: {"what": "item"/"size"/"notch"/"new", …}
        self.ring = ""                           # the round button that was clicked last
        self.group = ""
        self.sky = self.hint = None
        self.tiles: list = []
        self._wide = 0.0                         # how wide the gallery was filled

    @property
    def picked(self) -> str:
        return self._picked

    @picked.setter
    def picked(self, ident: str) -> None:
        self._picked, self.which = ident, ""

    # --- the window ---------------------------------------------------------------------------------------------------------------

    def show(self, item: str = "", board: str = "") -> None:
        """item: the widget that is picked; "id/link": and the box of this quick link ("id/new": of a new one)."""
        if self.asking is not None and self.asking.stays and self.window is not None:       # (what is being typed there isn't thrown away)
            AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            self.window.makeKeyAndOrderFront_(None)
            return
        _follow()
        item, _, link = item.partition("/")
        if self.window is None:
            self._build()
        self._no_question()
        self.put_in()
        self.where_to_begin(board)
        self.show_versions(board == VERSIONS)
        self.refresh()
        place = boards.place_of(self.now, item)
        self.select(place["id"] if place is not None else "", item)
        AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self.window.makeKeyAndOrderFront_(None)
        self.window.makeFirstResponder_(self.catcher)
        self.board.live.fresh()
        self.open_link(item, link)

    def open_link(self, item: str, link: str = "") -> None:
        """"Change it" was pressed on a quick link (its id), or "Add a link" ("new"): its box is there at once."""
        from mint.widgets.links import spots
        one = self.board.items.get(self.picked) if item and item == self.which else None
        if one is None or one.widget is None or one.widget.id != "links":
            return
        found = next((old for old in one.chosen["links"] if old["id"] == link), None)
        if found is None and link and len(one.chosen["links"]) >= spots.MOST:
            self.hint.setStringValue_(f"{spots.MOST} links is the most: take one off first.")
        elif found is not None or link == "new" or not one.chosen["links"]:
            where = (self.on, item)
            self.edit_link(found, lambda change: self.set_option(where, "links", change))

    def where_to_begin(self, board: str) -> None:
        board = moments.every()[0]["id"] if board == APPS else board
        if not board and not notch_board.available():
            board = home.ID                                 # (no boards in the notch: what it does show)
        self.on = board if board == home.ID or any(m["id"] == board for m in moments.every()) else ""

    def seen(self) -> bool:
        return self.window is not None and self.window.isVisible() and not self.window.isMiniaturized()

    def _act(self, fn):
        act = MintStudioAct.alloc().init()
        act.fn = fn
        return act

    def _on(self, control, fn):
        """control calls fn(control); the target lives as long as the control does. What is being typed goes in first."""
        def go(sender):
            self.put_in()
            fn(sender)
        act = self._act(go)
        control.setTarget_(act)
        control.setAction_("fire:")
        objc.setAssociatedObject(control, "mint-act", act, objc.OBJC_ASSOCIATION_RETAIN_NONATOMIC)
        return control

    def put_in(self) -> None:
        """Whatever is being typed in a field is saved, where it belongs, before anything else changes. (Not a name that is asked for.)"""
        if self.asking is None and self.window is not None and isinstance(self.window.firstResponder(), AppKit.NSTextView):
            self.window.makeFirstResponder_(self.catcher)

    def clicked_away(self, event) -> bool:
        """Is something being typed, and was this click outside its field?"""
        typing = self.window.firstResponder()
        if self.asking is not None or not isinstance(typing, AppKit.NSTextView):
            return False
        field = typing.delegate()
        return isinstance(field, AppKit.NSView) and not AppKit.NSPointInRect(field.convertPoint_fromView_(event.locationInWindow(), None),
                                                                             field.bounds())

    def ask(self, title: str, words: str, name: str, button: str, done) -> None:
        """A box over the window asks for a name; done(name) with what was typed."""
        self.put_in()
        self._let_go()
        self._no_question()

        def closed():
            self.asking = None
            if self.window is not None:
                self.window.makeFirstResponder_(self.catcher)
        self.asking = Ask(self.root, title, words, name, button, done, closed)

    def _no_question(self) -> None:
        if self.asking is not None:
            self.asking.end(False)

    def _build(self) -> None:
        style = AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskMiniaturizable \
            | AppKit.NSWindowStyleMaskFullSizeContentView
        window = MintStudioWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, W, H), style, AppKit.NSBackingStoreBuffered, False)
        window.owner = self
        window.setTitle_("Customize your notch")
        window.setTitleVisibility_(AppKit.NSWindowTitleHidden)
        window.setTitlebarAppearsTransparent_(True)
        window.setReleasedWhenClosed_(False)
        window.setAutorecalculatesKeyViewLoop_(True)            # (the row of names, the options and the cards come and go)
        window.setMovableByWindowBackground_(False)
        window.setOpaque_(False)
        window.setBackgroundColor_(AppKit.NSColor.clearColor())
        if not prefs.get("share_visible"):                      # (as every Mint window: not in a screen share)
            window.setSharingType_(AppKit.NSWindowSharingNone)
        self.keeper = MintStudioKeeper.alloc().init()
        self.keeper.studio = self
        window.setDelegate_(self.keeper)
        AppKit.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self.keeper, "appShown:", AppKit.NSApplicationDidUnhideNotification, None)
        back = AppKit.NSVisualEffectView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, H))
        back.setMaterial_(AppKit.NSVisualEffectMaterialPopover)
        back.setBlendingMode_(AppKit.NSVisualEffectBlendingModeBehindWindow)
        back.setState_(AppKit.NSVisualEffectStateActive)
        window.setContentView_(back)
        self.root = MintStudioFlat.alloc().initWithFrame_(back.bounds())
        back.addSubview_(self.root)
        self.window = window
        self._stage()
        self.bar = MintStudioFlat.alloc().initWithFrame_(AppKit.NSMakeRect(0, STAGE_H, W, BAR_H))
        self.root.addSubview_(self.bar)
        self.low = MintStudioFlat.alloc().initWithFrame_(AppKit.NSMakeRect(0, STAGE_H + BAR_H, W, LOW_H))
        self.root.addSubview_(self.low)
        self._gallery()
        self.side = MintStudioFlat.alloc().initWithFrame_(AppKit.NSMakeRect(W - INSPECT_W, 0, INSPECT_W, LOW_H))
        self.low.addSubview_(self.side)
        self._switches()
        window.center()

    def closed(self) -> None:
        """What was being typed is kept, and nothing of the window stays in memory."""
        self._no_question()
        if self.window is not None:
            self.window.makeFirstResponder_(None)
            self.show_versions(False)
        window, self.window = self.window, None
        if window is None:
            return
        window.setDelegate_(None)
        self._no_ghost()
        AppKit.NSNotificationCenter.defaultCenter().removeObserver_(self.keeper)
        self.keeper.studio = self.keeper = None
        self.board.drop()
        self.mint.drop()
        self._empty_gallery()
        self.catcher.studio = window.owner = None
        for area in list(self.catcher.trackingAreas()):
            self.catcher.removeTrackingArea_(area)
        window.setContentView_(None)
        self.mint = self.board = self.root = self.stage = self.catcher = self.bar = self.low = self.side = self.shape = None
        self.gallery = self.kinds = self.sheet = self.every = self.front = self.sizes = self.hint = self.sky = self._list = None
        self.more = self.dots = self.keep = self.power = self.power_words = self.nothing = None
        self.icons, self._scrolled, self._names, self.shown = [], ("", 0), None, None
        self.peek = None
        self.past, self.future, self.picked, self.over, self.ring, self.held = [], [], "", "", "", None

    # --- the stage: a calm desktop with the notch on it ----------------------------------------------------------------------------------

    def _stage(self) -> None:
        stage = self.stage = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, STAGE_H))
        stage.setWantsLayer_(True)
        sky = self.sky = Quartz.CAGradientLayer.layer()
        sky.setFrame_(stage.bounds())
        sky.setStartPoint_(Quartz.CGPointMake(0.1, 1.0))
        sky.setEndPoint_(Quartz.CGPointMake(0.9, 0.0))
        stage.layer().addSublayer_(sky)
        self.shape = Quartz.CAShapeLayer.layer()
        self.shape.setFrame_(stage.bounds())
        self.shape.setFillColor_(Quartz.CGColorCreateSRGB(0, 0, 0, 1))
        self.shape.setShadowOpacity_(0.35)
        self.shape.setShadowRadius_(12)
        self.shape.setShadowOffset_(Quartz.CGSizeMake(0, -4))
        stage.layer().addSublayer_(self.shape)
        self.root.addSubview_(stage)
        self.board = Board(self.seen, self.turn)
        self.board.choose = self.whose
        self.front = MintStudioFlat.alloc().initWithFrame_(stage.bounds())       # (the notch hangs from the top: measured from there)
        stage.addSubview_(self.front)
        self.icons = []
        for name in ("house.fill", "square.grid.2x2.fill", "magnifyingglass", "gearshape.fill"):
            art = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 8, 24, 18))
            art.setImage_(gfx.symbol(name, 11))
            art.setContentTintColor_(AppKit.NSColor.colorWithWhite_alpha_(1.0, 0.9 if "grid" in name else 0.35))
            self.front.addSubview_(art)
            self.icons.append(art)
        self.mint = home_stage.HomeStage()
        self.front.addSubview_(self.mint.view)
        self.front.addSubview_(self.board.view)
        self.catcher = MintStageCatcher.alloc().initWithFrame_(stage.bounds())
        self.catcher.studio = self
        self.front.addSubview_(self.catcher)
        self.sizes = MintStudioFlat.alloc().initWithFrame_(AppKit.NSMakeRect(W - 346, STAGE_H - 36, 332, 27))
        self.front.addSubview_(self.sizes)
        self.hint = _label("", 16, STAGE_H - 30, 620, 16, 11.5)
        self.front.addSubview_(self.hint)
        self.paint_sky()

    def paint_sky(self) -> None:
        """Light or dark, also when the Mac changes to it while the window is open."""
        if self.sky is None or self.hint is None:
            return
        dark = look.dark(self.window)
        colors = ((0.10, 0.15, 0.20), (0.14, 0.22, 0.27), (0.22, 0.24, 0.34)) if dark else \
            ((0.63, 0.80, 0.84), (0.75, 0.85, 0.88), (0.86, 0.83, 0.92))
        self.sky.setColors_([Quartz.CGColorCreateSRGB(*c, 1.0) for c in colors])
        self.hint.setTextColor_(AppKit.NSColor.colorWithWhite_alpha_(1.0 if dark else 0.0, 0.75 if dark else 0.6))

    def _size_buttons(self) -> None:
        """How wide and how tall it opens, for who doesn't find the corner."""
        for old in list(self.sizes.subviews()):
            old.removeFromSuperview()
        now = self.now
        ways = ((0, "Width", "cols", boards.COLS), (170, "Height", "rows", boards.ROWS))
        if self.homely:                                     # (as tall as what is on it)
            ways = ((170, "Width", "cols", home.COLS),) if now["side"] == "widgets" else ()
        for left, name, key, all_of in ways:
            pill = MintStudioFlat.alloc().initWithFrame_(AppKit.NSMakeRect(left, 0, 162, 27))
            pill.setWantsLayer_(True)
            pill.layer().setCornerRadius_(13.5)
            pill.layer().setBackgroundColor_(Quartz.CGColorCreateSRGB(0, 0, 0, 0.45))
            words = _label(name, 14, 6, 60, 16, 11.5)
            words.setTextColor_(AppKit.NSColor.whiteColor())
            pill.addSubview_(words)
            for x, sign, tip, by in ((92, "minus", "Less", -1), (124, "plus", "More", 1)):
                button = AppKit.NSButton.buttonWithImage_target_action_(gfx.symbol(sign, 10), None, None)
                button.setBordered_(False)
                button.setContentTintColor_(AppKit.NSColor.whiteColor())
                button.setFrame_(AppKit.NSMakeRect(x, 1, 28, 25))
                button.setEnabled_(now[key] + by in all_of)
                button.setAccessibilityLabel_(f"{name}: {tip.lower()}")
                self._on(button, lambda _, k=key, b=by: self.resize_notch(**{k: self.now[k] + b}))
                pill.addSubview_(button)
            self.sizes.addSubview_(pill)

    def notch_size(self) -> tuple[float, float]:
        now = self.now
        if self.homely and now["side"] != "widgets":
            return home_stage.wide(now["side"]) + 2 * self.margin, HEAD + TOP + board_height(2) + SIDE
        return board_width(now["cols"], cell_of(now)) + 2 * self.margin, HEAD + TOP + board_height(now["rows"]) + SIDE

    @property
    def margin(self) -> float:
        return home_stage.MARGIN if self.homely else SIDE

    @property
    def at_home(self) -> bool:
        return self.on == home.ID

    @property
    def with_apps(self) -> dict | None:
        """The group of apps on the stage, or None."""
        return next((m for m in moments.every() if m["id"] == self.on), None) if self.on and not self.at_home else None

    @property
    def homely(self) -> bool:
        """Is Mint on it: Home, or a group of apps?"""
        return self.at_home or self.with_apps is not None

    @property
    def part(self) -> str:
        """Which of the switches is about what is on the stage ("" = Home, which is always there)."""
        return "" if self.at_home else "apps" if self.with_apps is not None else "boards"

    @property
    def off(self) -> bool:
        """Is what is on the stage switched off? Then it is pale, and nothing of it can be changed."""
        return bool(self.part) and prefs.get(versions.SHOW[self.part]) is False

    @property
    def now(self) -> dict:
        """What is on the stage: Home, a group of apps (Home with its widgets), or a board. (The notch may have gone on to another
        board this moment: from_outside.)"""
        if self.at_home:
            return home.now()
        group = self.with_apps
        if group is not None:
            return {**group, "side": "widgets", "buttons": home.now()["buttons"]}
        every = boards.all_boards()
        return next((b for b in every if b["id"] == self.on), None) or boards.current(every)

    # --- changing, and taking it back -------------------------------------------------------------------------------------------------------

    @staticmethod
    def _outside() -> tuple:
        from mint.ui.notch import beside
        every = versions.now()
        return every, boards.current()["id"], notch_board.available(), bool(prefs.get("notch_mode")), beside(every["home"]["side"]), \
            prefs.voice(), prefs.hears(), prefs.get(moments.FOLLOW), prefs.get(versions.PREF), prefs.get(versions.ON)

    def from_outside(self) -> None:
        """Main thread: a board was changed or picked somewhere else, such as a swipe in the notch. The stage follows."""
        if self.window is None or self.shown == self._outside():
            return
        other = not self.homely and boards.current()["id"] != self.on
        self.put_in()
        self._let_go()
        if other:
            self.picked = self.over = ""
        self.refresh(moving=True)

    def _let_go(self) -> None:
        """Whatever is being dragged is dropped where it is: the next change is a step of its own."""
        if self.held is not None:
            self.held = None
            self._no_ghost()
            for one in self.board.items.values():
                one.view.setAlphaValue_(1.0)

    def change(self, new: dict, keep: bool = True, side: bool = True, kept: tuple = (), to: str = "") -> bool:
        """The notch is arranged like this from now on (as versions.now() gives it). side: the options are drawn again too.
        kept: the stored versions before this step (versions.stored()), when it changed those too. to: what
        is on the stage after it. -> did anything change?"""
        before = versions.now()
        if new == before:
            return False
        ident = self.now["id"]
        versions.put(new)
        if keep or not self.past:
            self._step((before, ident, versions.now(), kept or versions.stored(), versions.stored()))
        else:                                               # (one drag: one step, that ends here)
            self.past[-1] = (*self.past[-1][:2], versions.now(), *self.past[-1][3:])
        if to:
            self._go_to(to)
        self.refresh(moving=True, side=side)
        return True

    def _step(self, step: tuple) -> None:
        """Something to take back: (how all was, what was on the stage, how all is now, the stored versions before, and after). Without
        the first and the third only the versions changed."""
        self.past.append(step)
        del self.past[:-UNDO]
        self.future.clear()

    def change_boards(self, every: list[dict]) -> None:
        self.change({**versions.now(), "boards": every})

    def change_groups(self, every: list[dict]) -> None:
        self.change({**versions.now(), "moments": every})

    def change_board(self, board: dict, keep: bool = True, side: bool = True) -> bool:
        """One of them is like this now. More than Home can hold isn't put on it. -> did anything change?"""
        every = versions.now()
        if not notch_board.homely(board):
            return self.change({**every, "boards": boards.with_board(every["boards"], board)}, keep, side)
        if not home.fits(board):
            self.hint.setStringValue_(FULL_HOME)
            return False
        if board["id"] == home.ID:
            return self.change({**every, "home": home.clean(board)}, keep, side)
        return self.change({**every, "moments": moments.with_one(every["moments"], board)}, keep, side)

    def change_version(self, ident: str, one: dict | None, go_on: bool = False) -> None:
        """A version is saved, renamed, replaced or (None) deleted: that can be taken back too. go_on: it is the one in use now."""
        self._let_go()
        kept = versions.stored()
        versions.put_back(ident, one)
        if go_on:
            versions.go_on(ident)
        self._step((None, "", None, kept, versions.stored()))
        self.refresh()

    def save(self) -> None:
        """The button: the version in use is like this now. When there is none yet, it asks for a name."""
        self.put_in()
        self._let_go()
        one = versions.in_use()
        if one is None:
            self.save_new()
            return
        self.change_version(one["id"], {**one, **versions.now(), "at": time.time()})
        self.hint.setStringValue_(f"Saved in “{one['name']}”.")

    def save_new(self) -> None:
        """How it is now, under a name of its own."""
        if versions.full():
            self.show_versions(True)
            self.hint.setStringValue_(f"{versions.MOST} versions is the most: delete one first.")
            return
        self.ask("Save your notch", "Come back to it any time, under Versions.", versions.free_name(), "Save", self._save_as)

    def _save_as(self, name: str) -> None:
        kept = versions.stored()
        ident = versions.save(versions.now(), name)
        if ident:
            self._step((None, "", None, kept, versions.stored()))
            self.refresh()
            self.hint.setStringValue_(f"Saved as “{versions.get(ident)['name']}”. You find it under Versions.")

    def rename_version(self, ident: str) -> None:
        one = versions.get(ident)
        if one is not None:
            self.ask("Rename this version", "The name you find it by.", one["name"], "Rename", lambda name: self._version_name(ident, name))

    def _version_name(self, ident: str, name: str) -> None:
        one, name = versions.get(ident), versions.tidy(name)
        if one is not None and name != one["name"]:
            self.change_version(ident, {**one, "name": name})

    def undo(self, again: bool = False) -> None:
        self.put_in()
        self._let_go()
        here, there = (self.future, self.past) if again else (self.past, self.future)
        if not here:
            AppKit.NSBeep()
            return
        before, ident, after, kept, since = here.pop()
        if kept != since:
            versions.restore(kept)
        if before is None:
            there.append((None, "", None, since, kept))
            self.refresh()
            return
        now, was = versions.now(), self.now["id"]
        # Only what that step changed goes back: Settings may have changed something else since.
        versions.put({**{k: {**now[k], **{one: v for one, v in before[k].items() if v != after[k][one]}} for k in ("home", "show")},
                      **{k: before[k] if before[k] != after[k] else now[k] for k in ("boards", "moments")}})
        there.append((now, was, versions.now(), since, kept))
        self._go_to(ident)
        self.refresh(moving=True)

    def refresh(self, moving: bool = False, side: bool = True) -> None:
        """Draw everything as the setting is now."""
        if self.window is None:
            return
        if not self.homely:
            self.on = boards.current()["id"]
        self.shown = self._outside()
        now, off = self.now, self.off
        self.saved = self.held is None and versions.is_saved(versions.now())
        place = boards.place_of(now, self.which) if self.which else None
        if place is not None:                               # (who is first of those that take turns gives the place its id)
            self._picked = place["id"]
        elif self.which:
            self.picked = ""
        if off:
            self.picked = ""
        own = not self.homely or now["side"] == "widgets"
        self.board.show(now if own else {**now, "items": []}, moving=moving)
        self.board.view.setHidden_(not own)
        w, h = self.notch_size()
        self.mint.show(now if self.homely else None, (W - w) / 2 + self.margin, HEAD + TOP, w - 2 * self.margin)
        self.board.view.setFrameOrigin_(AppKit.NSMakePoint((W - w) / 2 + self.margin, HEAD + TOP))
        from mint.ui.notch import island_path
        path, old = island_path(W, STAGE_H, w, h, ear=16, r=24), self.shape.path()
        if old is not None and moving:
            kinetics.spring(self.shape, "path", old, path, "snappy", anim_key="path")
        else:
            Quartz.CATransaction.begin()
            Quartz.CATransaction.setDisableActions_(True)
            self.shape.setPath_(path)
            Quartz.CATransaction.commit()
        tabs = not self.homely or notch_board.available()                    # (without boards the notch has no tab for them)
        self.icons[1].setHidden_(not tabs)
        for art, x in zip(self.icons, ((W - w) / 2 + 14, (W - w) / 2 + 46, (W - w) / 2 + (78 if tabs else 46), (W + w) / 2 - 38)):
            art.setFrameOrigin_(AppKit.NSMakePoint(x, 9))
        for art, on in zip(self.icons, (self.homely, not self.homely, False, False)):
            art.setContentTintColor_(AppKit.NSColor.colorWithWhite_alpha_(1.0, 0.9 if on else 0.35))
        if self.picked not in self.board.items:
            self.picked = ""
        self.which = self.board.items[self.picked].turn if self.picked else ""
        self.board.view.setAlphaValue_(0.3 if off else 1.0)
        self.mint.view.setAlphaValue_(0.3 if off else 1.0)
        self.sizes.setHidden_(off)
        self._size_buttons()
        self._bar()
        self._low()
        if side:
            self._inspector()
        self._hint()
        self.marks()
        if self.versions is not None:
            self.versions.draw()
        if moving:
            self.board.live.update()

    def _hint(self) -> None:
        if not prefs.get("notch_mode"):
            words = f"{prefs.name()} isn’t in the notch yet: boards show there."
        elif self.off:
            words = "This is off. What you made is kept."
        elif self.with_apps is not None and not self.with_apps["on"]:
            words = "This group is off: Home stays as it is with these apps."
        elif self.past and not self.saved and self.held is None:
            one = versions.in_use()
            words = "It is in your notch now. " + (f"Save keeps it in “{one['name']}”." if one is not None else "Save keeps it under a name.")
        elif self.with_apps is not None:
            words = self._group_words(self.with_apps)
        elif self.at_home:
            words = "Drag the round buttons to put them in order. Drag a widget here to have it beside " + prefs.name() + "."
        elif self.board.view.tall:
            words = "Not all of it shows at once: scroll, or pull the notch’s corner down."
        elif self.now["items"]:
            words = "Drag to move. Pull a corner to resize. Drag out to take off."
        else:
            words = "Click a widget below, or drag it here."
        self.hint.setStringValue_(words)

    @staticmethod
    def _group_words(group: dict) -> str:
        return "Home shows these widgets while one of its apps is in front." if group["items"] else \
            "Click a widget below, or drag it here. Without one, Home stays as it is."

    # --- the widgets on the stage -----------------------------------------------------------------------------------------------------------------

    def box(self, ident: str):
        """A widget's place on the stage: (x, y, w, h), as it scrolls."""
        one = self.board.items.get(ident)
        if one is None:
            return None
        c, r, w, h = self.board.cells[ident]
        at, start = self.board.view.frame().origin, self.board.view.contentView().bounds().origin.y
        cell = cell_of(self.now)
        return at.x + c * (cell + GAP), at.y + r * (CELL_H + GAP) - start, board_width(w, cell), board_height(h)

    def under(self, x: float, y: float) -> str:
        frame = self.board.view.frame()
        if not frame.origin.y - 4 <= y <= frame.origin.y + frame.size.height + 4:
            return ""
        for ident in self.board.items:
            bx, by, bw, bh = self.box(ident)
            if bx <= x <= bx + bw and by <= y <= by + bh:
                return ident
        return ""

    def corner(self) -> tuple[float, float]:
        w, h = self.notch_size()
        return (W + w) / 2 - 7, h - 7

    def _can_pull(self) -> bool:
        """Has the notch a corner to pull at? (Home only when it holds widgets: else it is as big as what it shows.)"""
        return not self.homely or self.now["side"] == "widgets"

    def _pulls(self, x: float, y: float) -> bool:
        return self._can_pull() and self._near(x, y, *self.corner(), 14)

    def _near(self, x, y, px, py, by: float = 12.0) -> bool:
        return math.hypot(x - px, y - py) <= by

    def pointed(self, x: float, y: float) -> None:
        if self.off:
            return
        over = self.under(x, y)
        cursor = AppKit.NSCursor.arrowCursor()
        opens = self._on_card(over, x, y) if over else None
        if self._pulls(x, y) or self._on_handle(x, y):
            cursor = AppKit.NSCursor.crosshairCursor()
        elif opens is not None or self._on_dots(x, y):
            cursor = AppKit.NSCursor.pointingHandCursor()
        elif over or self.at_home and self.mint.under(x, y):
            cursor = AppKit.NSCursor.openHandCursor()
        cursor.set()
        if over != self.over:
            self.over = over
            self.marks()

    def _in_sight(self, ident: str):
        """Its place on the stage, or None when it is scrolled away, also partly."""
        box, frame = self.box(ident), self.board.view.frame()
        if box is None or box[1] + box[3] > frame.origin.y + frame.size.height + 2 or box[1] < frame.origin.y - 2:
            return None
        return box

    def _on_handle(self, x, y) -> str:
        for ident in filter(None, dict.fromkeys((self.picked, self.over))):
            box = self._in_sight(ident)
            if box and len(self.sizes_of(ident)) > 1 and self._near(x, y, box[0] + box[2] - 6, box[1] + box[3] - 6, 11):
                return ident
        return ""

    def _on_cross(self, x, y) -> str:
        for ident in filter(None, dict.fromkeys((self.over, self.picked))):
            box = self._in_sight(ident)
            if box and self._near(x, y, box[0] + 3, box[1] + 3, 10):
                return ident
        return ""

    def sizes_of(self, ident: str) -> list[str]:
        """The sizes this place can have: those that all who take turns in it come in."""
        item = boards.place_of(self.now, ident)
        known = [w for w in (widgets.get(one["w"]) for one in (boards.turns(item) if item is not None else [])) if w is not None]
        return [size for size in known[0].sizes if all(size in w.sizes for w in known)] if known else []

    def _on_card(self, ident: str, x: float, y: float) -> str | None:
        """What a click here opens: "new" for a button that adds a link, a link's id for a link of the widget that is picked."""
        one, box = self.board.items.get(ident), self.box(ident)
        n = one.view.at(AppKit.NSMakePoint(x - box[0], y - box[1])) if one is not None and box is not None else -1
        if n < 0:
            return None
        block = one.view.placed[n].block
        if block["do"] == "customize":
            return str(block.get("value", ""))
        return next((value for _, do, value in block.get("more", ()) if do == "customize"), None) if ident == self.picked else None

    def _dots(self, item: dict):
        """Where the dots of a place are, one for each that takes turns there: (x, y, w, h). None: it has none, or isn't in sight."""
        many, box = len(boards.turns(item)), self._in_sight(item["id"])
        if many < 2 or box is None:
            return None
        w = 7.0 * many + 7
        return box[0] + (box[2] - w) / 2, box[1] + box[3] - 7, w, 11.0

    def _on_dots(self, x: float, y: float) -> str:
        for item in self.board.board["items"] if self.board.board is not None else ():
            dots = self._dots(item)
            if dots and dots[0] - 4 <= x <= dots[0] + dots[2] + 4 and dots[1] - 3 <= y <= dots[1] + dots[3] + 4:
                return item["id"]
        return ""

    def next_turn(self, ident: str) -> None:
        """The next one of those that take turns in this place, to look at and to change."""
        every = [one["id"] for one in boards.turns(boards.place_of(self.now, ident))]
        self.select(ident, every[(every.index(self.board.items[ident].turn) + 1) % len(every)])

    def marks(self) -> None:
        if self.window is not None:
            self.catcher.setNeedsDisplay_(True)

    def draw_marks(self) -> None:
        """Over the board: a line around the picked one, × and the corner of the one under the pointer, the notch's corner."""
        mint = AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*kit.TINTS["mint"], 1.0)
        white = AppKit.NSColor.whiteColor()
        lifted = self.held["id"] if self.held and self.held["what"] == "item" and self.held.get("moved") else ""
        for ident in filter(None, dict.fromkeys((self.over, self.picked))):
            box = self._in_sight(ident)
            if box is None or ident == lifted:
                continue
            x, y, w, h = box
            line = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(AppKit.NSMakeRect(x - 1, y - 1, w + 2, h + 2), 15, 15)
            line.setLineWidth_(2.0 if ident == self.picked else 1.0)
            (mint if ident == self.picked else white.colorWithAlphaComponent_(0.35)).set()
            line.stroke()
            AppKit.NSColor.colorWithWhite_alpha_(0.22, 1.0).set()
            AppKit.NSBezierPath.bezierPathWithOvalInRect_(AppKit.NSMakeRect(x - 6, y - 6, 18, 18)).fill()
            white.colorWithAlphaComponent_(0.9).set()
            cross = AppKit.NSBezierPath.bezierPath()
            for a, b in (((0, 0), (6, 6)), ((6, 0), (0, 6))):
                cross.moveToPoint_(AppKit.NSMakePoint(x + a[0], y + a[1]))
                cross.lineToPoint_(AppKit.NSMakePoint(x + b[0], y + b[1]))
            cross.setLineWidth_(1.6)
            cross.setLineCapStyle_(AppKit.NSLineCapStyleRound)
            cross.stroke()
            if len(self.sizes_of(ident)) > 1:
                self._bracket(x + w - 5, y + h - 5, 9, mint if ident == self.picked else white.colorWithAlphaComponent_(0.7))
        for item in self.board.board["items"] if not self.off and self.board.board is not None else ():
            dots, one = self._dots(item), self.board.items.get(item["id"])
            if dots is None or item["id"] == lifted:
                continue
            x, y, w, h = dots
            AppKit.NSColor.colorWithWhite_alpha_(0.20, 1.0).set()
            AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(AppKit.NSMakeRect(x, y, w, h), h / 2, h / 2).fill()
            for n, turn in enumerate(boards.turns(item)):
                on = one is not None and one.turn == turn["id"]
                (mint if on else white.colorWithAlphaComponent_(0.45)).set()
                AppKit.NSBezierPath.bezierPathWithOvalInRect_(AppKit.NSMakeRect(x + 5 + 7 * n, y + 3.5, 4, 4)).fill()
        if self._can_pull() and not self.off:
            self._bracket(*self.corner(), 16, white.colorWithAlphaComponent_(0.55))

    @staticmethod
    def _bracket(x: float, y: float, side: float, color) -> None:
        """A rounded corner to pull at."""
        path = AppKit.NSBezierPath.bezierPath()
        path.moveToPoint_(AppKit.NSMakePoint(x, y - side))
        path.curveToPoint_controlPoint1_controlPoint2_(AppKit.NSMakePoint(x - side, y), AppKit.NSMakePoint(x, y - side * 0.3),
                                                       AppKit.NSMakePoint(x - side * 0.3, y))
        path.setLineWidth_(3.0)
        path.setLineCapStyle_(AppKit.NSLineCapStyleRound)
        color.set()
        path.stroke()

    def down(self, x: float, y: float) -> None:
        self.held = None
        if self.off:
            return
        gone, pulled = self._on_cross(x, y), self._on_handle(x, y)
        ring = self.mint.under(x, y) if self.at_home else ""
        if gone:
            self.take_off(gone)
        elif ring:
            self.select("")
            self.ring = ring                                # (the arrow keys move it)
            self.held = {"what": "round", "key": ring}
        elif self._pulls(x, y):
            self.held = {"what": "notch"}
        elif pulled:
            self.select(pulled)
            self.held = {"what": "size", "id": pulled}
        elif self._on_dots(x, y):
            self.next_turn(self._on_dots(x, y))
        else:
            ident = self.under(x, y)
            opens = self._on_card(ident, x, y) if ident else None         # (before it is picked: a first click only picks it)
            self.ring = ""
            self.select(ident)
            if ident:
                box = self.box(ident)
                self.held = {"what": "item", "id": ident, "x": x, "y": y, "dx": x - box[0], "dy": y - box[1], "moved": False, "opens": opens}

    def dragged(self, x: float, y: float) -> None:
        held = self.held
        if held is None:
            return
        if held["what"] == "round":
            self._reorder_round(held, x)
        elif held["what"] == "notch":
            w, h = 2 * (x + 7 - W / 2) - 2 * self.margin, y + 7 - HEAD - TOP - SIDE
            self.resize_notch(round((w + GAP) / (cell_of(self.now) + GAP)), round((h + GAP) / (CELL_H + GAP)), held)
        elif held["what"] == "size":
            box = self.box(held["id"])
            if box is None:
                return
            want = ((x - box[0] + GAP) / (cell_of(self.now) + GAP), (y - box[1] + GAP) / (CELL_H + GAP))
            sizes = self.sizes_of(held["id"])
            best = min(sizes, key=lambda s: math.hypot(kit.Size.of(s).w - want[0], kit.Size.of(s).h - want[1]))
            self.resize_item(held["id"], best, held)
        elif held["what"] == "item":
            if not held["moved"]:
                if math.hypot(x - held["x"], y - held["y"]) < 4:
                    return
                held["moved"] = True
                self._ghost(self.board.items[held["id"]].view)
                self.board.items[held["id"]].view.setAlphaValue_(0.25)
                AppKit.NSCursor.closedHandCursor().set()
            self.ghost.setFrameOrigin_(AppKit.NSMakePoint(x - held["dx"], y - held["dy"]))
            held["out"] = not self._over_notch(x, y)
            self.ghost.setAlphaValue_(0.45 if held["out"] else 0.95)
            if not held["out"]:
                self._reorder(held["id"], x, y, held)

    def _over_notch(self, x: float, y: float) -> bool:
        w, h = self.notch_size()
        return abs(x - W / 2) <= w / 2 + 10 and y <= h + 14

    def _cell(self, x: float, y: float) -> tuple[float, float]:
        at, start = self.board.view.frame().origin, self.board.view.contentView().bounds().origin.y
        return (x - at.x) / (cell_of(self.now) + GAP), (y - at.y + start) / (CELL_H + GAP)

    def _place(self, x: float, y: float, skip: str = "") -> int:
        now = self.now
        return boards.place_at(now["items"], now["cols"], *self._cell(x, y), skip=skip, taken=home.MINT if self.homely else ())

    def _reorder(self, ident: str, x: float, y: float, held: dict) -> None:
        now = self.now
        to = self._place(x, y, ident)
        if [i["id"] for i in now["items"] if i["id"] != ident][to:to + 1] == held.get("before", [""]) \
                or now["items"][to:to + 1] and now["items"][to]["id"] == ident:
            return
        self._once(held, boards.move(now, ident, to))
        self.board.items[ident].view.setAlphaValue_(0.25)

    def _reorder_round(self, held: dict, x: float) -> None:
        self._once(held, home.moved(self.now, held["key"], self.mint.place(x)))

    def move_round(self, key: str, by: int) -> None:
        order = home.seen(self.now)
        if key in order:
            self.change_board(home.moved(self.now, key, max(0, order.index(key) + by)))

    def _once(self, held: dict | None, board: dict) -> None:
        """Several steps of one drag are one step back."""
        first = held is None or not held.get("kept")
        if self.change_board(board, keep=first) and held is not None:
            held["kept"] = True

    def up(self, x: float, y: float) -> None:
        held = self.held
        said = self._up(x, y)
        if held is not None and held.get("kept"):
            self.refresh(side=False)                        # (the drag is over: is it saved, and what can be done now?)
            if said:
                self.hint.setStringValue_(said)

    def _up(self, x: float, y: float) -> str:
        """-> what to say about it ("" = nothing)."""
        said = ""
        held, self.held = self.held, None
        if held is None or held["what"] != "item":
            return said
        if not held["moved"]:
            if held["opens"] is not None and self.under(x, y) == held["id"]:
                self.open_link(self.which, held["opens"])
            return said
        self._no_ghost()
        one = self.board.items.get(held["id"])
        if held.get("out"):
            said = self.take_off(held["id"], keep=not held.get("kept"))
        elif one is not None:
            one.view.setAlphaValue_(1.0)
        self.pointed(x, y)
        self.marks()
        return said

    def _ghost(self, view) -> None:
        self._no_ghost()
        size = view.bounds().size
        picture = view.bitmapImageRepForCachingDisplayInRect_(view.bounds())
        view.cacheDisplayInRect_toBitmapImageRep_(view.bounds(), picture)
        image = AppKit.NSImage.alloc().initWithSize_(size)
        image.addRepresentation_(picture)
        ghost = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, size.width, size.height))
        ghost.setImage_(image)
        ghost.setWantsLayer_(True)
        ghost.layer().setBackgroundColor_(Quartz.CGColorCreateSRGB(0.12, 0.12, 0.13, 1))
        ghost.layer().setCornerRadius_(14)
        ghost.layer().setMasksToBounds_(True)
        self.root.addSubview_(ghost)
        self.ghost = ghost

    ghost = None

    def _no_ghost(self) -> None:
        if self.ghost is not None:
            self.ghost.removeFromSuperview()
            self.ghost = None

    def take_off(self, ident: str, keep: bool = True) -> str:
        """-> what to say about it ("" = nothing)."""
        if ident not in self.board.items or self.off:
            return ""
        many = len(boards.turns(boards.place_of(self.now, ident)))
        self.picked = self.over = self.ring = ""
        self.change_board(boards.remove(self.now, ident), keep=keep)
        said = f"The {many} widgets of this place are off. ⌘Z brings them back." if many > 1 else ""
        if said:
            self.hint.setStringValue_(said)
        return said

    def nudge(self, by: int) -> None:
        if self.off:
            return
        ids = [i["id"] for i in self.now["items"]]
        if self.at_home and self.ring and not self.picked:
            self.move_round(self.ring, by)
        elif self.picked in ids:
            self.change_board(boards.move(self.now, self.picked, max(0, ids.index(self.picked) + by)))

    def resize_item(self, ident: str, size: str, held: dict | None = None) -> None:
        self._once(held, boards.change(self.now, ident, size=size))

    def resize_notch(self, cols: int | None = None, rows: int | None = None, held: dict | None = None) -> None:
        now = self.now
        if self.homely:
            if now["side"] == "widgets" and cols is not None:
                self._once(held, {**now, "cols": max(home.COLS[0], min(home.COLS[-1], cols))})
            return
        self._once(held, boards.resize(now, now["cols"] if cols is None else cols, now["rows"] if rows is None else rows))

    def escape(self) -> None:
        """Esc: the question goes, or the versions close, or nothing is picked any more."""
        if self.asking is not None:
            self._no_question()
        elif self.versions is not None:
            self.show_versions(False)
        else:
            self.select("")

    def whose(self, item: dict) -> dict:
        """Which one of those that take turns is on the stage: the one whose options show, else the one whose time it is."""
        every = boards.turns(item)
        if self.peek is not None and self.peek[0] == item["id"]:
            return notch_board.whose_turn(item, self.peek[1])
        return next((one for one in every if one["id"] == self.which), None) or notch_board.whose_turn(item) or every[0]

    def select(self, ident: str, which: str = "") -> None:
        """which: one of those that take turns there (none: the one that is on the stage)."""
        ident = "" if self.off else ident
        if ident and self.versions is not None:
            self.show_versions(False)                       # (its options are there)
        one = self.board.items.get(ident)
        which = (which or one.turn) if one is not None else ""
        if (ident, which) != (self.picked, self.which):
            self._picked, self.which = ident, which
            if self.board.look_again():
                self.board.live.update()
            self._inspector()
            self.marks()

    def spoken(self) -> list:
        """For VoiceOver: the widgets, each to pick."""
        from mint.ui.card_view import MintCardElement
        if self.off or self.asking is not None:
            return []
        out = self.mint.spoken(self.move_round, self.catcher) if self.at_home else []
        for ident, one in self.board.items.items():
            x, y, w, h = self.box(ident)
            element = MintCardElement.alloc().init()
            element.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
            item = boards.place_of(self.now, one.turn)
            others = [title(other) for other in (boards.turns(item) if item is not None else []) if other["id"] != one.turn]
            element.setAccessibilityLabel_(f"{one.widget.title if one.widget else 'Widget'}, {SIZE_WORDS.get(str(one.size), str(one.size))}"
                                           + (f", takes turns with {', '.join(others)}" if others else ""))
            element.setAccessibilityParent_(self.catcher)
            element.setAccessibilityFrameInParentSpace_(AppKit.NSMakeRect(x, STAGE_H - y - h, w, h))
            element.press = lambda i=ident: self.select(i)
            out.append(element)
        return out

    # --- the gallery ------------------------------------------------------------------------------------------------------------------------------

    def _gallery(self) -> None:
        self.tiles = []
        every = widgets.every()
        groups = [g for g in widgets.GROUPS if any(w.group == g for w in every)]
        pick = AppKit.NSSegmentedControl.segmentedControlWithLabels_trackingMode_target_action_(
            ["All", *groups], AppKit.NSSegmentSwitchTrackingSelectOne, None, None)
        pick.setSelectedSegment_(0)
        pick.sizeToFit()
        pick.setFrameOrigin_(AppKit.NSMakePoint(16, 2))
        self._on(pick, lambda c: self._fill(["", *groups][c.selectedSegment()]))
        self.low.addSubview_(pick)
        self.kinds = pick
        scroll = self.gallery = AppKit.NSScrollView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 32, W, LOW_H - 32))
        scroll.setDrawsBackground_(False)
        scroll.setHasVerticalScroller_(True)
        scroll.setAutohidesScrollers_(True)
        self.sheet = MintStudioFlat.alloc().initWithFrame_(scroll.bounds())
        scroll.setDocumentView_(self.sheet)
        self.low.addSubview_(scroll)
        self.every = every
        self._fill("")

    def _empty_gallery(self) -> None:
        for one in self.tiles:
            one.drop()
        for tile in list(self.sheet.subviews()):
            for area in list(tile.trackingAreas()):
                tile.removeTrackingArea_(area)
            tile.studio = tile.widget = tile.plus = tile.card = None
            tile.removeFromSuperview()
        self.tiles = []

    def _room(self) -> float:
        """How wide the gallery is: the options have the right side while there are any."""
        return W - (INSPECT_W if not self.off and (self.picked or self.homely) else 0)

    def _fill(self, group: str | None = None) -> None:
        self.group = self.group if group is None else group
        self._empty_gallery()
        wide = self._wide = self._room()
        self.gallery.setFrameSize_(AppKit.NSMakeSize(wide, LOW_H - 32))
        cols = 3 if wide > 900 else 2
        w, h = board_width(2), CELL_H
        gap = (wide - 32 - cols * w) / max(1, cols - 1)
        shown = [one for one in self.every if not self.group or one.group == self.group]
        for n, widget in enumerate(shown):
            r, c = divmod(n, cols)
            tile = MintGalleryTile.alloc().initWithFrame_(AppKit.NSMakeRect(16 + c * (w + gap), 4 + r * (h + 38), w, h + 30))
            tile.studio, tile.widget = self, widget
            size = "2x1" if "2x1" in widget.sizes else f"{widget.sizes[0][0]}x1"         # (a tile is one row high)
            wide_one = board_width(kit.Size.of(size).w)
            item = Item({"id": "gallery", "w": widget.id, "size": size, "set": {}}, min(w, wide_one), h)
            item.preview, item.widget = True, widget
            item.state = widget.sample()
            item.view.quiet = True
            item.draw()
            back = AppKit.NSView.alloc().initWithFrame_(item.view.frame())
            back.setWantsLayer_(True)
            back.layer().setBackgroundColor_(Quartz.CGColorCreateSRGB(0.06, 0.06, 0.07, 1))
            back.layer().setCornerRadius_(14)
            back.addSubview_(item.view)
            tile.addSubview_(back)
            tile.addSubview_(_label(widget.title, 4, h + 5, w - 8, 16, 11.5, bold=True))
            plus = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(w - 26, 4, 22, 22))
            plus.setImage_(gfx.symbol("plus.circle.fill", 15))
            plus.setContentTintColor_(AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*kit.TINTS["mint"], 1.0))
            plus.setHidden_(True)
            tile.addSubview_(plus)
            tile.plus, tile.card = plus, item.view
            tile.setToolTip_(widget.about)
            tile.setAccessibilityElement_(True)
            tile.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
            tile.setAccessibilityLabel_(f"Add {widget.title}")
            tile.setAccessibilityHelp_(widget.about)
            self.sheet.addSubview_(tile)
            self.tiles.append(item)
        rows = -(-len(shown) // cols)
        self.sheet.setFrameSize_(AppKit.NSMakeSize(wide, max(LOW_H - 32, rows * (h + 38) + 12)))

    def put_on(self, widget, at: int | None = None) -> None:
        from mint.ui import notch
        now, self.ring, left_out, was = self.now, "", "", ""
        if self.at_home and now["side"] != "widgets":       # the first one of the user's: with what was there, not the usual ones
            was = notch.beside(now["side"])
            (now, kept), at = home.with_widgets(now, was, widget), None
            left_out = "" if kept else NO_ROOM[was]
        board, ident = (home if self.homely else boards).add(now, widget, at)
        if was and home.AS_WIDGET.get(was) == widget.id and not home.fits(board):
            board, ident = home.add(now, widget, 0)         # (what was beside Mint, as a widget: where it was)
        if self.homely and ident and not home.fits(board):
            if left_out or was and home.AS_WIDGET.get(was) == widget.id:         # nothing comes, so nothing goes
                self.hint.setStringValue_(FULL_BEFORE.format(prefs.name()))
                return
            self.change_board(now)                          # (what fills it shows, if it didn't)
            self.hint.setStringValue_(FULL_HOME)
            return
        if not ident:
            self.hint.setStringValue_(f"A board holds {boards.MOST_ITEMS} widgets. Make another board for more.")
            return
        self.change_board(board)
        self.select(ident)
        if self.board.view.tall and at is None:               # it came under what shows: go there
            self.board.sheet.scrollPoint_(AppKit.NSMakePoint(0, self.board.sheet.frame().size.height))
            self.board.view.reflectScrolledClipView_(self.board.view.contentView())
        self.marks()
        if left_out:
            self.hint.setStringValue_(left_out)

    def lift(self, widget, card) -> None:
        self.held = {"what": "new", "widget": widget}
        self._ghost(card)

    def carry(self, at) -> None:
        if self.ghost is None:
            return
        size, y = self.ghost.frame().size, H - at.y
        self.ghost.setFrameOrigin_(AppKit.NSMakePoint(at.x - size.width / 2, y - size.height / 2))
        self.ghost.setAlphaValue_(0.98 if self._over_notch(at.x, y) else 0.7)

    def put(self, at) -> None:
        held, self.held = self.held, None
        self._no_ghost()
        x, y = at.x, H - at.y
        if held is not None and self._over_notch(x, y):
            self.put_on(held["widget"], self._place(x, y))

    # --- the row of boards ------------------------------------------------------------------------------------------------------------------------------

    _names = None

    def _bar(self) -> None:
        now, every, part = self.now, self._row(), self.part
        using = versions.in_use()
        names = (now["id"], [(b["id"], b["name"], b.get("on")) for b in every], self.versions is not None, self.off, self.saved,
                 using and using["name"], len(moments.every()))
        if names == self._names:
            return
        self._names = names
        for old in list(self.bar.subviews()):
            old.removeFromSuperview()
        kind = AppKit.NSSegmentedControl.segmentedControlWithLabels_trackingMode_target_action_(
            ["Home", "Boards", "With apps"], AppKit.NSSegmentSwitchTrackingSelectOne, None, None)
        kind.setSelectedSegment_(("", "boards", "apps").index(part))
        kind.setToolTip_("The notch’s Home, your own boards, or what Home shows with the app you use")
        kind.setAccessibilityLabel_("What to arrange")
        kind.sizeToFit()
        kind.setFrameOrigin_(AppKit.NSMakePoint(16, 10))
        self._on(kind, lambda c: self.pick((home.ID, boards.current()["id"], moments.every()[0]["id"])[c.selectedSegment()]))
        self.bar.addSubview_(kind)
        right = W - 16 - 84
        keep = self.keep = AppKit.NSButton.buttonWithTitle_target_action_("Saved" if self.saved else "Save", None, None)
        keep.setBezelStyle_(AppKit.NSBezelStyleRounded)
        keep.setEnabled_(not self.saved)
        if not self.saved:
            keep.setBezelColor_(AppKit.NSColor.controlAccentColor())
        keep.setFrame_(AppKit.NSMakeRect(right, 9, 84, keep.frame().size.height))
        keep.setToolTip_("Your notch as it is now is saved" if self.saved else f"Save the changes in “{using['name']}”" if using is not None else
                         "Keep your notch as it is now, under a name")
        self._on(keep, lambda _: self.save())
        self.bar.addSubview_(keep)
        right -= 6 + 104
        old = AppKit.NSButton.buttonWithTitle_target_action_("Versions", None, None)
        old.setImage_(gfx.symbol("clock.arrow.circlepath", 11))
        old.setImagePosition_(AppKit.NSImageLeading)
        old.setImageHugsTitle_(True)
        old.setBezelStyle_(AppKit.NSBezelStyleRounded)
        old.setButtonType_(AppKit.NSButtonTypePushOnPushOff)
        old.setState_(1 if self.versions is not None else 0)
        old.setFrame_(AppKit.NSMakeRect(right, 9, 104, old.frame().size.height))
        old.setToolTip_("Go back to one you saved, start from a ready one, or reset")
        self._on(old, lambda _: self.show_versions(self.versions is None))
        self.bar.addSubview_(old)
        self.dots = self.more = None
        if not part or self.off:                            # (Home is one; what is off has nothing to choose)
            return
        apps = part == "apps"
        right -= 12
        x = kind.frame().origin.x + kind.frame().size.width + 12
        room = right - x - 38 - 4 - 38
        chips = []
        for board in every:
            on = board["id"] == now["id"]
            chip = AppKit.NSButton.buttonWithTitle_target_action_(board["name"], None, None)
            chip.setBezelStyle_(AppKit.NSBezelStyleRounded)
            chip.setButtonType_(AppKit.NSButtonTypePushOnPushOff)
            chip.setState_(1 if on else 0)
            if on:
                chip.setBezelColor_(AppKit.NSColor.controlAccentColor())
            elif board.get("on") is False:
                chip.setAlphaValue_(0.5)
            chip.sizeToFit()

            def go(c, i=board["id"]):
                c.setState_(1)                              # (a click on the one that is on leaves it on)
                self.pick(i)
            self._on(chip, go)
            chips.append((chip, chip.frame().size.width, board["name"]))
        most = _share([w for _, w, _ in chips], room - 4 * len(chips))
        for chip, wide, name in chips:                      # (many long names: the longest are cut, none is lost)
            if wide > most:
                chip.cell().setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
                chip.setFrameSize_(AppKit.NSMakeSize(most, chip.frame().size.height))
                chip.setToolTip_(name)
            chip.setFrameOrigin_(AppKit.NSMakePoint(x, 9))
            self.bar.addSubview_(chip)
            x += chip.frame().size.width + 4
        more = AppKit.NSButton.buttonWithImage_target_action_(gfx.symbol("plus", 11), None, None)
        more.setBezelStyle_(AppKit.NSBezelStyleRounded)
        more.setFrame_(AppKit.NSMakeRect(x, 9, 38, more.frame().size.height or 26))
        words = "New group of apps" if apps else "New board"
        more.setToolTip_(words)
        more.setAccessibilityLabel_(words)
        more.setEnabled_(len(every) < (moments.MOST if apps else boards.MOST_BOARDS))
        # (Something just typed may have drawn the bar anew: the button there is now.)
        self._on(more, lambda _: self.new_group() if self.with_apps is not None else self._new_menu(self.more))
        self.bar.addSubview_(more)
        self.more = more
        dots = AppKit.NSButton.buttonWithImage_target_action_(gfx.symbol("ellipsis", 12), None, None)
        dots.setBezelStyle_(AppKit.NSBezelStyleRounded)
        dots.setFrame_(AppKit.NSMakeRect(x + 42, 9, 38, dots.frame().size.height or 26))
        words = f"Rename, reset or delete “{now['name']}”"
        dots.setToolTip_(words)
        dots.setAccessibilityLabel_(words)
        self._on(dots, lambda _: (self._group_menu if self.with_apps is not None else self._board_menu)(self.dots))
        self.bar.addSubview_(dots)
        self.dots = dots

    def _row(self) -> list[dict]:
        """What the row of names has: the boards, or the groups of apps. (Home is one by itself.)"""
        return {"": lambda: [home.now()], "boards": boards.all_boards, "apps": moments.every}[self.part]()

    # --- the switches --------------------------------------------------------------------------------------------------------------------------------

    def _switches(self) -> None:
        """Left of the gallery's kinds: are the boards in the notch, does it follow the apps? And what is there while it is off."""
        self.power = AppKit.NSSwitch.alloc().initWithFrame_(AppKit.NSMakeRect(19, 2, 38, 22))
        self.power.setControlSize_(AppKit.NSControlSizeSmall)
        self._on(self.power, lambda c: self.switch(bool(c.state())))
        self.power_words = _label("", 64, 5, 220, 17, 12.5, bold=True)
        self.nothing = MintStudioFlat.alloc().initWithFrame_(AppKit.NSMakeRect(0, 40, W, LOW_H - 40))
        for one in (self.power, self.power_words, self.nothing):
            self.low.addSubview_(one)

    def _low(self) -> None:
        """What is under the row of names: the switch, and the gallery or why there is none."""
        part, off, here = self.part, self.off, self.versions is None
        for one in (self.power, self.power_words):
            one.setHidden_(not part or not here)
        self.nothing.setHidden_(not off or not here)
        for one in (self.gallery, self.kinds):
            one.setHidden_(off or not here)
        if not part:
            return
        self.power.setState_(0 if off else 1)
        self.power.setAccessibilityLabel_(SWITCHES[part])
        self.power_words.setStringValue_(SWITCHES[part])
        for old in list(self.nothing.subviews()):
            old.removeFromSuperview()
        if off:
            for words, y, size, bold in ((OFF[part][0], 52, 16, True), (OFF[part][1], 78, 12.5, False)):
                line = _label(words, 100, y, W - 200, 20, size, bold=bold, dim=not bold)
                line.setAlignment_(AppKit.NSTextAlignmentCenter)
                self.nothing.addSubview_(line)
            button = self._on(AppKit.NSButton.buttonWithTitle_target_action_("Turn on", None, None), lambda _: self.switch(True))
            button.setBezelStyle_(AppKit.NSBezelStyleRounded)
            button.setFrame_(AppKit.NSMakeRect(W / 2 - 50, 108, 100, 28))
            self.nothing.addSubview_(button)

    def switch(self, on: bool) -> None:
        """Show the boards in the notch, or follow the apps, from now on (or not)."""
        if self.part:
            every = versions.now()
            self.change({**every, "show": {**every["show"], self.part: on}})

    def pick(self, ident: str) -> None:
        self.put_in()
        self.picked = self.ring = ""
        self._go_to(ident)
        self.refresh(moving=True)
        self.board.live.fresh()

    def _go_to(self, ident: str) -> None:
        self.on = ident
        if not self.homely:
            boards.pick(ident)

    # --- the versions ----------------------------------------------------------------------------------------------------------------------------------------

    def show_versions(self, on: bool) -> None:
        """The versions, instead of the gallery and the options."""
        if self.window is None or on == (self.versions is not None):
            return
        self.put_in()
        if on:
            self.picked = self.ring = ""
            self.versions = VersionsPane(self, W, LOW_H)
            self.low.addSubview_(self.versions.view)
            self.versions.draw()
        else:
            self.versions.drop()
            self.versions = None
        self._low()
        self._inspector()
        self._bar()
        self.marks()

    def use(self, one: dict, name: str) -> None:
        """Arrange the notch like this version or look. What it was is kept by itself, if it isn't already."""
        self.put_in()
        self._let_go()
        was, kept = versions.now(), versions.stored()
        ident = "" if one.get("last") else one.get("id", "")        # (Save goes on with it; a ready one becomes one of the user's)
        if versions.same(was, one):
            versions.go_on(ident)
            if versions.stored() != kept:
                self._step((None, "", None, kept, versions.stored()))
                self.refresh()
            self.hint.setStringValue_(f"It is like “{name}” already.")
            return
        versions.keep_last(was)
        versions.go_on(ident)
        self.picked = self.ring = ""
        gone = bool(self.part) and not one["show"][self.part]              # (what it doesn't have isn't what to look at)
        self.change({k: one[k] for k in ("home", "boards", "moments", "show")}, kept=kept, to=home.ID if gone else "")
        self.board.live.fresh()
        self.hint.setStringValue_(f"The notch is like “{name}” now. ⌘Z takes it back.")

    def reset(self, what: str, key: str = "") -> None:
        """Back to how it came: "home", "board" (like the ready board `key`), "group", "groups" or "all"."""
        now, usual = versions.now(), versions.usual()
        if what == "all":
            self.use(versions.fresh(usual), "Mint’s own")
            return
        self.put_in()
        self._let_go()
        on = self.now
        if what == "home":
            new = {**now, "home": usual["home"]}
        elif what == "groups":
            new = {**now, "moments": usual["moments"]}
        elif what == "group":
            new = {**now, "moments": moments.with_one(now["moments"], next(m for m in usual["moments"] if m["id"] == on["id"]))}
        else:
            ready = next(b for b in boards.ready() if b["key"] == key)
            known = {b["name"] for b in boards.ready()} - {b["name"] for b in now["boards"] if b["id"] != on["id"]}
            name = ready["name"] if on["name"] in known and ready["name"] in known else on["name"]        # (a name of the user's own stays)
            new = {**now, "boards": boards.with_board(now["boards"], versions.anew({**ready, "id": on["id"], "name": name}))}
        if versions.same(now, new):
            self.hint.setStringValue_("It is as it came already.")
            return
        kept = versions.stored()
        versions.keep_last(now)
        self.picked = self.ring = ""
        self.change(new, kept=kept)
        self.board.live.fresh()
        self.hint.setStringValue_("Reset. ⌘Z takes it back.")

    def reset_rows(self) -> list:
        """The menu behind Reset: what is on the stage first."""
        group = self.with_apps
        if self.at_home:
            rows = [("Reset Home", lambda: self.reset("home"))]
        elif group is not None:
            ready = any(m["id"] == group["id"] for m in moments.ready())
            rows = [(f"Reset “{group['name']}”", (lambda: self.reset("group")) if ready else None),
                    ("Reset all groups of apps", lambda: self.reset("groups"))]
        else:
            rows = [(f"Reset “{self.now['name']}” to", None),
                    *((f"    {b['name']}", lambda k=b["key"]: self.reset("board", k), b["about"]) for b in boards.ready())]
        return [*rows, None, ("Reset everything", lambda: self.reset("all"), "Home, the boards and the groups of apps, as they came")]

    def turn(self, way: int) -> None:
        """A swipe on the stage: the next board, as in the notch."""
        if self.off:
            return
        every = [b["id"] for b in self._row()]
        at = every.index(self.now["id"]) + way
        if 0 <= at < len(every):
            self.pick(every[at])

    def rename(self, ident: str, name: str) -> None:
        board = next((b for b in (*boards.all_boards(), *moments.every()) if b["id"] == ident), None)
        name = " ".join(name.split())[:boards.MOST_NAME]
        if board is not None and name and name != board["name"]:
            self.change_board({**board, "name": name}, side=False)     # (an option may have the cursor)

    def ask_name(self) -> None:
        """Rename the board or the group on the stage."""
        now = self.now
        what = "group" if self.with_apps is not None else "board"
        self.ask(f"Rename this {what}", "The name in the row above." if what == "group" else "The name you see in the notch.", now["name"],
                 "Rename", lambda name: self.rename(now["id"], name))

    def _menu(self, rows, sender) -> None:
        menu = AppKit.NSMenu.alloc().initWithTitle_("")
        menu.setAutoenablesItems_(False)
        for row in rows:
            if row is None:
                menu.addItem_(AppKit.NSMenuItem.separatorItem())
                continue
            words, fn, *hint = row                          # (its words, what it does, a hint, a symbol)
            item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(words, "fire:" if fn else None, "")
            item.setEnabled_(fn is not None)
            if hint[1:]:
                item.setImage_(gfx.symbol(hint[1], 12))
            if hint and hint[0]:
                item.setToolTip_(hint[0])
            if fn is not None:
                act = self._act(lambda _, f=fn: f())
                item.setTarget_(act)
                item.setRepresentedObject_(act)
            menu.addItem_(item)
        menu.popUpMenuPositioningItem_atLocation_inView_(None, AppKit.NSMakePoint(0, sender.bounds().size.height + 4), sender)

    def new_board(self, board: dict | None = None) -> None:
        every, ident = boards.add_board(boards.all_boards(), board)
        if ident:
            self.change_boards(every)
            self.pick(ident)

    def _new_menu(self, sender) -> None:
        given = boards.read_shared(str(AppKit.NSPasteboard.generalPasteboard().stringForType_(AppKit.NSPasteboardTypeString) or ""))
        rows = [("Empty board", lambda: self.new_board({"name": "New board", "items": []})), None, ("Ready to use", None)]
        rows += [(b["name"], lambda b=b: self.new_board(b), b["about"]) for b in boards.ready()]
        if given is not None:
            rows += [None, (f"“{given['name']}” from the clipboard", lambda: self.new_board(given))]
        self._menu(rows, sender)

    def _board_menu(self, sender) -> None:
        now, every = self.now, boards.all_boards()
        at = [b["id"] for b in every].index(now["id"])
        self._menu([("Rename", self.ask_name), ("Duplicate", lambda: self.new_board(now) if len(every) < boards.MOST_BOARDS else None),
                    ("Move left", (lambda: self.change_boards(boards.moved_board(every, now["id"], at - 1))) if at else None),
                    ("Move right", (lambda: self.change_boards(boards.moved_board(every, now["id"], at + 1))) if at < len(every) - 1 else None),
                    None, ("Copy, to share it", self.copy, "Without your own words, links and buttons"),
                    None, *self.reset_rows()[:-2],
                    None, ("Undo", self.undo if self.past else None),
                    ("Delete this board", (lambda: self.delete(now["id"])) if len(every) > 1 else None)], sender)

    # --- the groups of apps

    def new_group(self) -> None:
        every, ident = moments.add(moments.every())
        if ident:
            self.change_groups(every)
            self.pick(ident)

    def _group_menu(self, sender) -> None:
        now, every = self.with_apps, moments.every()
        self._menu([("Rename", self.ask_name), None, *self.reset_rows()[:-2], None, ("Undo", self.undo if self.past else None),
                    ("Delete this group", (lambda: self.delete_group(now["id"])) if len(every) > 1 else None)], sender)

    def delete_group(self, ident: str) -> None:
        rest = moments.without(moments.every(), ident)
        self.change_groups(rest)
        self.pick(rest[0]["id"])
        self.hint.setStringValue_("Deleted. ⌘Z brings it back.")

    def _group_options(self, sheet, scroll, w: float) -> None:
        """When a group shows (its apps), and what it does besides."""
        now = self.with_apps
        sheet.addSubview_(_label(now["name"], 8, 2, w - 30, 20, 14, bold=True))
        y = 24.0
        words = moments.about(now["id"]) or "Home shows these widgets while one of these apps is in front."
        about = _label(words, 8, y, w - 10, dim=True, size=11.5, lines=3)
        sheet.addSubview_(about)
        y += about.frame().size.height + 10
        also = {"call": "Also while a call is on in your browser, Slack and the like.", "film": "Also while a video fills the screen in your browser."}
        for option in (kit.switch("on", "Use this group", True),
                       kit.switch("quiet", "Plain notch", False, "Closed, it shows nothing: no face, no song, no news.")):
            y = self._option(sheet, y, w, (now["id"], ""), option, now)
        sheet.addSubview_(_label("Its apps on this Mac", 8, y + 4, w - 16, 17, 12, bold=True))
        y = self._apps(sheet, y + 24, w, None, now["apps"], lambda new: self.set_group(now["id"], "apps", new), known=True)
        if now["also"]:
            hint = _label(also[now["also"]], 8, y, w - 16, dim=True, size=10.5, lines=3)
            sheet.addSubview_(hint)
            y += hint.frame().size.height + 4
        sheet.setFrameSize_(AppKit.NSMakeSize(INSPECT_W - 6, max(y + 8, LOW_H - 4)))
        scroll.setDocumentView_(sheet)
        self.side.addSubview_(scroll)
        if getattr(self, "_scrolled", ("", 0))[0] == now["id"]:
            sheet.scrollPoint_(AppKit.NSMakePoint(0, self._scrolled[1]))
        self._list = (now["id"], scroll)

    def set_group(self, ident: str, key: str, change) -> None:
        group = next((m for m in moments.every() if m["id"] == ident), None)
        if group is None:
            return
        listed = getattr(self, "_list", None)
        if listed is not None and listed[0] == ident:
            self._scrolled = (ident, listed[1].contentView().bounds().origin.y)
        self.change_board({**group, key: change(group[key])}, side=False)
        AppHelper.callAfter(self._inspector)

    def copy(self) -> None:
        board = AppKit.NSPasteboard.generalPasteboard()
        board.clearContents()
        board.setString_forType_(boards.shared(self.now), AppKit.NSPasteboardTypeString)
        self.hint.setStringValue_("Copied. Paste it to someone: “+” makes a board of it.")

    def delete(self, ident: str) -> None:
        self.change_boards(boards.without_board(boards.all_boards(), ident))
        self.pick(self.now["id"])
        self.hint.setStringValue_("Deleted. ⌘Z brings it back.")

    # --- the options of the one that is picked ----------------------------------------------------------------------------------------------------------------

    def _inspector(self) -> None:
        self._as_now()
        for old in list(self.side.subviews()):
            old.removeFromSuperview()
        one = self.board.items.get(self.picked)
        shown = (one is not None or self.homely) and self.versions is None and not self.off      # (Home has options of its own)
        self.side.setHidden_(not shown)
        if self._room() != self._wide:
            self._fill()
        self.kinds.setFrameOrigin_(AppKit.NSMakePoint(self._wide - 16 - self.kinds.frame().size.width if self.part else 16, 2))
        if not shown:
            return
        w = INSPECT_W - 24
        scroll = AppKit.NSScrollView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, INSPECT_W - 6, LOW_H - 4))
        scroll.setDrawsBackground_(False)
        scroll.setHasVerticalScroller_(True)
        scroll.setAutohidesScrollers_(True)
        sheet = MintStudioFlat.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, INSPECT_W - 6, 10))
        if one is None:
            (self._home_options if self.at_home else self._group_options)(sheet, scroll, w)
            return
        widget = one.widget
        sheet.addSubview_(_label(widget.title if widget else "Not installed any more", 8, 2, w - 30, 20, 14, bold=True))
        y = 24.0
        about = _label(widget.about if widget else "The Mint app this widget belongs to was removed.", 8, y, w - 10, dim=True, size=11.5, lines=3)
        sheet.addSubview_(about)
        y += about.frame().size.height + 10
        slot, ident, on = self.picked, self.which, self.on
        item, saved = boards.place_of(self.now, ident), boards.one_of(self.now, ident)
        if saved is not None:
            y = Place(self, (on, ident), item, saved).draw(sheet, y, w)
        if widget is not None and saved is not None:
            chosen = widget.chosen(saved["set"])
            for option in widget.options:
                y = self._option(sheet, y, w, (on, ident), option, chosen)
        off = self._on(AppKit.NSButton.buttonWithTitle_target_action_("Take it off" if item is None or len(boards.turns(item)) < 2 else "Take them all off", None, None),
                       lambda _: self.take_off(slot))
        off.setBezelStyle_(AppKit.NSBezelStyleRounded)
        off.sizeToFit()
        off.setFrameOrigin_(AppKit.NSMakePoint(4, y + 4))
        sheet.addSubview_(off)
        sheet.setFrameSize_(AppKit.NSMakeSize(INSPECT_W - 6, max(y + 42, LOW_H - 4)))
        scroll.setDocumentView_(sheet)
        self.side.addSubview_(scroll)
        if getattr(self, "_scrolled", ("", 0))[0] == ident:             # a changed option doesn't jump the list
            sheet.scrollPoint_(AppKit.NSMakePoint(0, self._scrolled[1]))
        self._list = (ident, scroll)

    def _home_options(self, sheet, scroll, w: float) -> None:
        """What is beside Mint, and which round buttons are under it."""
        now = self.now
        sheet.addSubview_(_label("Home", 8, 2, w - 30, 20, 14, bold=True))
        beside = kit.choice("side", "Beside " + prefs.name(), home.SIDES, "calendar", self._home_note(now["side"]))
        rounds = kit.several("buttons", "Round buttons", tuple((key, title) for key, _, title in home.BUTTONS if prefs.voice() or key not in home.VOICE), (),
                             "Stop shows by itself while there is something to stop.")
        y = 32.0
        for option in (beside, rounds):
            y = self._option(sheet, y, w, (home.ID, ""), option, now)
        sheet.setFrameSize_(AppKit.NSMakeSize(INSPECT_W - 6, max(y + 8, LOW_H - 4)))
        scroll.setDocumentView_(sheet)
        self.side.addSubview_(scroll)
        self._list = None

    @staticmethod
    def _home_note(side: str) -> str:
        from mint.ui.notch import beside
        shown = beside(side)
        if side == "calendar" and shown != side:
            return f"{prefs.name()} can’t see your calendar yet" + (": until then the battery shows." if shown == "battery" else ".")
        if side == "battery" and prefs.get("notch_battery") is False:
            return "Battery is off in Settings ▸ Customize notch: nothing shows."
        if side == "battery" and shown != side:
            return "This Mac has no battery: nothing shows."
        return "Click a widget on the left to add it." if side == "widgets" else ""

    def set_home(self, key: str, change) -> None:
        self.change_board({**home.now(), key: change(home.now()[key])}, side=False)
        AppHelper.callAfter(self._inspector)

    def set_option(self, where: tuple[str, str], key: str, change, side: bool = True) -> None:
        """where: (the board, the widget on it): another board may have come on the stage since, with the same widget on it.
        change(the value as it is now) -> the new one. It is put in at once, so it can't undo what the next click does.
        side: draw the options again (not for typed words: the next field may already have the cursor)."""
        ident = where[1]
        every = versions.now()
        board = next((b for b in (every["home"], *every["boards"], *every["moments"]) if b["id"] == where[0]), None)
        item = boards.one_of(board, ident) if board is not None else None
        widget = widgets.get(item["w"]) if item is not None else None
        if widget is None:
            return
        listed = getattr(self, "_list", None)
        if listed is not None and listed[0] == ident:
            self._scrolled = (ident, listed[1].contentView().bounds().origin.y)
        before = never(boards.place_of(board, ident), ident)
        board = boards.change(board, ident, set={**item["set"], key: change(widget.chosen(item["set"])[key])})
        self.change_board(board, side=False)
        said = never(boards.place_of(board, ident), ident)
        if said and not before:
            self.hint.setStringValue_(said)                 # (like a link without hours, in the place of the clock)
        if side:
            AppHelper.callAfter(self._inspector)            # (not in the middle of the control's own click)

    def set_when(self, where: tuple[str, str], when: dict, side: bool = True) -> None:
        """When this widget shows. where, side: as for set_option."""
        self._change_place(where[0], lambda board: boards.change(board, where[1], when=when), side)

    def join(self, where: tuple[str, str], widget) -> None:
        """This widget takes turns with the one at `where`, in its place."""
        said = [None, ""]

        def add(board):
            board, *said[:] = join(board, where[1], widget)
            return board
        if self._change_place(where[0], add, False) and said[0]:
            place = boards.place_of(self.now, said[0])
            self.select(place["id"], said[0])
        AppHelper.callAfter(self._inspector)
        self.hint.setStringValue_(said[1])

    def leave(self, board: str, ident: str) -> None:
        """This one doesn't take turns any more."""
        if ident == self.which:                             # (another one of them is picked then)
            rest = [one["id"] for one in boards.turns(boards.place_of(self.now, ident) or {"id": "", "w": "", "set": {}}) if one["id"] not in (ident, "")]
            self.which = rest[0] if rest else ""
        said = [""]

        def out(now):
            now, said[0] = leave(now, ident)
            return now
        if self._change_place(board, out) and said[0]:
            self.hint.setStringValue_(said[0])

    def move_up(self, board: str, ident: str) -> None:
        self._change_place(board, lambda now: boards.turn_up(now, ident))

    def _change_place(self, ident: str, change, side: bool = True) -> bool:
        """change(the board or Home with this id) -> how it is from now on. -> did it change?"""
        every = versions.now()
        board = next((b for b in (every["home"], *every["boards"], *every["moments"]) if b["id"] == ident), None)
        if board is None:
            return False
        listed = getattr(self, "_list", None)
        if listed is not None:
            self._scrolled = (listed[0], listed[1].contentView().bounds().origin.y)
        done = self.change_board(change(board), side=False)
        if side:
            AppHelper.callAfter(self._inspector)
        return done

    def look_at_place(self, ident: str, at) -> None:
        """This place as it will be at another time today (None: as it is now)."""
        self.peek = (ident, at) if at is not None else None
        self.board.look_now()
        self.look_at(ident, at)
        self.marks()

    def _as_now(self) -> None:
        """No look at another time any more: the line that was dragged goes."""
        for ident in {one.id for one in self.board.items.values() if one.at is not None} | ({self.peek[0]} if self.peek is not None else set()):
            self.look_at_place(ident, None)

    def _option(self, sheet, y: float, w: float, where: tuple[str, str], option, chosen: dict) -> float:
        value = chosen[option.key]

        def put(new, side=True):
            change = new if callable(new) else lambda now: new
            if where == (home.ID, ""):
                self.set_home(option.key, change)
            elif not where[1]:
                self.set_group(where[0], option.key, change)
            else:
                self.set_option(where, option.key, change, side)
        if option.kind == "switch":
            sheet.addSubview_(_label(option.title, 8, y + 3, w - 60, 17))
            switch = self._on(AppKit.NSSwitch.alloc().initWithFrame_(AppKit.NSMakeRect(w - 44, y, 40, 22)), lambda c: put(bool(c.state())))
            switch.setControlSize_(AppKit.NSControlSizeSmall)
            switch.setState_(1 if value else 0)
            switch.setAccessibilityLabel_(option.title)
            sheet.addSubview_(switch)
            y += 30
        elif option.kind == "choice":
            rows = option.choices()
            sheet.addSubview_(_label(option.title, 8, y + 5, 120, 17))
            popup = AppKit.NSPopUpButton.alloc().initWithFrame_pullsDown_(AppKit.NSMakeRect(130, y, w - 134, 26), False)
            for n, (_, title) in enumerate(rows):                       # (by hand: two rows with the same words are two rows)
                popup.menu().addItem_(AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, None, ""))
                if rows[n][0] == value:
                    popup.selectItemAtIndex_(n)
            popup.setAccessibilityLabel_(option.title)
            self._on(popup, lambda c: put(rows[c.indexOfSelectedItem()][0]))
            sheet.addSubview_(popup)
            y += 32
        elif option.kind == "words":
            sheet.addSubview_(_label(option.title, 8, y + 4, 120, 17))
            sheet.addSubview_(self._field(130, y, w - 134, value, lambda v: put(v, side=False), option.title))
            y += 32
        else:
            sheet.addSubview_(_label(option.title, 8, y, w - 16, 17, 12, bold=True))
            y = {"several": self._several, "apps": self._apps, "buttons": self._buttons, "links": self._links}[option.kind](sheet, y + 20, w, option, list(value), put)
        if option.hint:
            hint = _label(option.hint, 8, y - 2, w - 16, dim=True, size=10.5, lines=3)
            sheet.addSubview_(hint)
            y += hint.frame().size.height + 4
        return y + 2

    def _field(self, x, y, w, words: str, put, title: str, example: str = ""):
        field = AppKit.NSTextField.textFieldWithString_(words)
        field.setFrame_(AppKit.NSMakeRect(x, y, w, 24))
        field.setBezelStyle_(AppKit.NSTextFieldRoundedBezel)
        field.setAccessibilityLabel_(title)
        field.setPlaceholderString_(example)
        was = [words]

        def ended(f):
            now = str(f.stringValue())[:kit.MOST_WORDS]
            if now != was[0]:                               # (only looked at: nothing to save, and nothing to take back)
                was[0] = now
                put(now)
        act = self._act(ended)
        field.setDelegate_(act)
        objc.setAssociatedObject(field, "mint-act", act, objc.OBJC_ASSOCIATION_RETAIN_NONATOMIC)
        return field

    def _several(self, sheet, y, w, option, value, put) -> float:
        rows = option.choices()

        def flip(key, on):
            put(lambda now: [*[k for k in now if k != key], *([key] if on else [])])
        for n, (key, title) in enumerate(rows):
            box = AppKit.NSButton.checkboxWithTitle_target_action_(title, None, None)
            box.setFont_(AppKit.NSFont.systemFontOfSize_(11.5))
            box.setState_(1 if key in value else 0)
            box.setFrame_(AppKit.NSMakeRect(8 + (n % 2) * (w / 2 - 4), y + (n // 2) * 21, w / 2 - 8, 19))
            box.cell().setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
            box.setToolTip_(title)
            self._on(box, lambda c, k=key: flip(k, bool(c.state())))
            sheet.addSubview_(box)
        return y + -(-len(rows) // 2) * 21 + 6

    def _row_buttons(self, sheet, y, w, n: int, put, order: bool = True) -> None:
        """Up, and off, at the right end of a list's row."""
        x = w - 30
        for symbol, tip, new in (("xmark", "Take it off", lambda now: now[:n] + now[n + 1:]),
                                 ("chevron.up", "Up", lambda now: [*now[:n - 1], *now[n:n + 1], now[n - 1], *now[n + 1:]])):
            if tip != "Up" or n and order:
                button = AppKit.NSButton.buttonWithImage_target_action_(gfx.symbol(symbol, 9), None, None)
                button.setBordered_(False)
                button.setFrame_(AppKit.NSMakeRect(x, y, 24, 24))
                button.setToolTip_(tip)
                button.setAccessibilityLabel_(tip)
                self._on(button, lambda _, v=new: put(v))
                sheet.addSubview_(button)
            x -= 24

    def _apps(self, sheet, y, w, option, value, put, known: bool = False) -> float:
        """known: a group of apps. It knows apps that this Mac doesn't have (they aren't listed), and their order says nothing."""
        for n, app in enumerate(value):
            if known and not kit.installed(app):
                continue
            art = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(8, y + 2, 20, 20))
            art.setImage_(gfx.app_icon("bundle", app))
            sheet.addSubview_(art)
            sheet.addSubview_(_label(kit.app_name(app), 34, y + 4, w - 96, 17))
            self._row_buttons(sheet, y, w, n, put, order=not known)
            y += 25
        add = self._on(AppKit.NSButton.buttonWithTitle_target_action_("Add an app", None, None),
                       lambda _: self._choose_app(lambda app: put(lambda now: now if app in now else [*now, app])))
        add.setBezelStyle_(AppKit.NSBezelStyleRounded)
        add.sizeToFit()
        add.setFrameOrigin_(AppKit.NSMakePoint(4, y + 2))
        sheet.addSubview_(add)
        return y + 36

    def _choose_app(self, done) -> None:
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setDirectoryURL_(AppKit.NSURL.fileURLWithPath_("/Applications"))
        panel.setAllowedFileTypes_(["app"])
        panel.setPrompt_("Add")
        panel.setMessage_("Pick an app for the notch.")

        def chosen(answer):
            url = panel.URL()
            bundle = AppKit.NSBundle.bundleWithURL_(url) if answer == AppKit.NSModalResponseOK and url is not None else None
            if bundle is not None and bundle.bundleIdentifier():
                done(str(bundle.bundleIdentifier()))
        panel.beginSheetModalForWindow_completionHandler_(self.window, chosen)

    def _buttons(self, sheet, y, w, option, value, put) -> float:
        def with_one(n, side=True, **new):
            put(lambda now: [{**b, **new} if i == n else b for i, b in enumerate(now)], side)
        for n, one in enumerate(value):
            sheet.addSubview_(self._field(6, y, w - 104, one["title"], lambda v, n=n: with_one(n, False, title=v), "The button’s name", "Name"))
            art = AppKit.NSPopUpButton.alloc().initWithFrame_pullsDown_(AppKit.NSMakeRect(w - 98, y - 1, 48, 26), False)
            for symbol, title in SYMBOLS:
                item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, None, "")
                item.setImage_(gfx.symbol(symbol, 11))
                art.menu().addItem_(item)
                if symbol == one.get("symbol"):
                    art.selectItem_(item)
            art.cell().setImagePosition_(AppKit.NSImageOnly)
            art.setAccessibilityLabel_("Picture")
            self._on(art, lambda c, n=n: with_one(n, symbol=SYMBOLS[c.indexOfSelectedItem()][0]))
            sheet.addSubview_(art)
            self._row_buttons(sheet, y, w, n, put)
            y += 27
            kind = AppKit.NSPopUpButton.alloc().initWithFrame_pullsDown_(AppKit.NSMakeRect(4, y, 118, 26), False)
            kind.setFont_(AppKit.NSFont.systemFontOfSize_(11))
            for key, title in KINDS:
                kind.addItemWithTitle_(title)
            kind.selectItemAtIndex_([k for k, _ in KINDS].index(one["kind"]))
            kind.setAccessibilityLabel_("What it does")
            self._on(kind, lambda c, n=n: with_one(n, kind=KINDS[c.indexOfSelectedItem()][0], what=""))
            sheet.addSubview_(kind)
            if one["kind"] in ("ask", "link"):
                sheet.addSubview_(self._field(126, y + 1, w - 132, one["what"], lambda v, n=n: with_one(n, False, what=v),
                                              "What to ask" if one["kind"] == "ask" else "The address",
                                              "What to ask" if one["kind"] == "ask" else "example.com"))
            else:
                words = (kit.app_name(one["what"]) if one["kind"] == "app" else one["what"]) if one["what"] else "Choose"
                pick = AppKit.NSButton.buttonWithTitle_target_action_(words, None, None)
                pick.setBezelStyle_(AppKit.NSBezelStyleRounded)
                pick.setFrame_(AppKit.NSMakeRect(122, y - 1, w - 126, 28))
                pick.cell().setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)

                def got(what, n=n, app=one["kind"] == "app"):
                    put(lambda now: [{**b, "what": what, "title": b["title"] if b["title"] not in ("", "New") else
                                      kit.app_name(what) if app else what} if i == n else b for i, b in enumerate(now)])
                self._on(pick, (lambda _, g=got: self._choose_app(g)) if one["kind"] == "app" else (lambda c, g=got: self._choose_shortcut(c, g)))
                sheet.addSubview_(pick)
            y += 38
        add = self._on(AppKit.NSButton.buttonWithTitle_target_action_("Add a button", None, None),
                       lambda _: put(lambda now: [*now, {"title": "New", "symbol": "sparkles", "kind": "ask", "what": ""}]))
        add.setBezelStyle_(AppKit.NSBezelStyleRounded)
        add.sizeToFit()
        add.setFrameOrigin_(AppKit.NSMakePoint(4, y))
        add.setEnabled_(len(value) < 12)
        sheet.addSubview_(add)
        return y + 34

    def _links(self, sheet, y, w, option, value, put) -> float:
        """The quick links: the day with their hours, then each with when it shows. A click changes one, in a box over the window."""
        import datetime as dt

        from mint.ui import link_editor
        from mint.widgets import links as quick
        from mint.widgets.links import faces, spots
        now, ident, hidden = dt.datetime.now(), self.picked, quick.hidden()                         # (the place it is in)
        if any(one["when"]["kind"] in ("hours", "day") for one in value):
            line = link_editor.MintDayLine.make(w - 14, value, lambda at: self.look_at(ident, at))
            line.setFrameOrigin_(AppKit.NSMakePoint(8, y + 2))
            sheet.addSubview_(line)
            y += line.frame().size.height + 6
        item = self.board.items.get(ident)
        pictures = faces.kept(value) if item is None or item.widget is None or item.chosen.get("pictures") is not False else {}
        for n, one in enumerate(value):
            row = link_editor.MintLinkRow.make(w - (54 if n else 30), one, pictures, spots.status_words(one, now, hidden, quick.clock).rstrip("."),
                                               lambda one=one: self.edit_link(one, put))
            row.setFrameOrigin_(AppKit.NSMakePoint(4, y))
            sheet.addSubview_(row)
            self._row_buttons(sheet, y + 6, w, n, put)
            y += 38
        add = self._on(AppKit.NSButton.buttonWithTitle_target_action_("Add a link", None, None), lambda _: self.edit_link(None, put))
        add.setBezelStyle_(AppKit.NSBezelStyleRounded)
        add.sizeToFit()
        add.setFrameOrigin_(AppKit.NSMakePoint(4, y + 2))
        add.setEnabled_(len(value) < spots.MOST)
        sheet.addSubview_(add)
        return y + 38

    def edit_link(self, one: dict | None, put) -> None:
        """The box for a quick link (None: a new one). put() as for every option."""
        import datetime as dt
        from mint.ui.link_editor import LinkEditor
        from mint.widgets import links as quick
        self.put_in()
        self._let_go()
        self._no_question()

        def closed():
            self.asking = None
            if self.window is not None:
                self.window.makeFirstResponder_(self.catcher)

        def done(new):
            if new["id"] in quick.hidden():                     # (it was hidden for today, and is wanted again)
                prefs.update(quick.HIDDEN, lambda kept: {k: v for k, v in (kept or {}).items() if k != new["id"]})
            put(lambda now: [new if old["id"] == new["id"] else old for old in now] if any(old["id"] == new["id"] for old in now) else [*now, new])
        item, when = self.board.items.get(self.picked), link_hours(boards.place_of(self.now, self.which), self.which, dt.date.today())
        self.asking = LinkEditor(self.root, one, done, closed, item is None or item.widget is None or item.chosen.get("pictures") is not False, when)

    def look_at(self, ident: str, at) -> None:
        """This widget as it will be at another time today (None: as it is now)."""
        one = self.board.items.get(ident)
        if one is None:
            return
        one.at = at
        one.draw()
        if at is None:
            one.read_at = -1e9
            self.board.live.update()

    def _choose_shortcut(self, sender, done) -> None:
        """The names come from the Shortcuts app: that takes a moment, so not on this thread."""
        import threading

        def work():
            from mint.tools import shortcuts
            try:
                names = list(shortcuts.names(fresh=True))
            except Exception:
                names = []
            AppHelper.callAfter(show, names)

        def show(names):
            if self.window is not None and sender.window() is not None:
                self._menu([(n, lambda n=n: done(n)) for n in names[:60]] or [("No shortcuts yet: make one in the Shortcuts app", None)], sender)
        threading.Thread(target=work, daemon=True, name="studio-shortcuts").start()


studio = Studio()
_listening: list = []


def _follow() -> None:
    """The setting changes outside the window too: a swipe in the notch, or Mint's other half."""
    if _listening:
        return

    def changed(key, value=None) -> None:
        if key in (boards.PREF, boards.NOW, notch_board.PREF, "notch_mode", "notch_battery", "voice_on", "mic", home.PREF, home.SIDE, home.ROUND,
                   moments.PREF, moments.FOLLOW, versions.PREF, versions.ON) and studio.window is not None:
            AppHelper.callAfter(studio.from_outside)
    prefs.on_change(changed)
    _listening.append(changed)


def open_studio(item: str = "", board: str = "") -> None:
    """Main thread. item: the widget to begin with (its id on the board that shows, or on Home). board: "home" for Home, a group of
    apps' id, APPS or VERSIONS."""
    studio.show(item, board)
