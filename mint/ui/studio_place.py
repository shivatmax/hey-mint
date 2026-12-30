# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""In the options of "Customize your notch": how big a widget is, when it shows, and which ones take turns with it in its place.

    Size  Icon                [▫ ▯ ▭ ▢ …]
    Shows [Always v]
    In turns here
      (link)  Quick links     While one of its links shows · now
      (sun)   Weather         At all other hours
      ───▆▆▆▆──────────────  the day, in their colours: dragging on it shows how it looks then
    [Another widget at other hours v]

Place draws it into the sheet of the options (notch_studio.py) and asks the studio for every change. The rules: mint/widgets/boards.py
(turns) and hours.py.
"""

from __future__ import annotations

import datetime as dt

import AppKit

from mint import widgets
from mint.ui import gfx, notch_board
from mint.ui.card_view import draw_image, fill, lighter, shade, symbol
from mint.ui.when_rows import WHENS, WhenRows
from mint.widgets import boards, hours, kit

SIZE_WORDS = {"1x1": "Small", "2x1": "Wide", "1x2": "Tall", "2x2": "Large", "3x1": "Wider", "4x1": "Full width", "3x2": "Big",
              "4x2": "Huge", "1x3": "Taller", "2x3": "Larger", "0.5x1": "Icon", "1x0.5": "Slim", "0.5x0.5": "Tiny"}
MORNING = {"kind": "hours", "from": "09:00", "to": "12:00", "days": hours.ALL_DAYS}
LENT = {**MORNING, "lent": True}            # what join() gave: not the user's own choice, so leave() can take it back
STEP = 5                                    # minutes, for the line of the day
OTHERS = ("orange", "purple", "green", "pink", "blue", "amber", "teal")


def size_name(size) -> str:
    return SIZE_WORDS.get(str(size), str(size))


def in_order(sizes) -> list[str]:
    """The smallest first."""
    return sorted(sizes, key=lambda s: (kit.Size.of(s).w * kit.Size.of(s).h, s))


def size_image(size: str):
    """A size as a small box, in proportion to the others."""
    one = kit.Size.of(size)
    w, h = {0.5: 5.0}.get(one.w, 2.0 + 7.0 * one.w), {0.5: 4.0}.get(one.h, min(18.0, 8.0 * one.h))

    def draw(rect):
        AppKit.NSColor.blackColor().set()
        AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            AppKit.NSMakeRect((rect.size.width - w) / 2, (rect.size.height - h) / 2, w, h), 1.6, 1.6).fill()
        return True
    image = AppKit.NSImage.imageWithSize_flipped_drawingHandler_(AppKit.NSMakeSize(max(8.0, w), 18), False, draw)
    image.setTemplate_(True)
    image.setAccessibilityDescription_(size_name(size))
    return image


def face(widget, side: float = 26.0):
    """A widget as an app's icon: its symbol on its colour."""
    rgb = kit.rgb(widget.tint if widget is not None else "grey", "grey")

    def draw(rect):
        fill(3, 3, side, side, side * 0.27, AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*rgb, 1.0))
        shade(3, 3, side, side, side * 0.27, lighter(rgb, 0.4), 0.35, 0.0, 90.0)
        draw_image(symbol(widget.symbol if widget is not None else "questionmark", side * 0.46), 3, 3, side, side)
        return True
    return AppKit.NSImage.imageWithSize_flipped_drawingHandler_(AppKit.NSMakeSize(side + 7, side + 7), True, draw)


def title(one: dict) -> str:
    widget = widgets.get(one["w"])
    return widget.title if widget is not None else "Not installed any more"


def rests(one: dict) -> bool:
    widget = widgets.get(one["w"])
    return widget is not None and bool(widget.rests(widget.chosen(one["set"])))


def fills(one: dict) -> bool:
    """Does it leave no time for the ones after it?"""
    return not hours.timed(one) and not rests(one)


def words_for(item: dict, now: dt.datetime, say) -> dict:
    """{the id of each that takes turns here: when it shows, in a few words}."""
    out, full, on = {}, "", notch_board.whose_turn(item, now)
    for n, one in enumerate(boards.turns(item)):
        if full and (on is None or on["id"] != one["id"]):
            words = f"Never: {full} is always there"
        elif full:                                                          # (its links are hidden for today)
            words = f"While {full} has nothing to show"
        elif rests(one) and not hours.timed(one):
            words = "While it has something to show"
        elif not hours.timed(one):
            words = "At all other hours" if n else "All the time"
        else:
            words = hours.when_words(one, now, say)
        full = full or (title(one) if fills(one) else "")
        out[one["id"]] = words + (" · now" if on is not None and on["id"] == one["id"] else "")
    return out


def never(item: dict | None, ident: str) -> str:
    """What to say when this one is always there and others come after it ("" = it isn't, or none do)."""
    every = boards.turns(item) if item is not None else []
    n = next((n for n, one in enumerate(every) if one["id"] == ident), len(every))
    if not every[n + 1:] or not fills(every[n]):
        return ""
    return f"{title(every[n])} is always there now, so {title(every[n + 1])} never shows here. Choose hours for it."


def lanes(item: dict, day: dt.date) -> list[tuple]:
    """Who shows when on this day, for the line of the day: [(colour, [(from, to), ...]), ...]."""
    every, spans, before = boards.turns(item), {}, None
    known = {one["id"]: widgets.get(one["w"]) for one in every}
    chosen = {one["id"]: known[one["id"]].chosen(one["set"]) for one in every if known[one["id"]] is not None}
    midnight, most = dt.datetime.combine(day, dt.time()), 24 * 60 // STEP
    for n in range(most):
        at = midnight + dt.timedelta(minutes=STEP * n)
        on = boards.turn(item, at, lambda one, at=at: one["id"] in chosen and known[one["id"]].idle(chosen[one["id"]], at))
        on = on["id"] if on is not None else None
        if on is not None and on == before:
            spans[on][-1] = (spans[on][-1][0], (n + 1) / most)
        elif on is not None:
            spans.setdefault(on, []).append((n / most, (n + 1) / most))
        before = on
    out, used = [], set()
    for one in every:
        tint = known[one["id"]].tint if known[one["id"]] is not None else "grey"
        if tint in used:                                                    # (two of the same kind: another colour)
            tint = next((t for t in OTHERS if t not in used), tint)
        used.add(tint)
        if one["id"] in spans:
            out.append((kit.rgb(tint, "blue"), spans[one["id"]]))
    return out


def _free(every: list[dict], day: dt.date, start: int, end: int) -> bool:
    """Has none of these, or of the links in them, any time of its own between these hours, on any day of the week?"""
    timed = [one for turn in every for one in (turn, *(turn["set"].get("links") or () if turn["w"] == "links" else ()))]
    taken = [span for one in timed for n in range(7) for span in hours.spans(one, day + hours.DAY * n)]
    return not any(a < end / 24 - 1e-6 and b > start / 24 + 1e-6 for a, b in taken)


def link_hours(item: dict | None, ident: str, day: dt.date) -> dict | None:
    """The hours a new link of this widget begins with: some that no other one has, when others come after it (a link that is always there
    would hide them). None: always."""
    every = boards.turns(item) if item is not None else []
    n = next((n for n, one in enumerate(every) if one["id"] == ident), len(every))
    if not every[n + 1:] or hours.timed(every[n]):
        return None
    others = every[:n] + every[n + 1:]
    return MORNING if _free(others, day, 9, 12) else _free_hour(others, day)


def _free_hour(every: list[dict], day: dt.date) -> dict:
    """An hour of every day that none of these has, from noon on (they have them all: noon)."""
    hour = next((h for h in (*range(12, 24), *range(11, -1, -1)) if _free(every, day, h, h + 1)), 12)
    return {"kind": "hours", "from": f"{hour:02}:00", "to": f"{(hour + 1) % 24:02}:00", "days": hours.ALL_DAYS}


def join(board: dict, ident: str, widget) -> tuple[dict, str, str]:
    """This widget also has its turn in the place of `ident`. -> (the board, the one whose hours are to be set, what to say about it).
    Who was there alone all the time gets the morning, and the new one the rest of the day; later ones, and one with hours of its own like
    quick links, come before the one that has all other hours."""
    item = boards.place_of(board, ident)
    every = boards.turns(item) if item is not None else []
    full = next((n for n, one in enumerate(every) if fills(one)), None)
    if full is None:
        board, new = boards.add_turn(board, ident, widget)
        return board, new, f"{widget.title} shows here when nothing else does." if new else _full()
    if widget.rests(widget.chosen({})):                                     # (quick links: they come when one of them is due)
        board, new = boards.add_turn(board, ident, widget, full)
        return board, new, f"{widget.title} comes when it has something to show, {title(every[full])} the rest of the time." if new else _full()
    if full:
        board, new = boards.add_turn(board, ident, widget, full, _free_hour(every[:full], dt.date.today()))
        return board, new, f"Choose the hours of {widget.title}." if new else _full()
    board, new = boards.add_turn(board, ident, widget, full + 1)
    if not new:
        return board, "", _full()
    first = every[full]
    return boards.change(board, first["id"], when=dict(LENT)), first["id"], \
        f"{title(first)} shows from 9 to 12, {widget.title} at all other hours. Change the hours here."


def leave(board: dict, ident: str) -> tuple[dict, str]:
    """This one doesn't take turns any more. -> (the board, what to say about it). When it had all other hours, they go to the one that
    got only the morning for it, by join(): that one comes last from now on, so that the others keep theirs."""
    item, gone = boards.place_of(board, ident), boards.one_of(board, ident)
    board = boards.without_turn(board, ident)
    rest = [one for one in boards.turns(item) if one["id"] != ident] if gone is not None else []
    if rest[1:] and hours.timed(gone):
        return board, ""
    first = next((one for one in rest if one["when"].get("lent")), None)
    if first is None or any(fills(one) for one in rest):
        return board, ""
    rest = [*(one for one in rest if one is not first), {**first, "when": hours.ALWAYS}]
    return boards.with_turns(board, first["id"], rest), f"{title(first)} shows {'at all other hours' if rest[1:] else 'all the time'} again."


def _full() -> str:
    return f"{boards.MOST_TURNS} widgets can take turns in one place."


class Place(WhenRows):
    """The controls for one place on the board. (It keeps only those that don't know it: the others would keep each other in memory.)"""

    def __init__(self, studio, where: tuple[str, str], item: dict, one: dict) -> None:
        self.studio, self.where, self.item, self.one = studio, where, item, one
        self.when, self.sheet, self.status = one["when"], None, None
        self.listed, self.line = {}, None               # {id: its row}, the line of the day

    # --- what WhenRows needs

    def _on(self, control, fn):
        return self.studio._on(control, fn)

    def _put(self, key: str, control):
        self.sheet.addSubview_(control)
        return control

    def _label(self, words: str, x: float, y: float, w: float, dim: bool = False, bold: bool = False, size: float = 12, lines: int = 1):
        from mint.ui.notch_studio import _label
        label = _label(words, x, y, w, 17, size, bold=bold, dim=dim, lines=lines)
        self.sheet.addSubview_(label)
        return label

    def _popup(self, key: str, x: float, y: float, w: float, rows, at: int, name: str, chosen):
        popup = AppKit.NSPopUpButton.alloc().initWithFrame_pullsDown_(AppKit.NSMakeRect(x, y, w, 26), False)
        for row in rows:
            popup.menu().addItem_(AppKit.NSMenuItem.separatorItem() if row is None else
                                  AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(row[0], None, ""))
        popup.selectItemAtIndex_(at)
        popup.setAccessibilityLabel_(name)
        self._on(popup, lambda c: chosen(c.indexOfSelectedItem()))
        return self._put(key, popup)

    def when_now(self) -> dict:
        return self.when

    def when_is(self, new: dict, draw: bool) -> None:
        self.when = hours.clean_when({**new, "lent": False})
        self.studio.set_when(self.where, self.when, draw)
        if self.status is not None:
            self.status.setStringValue_(self.said())
        item = boards.place_of(self.studio.now, self.one["id"])
        if draw or item is None or self.line is None:
            return
        from mint.widgets.links import clock
        self.item, now = item, dt.datetime.now()
        for ident, words in words_for(item, now, clock).items():
            if ident in self.listed:
                self.listed[ident].say(words)
        self.line.show(lanes(item, now.date()))

    def said(self) -> str:
        """Now, or when it comes ("" = always)."""
        from mint.widgets.links import clock
        return hours.status_words({"when": self.when}, dt.datetime.now(), clock) if self.when["kind"] != "always" else ""

    # --- drawing

    def draw(self, sheet, y: float, w: float) -> float:
        self.sheet = sheet
        y = self._sizes(y, w)
        y = self._shows(y, w)
        y = self._turns(y, w)
        self.sheet = None
        return y

    def _sizes(self, y: float, w: float) -> float:
        now, sizes = self.item["size"], in_order(self.studio.sizes_of(self.item["id"]))
        if len(sizes) < 2:
            return y
        self._label("Size", 8, y, 60)
        name = self._label(size_name(now), w - 104, y, 100, dim=True, size=11.5)
        name.setAlignment_(AppKit.NSTextAlignmentRight)
        pick = AppKit.NSSegmentedControl.segmentedControlWithImages_trackingMode_target_action_(
            [size_image(s) for s in sizes], AppKit.NSSegmentSwitchTrackingSelectOne, None, None)
        pick.setSegmentDistribution_(AppKit.NSSegmentDistributionFillEqually)
        pick.setSelectedSegment_(sizes.index(now) if now in sizes else -1)
        for n, size in enumerate(sizes):
            pick.setToolTip_forSegment_(size_name(size), n)
        pick.setFrame_(AppKit.NSMakeRect(6, y + 20, w - 8, 26))
        pick.setAccessibilityLabel_("Size")
        pick.setAccessibilityValueDescription_(size_name(now))
        ident = self.item["id"]
        self._on(pick, lambda c: self.studio.resize_item(ident, sizes[c.selectedSegment()]))
        self._put("size", pick)
        y += 54
        widget = widgets.get(self.one["w"])
        key, most = widget.holds(kit.Size.of(now), widget.chosen(self.one["set"])) if widget is not None else ("", 0)
        if key and len(widget.chosen(self.one["set"])[key]) > most:
            self._label(f"This size shows {most} at a time." if most > 1 else "This size shows one at a time.", 8, y - 5, w - 16, dim=True, size=10.5)
            y += 14
        return y

    def _shows(self, y: float, w: float) -> float:
        kinds = [key for key, _ in WHENS]
        self._label("Shows", 8, y + 5, 60)
        self._popup("when", 70, y, w - 74, [(words, None) for _, words in WHENS], kinds.index(self.when["kind"]), "When it shows",
                    lambda n: self.set_when(kinds[n]))
        y += 32
        y += self.when_details(8, y, w - 14, 30.0)
        if self.when["kind"] != "always":
            self.status = self._label(self.said(), 8, y - 2, w - 16, dim=True, size=10.5)
            y += 18
        return y

    def _turns(self, y: float, w: float) -> float:
        from mint.ui.link_editor import MintDayLine, MintLinkRow
        from mint.widgets.links import clock
        every, now, slot, studio = boards.turns(self.item), dt.datetime.now(), self.item["id"], self.studio
        if len(every) > 1:
            self._label("In turns here", 8, y + 2, w - 16, bold=True)
            y += 22
            words = words_for(self.item, now, clock)
            for n, one in enumerate(every):
                row = MintLinkRow.row(w - (54 if n else 30), face(widgets.get(one["w"])), title(one), words[one["id"]],
                                      lambda i=one["id"]: studio.select(slot, i), f"The options of {title(one)}", one["id"] == self.one["id"])
                row.setFrameOrigin_(AppKit.NSMakePoint(4, y))
                self.sheet.addSubview_(row)
                self.listed[one["id"]] = row
                self._small("xmark", f"Take {title(one)} out of here", w - 30, y + 6, lambda _, i=one["id"]: studio.leave(self.where[0], i))
                if n:
                    self._small("chevron.up", f"Move {title(one)} up", w - 54, y + 6, lambda _, i=one["id"]: studio.move_up(self.where[0], i))
                y += 38
            line = MintDayLine.of(w - 14, lanes(self.item, now.date()), lambda at: studio.look_at_place(slot, at), "Who shows when today", len(every))
            line.setFrameOrigin_(AppKit.NSMakePoint(8, y + 2))
            self.sheet.addSubview_(line)
            self.line = line
            y += line.frame().size.height + 6
        words = "Add one more" if len(every) > 1 else "Another widget at other hours"
        more = AppKit.NSButton.buttonWithTitle_target_action_(words, None, None)
        more.setImage_(gfx.symbol("arrow.triangle.2.circlepath", 10))
        more.setImagePosition_(AppKit.NSImageLeading)
        more.setImageHugsTitle_(True)
        more.setBezelStyle_(AppKit.NSBezelStyleRounded)
        more.sizeToFit()
        more.setFrameOrigin_(AppKit.NSMakePoint(4, y))
        more.setToolTip_("It comes in the same place, when this one doesn’t show")
        more.setEnabled_(len(every) < boards.MOST_TURNS)
        self._on(more, lambda c: studio._menu(self.rows(), c))
        self.sheet.addSubview_(more)
        return y + 38

    def _small(self, name: str, tip: str, x: float, y: float, fn) -> None:
        button = AppKit.NSButton.buttonWithImage_target_action_(gfx.symbol(name, 9), None, None)
        button.setBordered_(False)
        button.setFrame_(AppKit.NSMakeRect(x, y, 24, 24))
        button.setToolTip_(tip)
        button.setAccessibilityLabel_(tip)
        self._on(button, fn)
        self.sheet.addSubview_(button)

    def rows(self) -> list:
        """The menu of what can come here: every widget there is in this size."""
        size, every = self.item["size"], sorted(widgets.every(), key=lambda one: one.title.lower())
        fits = [one for one in every if size in one.sizes]
        rows = [(one.title, lambda one=one: self.studio.join(self.where, one), one.about, one.symbol) for one in fits]
        return rows + ([None, (f"The others don’t come in this size ({size_name(size)})", None)] if len(fits) < len(every) else [])
