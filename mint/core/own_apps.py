# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The Mint apps that come with Mint, as Settings ▸ Mint apps tells about them: each has a version and a "What's new" of its own,
like the ones that are downloaded (tools/mint_apps.py). Their code is part of Mint, so a new version arrives with an update of
Mint; core/parts.py knows which are installed and which are on.

Changed one? Raise its version here and say in `news` what is different, in the words of who uses it (newest first)."""

from __future__ import annotations

from dataclasses import dataclass


def data_words(key: str) -> str:
    """What the box in "Remove …?" says."""
    from mint.core import parts
    if key == "speech" and parts.on("meetings"):
        return "Also delete my past dictations (Mint Meetings still uses the voice model)"
    return APPS[key].data


@dataclass(frozen=True)
class OwnApp:
    name: str
    version: str
    features: tuple                       # for its page while it isn't installed: one line each
    news: tuple                           # what this version brought
    note: str = ""
    stays: str = ""                       # what is still there after Remove
    data: str = ""                        # what Remove can delete too ("" = nothing is asked)
    kind: str = ""                        # one of mint_apps.KINDS
    mac_app: str = ""                     # what its icon in Applications opens (app/lite_apps.py ▸ own): "notes", "files", "settings" (its page)


APPS = {
    "clipboard": OwnApp(
        "Mint Clipboard", "2.0.1",
        ("Everything you copied: text, pictures and files", "Pick one or several and paste them again",
         "Pins for what you use all the time"),
        ("A copied password that looks like one is hidden and never saved, like keys already were",
         "Choose how long copies are kept: from 1 day to 1 year, or until you delete them",
         "More clips, and a limit for how much space pictures take",
         "Leave out some apps, pictures or files, or pause it for a while",
         "Show only links, pictures or one app; right-click a clip for more",
         "Arrow keys and Return, and ⌘1 to ⌘9 paste at once"),
        "It is all kept on this Mac. Passwords and keys are never saved.",
        "Your pins stay on this Mac. So do your copies, for as long as you chose to keep them.", "Also delete my copies and pins", kind="files"),
    "speech": OwnApp(
        "Mint Dictation", "1.0.0",
        ("Hold a key and talk: it types where your cursor is", "Works offline with a free voice model"),
        ("An app of its own: you can remove it and add it again",),
        stays="Your past dictations and the voice model stay on this Mac.",
        data="Also delete my past dictations and the voice model", kind="voice", mac_app="settings"),
    "files": OwnApp(
        "Mint Files", "1.1.0",
        ("A wheel of quick actions for the files you picked", "Convert, shrink, merge, zip and more, on this Mac",
         "In Finder's right-click menu too"),
        ("Drag a file to the notch: AirDrop, make smaller, convert, copy the text or zip, next to the shelf",),
        stays="Your files aren't touched.", kind="files", mac_app="files"),
    "meetings": OwnApp(
        "Mint Meetings", "1.0.0",
        ("Notices your calls and offers to take notes", "Notes and action items after the call"),
        ("An app of its own: you can remove it and add it again",), stays="Your meeting notes stay in the Mint folder.",
        kind="voice", mac_app="notes"),
    "windows": OwnApp(
        "Mint Windows", "1.1.0",
        ("Halves, corners and thirds, with shortcuts or by dragging", "All windows of an app at once: a grid, side by side, or a stack",
         "A Windows tab in the open notch, and a Windows menu in the menu bar"),
        ("Drag a window to the notch: layouts open there, let go on one", "You choose which layouts show"),
        "It can take the place of Rectangle: your choices there come along.", kind="windows", mac_app="settings"),
    "switches": OwnApp(
        "Mint Switches", "1.0.0",
        ("Dark mode, keep awake, hidden files, the Dock, mute and more, one click away in the open notch",
         "You choose which switches show"),
        (), "The switches show in the notch, so Mint has to live there.", kind="mac", mac_app="settings"),
}
