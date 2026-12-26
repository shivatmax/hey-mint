# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What is next in Calendar."""

import datetime as dt

from mint.widgets import kit


def _hm(when) -> str:
    return f"{when:%H:%M}"


class Calendar(kit.Widget):
    id, title, symbol, tint = "calendar", "Next events", "calendar", "red"
    about = "What is next in your calendar."
    group = "Work"
    sizes = ("2x1", "2x2", "1x2", "3x1")
    every = 30.0
    options = (kit.choice("days", "Look ahead", ((1, "Today"), (2, "Until tomorrow"), (7, "A week")), 2),
               kit.switch("all_day", "All-day events too", False))

    def allowed(self):
        from mint.ui import notch_calendar
        return notch_calendar.available()

    def read(self, chosen):
        from mint.ui import notch_calendar
        if not notch_calendar.available():
            return {"allowed": False}
        now, seen, events = dt.datetime.now(), set(), []
        for day, rows in sorted(notch_calendar.fetch(now.date(), chosen["days"]).items()):
            for row in rows:
                key = (row["id"], row["start"])
                if row["end"] <= now or key in seen or row["all_day"] and not chosen["all_day"]:
                    continue
                seen.add(key)
                events.append({"id": row["id"], "title": row["title"], "start": row["start"], "end": row["end"],
                               "all_day": row["all_day"], "tint": "#%02x%02x%02x" % tuple(
                                   max(0, min(255, round(c * 255))) for c in row["rgb"])})
        return {"allowed": True, "events": events[:12], "now": now}

    def sample(self):
        now = dt.datetime(2026, 9, 9, 9, 41)
        return {"allowed": True, "now": now, "events": [
            {"id": "1", "title": "Design review", "start": now.replace(hour=10, minute=0), "end": now.replace(hour=10, minute=45),
             "all_day": False, "tint": "#ff6b61"},
            {"id": "2", "title": "Lunch with Alex", "start": now.replace(hour=12, minute=30), "end": now.replace(hour=13, minute=30),
             "all_day": False, "tint": "#59a6ff"},
            {"id": "3", "title": "Call the plumber", "start": now.replace(hour=16, minute=0), "end": now.replace(hour=16, minute=15),
             "all_day": False, "tint": "#4dd17b"}]}

    def card(self, state, size, chosen):
        if not state:
            return kit.text("Looking…", "s", dim=True)
        if not state["allowed"]:
            return kit.message("Mint can’t see your calendar yet.", "Allow", "allow")
        now = state["now"]

        def when(event) -> str:
            days = (event["start"].date() - now.date()).days
            day = "" if days <= 0 else "Tomorrow" if days == 1 else f"{event['start']:%A}"
            time = "all day" if event["all_day"] else "now" if event["start"] <= now else _hm(event["start"])
            return f"{day} {time}".strip()

        def under(event) -> str:
            if event["all_day"]:
                return when(event).capitalize()
            end = _hm(event["end"])
            if (event["end"] - dt.timedelta(seconds=1)).date() > max(now, event["start"]).date():      # (it ends on another day)
                far = (event["end"].date() - now.date()).days > 6
                end = f"{event['end'].day} {event['end']:%b} {end}" if far else f"{event['end']:%A} {end}"
            wait = (event["start"] - now).total_seconds() / 60
            if wait <= 0:
                return f"Until {end}"
            soon = f"In {max(1, round(wait))} min" if wait < 60 else when(event)
            return f"{soon}, until {end}"
        lines = [kit.line(e["title"], under(e), "show", f"{e['id']} {e['start']:%Y-%m-%dT%H:%M}", symbol="circle.fill", tint=e["tint"]) for e in state["events"]]
        return kit.listing(*lines, empty="Nothing planned. Enjoy it." if chosen["days"] < 7 else "Nothing planned this week.")

    def do(self, action, value, chosen):
        if action == "allow":
            return kit.allow("calendar")
        from mint.ui import notch_calendar
        ident, _, start = str(value).rpartition(" ")            # (a meeting that repeats has the same id every time)
        rows = [r for day in notch_calendar.fetch(dt.date.today(), 7).values() for r in day
                if r["id"] == ident and f"{r['start']:%Y-%m-%dT%H:%M}" == start]
        if not rows:
            return "That event isn’t there any more."
        notch_calendar.open_event(rows[0])


WIDGET = Calendar()
