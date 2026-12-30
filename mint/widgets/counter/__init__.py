# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Count something each day: glasses of water, breaks, pages."""

from mint.core import prefs
from mint.widgets import kit

KEPT = "notch_counts"                                   # {the widget's own id: [day, count]}


def _today() -> str:
    import datetime as dt
    return dt.date.today().isoformat()


class Counter(kit.Widget):
    id, title, symbol, tint = "counter", "Counter", "drop.fill", "teal"
    about = "Glasses of water, breaks, pages: starts at 0 every day."
    sizes = ("1x1", "2x1", "0.5x1", "1x0.5", "0.5x0.5")
    options = (kit.words("what", "What do you count?", "Water"),
               kit.choice("goal", "Goal for a day", ((0, "None"), *((n, str(n)) for n in (2, 3, 4, 5, 6, 8, 10, 12, 20))), 8),
               kit.choice("picture", "Picture", (("drop.fill", "Drop"), ("cup.and.saucer.fill", "Cup"), ("figure.walk", "Walk"),
                                                 ("book.fill", "Book"), ("pills.fill", "Pills"), ("star.fill", "Star")), "drop.fill"))
    every = 60.0                                        # (midnight)

    def read(self, chosen):
        kept = prefs.get(KEPT)
        day, count = (kept.get(chosen["_id"]) if isinstance(kept, dict) else None) or ("", 0)
        return {"count": count if day == _today() else 0}

    def sample(self):
        return {"count": 3}

    def card(self, state, size, chosen):
        count, goal = state.get("count", 0), chosen["goal"]
        if size.small:                                  # (one button: a click is one more)
            said, full = f"{count}" + (f" of {goal}" if goal and size.w >= 1 else f"/{goal}" if goal else ""), bool(goal) and count >= goal
            return kit.button("add", said, chosen["picture"], value=1, tint="teal", on=full, soft=not full, tip=f"{chosen['what'] or 'Count'}: one more")
        words = kit.column(kit.text(f"{count}" + (f" of {goal}" if goal else ""), "l", bold=True),
                           kit.text(chosen["what"] or "Count", "s", dim=True), gap=0)
        more = kit.button("add", symbol="plus", tip="One more", value=1, tint="teal", on=bool(goal) and count >= goal)
        if size.w == 1:
            return kit.row(words, kit.space(), more)
        ring = kit.ring(count / goal if goal else 1.0, tint="teal", symbol=chosen["picture"])
        return kit.row(ring, words, kit.space(), kit.button("add", symbol="minus", tip="One less", value=-1, plain=True), more, gap=8)

    def do(self, action, value, chosen):
        def add(kept):
            kept = dict(kept) if isinstance(kept, dict) else {}
            day, count = kept.get(chosen["_id"]) or ("", 0)
            kept = {key: one for key, one in kept.items() if one[0] == _today()}        # (yesterday's go)
            kept[chosen["_id"]] = [_today(), max(0, min(999, (count if day == _today() else 0) + int(value)))]
            return kept
        prefs.update(KEPT, add)


WIDGET = Counter()
