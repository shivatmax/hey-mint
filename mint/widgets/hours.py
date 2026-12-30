# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""When something shows in the notch: a widget (boards.turns), or one of the quick links (links/spots.py). Only rules and words.

Whatever has a time keeps it as `when`, one of
    {"kind": "always"}
    {"kind": "hours", "from", "to", "days"}         on these days (0 = Monday); 22:00 to 02:00 goes on into the next day
                                                    ("lent": True: the user didn't choose them, see studio_place.join)
    {"kind": "day", "from", "to", "date"}           once: "2026-09-09"
    {"kind": "until", "until", "since"}             for a while: seconds since 1970 (since: when it was chosen, 0 = not known)
and `one` below is anything with that in it. All times are this Mac's own.
"""

from __future__ import annotations

import datetime as dt
import re

_CLOCK = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
ALL_DAYS = [0, 1, 2, 3, 4, 5, 6]
DAY = dt.timedelta(days=1)
ALWAYS = {"kind": "always"}


def clean_when(when) -> dict:
    when = when if isinstance(when, dict) else {}
    kind = when.get("kind")
    if kind in ("hours", "day"):
        start, end = when.get("from"), when.get("to")
        out = {"kind": kind, "from": start if isinstance(start, str) and _CLOCK.fullmatch(start) else "09:00",
               "to": end if isinstance(end, str) and _CLOCK.fullmatch(end) else "17:00"}
        if kind == "day":
            try:
                date = dt.date.fromisoformat(when.get("date"))
            except (TypeError, ValueError):
                return {"kind": "always"}
            return {**out, "date": date.isoformat()} if 1970 < date.year < 2200 else {"kind": "always"}
        days = when.get("days")
        days = sorted({d for d in days if type(d) is int and 0 <= d <= 6}) if isinstance(days, list) else []
        return {**out, "days": days or list(ALL_DAYS), **({"lent": True} if when.get("lent") is True else {})}
    if kind == "until":
        until = when.get("until")
        if isinstance(until, (int, float)) and not isinstance(until, bool) and 0 <= until < 4e9:
            since = when.get("since")
            known = isinstance(since, (int, float)) and not isinstance(since, bool) and 0 <= since < until
            return {"kind": "until", "until": float(until), "since": float(since) if known else 0.0}
    return {"kind": "always"}


def _clock(words: str) -> dt.time:
    return dt.time(int(words[:2]), int(words[3:]))


def _times(when: dict, day: dt.date) -> tuple[dt.datetime, dt.datetime]:
    """When it begins and ends if it begins on this day. The same time twice is the whole day, from midnight."""
    start, end = _clock(when["from"]), _clock(when["to"])
    if start == end:
        return dt.datetime.combine(day, dt.time()), dt.datetime.combine(day + DAY, dt.time())
    return dt.datetime.combine(day, start), dt.datetime.combine(day + DAY if end < start else day, end)


def _begins(when: dict, first: dt.date, days: int):
    """Its (start, end) that begin on one of the `days` days from `first`."""
    for n in range(days):
        day = first + DAY * n
        if day.isoformat() == when["date"] if when["kind"] == "day" else day.weekday() in when["days"]:
            yield _times(when, day)


def timed(one: dict) -> bool:
    """Does it only show at some time?"""
    return one["when"]["kind"] != "always"


def window(one: dict, now: dt.datetime) -> tuple[dt.datetime | None, dt.datetime | None] | None:
    """(since when, until when) it shows, at this moment; None: it doesn't. (None, None): always."""
    when = one["when"]
    if when["kind"] == "always":
        return None, None
    if when["kind"] == "until":
        end = dt.datetime.fromtimestamp(when["until"])
        return (dt.datetime.fromtimestamp(when["since"]) if when["since"] else None, end) if now < end else None
    on = [(a, b) for a, b in _begins(when, now.date() - DAY, 2) if a <= now < b]
    return max(on, key=lambda one: one[1]) if on else None


def coming(one: dict, now: dt.datetime) -> dt.datetime | None:
    """When it shows next, if it doesn't now (None: it won't by itself)."""
    when = one["when"]
    if when["kind"] not in ("hours", "day"):
        return None
    if when["kind"] == "day":
        start = _times(when, dt.date.fromisoformat(when["date"]))[0]
        return start if start > now else None
    return next((a for a, _ in _begins(when, now.date(), 9) if a > now), None)


def over(one: dict, now: dt.datetime) -> bool:
    """Its time is up for good."""
    return timed(one) and window(one, now) is None and coming(one, now) is None


def spans(one: dict, day: dt.date) -> list[tuple[float, float]]:
    """When it shows on that day, as parts of it (0 to 1): for the line of the day. Always: nothing."""
    when, midnight = one["when"], dt.datetime.combine(day, dt.time())
    if when["kind"] in ("hours", "day"):
        found = list(_begins(when, day - DAY, 2))
    elif when["kind"] == "until":
        found = [(dt.datetime.min, dt.datetime.fromtimestamp(when["until"]))]
    else:
        return []

    def part(at: dt.datetime) -> float:
        return max(0.0, min(1.0, (max(at, midnight) - midnight) / DAY)) if at > midnight else 0.0
    return [(part(a), part(b)) for a, b in found if part(b) > part(a)]


# --- said ------------------------------------------------------------------------------------------------------------------

def _say_time(at: dt.datetime) -> str:
    return f"{at:%H:%M}"


def day_word(at: dt.datetime, now: dt.datetime) -> str:
    """"" today, "tomorrow", "Fri", or "9 Sep"."""
    apart = (at.date() - now.date()).days
    return "" if apart == 0 else "tomorrow" if apart == 1 else f"{at:%a}" if 0 < apart < 7 else f"{at.day} {at:%b}"


def until_words(end: dt.datetime, now: dt.datetime, say=_say_time) -> str:
    left = (end - now).total_seconds() / 60
    if left <= 10:
        return f"{max(1, round(left))} min left"
    day = day_word(end, now) if end - now > DAY else ""
    return f"until {day + ' ' if day else ''}{say(end)}"


def days_words(days: list[int]) -> str:
    names = [f"{dt.date(2024, 1, 1) + DAY * d:%a}" for d in range(7)]              # (1 January 2024 was a Monday)
    if len(days) == 7:
        return "every day"
    if days == [0, 1, 2, 3, 4]:
        return "weekdays"
    if days == [5, 6]:
        return "weekends"
    return ", ".join(names[d] for d in days)


def when_words(one: dict, now: dt.datetime, say=_say_time) -> str:
    """The rule itself: "9:00 – 12:00, weekdays"."""
    when = one["when"]
    if when["kind"] == "always":
        return "All the time"
    if when["kind"] == "until":
        end = dt.datetime.fromtimestamp(when["until"])
        if end <= now:
            return "Its time is up"
        said = until_words(end, now, say)
        return said[0].upper() + said[1:]
    start, end = _times(when, now.date())
    hours = "all day" if when["from"] == when["to"] else f"{say(start)} – {say(end)}"
    if when["kind"] == "day":
        date = dt.date.fromisoformat(when["date"])
        words = f"{date:%a} {date.day} {date:%b}, {hours}"
        return "Over: " + words if over(one, now) else words
    words = f"{hours}, {days_words(when['days'])}"
    return words[0].upper() + words[1:]


def status_words(one: dict, now: dt.datetime, say=_say_time) -> str:
    """What the user wants to know after setting a time: does it show now, else when."""
    on = window(one, now)
    if on is not None:
        return "Shows all the time." if on[1] is None else f"Shows now, {until_words(on[1], now, say)}."
    at = coming(one, now)
    if at is None:
        return "Its time is over: it doesn’t show any more."
    day = day_word(at, now)
    return f"Shows {day or 'today'} at {say(at)}."
