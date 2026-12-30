# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A focus timer: work, a break, work again."""

from mint.widgets import kit
from mint.widgets.timer import clock


class Timer(kit.Widget):
    id, title, symbol, tint = "timer", "Focus timer", "timer", "orange"
    about = "Work for a while, then take a break. It tells you when."
    sizes = ("2x1", "1x1", "0.5x1", "1x0.5", "0.5x0.5")
    every = 1.0
    options = (kit.choice("work", "Work for", ((15, "15 minutes"), (25, "25 minutes"), (45, "45 minutes"), (60, "An hour"),
                                               (90, "An hour and a half")), 25),
               kit.choice("rest", "Then a break of", ((5, "5 minutes"), (10, "10 minutes"), (15, "15 minutes")), 5))

    def read(self, chosen):
        return clock.now(chosen["work"], chosen["rest"])

    def sample(self):
        return {"rest": False, "running": True, "left": 1122.0, "whole": 1500.0}

    def card(self, state, size, chosen):
        if not state:
            state = {"rest": False, "running": False, "left": chosen["work"] * 60.0, "whole": chosen["work"] * 60.0}
        left = -(-state["left"] // 1)
        time = f"{int(left) // 60}:{int(left) % 60:02d}"
        tint = "green" if state["rest"] else "orange"
        if size.small:
            return kit.button("go_on", time, "pause.fill" if state["running"] else "cup.and.saucer.fill" if state["rest"] else "play.fill", tint=tint,
                              soft=True, on=state["running"], tip="Pause" if state["running"] else "Start")
        ring = kit.ring(state["left"] / state["whole"], tint=tint, symbol="cup.and.saucer.fill" if state["rest"] else "timer")
        words = kit.column(kit.text(time, "l", bold=True), kit.text("Break" if state["rest"] else "Focus", "s", dim=True), gap=0)
        go = kit.button("go_on", symbol="pause.fill" if state["running"] else "play.fill", on=state["running"], tint=tint,
                        tip="Pause" if state["running"] else "Start")
        if size.w == 1:
            return kit.row(words, kit.space(), go)
        return kit.row(ring, words, kit.space(), go, kit.button("other", symbol="forward.end.fill", plain=True,
                                                                tip="Back to work" if state["rest"] else "Take the break now"),
                       kit.button("again", symbol="arrow.counterclockwise", plain=True, tip="Start over"), gap=6)

    def do(self, action, value, chosen):
        {"go_on": clock.go_on, "other": clock.other, "again": clock.again}[action](chosen["work"], chosen["rest"])


WIDGET = Timer()
