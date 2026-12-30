# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""One question over "Customize your notch": a title, a line under it, a name to type, Cancel and a button that does it.

    Ask(over, "Save your notch", "Give it a name.", "My notch", "Save", done, closed)

Return does it, Esc and Cancel don't. done(name) is called with the words as they were typed; closed() always, after the box is
gone. Nothing under it can be clicked meanwhile.
"""

from __future__ import annotations

import logging

import AppKit

from mint.ui import look

log = logging.getLogger("mint.ui.studio_ask")

BOX_W, BOX_H = 380.0, 164.0


class MintAskShade(AppKit.NSView):
    """Over the whole window: dims it, and keeps clicks."""

    def isFlipped(self):
        return True

    def acceptsFirstMouse_(self, event):
        return True

    def mouseDown_(self, event):
        pass

    def scrollWheel_(self, event):
        pass

    def drawRect_(self, rect):
        AppKit.NSColor.colorWithWhite_alpha_(0.0, 0.38).set()
        AppKit.NSRectFillUsingOperation(self.bounds(), AppKit.NSCompositingOperationSourceOver)


class MintAskBox(AppKit.NSView):
    def isFlipped(self):
        return True

    def mouseDown_(self, event):
        pass

    def drawRect_(self, rect):
        b = self.bounds()
        shape = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(AppKit.NSInsetRect(b, 0.5, 0.5), 16, 16)
        dark = look.dark(self)
        AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*((0.17, 0.18, 0.20) if dark else (0.98, 0.98, 0.99)), 1.0).set()
        shape.fill()
        AppKit.NSColor.colorWithWhite_alpha_(1.0 if dark else 0.0, 0.14 if dark else 0.10).set()
        shape.stroke()


class MintAskKeeper(AppKit.NSObject):
    """The field's delegate, and what the buttons call."""

    def control_textView_doCommandBySelector_(self, control, view, selector):
        name = str(selector)
        if self.ask is None or name not in ("insertNewline:", "cancelOperation:"):
            return False
        self.ask.end(name == "insertNewline:")
        return True

    def controlTextDidChange_(self, note):
        if self.ask is not None:
            self.ask.typed()

    def do_(self, sender):
        if self.ask is not None:
            self.ask.end(True)

    def cancel_(self, sender):
        if self.ask is not None:
            self.ask.end(False)


class Ask:
    stays = False                   # (when the window is asked for again: a name is quickly typed anew)

    def __init__(self, over, title: str, words: str, name: str, button: str, done, closed) -> None:
        self.done, self.closed = done, closed
        self.keeper = MintAskKeeper.alloc().init()
        self.keeper.ask = self
        size = over.bounds().size
        self.shade = MintAskShade.alloc().initWithFrame_(over.bounds())
        box = self.box = MintAskBox.alloc().initWithFrame_(
            AppKit.NSMakeRect((size.width - BOX_W) / 2, (size.height - BOX_H) / 2, BOX_W, BOX_H))
        self.shade.addSubview_(box)

        def label(text, y, h, points, weight, color):
            one = AppKit.NSTextField.labelWithString_(text)
            one.setFont_(AppKit.NSFont.systemFontOfSize_weight_(points, weight))
            one.setTextColor_(color)
            one.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
            one.setFrame_(AppKit.NSMakeRect(20, y, BOX_W - 40, h))
            box.addSubview_(one)
        label(title, 18, 20, 15, AppKit.NSFontWeightSemibold, AppKit.NSColor.labelColor())
        label(words, 41, 17, 12, AppKit.NSFontWeightRegular, AppKit.NSColor.secondaryLabelColor())
        self.field = field = AppKit.NSTextField.textFieldWithString_(name)
        field.setBezelStyle_(AppKit.NSTextFieldRoundedBezel)
        field.setFont_(AppKit.NSFont.systemFontOfSize_(13))
        field.setFrame_(AppKit.NSMakeRect(20, 72, BOX_W - 40, 26))
        field.setAccessibilityLabel_("Name")
        field.setDelegate_(self.keeper)
        box.addSubview_(field)
        self.ok = self._button(button, "do:", BOX_W - 20 - 96)
        self.ok.setKeyEquivalent_("\r")
        self.no = self._button("Cancel", "cancel:", BOX_W - 20 - 96 - 8 - 90, 90)
        box.setAccessibilityElement_(True)
        box.setAccessibilityRole_(AppKit.NSAccessibilityGroupRole)
        box.setAccessibilityLabel_(title)
        box.setAccessibilityModal_(True)
        over.addSubview_(self.shade)
        window = over.window()
        if window is not None:
            window.setAutorecalculatesKeyViewLoop_(False)       # the Tab key stays in the box
            for one, following in ((field, self.no), (self.no, self.ok), (self.ok, field)):
                one.setNextKeyView_(following)
            window.makeFirstResponder_(field)                   # (all of the name is selected: typing replaces it)

    def _button(self, title: str, action: str, x: float, w: float = 96.0):
        button = AppKit.NSButton.buttonWithTitle_target_action_(title, self.keeper, action)
        button.setBezelStyle_(AppKit.NSBezelStyleRounded)
        button.setFrame_(AppKit.NSMakeRect(x, 116, w, 28))
        self.box.addSubview_(button)
        return button

    def words(self) -> str:
        editor = self.field.currentEditor()
        return " ".join(str(editor.string() if editor is not None else self.field.stringValue()).split())

    def typed(self) -> None:
        self.ok.setEnabled_(bool(self.words()))

    def end(self, do: bool) -> None:
        """The box goes; do: with what was typed. (No name yet: it stays.)"""
        name = self.words()
        if self.keeper.ask is None or do and not name:
            return
        self.keeper.ask = None
        window = self.shade.window()
        if window is not None:
            window.makeFirstResponder_(None)
        self.field.setDelegate_(None)
        for button in (self.ok, self.no):
            button.setTarget_(None)
        self.shade.removeFromSuperview()
        if window is not None:
            window.setAutorecalculatesKeyViewLoop_(True)
            window.recalculateKeyViewLoop()
        self.closed()
        if do:
            self.done(name)
