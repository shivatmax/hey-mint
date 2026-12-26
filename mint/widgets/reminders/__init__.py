# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The next things in Reminders, to tick off."""

import datetime as dt

from mint.widgets import kit


class Reminders(kit.Widget):
    id, title, symbol, tint = "reminders", "Reminders", "checklist", "orange"
    about = "The next things to do, to tick off right here."
    group = "Work"
    sizes = ("2x1", "2x2", "1x2")
    every = 30.0
    options = (kit.switch("dated", "Only the ones with a date", False),)

    def allowed(self):
        from mint.core import permissions
        return permissions.status("reminders") == "allowed"

    def read(self, chosen):
        from mint.core import permissions
        if permissions.status("reminders") != "allowed":
            return {"allowed": False}
        from mint.tools import apple_apps
        store, problem = apple_apps._reminder_store()
        if problem:
            return {"allowed": False}
        items = []
        try:
            found = apple_apps._open_items(store, None, sure=True)
        except TimeoutError:
            return {"allowed": True, "late": True}
        for item in found:
            due, date_only = apple_apps._due(item)
            if due is None and chosen["dated"]:
                continue
            items.append({"id": str(item.calendarItemIdentifier()), "title": str(item.title() or ""), "due": due,
                          "date_only": date_only})
        items.sort(key=lambda i: (i["due"] is None, i["due"] or dt.datetime.max, i["title"].lower()))
        return {"allowed": True, "items": items[:12], "now": dt.datetime.now()}

    def sample(self):
        now = dt.datetime(2026, 9, 9, 9, 41)
        return {"allowed": True, "now": now, "items": [
            {"id": "1", "title": "Water the plants", "due": now.replace(hour=0, minute=0), "date_only": True},
            {"id": "2", "title": "Send the photos to Alex", "due": now.replace(hour=18, minute=0), "date_only": False},
            {"id": "3", "title": "Buy a birthday card", "due": None, "date_only": False}]}

    def card(self, state, size, chosen):
        if not state:
            return kit.text("Looking…", "s", dim=True)
        if not state["allowed"]:
            return kit.message("Mint can’t see your reminders yet.", "Allow", "allow")
        if state.get("late"):
            return kit.message("Reminders doesn’t answer.")
        now = state["now"]

        def when(item) -> str:
            due = item["due"]
            if due is None:
                return ""
            days = (due.date() - now.date()).days
            if days < 0 or days == 0 and not item["date_only"] and due < now:
                return "late"
            day = "today" if days == 0 else "tomorrow" if days == 1 else f"{due:%a}" if days < 7 else f"{due.day} {due:%b}"
            return f"{due:%H:%M}" if days == 0 and not item["date_only"] else day
        return kit.listing(*(kit.line(i["title"], do="tick", value=i["id"], tick=False, side=when(i),
                                      tint="red" if when(i) == "late" else "") for i in state["items"]), empty="All done.")

    def do(self, action, value, chosen):
        if action == "allow":
            return kit.allow("reminders")
        from mint.tools import apple_apps
        store, problem = apple_apps._reminder_store()
        item = store.calendarItemWithIdentifier_(value) if store is not None else None
        if item is None:
            return problem or "That reminder isn’t there any more."
        before = apple_apps._reminder_snapshot(item)
        item.setCompleted_(True)
        return kit.went_wrong(apple_apps._save_reminder(store, item, before, f"ticking off '{before['title']}'"))


WIDGET = Reminders()
