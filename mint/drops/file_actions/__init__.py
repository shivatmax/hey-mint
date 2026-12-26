# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The actions of the File actions wheel for these files: the ones the person chose in its settings, in their order."""

from mint.drops.kit import Choice, Drop

TINTS = {"Convert to": "blue", "Make smaller": "mint", "Pages": "orange", "Edit": "purple", "Smart": "pink", "Files": "amber"}


def _items(paths) -> list:
    from mint.tools import file_ops
    if not file_ops.enabled() or len(paths) > file_ops.MAX_FILES:       # (more than one job takes: never do only some of them)
        return []
    files, _ = file_ops.clean_paths(paths)
    return [w for w in file_ops.wheel_ops(files, asks=False) if w.op] if files else []


class FileActions(Drop):
    id, title, order = "file_actions", "File actions", 20
    about = "Make smaller, convert, zip and more: what your File actions wheel has for these files."

    def choices(self, paths):
        return [Choice(w.key, w.label, w.symbol, TINTS.get(w.group, "mint")) for w in _items(paths)]

    def do(self, key, paths, point):
        from mint.tools import file_ops
        from mint.ui import file_wheel
        item = next((w for w in _items(paths) if w.key == key), None)
        if item is not None:
            file_wheel.wheel.do(item, file_ops.clean_paths(paths)[0], point)


DROP = FileActions()
