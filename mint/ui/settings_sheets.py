# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings sheets: a panel that slides down over the Settings window for the details of one thing - a plan's
sign-in and model, every API key, the rarely used rows of a page ("More…").

A sheet is built by a SheetBuilder: a SettingsWindow of its own (its own handlers and action target), so every row
helper of the window (_row_switch, _row_popup, _key_row, _row_buttons…) works inside it, and a rebuild of the page
behind it does not break its buttons. `build(sheet, page)` fills it with cards, the same _Page as a page; refresh()
builds it again in place (a sign-in that finished, a key that was saved). Done closes it and refreshes the page
behind. Nothing slow runs here: a sheet shows facts the page already read (settings._FACTS_CACHE), and hands
anything that talks to a CLI or the network to a thread.

open_sheet(win, title, build, present=False) builds it offscreen without showing it (tests, shots).
"""

from __future__ import annotations

import logging

import AppKit

from mint.ui import settings as _sw

log = logging.getLogger("mint.settings")

WIDTH = 560
MAX_H = 560
TOP = 56                    # the title
BOTTOM = 56                 # the button bar


class SheetBuilder(_sw.SettingsWindow):
    """One sheet. `parent`: the SettingsWindow it belongs to."""

    def __init__(self, parent, title: str, build, width: float = WIDTH) -> None:
        super().__init__(parent.actions)
        self.parent, self.title, self.build, self.width = parent, title, build, width
        self.target = _sw._SettingsTarget.alloc().initWithOwner_(self)
        self._jobs, self._jobs_lock = parent._jobs, parent._jobs_lock     # the page's reads (Try again, slow)
        self.page_key = parent.page_key                                    # its colour, for section symbols
        self.panel = None
        self.doc = None
        self.page = None
        self.presented = False
        self.extra_buttons: list = []       # [(title, handler)] left of Done, set by build()

    # The sheet's choices follow the window's (All settings).
    def _advanced(self) -> bool:
        return self.parent._advanced()

    def _set_advanced(self, on: bool) -> None:
        self.parent._set_advanced(on)

    def _page_dark(self) -> bool:
        return self.parent._page_dark()

    def _facts(self, key: str):
        return self.parent._facts(key)

    def select(self, key: str, anchor: str = "") -> None:
        self.close()
        self.parent.select(key, anchor)

    def _perm_check(self) -> None:
        return None

    def _make_panel(self) -> None:
        style = AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskFullSizeContentView
        panel = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, self.width, 300), style, AppKit.NSBackingStoreBuffered, False)
        panel.setReleasedWhenClosed_(False)
        panel.setTitle_(self.title)
        self.panel = panel
        self.window = panel

    def refresh(self, keep_scroll: bool = False) -> None:
        """(Re)build the sheet's contents in place. A field being typed in that the build puts back (a search box kept
        across rebuilds) keeps the focus and the caret."""
        if self.panel is None:
            self._make_panel()
        typing, caret = None, None
        first = self.panel.firstResponder()
        if isinstance(first, AppKit.NSTextView) and first.isFieldEditor() and \
                isinstance(first.delegate(), AppKit.NSTextField):
            typing, caret = first.delegate(), first.selectedRange()
        scroll_y = 0.0
        old = getattr(self, "_scroll", None)
        if keep_scroll and old is not None:
            scroll_y = old.contentView().bounds().origin.y
        self._handlers.clear()
        self._drawn = {}
        self._ended_handlers.clear()
        self.extra_buttons = []
        width = self.width
        column = _sw._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(24, 0, width - 48, 10))
        self.doc = column
        page = _sw._Page(self, column, width - 48)
        self.page = page
        try:
            self.build(self, page)
        except Exception as error:
            log.exception("settings: building the sheet %r failed", self.title)
            for view in list(column.subviews()):
                view.removeFromSuperview()
            page = _sw._Page(self, column, width - 48)
            page.section()
            page.text(f"This couldn't be shown: {type(error).__name__}: {error}"[:300], size=12, alpha=0.8)
            page.end()
            self.page = page
        body_h = max(60.0, page.y)
        height = min(MAX_H, TOP + body_h + BOTTOM)
        content = _sw._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, width, height))
        title = self._label(content, self.title, 24, 20, width - 48, h=22, size=15, bold=True)
        title.setTextColor_(AppKit.NSColor.labelColor())
        scroll = AppKit.NSScrollView.alloc().initWithFrame_(AppKit.NSMakeRect(0, TOP, width, height - TOP - BOTTOM))
        scroll.setHasVerticalScroller_(True)
        scroll.setAutohidesScrollers_(True)
        scroll.setDrawsBackground_(False)
        holder = _sw._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, width, body_h))
        column.setFrame_(AppKit.NSMakeRect(24, 0, width - 48, body_h))
        holder.addSubview_(column)
        scroll.setDocumentView_(holder)
        content.addSubview_(scroll)
        self._scroll = scroll
        line = AppKit.NSBox.alloc().initWithFrame_(AppKit.NSMakeRect(0, height - BOTTOM, width, 1))
        line.setBoxType_(AppKit.NSBoxSeparator)
        content.addSubview_(line)
        done = self._button(content, "Done", width - 24 - 90, height - BOTTOM + 14, 90, self.close, primary=True)
        done.setKeyEquivalent_("\r")
        x = width - 24 - 90 - 8
        for words, handler in reversed(self.extra_buttons):
            w = _sw.settings_art.button_width(words, 90)
            x -= w
            self._button(content, words, x, height - BOTTOM + 14, w, handler, icon=None)
            x -= 8
        self.panel.setContentView_(content)
        frame = self.panel.frame()
        if abs(frame.size.height - height) > 0.5 or abs(frame.size.width - width) > 0.5:
            self.panel.setContentSize_(AppKit.NSMakeSize(width, height))
        if typing is not None and typing.window() is self.panel:
            self.panel.makeFirstResponder_(typing)
            editor = typing.currentEditor()
            if editor is not None and caret is not None:
                editor.setSelectedRange_(caret)
        if scroll_y:
            clip = scroll.contentView()
            clip.scrollToPoint_(AppKit.NSMakePoint(0, min(scroll_y, max(0.0, body_h - clip.bounds().size.height))))
            scroll.reflectScrolledClipView_(clip)

    def close(self) -> None:
        """Done: the sheet goes and the page behind is built again (it may have changed)."""
        panel, self.panel = self.panel, None
        self.window = None
        if panel is not None and self.presented:
            parent_window = panel.sheetParent()
            if parent_window is not None:
                parent_window.endSheet_(panel)
            panel.orderOut_(None)
        self.presented = False
        if _OPEN.get("sheet") is self:
            _OPEN.pop("sheet", None)
        self.parent.refresh(keep_scroll=True)

    def _closed(self) -> None:
        self.window = None


_OPEN: dict = {}            # the sheet on screen (one at a time)


def current():
    """The sheet on screen, or None."""
    return _OPEN.get("sheet")


def open_sheet(win, title: str, build, width: float = WIDTH, present: bool = True) -> SheetBuilder:
    """Show a sheet over the Settings window: `build(sheet, page)` fills it. -> the SheetBuilder (sheet.doc is its
    column of cards). present=False, or no window on screen: built offscreen only."""
    old = _OPEN.get("sheet")
    if old is not None and old.presented and present:
        old.close()
    sheet = SheetBuilder(win, title, build, width)
    sheet.refresh()
    if present and getattr(win, "window", None) is not None and sheet.panel is not None:
        sheet.presented = True
        _OPEN["sheet"] = sheet
        sheet._watch_prefs()
        win.window.beginSheet_completionHandler_(sheet.panel, None)
    return sheet
