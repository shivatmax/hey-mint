# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Quick links: a page in the right browser and account, an app and something from its menus, a file, each at its own time of day.

What a link is and when it shows: spots.py. How it looks: faces.py. Opening it: mint/tools/quick_open.py. The window that makes
one: mint/ui/link_editor.py.
"""

import datetime as dt
import threading

from mint.core import prefs
from mint.widgets import kit
from mint.widgets.links import faces, spots

HIDDEN = "notch_links_hidden"                           # {a link's id: until when (seconds since 1970)}
SMALL = {(0.5, 1), (1, 0.5), (0.5, 0.5)}                # as small as a button: one link at a time
CARDS = {(1, 1): 1, (2, 1): 2, (1, 2): 3, (2, 2): 4, (4, 1): 4}         # how many fit with their details
ICONS = {(1, 1): 3, (2, 1): 6, (1, 2): 6, (2, 2): 12, (4, 1): 12}       # and as small icons
COLS = {(1, 1): 3, (2, 1): 6, (1, 2): 3, (2, 2): 6, (4, 1): 12}


def clock(at: dt.datetime) -> str:
    """12:00 or 12:00 PM, as on this Mac."""
    import Foundation
    if "f" not in _clock:
        _clock["f"] = Foundation.NSDateFormatter.alloc().init()
        _clock["f"].setDateStyle_(Foundation.NSDateFormatterNoStyle)
        _clock["f"].setTimeStyle_(Foundation.NSDateFormatterShortStyle)
    return str(_clock["f"].stringFromDate_(Foundation.NSDate.dateWithTimeIntervalSince1970_(at.timestamp())))


_clock: dict = {}


def hidden() -> dict:
    found = prefs.get(HIDDEN)
    return found if isinstance(found, dict) else {}


def name_of(one: dict) -> str:
    """Its name, or one that says what it is."""
    if one["title"].strip():
        return one["title"].strip()
    if one["kind"] == "app":
        return one["menu"][-1].rstrip("….") if one["menu"] else kit.app_name(one["what"]) if one["what"] else "App"
    if one["kind"] == "file":
        return one["what"].rstrip("/").rpartition("/")[2] or "File"
    if one["kind"] == "link":
        host = faces.parts(one["what"])[1]
        return host or one["what"] or "Link"
    return one["what"] or ("Ask" if one["kind"] == "ask" else "Shortcut")


def place_of(one: dict) -> str:
    """Where it opens, or what it does: the quiet words under its name."""
    if one["private"]:
        return "Private window"
    if one["account"] and one["kind"] in ("link", "app"):
        return one["account"]
    if one["kind"] == "app":
        said = " ▸ ".join(one["menu"]) if one["menu"] and one["title"] else kit.app_name(one["what"]) if one["menu"] or one["title"] else "Open"
        return said if said != name_of(one) else "Open"
    if one["in"]:
        return kit.app_name(one["in"])
    if one["kind"] == "link":
        return faces.parts(one["what"])[1] if one["title"].strip() else "Open"
    return {"file": "Open", "ask": f"Ask {prefs.name()}", "shortcut": "Shortcut"}[one["kind"]]


def launch(one: dict, now: dt.datetime, pictures: dict, details: bool = True) -> dict:
    """The block of one link."""
    face, on, name, place = faces.look(one, pictures), spots.window(one, now) or (None, None), name_of(one), place_of(one)
    left = 1.0 if on[1] is None else (on[1] - now).total_seconds() / max(60.0, (on[1] - on[0]).total_seconds()) if on[0] is not None else None
    until = spots.until_words(on[1], now, clock) if on[1] is not None else ""
    ask = one["kind"] == "ask"
    more = [["Copy the link", "copy", one["id"]]] if one["kind"] == "link" else []
    more += [[f"Hide it until {clock(dt.datetime.fromtimestamp(spots.hide_until(one, now)))}" if until and one["when"]["kind"] != "until" else
              "Hide it for today", "hide", one["id"]], ["Change it", "customize", one["id"]]]
    return kit.launch("ask" if ask else "open", name, " · ".join(filter(None, (until, place))) if details else "",
                      value=one["what"] if ask else one["id"], symbol=face["symbol"], letter=face["letter"], tint=face["tint"], app=face["app"],
                      path=face["path"], badge=one["in"] if one["kind"] == "link" else "",
                      mark=one["account"][:1].upper() if one["kind"] == "app" and one["account"] else "",
                      left=left if until else None, soon=bool(until) and (on[1] - now).total_seconds() <= 600,
                      tip=f"{name}: {', '.join(filter(None, (place, until)))}", more=more)


def later(at: dt.datetime, day: str, size, symbol: str, name: str = "") -> dict:
    """Nothing shows now, on a card as small as a button: when it does again."""
    said = clock(at) if not day else day
    if size.w >= 1:
        return kit.row(kit.icon(symbol, "grey", "s"), kit.text(name or "Hidden", "s", dim=True), kit.space(), kit.text(said, "s", dim=True), gap=5)
    words = kit.text(said, "s", dim=True, align="center")
    return kit.column(kit.icon(symbol, "grey"), words, gap=4) if size.h >= 1 else kit.column(words)


def _room(table: dict, size) -> int:
    return table.get(tuple(size), size.w * (3 if size.h > 1 else 1) if table is CARDS else 3 * size.w * size.h)


class Links(kit.Widget):
    id, title, symbol, tint = "links", "Quick links", "link", "blue"
    about = "Links, apps and files you open often, each at its own time of day."
    group = "Work"
    sizes = ("0.5x1", "1x1", "2x1", "1x2", "2x2", "4x1", "1x0.5", "0.5x0.5")
    every = 20.0
    options = (kit.links("links", "Your links"),
               kit.choice("look", "Look", (("", "What fits"), ("cards", "With details"), ("icons", "Small icons")), ""),
               kit.switch("pictures", "Pictures from the websites", True,
                          "Asks the website of a link for its picture. Nothing else is sent."))

    def read(self, chosen):
        links, wanted = chosen["links"], chosen["pictures"]
        if wanted and faces.missing(links):                 # (on its own: a slow website must not hold up the card or a click)
            _ask_websites(links)
        return {"now": dt.datetime.now(), "hidden": hidden(), "pictures": faces.kept(links) if wanted else {}}

    def sample(self):
        def one(ident, title, what, tint="", symbol="", kind="link", **more):
            return spots.clean({"id": ident, "title": title, "kind": kind, "what": what, "tint": tint, "symbol": symbol, **more})
        return {"now": dt.datetime(2026, 9, 9, 10, 0), "hidden": {}, "pictures": {}, "links": [
            one("a", "Standup", "https://meet.google.com/abc", account="Work", when={"kind": "hours", "from": "09:00", "to": "12:00"}, **{"in": "com.google.Chrome"}),
            one("b", "New note", "com.apple.Notes", kind="app", menu=["File", "New Note"]),
            one("c", "Plan", "https://docs.google.com/document/d/1"), one("d", "Invoices", "/Invoices", kind="file")]}

    def idle(self, chosen, now):
        return not spots.showing(chosen["links"], now, hidden())

    def rests(self, chosen):
        return all(spots.timed(one) for one in chosen["links"])

    def holds(self, size, chosen):
        return "links", 1 if size.small else _room(CARDS if chosen["look"] == "cards" else ICONS, size)

    def seen_at(self, state, at):
        return {**state, "now": at}

    def card(self, state, size, chosen):
        links = chosen["links"] or state.get("links", [])
        if not links:
            if size.small:
                return kit.button("customize", "Add" if size.w < 1 else "Add a link", "plus", value="new", tint="blue", soft=True, tip="Add a link")
            if size == (1, 1):
                return kit.row(kit.space(), kit.button("customize", "Add a link", "plus", value="new", tint="blue"), kit.space())
            return kit.message("Links and apps you open often.", "Add a link", "customize", "link" if size.h > 1 else "", "new")
        now = state.get("now") or dt.datetime.now()
        shown = spots.showing(links, now, state.get("hidden", {}))
        if not shown:
            after = spots.next_up(links, now)
            back = [state["hidden"][one["id"]] for one in links if spots.window(one, now) is not None]      # (they are only hidden)
            if back and (after is None or min(back) <= after[1].timestamp()):
                at = dt.datetime.fromtimestamp(min(back))
                day = spots.day_word(at, now)
                if size.small:
                    return later(at, day, size, "moon.zzz.fill")
                return kit.message(f"Hidden until {'midnight' if at.time() == dt.time() else clock(at) if not day else f'{day} {clock(at)}'}.")
            if after is None:
                return kit.button("customize", "Add" if size.w < 1 else "Add a link", "plus", value="new", tip="Add a link") if size.small else \
                    kit.message("Nothing to show now.", "Add a link", "customize", value="new")
            one, at = after
            day = spots.day_word(at, now)
            if size.small:
                return later(at, day, size, "clock", name_of(one))
            return kit.message(f"{name_of(one)} {'at' if not day else day} {clock(at)}", symbol="clock" if size.h > 1 else "")
        if size.small:
            return launch(spots.fit(shown, 1)[0], now, state.get("pictures", {}), size.w >= 1)
        cards = _room(CARDS, size)
        small = chosen["look"] == "icons" or chosen["look"] != "cards" and len(shown) > cards
        fits = spots.fit(shown, _room(ICONS, size) if small else cards)
        blocks = [launch(one, now, state.get("pictures", {}), not small) for one in fits]
        cols = min(len(blocks), COLS.get(tuple(size), 3 * size.w)) if small else 1 if size.w == 1 else 2 if len(blocks) == 4 and size.h > 1 else len(blocks)
        return kit.grid(*blocks, cols=cols, gap=6)

    def do(self, action, value, chosen):
        one = next((one for one in chosen["links"] if one["id"] == value), None)
        if one is None:
            return "This link isn’t here any more."
        if action == "copy":
            import AppKit
            board = AppKit.NSPasteboard.generalPasteboard()
            board.clearContents()
            board.setString_forType_(one["what"], AppKit.NSPasteboardTypeString)
            return None
        if action == "hide":
            now = dt.datetime.now()
            until = spots.hide_until(one, now)
            prefs.update(HIDDEN, lambda kept: {**{k: v for k, v in (kept if isinstance(kept, dict) else {}).items()
                                                  if isinstance(v, (int, float)) and v > now.timestamp()}, one["id"]: until})
            return None
        from mint.tools import quick_open
        return quick_open.run(one)


_asking = threading.Lock()                              # websites are asked one after another


def _ask_websites(links: list[dict]) -> None:
    """Fetches the pictures that are missing, on a thread; the next reading has them."""
    if not _asking.acquire(blocking=False):
        return

    def work():
        try:
            for host in faces.missing(links):
                faces.fetch(next(one["what"] for one in links if faces.wants(one) == host))
        finally:
            _asking.release()
    threading.Thread(target=work, daemon=True, name="site-pictures").start()

WIDGET = Links()
