# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Put the window in front in its place with one click."""

from mint.widgets import kit


def _all():
    from mint.tools import windows
    return tuple((o.key, f"{o.title} ({o.group.lower()})" if windows.many(o.key) else o.title) for o in windows.LAYOUTS)


class Windows(kit.Widget):
    id, title, symbol, tint = "windows", "Window layouts", "rectangle.split.2x1.fill", "teal"
    about = "Halves, corners and more for the window in front."
    group = "Mac"
    sizes = ("2x1", "1x1", "2x2", "4x1")
    options = (kit.several("which", "Layouts", _all, ("left_half", "right_half", "maximize", "center", "top_left", "top_right",
                                                      "app_grid", "restore")),)

    def card(self, state, size, chosen):
        from mint.tools import windows
        keys = [k for k in chosen["which"] if k in windows.BY_KEY]
        if not keys:
            return kit.message("Pick your layouts.", "Choose", "go")
        return kit.grid(*(kit.button("lay", symbol=f"layout:{k}", value=k, tip=windows.title(k)) for k in keys))

    def do(self, action, value, chosen):
        from mint.tools import windows
        return kit.went_wrong(windows.do(value))


WIDGET = Windows()
