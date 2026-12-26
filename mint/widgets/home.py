# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The notch's Home as the user made it: what is beside Mint, and which round buttons are under it.

Mint itself (or the player, while music plays) stays at the top left. Beside it is the week, the battery, nothing, or widgets of
the user's: then Home is a board (boards.py) whose first two by two cells are Mint's.

    [Mint          ][calendar   ]
    [● ● ● ● ●     ][timer][sound]
    [system       ][ ... ]                it grows by what is on it, up to four rows

Three settings: "notch_home_side", "notch_home_buttons" and "notch_home" (cols, items). now() is all of it as one board, with
"side" and "buttons" beside its items; everything takes a board and returns a new one, only save() writes. No AppKit here.
"""

from __future__ import annotations

import copy

from mint.core import prefs
from mint.widgets import boards

ID, NAME = "home", "Home"
PREF, SIDE, ROUND = "notch_home", "notch_home_side", "notch_home_buttons"
COLS, MOST_ROWS = (3, 4), 4
MINT = frozenset((c, r) for c in range(2) for r in range(2))          # the cells that are Mint's
SIDES = (("calendar", "Your week"), ("battery", "Battery"), ("widgets", "Widgets you pick"), ("none", "Nothing"))
# (key, the button's symbol in notch.py, what it is). Stop isn't one of them: it shows whenever there is something to stop.
BUTTONS = (("mic", "mic.fill", "Microphone"), ("voice", "speaker.wave.2.fill", "Spoken replies"),
           ("chat", "bubble.left.and.bubble.right.fill", "Chat"), ("sleep", "moon.zzz.fill", "Sleep"),
           ("share", "eye.slash", "Screen sharing"), ("hide", "arrow.up.to.line", "Hide Mint"),
           ("settings", "slider.horizontal.3", "Settings"))
USUAL = ({"id": "w1", "w": "week", "size": "1x2", "set": {}}, {"id": "w2", "w": "timer", "size": "1x1", "set": {}},
         {"id": "w3", "w": "battery", "size": "1x1", "set": {}})
AS_WIDGET = {"calendar": "week", "battery": "battery"}       # what is beside Mint, as a widget
VOICE = ("mic", "voice", "sleep")        # only for talking: gone while Voice is off, and back in their places with it
_KEYS = tuple(key for key, _, _ in BUTTONS)


def clean(home) -> dict:
    """Home as it should be, whatever was stored."""
    home = home if isinstance(home, dict) else {}
    given = home if isinstance(home.get("items"), list) else {**home, "items": list(USUAL)}
    board = boards.clean({**given, "id": ID, "name": NAME})
    cols = int(home["cols"]) if home.get("cols") in COLS else COLS[-1]
    items = board["items"]
    while rows(items, cols) > MOST_ROWS:
        items = items[:-1]
    side, chosen = home.get("side"), home.get("buttons")
    keys = [key for key in dict.fromkeys(k for k in chosen if isinstance(k, str)) if key in _KEYS] if isinstance(chosen, list) else list(_KEYS)
    return {**board, "cols": cols, "rows": max(2, min(MOST_ROWS, rows(items, cols))), "items": items,
            "side": side if isinstance(side, str) and side in dict(SIDES) else "calendar", "buttons": keys}


def rows(items: list[dict], cols: int) -> int:
    return boards.rows_used(items, cols, MINT)


def fits(board: dict) -> bool:
    return rows(board["items"], board["cols"]) <= MOST_ROWS


def now() -> dict:
    kept = prefs.get(PREF)
    return clean({**(kept if isinstance(kept, dict) else {}), "side": prefs.get(SIDE), "buttons": prefs.get(ROUND)})


def own_items() -> list[dict]:
    """The widgets the user put here (none: it is still the usual ones)."""
    kept = prefs.get(PREF)
    return now()["items"] if isinstance(kept, dict) and isinstance(kept.get("items"), list) else []


def _sizes(widget) -> tuple:
    """The sizes a widget can come in when it is added: the first that suits."""
    return ("2x2", "1x2") if widget.id == "week" else widget.sizes[:1]


def _on_top(home: dict, ident: str) -> bool:
    """Does it begin in the first row, beside Mint?"""
    return any(item["id"] == ident and row == 0 for item, _, row, _, _ in boards.pack(home["items"], home["cols"], MINT))


def add(home: dict, widget, at: int | None = None) -> tuple[dict, str]:
    """As boards.add, in the size that has room here: rather smaller beside Mint than under it. (None has: its usual size, too much
    for this Home.)"""
    under = None
    for size in _sizes(widget):
        new, ident = boards.add(home, widget, at, size)
        if ident and fits(new):
            if _on_top(new, ident):
                return new, ident
            under = under or (new, ident)
    return under or boards.add(home, widget, at)


def with_widgets(home: dict, shown: str, adding) -> tuple[dict, bool]:
    """Home when its first widget (`adding`) is added: what was beside Mint (`shown`, a side) stays, as a widget before the user's
    others. -> (that Home, without the one that is added; False when there is no room for what was there)."""
    from mint import widgets
    new = {**home, "side": "widgets", "items": own_items()}
    widget = widgets.get(AS_WIDGET.get(shown, ""))
    if widget is None or widget.id in (adding.id, *(i["w"] for i in new["items"])):
        return new, True
    under = alone = None
    for size in _sizes(widget):
        with_it, ident = boards.add(new, widget, 0, size)
        if ident and fits(with_it):
            alone = alone or with_it
        both, other = add(with_it, adding)
        if ident and other and fits(both):
            if _on_top(both, ident):
                return with_it, True
            under = under or with_it                                    # (rather smaller beside Mint than under it)
    if under is None and alone is not None and not fits(add(new, adding)[0]):
        return alone, True                                              # (no room for the new one anyway: then what was there stays)
    return under or new, under is not None


def seen(home: dict) -> list[str]:
    """The round buttons that show now."""
    return [key for key in home["buttons"] if prefs.voice() or key not in VOICE]


def moved(home: dict, key: str, to: int) -> dict:
    """Home with this round button at place `to` of those that show. One that doesn't show stays where it is."""
    show = seen(home)
    if key not in show:
        return home
    rest = [k for k in show if k != key]
    rest.insert(max(0, min(len(rest), to)), key)
    order = iter(rest)
    return {**home, "buttons": [next(order) if k in show else k for k in home["buttons"]]}


def save(home: dict) -> None:
    """Only what changed is written: whoever listens hears about that alone."""
    home, before = clean(home), now()
    if (home["cols"], home["items"]) != (before["cols"], before["items"]):
        usual = home["cols"] == COLS[-1] and home["items"] == clean({})["items"]            # (back to how it came: nothing of the user's)
        prefs.set(PREF, {} if usual else {"cols": home["cols"], "items": copy.deepcopy(home["items"])})
    if home["buttons"] != before["buttons"]:
        prefs.set(ROUND, None if tuple(home["buttons"]) == _KEYS else home["buttons"])
    if home["side"] != before["side"]:
        prefs.set(SIDE, home["side"])
