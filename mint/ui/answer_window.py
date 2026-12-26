# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Answering a waiting question without voice: a small window with the question and a field. The cards never become
the key window (they must not take the user's typing); this one does, because the user asked for it. Return sends what
was typed, Esc closes (the question stays open), Tab moves on. An empty Return does nothing: never a yes."""

from __future__ import annotations

import logging
import math
import threading
import time
import weakref

import AppKit

log = logging.getLogger("mint.ui.answer_window")

W = 440
MOST = 360                   # the tallest the question may be; a longer one scrolls
_open: list = []             # the one window on screen


class _AnswerPanel(AppKit.NSPanel):
    def canBecomeKeyWindow(self):
        return True

    def cancelOperation_(self, sender):
        self.close()


def _scrolling(body, need: float):
    """The whole question in a box that scrolls, from its first line."""
    scroll = AppKit.NSScrollView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, W - 40, MOST))
    scroll.setHasVerticalScroller_(True)
    scroll.setDrawsBackground_(False)
    body.setFrame_(AppKit.NSMakeRect(0, 0, W - 40, need))
    scroll.setDocumentView_(body)
    body.scrollPoint_(AppKit.NSMakePoint(0, 0 if body.isFlipped() else need))
    return scroll


class Window:
    def __init__(self, question: dict) -> None:
        from mint.ui import island, spaces
        from mint.ui.notch_agents import MintAgentAct
        self.question, self.ready_at, self._acts = question, time.monotonic() + 0.4, []

        def wrapped(text, size, weight, secondary=False):
            field = AppKit.NSTextField.wrappingLabelWithString_(text)
            field.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, weight))
            field.setTextColor_(AppKit.NSColor.secondaryLabelColor() if secondary else AppKit.NSColor.labelColor())
            field.setSelectable_(False)
            need = math.ceil(field.cell().cellSizeForBounds_(AppKit.NSMakeRect(0, 0, W - 40, 4000)).height)
            return field, need
        title, title_h = wrapped(question["title"][:200], 11, AppKit.NSFontWeightMedium, True)
        body, need = wrapped(question["question"], 13, AppKit.NSFontWeightRegular)
        title_h, body_h = min(title_h, 60), min(need, MOST)
        # Another AI app's words that don't all show can't be approved, here or on the card.
        self.no_yes = bool(question["approval"] and question.get("source") and need > MOST)
        if need > MOST:
            body = _scrolling(body, need)
        hint, hint_h = wrapped(island.TOO_LONG if self.no_yes else "Type yes or no and press Return. Esc closes this." if question["approval"] else
                               "Type your answer and press Return. Esc closes this.", 11,
                               AppKit.NSFontWeightRegular, True)
        height = 18 + title_h + 8 + body_h + 14 + 26 + 8 + hint_h + 14 + 30 + 14
        panel = _AnswerPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, W, height), AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable
            | AppKit.NSWindowStyleMaskNonactivatingPanel, AppKit.NSBackingStoreBuffered, False)
        panel.setTitle_("Answer")
        panel.setReleasedWhenClosed_(False)
        panel.setLevel_(AppKit.NSStatusWindowLevel)
        panel.setHidesOnDeactivate_(False)
        spaces.dialog(panel)
        root = panel.contentView()
        y = height - 18 - title_h
        for label, h, gap in ((title, title_h, 8), (body, body_h, 14)):
            label.setFrame_(AppKit.NSMakeRect(20, y, W - 40, h))
            root.addSubview_(label)
            y -= gap + (body_h if label is title else 0)
        y -= 26
        self.field = AppKit.NSTextField.alloc().initWithFrame_(AppKit.NSMakeRect(20, y, W - 40, 24))
        self.field.setPlaceholderString_("Type an answer")
        self.field.setAccessibilityLabel_(f"Your answer to: {question['question'][:200]}")
        # The buttons hold the window weakly: a strong way back would keep every window ever shown (1.3 MB each).
        me = weakref.proxy(self)
        act = MintAgentAct.alloc().initWithFn_(lambda: me.submit())
        self._acts.append(act)
        self.field.setTarget_(act)
        self.field.setAction_("fire:")
        self.field.cell().setSendsActionOnEndEditing_(False)          # only Return sends, never a Tab away
        root.addSubview_(self.field)
        hint.setFrame_(AppKit.NSMakeRect(20, y - 8 - hint_h, W - 40, hint_h))
        root.addSubview_(hint)
        self.hint = hint
        x = W - 14
        buttons = [("Yes", lambda: me.yes()), ("No", lambda: me.send("No, don't do that.", "No"))] \
            if question["approval"] else [("Send", lambda: me.submit())]
        if self.no_yes:
            buttons = buttons[1:]
        for text, fn in buttons:
            act = MintAgentAct.alloc().initWithFn_(_by_click(fn))
            self._acts.append(act)
            button = AppKit.NSButton.buttonWithTitle_target_action_(text, act, "fire:")
            button.sizeToFit()
            w = max(84, button.frame().size.width + 12)
            x -= w
            button.setFrame_(AppKit.NSMakeRect(x, 10, w, 32))
            x -= 8
            root.addSubview_(button)
        panel.setInitialFirstResponder_(self.field)
        self.panel = panel

    def submit(self) -> None:
        words = " ".join(str(self.field.stringValue()).split())
        if words:
            self.send(words, "")

    def yes(self) -> None:
        if time.monotonic() >= self.ready_at:
            self.send("yes", "Yes")

    def send(self, words: str, pressed: str) -> None:
        question = self.question
        if self.no_yes and pressed != "No":
            from mint.app import questions
            if questions.yes_or_no(words) != "no":
                return

        def work():
            from PyObjCTools import AppHelper

            from mint.app import questions
            from mint.ui import island
            open_ = questions.is_open(question)
            said = question["send"](words, pressed) if open_ else ""
            # ("" also when it went through, for another app's job and the guard: those have nothing to tell the voice)
            if not open_ or (not said and not question.get("source") and question["id"][0] != "guard"):
                AppHelper.callAfter(self.hint.setStringValue_, "That question is closed, so this was not sent.")
                return
            if said == "unclear":
                AppHelper.callAfter(self.hint.setStringValue_, "I need a yes or a no for this one.")
                return
            if said:
                from mint.app.pending_work import Report
                island._notify_mint(Report(said, getattr(said, "ok", False)))      # (a no is no work)
            AppHelper.callAfter(self.panel.close)

        def held():
            from PyObjCTools import AppHelper
            try:
                work()
            finally:                    # freed on the main thread only: this thread must not be the last to hold it
                AppHelper.callAfter(AppHelper.callLater, 1.0, lambda: _answering.remove(self))
        _answering.append(self)
        _later(held)


_answering: list = []         # windows whose answer is on its way


def _by_click(fn):
    from mint.ui import island
    return island._by_click(fn)


def _later(fn) -> None:
    """Off the main thread: an answer starts the run again."""
    threading.Thread(target=fn, daemon=True, name="answer").start()


def build(question: dict) -> Window:
    return Window(question)


def show(question: dict | None = None) -> None:
    """Open it for `question`, else for whatever is waiting first. Main thread."""
    if question is None:
        from mint.app import questions
        waiting = questions.waiting(guard=True)
        if not waiting:
            return
        question = waiting[0]
    for old in _open:
        old.panel.close()
    _open[:] = [build(question)]
    panel = _open[0].panel
    panel.center()
    panel.makeKeyAndOrderFront_(None)
    panel.makeFirstResponder_(_open[0].field)
