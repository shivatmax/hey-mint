# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What a drop is made of: import this and nothing else of the notch.

A drop is something that can be done with files dragged to the notch. It says which choices it has for these files, each one a tile
in the notch, and does what was picked. README.md in this folder is the guide.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Choice:
    """One tile."""
    key: str                        # comes back in do()
    label: str                      # a word or two, under the picture
    symbol: str                     # an SF Symbol
    tint: str = "mint"              # one of mint.widgets.kit.TINTS


class Drop:
    id = ""                         # the folder's name
    title = ""                      # in Settings
    about = ""                      # one line, in Settings
    order = 50                      # lower: nearer to the start

    def choices(self, paths: list[str]) -> list[Choice]:
        """The tiles for these files, the most useful first; [] when there is nothing to do with them. Main thread, while the person
        drags: look at names and sizes, never open a file here or ask the internet."""
        return []

    def do(self, key: str, paths: list[str], point) -> None:
        """The files were let go on the tile `key`, at `point` on the screen. Main thread: long work goes on a thread of its own."""
        raise NotImplementedError
