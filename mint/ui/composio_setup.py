# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Composio's one-time setup: Mint's own small form for the user's Composio API key, and "which app?" for adding
an app through it (composio.py does the work).

The key never goes through the chat or the voice model: the form is a native window, the key goes straight into
the vault (vault.py, after Composio said it works), and the model only hears "the form is open" and the outcome.

    start()            from the connector tool (setup name=composio): opens the form (non-blocking)
    show_key(after)    the key form (main thread)
    ask_app(after)     "Which app?" then composio.connect on a thread (main thread)
"""

from __future__ import annotations

import logging
import threading

from mint.tools import composio

log = logging.getLogger("mint.ui.composio_setup")

TITLE = "Connect apps through Composio"
ABOUT = ("Composio is an optional online service that connects Mint to apps it has no connection of its own for - "
         "Jira, HubSpot, Salesforce, Microsoft Teams, ClickUp and more. You use your own Composio account.\n\n"
         + composio.CLOUD_NOTE + " Mail, Calendar, Notes, Reminders, Messages and Finder always stay on your Mac.\n\n"
         "Paste your Composio API key (composio.dev ▸ Settings ▸ Project Settings ▸ API Keys). Mint checks it "
         "with Composio before saving it.")


def start() -> str:
    try:
        from PyObjCTools import AppHelper
        AppHelper.callAfter(show_key)
    except Exception:
        log.exception("composio form")
        return "FAILED: couldn't open the form. Settings ▸ Connectors ▸ Composio has it."
    return ("STARTED: opened Mint's Composio form. Tell the user, briefly: Composio is optional and uses their own "
            "Composio account; they paste their Composio API key into Mint's form (never into the chat). App "
            "sign-ins are kept in Composio's cloud.")


def _note(text: str) -> None:
    try:
        from mint.tools import everyday as skills
        skills.notify("Connectors", text[:200])
    except Exception:
        log.info("%s", text)


def show_key(after=None) -> None:
    """Main thread: what Composio is, and a secure field for the key. Save checks it with Composio (a thread)."""
    import AppKit
    AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_(TITLE)
    alert.setInformativeText_(ABOUT)
    field = AppKit.NSSecureTextField.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 380, 24))
    field.setPlaceholderString_("paste your Composio API key here")
    alert.setAccessoryView_(field)
    alert.addButtonWithTitle_("Save")
    alert.addButtonWithTitle_("Cancel")
    alert.addButtonWithTitle_("Open Composio")
    alert.window().setInitialFirstResponder_(field)
    while True:
        code = alert.runModal()
        if code == AppKit.NSAlertThirdButtonReturn:
            from mint.tools.connectors import open_url
            open_url(composio.KEY_PAGE)
            continue
        break
    if code != AppKit.NSAlertFirstButtonReturn:
        if after:
            after("Not set up.")
        return
    value = str(field.stringValue() or "")
    if after:
        after("Checking the key with Composio…")

    def run():
        result = composio.save_key(value)
        from mint.core import prefs
        text = (f"Composio is set up. Add an app with Add an app or {prefs.ask_word()} “connect HubSpot through Composio”."
                if result == "saved" else f"Composio: {composio.for_display(result.removeprefix('not saved: '))}.")
        _note(text)
        if after:
            after(text)
    threading.Thread(target=run, name="composio-key", daemon=True).start()


def ask_app(after=None) -> None:
    """Main thread: which app to add through Composio; then the browser sign-in and the check on a thread."""
    import AppKit
    AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_("Add an app through Composio")
    alert.setInformativeText_("Which app? For example Jira, HubSpot, Salesforce, Microsoft Teams or ClickUp. If "
                              "it isn't connected in Composio yet, your browser opens to sign in once. Mint adds it "
                              "only after one test read works.")
    field = AppKit.NSTextField.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 320, 24))
    field.setPlaceholderString_("e.g. HubSpot")
    alert.setAccessoryView_(field)
    alert.addButtonWithTitle_("Add")
    alert.addButtonWithTitle_("Cancel")
    alert.window().setInitialFirstResponder_(field)
    if alert.runModal() != AppKit.NSAlertFirstButtonReturn:
        return
    name = " ".join(str(field.stringValue() or "").split())[:80]
    if not name:
        return
    if after:
        after(f"Adding {name}…")

    def run():
        words = composio.connect(name, say=lambda w: after(w) if after else None)
        text = composio.for_display(words.split(": ", 1)[-1])
        _note(text)
        if after:
            after(text)
    threading.Thread(target=run, name="composio-add", daemon=True).start()
