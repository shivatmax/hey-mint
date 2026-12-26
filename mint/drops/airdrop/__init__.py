# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Files let go here open the Mac's AirDrop window; the person picks the device there."""

from mint.drops.kit import Choice, Drop


class AirDrop(Drop):
    id, title, order = "airdrop", "AirDrop", 10
    about = "Send the files to a device nearby."

    def choices(self, paths):
        from mint.ui import notch_shelf
        return [Choice("send", "AirDrop", "dot.radiowaves.left.and.right", "blue")] if notch_shelf.can_airdrop(paths[:50]) else []

    def do(self, key, paths, point):
        from mint.ui import notch_shelf
        notch_shelf.airdrop(paths)


DROP = AirDrop()
