# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The pieces a notch widget is made of (mint/widgets/README.md is the guide).

A widget never draws. It says what is on it with the blocks below, and Mint draws them the same way everywhere: in the
notch, in "Customize your notch", light on the battery and readable by VoiceOver. A block is a plain dictionary, so it can
also come from another program as JSON.

    column(text("Coffee", bold=True), text("3 today", dim=True), row(button("less", "−"), button("more", "+")))

Nothing here needs AppKit to describe a card.
"""

from __future__ import annotations

import re
from typing import NamedTuple

TINTS = {"mint": (0.36, 0.86, 0.72), "blue": (0.35, 0.62, 1.0), "green": (0.30, 0.82, 0.48), "amber": (1.0, 0.72, 0.26),
         "orange": (1.0, 0.58, 0.28), "red": (1.0, 0.42, 0.38), "pink": (1.0, 0.48, 0.68), "purple": (0.68, 0.52, 1.0),
         "indigo": (0.50, 0.50, 1.0), "teal": (0.30, 0.76, 0.84), "grey": (0.62, 0.66, 0.74), "white": (1.0, 1.0, 1.0)}
SIZES = ("s", "m", "l", "xl")
MOST_BLOCKS, MOST_WORDS, MOST_DEEP = 120, 240, 6
_HEX = re.compile(r"#[0-9a-fA-F]{6}")


class Size(NamedTuple):
    """How big a widget is, in cells of the board. Half a cell is the smallest: 0.5x1 is an icon with its name, 1x0.5 one line,
    0.5x0.5 a small button; four of those are as large as one 1x1."""
    w: float
    h: float

    @classmethod
    def of(cls, text: str) -> "Size":
        found = re.fullmatch(r"(0\.5|[1-6])x(0\.5|[1-4])", str(text))
        if not found:
            raise ValueError(f"“{text}” isn't a size: write it as 2x1 (wide x tall), or 0.5x1")
        return cls(*(0.5 if part == "0.5" else int(part) for part in found.groups()))

    @property
    def small(self) -> bool:
        """Only room for the one thing that matters."""
        return self.w < 1 or self.h < 1

    def __str__(self) -> str:
        return f"{self.w:g}x{self.h:g}"


# --- the blocks ---------------------------------------------------------------------------------------------------------

_SAID = ("title", "sub", "side", "tip", "words", "empty")


def _short(words):
    """A reminder can be a whole page: a block takes the beginning of it."""
    return words if not isinstance(words, str) or len(words) <= MOST_WORDS else words[:MOST_WORDS - 1] + "…"


def _block(kind: str, **parts) -> dict:
    parts = {key: _short(value) if key in _SAID else value for key, value in parts.items()}
    return {"t": kind, **{key: value for key, value in parts.items() if value not in (None, "", False, ())}}


def text(words, size: str = "m", bold: bool = False, dim: bool = False, tint: str = "", lines: int = 1,
         align: str = "") -> dict:
    """Words. size: s, m, l or xl. dim: the quieter grey. lines: how many it may take."""
    return {"t": "text", "words": _short(str(words))} | _block("text", size=size, bold=bold, dim=dim, tint=tint,
                                                       lines=lines if lines != 1 else 0, align=align)


def icon(symbol: str = "", tint: str = "", size: str = "m", app: str = "") -> dict:
    """An SF Symbol, or the icon of an app (app="com.apple.Safari")."""
    return _block("icon", symbol=symbol, tint=tint, size=size, app=app)


def picture(path: str, symbol: str = "photo", do: str = "", tip: str = "") -> dict:
    """An image file on this Mac, square with round corners. `symbol` shows while there is none."""
    return _block("picture", path=path, symbol=symbol, do=do, tip=tip)


def button(do: str, title: str = "", symbol: str = "", value=None, on: bool = False, tint: str = "", tip: str = "",
           app: str = "", plain: bool = False, soft: bool = False) -> dict:
    """Something to press: `do` and `value` reach the widget's do(). on: lit. tip: what it says when pointed at (needed when
    it has no title). plain: no background. soft: its background is a breath of the tint."""
    return _block("button", do=do, title=title, symbol=symbol, on=on, tint=tint, tip=tip, app=app, plain=plain, soft=soft) | (
        {} if value is None else {"value": value})


def tile(symbol: str, tint: str, size: str = "m", do: str = "", value=None, tip: str = "") -> dict:
    """A symbol in white on a rounded square of the tint, as an app's icon: size m or l. It can be pressed."""
    return _block("tile", symbol=symbol, tint=tint, size=size, do=do, tip=tip) | ({} if value is None else {"value": value})


def wash(card: dict, tint: str) -> dict:
    """The whole card with a breath of a colour behind it: `return kit.wash(kit.column(...), "teal")`."""
    return {**card, "wash": tint}


def slider(do: str, value: float, symbol: str = "", tint: str = "", tip: str = "") -> dict:
    """A level from 0 to 1 to drag. do() gets the new one, a few times a second while it moves and once at the end."""
    return _block("slider", do=do, symbol=symbol, tint=tint, tip=tip) | {"value": _part(value)}


def bar(value: float, tint: str = "") -> dict:
    """How far along something is, 0 to 1."""
    return _block("bar", tint=tint) | {"value": _part(value)}


def ring(value: float, words: str = "", tint: str = "", symbol: str = "") -> dict:
    """The same as a circle, with a few letters or a symbol in the middle."""
    return _block("ring", words=words, tint=tint, symbol=symbol) | {"value": _part(value)}


def line(title: str, sub: str = "", do: str = "", value=None, symbol: str = "", tint: str = "", side: str = "",
         tick: bool | None = None, app: str = "") -> dict:
    """One line of a listing. side: a few words at its right end. tick: a box to tick (True or False)."""
    return {"title": _short(str(title))} | _block("line", sub=str(sub), do=do, symbol=symbol, tint=tint, side=str(side), app=app) | (
        {} if value is None else {"value": value}) | ({} if tick is None else {"tick": bool(tick)})


def launch(do: str, title: str, sub: str = "", value=None, symbol: str = "", letter: str = "", tint: str = "", app: str = "", path: str = "",
           badge: str = "", mark: str = "", left: float | None = None, soon: bool = False, tip: str = "", more=()) -> dict:
    """Something that opens, as an icon with its name: beside it where the cell is wide, under it where it is small. The icon is an
    app's (app), an image file (path), a symbol or a letter on the tint. badge: a small app icon on its corner; mark: a letter there. left:
    how much of its time is left, as a line under it (None: it has no time). more: [[title, do, value], ...] for its right-click menu."""
    return _block("launch", do=do, title=title or do, sub=sub, symbol=symbol, letter=letter, tint=tint, app=app, path=path, badge=badge,
                  mark=mark, soon=soon, tip=tip, more=[list(one) for one in more]) | ({} if value is None else {"value": value}) | (
                      {} if left is None else {"left": _part(left)})


def listing(*lines, empty: str = "Nothing here yet") -> dict:
    """Lines under each other, as many as fit."""
    return {"t": "listing", "items": list(lines), "empty": _short(empty)}


def row(*blocks, gap: float = 8) -> dict:
    return {"t": "row", "items": [b for b in blocks if b], "gap": gap}


def column(*blocks, gap: float = 3) -> dict:
    return {"t": "column", "items": [b for b in blocks if b], "gap": gap}


def grid(*blocks, cols: int = 0, gap: float = 6) -> dict:
    """Equal cells. cols: how many beside each other (0: what suits the room)."""
    return {"t": "grid", "items": [b for b in blocks if b], "cols": cols, "gap": gap}


def space() -> dict:
    """Takes the room that is left: pushes what comes after it to the end."""
    return {"t": "space"}


def _part(value) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, value)) if value == value else 0.0


# --- ready arrangements ---------------------------------------------------------------------------------------------------

def message(words: str, title: str = "", do: str = "", symbol: str = "", value=None) -> dict:
    """A sentence, and one button if there is something to press: "Mint can't see your calendar." [Allow]"""
    return column(space(), icon(symbol, "grey") if symbol else None, text(words, "s", dim=True, lines=3, align="center"),
                  row(space(), button(do, title, value=value), space()) if do else None, space(), gap=5)


def figure(value, label: str, symbol: str = "", tint: str = "") -> dict:
    """One number and what it is."""
    return column(row(icon(symbol, tint, "s") if symbol else None, text(label, "s", dim=True), gap=5), text(value, "l", bold=True))


# --- what widgets often need -------------------------------------------------------------------------------------------------

def went_wrong(said) -> str | None:
    """What one of Mint's tools answered, as a widget's do() returns it: None when it worked, else the reason alone."""
    said = str(said or "")
    for sign in ("FAILED", "NOT DONE", "REFUSED"):
        if said.startswith(sign):
            return said.partition(":")[2].strip().split("\n")[0][:200] or "That didn’t work."
    return None


def allow(kind: str) -> None:
    """Ask macOS for a permission ("calendar", "reminders"...): its own box, or the page of System Settings."""
    from PyObjCTools import AppHelper

    from mint.core import permissions
    AppHelper.callAfter(permissions.ask, kind, _asked, lambda ok: None)


_asked: set = set()
_names: dict = {}


def app_name(bundle: str) -> str:
    """"Safari" for com.apple.Safari."""
    if bundle not in _names:
        name = ""
        try:
            import AppKit
            url = AppKit.NSWorkspace.sharedWorkspace().URLForApplicationWithBundleIdentifier_(bundle)
            if url is not None:
                name = str(AppKit.NSFileManager.defaultManager().displayNameAtPath_(url.path())).removesuffix(".app")
        except Exception:
            pass
        _names[bundle] = name or bundle.rsplit(".", 1)[-1].capitalize()
    return _names[bundle]


def installed(bundle: str) -> bool:
    """Is this app on the Mac?"""
    try:
        import AppKit
        return AppKit.NSWorkspace.sharedWorkspace().URLForApplicationWithBundleIdentifier_(bundle) is not None
    except Exception:
        return False


# --- a widget ---------------------------------------------------------------------------------------------------------------

class Option(NamedTuple):
    """One thing the user can choose about a widget. kind: switch | choice | several | words | apps | buttons | links."""
    key: str
    kind: str
    title: str
    default: object
    options: tuple = ()                 # choice, several: ((value, what it says), ...); or a function that gives them
    hint: str = ""

    def choices(self) -> tuple:
        return tuple(self.options() if callable(self.options) else self.options)


def switch(key: str, title: str, default: bool = False, hint: str = "") -> Option:
    return Option(key, "switch", title, bool(default), (), hint)


def choice(key: str, title: str, options, default, hint: str = "") -> Option:
    return Option(key, "choice", title, default, options, hint)


def several(key: str, title: str, options, default=(), hint: str = "") -> Option:
    """Any of the options, in the order they were picked."""
    return Option(key, "several", title, list(default), options, hint)


def words(key: str, title: str, default: str = "", hint: str = "") -> Option:
    return Option(key, "words", title, default, (), hint)


def apps(key: str, title: str, default=(), hint: str = "") -> Option:
    """Apps, as bundle identifiers."""
    return Option(key, "apps", title, list(default), (), hint)


def buttons(key: str, title: str, default=(), hint: str = "") -> Option:
    """The user's own buttons: [{"title", "symbol", "kind": "ask" | "shortcut" | "link" | "app", "what"}]."""
    return Option(key, "buttons", title, list(default), (), hint)


def links(key: str, title: str, default=(), hint: str = "") -> Option:
    """Quick links (mint/widgets/links/spots.py), each made in a window of its own."""
    return Option(key, "links", title, list(default), (), hint)


class Widget:
    """What a widget has to say about itself. Give your class the words, `card()`, and what else it needs."""

    id = ""                             # its folder's name
    title = ""                          # "Battery"
    about = ""                          # one short sentence, for the gallery
    symbol = "square"
    tint = "mint"
    group = "Everyday"                  # Everyday | Mac | Work | Mint apps
    sizes: tuple = ("1x1",)             # the first is the one it is added with
    every = 0.0                         # s between readings while it shows (0: only when it appears and after a press)
    options: tuple = ()

    def available(self) -> bool:
        """Does it make sense on this Mac? (A battery on a Mac mini doesn't.) Quick, and never asks for anything."""
        return True

    def allowed(self) -> bool:
        """Has it every permission it needs from macOS? Quick, and never asks. (What shows by itself leaves it out until then.)"""
        return True

    def read(self, chosen: dict) -> dict:
        """Look at what it shows. In the background, so it may take its time; only while the widget is visible."""
        return {}

    def sample(self) -> dict:
        """What read() could have found: for the gallery and the tests. Made up, nobody's real data."""
        return {}

    def card(self, state: dict, size: Size, chosen: dict) -> dict:
        """The blocks for this state. Quick: no reading here. `state` is {} until the first reading is done."""
        raise NotImplementedError

    def idle(self, chosen: dict, now) -> bool:
        """Has it nothing to show at this moment (a datetime)? Then a widget it shares its place with has its turn. Quick, no reading."""
        return False

    def rests(self, chosen: dict) -> bool:
        """Is it idle() at some hours, by itself?"""
        return False

    def holds(self, size: Size, chosen: dict) -> tuple[str, int]:
        """(the option with a list, how many of them this size has room for): ("", 0) for a widget without one."""
        return "", 0

    def seen_at(self, state: dict, at) -> dict:
        """What read() would say at another time of today, for a look at it in "Customize your notch". Most widgets don't know: the same."""
        return state

    def view(self, w: float, h: float):
        """Only for a part of Mint that has a view of its own already, like the week: (NSView, update, drop), shown instead of the card
        while allowed() is true. The gallery still shows card(sample()). None: the blocks of card(), as every other widget."""
        return None

    def do(self, action: str, value, chosen: dict) -> str | None:
        """A button was pressed or a slider moved. In the background. -> what went wrong, for the user (None: it worked)."""
        return None

    # --- helpers

    def defaults(self) -> dict:
        return {option.key: option.default for option in self.options}

    def chosen(self, saved) -> dict:
        """The options as saved, each back to its default when what is saved can't be right."""
        out = self.defaults()
        saved = saved if isinstance(saved, dict) else {}
        for option in self.options:
            if option.kind == "links" and option.key in saved:                  # (one that is broken doesn't take the others along)
                from mint.widgets.links import spots
                out[option.key] = spots.clean_all(saved[option.key])
            elif option.key in saved and _fits(option, saved[option.key]):
                value = saved[option.key]
                out[option.key] = next(v for v, _ in option.choices() if v == value) if option.kind == "choice" else value    # (9.0 is 9)
        return out


BUTTON_KINDS = ("ask", "shortcut", "link", "app")


def _fits(option: Option, value) -> bool:
    if option.kind == "switch":
        return isinstance(value, bool)
    if option.kind == "choice":
        return value in [v for v, _ in option.choices()]
    if option.kind == "words":
        return isinstance(value, str) and len(value) <= MOST_WORDS
    if not isinstance(value, list) or len(value) > 60:
        return False
    if option.kind == "buttons":
        return all(isinstance(b, dict) and b.get("kind") in BUTTON_KINDS and isinstance(b.get("title"), str)
                   and isinstance(b.get("what"), str) for b in value)
    return all(isinstance(v, str) for v in value)


# --- is it a card? ------------------------------------------------------------------------------------------------------------

_WORDS = {"text": ("words",), "icon": ("symbol", "app"), "picture": ("path", "symbol", "do", "tip"),
          "button": ("do", "title", "symbol", "tip", "app"),
          "launch": ("do", "title", "sub", "symbol", "letter", "tip", "app", "path", "badge", "mark"), "tile": ("do", "symbol", "tip"), "slider": ("do", "symbol", "tip"), "bar": (), "ring": ("words", "symbol"),
          "line": ("title", "sub", "do", "symbol", "side", "app"), "listing": ("empty",), "row": (), "column": (), "grid": (),
          "space": ()}
_NESTED = ("row", "column", "grid", "listing")


def check(card, _left: list | None = None, _deep: int = 0) -> dict:
    """The card, or a ValueError that says what is wrong with it: for the tests, and for cards that come from another
    program (it can hold nothing but these blocks, and not too many)."""
    left = _left if _left is not None else [MOST_BLOCKS]
    left[0] -= 1
    if left[0] < 0:
        raise ValueError(f"more than {MOST_BLOCKS} blocks")
    if _deep > MOST_DEEP:
        raise ValueError(f"blocks inside blocks, more than {MOST_DEEP} deep")
    if not isinstance(card, dict) or not isinstance(card.get("t"), str) or card["t"] not in _WORDS:
        raise ValueError(f"not a block: {str(card)[:60]}")
    kind = card["t"]
    for key in _WORDS[kind]:
        if not isinstance(card.get(key, ""), str):
            raise ValueError(f"{kind}: “{key}” has to be words")
        if len(card.get(key, "")) > (1024 if key == "path" else MOST_WORDS):
            raise ValueError(f"{kind}: “{key}” is too long")
    tint = card.get("tint", "")
    if tint and not (isinstance(tint, str) and (tint in TINTS or _HEX.fullmatch(tint))):
        raise ValueError(f"{kind}: there is no colour “{tint}”")
    wash = card.get("wash", "")
    if wash and not (isinstance(wash, str) and (wash in TINTS or _HEX.fullmatch(wash))):
        raise ValueError(f"{kind}: there is no colour “{wash}”")
    if card.get("size", "m") not in SIZES:
        raise ValueError(f"{kind}: size is one of {', '.join(SIZES)}")
    if kind in ("slider", "bar", "ring") and not _number(card.get("value"), 0, 1):
        raise ValueError(f"{kind}: its value goes from 0 to 1")
    if kind == "launch" and "left" in card and not _number(card["left"], 0, 1):
        raise ValueError("launch: how much is left goes from 0 to 1")
    more = card.get("more", [])
    if more and not (kind == "launch" and isinstance(more, list) and all(
            isinstance(one, list) and len(one) == 3 and all(isinstance(part, str) and len(part) <= MOST_WORDS for part in one) for one in more)):
        raise ValueError(f"{kind}: “more” is a list of [title, do, value]")
    if kind in ("button", "slider", "launch") and not card.get("do"):
        raise ValueError(f"{kind}: say what it does with “do”")
    if (kind == "button" or kind == "tile" and card.get("do")) and not (card.get("title") or card.get("tip")):
        raise ValueError(f"{kind}: without a title it needs a “tip”, or nobody can tell what it does")
    if kind in ("text", "line") and ("words" if kind == "text" else "title") not in card:
        raise ValueError(f"{kind}: it has no words")
    if not _number(card.get("lines", 1), 1, 6) or not _number(card.get("gap", 0), 0, 40) or not _number(card.get("cols", 0), 0, 12):
        raise ValueError(f"{kind}: lines, gap or cols is out of range")
    if not isinstance(card.get("value", ""), (str, int, float, bool)):
        raise ValueError(f"{kind}: its value has to be words or a number")
    if kind in _NESTED:
        items = card.get("items")
        if not isinstance(items, list):
            raise ValueError(f"{kind}: no items")
        for item in items:
            check(item, left, _deep + 1)
            if (item["t"] == "line") != (kind == "listing"):
                raise ValueError("a line belongs in a listing, and only lines do")
    return card


def _number(value, low: float, high: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high


def rgb(tint: str, fallback: str = "white") -> tuple:
    if tint in TINTS:
        return TINTS[tint]
    if isinstance(tint, str) and _HEX.fullmatch(tint):
        return tuple(int(tint[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return TINTS[fallback]
