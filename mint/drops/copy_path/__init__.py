# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Where the files are, as text on the clipboard: one path on each line."""

from mint.drops.kit import Choice, Drop


class CopyPath(Drop):
    id, title, order = "copy_path", "Copy path", 15                     # (next to AirDrop: always among the tiles that fit)
    about = "Where the files are, as text to paste."

    def choices(self, paths):
        return [Choice("copy", "Copy paths" if len(paths) > 1 else "Copy path", "link", "teal")]

    def do(self, key, paths, point):
        from mint.ui import notch_shelf
        return notch_shelf.copy_paths(paths)


DROP = CopyPath()
