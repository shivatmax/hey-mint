# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The Copilot setup window: a small normal window that asks, in plain words, who you are on calls.

    Your name            [Alex Rivera]        (filled in from Settings > You)
    Nicknames            [Lex, A]
    Your role            [Product manager]
    Team or company      [Acme, Platform team]
    What you work on     [free text]
    What do you want help with?   [x] answers  [x] quick facts from my apps  [x] reminders of what was said
    Tips for your next call: ...
                                                 [Cancel]  [Save and start Copilot]

It opens the first time Copilot is turned on (the call pill, the voice tool or the Settings switch) and from Settings >
Meetings > Edit Copilot profile. It runs as its own small process (`python -m mint.ui.copilot_setup [--start]`), so any
caller can open it from any thread, and exits when closed. The window is excluded from screen sharing. What is saved is
decided by `mint.tools.copilot_profile`; `submit()` here is the pure part (no window).
"""

from __future__ import annotations

import contextlib
import fcntl
import logging
import os
import sys
from pathlib import Path

from mint.tools import copilot_profile as prof

log = logging.getLogger("mint.ui.copilot_setup")

LOCK_NAME = "copilot-setup.lock"
W, H = 460.0, 560.0
_KEEP: list = []


def initial_values(profile: dict | None = None, user_name: str = "", nicknames=()) -> dict:
    """What the form starts with: the saved profile, else the name from Settings > You and the nicknames Copilot already
    knew (the older `copilot_names` pref)."""
    p = prof.normalize(profile if profile is not None else {})
    if not p["name"]:
        p["name"] = str(user_name or "").strip()
    if not p["nicknames"] and nicknames:
        p["nicknames"] = ", ".join(str(n) for n in nicknames)
    return p


def submit(values: dict, start_after: bool, save=None, start=None) -> str:
    """Save the form and, when asked, turn Copilot on. -> the note to show. A name is the one thing required: without it
    Copilot cannot tell who is being asked."""
    if not str(values.get("name") or "").strip():
        return "Please type your name so Copilot knows who is being asked."
    (save or prof.save)(values)
    if start_after:
        from mint.tools import copilot
        return (start or (lambda: copilot.start(setup=False)))()
    return "Saved."


class _Lock:
    def __init__(self) -> None:
        self.fd: int | None = None

    def take(self) -> bool:
        from mint.tools import copilot
        copilot.STATE_DIR.mkdir(parents=True, exist_ok=True)
        fd = os.open(copilot.STATE_DIR / LOCK_NAME, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        self.fd = fd
        return True


def _event_tips(profile: dict) -> list[str]:
    """Tips for the call that is on now or about to start (Calendar, only when access was already given), else general."""
    from mint.tools import copilot
    info = copilot.meeting_info()
    return prof.tips(profile, info["title"], info["attendees"])


def build_window(values: dict, start_after: bool, tips_text: str, on_done):
    """The window and its controls (main thread). `on_done(note)` is called after Save (note = what happened) and with
    None on Cancel."""
    import AppKit

    def label(text, x, y, w, h=18, size=12, bold=False, dim=False):
        f = AppKit.NSTextField.labelWithString_(text)
        f.setFrame_(AppKit.NSMakeRect(x, y, w, h))
        f.setFont_(AppKit.NSFont.boldSystemFontOfSize_(size) if bold else AppKit.NSFont.systemFontOfSize_(size))
        if dim:
            f.setTextColor_(AppKit.NSColor.secondaryLabelColor())
        return f

    class Target(AppKit.NSObject):
        def save_(self, _sender):
            self.owner["save"]()

        def cancel_(self, _sender):
            on_done(None)

        def windowWillClose_(self, _note):                      # the red button
            on_done(None)

    window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        AppKit.NSMakeRect(0, 0, W, H),
        AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable, AppKit.NSBackingStoreBuffered, False)
    window.setTitle_("Copilot: about you")
    window.setReleasedWhenClosed_(False)
    window.setSharingType_(AppKit.NSWindowSharingNone)
    view = window.contentView()
    x, fw = 24.0, W - 48.0
    y = H - 44
    view.addSubview_(label("Tell Copilot who you are", x, y, fw, 22, 16, bold=True))
    y -= 22
    view.addSubview_(label("So it knows who is being asked, and what to expect. Stays on this Mac.", x, y, fw, dim=True))
    fields: dict = {}

    def field(key, title, placeholder, height=24.0, hint=""):
        nonlocal y
        y -= 30
        view.addSubview_(label(title, x, y + 4, fw, 16, 11, bold=True))
        y -= height
        f = AppKit.NSTextField.alloc().initWithFrame_(AppKit.NSMakeRect(x, y, fw, height))
        f.setPlaceholderString_(placeholder)
        f.setStringValue_(values.get(key, ""))
        if height > 30:
            f.setUsesSingleLineMode_(False)
            f.cell().setWraps_(True)
            f.cell().setScrollable_(False)
        view.addSubview_(f)
        fields[key] = f

    field("name", "Your name", "Alex Rivera")
    field("nicknames", "Nicknames people use for you (optional)", "Lex, A")
    field("role", "Your role or job", "Product manager")
    field("company", "Your team or company", "Acme, Platform team")
    field("work", "What you work on (in your own words)", "The checkout redesign, hiring two engineers, weekly "
          "customer calls...", height=64.0)
    y -= 28
    view.addSubview_(label("What do you want help with?", x, y + 4, fw, 16, 11, bold=True))
    boxes = {}
    for key, title in prof.HELP_CHOICES:
        y -= 22
        b = AppKit.NSButton.checkboxWithTitle_target_action_(title, None, None)
        b.setFrame_(AppKit.NSMakeRect(x, y, fw, 20))
        b.setState_(1 if key in values["help"] else 0)
        view.addSubview_(b)
        boxes[key] = b
    y -= 34
    view.addSubview_(label("Tips for your next call", x, y + 4, fw, 16, 11, bold=True))
    y -= 70
    tips_box = AppKit.NSTextField.wrappingLabelWithString_(tips_text)
    tips_box.setFrame_(AppKit.NSMakeRect(x, y, fw, 68))
    tips_box.setFont_(AppKit.NSFont.systemFontOfSize_(11))
    tips_box.setTextColor_(AppKit.NSColor.secondaryLabelColor())
    view.addSubview_(tips_box)
    note = label("", x, 52, fw, 16, 11, dim=True)
    view.addSubview_(note)

    def collect() -> dict:
        data = {k: str(f.stringValue()) for k, f in fields.items()}
        data["help"] = [k for k, b in boxes.items() if b.state()]
        return data

    def save() -> None:
        data = collect()
        if not data["name"].strip():
            note.setStringValue_("Please type your name so Copilot knows who is being asked.")
            return
        note.setStringValue_("Saving...")
        text = submit(data, start_after)
        on_done(text)

    target = Target.alloc().init()
    target.owner = {"save": save}
    _KEEP.append(target)                                         # the window's delegate is not retained
    window.setDelegate_(target)
    ok = AppKit.NSButton.buttonWithTitle_target_action_("Save and start Copilot" if start_after else "Save", target,
                                                        "save:")
    ok.setFrame_(AppKit.NSMakeRect(W - 24 - 190, 14, 190, 28))
    ok.setKeyEquivalent_("\r")
    cancel = AppKit.NSButton.buttonWithTitle_target_action_("Cancel", target, "cancel:")
    cancel.setFrame_(AppKit.NSMakeRect(W - 24 - 190 - 90, 14, 80, 28))
    view.addSubview_(ok)
    view.addSubview_(cancel)
    window.center()
    return window


def run(start_after: bool = False) -> int:
    lock = _Lock()
    if not lock.take():
        print("  [copilot] setup window is already open", flush=True)
        return 0
    import AppKit
    from PyObjCTools import AppHelper

    from mint.core import prefs
    values = initial_values(prof.load(), str(prefs.get("user_name") or ""), prefs.get("copilot_names") or [])
    try:
        tips_text = "\n".join("• " + t for t in _event_tips(values))
    except Exception:
        tips_text = "• Expect a question or two about your own work: status, blockers, what is next."
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)

    def done(note) -> None:
        if note:
            with contextlib.suppress(Exception):
                from mint.tools import everyday
                everyday.notify("Mint Copilot", note)
        AppHelper.callAfter(AppHelper.stopEventLoop)

    window = build_window(values, start_after, tips_text, done)
    window.makeKeyAndOrderFront_(None)
    app.activateIgnoringOtherApps_(True)
    AppHelper.runEventLoop(installInterrupt=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    return run(start_after="--start" in args)


if __name__ == "__main__":
    sys.exit(main())
