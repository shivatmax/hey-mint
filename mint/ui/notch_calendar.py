# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The calendar, for the notch: a week strip and the day's events (a tab of the open notch).

    ┌───────────────────────────────────┐
    │ Sep    M   T  (W)  T   F   S   S   │     month and year of the selected day on the left;
    │ 2026   28  29 (30)  1   2   3   4   │     today's number in an accent circle, the selected
    │ ▌ Design review            9:30 AM │     day in a soft accent pill (click a day; scroll the
    │ ▌ Room 4                  10:00 AM │     strip sideways for other days)
    │ ▌ Lunch with Sam          12:30 PM │     dots under a day: what is on then, in its calendar's colours
    └───────────────────────────────────┘     a click on an event opens it in Calendar

Modelled on boring.notch's CalendarView (GPL-3.0, like Mint): the same type sizes (title3 month,
caption weekdays, body day numbers, callout titles, caption times), the white 0.65 greys, the 3 pt
calendar-coloured bar, the calendar-with-check empty state. Re-implemented in AppKit.

For today it lists what is still to come (in progress, upcoming, all-day); for another day, all of
it. What doesn't fit scrolls.

The API the notch uses (notch.py, another session's file):

    view, update = view(width, height)   # about 200-260 x 130-150 (made for 220 x 150); clear background
    available()                          # Calendars access is already granted (never asks)

The view refreshes itself: every 60 s while visible, at once when EventKit says the store changed,
when the day rolls over, and when it comes back on screen (it then selects today again, as
boring.notch does). update() re-reads and repaints now. EventKit reads run on a background thread;
building and painting are main-thread only.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import time
import types
import urllib.parse

import AppKit
import objc
import Quartz
from PyObjCTools import AppHelper

from mint.ui import gfx

log = logging.getLogger("mint.ui.notch_calendar")

NARROW = 200.0             # less than this: the month only over its first day, and an event's time is under its name
HEADER = 50                # the month + week strip (boring.notch's wheel is 50 tall)
ROW = 32                   # one event, with the gap under it
BETWEEN = 3                # that gap
PILL = 34.0                # the selected day is no wider than this
TODAY = 22.0               # today's circle
DISC = 30.0                # behind the picture of a day without events
DOTS = 3                   # the most dots under a day
DAYS_BEFORE = 2            # days shown before the selected one (boring.notch's offset)
STALE = 60.0               # seconds before a visible calendar re-reads
INK = (1.0, 1.0, 1.0)
DIM = (0.65, 0.65, 0.65)   # boring.notch's Color(white: 0.65)

# Tests (and demos) may set this to fn(first: date, days: int) -> {date: [row, ...]} to skip EventKit.
_source = None


def _cg(rgb, alpha=1.0):
    return Quartz.CGColorCreateGenericRGB(rgb[0], rgb[1], rgb[2], alpha)


def _ns(rgb, alpha=1.0):
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(rgb[0], rgb[1], rgb[2], alpha)


def _font(size, weight=AppKit.NSFontWeightRegular, digits=False):
    if digits:
        return AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_(size, weight)
    return AppKit.NSFont.systemFontOfSize_weight_(size, weight)


def _label(size, weight=AppKit.NSFontWeightRegular, rgb=INK, alpha=1.0, digits=False):
    field = AppKit.NSTextField.labelWithString_("")
    field.setFont_(_font(size, weight, digits))
    field.setTextColor_(_ns(rgb, alpha))
    field.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
    field.setAllowsDefaultTighteningForTruncation_(True)
    return field


def _accent() -> tuple:
    return tuple(gfx.accent())


def _on_accent() -> tuple:
    """Ink that reads on the accent: black on a light accent (Mint's mint), white on a dark one."""
    r, g, b = _accent()
    return (0.0, 0.0, 0.0) if 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.6 else INK


_formatter: list = []


def _time(when: dt.datetime) -> str:
    """The user's short time format ("9:30 AM" / "09:30")."""
    if not _formatter:
        f = AppKit.NSDateFormatter.alloc().init()
        f.setDateStyle_(AppKit.NSDateFormatterNoStyle)
        f.setTimeStyle_(AppKit.NSDateFormatterShortStyle)
        _formatter.append(f)
    return str(_formatter[0].stringFromDate_(AppKit.NSDate.dateWithTimeIntervalSince1970_(when.timestamp())))


# --- EventKit (background threads) -------------------------------------------------------------------

def available() -> bool:
    """Calendars access is granted (full access). Never prompts."""
    try:
        import EventKit
        return EventKit.EKEventStore.authorizationStatusForEntityType_(EventKit.EKEntityTypeEvent) == \
            EventKit.EKAuthorizationStatusFullAccess
    except Exception:
        return False


def fetch(first: dt.date, days: int) -> dict:
    """{date: [row, ...]} for `days` days from `first` (any thread; {} without access). A row:
    {id, title, start, end (datetimes), all_day, place, rgb, recurring}. An event spanning days is
    listed on each of them."""
    if _source is not None:
        return _source(first, days)
    if not available():
        return {}
    import EventKit
    from Foundation import NSDate

    from mint.tools.everyday import _event_store
    store, problem = _event_store(EventKit.EKEntityTypeEvent)          # authorised: never prompts
    if problem or store is None:
        return {}
    start = dt.datetime.combine(first, dt.time.min)
    end = start + dt.timedelta(days=days)
    predicate = store.predicateForEventsWithStartDate_endDate_calendars_(
        NSDate.dateWithTimeIntervalSince1970_(start.timestamp()),
        NSDate.dateWithTimeIntervalSince1970_(end.timestamp()), None)
    out: dict = {first + dt.timedelta(days=i): [] for i in range(days)}
    for event in store.eventsMatchingPredicate_(predicate) or []:
        try:
            begins = dt.datetime.fromtimestamp(event.startDate().timeIntervalSince1970())
            ends = dt.datetime.fromtimestamp(event.endDate().timeIntervalSince1970())
            rgb = (0.04, 0.52, 1.0)
            try:
                colour = event.calendar().color().colorUsingColorSpace_(AppKit.NSColorSpace.sRGBColorSpace())
                rgb = (colour.redComponent(), colour.greenComponent(), colour.blueComponent())
            except Exception:
                pass
            row = {"id": str(event.calendarItemIdentifier() or ""), "title": str(event.title() or "(untitled)"),
                   "start": begins, "end": ends, "all_day": bool(event.isAllDay()),
                   "place": str(event.location() or "").split("\n")[0], "rgb": rgb,
                   "recurring": bool(event.hasRecurrenceRules())}
        except Exception:
            log.debug("calendar event", exc_info=True)
            continue
        day = max(first, begins.date())
        last = ends.date() if (ends.time() != dt.time.min or ends.date() == begins.date()) \
            else ends.date() - dt.timedelta(days=1)
        while day <= last and day in out:
            out[day].append(row)
            day += dt.timedelta(days=1)
    for rows in out.values():
        rows.sort(key=lambda r: (not r["all_day"], r["start"], r["title"]))
    return out


def open_event(row: dict) -> None:
    """Open the event in Calendar (the ical:// link boring.notch uses)."""
    ident = urllib.parse.quote(row.get("id") or "", safe="/:@!$&'()*+,;=-._~")
    if not ident:
        calendar = AppKit.NSURL.fileURLWithPath_("/System/Applications/Calendar.app")
        AppKit.NSWorkspace.sharedWorkspace().openURL_(calendar)
        return
    date = ""
    if row.get("recurring"):
        start = row["start"]
        if row.get("all_day"):
            date = "/" + start.strftime("%Y-%m-%dT%H:%M:%S") + start.astimezone().strftime("%z")
        else:
            date = "/" + start.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000")
    url = AppKit.NSURL.URLWithString_(f"ical://ekevent{date}/{ident}?method=show&options=more")
    if url is not None:
        AppKit.NSWorkspace.sharedWorkspace().openURL_(url)


def _gradient(across: bool = False):
    """A layer that goes from one colour to another, from the top down (or from the left to the right)."""
    layer = Quartz.CAGradientLayer.layer()
    layer.setStartPoint_(Quartz.CGPointMake(0, 0.5) if across else Quartz.CGPointMake(0.5, 1))
    layer.setEndPoint_(Quartz.CGPointMake(1, 0.5) if across else Quartz.CGPointMake(0.5, 0))
    return layer


def _colors(rows: list) -> list:
    """The calendars' colours of a day's events, each once."""
    return list(dict.fromkeys(tuple(row["rgb"]) for row in rows))[:DOTS]


def _live(row: dict, now: dt.datetime) -> bool:
    """Is it on right now?"""
    return not row["all_day"] and row["start"] <= now < row["end"]


# --- small views ---------------------------------------------------------------------------------------

class _NotchCalRoot(AppKit.NSView):
    def isFlipped(self):
        return False


class _NotchCalDay(AppKit.NSView):
    """One day of the strip: a click selects it."""

    def accessibilityPerformPress(self):
        self.mouseUp_(None)
        return True

    def acceptsFirstMouse_(self, event):
        return True

    def mouseDown_(self, event):
        pass

    def mouseUp_(self, event):
        owner = getattr(self, "owner", None)
        if owner is not None and getattr(self, "day", None) is not None:
            owner.select(self.day)

    def scrollWheel_(self, event):
        owner = getattr(self, "owner", None)
        if owner is not None:
            owner.wheel(event)


class _NotchCalStrip(AppKit.NSView):
    def scrollWheel_(self, event):
        owner = getattr(self, "owner", None)
        if owner is not None:
            owner.wheel(event)


class _NotchCalScroll(AppKit.NSScrollView):
    """The day's events. On a board (notch_board.py) it leaves the swipes to it, and the scrolling when everything shows already."""

    def scrollWheel_(self, event):
        owner = getattr(self, "owner", None)
        if owner is None or not owner.for_board(event, owner.overflows()):
            objc.super(_NotchCalScroll, self).scrollWheel_(event)


class _NotchCalList(AppKit.NSView):
    def isFlipped(self):
        return True


class _NotchCalRow(AppKit.NSView):
    """One event: hover lightens it, a click opens it in Calendar."""

    def isFlipped(self):
        return True

    def acceptsFirstMouse_(self, event):
        return True

    def accessibilityPerformPress(self):
        row = getattr(self, "row", None)
        if row is not None:
            open_event(row)
        return row is not None

    def updateTrackingAreas(self):
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)
        options = (AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingActiveAlways
                   | AppKit.NSTrackingInVisibleRect)
        self.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), options, self, None))
        objc.super(_NotchCalRow, self).updateTrackingAreas()

    def mouseEntered_(self, event):
        self.layer().setBackgroundColor_(_cg(INK, 0.07))

    def mouseExited_(self, event):
        self.layer().setBackgroundColor_(_cg(INK, 0.0))

    def mouseDown_(self, event):
        pass

    def mouseUp_(self, event):
        row = getattr(self, "row", None)
        if row is not None and AppKit.NSPointInRect(
                self.convertPoint_fromView_(event.locationInWindow(), None), self.bounds()):
            open_event(row)

    def resetCursorRects(self):
        self.addCursorRect_cursor_(self.bounds(), AppKit.NSCursor.pointingHandCursor())


class _NotchCalTarget(AppKit.NSObject):
    def tick_(self, timer):
        try:
            _tick()
        except Exception:
            log.debug("calendar tick", exc_info=True)

    def storeChanged_(self, note):
        for item in list(_views):
            item.stamp = 0.0


# --- the view ---------------------------------------------------------------------------------------------

class CalendarView:
    def __init__(self, width: float, height: float) -> None:
        self.w, self.h = float(width), float(height)
        self.today = dt.date.today()
        self.selected = self.today
        self.first = self.today - dt.timedelta(days=DAYS_BEFORE)
        self.cache: dict = {}                 # date -> rows
        self.stamp = 0.0                      # when the cache was read (monotonic)
        self.loading = False
        self.shown = False                    # on screen at the last tick
        self.in_window = False
        self._wheel = 0.0
        self._sideways = None                 # which way the fingers go in this swipe, once that is known
        self._sig = None
        self._listed = None, []               # the day in the list, and its events
        view = _NotchCalRoot.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, self.w, self.h))
        view.setWantsLayer_(True)
        view.layer().setMasksToBounds_(True)
        view.setAppearance_(AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua))
        self.view = view
        self._build()

    # building
    def _build(self) -> None:
        w, h = self.w, self.h
        self.month = _label(15, AppKit.NSFontWeightSemibold)
        self.year = _label(15, AppKit.NSFontWeightLight, DIM)
        self.view.addSubview_(self.month)
        self.view.addSubview_(self.year)
        self.narrow = w < NARROW
        self.month.setHidden_(self.narrow)
        self.year.setHidden_(self.narrow)
        self.month_w = 40.0
        strip_x = 0.0 if self.narrow else self.month_w + 6
        strip_w = w - strip_x
        self.count = max(5, min(7, int(strip_w // 26)))
        self.cell_w = strip_w / self.count
        self.strip = _NotchCalStrip.alloc().initWithFrame_(AppKit.NSMakeRect(strip_x, h - HEADER, strip_w, HEADER))
        self.strip.owner = self
        self.strip.setWantsLayer_(True)
        self.view.addSubview_(self.strip)
        fade = Quartz.CAGradientLayer.layer()                 # the strip's edges fade, like boring.notch's wheel
        fade.setFrame_(Quartz.CGRectMake(0, 0, strip_w, HEADER))
        fade.setStartPoint_(Quartz.CGPointMake(0, 0.5))
        fade.setEndPoint_(Quartz.CGPointMake(1, 0.5))
        edge = min(0.12, 10.0 / strip_w)
        fade.setColors_([_cg((0, 0, 0), 0.35), _cg((0, 0, 0), 1), _cg((0, 0, 0), 1), _cg((0, 0, 0), 0.35)])
        fade.setLocations_([0.0, edge, 1.0 - edge, 1.0])
        self.strip.layer().setMask_(fade)
        self.cells = []
        for i in range(self.count):
            cell = _NotchCalDay.alloc().initWithFrame_(
                AppKit.NSMakeRect(i * self.cell_w + 1, 2, self.cell_w - 2, HEADER - 4))
            cell.owner = self
            cell.setAccessibilityElement_(True)
            cell.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
            cell.setWantsLayer_(True)
            wide, tall, middle = self.cell_w - 2, HEADER - 4, (self.cell_w - 2) / 2
            pill = _gradient()                                          # the selected day: light from above
            pill.setFrame_(Quartz.CGRectMake(middle - min(PILL, wide) / 2, 0, min(PILL, wide), tall))
            pill.setCornerRadius_(10)
            pill.setBorderWidth_(0.5)
            cell.layer().addSublayer_(pill)
            letter = _label(10, AppKit.NSFontWeightMedium, DIM)
            letter.setAlignment_(AppKit.NSTextAlignmentCenter)
            letter.setFrame_(AppKit.NSMakeRect(middle - 15, tall - 15, 30, 13))
            cell.addSubview_(letter)
            dot = _gradient()                                           # today: a lamp that is on
            dot.setBounds_(Quartz.CGRectMake(0, 0, TODAY, TODAY))
            dot.setCornerRadius_(TODAY / 2)
            dot.setPosition_(Quartz.CGPointMake(middle, 19))
            dot.setShadowPath_(Quartz.CGPathCreateWithEllipseInRect(Quartz.CGRectMake(0, 0, TODAY, TODAY), None))
            dot.setShadowOffset_(Quartz.CGSizeMake(0, 0))
            dot.setShadowRadius_(5)
            cell.layer().addSublayer_(dot)
            number = _label(13, AppKit.NSFontWeightMedium, DIM, digits=True)
            number.setAlignment_(AppKit.NSTextAlignmentCenter)
            number.setFrame_(AppKit.NSMakeRect(middle - 15, 10, 30, 17))        # (wider than a narrow day: a label keeps a margin)
            cell.addSubview_(number)
            marks = []
            for _ in range(DOTS):
                mark = Quartz.CALayer.layer()
                mark.setBounds_(Quartz.CGRectMake(0, 0, 3.5, 3.5))
                mark.setCornerRadius_(1.75)
                cell.layer().addSublayer_(mark)
                marks.append(mark)
            cell.pill, cell.marks = pill, marks
            self.strip.addSubview_(cell)
            self.cells.append((cell, letter, dot, number))

        list_h = h - HEADER - 6
        self.list_h = list_h
        scroll = _NotchCalScroll.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, w, list_h))
        scroll.owner = self
        scroll.setDrawsBackground_(False)
        scroll.setHasVerticalScroller_(False)
        scroll.setHasHorizontalScroller_(False)
        scroll.setBorderType_(AppKit.NSNoBorder)
        scroll.setVerticalScrollElasticity_(AppKit.NSScrollElasticityAllowed)
        scroll.setHorizontalScrollElasticity_(AppKit.NSScrollElasticityNone)
        self.document = _NotchCalList.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, w, list_h))
        scroll.setDocumentView_(self.document)
        scroll.setWantsLayer_(True)
        self.list_fade = Quartz.CAGradientLayer.layer()        # more below: what shows of the next row fades out
        self.list_fade.setFrame_(Quartz.CGRectMake(0, 0, w, list_h))
        self.list_fade.setColors_([_cg((0, 0, 0), 0.0), _cg((0, 0, 0), 1.0), _cg((0, 0, 0), 1.0)])
        self.list_fade.setLocations_([0.0, min(0.5, max(6.0, min(16.0, list_h % ROW)) / list_h), 1.0])
        self.list_fade.setStartPoint_(Quartz.CGPointMake(0.5, 1.0))     # the scroll view's layer is flipped
        self.list_fade.setEndPoint_(Quartz.CGPointMake(0.5, 0.0))
        self.scroll = scroll
        self.view.addSubview_(scroll)

        self.empty = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, w, list_h))
        icon = AppKit.NSImageView.imageViewWithImage_(gfx.symbol("calendar.badge.checkmark", 14, "medium"))
        icon.setFrame_(AppKit.NSMakeRect((w - DISC) / 2, 0, DISC, DISC))
        icon.setWantsLayer_(True)
        self.empty_icon, self.empty_disc = icon, _gradient()
        self.empty_disc.setFrame_(Quartz.CGRectMake((w - DISC) / 2, 0, DISC, DISC))
        self.empty_disc.setCornerRadius_(DISC / 2)
        self.empty_disc.setBorderWidth_(0.5)
        self.empty.setWantsLayer_(True)
        self.empty.layer().addSublayer_(self.empty_disc)
        self.empty_title = _label(11, AppKit.NSFontWeightMedium)
        self.empty_title.setAlignment_(AppKit.NSTextAlignmentCenter)
        self.empty_sub = _label(10, AppKit.NSFontWeightRegular, DIM)
        self.empty_sub.setAlignment_(AppKit.NSTextAlignmentCenter)
        self.empty_sub.setStringValue_("Enjoy your free time!")
        top = round(list_h / 2 + (DISC + 4 + 15 + 14) / 2)
        icon.setFrameOrigin_(AppKit.NSMakePoint((w - DISC) / 2, top - DISC))
        self.empty_disc.setPosition_(Quartz.CGPointMake(w / 2, top - DISC / 2))
        self.empty_title.setFrame_(AppKit.NSMakeRect(0, top - DISC - 4 - 15, w, 15))
        self.empty_sub.setFrame_(AppKit.NSMakeRect(0, top - DISC - 4 - 15 - 14, w, 14))
        for part in (icon, self.empty_title, self.empty_sub):
            self.empty.addSubview_(part)
        self.empty.setHidden_(True)
        self.view.addSubview_(self.empty)
        self._paint_header()

    # painting
    def _paint_header(self) -> None:
        month = self.selected.strftime("%b")
        self.month.setStringValue_(month)
        self.year.setStringValue_(str(self.selected.year))
        self.month.setFrame_(AppKit.NSMakeRect(0, self.h - 4 - 19, self.month_w + 4, 19))
        self.year.setFrame_(AppKit.NSMakeRect(0, self.h - 4 - 19 - 19, self.month_w + 4, 19))
        accent, ink = _accent(), _on_accent()
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setDisableActions_(True)
        self.empty_icon.setContentTintColor_(_ns(accent))
        self.empty_disc.setColors_([_cg(accent, 0.30), _cg(accent, 0.08)])
        self.empty_disc.setBorderColor_(_cg(accent, 0.30))
        for i, (cell, letter, dot, number) in enumerate(self.cells):
            day = self.first + dt.timedelta(days=i)
            cell.day = day
            is_today, is_selected = day == self.today, day == self.selected
            begins = self.narrow and day.day == 1           # (no month beside the days: it says so where one begins)
            letter.setStringValue_(day.strftime("%b")[:3] if begins else day.strftime("%a")[:1])
            number.setStringValue_(str(day.day))
            letter.setTextColor_(_ns(INK if is_selected else DIM))
            if is_today:                                   # boring.notch: white 0.9 on its blue
                number.setTextColor_(_ns(ink, 1.0 if ink != INK or is_selected else 0.9))
            else:
                number.setTextColor_(_ns(INK if is_selected else DIM))
            number.setFont_(_font(13, AppKit.NSFontWeightSemibold if is_today else AppKit.NSFontWeightMedium, True))
            dot.setHidden_(not is_today)
            dot.setColors_([_cg(tuple(c + (1 - c) * 0.35 for c in accent)), _cg(accent)])
            dot.setShadowColor_(_cg(accent))
            dot.setShadowOpacity_(0.55)
            cell.pill.setHidden_(not is_selected)
            cell.pill.setColors_([_cg(accent, 0.36), _cg(accent, 0.12)])
            cell.pill.setBorderColor_(_cg(accent, 0.38))
            colors = _colors(self.cache.get(day) or [])
            for n, mark in enumerate(cell.marks):
                mark.setHidden_(n >= len(colors))
                if n < len(colors):
                    mark.setBackgroundColor_(_cg(colors[n]))
                    mark.setPosition_(Quartz.CGPointMake((self.cell_w - 2) / 2 + (n - (len(colors) - 1) / 2) * 5.5, 4))
            has = bool(colors)
            cell.setToolTip_(day.strftime("%A %-d %B") + (" · events" if has else ""))
            cell.setAccessibilityLabel_(day.strftime("%A %-d %B") + (", has events" if has else ""))
            cell.setAccessibilityValue_("selected" if is_selected else "")
        Quartz.CATransaction.commit()

    def _rows(self) -> list:
        rows = list(self.cache.get(self.selected) or [])
        if self.selected == self.today:
            now = dt.datetime.now()
            rows = [r for r in rows if r["all_day"] or r["end"] > now]
        return rows

    def _scrolled(self, rows: list) -> float:
        """Where the list is to be with these events: where it was, by the event at the top of it. Another day begins at the top."""
        (day, before), now = self._listed, [(r["id"], r["start"]) for r in rows]
        self._listed = self.selected, now
        at = self.scroll.contentView().bounds().origin.y
        if day != self.selected or at <= 0:                 # (not scrolled: what is new at the top shows)
            return 0.0
        top = int(at // ROW)
        stays = next((n for n in range(top, len(before)) if before[n] in now), None)
        return at if stays is None else now.index(before[stays]) * ROW + (at % ROW if stays == top else 0.0)

    def _paint_list(self) -> None:
        rows = self._rows()
        had_any = bool(self.cache.get(self.selected))
        now = dt.datetime.now()
        sig = (self.selected, tuple((r["id"], r["title"], r["start"], r["end"], r["place"], r["rgb"], _live(r, now)) for r in rows),
               had_any, self.selected in self.cache)
        if sig == self._sig:
            return
        at = self._scrolled(rows)
        self._sig = sig
        for sub in list(self.document.subviews()):
            sub.removeFromSuperview()
        known = self.selected in self.cache
        self.empty.setHidden_(bool(rows) or not known)
        self.scroll.setHidden_(not rows)
        if not rows:
            if self.selected == self.today:
                self.empty_title.setStringValue_("No more events today" if had_any else "No events today")
            else:
                self.empty_title.setStringValue_("No events")
            self.scroll.contentView().scrollToPoint_(AppKit.NSMakePoint(0, 0))
            return
        w = self.w
        total = max(self.list_h, len(rows) * ROW - BETWEEN)
        self.document.setFrameSize_(AppKit.NSMakeSize(w, total))
        for i, row in enumerate(rows):
            self.document.addSubview_(self._row_view(row, i, w, now))
        self.scroll.layer().setMask_(self.list_fade if self.overflows() else None)
        self.scroll.contentView().scrollToPoint_(AppKit.NSMakePoint(0, max(0.0, min(at, total - self.list_h))))
        self.scroll.reflectScrolledClipView_(self.scroll.contentView())

    def _row_view(self, row: dict, i: int, w: float, now: dt.datetime):
        high = ROW - BETWEEN
        view = _NotchCalRow.alloc().initWithFrame_(AppKit.NSMakeRect(0, i * ROW, w, high))
        view.row = row
        view.setAccessibilityElement_(True)
        view.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
        view.setAccessibilityLabel_(", ".join(filter(None, (
            row["title"], "all day" if row["all_day"] else f"{_time(row['start'])} to {_time(row['end'])}", row.get("place")))))
        view.setWantsLayer_(True)
        view.layer().setCornerRadius_(8)
        live = _live(row, now)
        glow = _gradient(across=True)                       # a card in the calendar's colour, stronger while it is on
        glow.setFrame_(Quartz.CGRectMake(0, 0, w, high))
        glow.setCornerRadius_(8)
        glow.setColors_([_cg(row["rgb"], 0.40 if live else 0.22), _cg(row["rgb"], 0.14 if live else 0.05)])
        view.layer().addSublayer_(glow)
        bar = Quartz.CALayer.layer()
        bar.setFrame_(Quartz.CGRectMake(5, 6, 3, high - 12))
        bar.setCornerRadius_(1.5)
        bar.setBackgroundColor_(_cg(row["rgb"]))
        view.layer().addSublayer_(bar)
        times_w = 0 if self.narrow else 52
        text_w = w - 13 - times_w - 8
        title = _label(12, AppKit.NSFontWeightMedium)
        title.setStringValue_(row["title"])
        place = row.get("place") or ""
        under = place if not self.narrow else "All-day" if row["all_day"] else f"{_time(row['start'])} – {_time(row['end'])}"
        if under:
            title.setFrame_(AppKit.NSMakeRect(13, 2, text_w, 15))
            sub = _label(10, AppKit.NSFontWeightRegular, DIM)
            sub.setStringValue_(under)
            sub.setFrame_(AppKit.NSMakeRect(13, 16, text_w, 13))
            view.addSubview_(sub)
        else:
            title.setFrame_(AppKit.NSMakeRect(13, (high - 15) / 2, text_w, 15))
        view.addSubview_(title)
        if self.narrow:
            pass
        elif row["all_day"]:
            when = _label(10, AppKit.NSFontWeightMedium)
            when.setStringValue_("All-day")
            when.setAlignment_(AppKit.NSTextAlignmentRight)
            when.setFrame_(AppKit.NSMakeRect(w - times_w - 6, (high - 13) / 2, times_w, 13))
            view.addSubview_(when)
        else:
            for text, rgb, y in ((_time(row["start"]), INK, 3), (_time(row["end"]), DIM, 16)):
                when = _label(10, AppKit.NSFontWeightRegular, rgb, digits=True)
                when.setStringValue_(text)
                when.setAlignment_(AppKit.NSTextAlignmentRight)
                when.setFrame_(AppKit.NSMakeRect(w - times_w - 6, y, times_w, 13))
                view.addSubview_(when)
        view.setToolTip_(f"{row['title']}" + (f" — {place}" if place else "") + (" (now)" if live else "")
                         + "\nClick to open in Calendar")
        return view

    def paint(self) -> None:
        self._paint_header()
        self._paint_list()

    # data
    def _window(self) -> tuple:
        first = min(self.first, self.selected, self.today)
        last = max(self.first + dt.timedelta(days=self.count - 1), self.selected, self.today)
        return first, (last - first).days + 1

    def refresh(self) -> None:
        """Read the shown days in the background, then repaint (main thread)."""
        if self.loading:
            return
        self.loading = True
        first, days = self._window()
        asked = time.monotonic()

        def work():
            try:
                got = fetch(first, days)
            except Exception:
                log.exception("calendar fetch")
                got = {}
            AppHelper.callAfter(self._got, got, asked)
        threading.Thread(target=work, daemon=True, name="notch-calendar").start()

    def _got(self, got: dict, asked: float) -> None:
        self.loading = False
        self.cache = {d: rows for d, rows in self.cache.items() if abs((d - self.today).days) <= 45}
        self.cache.update(got)
        self.stamp = asked
        self.paint()

    def _need(self) -> bool:
        first, days = self._window()
        return any((first + dt.timedelta(days=i)) not in self.cache for i in range(days))

    # interaction
    def select(self, day: dt.date) -> None:
        self.selected = day
        if not (self.first <= day < self.first + dt.timedelta(days=self.count)):
            self.first = day - dt.timedelta(days=DAYS_BEFORE)
        self.paint()
        if self._need():
            self.refresh()

    def overflows(self) -> bool:
        return self.document.frame().size.height > self.list_h + 1

    def for_board(self, event, mine: bool, days: bool = False) -> bool:
        """Does the board this calendar is on (if it is on one) scroll with this event? Then it got it.
        mine: up and down is the calendar's own. days: sideways is, too."""
        board = self.view.enclosingScrollView()
        if board is None:
            return False
        dx, dy = event.scrollingDeltaX(), event.scrollingDeltaY()
        if event.phase() in (AppKit.NSEventPhaseBegan, AppKit.NSEventPhaseMayBegin):
            self._sideways = None
            if not (dx or dy):
                board.scrollWheel_(event)       # (whose it is isn't known yet, and the board has to know that a new swipe begins)
        elif event.phase() == 0 and event.momentumPhase() == 0:         # a mouse wheel has no beginning
            self._sideways = None
        if self._sideways is None and (dx or dy):
            self._sideways = abs(dx) > abs(dy)
        if self._sideways is None or (days if self._sideways else mine or not getattr(board, "tall", False)):
            return False
        board.scrollWheel_(event)
        return True

    def wheel(self, event) -> None:
        if self.for_board(event, False, days=True):
            return
        dx = event.scrollingDeltaX()
        dy = event.scrollingDeltaY()
        delta = dx if abs(dx) >= abs(dy) else dy
        if not event.hasPreciseScrollingDeltas():
            delta *= 12
        self._wheel += delta
        step = 0
        while self._wheel >= 22:
            self._wheel -= 22
            step -= 1
        while self._wheel <= -22:
            self._wheel += 22
            step += 1
        if step:
            self.first += dt.timedelta(days=step)
            self.paint()
            if self._need():
                self.refresh()

    def reset(self) -> None:
        """Back to today (the notch opened again, or the day rolled over)."""
        self.today = dt.date.today()
        self.selected = self.today
        self.first = self.today - dt.timedelta(days=DAYS_BEFORE)
        self._wheel = 0.0
        self.paint()

    def update(self, *_ignored) -> None:
        """Re-read now and repaint what is known at once."""
        self.stamp = 0.0
        self._sig = None
        self.paint()
        self.refresh()

    def tick(self, visible: bool) -> None:
        if not visible:
            self.shown = False
            return
        came_back = not self.shown
        self.shown = True
        if dt.date.today() != self.today or came_back:
            self.reset()
        if self.selected == self.today:
            self._paint_list()                # events end: today's list drops them as time passes
        if not self.loading and (self._need() or time.monotonic() - self.stamp > (15.0 if came_back else STALE)):
            self.refresh()


# --- keeping them fresh -------------------------------------------------------------------------------

_views: list = []
_timer: list = []
_pace = types.SimpleNamespace(timer=None)   # the ticker: 1 s while a view shows, IDLE_EVERY while none does
IDLE_EVERY = 30.0                 # (gfx.STANDBY) - a kick brings it back to full pace when the notch opens


def _tick() -> None:
    shown = False
    for item in list(_views):
        window = item.view.window()
        if window is None:
            if item.in_window:                  # taken out of the notch: forget it
                _views.remove(item)
            continue
        item.in_window = True
        visible = bool(window.isVisible()) and not item.view.isHiddenOrHasHiddenAncestor()
        shown = shown or visible
        item.tick(visible)

    # Nothing of it on screen (the notch closed - nearly always): a look every IDLE_EVERY s is plenty (Dec 2026,
    # battery); gfx.kick() (the notch opening) brings it back to 1.0 s when the notch opens.
    if _timer:
        gfx.pace(_pace, "timer", _timer[0], "tick:", 1.0 if shown or gfx.lively() else IDLE_EVERY, common=True)


def _attach() -> None:
    """Main thread, once: the refresh timer and EventKit's change notification."""
    if _timer:
        return
    target = _NotchCalTarget.alloc().init()
    timer = gfx.pace(_pace, "timer", target, "tick:", 1.0, common=True)
    try:
        import EventKit
        AppKit.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            target, "storeChanged:", EventKit.EKEventStoreChangedNotification, None)
    except Exception:
        log.debug("EventKit change notification", exc_info=True)
    _timer.extend([target, timer])


def view(width: float, height: float):
    """For the notch: (NSView, update). Main thread. See the module docstring for when it refreshes."""
    return make(width, height)[:2]


def make(width: float, height: float):
    """(NSView, update, drop): for a widget, which can be taken away again. Main thread."""
    _attach()
    item = CalendarView(width, height)
    _views.append(item)
    if _timer:                              # (it may be on its slow pace: nothing showed until now)
        gfx.pace(_pace, "timer", _timer[0], "tick:", 1.0, common=True)
    item.paint()
    item.refresh()
    return item.view, item.update, lambda: _forget(item)


def _forget(item: CalendarView) -> None:
    """It isn't shown any more. (It and its views know each other: AppKit objects are only freed when that is cut.)"""
    if item in _views:
        _views.remove(item)
    for view in (item.strip, item.scroll, *(cell for cell, *_ in item.cells)):
        view.owner = None
