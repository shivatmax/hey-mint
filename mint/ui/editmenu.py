# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A hidden Edit menu, so ⌘V, ⌘C, ⌘X, ⌘A and ⌘Z work in Mint's text fields (Settings, key prompts, the chat, the clipboard
window's search box, File Actions' text box). An accessory app shows no menu bar, but macOS still routes those keys through
the main menu - without one, pasting an API key into Settings did nothing. Light (AppKit and pasteable only): the full Mint
and Mint Lite both call install()."""

from __future__ import annotations

import AppKit


def install(app) -> None:
    main = AppKit.NSMenu.alloc().init()
    for title, items in (("Mint", []),
                         ("Edit", [("Undo", "undo:", "z"), ("Redo", "redo:", "Z"), None, ("Cut", "cut:", "x"),
                                   ("Copy", "copy:", "c"), ("Paste", "paste:", "v"),
                                   ("Select All", "selectAll:", "a")])):
        holder = AppKit.NSMenuItem.alloc().init()
        menu = AppKit.NSMenu.alloc().initWithTitle_(title)
        for item in items:
            if item is None:
                menu.addItem_(AppKit.NSMenuItem.separatorItem())
                continue
            words, action, key = item
            menu.addItemWithTitle_action_keyEquivalent_(words, action, key)
        holder.setSubmenu_(menu)
        main.addItem_(holder)
    app.setMainMenu_(main)
    from mint.ui import pasteable
    pasteable.install()                   # and the keys themselves, should the menu ever be missing
