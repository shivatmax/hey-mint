# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The Copilot cards: small dark panels, top right under the menu bar, in the look of the meeting pill.

    Alex, Sam asked:
    What is the status of the login fix?
    Suggested answer
    It is in review and should ship today.                 · from Linear
    [Copy]  [Dismiss]

Text only: nothing here makes a sound. The panels never take focus, never show in screen sharing or screenshots
(NSWindowSharingNone), and stack downwards, newest on top. `layout()` is pure so it can be checked without a window.
Every method that draws hops to the main thread.
"""

from __future__ import annotations

import logging

import AppKit
import objc
from PyObjCTools import AppHelper

from mint.tools import copilot
from mint.ui import spaces

log = logging.getLogger("mint.ui.copilot_card")

W = 340.0
PAD = 14.0
GAP = 8.0
SURFACE = (0.075, 0.078, 0.09)
INK = (1.0, 1.0, 1.0)
DIM = (0.62, 0.63, 0.68)
MINT = (0.36, 0.91, 0.69)
SHOW_FOR = 180.0                 # a card nobody touched goes after this many seconds


def layout(card: dict) -> list[tuple]:
    """What a card shows, top to bottom: [("heading", text), ("question", text), ("label", text), ("answer", text),
    ("note", text), ("buttons", [(label, action)])]. Pure.

    A question card: who asked, the question, a short suggested answer (or "not sure"), where the facts came from, and
    what was said earlier when that is useful. A tips card (the call's first card): a few short lines and Dismiss."""
    if card.get("kind") == "tips":
        title = str(card.get("title") or "").strip()
        tips: list[tuple] = [("heading", "Tips for this call" + (f": {title}" if title else ""))]
        tips += [("answer", f"• {t}") for t in card.get("tips") or []]
        tips.append(("buttons", [("Dismiss", "dismiss")]))
        return tips
    parts = copilot.card_parts(card.get("user", ""), card.get("asker", ""), card.get("question", ""),
                               card.get("answer", ""))
    rows: list[tuple] = [("heading", parts["heading"]), ("question", parts["question"])]
    reminder = copilot._clean_line(card.get("reminder"), 160)
    if card.get("answers") is False:                      # the profile asked for no suggested answers
        if reminder:
            rows.append(("note", f"Earlier: {reminder}"))
        rows.append(("buttons", [("Copy", "copy"), ("Dismiss", "dismiss")]))
        return rows
    rows.append(("label", "Suggested answer"))
    if parts["answer"]:
        rows.append(("answer", parts["answer"]))
    elif card.get("status") == "looking":
        rows.append(("answer", "Looking it up…"))
    else:
        rows.append(("answer", "Not sure about this one. You could say you'll check and get back to them."))
    if card.get("status") == "looking" and parts["answer"]:
        rows.append(("note", "Checking for facts…"))
    elif card.get("status") == "unavailable":
        rows.append(("note", "Couldn't look it up"))
    elif card.get("source"):
        rows.append(("note", f"From {card['source']}"))
    if reminder:
        rows.append(("note", f"Earlier: {reminder}"))
    rows.append(("buttons", [("Copy", "copy"), ("Dismiss", "dismiss")]))
    return rows


def _ns(rgb, alpha=1.0):
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(rgb[0], rgb[1], rgb[2], alpha)


class CopilotPanel(AppKit.NSPanel):
    def canBecomeKeyWindow(self):
        return False

    def canBecomeMainWindow(self):
        return False


class CopilotButton(AppKit.NSButton):
    def acceptsFirstMouse_(self, event):
        return True


class CopilotTarget(AppKit.NSObject):
    def initWithStack_(self, stack):
        self = objc.super(CopilotTarget, self).init()
        if self is None:
            return None
        self.stack = stack
        return self

    def act_(self, sender):
        self.stack.press(int(sender.tag()))


def _label(text: str, size: float, weight, rgb, width: float, lines: int = 0):
    label = AppKit.NSTextField.wrappingLabelWithString_(text)
    label.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, weight))
    label.setTextColor_(_ns(rgb))
    label.setSelectable_(True)
    label.setPreferredMaxLayoutWidth_(width)
    label.setFrameSize_(AppKit.NSMakeSize(width, 10))
    height = float(label.sizeThatFits_(AppKit.NSMakeSize(width, 10000)).height)
    label.setFrameSize_(AppKit.NSMakeSize(width, height))
    return label, height


class CardStack:
    """All Copilot cards. show / update / remove may be called from any thread."""

    def __init__(self) -> None:
        self.cards: dict[int, dict] = {}
        self.panels: dict[int, AppKit.NSPanel] = {}
        self.actions: dict[int, tuple[int, str]] = {}
        self.target = None
        self.on_dismiss = None
        self.closed: set[int] = set()            # gone for good: a late update must not bring a card back
        self._tag = 0
        self.watcher = spaces.SpaceWatcher(self.reshow)      # registered only while a card is on screen

    # -- any thread
    def show(self, card: dict) -> None:
        AppHelper.callAfter(self._draw, card)

    update = show

    def remove(self, card_id: int) -> None:
        AppHelper.callAfter(self._close, card_id)

    # -- main thread
    def _draw(self, card: dict) -> None:
        try:
            if self.target is None:
                self.target = CopilotTarget.alloc().initWithStack_(self)
            if card["id"] in self.closed:
                return
            fresh = card["id"] not in self.cards
            self.cards[card["id"]] = card
            panel = self.panels.get(card["id"]) or self._make()
            self.panels[card["id"]] = panel
            self._fill(card, panel)
            self._place()
            panel.orderFrontRegardless()
            self.watcher.start()
            if fresh:
                AppHelper.callLater(SHOW_FOR, self._expire, card["id"])
        except Exception:
            log.info("copilot card", exc_info=True)

    @staticmethod
    def _make():
        panel = CopilotPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, W, 100), AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel,
            AppKit.NSBackingStoreBuffered, False)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(AppKit.NSColor.clearColor())
        panel.setHasShadow_(True)
        spaces.configure(panel)                                     # every Space, over full-screen calls, never hidden
        panel.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua))
        panel.setSharingType_(AppKit.NSWindowSharingNone)           # private: not in the shared screen or screenshots
        return panel

    def _fill(self, card: dict, panel) -> None:
        inner = W - 2 * PAD
        built = []
        total = PAD * 2
        for row in layout(card):
            kind = row[0]
            if kind == "buttons":
                built.append((kind, row[1], 24.0))
                total += 24.0 + GAP
                continue
            size, weight, rgb = {"heading": (12, AppKit.NSFontWeightSemibold, MINT),
                                 "question": (14, AppKit.NSFontWeightSemibold, INK),
                                 "label": (11, AppKit.NSFontWeightMedium, DIM),
                                 "answer": (13, AppKit.NSFontWeightRegular, INK),
                                 "note": (11, AppKit.NSFontWeightRegular, DIM)}[kind]
            label, height = _label(row[1], size, weight, rgb, inner)
            built.append((kind, label, height))
            total += height + (2 if kind in ("heading", "label") else GAP)
        root = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W, total))
        root.setWantsLayer_(True)
        layer = root.layer()
        layer.setBackgroundColor_(_ns(SURFACE).CGColor())
        layer.setCornerRadius_(14)
        layer.setBorderColor_(_ns((1, 1, 1), 0.09).CGColor())
        layer.setBorderWidth_(0.5)
        for tag in [t for t, (cid, _a) in self.actions.items() if cid == card["id"]]:
            self.actions.pop(tag, None)
        y = total - PAD
        for kind, thing, height in built:
            y -= height
            if kind == "buttons":
                x = PAD
                for label, action in thing:
                    width = 64.0
                    button = CopilotButton.alloc().initWithFrame_(AppKit.NSMakeRect(x, y, width, height))
                    button.setTitle_(label)
                    button.setBordered_(False)
                    button.setWantsLayer_(True)
                    button.layer().setCornerRadius_(12)
                    button.layer().setBackgroundColor_(_ns((1, 1, 1), 0.12).CGColor())
                    button.setFont_(AppKit.NSFont.systemFontOfSize_weight_(12, AppKit.NSFontWeightSemibold))
                    button.setContentTintColor_(_ns(INK))
                    self._tag += 1
                    button.setTag_(self._tag)
                    self.actions[self._tag] = (card["id"], action)
                    button.setAccessibilityLabel_("Copy the card text" if action == "copy" else "Dismiss this card")
                    button.setTarget_(self.target)
                    button.setAction_("act:")
                    root.addSubview_(button)
                    x += width + 6
            else:
                thing.setFrameOrigin_(AppKit.NSMakePoint(PAD, y))
                root.addSubview_(thing)
            y -= 2 if kind in ("heading", "label") else GAP
        panel.setContentView_(root)
        panel.setContentSize_(AppKit.NSMakeSize(W, total))

    def reshow(self) -> None:
        """The user switched Space or display: the cards follow to the display they are on, in front."""
        if not self.panels:
            return
        self._place()
        for panel in self.panels.values():
            panel.orderFrontRegardless()

    def _place(self) -> None:
        screen = spaces.target_screen()
        if screen is None:
            return
        area = screen.visibleFrame()
        top = area.origin.y + area.size.height - 8
        for card_id in sorted(self.panels, reverse=True):          # newest first
            panel = self.panels[card_id]
            height = panel.frame().size.height
            top -= height
            panel.setFrameOrigin_(AppKit.NSMakePoint(area.origin.x + area.size.width - W - 12, top))
            top -= GAP

    def _expire(self, card_id: int) -> None:
        """Nobody touched it for SHOW_FOR seconds: it goes, and Copilot is told so a late lookup cannot revive it."""
        if card_id in self.cards:
            self._close(card_id)
            if self.on_dismiss is not None:
                self.on_dismiss(card_id)

    def _close(self, card_id: int) -> None:
        self.closed.add(card_id)
        panel = self.panels.pop(card_id, None)
        self.cards.pop(card_id, None)
        for tag in [t for t, (cid, _a) in self.actions.items() if cid == card_id]:
            self.actions.pop(tag, None)
        if panel is not None:
            panel.orderOut_(None)
            self._place()
        if not self.panels:
            self.watcher.stop()

    def press(self, tag: int) -> None:
        card_id, action = self.actions.get(tag, (0, ""))
        card = self.cards.get(card_id)
        if card is None:
            return
        if action == "copy":
            text = copilot.card_text(card.get("user", ""), card.get("asker", ""), card.get("question", ""),
                                     card.get("answer", ""))
            board = AppKit.NSPasteboard.generalPasteboard()
            board.clearContents()
            board.setString_forType_(text, AppKit.NSPasteboardTypeString)
        elif action == "dismiss":
            self._close(card_id)
            if self.on_dismiss is not None:
                self.on_dismiss(card_id)
