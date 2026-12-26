# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The Copilot setup window: a small normal window that asks, in plain words, who you are on calls.

    [icon] Tell Copilot who you are
    Your name / Nicknames / Your role or job / Your team or company / What you work on
    What do you want help with?   [x] answers  [x] quick facts from my apps  [x] reminders of what was said
    Tips for your next call       (a tinted box with 2-3 short lines)
                                                              [Cancel]  [Save]

It opens the first time Copilot is turned on (the pill, the voice tool or the Settings switch) WITHOUT holding Copilot
back: Copilot is already running with what Mint knows (your name from Settings > You) and picks the profile up as soon
as you save. It also opens from Settings > Mint apps > Meetings > Edit Copilot profile.... It runs as its own small process
(`python -m mint.ui.copilot_setup`), so any caller can open it from any thread, and exits when closed. Asking again
while it is open only brings it to the front (one distributed notification, no polling). The window is excluded from
screen sharing. What is saved is decided by `mint.tools.copilot_profile`; `submit()` here is the pure part.
The layout is worked out first (`layout_rows`, pure): every block has its own height, the window is exactly as tall as
the blocks need, and the buttons and the note are placed from the bottom, so nothing can overlap.
"""

from __future__ import annotations

import contextlib
import fcntl
import logging
import os
import sys

import AppKit

from mint.tools import copilot_profile as prof

log = logging.getLogger("mint.ui.copilot_setup")

LOCK_NAME = "copilot-setup.lock"
FRONT = "ai.heymint.copilot.setup.front"
W = 480.0
MARGIN = 24.0
FIELD_H = 24.0
WORK_H = 56.0
MINT = (0.36, 0.91, 0.69)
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


def submit(values: dict, save=None) -> str:
    """Save the form. -> the note to show. A name is the one thing required: without it Copilot cannot tell who is being
    asked. Copilot (already running, or started later) reads the saved profile by itself."""
    if not str(values.get("name") or "").strip():
        return "Please type your name so Copilot knows who is being asked."
    (save or prof.save)(values)
    return "Saved. Copilot uses it from the next question."


def layout_rows(tips_height: float) -> tuple[list[tuple[str, float]], float]:
    """The window's blocks top to bottom as (name, height) and the total height. Gaps are part of the heights, the footer
    (note + buttons) is the last block, so the sum is the window height. Pure."""
    rows = [("header", 76.0)]
    rows += [(k, 20.0 + FIELD_H + 12.0) for k in ("name", "nicknames", "role", "company")]
    rows.append(("work", 20.0 + WORK_H + 12.0))
    rows.append(("help", 20.0 + 24.0 * len(prof.HELP_CHOICES) + 14.0))
    rows.append(("tips", 20.0 + tips_height + 14.0))
    rows.append(("footer", 62.0))
    return rows, sum(h for _n, h in rows)


class CopilotSetupTarget(AppKit.NSObject):
    """Buttons, the window's close, and the "come to the front" notification."""

    def save_(self, _sender):
        self.on_save()

    def cancel_(self, _sender):
        self.on_done(None)

    def windowWillClose_(self, _note):                          # the red button
        self.on_done(None)

    def front_(self, _note):
        self.window.makeKeyAndOrderFront_(None)
        AppKit.NSApp.activateIgnoringOtherApps_(True)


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
    """Tips for the call that is on now or about to start. Calendar is read only if access was already given (the check
    is `meeting_context._fetch_raw`, which looks at the authorization status first and never asks), else general tips."""
    from mint.tools import copilot
    info = copilot.meeting_info()
    return prof.tips(profile, info["title"], info["attendees"])


def _label(text, x, y, w, h, size=12.0, bold=False, dim=False):
    f = AppKit.NSTextField.labelWithString_(text)
    f.setFrame_(AppKit.NSMakeRect(x, y, w, h))
    f.setFont_(AppKit.NSFont.boldSystemFontOfSize_(size) if bold else AppKit.NSFont.systemFontOfSize_(size))
    f.setTextColor_(AppKit.NSColor.secondaryLabelColor() if dim else AppKit.NSColor.labelColor())
    return f


def _mint(alpha: float):
    return AppKit.NSColor.colorWithRed_green_blue_alpha_(MINT[0], MINT[1], MINT[2], alpha)


def _tips_label(text: str, width: float):
    box = AppKit.NSTextField.wrappingLabelWithString_(text)
    style = AppKit.NSMutableParagraphStyle.alloc().init()
    style.setHeadIndent_(10.0)                                   # a bullet's second line lines up with its first
    style.setParagraphSpacing_(3.0)
    box.setAttributedStringValue_(AppKit.NSAttributedString.alloc().initWithString_attributes_(text, {
        AppKit.NSFontAttributeName: AppKit.NSFont.systemFontOfSize_(11.5),
        AppKit.NSForegroundColorAttributeName: AppKit.NSColor.labelColor(),
        AppKit.NSParagraphStyleAttributeName: style}))
    box.setPreferredMaxLayoutWidth_(width)
    box.setFrameSize_(AppKit.NSMakeSize(width, 10))
    height = float(box.sizeThatFits_(AppKit.NSMakeSize(width, 10000)).height)
    box.setFrameSize_(AppKit.NSMakeSize(width, height))
    return box, height


def build_window(values: dict, tips_text: str, on_done, appearance: str = ""):
    """The window and its controls (main thread). `on_done(note)` is called after Save (note = what happened) and with
    None on Cancel / close. `appearance` "light" / "dark" forces one (the renders); empty follows the system."""
    inner = W - 2 * MARGIN
    tips_label, tips_h = _tips_label(tips_text, inner - 28)
    box_h = tips_h + 24
    rows, total = layout_rows(box_h)
    window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        AppKit.NSMakeRect(0, 0, W, total),
        AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable, AppKit.NSBackingStoreBuffered, False)
    window.setTitle_("Copilot: about you")
    window.setReleasedWhenClosed_(False)
    window.setSharingType_(AppKit.NSWindowSharingNone)
    if appearance:
        window.setAppearance_(AppKit.NSAppearance.appearanceNamed_(
            AppKit.NSAppearanceNameDarkAqua if appearance == "dark" else AppKit.NSAppearanceNameAqua))
    view = window.contentView()
    fields: dict = {}
    boxes: dict = {}
    top = 0.0
    for name, height in rows:
        y = total - top - height                                  # the block's bottom edge (AppKit counts from below)
        top += height
        if name == "header":
            chip = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(MARGIN, y + 20, 40, 40))
            chip.setWantsLayer_(True)
            chip.layer().setCornerRadius_(11)
            chip.layer().setBackgroundColor_(_mint(0.2).CGColor())
            symbol = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_("sparkles", "Copilot")
            if symbol is not None:
                icon = AppKit.NSImageView.imageViewWithImage_(symbol)
                icon.setFrame_(AppKit.NSMakeRect(8, 8, 24, 24))
                icon.setContentTintColor_(AppKit.NSColor.colorWithRed_green_blue_alpha_(0.12, 0.62, 0.42, 1.0))
                chip.addSubview_(icon)
            view.addSubview_(chip)
            view.addSubview_(_label("Tell Copilot who you are", MARGIN + 52, y + 38, inner - 52, 22, 16, bold=True))
            view.addSubview_(_label("Helps Copilot know who is being asked. Stays on this Mac.",
                                    MARGIN + 52, y + 20, inner - 52, 16, 11.5, dim=True))
        elif name in ("name", "nicknames", "role", "company", "work"):
            title, placeholder = {
                "name": ("Your name", "Alex Rivera"),
                "nicknames": ("Nicknames people use for you (optional)", "Lex, A"),
                "role": ("Your role or job", "Product manager"),
                "company": ("Your team or company", "Acme, Platform team"),
                "work": ("What you work on, in your own words",
                         "The checkout redesign, hiring two engineers, weekly customer calls...")}[name]
            fh = WORK_H if name == "work" else FIELD_H
            view.addSubview_(_label(title, MARGIN, y + height - 18, inner, 16, 11, bold=True))
            f = AppKit.NSTextField.alloc().initWithFrame_(AppKit.NSMakeRect(MARGIN, y + 12, inner, fh))
            f.setPlaceholderString_(placeholder)
            f.setStringValue_(values.get(name, ""))
            if name == "work":
                f.setUsesSingleLineMode_(False)
                f.cell().setWraps_(True)
                f.cell().setScrollable_(False)
            view.addSubview_(f)
            fields[name] = f
        elif name == "help":
            view.addSubview_(_label("What do you want help with?", MARGIN, y + height - 18, inner, 16, 11, bold=True))
            for i, (key, title) in enumerate(prof.HELP_CHOICES):
                b = AppKit.NSButton.checkboxWithTitle_target_action_(title, None, None)
                b.setFrame_(AppKit.NSMakeRect(MARGIN, y + 14 + 24 * (len(prof.HELP_CHOICES) - 1 - i), inner, 20))
                b.setState_(1 if key in values["help"] else 0)
                view.addSubview_(b)
                boxes[key] = b
        elif name == "tips":
            view.addSubview_(_label("Tips for your next call", MARGIN, y + height - 18, inner, 16, 11, bold=True))
            tint = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(MARGIN, y + 14, inner, box_h))
            tint.setWantsLayer_(True)
            tint.layer().setCornerRadius_(10)
            tint.layer().setBackgroundColor_(_mint(0.13).CGColor())
            tint.layer().setBorderColor_(_mint(0.4).CGColor())
            tint.layer().setBorderWidth_(0.5)
            tips_label.setFrameOrigin_(AppKit.NSMakePoint(14, 12))
            tint.addSubview_(tips_label)
            view.addSubview_(tint)
        elif name == "footer":
            note = _label("", MARGIN, y + 40, inner, 16, 11, dim=True)
            view.addSubview_(note)
            target = CopilotSetupTarget.alloc().init()
            _KEEP.append(target)                                  # the window's delegate is not retained
            target.window, target.on_done = window, on_done

            def save(_note=note) -> None:
                data = {k: str(f.stringValue()) for k, f in fields.items()}
                data["help"] = [k for k, b in boxes.items() if b.state()]
                if not data["name"].strip():
                    _note.setStringValue_("Please type your name so Copilot knows who is being asked.")
                    return
                on_done(submit(data))
            target.on_save = save
            window.setDelegate_(target)
            ok = AppKit.NSButton.buttonWithTitle_target_action_("Save", target, "save:")
            ok.setFrame_(AppKit.NSMakeRect(W - MARGIN - 96, y + 8, 96, 28))
            ok.setKeyEquivalent_("\r")
            cancel = AppKit.NSButton.buttonWithTitle_target_action_("Cancel", target, "cancel:")
            cancel.setFrame_(AppKit.NSMakeRect(W - MARGIN - 96 - 8 - 84, y + 8, 84, 28))
            view.addSubview_(ok)
            view.addSubview_(cancel)
    window.center()
    return window


def post_front() -> None:
    """Tell the open setup window to come to the front (it is already open: do not open a second one)."""
    with contextlib.suppress(Exception):
        AppKit.NSDistributedNotificationCenter.defaultCenter().postNotificationName_object_userInfo_deliverImmediately_(
            FRONT, None, None, True)


def run() -> int:
    lock = _Lock()
    if not lock.take():
        post_front()
        print("  [copilot] setup window is already open", flush=True)
        return 0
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

    window = build_window(values, tips_text, done)
    AppKit.NSDistributedNotificationCenter.defaultCenter().addObserver_selector_name_object_(
        _KEEP[-1], "front:", FRONT, None)
    window.makeKeyAndOrderFront_(None)
    app.activateIgnoringOtherApps_(True)
    AppHelper.runEventLoop(installInterrupt=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    return run()


if __name__ == "__main__":
    sys.exit(main())
