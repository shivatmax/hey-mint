# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What Home shows with the app that is in front: the sound while Spotify is, your agents while the Terminal is, and so on.

A moment is a small Home of its own: widgets beside Mint, and the apps it is for. While one of its apps is in front, its widgets
are beside Mint instead of what is there otherwise; with any other app Home is as the user made it (home.py). A quiet moment also
keeps the closed notch plain (a film).

    {"id": "coding", "name": "Coding", "apps": ["com.apple.Terminal", ...], "on": True, "quiet": False, "cols": 4, "items": [...]}

The ready ones are files in with_apps/; an empty setting ("notch_moments") means those. "also" is something besides its apps that
begins it: "call" (a call is on) or "film" (a video fills the screen in a browser); only ready moments have it.
Which app is in front is looked at by mint/ui/notch_follow.py. Nothing here imports AppKit.
"""

from __future__ import annotations

import copy
import json
import logging
import re
from pathlib import Path

from mint.core import prefs
from mint.widgets import boards, home

log = logging.getLogger("mint.widgets.moments")

PREF, FOLLOW = "notch_moments", "notch_follow"
FOLDER = Path(__file__).parent / "with_apps"
MOST, MOST_APPS = 12, 60
_APP = re.compile(r"[A-Za-z0-9._-]{1,120}")
_ready: list = []


def clean(moment, number: int = 1) -> dict | None:
    """A moment as it should be, whatever was stored; None when it isn't one at all."""
    if not isinstance(moment, dict):
        return None
    items = moment.get("items")
    board = home.clean({"items": items if isinstance(items, list) else [], "cols": moment.get("cols")})
    named = boards.clean({"id": moment.get("id"), "name": moment.get("name")}, number)
    given = moment.get("apps")
    apps = list(dict.fromkeys(a for a in given if isinstance(a, str) and _APP.fullmatch(a)))[:MOST_APPS] if isinstance(given, list) else []
    return {"id": named["id"] if named["id"] != home.ID else f"m{number}", "name": named["name"], "apps": apps, "on": moment.get("on") is not False,
            "quiet": moment.get("quiet") is True, "also": moment.get("also") if moment.get("also") in ("call", "film") else "",
            "cols": board["cols"], "rows": board["rows"], "items": board["items"]}


def clean_all(value) -> list[dict]:
    out, seen, taken = [], set(), set()
    for one in value if isinstance(value, list) else []:
        good = clean(one, len(out) + 1)
        if good is None or good["id"] in seen:
            continue
        seen.add(good["id"])
        good["apps"] = [a for a in good["apps"] if a not in taken]          # (an app belongs to one of them)
        taken.update(good["apps"])
        out.append(good)
        if len(out) == MOST:
            break
    return out


def ready() -> list[dict]:
    """The ones that come with Mint."""
    if not _ready:
        found = []
        for path in FOLDER.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                found.append((data.get("order", 99), {**data, "id": path.stem}))
            except (OSError, ValueError, AttributeError):
                log.warning("the moment %s can't be read", path.name, exc_info=True)
        _ready.extend(clean_all([data for _, data in sorted(found, key=lambda one: (one[0], one[1]["id"]))]))
    return copy.deepcopy(_ready)


def about(ident: str) -> str:
    """A sentence for a ready one ("" = it is the user's own)."""
    try:
        return str(json.loads((FOLDER / f"{ident}.json").read_text(encoding="utf-8")).get("about") or "") if ident.isalnum() else ""
    except (OSError, ValueError):
        return ""


def every() -> list[dict]:
    """The user's moments (as they came, when nothing was changed)."""
    return clean_all(prefs.get(PREF)) or ready()


def save(all_of_them: list[dict]) -> None:
    new = clean_all(all_of_them)
    prefs.set(PREF, [] if new == ready() else new)


# --- changing: each returns new ones -------------------------------------------------------------------------------------------------

def add(all_of_them: list[dict], name: str = "New group") -> tuple[list[dict], str]:
    """-> (they and an empty one, its id); at MOST nothing is added and the id is ""."""
    if len(all_of_them) >= MOST:
        return all_of_them, ""
    ident, names = boards._new("m", {m["id"] for m in all_of_them}), {m["name"].lower() for m in all_of_them}
    name = next(n for n in (name, *(f"{name} {i}" for i in range(2, 99))) if n.lower() not in names)
    return [*all_of_them, clean({"id": ident, "name": name})], ident


def with_one(all_of_them: list[dict], moment: dict) -> list[dict]:
    """This one is like that now. An app it got leaves the one that had it."""
    new = clean(moment)
    return [new if m["id"] == new["id"] else {**m, "apps": [a for a in m["apps"] if a not in new["apps"]]} for m in all_of_them]


def without(all_of_them: list[dict], ident: str) -> list[dict]:
    return [m for m in all_of_them if m["id"] != ident]


# --- which one it is now ---------------------------------------------------------------------------------------------------------------

def now(app: str, call: bool = False, film: bool = False) -> dict | None:
    """The moment for this app (its bundle identifier), a call that is on, or a film that fills the screen; None: just Home."""
    if prefs.get(FOLLOW) is False:
        return None
    on = [m for m in every() if m["on"]]
    also = {"film": film, "call": call}
    return next((m for kind in ("film", "call") if also[kind] for m in on if m["also"] == kind), None) \
        or next((m for m in on if app and app in m["apps"]), None)


def on_home(moment: dict, made: dict) -> dict | None:
    """Home (made: as the user made it) with this moment's widgets beside Mint; None: nothing of it can show, so Home stays.
    Of what it came with, only what works on this Mac shows, and nothing asks for a permission; what the user put there always does."""
    from mint import widgets
    came = {(i["id"], i["w"]) for one in ready() if one["id"] == moment["id"] for i in one["items"]}
    out = moment
    for one in [one for item in moment["items"] for one in boards.turns(item)]:         # (each by itself: others may take turns with it)
        if (one["id"], one["w"]) in came and ((w := widgets.get(one["w"])) is None or not _works(w)):
            out = boards.without_turn(out, one["id"])
    items = out["items"]
    if not items:
        return None
    return {**moment, "side": "widgets", "buttons": made["buttons"], "items": items, "rows": max(2, home.rows(items, moment["cols"]))}


def _works(widget) -> bool:
    try:
        return bool(widget.available() and widget.allowed())
    except Exception:
        log.debug("%s", widget.id, exc_info=True)
        return False
