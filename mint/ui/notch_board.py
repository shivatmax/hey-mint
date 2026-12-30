# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The notch's Board tab: the widgets the user put there (mint/widgets), on as many boards as they like.

    [music      ] [next events   ]
    [clock] [timer] [sound, light]
     Everyday · Work · Focus                      (✎)

The names under it change boards; so does a swipe sideways. A board longer than the notch is tall scrolls. The pencil opens
"Customize your notch" (notch_studio.py), which draws its preview with the same Board and Live as here.

Widgets can take turns in one place (boards.turns): the board shows the one whose time it is, and looks again every few seconds.

The API the notch uses, as for its other tabs: view(width) -> (NSView, update), width() and height() for what shows now,
available(), and the hooks below. A widget is read only while it is visible, on a thread of its own.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import time

import AppKit
import objc
import Quartz
from PyObjCTools import AppHelper

from mint import widgets
from mint.core import prefs
from mint.ui import gfx, kinetics, notch_follow
from mint.ui.card_view import PAD_X, MintCardView
from mint.widgets import boards, home, kit, moments

log = logging.getLogger("mint.ui.notch_board")

PREF = "notch_boards_on"
CELL_W, CELL_H, GAP = 148.0, 66.0, 8.0
HOME_CELL = 176.0                  # on Home: two of them are as wide as Mint's pane there
TOP, FOOT, SIDE = 4.0, 30.0, 12.0
OWN_Y = 6.0                        # above and below a widget's own view on its card
SWIPE = 45.0                       # points sideways that change the board
TURNS = 10.0                       # s between looks at whose turn it is
SLOW = 20.0                        # s a reading may take before the widget says that it doesn't answer

on_customize = None                # set by the notch: opens the studio; on_customize(a widget's id or "", board id)
on_go = None                       # on_go("tab:agents"): another tab of the notch, or "settings:clipboard"
on_ask = None                      # on_ask(words): said to Mint, as if typed
_pane = None


def available() -> bool:
    return prefs.get(PREF) is not False


def board_width(cols: int, cell: float = CELL_W) -> float:
    return cols * cell + (cols - 1) * GAP


def homely(board: dict) -> bool:
    """Is it Home, or what Home shows with an app (moments.py): a board with Mint on it?"""
    return board["id"] == home.ID or "apps" in board


def cell_of(board: dict) -> float:
    return HOME_CELL if homely(board) else CELL_W


def pack(board: dict) -> list:
    return boards.pack(board["items"], board["cols"], home.MINT if homely(board) else ())


def board_height(rows: int) -> float:
    return rows * CELL_H + (rows - 1) * GAP


def width() -> float:
    """The notch's width for the board that shows."""
    return board_width(_now()["cols"]) + 2 * SIDE


def height() -> float:
    return TOP + board_height(_now()["rows"]) + FOOT


_kept: dict = {"of": None, "board": None}


def _now() -> dict:
    """The board that shows (asked for many times a second: looked at again only when the setting changed)."""
    _follow()
    of = (id(prefs.get(boards.PREF)), prefs.get(boards.NOW), _changes[0])
    if _kept["of"] != of:
        _kept.update(of=of, board=boards.current())
    return _kept["board"]


_changes = [0]


# --- the widgets of one board, kept up to date ---------------------------------------------------------------------------------------

class Item:
    """One widget on a board: its view, what it was read as, and what was asked of it."""

    def __init__(self, item: dict, w: float, h: float, board: str = "") -> None:
        self.board = board
        self.id, self.size = item["id"], kit.Size.of(item["size"])              # (the place's id, and the widget's own: boards.turns)
        self.turn = item.get("turn", item["id"])
        self.widget = widgets.get(item["w"])
        self.saved = item["set"]
        self.view = MintCardView.make(w, h, self.widget.title if self.widget else "")
        self.view.act = self.act
        self.state: dict = {}
        self.reading, self.read_at = False, -1e9
        self.changed_at = -1e9                      # when a press last ended: a reading that began before must not undo it
        self.jobs: list = []                        # [(do, value)] waiting for the worker
        self.working = False
        self.at = None                              # a time to show it at, instead of now (while the line of the day is dragged)
        self.preview = False                        # in the gallery: made-up values, nothing is read or done
        self.gone = False
        self.after = None                           # called on the main thread when something was pressed and done
        self.lock = threading.Lock()
        self.own: tuple | None = None               # (size, update, drop) of the widget's own view, while it shows one (kit.Widget.view)

    def drop(self) -> None:
        """It isn't shown any more. (View and item know each other: AppKit objects are only freed when that is cut.)"""
        self.gone = True
        self._no_own()
        self.view.act = self.after = None
        self.view.removeAllToolTips()
        self.view.removeFromSuperview()

    @property
    def chosen(self) -> dict:
        return {**self.widget.chosen(self.saved), "_id": f"{self.board}-{self.turn}"}

    def _no_own(self) -> None:
        own, self.own = self.own, None
        if own is not None:
            self.view.host(None)
            own[2]()

    def _draw_own(self) -> bool:
        """Does the widget show a view of its own? (Made once for each size it has.)"""
        if self.widget is None or self.preview or type(self.widget).view is kit.Widget.view:
            return False
        size = self.view.bounds().size
        size = size.width, size.height
        try:
            if self.widget.allowed():
                if self.own is None or self.own[0] != size:
                    self._no_own()
                    made = self.widget.view(size[0] - 2 * PAD_X, size[1] - 2 * OWN_Y)
                    if made is None:                        # (not in this size)
                        return False
                    view, update, drop = made
                    self.own = size, update, drop
                    self.view.host(view)
                    view.setFrameOrigin_(AppKit.NSMakePoint(PAD_X, OWN_Y))
                return True
        except Exception:
            log.warning("the widget %s has no view", self.widget.id, exc_info=True)
            self._no_own()
            self.view.show(kit.message("This widget has a problem."))
            return True
        self._no_own()
        return False

    def draw(self) -> None:
        if self._draw_own():
            return
        if self.widget is None:
            card = kit.message("This widget isn’t installed any more.")
        else:
            try:
                state = self.state if self.at is None else self.widget.seen_at(self.state, self.at)
                card = kit.check(self.widget.card(state, self.size, self.chosen))
            except Exception:
                log.warning("the widget %s can't be drawn", self.widget.id, exc_info=True)
                card = kit.message("This widget has a problem.")
        self.view.show(card)

    # --- reading

    def due(self, now: float) -> bool:
        if self.widget is None or self.preview or self.reading or self.working or self.gone:
            return False
        return now - self.read_at >= (self.widget.every or 1e8)

    def read(self) -> None:
        self.reading, self.read_at = True, time.monotonic()
        began, chosen = self.read_at, self.chosen

        def work():
            state = None
            try:
                state = self.widget.read(chosen)
            except Exception:
                log.warning("the widget %s can't be read", self.widget.id, exc_info=True)
            AppHelper.callAfter(self.got, state, began)
        threading.Thread(target=work, daemon=True, name=f"widget-{self.widget.id}").start()

    def no_answer(self) -> None:
        self.view.show(kit.message(f"{self.widget.title} doesn’t answer."))

    def got(self, state, began: float) -> None:
        self.reading = False
        if self.gone:
            return
        if state is None:
            if not self.state:
                self.no_answer()
            return
        if self.changed_at > began or self.working:
            self.read_at = -1e9                     # something was pressed meanwhile: look again
            return
        self.state = state
        self.draw()

    # --- pressing

    def act(self, do: str, value, final: bool) -> None:
        """Main thread. What was pressed goes to the widget, one after another; of a slider only the newest value."""
        if self.widget is None or self.preview:
            return
        if do == "go":
            if value:
                on_go and on_go(str(value))
            else:
                on_customize and on_customize(self.turn, self.board)
            return
        if do == "customize":                       # one of the things in it, like one of the quick links
            on_customize and on_customize(f"{self.turn}/{value}", self.board)
            return
        if do == "ask":
            on_ask and on_ask(str(value))
            return
        with self.lock:
            if self.jobs and self.jobs[-1][0] == do and isinstance(value, float):
                self.jobs[-1] = (do, value)
            else:
                self.jobs.append((do, value))
            if self.working:
                return
            self.working = True
        threading.Thread(target=self._work, daemon=True, name=f"widget-{self.widget.id}-do").start()

    def _work(self) -> None:
        problem, state, chosen = None, None, self.chosen
        while True:
            with self.lock:
                if not self.jobs:
                    self.working = False
                    break
                do, value = self.jobs.pop(0)
            try:
                problem = self.widget.do(do, value, chosen)
            except Exception:
                log.warning("the widget %s: %s failed", self.widget.id, do, exc_info=True)
                problem = "That didn’t work."
        try:
            state = self.widget.read(chosen)
        except Exception:
            log.debug("widget %s after a press", self.widget.id, exc_info=True)
        AppHelper.callAfter(self._done, state, problem)

    def _done(self, state, problem) -> None:
        if self.gone:
            return
        self.changed_at = time.monotonic()
        if state is not None and not self.working:
            self.state, self.read_at = state, self.changed_at
            self.draw()
        if problem:
            self.view.say(str(problem))
        elif self.after is not None:
            self.after()


class Live:
    """Keeps a board's widgets up to date while `seen()` is true, and does nothing at all otherwise."""

    def __init__(self, seen) -> None:
        self.seen, self.items = seen, []
        self.turn, self.next_at = 0, None           # the timer that counts, and when it fires (None: there is none)
        self.before = lambda: 0.0                   # called first, each time: -> how soon it wants to be called again (0: no matter)

    def update(self) -> None:
        soon, now = self.before(), time.monotonic()
        for item in self.items:
            if item.due(now):
                item.read()
            elif item.reading and not item.state and now - item.read_at > SLOW:
                item.no_answer()                    # (when it does answer, that shows)
        paces = [item.widget.every for item in self.items if item.widget is not None and item.widget.every] + ([soon] if soon else [])
        if not paces:
            return
        pace = max(1.0, min(paces))
        if self.next_at is None or now + pace < self.next_at - 0.1:         # (a quicker widget came: don't wait for the slow one)
            self.turn, self.next_at = self.turn + 1, now + pace
            AppHelper.callLater(pace, self._again, self.turn)

    def _again(self, turn: int) -> None:
        if turn != self.turn:
            return
        self.next_at = None
        if self.seen():
            self.update()

    def fresh(self) -> None:
        """Shown again: everything is looked at once more (what it was stays until then)."""
        for item in self.items:
            if not item.reading:
                item.read_at = min(item.read_at, time.monotonic() - (item.widget.every if item.widget else 0) - 0.001) \
                    if item.widget is not None and item.widget.every else -1e9
        self.update()


def idle(one: dict, now: dt.datetime) -> bool:
    """Has this widget (one of boards.turns) nothing to show at this moment?"""
    widget = widgets.get(one["w"])
    try:
        return widget is not None and bool(widget.idle(widget.chosen(one["set"]), now))
    except Exception:
        log.warning("the widget %s can't say if it is idle", one["w"], exc_info=True)
        return False


def whose_turn(item: dict, now: dt.datetime | None = None) -> dict | None:
    """The widget that shows in this place, now or at another moment. None: nobody's time."""
    now = now or dt.datetime.now()
    return boards.turn(item, now, lambda one: idle(one, now))


class MintBoardFlat(AppKit.NSView):
    def isFlipped(self):
        return True


class MintBoardScroll(AppKit.NSScrollView):
    """Up and down it scrolls; sideways it asks for the next board, once per swipe."""

    through = False                     # on Home: what isn't a widget lets the clicks through to Mint's buttons under it

    def hitTest_(self, point):
        hit = objc.super(MintBoardScroll, self).hitTest_(point)
        return None if self.through and (hit is self or hit is self.documentView() or hit is self.contentView()) else hit

    def scrollWheel_(self, event):
        if event.phase() == AppKit.NSEventPhaseBegan or event.phase() == AppKit.NSEventPhaseMayBegin:
            self.gone, self.sideways, self.told = 0.0, None, False
        if event.phase() == 0 and event.momentumPhase() == 0:                  # a mouse wheel: no swipes
            if self.tall:
                objc.super(MintBoardScroll, self).scrollWheel_(event)
            return
        dx, dy = event.scrollingDeltaX(), event.scrollingDeltaY()
        if getattr(self, "sideways", None) is None and (dx or dy):
            self.sideways = abs(dx) > abs(dy)
        if not getattr(self, "sideways", False):
            if self.tall:
                objc.super(MintBoardScroll, self).scrollWheel_(event)
            return
        if event.momentumPhase() or self.told:
            return
        self.gone += dx
        if abs(self.gone) > SWIPE:
            self.told = True
            self.swiped(-1 if self.gone > 0 else 1)


class Board:
    """The widgets of a board as views, on a scrolling sheet. Views stay when the board changes around them."""

    def __init__(self, seen=None, swiped=None) -> None:
        self.sheet = MintBoardFlat.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 10, 10))
        self.view = MintBoardScroll.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 10, 10))
        self.view.gone, self.view.told, self.view.sideways, self.view.tall = 0.0, False, None, False
        self.view.swiped = swiped or (lambda way: None)
        self.view.setDrawsBackground_(False)
        self.view.setHasVerticalScroller_(True)
        self.view.setScrollerStyle_(AppKit.NSScrollerStyleOverlay)
        self.view.setAutohidesScrollers_(True)
        self.view.setBorderType_(AppKit.NSNoBorder)
        self.view.setVerticalScrollElasticity_(AppKit.NSScrollElasticityAllowed)
        self.view.setHorizontalScrollElasticity_(AppKit.NSScrollElasticityNone)
        self.view.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua))
        self.view.setWantsLayer_(True)
        self.view.setDocumentView_(self.sheet)
        self.items: dict[str, Item] = {}
        self.board = None
        self.empty = None
        self.live = Live(seen or (lambda: False))
        self.live.before = self.look_again
        self.choose = whose_turn                    # choose(item) -> the one of boards.turns(item) that shows, or None
        self.chosen: dict = {}                      # {a place's id: the id of the one that shows there, or ""}

    def look_again(self) -> float:
        """Is it another one's turn now? -> s until it has to be asked again (0: nobody takes turns here)."""
        if self.board is None or not any(map(boards.takes_turns, self.board["items"])):
            return 0.0
        held = any(one.view.down >= 0 for one in self.items.values())           # (nothing changes under the finger)
        if not held and self._turns() != self.chosen:
            self.show(self.board)
        return TURNS

    def look_now(self) -> None:
        """The same, and who comes is read at once."""
        before = self.chosen
        self.look_again()
        if self.chosen != before and self.live.seen():
            self.live.update()

    def _turns(self) -> dict:
        return {item["id"]: (self.choose(item) or {"id": ""})["id"] for item in self.board["items"]}

    def show(self, board: dict, moving: bool = False) -> None:
        """Lay it out. moving: the views glide to their new places."""
        same = self.board is not None and self.board["id"] == board["id"]
        self.board = board
        self.chosen, known = self._turns(), {one.turn: one for one in self.items.values()} if same else {}
        cell = cell_of(board)
        w, h = board_width(board["cols"], cell), board_height(board["rows"])
        self.view.setFrameSize_(AppKit.NSMakeSize(w, h))
        packed = pack(board)
        used = max([r + ih for _, _, r, _, ih in packed] or [0])
        self.view.tall = used > board["rows"]
        self.sheet.setFrameSize_(AppKit.NSMakeSize(w, max(h, board_height(used) if used else h)))
        keep, now = {}, {}
        for item, c, r, iw, ih in packed:
            fw, fh = board_width(iw, cell), board_height(ih)
            now[item["id"]] = (c, r, iw, ih)
            its = next((one for one in boards.turns(item) if one["id"] == self.chosen[item["id"]]), None)
            if its is None:                                 # (nobody's time: the place stays free)
                continue
            old, size = known.get(its["id"]), kit.Size(iw, ih)
            item = {"id": item["id"], "turn": its["id"], "w": its["w"], "set": its["set"]}
            if old is not None and (old.widget.id if old.widget else None) == item["w"] and old.widget is not None:
                one = old
                one.id = item["id"]
                if one.saved != item["set"] or one.size != size:
                    one.saved, one.size, one.read_at = item["set"], size, -1e9
                    one.view.setFrameSize_(AppKit.NSMakeSize(fw, fh))
                    one.draw()
            else:
                one = Item({**item, "size": str(size)}, fw, fh, board["id"])
                kept = _states.get((board["id"], item["turn"], item["w"]))
                one.state, one.after = kept or {}, self.look_now
                one.draw()
                self.sheet.addSubview_(one.view)
                if same and self.live.seen() and not kinetics.reduce_motion():
                    one.view.setAlphaValue_(0.0)            # (it comes in the place of another one)
                    one.view.animator().setAlphaValue_(1.0)
                old = None
            spot = AppKit.NSMakePoint(c * (cell + GAP), r * (CELL_H + GAP))
            if old is not None and moving and not kinetics.reduce_motion():
                one.view.animator().setFrameOrigin_(spot)
            else:
                one.view.setFrameOrigin_(spot)
            keep[item["id"]] = one
        for one in self.items.values():
            if keep.get(one.id) is not one:
                self._keep_state(one)
                one.drop()
        self.items, self.cells = keep, now
        self.live.items = list(keep.values())
        self._empty(not board["items"], board_width(2, cell) + GAP if homely(board) else 0.0, w, h)
        if not same:
            self.sheet.scrollPoint_(AppKit.NSMakePoint(0, 0))

    def _empty(self, on: bool, x: float, w: float, h: float) -> None:
        """Words where the widgets go. x: they begin there (on Home, beside Mint)."""
        if not on:
            if self.empty is not None:
                self.empty.removeFromSuperview()
                self.empty = None
            return
        if self.empty is None:
            self.empty = MintCardView.make(w - x, h, "No widgets yet")
            self.empty.act = lambda do, value, final: on_customize and on_customize("", self.board["id"])
            self.empty.show(kit.message("Put here what you use." if x else "This board is empty. Put on it what you use.", "Add widgets", "go",
                                        "square.grid.2x2"))
            self.sheet.addSubview_(self.empty)
        self.empty.setFrame_(AppKit.NSMakeRect(x, 0, w - x, h))

    def drop(self) -> None:
        """For good: the studio was closed."""
        for one in self.items.values():
            one.drop()
        if self.empty is not None:
            self.empty.act = None
        self.items, self.live.items, self.live.seen = {}, [], lambda: False
        self.board, self.live.before, self.choose = None, lambda: 0.0, whose_turn
        self.view.swiped = None
        self.view.setDocumentView_(None)

    def keep_states(self) -> None:
        """What each widget last knew, for the next time this board shows: it opens with something on it."""
        if self.board is not None:
            for one in self.items.values():
                self._keep_state(one)

    @staticmethod
    def _keep_state(one: Item) -> None:
        if one.state and one.widget is not None:
            _states[one.board, one.turn, one.widget.id] = one.state
        while len(_states) > 60:
            _states.pop(next(iter(_states)))


_states: dict = {}


# --- the tab ----------------------------------------------------------------------------------------------------------------------------

class MintBoardChip(AppKit.NSView):
    """A board's name, or the pencil: a small capsule to click."""

    def isFlipped(self):
        return True

    def acceptsFirstMouse_(self, event):
        return True

    def hitTest_(self, point):
        return self if objc.super(MintBoardChip, self).hitTest_(point) is not None else None

    def updateTrackingAreas(self):
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)
        self.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingActiveAlways, self, None))
        objc.super(MintBoardChip, self).updateTrackingAreas()

    def mouseEntered_(self, event):
        self.paint(True)

    def mouseExited_(self, event):
        self.paint(False)

    @objc.python_method
    def paint(self, over: bool) -> None:
        alpha = 0.16 if self.on else 0.10 if over else 0.0
        self.layer().setBackgroundColor_(Quartz.CGColorCreateSRGB(1, 1, 1, alpha))
        ink = AppKit.NSColor.colorWithWhite_alpha_(1.0, 0.95 if self.on else 0.8 if over else 0.5)
        for part in self.subviews():
            if isinstance(part, AppKit.NSImageView):
                part.setContentTintColor_(ink)
            else:
                part.setTextColor_(ink)

    def mouseDown_(self, event):
        pass

    def mouseUp_(self, event):
        if AppKit.NSPointInRect(self.convertPoint_fromView_(event.locationInWindow(), None), self.bounds()):
            self.pressed()

    def accessibilityPerformPress(self):
        self.pressed()
        return True


def chip(words: str, on: bool, pressed, name: str = "", tip: str = ""):
    """A capsule with words, or with a symbol (`name`)."""
    view = MintBoardChip.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 26, 20))
    view.on, view.pressed = on, pressed
    view.setWantsLayer_(True)
    view.layer().setCornerRadius_(10)
    x = 10.0
    if name:
        art = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(7, 2, 14, 16))
        art.setImage_(gfx.symbol(name, 10))
        view.addSubview_(art)
        x = 25.0
    if words:
        label = AppKit.NSTextField.labelWithString_(words)
        label.setFont_(AppKit.NSFont.systemFontOfSize_weight_(10.5, AppKit.NSFontWeightSemibold))
        label.sizeToFit()
        label.setFrameOrigin_(AppKit.NSMakePoint(x, (20 - label.frame().size.height) / 2))
        view.addSubview_(label)
        x += label.frame().size.width + 9
    view.setFrameSize_(AppKit.NSMakeSize(max(x + (3 if not words else 0), 28), 20))
    view.setAccessibilityElement_(True)
    view.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
    view.setAccessibilityLabel_(tip or words)
    if on:
        view.setAccessibilityValue_("showing now")
    if tip:
        view.setToolTip_(tip)
    view.paint(False)
    return view


class Pane:
    def __init__(self) -> None:
        self.view = MintBoardFlat.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, width() - 2 * SIDE, height()))
        self.view.setWantsLayer_(True)
        self.board = Board(self.visible, self.next)
        self.view.addSubview_(self.board.view)
        self.foot: list = []
        self.showing = None
        self.build()

    def visible(self) -> bool:
        window = self.view.window()
        return window is not None and window.isVisible() and not self.view.isHiddenOrHasHiddenAncestor()

    def build(self, way: int = 0) -> None:
        """Lay out the board that is chosen now. way: it came from that side (-1, 1)."""
        board, every = boards.current(), boards.all_boards()
        signs = (board, [(b["id"], b["name"]) for b in every])
        if signs == self.showing:
            return
        before, self.showing = self.showing, signs
        self.board.keep_states()
        w, h = board_width(board["cols"]), board_height(board["rows"])
        if self.view.superview() is None or self.view.isHidden():
            self.view.setFrameSize_(AppKit.NSMakeSize(w, height()))
        else:                                        # its top stays where it is: the notch hangs from there
            old = self.view.frame()
            self.view.setFrame_(AppKit.NSMakeRect(old.origin.x + (old.size.width - w) / 2, AppKit.NSMaxY(old) - height(), w, height()))
        self.board.show(board, moving=self.visible())
        self.board.view.setFrameOrigin_(AppKit.NSMakePoint(0, TOP))
        if before is not None and before[0]["id"] != board["id"] and self.visible() and not kinetics.reduce_motion():
            slide = Quartz.CATransition.animation()
            slide.setType_(Quartz.kCATransitionPush)
            slide.setSubtype_(Quartz.kCATransitionFromLeft if way < 0 else Quartz.kCATransitionFromRight)
            slide.setDuration_(0.28)
            slide.setTimingFunction_(Quartz.CAMediaTimingFunction.functionWithName_(Quartz.kCAMediaTimingFunctionEaseOut))
            self.board.view.layer().addAnimation_forKey_(slide, "board")
        for one in self.foot:
            one.removeFromSuperview()
        self.foot = []
        y, room = TOP + h + 7, w - 40
        x = 0.0
        if len(every) > 1:
            for one in self.chips(every, board["id"], room):
                one.setFrameOrigin_(AppKit.NSMakePoint(x, y))
                x += one.frame().size.width + 3
                self.foot.append(one)
        pen = chip("" if len(every) > 1 else "Customize", False, lambda: on_customize and on_customize("", board["id"]), "pencil",
                   "Customize your notch")
        pen.setFrameOrigin_(AppKit.NSMakePoint(w - pen.frame().size.width, y))
        self.foot.append(pen)
        for one in self.foot:
            self.view.addSubview_(one)

    def chips(self, every: list[dict], now: str, room: float) -> list:
        """The names that fit, always with the one that shows and its neighbours."""
        made = [chip(b["name"], b["id"] == now, lambda i=b["id"]: self.pick(i)) for b in every]
        first = last = next(n for n, b in enumerate(every) if b["id"] == now)
        used = made[first].frame().size.width
        while True:
            more = [n for n in (last + 1, first - 1) if 0 <= n < len(made) and used + 3 + made[n].frame().size.width <= room]
            if not more:
                return made[first:last + 1]
            used += 3 + made[more[0]].frame().size.width
            first, last = min(first, more[0]), max(last, more[0])

    def pick(self, ident: str) -> None:
        every = [b["id"] for b in boards.all_boards()]
        was = boards.current()["id"]
        if ident == was:
            return
        boards.pick(ident)
        _changes[0] += 1
        self.build(1 if every.index(ident) > every.index(was) else -1)
        self.board.live.fresh()
        gfx.kick()

    def next(self, way: int) -> None:
        every = [b["id"] for b in boards.all_boards()]
        if len(every) < 2:
            return
        at = every.index(boards.current()["id"]) + way
        if 0 <= at < len(every):
            from mint.ui import feel
            feel.haptic("alignment")
            self.pick(every[at])

    def update(self, *_) -> None:
        """Main thread, when the tab shows."""
        self.build()
        self.board.live.fresh()


# --- the widgets on Home ---------------------------------------------------------------------------------------------------------------

_home_kept: dict = {"of": None, "home": None}
_home_pane = None


def home_now() -> dict:
    """Home as the user made it, or as it is with the app in front (asked for at every tick, as _now())."""
    _follow()
    one = notch_follow.follow.moment()
    of = (prefs.get(home.PREF), prefs.get(home.SIDE), prefs.get(home.ROUND), one, _changes[0])
    if _home_kept["of"] != of:
        made = home.now()
        _home_kept.update(of=of, home=one and moments.on_home(one, made) or made)
    return _home_kept["home"]


def home_width() -> float:
    return board_width(home_now()["cols"], HOME_CELL)


def home_height() -> float:
    return TOP + board_height(home_now()["rows"])


class HomePane:
    """Home's widgets: a sheet over the whole of Home, with nothing where Mint is."""

    def __init__(self) -> None:
        self.board = Board(self.visible)
        self.view = self.board.view
        self.view.through = True
        self.showing = None
        self.build()

    def visible(self) -> bool:
        window = self.view.window()
        return window is not None and window.isVisible() and not self.view.isHiddenOrHasHiddenAncestor()

    def build(self) -> None:
        now = home_now()
        if now != self.showing:
            self.showing = now
            self.board.keep_states()
            self.board.show(now, moving=self.visible())

    def update(self, *_) -> None:
        self.build()
        self.board.live.fresh()


def home_view():
    """For the notch: (NSView, update). Main thread; built once and kept."""
    global _home_pane
    _home_pane = HomePane()
    return _home_pane.view, _home_pane.update


_listening: list = []


def _follow() -> None:
    """The studio, the voice or another board: the tab changes at once."""
    if _listening:
        return

    def changed(key, value=None) -> None:
        if key in (boards.PREF, boards.NOW, home.PREF, home.SIDE, home.ROUND, moments.PREF, moments.FOLLOW):
            _changes[0] += 1
            AppHelper.callAfter(rebuild)
    prefs.on_change(changed)
    _listening.append(changed)


def rebuild() -> None:
    if _pane is not None:
        _pane.build()
        if _pane.visible():
            _pane.board.live.update()
    if _home_pane is not None:
        _home_pane.build()
        if _home_pane.visible():
            _home_pane.board.live.update()
    gfx.kick()


def view(_width: float = 0.0):
    """For the notch: (NSView, update). Main thread; built once and kept."""
    global _pane
    _follow()
    _pane = Pane()
    return _pane.view, _pane.update
