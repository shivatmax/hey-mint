# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""How busy the Mac is: processor, memory and disk."""

from mint.widgets import kit
from mint.widgets.system import load


class System(kit.Widget):
    id, title, symbol, tint = "system", "How busy it is", "gauge.with.dots.needle.33percent", "teal"
    about = "Processor, memory and disk at a glance."
    group = "Mac"
    sizes = ("2x1", "1x1", "3x1")
    every = 2.0

    def read(self, chosen):
        return {"cpu": load.cpu(), "memory": load.memory(), "disk": load.disk()}

    def sample(self):
        return {"cpu": 0.18, "memory": 0.62, "disk": 0.47}

    def card(self, state, size, chosen):
        shown = (("cpu", "Processor", "teal"), ("memory", "Memory", "purple"), ("disk", "Disk", "blue"))

        def tint(part, usual) -> str:
            return "red" if (part or 0) > 0.92 else usual
        if size.w == 1:
            return kit.column(*(kit.row(kit.text(name, "s", dim=True), kit.space(), kit.text(f"{state.get(key) or 0:.0%}", "s", bold=True,
                                        tint=tint(state.get(key), ""))) for key, name, _ in shown), gap=2)
        if size.w == 2:
            return kit.grid(*(kit.column(kit.ring(state.get(key) or 0, "", tint(state.get(key), usual)),
                                         kit.text(f"{name} {state.get(key) or 0:.0%}", "s", dim=True, align="center"), gap=3)
                              for key, name, usual in shown), cols=3, gap=4)
        return kit.grid(*(kit.row(kit.ring(state.get(key) or 0, f"{(state.get(key) or 0) * 100:.0f}", tint(state.get(key), usual)),
                                  kit.text(name, "s", dim=True), gap=6) for key, name, usual in shown), cols=3, gap=4)


WIDGET = System()
