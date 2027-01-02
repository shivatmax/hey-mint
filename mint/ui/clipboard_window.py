# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The clipboard: Mint turns into it. A compact black card grows out of the orb (top right, or
wherever the orb sits) with Mint's little face in its corner, like the island.

Open it with ⌃⌥V (Settings ▸ Shortcuts), "open my clipboard", or the menu bar; the same key,
Esc, the × or a click on the face closes it.

* Everything is in it: what you copy (⌘C), every screenshot, and what Mint copies.
* Three tabs: All · Mint · Pinned (up to 100 pins, kept for good), a search box (just type), and a button beside it to
  show only links, pictures, one app ... or to pause.
* Select: click one; tap its circle (or ⌘-click) to add or remove; ⇧-click for a run; ⌘A for all; ↑ and ↓. Selected clips
  show their order (1, 2, 3) - the order they are pasted in. Pasting or copying clears the pick, and every open
  starts with nothing selected.
* Double-click or Return: paste into the app you were in (the clip stays); ⇧Return without its formatting; ⌘1 to ⌘9 the
  first nine at once. (Settings: a click can paste or copy instead.) Copy puts the
  selection on the clipboard for you to paste (several pictures or files as files, several
  texts joined). Pin keeps it. Save (⌘S) makes files in Downloads: text as a .txt named from its first
  words, a picture as .png, copied files as copies. Delete removes it. Drag a clip out into any app.
* Right-click a clip for more: paste it in upper case, open a link, show a file, never keep from that app.
* Each clip has its own Copy button (⧉): it goes on the clipboard and to the top of the list, for you to paste
  wherever and whenever you like (nothing is pasted).
* Rest the pointer on a clip and its preview opens beside the card: the picture large, or the whole text
  (scrollable). Space shows or hides it for the selected clip.

Only the rows in sight are built (there may be thousands). How long and how many: core/clip_rules.py.

The history is clip_tools.HISTORY (on this Mac; a copied key or token only masked, in memory, for a few minutes); this card shows it and acts
on it. Like all of Mint's windows it never appears in screen shares.
"""

from __future__ import annotations

import functools
import logging
import math
import os
import re
import threading
import time
from pathlib import Path

import AppKit
import objc
import Quartz
from PyObjCTools import AppHelper

from mint.core import clip_rules, prefs
from mint.tools import clipboard as clip_tools
from mint.ui import gfx

log = logging.getLogger("mint.ui.clipboard_window")

RELEASE_AFTER = 30.0       # s hidden before the card is released (Mint Lite keeps no window for ever: ~30 MB)

W = 364
HEIGHTS = {"normal": 480, "tall": 720}
ROW = 50
NEAR = 5                   # rows built above and below the ones in sight
NUMBER_KEYS = {18: 1, 19: 2, 20: 3, 21: 4, 23: 5, 22: 6, 26: 7, 28: 8, 25: 9}       # key codes of 1 to 9 above the letters
ROWS_KEPT = 120            # built rows kept for scrolling back
FACE = 24
MAX_PINS = clip_tools.PINS_MOST
TABS = (("all", "All"), ("mint", "Mint"), ("pinned", "Pinned"))
X_SIZE = 28                # the card's ×: big and plain to see
PREVIEW_W, PREVIEW_MAX_H = 340, 420
PREVIEW_AFTER = 0.45       # resting on a clip this long opens its preview
KINDS = (("", "Everything"), ("text", "Text"), ("link", "Links"), ("image", "Pictures"), ("screenshot", "Screenshots"), ("files", "Files"))
APPS_SHOWN = 12            # in the filter's menu: the ones copied from last
LINK = re.compile(r"(https?://|www\.)\S+$", re.I)
CHANGES = (("UPPER CASE", str.upper), ("lower case", str.lower),
           ("Title Case", lambda text: re.sub(r"\S+", lambda m: m[0][:1].upper() + m[0][1:].lower(), text)),
           ("On one line", lambda text: " ".join(text.split())))
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".heic", ".webp", ".tiff", ".bmp")
SURFACE = (0.055, 0.055, 0.068)      # a shade lighter than pure black, so the card reads on a dark screen
EDGE = 0.22                          # its border: plain to see on black
INK = (1.0, 1.0, 1.0)
DIM = (0.62, 0.63, 0.68)
HINTS = {"pick": "Double-click pastes · ⌘1 to ⌘9 too · right-click for more",
         "paste": "A click pastes · ⌘1 to ⌘9 too · right-click for more",
         "copy": "A click copies · double-click pastes · right-click for more"}
SOURCES = {"you": ("You", (0.62, 0.66, 0.74)), "mint": ("Mint", None), "screenshot": ("Screenshot", (0.35, 0.62, 1.0)),
           "pinned": ("Pinned", (1.0, 0.62, 0.1)), "phone": ("Phone", (0.45, 0.8, 0.5))}


def _cg(rgb, alpha=1.0):
    return Quartz.CGColorCreateGenericRGB(rgb[0], rgb[1], rgb[2], alpha)


def _ns(rgb, alpha=1.0):
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(rgb[0], rgb[1], rgb[2], alpha)


def _font(size, weight=AppKit.NSFontWeightRegular):
    return AppKit.NSFont.systemFontOfSize_weight_(size, weight)


def _ago(at: float) -> str:
    seconds = int(time.time() - at)
    if seconds < 60:
        return "now"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


def link_of(h: dict) -> str:
    """The address, if the clip is nothing else."""
    text = str(h.get("text") or "").strip() if h.get("kind") == "text" and not h.get("secret") and not h.get("long") else ""
    if not LINK.match(text):
        return ""
    return text if text.lower().startswith("http") else "https://" + text


def is_kind(h: dict, kind: str) -> bool:
    if kind == "link":
        return bool(link_of(h))
    return not kind or (h.get("source") == "screenshot" if kind == "screenshot" else h.get("kind") == kind)


@functools.lru_cache(maxsize=48)
def _source_icon(bundle: str):
    """The icon of the app a clip is from, small (a whole icon holds every size it comes in)."""
    icon = gfx.app_icon("bundle", bundle)
    if icon is None:
        return None
    icon = icon.copy()
    icon.setSize_(AppKit.NSMakeSize(32, 32))
    return AppKit.NSImage.alloc().initWithCGImage_size_(gfx.cg_image(icon), AppKit.NSMakeSize(32, 32))


def _label(text, size=13, weight=AppKit.NSFontWeightRegular, rgb=INK, alpha=1.0):
    field = AppKit.NSTextField.labelWithString_(text)
    field.setFont_(_font(size, weight))
    field.setTextColor_(_ns(rgb, alpha))
    field.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
    return field


def _icon_title(symbol: str, words: str, color):
    """A button title with its SF Symbol inline, both in one colour and centred together."""
    config = AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(10, AppKit.NSFontWeightSemibold)
    config = config.configurationByApplyingConfiguration_(
        AppKit.NSImageSymbolConfiguration.configurationWithPaletteColors_([color]))
    image = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbol, None)
    text = AppKit.NSMutableAttributedString.alloc().init()
    if image is not None:
        attachment = AppKit.NSTextAttachment.alloc().init()
        attachment.setImage_(image.imageWithSymbolConfiguration_(config))
        text.appendAttributedString_(AppKit.NSAttributedString.attributedStringWithAttachment_(attachment))
    text.appendAttributedString_(AppKit.NSAttributedString.alloc().initWithString_attributes_(
        "  " + words, {AppKit.NSForegroundColorAttributeName: color,
                       AppKit.NSFontAttributeName: _font(12, AppKit.NSFontWeightSemibold)}))
    return text


class _ClipboardPanel(AppKit.NSPanel):
    def canBecomeKeyWindow(self):
        return True

    def keyDown_(self, event):
        owner = getattr(self, "owner", None)
        if owner is None or not owner.key(event):
            objc.super(_ClipboardPanel, self).keyDown_(event)

    def performKeyEquivalent_(self, event):
        owner = getattr(self, "owner", None)
        if owner is not None and (owner.number_key(event) or owner.plain_key(event)):      # (also while the search field has the keys)
            return True
        return objc.super(_ClipboardPanel, self).performKeyEquivalent_(event)

    def cancelOperation_(self, sender):
        self.owner.close()


class _ClipboardList(AppKit.NSView):
    def isFlipped(self):
        return True


class _ClipboardRow(AppKit.NSView):
    """One clip: click to select, ⌘/⇧-click for more, double-click to paste, drag it out."""

    def isFlipped(self):
        return True

    def acceptsFirstMouse_(self, event):
        return True

    def mouseDown_(self, event):
        flags = int(event.modifierFlags())
        self.act = ""
        if flags & AppKit.NSEventModifierFlagControl:
            self.rightMouseDown_(event)
            return
        if event.clickCount() == 2:                   # (the first click may have moved it to the top: this row is another clip now)
            first, at = self.owner.clicked
            self.owner.paste([first if first and time.monotonic() - at <= AppKit.NSEvent.doubleClickInterval() + 0.1 else self.clip_id])
            return
        self.owner.clicked, self.down_at = (self.clip_id, time.monotonic()), event.locationInWindow()
        where = self.convertPoint_fromView_(event.locationInWindow(), None)
        on_check = where.x > self.frame().size.width - 44
        plain = not on_check and not flags & (AppKit.NSEventModifierFlagCommand | AppKit.NSEventModifierFlagShift)
        if plain and clip_rules.click() != "pick":
            self.act = clip_rules.click()             # (when the button comes up: it may become a drag)
            return
        self.owner.click(self.clip_id, cmd=on_check or bool(flags & AppKit.NSEventModifierFlagCommand),
                         shift=bool(flags & AppKit.NSEventModifierFlagShift))

    def mouseDragged_(self, event):
        if getattr(self, "dragging", False):
            return
        start, now = getattr(self, "down_at", None), event.locationInWindow()
        if start is not None and abs(now.x - start.x) + abs(now.y - start.y) < 4:
            return                                    # (a hand that isn't quite still: a click all the same)
        self.dragging, self.act = True, ""
        item = self.owner.drag_item(self.clip_id)
        if item is None:
            return
        drag = AppKit.NSDraggingItem.alloc().initWithPasteboardWriter_(item)
        drag.setDraggingFrame_contents_(AppKit.NSMakeRect(8, 8, 44, 44), self.owner.drag_picture(self.clip_id))
        self.beginDraggingSessionWithItems_event_source_([drag], event, self)

    def mouseUp_(self, event):
        self.dragging = False
        act, self.act = getattr(self, "act", ""), ""
        if act == "paste":
            self.owner.paste([self.clip_id])
        elif act == "copy":
            self.owner.copy_one(self.clip_id)

    def rightMouseDown_(self, event):
        menu = self.owner.row_menu(self.clip_id)
        if menu is not None:
            AppKit.NSMenu.popUpContextMenu_withEvent_forView_(menu, event, self.owner.list)      # (this row may just have been drawn anew)

    def draggingSession_sourceOperationMaskForDraggingContext_(self, session, context):
        return AppKit.NSDragOperationCopy

    def draggingSession_endedAtPoint_operation_(self, session, point, operation):
        self.dragging = False


class MintClipRowButton(AppKit.NSButton):
    def acceptsFirstMouse_(self, event):
        return True


class MintClipPreviewPanel(AppKit.NSPanel):
    def canBecomeKeyWindow(self):
        return False


class _ClipboardTarget(AppKit.NSObject):
    def initWithOwner_(self, owner):
        self = objc.super(_ClipboardTarget, self).init()
        if self is None:
            return None
        self.owner = owner
        return self

    def tab_(self, sender):
        self.owner.set_filter(TABS[int(sender.tag())][0])

    def search_(self, sender):
        self.owner.search = str(sender.stringValue() or "").strip().lower()
        self.owner.rebuild()

    def filter_(self, sender):
        menu = self.owner.filter_menu()
        menu.popUpMenuPositioningItem_atLocation_inView_(None, AppKit.NSMakePoint(0, -4), sender)

    def do_(self, sender):
        """A row of a menu: what it does is with it."""
        sender.representedObject()()

    def scrolled_(self, note):
        self.owner.fill()

    def control_textView_doCommandBySelector_(self, control, view, selector):
        """Keys while someone types in the search field."""
        return self.owner.field_key(str(selector))

    def copy_(self, sender):
        self.owner.copy_selection()

    def copyRow_(self, sender):
        self.owner.copy_one(getattr(sender, "clip_id", ""))

    def paste_(self, sender):
        self.owner.paste(list(self.owner.selected))

    def pin_(self, sender):
        self.owner.pin_selection()

    def save_(self, sender):
        self.owner.save_selection()

    def delete_(self, sender):
        self.owner.delete_selection()

    def close_(self, sender):
        self.owner.close()

    def tick_(self, timer):
        try:
            self.owner.tick()
        except Exception:
            log.debug("clipboard tick", exc_info=True)


class ClipboardWindow:
    def __init__(self) -> None:
        self.panel = None
        self.filter = "all"
        self.search = ""
        self.selected: list[str] = []          # ids, in the order they were picked
        self.anchor = None
        self.clicked = ("", 0.0)                   # the clip of the last click, and when (a double-click means it, wherever it is now)
        self.version = -1
        self.shown_ids: list[str] = []
        self.previous_app = None
        self.hud = None
        self.preview = None                    # the preview panel beside the card
        self.preview_id = ""                   # the clip it shows
        self.hover_id, self.hover_since, self.left_at = "", 0.0, 0.0
        self.sticky = False                    # opened with Space: stays until Space or Esc
        self.copied_id, self.copied_at = "", 0.0
        self._rows: dict = {}                  # look -> its row view: a rebuild keeps the rows that look the same
        self.ticker = None                     # the 20 Hz tick, only while the card is up (_ticking)
        self.kind, self.app = "", ""           # the filter: one of KINDS, a bundle identifier
        self.h = HEIGHTS["normal"]             # the card's height (Settings: normal or tall, and what the screen has)
        self.placed = None                     # (frame, the point it grew out of), from show() to close()
        self.closing = False
        self.shown: list[dict] = []            # the clips behind shown_ids
        self._span = None                      # which rows are built now
        self._hidden_gen = 0                   # which hide a pending release() belongs to (a show() cancels it)

    # --- building -------------------------------------------------------------------------------

    def _build(self) -> None:
        self.h = self._height()
        panel = _ClipboardPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, W, self.h), AppKit.NSWindowStyleMaskBorderless, AppKit.NSBackingStoreBuffered, False)
        panel.owner = self
        panel.setOpaque_(False)
        panel.setBackgroundColor_(AppKit.NSColor.clearColor())
        panel.setHasShadow_(True)
        panel.setLevel_(AppKit.NSStatusWindowLevel)
        panel.setHidesOnDeactivate_(False)
        panel.setReleasedWhenClosed_(False)
        panel.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                     | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
        panel.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua))
        try:
            from mint.ui.effects import SHARING
            panel.setSharingType_(SHARING)
        except Exception:
            pass
        root = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, self.h))
        root.setWantsLayer_(True)
        root.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
        layer = root.layer()
        layer.setBackgroundColor_(_cg(SURFACE))
        layer.setCornerRadius_(22)
        layer.setBorderColor_(_cg((1, 1, 1), EDGE))
        layer.setBorderWidth_(1.0)
        layer.setMasksToBounds_(True)
        # The card is built at full size in its own view and scaled while it grows out of the orb.
        card = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, self.h))
        root.addSubview_(card)
        panel.setContentView_(root)
        self.panel, self.root, self.card = panel, root, card
        self.target = _ClipboardTarget.alloc().initWithOwner_(self)
        card.setWantsLayer_(True)
        mint = tuple(gfx.accent())

        # Header: the title and count on the left, Mint's little face in the top-right corner.
        title = _label("Clipboard", 15, AppKit.NSFontWeightBold)
        title.setFrame_(AppKit.NSMakeRect(20, self.h - 40, 100, 22))
        card.addSubview_(title)
        self.count = _label("", 11, AppKit.NSFontWeightMedium, DIM)
        self.count.setFrame_(AppKit.NSMakeRect(112, self.h - 37, 120, 16))
        card.addSubview_(self.count)
        self.face_host = Quartz.CALayer.layer()
        self.face_host.setFrame_(Quartz.CGRectMake(W - 46, self.h - 46, 40, 40))
        card.layer().addSublayer_(self.face_host)
        self.face = None
        if not clip_tools.LITE:                   # (Mint Lite has no orb: the corner stays empty, and the module unloaded)
            from mint.ui.orb import Orb
            self.face = Orb(self.face_host, (20, 20), FACE)
            self.face.apply_state("awake", True)
            for ring in (self.face.ring, self.face.spinner):
                ring.removeAllAnimations()
                ring.setOpacity_(0.0)
        else:
            self.face_host.setHidden_(True)
        close = AppKit.NSButton.alloc().initWithFrame_(AppKit.NSMakeRect(W - 46, self.h - 46, 40, 40))
        close.setTransparent_(True)
        close.setTarget_(self.target)
        close.setAction_("close:")
        close.setToolTip_("Close (Esc)")
        card.addSubview_(close)
        # A plain, big × beside the face: the face alone didn't read as a way to close, and a small faint × was
        # hard to see on black.
        self.x_button = gfx.close_button(self.target, "close:", "Close (Esc)", size=X_SIZE, rest=0.92, base=0.16)
        self._place_x()
        card.addSubview_(self.x_button)

        # Search, and what else to show less of.
        field = AppKit.NSSearchField.alloc().initWithFrame_(AppKit.NSMakeRect(16, self.h - 82, W - 32 - 36, 28))
        field.setPlaceholderString_("Search clips")
        field.setTarget_(self.target)
        field.setAction_("search:")
        field.setDelegate_(self.target)
        card.addSubview_(field)
        self.field = field
        self.filter_button = MintClipRowButton.buttonWithImage_target_action_(
            gfx.symbol("line.3.horizontal.decrease", 12), self.target, "filter:")
        self.filter_button.setBordered_(False)
        self.filter_button.setFrame_(AppKit.NSMakeRect(W - 16 - 28, self.h - 82, 28, 28))
        self.filter_button.setWantsLayer_(True)
        self.filter_button.layer().setCornerRadius_(14)
        self.filter_button.setToolTip_("Show only links, pictures or one app")
        card.addSubview_(self.filter_button)

        # Three tabs, centred, equal widths.
        tab_w, gap = 96, 6
        x = (W - (len(TABS) * tab_w + (len(TABS) - 1) * gap)) / 2
        self.tabs = []
        for tag, (_key, words) in enumerate(TABS):
            tab = AppKit.NSButton.buttonWithTitle_target_action_(words, self.target, "tab:")
            tab.setTag_(tag)
            tab.setBordered_(False)
            tab.setFrame_(AppKit.NSMakeRect(x, self.h - 120, tab_w, 26))
            tab.setWantsLayer_(True)
            tab.layer().setCornerRadius_(13)
            card.addSubview_(tab)
            self.tabs.append(tab)
            x += tab_w + gap

        # The list.
        top = self.h - 132
        scroll = AppKit.NSScrollView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 62, W, top - 62))
        scroll.setHasVerticalScroller_(True)
        scroll.setDrawsBackground_(False)
        scroll.setAutohidesScrollers_(True)
        scroll.setScrollerStyle_(AppKit.NSScrollerStyleOverlay)
        self.list = _ClipboardList.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, 10))
        scroll.setDocumentView_(self.list)
        card.addSubview_(scroll)
        self.scroll = scroll
        scroll.contentView().setPostsBoundsChangedNotifications_(True)
        AppKit.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self.target, "scrolled:", AppKit.NSViewBoundsDidChangeNotification, scroll.contentView())

        # The bar: a hint, or the actions centred and evenly spaced.
        divider = Quartz.CALayer.layer()
        divider.setFrame_(Quartz.CGRectMake(16, 61, W - 32, 0.5))
        divider.setBackgroundColor_(_cg((1, 1, 1), 0.08))
        card.layer().addSublayer_(divider)
        self.hint = _label("", 11, AppKit.NSFontWeightMedium, DIM)
        self.hint.setAlignment_(AppKit.NSTextAlignmentCenter)
        self.hint.setFrame_(AppKit.NSMakeRect(16, 23, W - 32, 16))
        card.addSubview_(self.hint)
        self.actions = []
        specs = (("Paste", "paste:", "arrow.down.doc.fill", True), ("Copy", "copy:", "doc.on.doc", False),
                 ("Pin", "pin:", "pin.fill", False), ("Save", "save:", "square.and.arrow.down", False),
                 ("Delete", "delete:", "trash", False))
        # Each button as wide as its title plus padding (title widths differ between macOS versions), the
        # padding shrinking if all five would not fit the card.
        titles = [_icon_title(symbol, words, AppKit.NSColor.blackColor() if primary else AppKit.NSColor.whiteColor())
                  for words, _action, symbol, primary in specs]
        text_w = [math.ceil(t.size().width) for t in titles]
        gap, pad = 6, 16
        while pad > 8 and sum(text_w) + pad * len(specs) + gap * (len(specs) - 1) > W - 16:
            pad -= 2
        widths = [max(48, w + pad) for w in text_w]
        x = (W - (sum(widths) + (len(specs) - 1) * gap)) / 2
        for (words, action, symbol, primary), title, button_w in zip(specs, titles, widths):
            button = AppKit.NSButton.buttonWithTitle_target_action_(words, self.target, action)
            button.setBordered_(False)
            button.setAttributedTitle_(title)
            button.setFrame_(AppKit.NSMakeRect(x, 15, button_w, 32))
            button.setWantsLayer_(True)
            button.layer().setCornerRadius_(16)
            button.layer().setBackgroundColor_(_cg(mint) if primary else _cg((1, 1, 1), 0.1))
            if primary:
                button.setKeyEquivalent_("\r")
            card.addSubview_(button)
            self.actions.append(button)
            x += button_w + gap

        self.ticker = None                       # 20 times a second while the card is up (_ticking), never while hidden
        self._paint_tabs()

    # --- showing: Mint turns into the clipboard -----------------------------------------------------

    def _ticking(self, on: bool) -> None:
        if on and self.ticker is None:
            self.ticker = AppKit.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                1 / 20, self.target, "tick:", None, True)
        elif not on and self.ticker is not None:
            self.ticker.invalidate()
            self.ticker = None

    def _notch(self):
        """(whether the notch design is on, its geometry (centre x, top y, height) or None). The full Mint asks its notch;
        Mint Lite has none loaded and reads the screen: the same place."""
        if not clip_tools.LITE:
            try:
                from mint.ui import notch
                if notch.enabled():
                    n = notch.notch
                    return True, ((n.cx, n.top, getattr(n, "nh", 32)) if getattr(n, "top", None) else None)
            except Exception:
                pass
            return False, None
        from mint.core import prefs
        if not prefs.get("notch_mode"):
            return False, None
        screens = [x for x in (AppKit.NSScreen.screens() or []) if x.safeAreaInsets().top > 0]
        if not screens:
            return True, None
        frame = screens[0].frame()
        return True, (frame.origin.x + frame.size.width / 2, frame.origin.y + frame.size.height,
                      screens[0].safeAreaInsets().top)

    def _hud(self):
        if clip_tools.LITE:
            return None
        if self.hud is None:
            try:
                from mint.ui.island import island
                self.hud = island.hud
            except Exception:
                self.hud = None
        return self.hud

    def _place_x(self) -> None:
        """The ×: right above the column of pick circles (the face's corner is taken only in orb mode)."""
        in_notch = self._notch()[0]
        self.face_host.setHidden_(in_notch or self.face is None)
        right = W - 32 if in_notch else W - 46 - 4 - X_SIZE / 2          # the circles' centre, or left of the face
        self.x_button.setFrameOrigin_(AppKit.NSMakePoint(right - X_SIZE / 2, self.h - 28 - X_SIZE / 2))

    @staticmethod
    def _height() -> int:
        """What was chosen, or as much as the screen has room for."""
        screen = AppKit.NSScreen.mainScreen()
        room = screen.visibleFrame().size.height - 40 if screen is not None else 10_000
        return int(max(HEIGHTS["normal"], min(HEIGHTS[clip_rules.size()], room)))

    def _elsewhere(self, place: str):
        """At the pointer (its title under it), or in the middle of the screen with the pointer."""
        mouse = AppKit.NSEvent.mouseLocation()
        screens = AppKit.NSScreen.screens() or []
        screen = next((x for x in screens if AppKit.NSMouseInRect(mouse, x.frame(), False)), AppKit.NSScreen.mainScreen()).visibleFrame()
        if place == "pointer":
            cx, cy = mouse.x, mouse.y
            x, y = cx - 40, cy + 28 - self.h
        else:
            cx, cy = screen.origin.x + screen.size.width / 2, screen.origin.y + screen.size.height / 2
            x, y = cx - W / 2, cy - self.h / 2
        x = min(max(x, screen.origin.x + 8), screen.origin.x + screen.size.width - W - 8)
        y = min(max(y, screen.origin.y + 8), screen.origin.y + screen.size.height - self.h - 8)
        return AppKit.NSMakeRect(x, y, W, self.h), (cx, cy)

    def _frame(self):
        """The card's frame, its corner on the orb (the little face sits where the orb was) - or where Settings says."""
        if clip_rules.place() != "mint":
            return self._elsewhere(clip_rules.place())
        screen = AppKit.NSScreen.mainScreen().visibleFrame()
        hud = self._hud()
        center = hud.orb_center() if hud is not None else None
        if center is None:
            center = (screen.origin.x + screen.size.width - 40, screen.origin.y + screen.size.height - 40)
        cx, cy = center
        right = cx > screen.origin.x + screen.size.width / 2
        upper = cy > screen.origin.y + screen.size.height / 2
        x = cx + 26 - W if right else cx - 26
        y = cy + 26 - self.h if upper else cy - 26
        notched = self._notch()[1]
        if notched is not None:
            # Dynamic Island mode: hang centred under the notch, not off a corner of it.
            cx_notch, top, height = notched
            x, y = cx_notch - W / 2, (top - height) - 10 - self.h
        x = min(max(x, screen.origin.x + 8), screen.origin.x + screen.size.width - W - 8)
        y = min(max(y, screen.origin.y + 8), screen.origin.y + screen.size.height - self.h - 8)
        return AppKit.NSMakeRect(x, y, W, self.h), (cx, cy)

    def _orb_alpha(self, alpha: float, seconds: float) -> None:
        hud = self._hud()
        if hud is None or getattr(hud, "_orb_window", None) is None:
            return
        if alpha > 0 and getattr(hud, "island_active", False):
            return                                               # the island keeps the orb hidden
        AppKit.NSAnimationContext.beginGrouping()
        AppKit.NSAnimationContext.currentContext().setDuration_(seconds)
        hud._orb_window.animator().setAlphaValue_(alpha)
        AppKit.NSAnimationContext.endGrouping()

    def _morph(self, opening: bool) -> None:
        """Grow out of (or shrink back into) the orb: the card scales from the orb's corner."""
        frame, (cx, cy) = self.placed or self._frame()
        layer = self.card.layer()
        # Scale about the corner nearest the orb (its own middle, in the middle of the screen).
        x, y = cx - (frame.origin.x + W / 2), cy - (frame.origin.y + self.h / 2)
        ax, ay = ((1.0 if d > 0 else 0.0) for d in (x, y)) if abs(x) > 1 or abs(y) > 1 else (0.5, 0.5)
        layer.setAnchorPoint_(Quartz.CGPointMake(ax, ay))
        layer.setPosition_(Quartz.CGPointMake(ax * W, ay * self.h))
        grow = Quartz.CASpringAnimation.animationWithKeyPath_("transform.scale")
        grow.setDamping_(20)
        grow.setStiffness_(260)
        grow.setMass_(1)
        grow.setFromValue_(0.12 if opening else 1.0)
        grow.setToValue_(1.0 if opening else 0.12)
        grow.setDuration_(0.45 if opening else 0.25)
        grow.setFillMode_(Quartz.kCAFillModeForwards)
        grow.setRemovedOnCompletion_(opening)
        layer.addAnimation_forKey_(grow, "morph")
        AppKit.NSAnimationContext.beginGrouping()
        AppKit.NSAnimationContext.currentContext().setDuration_(0.16 if opening else 0.2)
        self.panel.animator().setAlphaValue_(1.0 if opening else 0.0)
        AppKit.NSAnimationContext.endGrouping()

    def show(self) -> None:
        self._hidden_gen += 1
        self.closing = False
        if self.panel is not None and self._height() != self.h:
            self.release()                     # (another size was chosen, or it is another screen)
        if self.panel is None:
            self._build()
        front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if front is not None and front.processIdentifier() != os.getpid():
            self.previous_app = front
        clip_tools._load()
        self.version = -1
        self.selected, self.anchor = [], None  # every open starts with nothing picked (an old pick isn't pasted again)
        self.kind, self.app, self.search = "", "", ""
        if getattr(self, "field", None) is not None:
            self.field.setStringValue_("")
        self._place_x()
        self.placed = self._frame()
        frame, _center = self.placed
        self.panel.setFrame_display_(frame, False)
        self.panel.setAlphaValue_(0.0)
        self.tick(force=True)
        if clip_rules.place() == "mint":
            self._orb_alpha(0.0, 0.12)         # (it turns into the card)
        AppKit.NSApp().activateIgnoringOtherApps_(True)
        self.panel.makeKeyAndOrderFront_(None)
        self._ticking(True)
        self._morph(True)
        self.panel.makeFirstResponder_(self.panel.contentView())

    def close(self) -> None:
        if self.panel is None or not self.panel.isVisible() or self.closing:
            return
        self.sticky, self.closing = False, True
        self.hide_preview()
        self._morph(False)

        def done():
            if not self.closing or self.panel is None:
                return                                           # (opened again meanwhile)
            self.closing = False
            self.panel.orderOut_(None)
            self._ticking(False)
            self.card.layer().removeAnimationForKey_("morph")
            self._orb_alpha(1.0, 0.18)
            self._hidden_gen += 1
            gen = self._hidden_gen
            AppHelper.callLater(RELEASE_AFTER, lambda: self.release(gen))
        AppHelper.callLater(0.24, done)

    def release(self, gen: int | None = None) -> bool:
        """Hidden for RELEASE_AFTER seconds: give the card, its rows and the preview back (~30 MB in Mint Lite, which
        kept them for ever). show() builds them again. -> whether it released."""
        if self.panel is None or self.panel.isVisible() or (gen is not None and gen != self._hidden_gen):
            return False
        self._ticking(False)
        self.hide_preview()
        if getattr(self, "target", None) is not None:
            AppKit.NSNotificationCenter.defaultCenter().removeObserver_(self.target)
        for window in (self.preview, self.panel):
            try:
                if window is not None:
                    window.orderOut_(None)
                    window.close()
            except Exception:
                log.debug("clipboard window release", exc_info=True)
        for name in ("panel", "root", "card", "target", "count", "face_host", "face", "x_button", "field", "filter_button", "list",
                     "scroll", "hint", "preview"):
            setattr(self, name, None)
        self.tabs, self.actions, self._rows, self.shown, self._span = [], [], {}, [], None
        self.preview_id = ""
        self.version = -1
        return True

    def toggle(self) -> None:
        if self.panel is not None and self.panel.isVisible() and not self.closing:
            self.close()
        else:
            self.show()

    def tick(self, force: bool = False) -> None:
        if self.panel is None or (not force and not self.panel.isVisible()):
            return
        mouse = AppKit.NSEvent.mouseLocation()
        frame = self.panel.frame()
        fx, fy = frame.origin.x + W - 26, frame.origin.y + self.h - 26
        if self.face is not None:
            self.face.tick(time.monotonic(), 0.0, (mouse.x - fx, mouse.y - fy), False, False)
        gfx.track_close(self.x_button, AppKit.NSPointInRect(mouse, frame), mouse)
        clip_tools._load()                       # (a change another process made to the history file shows at once)
        if force or clip_tools.VERSION[0] != self.version or bool(clip_rules.paused()) != getattr(self, "paused", False):
            self.version = clip_tools.VERSION[0]
            self.rebuild()
        self._hover_preview(mouse)

    # --- what is listed ----------------------------------------------------------------------------

    def clips(self) -> list[dict]:
        clip_tools._load()
        clip_tools.drop_old_secrets()
        if self.filter == "pinned":
            rows = [dict(p, id="pin:" + p["name"].lower(), source="pinned")
                    for p in sorted(clip_tools._pins().values(), key=lambda p: -p.get("at", 0))]
        elif self.filter == "mint":
            rows = [h for h in clip_tools.HISTORY if h.get("source") in ("mint", "screenshot")]
        else:
            rows = list(clip_tools.HISTORY)
        if self.kind or self.app:
            rows = [h for h in rows if is_kind(h, self.kind) and self.app in ("", h.get("app"))]
        if self.search:
            rows = [h for h in rows if self.search in " ".join((h.get("label", ""), h.get("name", ""), h.get("app_name", ""),
                                                                *h.get("files", []))).lower() or clip_tools.holds(h, self.search)]
        return rows

    def apps(self) -> list:
        """(bundle identifier, name) of the apps there are clips from, the last copied from first."""
        found = {}
        for h in clip_tools.HISTORY:
            if h.get("app") and h.get("app_name"):
                found.setdefault(h["app"], h["app_name"])
        return list(found.items())

    def _find(self, clip_id: str) -> dict | None:
        if clip_id.startswith("pin:"):
            pin = clip_tools._pins().get(clip_id[4:])
            return dict(pin, id=clip_id, source="pinned") if pin else None
        return clip_tools.entry(clip_id)

    def set_filter(self, key: str) -> None:
        self.filter = key
        self.selected = []
        self._paint_tabs()
        self.rebuild()

    def _paint_tabs(self) -> None:
        mint = tuple(gfx.accent())
        pins = len(clip_tools._pins())
        for tab, (key, words) in zip(self.tabs, TABS):
            on = key == self.filter
            text = f"{words}  {pins}" if key == "pinned" and pins else words
            tab.layer().setBackgroundColor_(_cg(mint, 0.95) if on else _cg((1, 1, 1), 0.07))
            tab.setAttributedTitle_(AppKit.NSAttributedString.alloc().initWithString_attributes_(
                text, {AppKit.NSForegroundColorAttributeName: AppKit.NSColor.blackColor() if on
                       else _ns(INK, 0.8), AppKit.NSFontAttributeName: _font(12, AppKit.NSFontWeightSemibold)}))

    def _look(self, h: dict, width: float) -> tuple:
        """Everything a row shows (not where it sits): rows with the same look are kept across a rebuild. Building one
        costs ~3 KB of AppKit memory that is not given back (50 rebuilds of 100 rows: +17 MB, measured Dec 2026)."""
        title, detail = self._words(h)
        chosen = h["id"] in self.selected
        just = h["id"] == self.copied_id and time.monotonic() - self.copied_at < 1.4
        return (h["id"], round(width), title, detail, h.get("source", "you"), h.get("app", ""), _ago(h.get("at", 0)),
                self.selected.index(h["id"]) + 1 if chosen else 0, just, h.get("image") or "", tuple(gfx.accent()))

    def rebuild(self) -> None:
        if self.panel is None:
            return                                              # (put off, and the card was given back meanwhile: release())
        rows = self.clips()
        self.shown_ids = [h["id"] for h in rows]
        there = set(self.shown_ids)
        self.selected = [i for i in self.selected if i in there]
        self.shown = rows
        width = self.scroll.contentSize().width
        self.list.setFrame_(AppKit.NSMakeRect(0, 0, width, max(len(rows) * ROW + 8, self.scroll.contentSize().height)))
        self.fill(again=True)
        if not rows:
            words = {"pinned": f"No pins yet. Select clips and press Pin (up to {MAX_PINS}).",
                     "mint": "Nothing from Mint yet."}.get(self.filter, "Copy something (⌘C) or take a screenshot.")
            empty = _label("No clip matches that." if self.search or self.kind or self.app else words, 12, AppKit.NSFontWeightMedium, DIM)
            empty.setAlignment_(AppKit.NSTextAlignmentCenter)
            empty.setFrame_(AppKit.NSMakeRect(20, 80, width - 40, 18))
            self.list.addSubview_(empty)
        total, n = len(clip_tools.HISTORY), len(self.selected)
        some = f"{len(rows):,} of {total:,}" if self.search or self.kind or self.app else ""
        self.count.setStringValue_(f"{n:,} selected" if n else some or f"{total:,} clip{'s' * (total != 1)}")
        self.count.setTextColor_(_ns(tuple(gfx.accent())) if n else _ns(DIM))
        filtered = bool(self.kind or self.app)
        self.filter_button.layer().setBackgroundColor_(_cg(tuple(gfx.accent()), 0.95) if filtered else _cg((1, 1, 1), 0.07))
        self.filter_button.setContentTintColor_(AppKit.NSColor.blackColor() if filtered else _ns(INK, 0.8))
        self.paused = bool(clip_rules.paused())
        self._paint_tabs()
        self._paint_bar()

    def fill(self, again: bool = False) -> None:
        """Build the rows in sight (and NEAR of them); the others leave the list. `again`: something about them changed."""
        if self.panel is None:
            return
        rows, seen = self.shown, self.scroll.contentView().documentVisibleRect()
        top = min(max(0.0, seen.origin.y), max(0.0, len(rows) * ROW - seen.size.height))
        span = (max(0, int(top // ROW) - NEAR), min(len(rows), int((top + seen.size.height) // ROW) + 1 + NEAR))
        if span == self._span and not again:
            return
        self._span = span
        width = self.scroll.contentSize().width
        old, now = self._rows, {}
        for i in range(*span):
            look = self._look(rows[i], width)
            view = old.pop(look, None)
            if view is None:
                view = self._row(rows[i], i, width)
            else:
                view.setFrame_(AppKit.NSMakeRect(10, 2 + i * ROW, width - 20, ROW - 4))
            if view.superview() is None:
                self.list.addSubview_(view)
            now[look] = view
        keep = {id(v) for v in now.values()}
        for view in list(self.list.subviews()):
            if id(view) not in keep:
                view.removeFromSuperview()
        self._rows = {**dict(list(old.items())[-ROWS_KEPT:]), **now}

    def _row(self, h: dict, i: int, width: float):
        mint = tuple(gfx.accent())
        row = _ClipboardRow.alloc().initWithFrame_(AppKit.NSMakeRect(10, 2 + i * ROW, width - 20, ROW - 4))
        row.owner, row.clip_id = self, h["id"]
        row.setWantsLayer_(True)
        row.layer().setCornerRadius_(12)
        chosen = h["id"] in self.selected
        row.layer().setBackgroundColor_(_cg(mint, 0.18) if chosen else _cg((1, 1, 1), 0.06))
        if chosen:
            row.layer().setBorderColor_(_cg(mint, 0.7))
            row.layer().setBorderWidth_(1)
        mid = (ROW - 4) / 2
        thumb = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(8, mid - 16, 32, 32))
        thumb.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
        thumb.setWantsLayer_(True)
        thumb.layer().setCornerRadius_(8)
        thumb.layer().setMasksToBounds_(True)
        if h.get("image") and Path(h["image"]).exists():
            thumb.setImageScaling_(AppKit.NSImageScaleAxesIndependently)
            thumb.setImage_(gfx.picture(h["image"], 96) or AppKit.NSImage.alloc().initWithContentsOfFile_(h["image"]))
        elif h["kind"] == "files" and h.get("files"):
            thumb.setImage_(AppKit.NSWorkspace.sharedWorkspace().iconForFile_(h["files"][0]))
        elif h.get("app") and h.get("source", "you") == "you" and not link_of(h) and _source_icon(h["app"]) is not None:
            thumb.setImage_(_source_icon(h["app"]))
        else:
            thumb.setImageScaling_(AppKit.NSImageScaleNone)
            thumb.setImage_(gfx.symbol("key.fill" if h.get("secret") else "link" if link_of(h) else "text.alignleft", 13))
            thumb.setContentTintColor_(_ns(DIM))
            thumb.layer().setBackgroundColor_(_cg((1, 1, 1), 0.08))
        row.addSubview_(thumb)
        title, detail = self._words(h)
        text_w = width - 20 - 50 - 46 - 34
        name = _label(title, 13, AppKit.NSFontWeightSemibold)
        name.setFrame_(AppKit.NSMakeRect(50, mid - 17, text_w, 18))
        row.addSubview_(name)
        words, rgb = SOURCES.get(h.get("source", "you"), SOURCES["you"])
        if h.get("source", "you") == "you" and h.get("app_name"):
            words = h["app_name"]
        parts = [words] + ([detail] if detail else []) + [_ago(h.get("at", time.time()))]
        sub = _label(" · ".join(parts), 11, AppKit.NSFontWeightMedium, rgb or mint, 0.9)
        sub.setFrame_(AppKit.NSMakeRect(50, mid + 2, text_w, 15))
        row.addSubview_(sub)
        # On the right, a round checkbox: empty, or filled with its place in the paste order.
        check = gfx.number_badge(str(self.selected.index(h["id"]) + 1) if chosen else "", 20,
                                 _cg(mint) if chosen else None, _cg((0.03, 0.08, 0.06)), 11,
                                 ring=None if chosen else _cg((1, 1, 1), 0.28))
        check.setPosition_(Quartz.CGPointMake(width - 20 - 22, mid))           # (its centre: W - 32 on the card)
        check.setGeometryFlipped_(True)                        # the row is flipped: flip back for the text
        row.layer().addSublayer_(check)
        # Copy: on the clipboard and to the top of the list, for pasting later (nothing is pasted now).
        just = h["id"] == self.copied_id and time.monotonic() - self.copied_at < 1.4
        copy = MintClipRowButton.buttonWithImage_target_action_(gfx.symbol("checkmark" if just else "doc.on.doc", 11),
                                                         self.target, "copyRow:")
        copy.clip_id = h["id"]
        copy.setBordered_(False)
        copy.setFrame_(AppKit.NSMakeRect(width - 20 - 32 - 8 - 26, mid - 13, 26, 26))
        copy.setWantsLayer_(True)
        copy.layer().setCornerRadius_(13)
        copy.layer().setBackgroundColor_(_cg(mint, 0.9) if just else _cg((1, 1, 1), 0.09))
        copy.setContentTintColor_(AppKit.NSColor.blackColor() if just else _ns(INK, 0.85))
        copy.setToolTip_("Copy - it goes to the top, ready to paste with ⌘V")
        row.addSubview_(copy)
        row.setToolTip_("Rest here for a preview · ⧉ copies · ◯ picks several")
        return row

    @staticmethod
    def _words(h: dict) -> tuple[str, str]:
        if h.get("source") == "pinned":
            return h.get("name", "Pinned"), h.get("label", "")[:60]
        if h.get("secret"):
            return h.get("label", "Secret"), f"password or key · copy works · gone in {clip_rules.secret_minutes()} min, never saved"
        if h["kind"] == "text":
            text = " ".join(h.get("text", "").split())
            return text[:80] or "(blank)", f"{clip_tools.length(h):,} characters"
        if h["kind"] == "files":
            files = h.get("files", [])
            return (os.path.basename(files[0]) if files else "Files") + (f" +{len(files) - 1}" if len(files) > 1 else ""), \
                f"{len(files)} file{'s' * (len(files) != 1)}"
        label = h.get("label", "Picture")
        return (label.split(" · ")[0].capitalize() if h.get("source") == "screenshot" else "Picture"), \
            " · ".join(label.split(" · ")[1:2])

    # --- choosing ----------------------------------------------------------------------------------

    def click(self, clip_id: str, cmd: bool, shift: bool) -> None:
        if cmd:
            if clip_id in self.selected:
                self.selected.remove(clip_id)
            else:
                self.selected.append(clip_id)
        elif shift and self.anchor in self.shown_ids:
            a, b = sorted((self.shown_ids.index(self.anchor), self.shown_ids.index(clip_id)))
            chosen = set(self.selected)
            self.selected += [i for i in self.shown_ids[a:b + 1] if i not in chosen]
        else:
            self.selected = [] if self.selected == [clip_id] else [clip_id]
        self.anchor = clip_id
        self.rebuild()

    def key(self, event) -> bool:
        chars = str(event.charactersIgnoringModifiers() or "")
        flags = int(event.modifierFlags())
        if chars == "a" and flags & AppKit.NSEventModifierFlagCommand:
            self.selected = list(self.shown_ids)
            self.rebuild()
            return True
        if chars == "c" and flags & AppKit.NSEventModifierFlagCommand:
            self.copy_selection()
            return True
        if chars == "s" and flags & AppKit.NSEventModifierFlagCommand:
            self.save_selection()
            return True
        if int(event.keyCode()) in (125, 126):                           # down, up
            self.move(1 if int(event.keyCode()) == 125 else -1, bool(flags & AppKit.NSEventModifierFlagShift))
            return True
        if int(event.keyCode()) in (36, 76):                             # return
            return self.paste_picked(plain=bool(flags & AppKit.NSEventModifierFlagShift))
        if int(event.keyCode()) in (51, 117) and self.selected:          # delete
            self.delete_selection()
            return True
        if int(event.keyCode()) == 49 and not self.field.currentEditor():  # space: the preview, Quick Look style
            if self.preview_id and self.preview is not None and self.preview.isVisible():
                self.sticky = False
                self.hide_preview()
            else:
                clip_id = self.selected[0] if self.selected else self.hover_id
                if clip_id:
                    self.sticky = True
                    self.show_preview(clip_id)
            return True
        if int(event.keyCode()) == 53:                                   # esc
            if self.preview is not None and self.preview.isVisible():
                self.sticky = False
                self.hide_preview()
                return True
            self.close()
            return True
        if chars.isprintable() and chars and not "\uf700" <= chars[0] <= "\uf8ff" and not flags & (
                AppKit.NSEventModifierFlagCommand | AppKit.NSEventModifierFlagControl):
            self.panel.makeFirstResponder_(self.field)                   # just type: it goes to the search field
            editor = self.field.currentEditor()
            if editor is not None:
                editor.keyDown_(event)                                   # (through the input method: Japanese, Chinese ...)
                return True
        return False

    def number_key(self, event) -> bool:
        """⌘1 to ⌘9: that one is pasted at once."""
        chars, flags = str(event.charactersIgnoringModifiers() or ""), int(event.modifierFlags())
        others = AppKit.NSEventModifierFlagControl | AppKit.NSEventModifierFlagOption | AppKit.NSEventModifierFlagShift
        if not flags & AppKit.NSEventModifierFlagCommand or flags & others:
            return False
        n = int(chars) if chars in tuple("123456789") else NUMBER_KEYS.get(int(event.keyCode()), 0)     # (a French keyboard: ⇧ for digits)
        if not n:
            return False
        if n <= len(self.shown_ids):
            self.paste([self.shown_ids[n - 1]])
        return True

    def plain_key(self, event) -> bool:
        """⇧Return, before the Paste button takes it for a Return: without formatting."""
        flags = int(event.modifierFlags())
        others = AppKit.NSEventModifierFlagControl | AppKit.NSEventModifierFlagOption | AppKit.NSEventModifierFlagCommand
        if int(event.keyCode()) not in (36, 76) or not flags & AppKit.NSEventModifierFlagShift or flags & others:
            return False
        editor = self.field.currentEditor()
        if editor is not None:
            if editor.hasMarkedText():
                return False                                             # (Japanese, Chinese ...: the word isn't finished)
            self.target.search_(self.field)                              # (what was typed last may not have been looked for yet)
        self.paste_picked(plain=True)
        return True

    def field_key(self, selector: str) -> bool:
        """↑ ↓ Return and Esc do the same while someone types in the search field."""
        if selector in ("moveDown:", "moveUp:"):
            self.move(1 if selector == "moveDown:" else -1, False)
            return True
        if selector == "insertNewline:":
            self.target.search_(self.field)                              # (what was typed last may not have been looked for yet)
            event = AppKit.NSApplication.sharedApplication().currentEvent()
            shift = event is not None and event.type() == AppKit.NSEventTypeKeyDown and event.modifierFlags() & AppKit.NSEventModifierFlagShift
            return self.paste_picked(plain=bool(shift))
        if selector == "cancelOperation:" and not str(self.field.stringValue() or ""):
            self.close()
            return True
        return False

    def paste_picked(self, plain: bool = False) -> bool:
        """Return: what is picked, or the first one that was found."""
        ids = list(self.selected) or (self.shown_ids[:1] if self.search else [])
        if ids:
            self.paste(ids, plain=plain)
        return bool(ids)

    def move(self, step: int, more: bool) -> None:
        """↓ and ↑: the next one is picked (with ⇧: too)."""
        if not self.shown_ids:
            return
        at = self.shown_ids.index(self.anchor) if self.anchor in self.shown_ids else -1 if step > 0 else len(self.shown_ids)
        i = min(max(at + step, 0), len(self.shown_ids) - 1)
        clip_id = self.anchor = self.shown_ids[i]
        if not more:
            self.selected = [clip_id]
        elif clip_id not in self.selected:
            self.selected.append(clip_id)
        self.list.scrollRectToVisible_(AppKit.NSMakeRect(0, i * ROW, 10, ROW + 4))
        self.rebuild()
        if self.preview is not None and self.preview.isVisible() and self.sticky:
            self.show_preview(clip_id)

    # --- the two menus ------------------------------------------------------------------------------

    def _menu(self):
        menu = AppKit.NSMenu.alloc().init()
        menu.setAutoenablesItems_(False)
        return menu

    def _item(self, menu, words: str, call=None, on: bool = False, submenu=None):
        item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(words, "do:" if call else None, "")
        if call:
            item.setTarget_(self.target)
            item.setRepresentedObject_(call)
        item.setEnabled_(bool(call or submenu))
        item.setState_(1 if on else 0)
        if submenu is not None:
            item.setSubmenu_(submenu)
        menu.addItem_(item)
        return item

    def show_only(self, kind: str | None = None, app: str | None = None) -> None:
        self.kind = self.kind if kind is None else kind
        self.app = self.app if app is None else app
        self.selected = []
        self.rebuild()
        self.list.scrollPoint_(AppKit.NSMakePoint(0, 0))

    def filter_menu(self):
        menu = self._menu()
        for kind, words in KINDS:
            self._item(menu, words, lambda kind=kind: self.show_only(kind=kind), on=self.kind == kind)
        apps = self.apps()[:APPS_SHOWN]
        if self.app and self.app not in dict(apps):
            apps.append((self.app, dict(self.apps()).get(self.app, self.app)))
        if apps:
            menu.addItem_(AppKit.NSMenuItem.separatorItem())
            self._item(menu, "From any app", lambda: self.show_only(app=""), on=not self.app)
            for bundle, name in apps:
                self._item(menu, f"From {name}", lambda bundle=bundle: self.show_only(app=bundle), on=self.app == bundle)
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        if clip_rules.paused():
            self._item(menu, "Keep copies again", lambda: self.pause(0))
        else:
            pauses = self._menu()
            for minutes, words in clip_rules.PAUSES:
                self._item(pauses, words, lambda minutes=minutes: self.pause(minutes))
            self._item(menu, "Don’t keep copies for", submenu=pauses)
        self._item(menu, "Clipboard settings", self.settings)
        return menu

    def pause(self, minutes: float) -> None:
        clip_rules.pause(minutes)
        clip_tools.switched()
        self.rebuild()

    def settings(self) -> None:
        from mint.tools import file_ops
        self.close()
        file_ops.open_settings("clipboard")

    def row_menu(self, clip_id: str):
        """A right click: about that clip - or about all that are picked, when it is one of them."""
        h = self._find(clip_id)
        if h is None:
            return None
        ids = list(self.selected) if clip_id in self.selected else [clip_id]
        if ids != self.selected:
            self.selected, self.anchor = ids, clip_id
            self.rebuild()
        one, menu = len(ids) == 1, self._menu()
        self._item(menu, "Paste" if one else f"Paste {len(ids)} clips", lambda: self.paste(ids))
        if one and h["kind"] == "text" and not h.get("secret"):
            if h.get("rich") and clip_rules.formatted():
                self._item(menu, "Paste without formatting", lambda: self.paste(ids, plain=True))
            changes = self._menu()
            for words, change in CHANGES:
                self._item(changes, words, lambda change=change: self.paste(ids, change=change))
            self._item(menu, "Paste as", submenu=changes)
        self._item(menu, "Copy", self.copy_selection)
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        path = next((p for p in [h.get("file"), *(h.get("files") or [])] if p and os.path.exists(p)), "") if one else ""
        if one and link_of(h):
            self._item(menu, "Open link", lambda: self.open_link(link_of(h)))
        if path:
            self._item(menu, "Show in Finder", lambda: AppKit.NSWorkspace.sharedWorkspace().activateFileViewerSelectingURLs_(
                [AppKit.NSURL.fileURLWithPath_(path)]))
        if not h.get("secret"):
            self._item(menu, "Save to Downloads", self.save_selection)
            if h.get("source") != "pinned":
                self._item(menu, "Pin", self.pin_selection)
        bundle, name = h.get("app"), h.get("app_name")
        if one and bundle and name and h.get("source", "you") == "you" and bundle not in clip_rules.skipped_apps():
            self._item(menu, f"Never keep copies from {name}", lambda: self.skip_app(bundle, name))
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        self._item(menu, "Unpin" if h.get("source") == "pinned" else "Delete", self.delete_selection)
        return menu

    def open_link(self, link: str) -> None:
        url = AppKit.NSURL.URLWithString_(link)
        if url is not None and AppKit.NSWorkspace.sharedWorkspace().openURL_(url):
            self.close()
        else:
            self._flash("That link can't be opened")

    def skip_app(self, bundle: str, name: str) -> None:
        prefs.update("clipboard_skip_apps", lambda now: [*(now if isinstance(now, list) else []), bundle])
        self._flash(f"Copies from {name} aren't kept from now on")

    def _paint_bar(self) -> None:
        if self.panel is None:
            return                                              # (as in rebuild())
        n = len(self.selected)
        if time.monotonic() < getattr(self, "flash_until", 0.0):
            return                                              # a "Copied" note is showing: leave it
        left = clip_rules.paused()
        self.hint.setStringValue_(f"Paused: copies aren't kept until {time.strftime('%H:%M', time.localtime(time.time() + left))}" if left
                                  else HINTS[clip_rules.click()])
        self.hint.setHidden_(bool(n))
        for button in self.actions:
            button.setHidden_(not n)

    # --- doing ------------------------------------------------------------------------------------

    def copy_selection(self) -> None:
        clips = [c for c in (self._find(i) for i in self.selected) if c]
        if not clips:
            return
        clip_tools._restoring[0] = True
        try:
            if len(clips) == 1:
                clip_tools._put_back(clips[0])
            elif all(c["kind"] == "text" for c in clips):
                clip_tools._put_text("\n\n".join(clip_tools.full_text(c) for c in clips))
            else:
                # Several pictures or files: as files, so one paste attaches them all.
                paths = []
                for c in clips:
                    paths += c.get("files") or ([c["image"]] if c.get("image") else [])
                clip_tools._put_files(paths)
        finally:
            clip_tools._restoring[0] = False
        self.selected, self.anchor = [], None  # copied: the pick is done with (it would ride along on the next paste)
        self._flash(f"Copied {len(clips)} clip{'s' * (len(clips) != 1)} - paste with ⌘V")
        self.rebuild()

    def paste(self, ids: list[str], plain: bool = False, change=None) -> None:
        clips = [c for c in (self._find(i) for i in ids) if c]
        if not clips or self.closing:              # (the second click of a double-click, when one click pastes)
            return
        self.selected, self.anchor = [], None  # pasted: the next open starts fresh
        self.close()
        app = self.previous_app

        def run():
            from mint.tools.fastinput import press_key
            _password_field = clip_tools._guards()._password_field
            time.sleep(0.25)
            if app is not None and not app.isTerminated():
                app.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
                time.sleep(0.3)
            if _password_field():
                return
            for c in clips:
                if clip_tools._put_back(c, plain=plain, change=change):
                    continue
                press_key("v", ["command"])
                time.sleep(0.45 if c["kind"] == "image" else 0.2)
        threading.Thread(target=run, daemon=True, name="clipboard-paste").start()

    def pin_selection(self) -> None:
        pins = clip_tools._pins()
        added, full, secret = 0, False, False
        for c in (self._find(i) for i in self.selected):
            if not c or c.get("source") == "pinned":
                continue
            if c.get("secret"):
                secret = True                                  # pins are saved on disk, a key or token never is
                continue
            name = self._words(c)[0][:40]
            if name.lower() not in pins and len(pins) >= MAX_PINS:
                full = True
                break
            pins[name.lower()] = dict(c, name=name, at=time.time())
            added += 1
        clip_tools._save_pins(pins)
        clip_tools.VERSION[0] += 1
        if full:
            self._flash(f"Pins are full ({MAX_PINS}) - unpin one first")
        elif added:
            self._flash(f"Pinned {added} · {len(pins)} of {MAX_PINS}")
        elif secret:
            self._flash("Passwords and keys can't be pinned: pins are saved")

    def save_selection(self) -> None:
        """Save: the selected clips become files in Downloads (text .txt, pictures .png, files copied)."""
        clips = [c for c in (self._find(i) for i in self.selected) if c]
        if not clips:
            return
        self._flash("Saving…")

        def run():
            try:
                saved, problems = clip_tools.save_clips(clips)
            except Exception as error:                      # the note always replaces "Saving…"
                log.info("clipboard save: %s", error)
                saved, problems = [], ["something went wrong"]
            if len(saved) == 1:
                note = f"Saved to Downloads · {saved[0].name}"
            elif saved:
                note = f"Saved {len(saved)} files to Downloads"
            else:
                note = "Not saved - " + (problems[0] if problems else "nothing to save")
            if saved and problems:
                note += f" · {problems[0]}"
            AppHelper.callAfter(self._flash, note[:70])
        threading.Thread(target=run, daemon=True, name="clipboard-save").start()

    def delete_selection(self) -> None:
        ids = list(self.selected)
        pins = clip_tools._pins()
        for i in ids:
            if i.startswith("pin:"):
                pins.pop(i[4:], None)
        clip_tools._save_pins(pins)
        clip_tools.delete([i for i in ids if not i.startswith("pin:")])
        self.selected = []
        self.rebuild()

    def _flash(self, text: str) -> None:
        if self.panel is None:
            return                                              # (a long Save ended after the card was given back)
        self.flash_until = time.monotonic() + 1.8
        self.hint.setStringValue_(text)
        self.hint.setHidden_(False)
        for button in self.actions:
            button.setHidden_(True)
        AppHelper.callLater(1.85, self._paint_bar)

    def copy_one(self, clip_id: str) -> None:
        """The row's Copy: on the clipboard, and the clip moves to the top of the list. Nothing is pasted."""
        c = self._find(clip_id)
        if not c:
            return
        why = clip_tools._put_back(c)
        if why:
            self._flash(why.replace("FAILED: ", "").capitalize())
            return
        if not clip_id.startswith("pin:"):
            clip_tools.to_top(clip_id)
        self.version = clip_tools.VERSION[0]                   # (already shown: no second rebuild)
        self.copied_id, self.copied_at = clip_id, time.monotonic()
        self.selected = []
        self.rebuild()
        self.list.scrollPoint_(AppKit.NSMakePoint(0, 0))
        AppHelper.callLater(1.5, self.rebuild)                 # the ✓ goes back to the copy icon
        self._flash("Copied - it's at the top · paste anywhere with ⌘V")

    # --- the preview beside the card ------------------------------------------------------------------

    def _hover_row(self, mouse) -> str:
        """The clip under the pointer ('' when it isn't over the list)."""
        if self.panel is None or not AppKit.NSPointInRect(mouse, self.panel.frame()):
            return ""
        visible = self.scroll.contentView().documentVisibleRect()
        point = self.list.convertPoint_fromView_(self.panel.convertPointFromScreen_(mouse), None)
        if not AppKit.NSPointInRect(point, visible):
            return ""
        i = int((point.y - 2) // ROW)
        return self.shown_ids[i] if 0 <= i < len(self.shown_ids) else ""

    def _hover_preview(self, mouse) -> None:
        now = time.monotonic()
        hover = self._hover_row(mouse)
        on_preview = self.preview is not None and self.preview.isVisible() and \
            AppKit.NSPointInRect(mouse, self.preview.frame())
        if hover != self.hover_id:
            self.hover_id, self.hover_since = hover, now
        if hover:
            self.left_at = 0.0
            if (hover != self.preview_id or not self.preview.isVisible()) and now - self.hover_since > PREVIEW_AFTER:
                self.sticky = False
                self.show_preview(hover)
        elif not on_preview and not self.sticky and self.preview is not None and self.preview.isVisible():
            self.left_at = self.left_at or now
            if now - self.left_at > 0.2:
                self.hide_preview()

    def _preview_panel(self):
        if self.preview is None:
            panel = MintClipPreviewPanel.alloc().initWithContentRect_styleMask_backing_defer_(
                AppKit.NSMakeRect(0, 0, PREVIEW_W, 200), AppKit.NSWindowStyleMaskBorderless
                | AppKit.NSWindowStyleMaskNonactivatingPanel, AppKit.NSBackingStoreBuffered, False)
            panel.setOpaque_(False)
            panel.setBackgroundColor_(AppKit.NSColor.clearColor())
            panel.setHasShadow_(True)
            panel.setLevel_(AppKit.NSStatusWindowLevel)
            panel.setHidesOnDeactivate_(False)
            panel.setReleasedWhenClosed_(False)
            panel.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                         | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
            panel.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua))
            try:
                from mint.ui.effects import SHARING
                panel.setSharingType_(SHARING)
            except Exception:
                pass
            self.preview = panel
        return self.preview

    def show_preview(self, clip_id: str) -> None:
        c = self._find(clip_id)
        if c is None or self.panel is None:
            return
        panel = self._preview_panel()
        inner_w = PREVIEW_W - 24
        root = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, PREVIEW_W, 100))
        root.setWantsLayer_(True)
        layer = root.layer()
        layer.setBackgroundColor_(_cg(SURFACE))
        layer.setCornerRadius_(18)
        layer.setBorderColor_(_cg((1, 1, 1), EDGE))
        layer.setBorderWidth_(1.0)
        layer.setMasksToBounds_(True)
        title, detail = self._words(c)
        caption = _label(title, 12, AppKit.NSFontWeightSemibold)
        sub = _label(detail or "", 11, AppKit.NSFontWeightMedium, DIM)
        picture = None
        if c.get("image") and Path(c["image"]).exists():
            picture = c["image"]
        elif c["kind"] == "files" and c.get("files") and Path(c["files"][0]).suffix.lower() in IMAGE_EXTS \
                and Path(c["files"][0]).exists():
            picture = c["files"][0]
        if picture:
            image = gfx.picture(picture, 2 * PREVIEW_W) or AppKit.NSImage.alloc().initWithContentsOfFile_(picture)   # (small: the card is 340 pt)
            size = image.size() if image is not None else AppKit.NSMakeSize(1, 1)
            scale = min(inner_w / max(size.width, 1), (PREVIEW_MAX_H - 64) / max(size.height, 1), 1.0 if
                        size.width > 120 else 3.0)
            w, h = max(40, size.width * scale), max(30, size.height * scale)
            body_h = h
            view = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect((PREVIEW_W - w) / 2, 46, w, h))
            view.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
            view.setImage_(image)
            view.setWantsLayer_(True)
            view.layer().setCornerRadius_(10)
            view.layer().setMasksToBounds_(True)
            view.layer().setBorderColor_(_cg((1, 1, 1), 0.14))
            view.layer().setBorderWidth_(0.5)
            if size.width and size.height:
                sub.setStringValue_(f"{int(size.width)} × {int(size.height)}" + (f" · {detail}" if detail else ""))
        else:
            if c["kind"] == "files":
                text = "\n".join(c.get("files", [])[:40])
            elif c.get("source") == "pinned" and c["kind"] != "text" or c.get("secret"):
                text = c.get("label", "")         # a key or token is never shown in full
            else:
                text = clip_tools.full_text(c) or c.get("label", "")
            text = text[:20000]
            scroll = AppKit.NSScrollView.alloc().initWithFrame_(AppKit.NSMakeRect(12, 46, inner_w, 100))
            scroll.setDrawsBackground_(False)
            scroll.setHasVerticalScroller_(True)
            scroll.setAutohidesScrollers_(True)
            scroll.setScrollerStyle_(AppKit.NSScrollerStyleOverlay)
            words = AppKit.NSTextView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, inner_w, 100))
            words.setEditable_(False)
            words.setSelectable_(True)
            words.setDrawsBackground_(False)
            words.setTextContainerInset_(AppKit.NSMakeSize(0, 2))
            words.textContainer().setWidthTracksTextView_(True)
            words.setString_(text)
            words.setFont_(_font(12.5))
            words.setTextColor_(_ns(INK, 0.92))
            words.layoutManager().ensureLayoutForTextContainer_(words.textContainer())
            used = words.layoutManager().usedRectForTextContainer_(words.textContainer()).size.height + 8
            body_h = max(24, min(PREVIEW_MAX_H - 64, used))
            scroll.setFrame_(AppKit.NSMakeRect(12, 46, inner_w, body_h))
            words.setFrame_(AppKit.NSMakeRect(0, 0, inner_w, max(used, body_h)))
            scroll.setDocumentView_(words)
            view = scroll
        total = body_h + 46 + 14
        root.setFrame_(AppKit.NSMakeRect(0, 0, PREVIEW_W, total))
        view.setFrameOrigin_(AppKit.NSMakePoint(view.frame().origin.x, total - 12 - body_h))
        root.addSubview_(view)
        caption.setFrame_(AppKit.NSMakeRect(14, 22, PREVIEW_W - 28, 16))
        sub.setFrame_(AppKit.NSMakeRect(14, 8, PREVIEW_W - 28, 14))
        root.addSubview_(caption)
        root.addSubview_(sub)
        panel.setContentView_(root)
        # Beside the card, on the side with room, level with the clip.
        card = self.panel.frame()
        screen = (self.panel.screen() or AppKit.NSScreen.mainScreen()).visibleFrame()
        left = card.origin.x + W / 2 > screen.origin.x + screen.size.width / 2
        x = card.origin.x - PREVIEW_W - 10 if left else card.origin.x + W + 10
        y_mid = card.origin.y + card.size.height / 2
        if clip_id in self.shown_ids:
            i = self.shown_ids.index(clip_id)
            point = self.list.convertPoint_toView_(AppKit.NSMakePoint(0, 2 + i * ROW + ROW / 2), None)
            y_mid = self.panel.convertPointToScreen_(point).y
        y = min(max(y_mid - total / 2, screen.origin.y + 8), screen.origin.y + screen.size.height - total - 8)
        panel.setFrame_display_(AppKit.NSMakeRect(x, y, PREVIEW_W, total), True)
        if not panel.isVisible():
            panel.setAlphaValue_(0.0)
            panel.orderFront_(None)
            AppKit.NSAnimationContext.beginGrouping()
            AppKit.NSAnimationContext.currentContext().setDuration_(0.14)
            panel.animator().setAlphaValue_(1.0)
            AppKit.NSAnimationContext.endGrouping()
        self.preview_id = clip_id

    def hide_preview(self) -> None:
        self.preview_id = ""
        self.left_at = 0.0
        panel = self.preview
        if panel is None or not panel.isVisible():
            return
        AppKit.NSAnimationContext.beginGrouping()
        AppKit.NSAnimationContext.currentContext().setDuration_(0.1)
        panel.animator().setAlphaValue_(0.0)
        AppKit.NSAnimationContext.endGrouping()
        AppHelper.callLater(0.11, lambda: self.preview_id or panel.orderOut_(None))

    # --- dragging a clip out ------------------------------------------------------------------------

    def drag_item(self, clip_id: str):
        c = self._find(clip_id)
        if c is None:
            return None
        if c["kind"] == "text":
            return AppKit.NSString.stringWithString_(clip_tools.full_text(c))
        path = (c.get("files") or [c.get("image")])[0]
        return AppKit.NSURL.fileURLWithPath_(path) if path else None

    def drag_picture(self, clip_id: str):
        c = self._find(clip_id) or {}
        if c.get("image") and Path(c["image"]).exists():
            return gfx.picture(c["image"], 256) or AppKit.NSImage.alloc().initWithContentsOfFile_(c["image"])
        if c.get("files"):
            return AppKit.NSWorkspace.sharedWorkspace().iconForFile_(c["files"][0])
        return gfx.symbol("text.alignleft", 24)


window = ClipboardWindow()


def show() -> None:
    """From any thread."""
    AppHelper.callAfter(window.show)


def toggle() -> None:
    AppHelper.callAfter(window.toggle)


def open_anywhere() -> bool:
    """Open the clipboard window wherever it lives: in Mint Lite when it owns the clipboard (a request over lite.sock),
    else here. -> True when a window was asked to open."""
    from mint.app import lite_client
    from mint.core import parts
    if not parts.on("clipboard"):
        from mint.tools import file_ops
        file_ops.open_settings("clipboard")          # (its page has the switch)
        return False
    if not clip_tools.LITE and lite_client.owns("clipboard"):
        if lite_client.request("open_clipboard", timeout=1.5).get("ok"):
            return True
    show()
    return True
