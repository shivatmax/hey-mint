# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The one-time setup of a connector that needs something pasted (Google's client, Slack's client ID, a GitHub
token): the steps in plain words, the right web page opened, and Mint's own form for the values.

Secrets never go through the chat or the voice model: the form is a native window, the values go straight
into the vault (vault.py), and the model only hears "the form is open" and, later, the outcome.

    start(name)      from the connector tool: opens the page and the form (non-blocking); words for the model
    show(service)    the form itself (main thread); on Connect saves the values and starts the sign-in
"""

from __future__ import annotations

import logging
import threading

from mint.tools import hub

log = logging.getLogger("mint.ui.hub_setup")

LABELS = {"client_id": "Client ID", "client_secret": "Client secret", "token": "Token or API key",
          "account": "Your account's address part (e.g. acme in acme.pipedrive.com)"}


def steps_text(s: hub.Service) -> str:
    return "\n".join(f"{i}. {step}" for i, step in enumerate(s.setup, 1))


def start(name: str, open_page: bool = True) -> str:
    s = hub.get(name)
    if s is None:
        return f"NOT DONE: no connector called '{name}'. connector action=build name={name} can make one."
    if not s.fields:
        return f"{s.name} needs no setup: connector action=connect name={s.id} opens the browser to sign in."
    text, what = hub.to_copy(s)
    if text:
        _copy(text)
    if open_page and s.setup_url:
        from mint.tools.connectors import open_url
        open_url(s.setup_url)
    try:
        from PyObjCTools import AppHelper
        AppHelper.callAfter(show, s)
    except Exception:
        log.exception("setup form")
        return f"FAILED: couldn't open the setup form. Settings ▸ Connectors ▸ {s.name} ▸ Set up has it."
    copied = f" {what} is copied - paste it where the steps say." if text else ""
    return (f"STARTED: opened {s.name}'s setup page and Mint's form.{copied} Tell the user, briefly: {steps_text(s)} "
            "They paste the values into Mint's form (never into the chat); Mint connects when they press Connect.")


def _copy(text: str) -> None:
    import subprocess
    try:
        subprocess.run(["pbcopy"], input=text, text=True, timeout=5)
    except Exception:
        pass


def first_wrong(s: hub.Service, values: dict) -> tuple[str, str] | None:
    """(field, plain words) for the first pasted value that can't be that field, else None."""
    for name in s.fields:
        value = hub.clean_paste(values.get(name))
        words = value and hub.wrong_paste(s.id, name, value)
        if words:
            return name, words
    return None


def show(s: hub.Service, after=None) -> None:
    """Main thread: the steps and a field per value. Connect saves them and starts the sign-in (a thread)."""
    import AppKit
    AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_(f"Set up {s.name}")
    _text, what = hub.to_copy(s)
    alert.setInformativeText_(steps_text(s) + (f"\n\n{what} is on your clipboard." if what else ""))
    width, row = 380, 30
    box = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, width, row * len(s.fields) * 2))
    fields = {}
    for i, name in enumerate(reversed(s.fields)):
        y = i * row * 2
        label = AppKit.NSTextField.labelWithString_(LABELS.get(name, name.replace("_", " ").title()))
        label.setFrame_(AppKit.NSMakeRect(0, y + row, width, 18))
        secret = name not in ("client_id", "account")
        cls = AppKit.NSSecureTextField if secret else AppKit.NSTextField
        field = cls.alloc().initWithFrame_(AppKit.NSMakeRect(0, y + 4, width, 24))
        field.setPlaceholderString_("paste here")
        box.addSubview_(label)
        box.addSubview_(field)
        fields[name] = field
    alert.setAccessoryView_(box)
    alert.addButtonWithTitle_("Connect")
    alert.addButtonWithTitle_("Cancel")
    if s.setup_url:
        alert.addButtonWithTitle_("Open the page again")
    first = fields.get(s.fields[0])
    if first is not None:
        alert.window().setInitialFirstResponder_(first)
    while True:
        code = alert.runModal()
        if code == AppKit.NSAlertThirdButtonReturn:
            from mint.tools.connectors import open_url
            open_url(s.setup_url)
            continue
        if code == AppKit.NSAlertFirstButtonReturn:
            wrong = first_wrong(s, {name: str(field.stringValue() or "") for name, field in fields.items()})
            if wrong:                               # a look-alike value (a secret as the ID): say so, ask again
                name, words = wrong
                fields[name].setStringValue_("")
                alert.setInformativeText_(f"{LABELS.get(name, name)}: {words}.\n\n" + steps_text(s))
                alert.window().setInitialFirstResponder_(fields[name])
                continue
        break
    if code != AppKit.NSAlertFirstButtonReturn:
        if after:
            after("Not set up.")
        return
    values = {name: str(field.stringValue() or "") for name, field in fields.items()}
    result = hub.save_pasted(s.id, values)
    if result != "saved":
        words = (f"{s.name}: {result.removeprefix('not saved: ')}." if result.startswith("not saved") else
                 f"{s.name}: something is missing ({result.removeprefix('missing: ').replace('_', ' ')}). "
                 "Press Set up to try again.")
        _note(words)
        if after:
            after(words)
        return
    if after:
        after("Connecting…")

    def run():
        if s.kind in ("token", "spec"):
            ok, words = hub.test(s.id)
            text = f"Connected to {s.name}. {words}" if ok else f"{s.name} isn't connected: {words}"
        else:
            words = hub.connect(s.id, say=_note)
            text = words.split(": ", 1)[-1] if words.startswith("DONE") else words.replace("FAILED: ", "")
        from mint.app.pending_work import report
        hub._tell(report(text, ok if s.kind in ("token", "spec") else words.startswith("DONE")))
        if after:
            after(text)
    threading.Thread(target=run, name=f"setup-{s.id}", daemon=True).start()


def _note(text: str) -> None:
    try:
        from mint.tools import everyday as skills
        skills.notify("Connectors", text[:200])
    except Exception:
        log.info("%s", text)
