# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The week and the day's events: the calendar that Home comes with (ui/notch_calendar.py), as a widget."""

import datetime as dt

from mint.widgets import kit


class Week(kit.Widget):
    id, title, symbol, tint = "week", "Your week", "calendar.day.timeline.left", "red"
    about = "The days of your week, and what is on under them."
    group = "Work"
    sizes = ("2x2", "1x2", "2x3", "1x3", "3x2")
    every = 30.0                                        # (only whether Mint may see the calendar: the view reads its events itself)

    def allowed(self):
        from mint.ui import notch_calendar
        return notch_calendar.available()

    def view(self, w, h):
        from mint.ui import notch_calendar
        return notch_calendar.make(w, h) if h > 1.5 * notch_calendar.HEADER else None          # (one row, from a shared board: only the days)

    def read(self, chosen):
        return {"allowed": self.allowed(), "today": dt.date.today()}

    def sample(self):
        return {"allowed": True, "today": dt.date(2026, 9, 9), "events": [
            ("Design review", "10:00 – 10:45", "#ff6b61"), ("Lunch with Alex", "12:30 – 13:30", "#59a6ff"),
            ("Call the plumber", "16:00 – 16:15", "#4dd17b")]}

    def card(self, state, size, chosen):
        """Without the calendar itself: a picture of it for the gallery, or how to allow it."""
        if state.get("allowed") is False:
            return kit.message("Mint can’t see your calendar yet.", "Allow", "allow")
        if "today" not in state:
            return kit.text("Looking…", "s", dim=True)
        today, days = state["today"], []
        for n in range(-2, 3 if size.w == 1 else 5):
            day = today + dt.timedelta(days=n)
            on = day == today
            number = kit.text(str(day.day), "m" if on else "s", bold=on, tint="mint" if on else "", align="center")
            days.append(kit.column(kit.text(f"{day:%a}"[:1], "s", dim=True, align="center"), number, gap=2))
        week = kit.grid(*days, cols=len(days))
        if size.h == 1:
            return week
        return kit.column(week, kit.listing(*(kit.line(title, when, symbol="circle.fill", tint=tint) for title, when, tint in state.get("events", ()))), gap=8)

    def do(self, action, value, chosen):
        return kit.allow("calendar") if action == "allow" else None


WIDGET = Week()
