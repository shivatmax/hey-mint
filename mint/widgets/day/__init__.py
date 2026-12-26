# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""How much of your day is behind you."""

import datetime as dt

from mint.widgets import kit

HOURS = tuple((h, f"{h:02d}:00") for h in range(24))


class Day(kit.Widget):
    id, title, symbol, tint = "day", "Day progress", "sun.horizon.fill", "amber"
    about = "How much of your day is behind you."
    sizes = ("2x1", "1x1", "3x1")
    every = 30.0
    options = (kit.choice("start", "My day starts at", HOURS, 9), kit.choice("end", "and ends at", HOURS, 18))

    def read(self, chosen):
        return {"at": dt.datetime.now().replace(microsecond=0)}

    def sample(self):
        return {"at": dt.datetime(2026, 9, 9, 14, 20)}

    @staticmethod
    def along(at, start: int, end: int) -> tuple[float, str]:
        """(0..1, "3 h 40 min left"). A day that ends before it starts goes past midnight."""
        now, first, last = at.hour * 60 + at.minute, start * 60, end * 60
        if last <= first:
            last += 24 * 60
            if now < last - 24 * 60:
                now += 24 * 60

        def words(minutes: int) -> str:
            hours, rest = divmod(minutes, 60)
            return " ".join(filter(None, (f"{hours} h" if hours else "", f"{rest} min" if rest or not hours else "")))
        if now < first:
            return 0.0, f"Starts in {words(first - now)}"
        if now >= last:
            return 1.0, "Done for today"
        return (now - first) / (last - first), f"{words(last - now)} left"

    def card(self, state, size, chosen):
        if not state:
            return kit.text("…", dim=True)
        part, words = self.along(state["at"], chosen["start"], chosen["end"])
        if size.w == 1:
            return kit.column(kit.text(f"{part:.0%}", "l", bold=True), kit.text(words, "s", dim=True), kit.bar(part, "amber"), gap=2)
        return kit.column(kit.row(kit.text(words, bold=True), kit.space(), kit.text(f"{part:.0%}", "s", dim=True)),
                          kit.bar(part, "amber"),
                          kit.row(kit.text(f"{chosen['start']:02d}:00", "s", dim=True), kit.space(),
                                  kit.text(f"{chosen['end']:02d}:00", "s", dim=True)), gap=5)


WIDGET = Day()
