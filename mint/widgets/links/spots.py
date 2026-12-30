# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Quick links as data: what one is, and which of them show at a given time. No AppKit, no reading, no opening.

    {"id": "a1b2c3d4", "title": "Standup", "kind": "link", "what": "https://meet.example.com/abc",
     "in": "com.google.Chrome", "account": "Work", "nth": 0, "private": False,      where it opens
     "menu": ["File", "New Note"],                                                   an app: what to pick from its menus
     "symbol": "video.fill", "tint": "green",                                        how it looks ("" = by itself)
     "when": {"kind": "hours", "from": "09:00", "to": "12:00", "days": [0, 1, 2, 3, 4]}}

`when` is in mint/widgets/hours.py, whose rules are here as well.
"""

from __future__ import annotations

import datetime as dt
import re
import secrets

from mint.widgets import hours
from mint.widgets.hours import (ALL_DAYS, DAY, _say_time, clean_when, coming, day_word, days_words, over, spans, timed, until_words,  # noqa: F401
                                when_words, window)

KINDS = ("link", "app", "file", "ask", "shortcut")
MOST = 40
WORDS = {"title": 200, "what": 8000, "in": 160, "account": 120, "symbol": 60, "tint": 12}
_ID = re.compile(r"[a-z0-9]{1,16}")


def clean(one) -> dict | None:
    """A quick link as it should be, whatever was stored; None when it isn't one at all."""
    if not isinstance(one, dict) or one.get("kind") not in KINDS or not isinstance(one.get("what"), str):
        return None
    out = {key: one[key][:most] if isinstance(one.get(key), str) else "" for key, most in WORDS.items()}
    ident, nth, menu = one.get("id"), one.get("nth"), one.get("menu")
    menu = [part[:200] for part in menu if isinstance(part, str) and part][:6] if isinstance(menu, list) else []
    return {"id": ident if isinstance(ident, str) and _ID.fullmatch(ident) else new_id(), "kind": one["kind"], **out,
            "nth": nth if isinstance(nth, int) and not isinstance(nth, bool) and 0 <= nth < 50 else 0, "private": one.get("private") is True,
            "menu": menu, "when": clean_when(one.get("when"))}


def clean_all(value) -> list[dict]:
    out, seen = [], set()
    for one in value if isinstance(value, list) else []:
        good = clean(one)
        if good is None:
            continue
        if good["id"] in seen:
            good["id"] = new_id()
        seen.add(good["id"])
        out.append(good)
        if len(out) == MOST:
            break
    return out


def new_id() -> str:
    return secrets.token_hex(4)


# --- when ----------------------------------------------------------------------------------------------------------------

def away(one: dict, now: dt.datetime, hidden: dict) -> bool:
    """Did the user hide it, and does that still hold? hidden: {id: seconds since 1970}."""
    until = hidden.get(one["id"])
    return isinstance(until, (int, float)) and now.timestamp() < until


def hide_until(one: dict, now: dt.datetime) -> float:
    """"Hide it for today" at this moment: until its hours are over, else until midnight."""
    on = window(one, now)
    midnight = dt.datetime.combine(now.date() + DAY, dt.time())
    return (on[1] if on is not None and on[1] is not None and one["when"]["kind"] in ("hours", "day") else midnight).timestamp()


def showing(links: list[dict], now: dt.datetime, hidden: dict | None = None) -> list[dict]:
    return [one for one in links if window(one, now) is not None and not away(one, now, hidden or {})]


def fit(links: list[dict], room: int) -> list[dict]:
    """As many as there is room for, in the user's order. When not all fit, those with a time of their own come first:
    that is what a time is for."""
    if len(links) <= room:
        return links
    first = [one for one in links if timed(one)] + [one for one in links if not timed(one)]
    kept = {one["id"] for one in first[:room]}
    return [one for one in links if one["id"] in kept]


def next_up(links: list[dict], now: dt.datetime) -> tuple[dict, dt.datetime] | None:
    """The link that comes next, and when."""
    found = [(at, n) for n, one in enumerate(links) if window(one, now) is None and (at := coming(one, now)) is not None]
    return (links[min(found)[1]], min(found)[0]) if found else None


# --- said ------------------------------------------------------------------------------------------------------------------

def status_words(one: dict, now: dt.datetime, hidden: dict | None = None, say=_say_time) -> str:
    """hours.status_words, for a link that may be hidden."""
    if away(one, now, hidden or {}):
        return f"Hidden until {say(dt.datetime.fromtimestamp(hidden[one['id']]))}."
    return hours.status_words(one, now, say)
