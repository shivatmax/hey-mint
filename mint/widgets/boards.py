# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The user's boards: which widgets are on them, in what order, how big, and how big the notch opens.

A board is a list of widgets in reading order. pack() puts them on a grid of `cols` cells, each in the first place it fits,
so a board always looks tidy and still works when the notch is made narrower. Kept as one setting, "notch_boards":

    [{"id": "b1", "name": "Work", "cols": 4, "rows": 2,
      "items": [{"id": "w1", "w": "calendar", "size": "2x1", "set": {"days": "2"}}]}]

An empty setting means the first ready board (boards/everyday.json). Everything here takes a list and returns a new one;
save() is the only thing that writes. Nothing here imports AppKit.
"""

from __future__ import annotations

import copy
import json
import logging
import re
import secrets
from pathlib import Path

from mint.core import prefs
from mint.widgets.kit import Size

log = logging.getLogger("mint.widgets.boards")

PREF, NOW = "notch_boards", "notch_board"
COLS, ROWS = (3, 4, 5), (1, 2, 3, 4)         # how wide and how tall a notch may be opened, in cells
MOST_BOARDS, MOST_ITEMS, MOST_NAME = 8, 24, 24
FOLDER = Path(__file__).parent / "ready"      # the ready boards
FIRST = "everyday"
_ID = re.compile(r"[a-z0-9]{1,12}")


# --- reading ------------------------------------------------------------------------------------------------------------------

def clean(board, number: int = 1) -> dict | None:
    """A board as it should be, whatever was stored or shared; None when it isn't one at all."""
    if not isinstance(board, dict):
        return None
    items, seen = [], set()
    for item in board.get("items") if isinstance(board.get("items"), list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("w"), str) or not 0 < len(item["w"]) <= 40:
            continue
        try:
            size = str(Size.of(item.get("size", "")))
        except ValueError:
            size = "1x1"
        ident = item.get("id")
        if not isinstance(ident, str) or not _ID.fullmatch(ident) or ident in seen:
            ident = _free("w", seen)
        seen.add(ident)
        chosen = item.get("set")
        items.append({"id": ident, "w": item["w"], "size": size, "set": copy.deepcopy(chosen) if isinstance(chosen, dict) else {}})
        if len(items) == MOST_ITEMS:
            break
    ident, name = board.get("id"), board.get("name")
    return {"id": ident if isinstance(ident, str) and _ID.fullmatch(ident) else f"b{number}",
            "name": " ".join(name.split())[:MOST_NAME] if isinstance(name, str) and name.strip() else f"Board {number}",
            "cols": _in(board.get("cols"), COLS, 4), "rows": _in(board.get("rows"), ROWS, 2), "items": items}


def _in(value, allowed: tuple, otherwise: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        return otherwise
    return int(max(allowed[0], min(allowed[-1], value)))


def _new(letter: str, taken) -> str:
    """An id nothing had before: what a widget keeps (a counter's number) is kept by it, and never goes to another one."""
    while True:
        ident = letter + secrets.token_hex(4)
        if ident not in taken:
            return ident


def _free(letter: str, taken) -> str:
    return next(f"{letter}{n}" for n in range(1, 10_000) if f"{letter}{n}" not in taken)


def clean_all(value) -> list[dict]:
    out, seen = [], set()
    for board in value if isinstance(value, list) else []:
        good = clean(board, len(out) + 1)
        if good is None:
            continue
        if good["id"] in seen:
            good["id"] = _free("b", seen)
        seen.add(good["id"])
        out.append(good)
        if len(out) == MOST_BOARDS:
            break
    return out


def all_boards() -> list[dict]:
    """The user's boards (never empty)."""
    return clean_all(prefs.get(PREF)) or [ready_board(FIRST)]


def current(boards: list[dict] | None = None) -> dict:
    boards = boards or all_boards()
    chosen = prefs.get(NOW)
    return next((b for b in boards if b["id"] == chosen), boards[0])


def save(boards: list[dict]) -> None:
    prefs.set(PREF, clean_all(boards))


def pick(ident: str) -> None:
    """This board shows from now on."""
    if prefs.get(NOW) != ident:
        prefs.set(NOW, ident)


# --- the ready boards -----------------------------------------------------------------------------------------------------------

def ready() -> list[dict]:
    """[{"key", "name", "about", "cols", "rows", "items"}], the first one first."""
    out = []
    for path in sorted(FOLDER.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            board = clean(data)
            if board is not None:
                out.append({**board, "id": "b1", "key": path.stem, "about": str(data.get("about") or "")})
        except (OSError, ValueError):
            log.warning("the board %s can't be read", path.name, exc_info=True)
    return sorted(out, key=lambda b: (b["key"] != FIRST, b["name"]))


def ready_board(key: str) -> dict:
    """A ready board, to be the user's own from here on."""
    found = next((b for b in ready() if b["key"] == key), None) or {"id": "b1", "name": "My board", "cols": 4, "rows": 2, "items": []}
    return {k: copy.deepcopy(found[k]) for k in ("id", "name", "cols", "rows", "items")}


# --- changing: each returns new boards, or a new board ---------------------------------------------------------------------------

def add_board(boards: list[dict], board: dict | None = None, name: str = "") -> tuple[list[dict], str]:
    """-> (the boards with one more, its id). At MOST_BOARDS nothing is added and the id is ""."""
    if len(boards) >= MOST_BOARDS:
        return boards, ""
    ident = _new("b", {b["id"] for b in boards})
    new = clean({**(board or {"items": []}), "id": ident})
    names = {b["name"].lower() for b in boards}
    wanted = (" ".join(name.split()) or (new["name"] if board else "New board"))[:MOST_NAME]
    new["name"] = wanted if wanted.lower() not in names else next(
        n for n in (f"{wanted[:MOST_NAME - 3]} {i}" for i in range(2, 99)) if n.lower() not in names)
    return [*boards, new], ident


def without_board(boards: list[dict], ident: str) -> list[dict]:
    """The last one stays."""
    return [b for b in boards if b["id"] != ident] or boards


def with_board(boards: list[dict], board: dict) -> list[dict]:
    return [clean(board) if b["id"] == board["id"] else b for b in boards]


def moved_board(boards: list[dict], ident: str, to: int) -> list[dict]:
    one = next((b for b in boards if b["id"] == ident), None)
    if one is None:
        return boards
    rest = [b for b in boards if b is not one]
    rest.insert(max(0, min(len(rest), to)), one)
    return rest


def add(board: dict, widget, at: int | None = None, size: str = "", chosen: dict | None = None) -> tuple[dict, str]:
    """-> (the board with this widget on it, the new item's id); "" when the board is full."""
    if len(board["items"]) >= MOST_ITEMS:
        return board, ""
    ident = _new("w", {i["id"] for i in board["items"]})
    items = list(board["items"])
    items.insert(len(items) if at is None else max(0, min(len(items), at)),
                 {"id": ident, "w": widget.id, "size": size or widget.sizes[0], "set": copy.deepcopy(chosen or {})})
    return {**board, "items": items}, ident


def remove(board: dict, ident: str) -> dict:
    return {**board, "items": [i for i in board["items"] if i["id"] != ident]}


def move(board: dict, ident: str, to: int) -> dict:
    """Put it at place `to` of the others."""
    item = next((i for i in board["items"] if i["id"] == ident), None)
    if item is None:
        return board
    rest = [i for i in board["items"] if i is not item]
    rest.insert(max(0, min(len(rest), to)), item)
    return {**board, "items": rest}


def change(board: dict, ident: str, **new) -> dict:
    """size="2x1", or set={...} (all of its options)."""
    return {**board, "items": [{**i, **copy.deepcopy(new)} if i["id"] == ident else i for i in board["items"]]}


def resize(board: dict, cols: int, rows: int) -> dict:
    return {**board, "cols": _in(cols, COLS, 4), "rows": _in(rows, ROWS, 2)}


# --- where each widget goes ---------------------------------------------------------------------------------------------------------

def pack(items: list[dict], cols: int, taken=()) -> list[tuple[dict, int, int, int, int]]:
    """[(item, column, row, w, h)]: each in the first free place that is big enough, in their order. One wider than the board
    is made as wide as the board. taken: cells that are somebody else's (Mint's, on Home)."""
    taken = set(taken)
    out = []
    for item in items:
        size = Size.of(item["size"])
        w, h = min(size.w, cols), size.h
        r = 0
        while True:
            c = next((c for c in range(cols - w + 1)
                      if not any((c + i, r + j) in taken for i in range(w) for j in range(h))), None)
            if c is not None:
                break
            r += 1
        taken.update((c + i, r + j) for i in range(w) for j in range(h))
        out.append((item, c, r, w, h))
    return out


def rows_used(items: list[dict], cols: int, taken=()) -> int:
    return max([r + h for _, _, r, _, h in pack(items, cols, taken)] or [0])


def place_at(items: list[dict], cols: int, column: float, row: float, skip: str = "", taken=()) -> int:
    """The place in the order for something let go at (column, row), in cells: before the first widget whose middle comes
    after that point in reading order."""
    others = [i for i in items if i["id"] != skip]
    for n, (_, c, r, w, h) in enumerate(pack(others, cols, taken)):
        if row < r or (row < r + h and column < c + w / 2):
            return n
    return len(others)


# --- sharing one ----------------------------------------------------------------------------------------------------------------------

def shared(board: dict) -> str:
    """A board as text to give to someone: without what is personal in it (words, links and own buttons stay here)."""
    items = [{"w": item["w"], "size": item["size"], "set": _harmless(item)} for item in board["items"]]
    return json.dumps({"mint_board": 1, "name": board["name"], "cols": board["cols"], "rows": board["rows"], "items": items},
                      ensure_ascii=False, indent=1)


def _harmless(item: dict) -> dict:
    """An item's options without words, links and own buttons."""
    from mint import widgets
    widget = widgets.get(item["w"])
    kinds = {o.key: o.kind for o in widget.options} if widget is not None else {}
    return {k: v for k, v in item["set"].items() if kinds.get(k) in ("switch", "choice", "several", "apps")}


def read_shared(words: str) -> dict | None:
    """The board in a text that shared() made, or None. Someone else wrote it, so a button in it that asks Mint for something
    or opens a link is left out, whatever its name says."""
    try:
        data = json.loads(words) if isinstance(words, str) and len(words) < 60_000 else None
        if not isinstance(data, dict) or data.get("mint_board") != 1:
            return None
        board = clean(data)
    except (ValueError, RecursionError):                    # (lists inside lists, hundreds deep: nobody's board)
        return None
    return {**board, "items": [{**item, "set": _harmless(item)} for item in board["items"]]}
