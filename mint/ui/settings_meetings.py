# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ Mint apps ▸ Meetings: the per-app / per-site recording rules (meeting_rules.py).

One row per app or site with a pop-up (Always record / Ask / Never), an "Add a site" row, "Record when the event
title has…" rows, the outside-people switch and "Show recording log". The logic (what rows there are, their
labels, what a change does) is plain Python and tested without AppKit; `build_rules_rows` is the thin AppKit part,
called from the Meetings section of settings_window.py:

    from . import settings_meetings
    settings_meetings.build_rules_rows(self, page)        # after the "Offer to take notes" rows
"""

from __future__ import annotations

try:
    from mint.core import prefs
    from mint.tools import meeting_rules
except ImportError:  # pragma: no cover
    from mint.core import prefs
    from mint.tools import meeting_rules

MODE_OPTIONS = [("auto", "Always record"), ("ask", "Ask me"), ("never", "Never")]
MODE_TITLES = dict(MODE_OPTIONS)


# --- logic (no AppKit) --------------------------------------------------------------------------------------

def row_models() -> list[dict]:
    """One dict per app/site: key, title, mode (what happens now), explicit (the user set it), custom (an added
    site, removable)."""
    rules = meeting_rules._rules()
    rows = []
    for key in [*meeting_rules.KNOWN, *("site:" + d for d in meeting_rules.custom_sites())]:
        rows.append({"key": key, "title": meeting_rules.label(key), "mode": rules.get(key)
                     or meeting_rules.default_mode(key), "explicit": key in rules,
                     "custom": key.startswith("site:"), "generic": key in meeting_rules.GENERIC})
    return rows


def mode_title(mode: str) -> str:
    return MODE_TITLES.get(mode, mode)


def apply_change(key: str, mode: str) -> str:
    """A pop-up was changed. -> the DONE/FAILED text."""
    if mode not in meeting_rules.MODES:
        return f"FAILED: {mode} is not a mode."
    if key.startswith("site:"):
        return meeting_rules.set_rule(key[5:], mode)
    return meeting_rules.set_rule(key, mode)


def add_site(text: str, mode: str = "ask") -> str:
    """"Add a site": a domain or a full link (meet.example.com, https://meet.example.com/abc)."""
    host = meeting_rules.host_of(text)
    if not host or not meeting_rules._is_domain(host):
        return "FAILED: type a site like meet.example.com."
    return meeting_rules.set_rule(host, mode)


def remove_site(domain: str) -> str:
    return meeting_rules.forget_rule(domain)


def event_rule_rows() -> list[dict]:
    return [{"match": r["match"], "mode": r["mode"], "title": f'Title has "{r["match"]}"'}
            for r in meeting_rules._event_rules()]


def add_event_rule(match: str, mode: str = "auto") -> str:
    return meeting_rules.add_event_rule(match, mode)


def remove_event_rule(match: str) -> str:
    return meeting_rules.forget_rule(match)


def external_ask_on() -> bool:
    return prefs.get("meeting_external_ask") is not False


def set_external_ask(on: bool) -> None:
    prefs.set("meeting_external_ask", bool(on))


def log_lines(n: int = 30) -> list[str]:
    return meeting_rules.audit_text(n).splitlines()


# --- AppKit -------------------------------------------------------------------------------------------------

def build_rules_rows(win, page, refresh=None) -> None:
    """Add the rules cards to `page` (a settings page being built by SettingsWindow `win`). `refresh` redraws the
    page after a row is added or removed (default: win.refresh(keep_scroll=True))."""
    import AppKit

    from mint.ui import settings as sw
    from mint.ui import settings_art

    def redraw():
        (refresh or (lambda: win.refresh(keep_scroll=True)))()

    def popup_row(title, current, options, handler, hint="", w=150):
        popup = sw._menu(settings_art.popup(AppKit.NSMakeRect(0, 0, w, 26)), options)
        w = settings_art.fit_width(popup, w, page.width * 0.55)
        card, top, x, h = page.row(title, hint, control_w=w)
        control = sw._menu(settings_art.popup(AppKit.NSMakeRect(x, top + (h - 26) / 2, w, 26)), options)
        settings_art.fit(control, w)
        values = [o[0] for o in options]
        if current in values:
            control.selectItemAtIndex_(values.index(current))
        win._on(control, lambda c: handler(values[c.indexOfSelectedItem()]))
        card.addSubview_(control)

    def entry_row(title, placeholder, button, handler, hint=""):
        card, top, x, h = page.row(title, hint, control_w=300)
        field = AppKit.NSTextField.alloc().initWithFrame_(AppKit.NSMakeRect(x, top + (h - 24) / 2, 200, 24))
        field.setPlaceholderString_(placeholder)
        field.setBezelStyle_(AppKit.NSTextFieldRoundedBezel)
        card.addSubview_(field)

        def go():
            text = str(field.stringValue()).strip()
            if text:
                handler(text)
                redraw()
        win._button(card, button, x + 208, top + (h - 28) / 2, 92, go)

    page.section("Which calls to record")
    page.text("Pick what Mint does when a call starts on each app or site. Ask is today's behaviour: a small "
              "offer to record. Anything left on Ask follows the switches above.", size=12, alpha=0.7)
    for row in row_models():
        def changed(mode, key=row["key"]):
            apply_change(key, mode)
            redraw()
        popup_row(row["title"], row["mode"], MODE_OPTIONS, changed)
        if row["custom"]:
            win._row_buttons(page, "", [("Remove " + row["title"], 130,
                                         lambda d=row["key"][5:]: (remove_site(d), redraw()))])
    entry_row("Add a site", "meet.example.com", "Add", lambda text: add_site(text))
    page.end("A site you add is recognised from the address of the browser tab.")

    page.section("Calendar events")
    rows = event_rule_rows()
    if not rows:
        page.text("No event rules yet. Example: record every event with “standup” in its title.", size=12, alpha=0.7)
    for row in rows:
        def changed(mode, match=row["match"]):
            add_event_rule(match, mode)
            redraw()
        popup_row(row["title"], row["mode"], MODE_OPTIONS, changed)
        win._row_buttons(page, "", [("Remove", 90, lambda m=row["match"]: (remove_event_rule(m), redraw()))])
    entry_row("Record when the event title has", "standup", "Add", lambda text: add_event_rule(text, "auto"))
    card, top, x, h = page.row("Ask first when outsiders are on it",
                               "Even with Always record, Mint asks if the event has people from outside your "
                               "company, so nobody is recorded unaware.", control_w=38)
    win._switch(card, x, top + (h - 22) / 2, external_ask_on(), set_external_ask)
    win._row_buttons(page, "Recording log", [("Show recording log", 150, lambda: show_log(win))],
                     hint="What was recorded or skipped, and why.")
    page.end()


_panels: list = []  # strong references to the fallback panels while they are open


def show_log(win, read=None, on_main=None, present=None) -> None:
    """The latest log entries in a sheet on the settings window. The file is read on a worker thread and the sheet
    is presented on the main thread afterwards; nothing here blocks the main thread (no runModal)."""
    import threading

    def work():
        try:
            text = "\n".join((read or log_lines)(25))
        except Exception as error:  # never leave the button dead
            text = f"Could not read the recording log: {error}"
        hand_off = on_main
        if hand_off is None:
            from PyObjCTools import AppHelper
            hand_off = AppHelper.callAfter
        hand_off(present or _present_log, win, text)

    threading.Thread(target=work, name="mint-meeting-log", daemon=True).start()


def _present_log(win, text) -> None:
    """Main thread. A sheet on the settings window; a small non-modal panel when there is no visible window."""
    import AppKit
    window = getattr(win, "window", None)
    try:
        visible = window is not None and bool(window.isVisible())
    except Exception:
        visible = False
    if visible:
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("Recording log")
        alert.setInformativeText_(text)
        alert.addButtonWithTitle_("OK")
        alert.beginSheetModalForWindow_completionHandler_(window, None)
        return
    _fallback_panel(text)


def _fallback_panel(text) -> None:
    import AppKit
    panel = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
        AppKit.NSMakeRect(0, 0, 520, 360),
        AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable | AppKit.NSWindowStyleMaskResizable,
        AppKit.NSBackingStoreBuffered, False)
    panel.setTitle_("Recording log")
    panel.setReleasedWhenClosed_(False)
    scroll = AppKit.NSScrollView.alloc().initWithFrame_(panel.contentView().bounds())
    scroll.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
    scroll.setHasVerticalScroller_(True)
    view = AppKit.NSTextView.alloc().initWithFrame_(scroll.contentView().bounds())
    view.setEditable_(False)
    view.setString_(text)
    scroll.setDocumentView_(view)
    panel.contentView().addSubview_(scroll)
    panel.center()
    _panels.append(panel)
    del _panels[:-3]
    panel.makeKeyAndOrderFront_(None)
