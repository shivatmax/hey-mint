# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""How the whole notch is arranged, kept under a name to come back to, and complete ready ones to start from.

An arrangement is {"home", "boards", "moments", "show"}: Home (home.py), the boards (boards.py), what shows with which app
(moments.py), and whether the notch has the boards and follows the apps at all ({"boards": True, "apps": False}). now() reads it,
put() writes it. A version is an arrangement with a name and a time, in the setting "notch_versions" ("notch_version" is the one
in use); the looks are files in looks/. Before another one takes its place, what isn't kept anywhere is kept by itself
(keep_last), so trying a look never loses anything. No AppKit here.
"""

from __future__ import annotations

import copy
import json
import logging
import time
from pathlib import Path

from mint.core import prefs
from mint.widgets import boards, home, moments

log = logging.getLogger("mint.widgets.versions")

PREF, ON = "notch_versions", "notch_version"
SHOW = {"boards": "notch_boards_on", "apps": moments.FOLLOW}      # the switches that are part of an arrangement
FOLDER = Path(__file__).parent / "looks"
FIRST = "mint"
MOST, MOST_LAST, MOST_NAME = 12, 3, 28       # versions the user saved, ones kept by itself, letters in a name


# --- an arrangement --------------------------------------------------------------------------------------------------------------------

def now() -> dict:
    return {"home": home.now(), "boards": boards.all_boards(), "moments": moments.every(),
            "show": _switches()}


def put(new: dict) -> None:
    """The notch is like this from now on. Only what changed is written."""
    home.save(new["home"])
    if new["boards"] != boards.all_boards():
        boards.save(new["boards"])
    if new["moments"] != moments.every():
        moments.save(new["moments"])
    for key, pref in SHOW.items():
        if new["show"][key] != (prefs.get(pref) is not False):
            prefs.set(pref, new["show"][key])


def clean(value) -> dict:
    value = value if isinstance(value, dict) else {}
    return {"home": home.clean(value.get("home")), "boards": boards.clean_all(value.get("boards")) or [boards.ready_board(boards.FIRST)],
            "moments": moments.clean_all(value.get("moments")) or moments.ready(), "show": _show(value.get("show"), _switches())}


def _switches() -> dict:
    return {key: prefs.get(pref) is not False for key, pref in SHOW.items()}


def _show(value, other: dict | None = None) -> dict:
    """The switches; one that isn't said is as in `other`, or as Mint comes. (A version from before them leaves them alone, and a look
    says nothing of the apps when it is about something else.)"""
    value, other = value if isinstance(value, dict) else {}, other or {key: prefs.DEFAULTS[pref] for key, pref in SHOW.items()}
    return {key: value[key] if isinstance(value.get(key), bool) else other[key] for key in SHOW}


def _bare(one: dict) -> tuple:
    """An arrangement without what nobody sees: its ids."""
    def items(board):
        return [(i["size"], [(one["w"], one["set"], one["when"]) for one in boards.turns(i)]) for i in board["items"]]
    made = one["home"]
    return ((made["side"], made["buttons"], made["cols"], items(made)),
            [(b["name"], b["cols"], b["rows"], items(b)) for b in one["boards"]],
            [(m["name"], m["apps"], m["on"], m["quiet"], m["also"], m["cols"], items(m)) for m in one["moments"]],
            one["show"])


def same(one: dict, other: dict) -> bool:
    return _bare(one) == _bare(other)


def anew(board: dict) -> dict:
    """With new ids for its widgets: what one of them keeps (a counter's number) stays with the old one."""
    ids: set = set()
    items = []
    for item in board["items"]:
        new = copy.deepcopy(item)
        for one in (new, *new.get("more", ())):
            ids.add(ident := boards._new("w", ids))
            one["id"] = ident
        items.append(new)
    return {**board, "items": items}


# --- the ready ones ----------------------------------------------------------------------------------------------------------------------

def looks() -> list[dict]:
    """[{"key", "name", "about", "home", "boards", "moments"}], Mint's own first."""
    out = []
    for path in FOLDER.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            made = home.clean({k: data[k] for k in ("side", "buttons", "items", "cols") if k in data})
            every = [{**boards.ready_board(key), "id": f"b{n}"} for n, key in enumerate(data["boards"], 1)]
            out.append((data.get("order", 99), {"key": path.stem, "name": str(data["name"]), "about": str(data.get("about") or ""), "home": made,
                                                "boards": boards.clean_all(every), "moments": moments.ready(),
                                                "show": _show(data.get("show"), {"boards": True, "apps": _switches()["apps"]})}))
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("the look %s can't be read", path.name, exc_info=True)
    return [look for _, look in sorted(out, key=lambda one: (one[0], one[1]["name"]))]


def usual() -> dict:
    """The notch as it came."""
    return {"home": home.clean({}), "boards": [boards.ready_board(boards.FIRST)], "moments": moments.ready(), "show": _show(None)}


def fresh(one: dict) -> dict:
    """A ready one, to be the user's own from here on. (Home as it came keeps its ids: then nothing has to be stored for it.)"""
    made = one["home"] if one["home"]["items"] == home.clean({})["items"] else anew(one["home"])
    taken: set = set()
    every = []
    for board in one["boards"]:
        taken.add(ident := boards._new("b", taken))
        every.append({**board, "id": ident})
    return {"home": made, "boards": every, "moments": copy.deepcopy(one["moments"]), "show": dict(one["show"])}


# --- the versions the user saved --------------------------------------------------------------------------------------------------------------

def every() -> list[dict]:
    """[{"id", "name", "at", "last", "home", "boards", "moments"}], the newest first; those kept by itself after the user's."""
    return _clean_all(prefs.get(PREF))


def _clean_all(value) -> list[dict]:
    out, seen = [], set()
    for one in value if isinstance(value, list) else []:
        if not isinstance(one, dict) or not isinstance(one.get("id"), str) or not boards._ID.fullmatch(one["id"]) or one["id"] in seen:
            continue
        at, name = one.get("at"), one.get("name")
        seen.add(one["id"])
        out.append({"id": one["id"], "name": tidy(name) if isinstance(name, str) and tidy(name) else "Version",
                    "at": float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) and 0 <= at < 1e11 else 0.0,
                    "last": one.get("last") is True, **clean(one)})
    out.sort(key=lambda one: (one["last"], -one["at"]))
    return [o for o in out if not o["last"]][:MOST] + [o for o in out if o["last"]][:MOST_LAST]


def tidy(name: str) -> str:
    return " ".join(name.split())[:MOST_NAME]


def get(ident: str) -> dict | None:
    return next((one for one in every() if one["id"] == ident), None)


def put_back(ident: str, one: dict | None) -> None:
    """This version is like that (None: it is gone). The others stay as they are written, also what this Mint doesn't know (from a newer
    one). Of those kept by itself only the newest stay. Groups of apps that are as they came aren't written down."""
    kept = prefs.get(PREF)
    new = [o for o in kept if not (isinstance(o, dict) and o.get("id") == ident)] if isinstance(kept, list) else []
    if one is not None:
        came = moments.ready()
        new.append({k: v for k, v in one.items() if k != "moments" or v != came})
    stay = {o["id"] for o in _clean_all(new) if o["last"]}
    prefs.set(PREF, [o for o in new if not (isinstance(o, dict) and o.get("last") is True) or o.get("id") in stay])


def in_use() -> dict | None:
    """The version the user is working on: the one they saved or went to last."""
    one = get(str(prefs.get(ON) or ""))
    return one if one is not None and not one["last"] else None


def go_on(ident: str) -> None:
    if ident != prefs.get(ON):
        prefs.set(ON, ident)


def is_saved(arrangement: dict) -> bool:
    """Is it kept, exactly as it is, in the version in use (none is: in any the user saved)? Not in one from before the switches: it
    doesn't say how they were."""
    using = in_use()
    stored = prefs.get(PREF)
    whole = [one.get("id") for one in stored if isinstance(one, dict) and "show" in one] if isinstance(stored, list) else []
    return any(one["id"] in whole and same(arrangement, one) for one in ([using] if using is not None else every()) if not one["last"])


def stored() -> tuple:
    """The versions as they are written, and which one is in use: for undo. restore() puts them back."""
    return prefs.get(PREF), prefs.get(ON)


def restore(was: tuple) -> None:
    for key, value in zip((PREF, ON), was, strict=True):
        if prefs.get(key) != value:
            prefs.set(key, value)


def free_name(name: str = "My notch") -> str:
    """A name none of them has yet."""
    names = {one["name"].lower() for one in every()}
    return next(n for n in (name, *(f"{name} {i}" for i in range(2, 999))) if n.lower() not in names)


def full() -> bool:
    return sum(not one["last"] for one in every()) >= MOST


def save(arrangement: dict, name: str = "", last: bool = False) -> str:
    """Keep it. -> the version's id ("" = there are MOST already)."""
    if not last and full():
        return ""
    there = every()
    ident = boards._new("v", {one["id"] for one in there})
    name = tidy(name) or free_name()
    put_back(ident, {"id": ident, "name": name, "at": time.time(), "last": last, **copy.deepcopy(arrangement)})
    if not last:
        go_on(ident)
    return ident


def keep_last(arrangement: dict) -> str:
    """Another one is about to take its place: keep it by itself, unless it is a version or a look already. -> its id, or ""."""
    if any(same(arrangement, one) for one in (*every(), *looks())):
        return ""
    return save(arrangement, "Before you switched", last=True)
