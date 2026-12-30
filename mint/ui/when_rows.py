# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Asks when something shows (mint/widgets/hours.py): always, at some hours, one day, or for a while. The same controls for a quick link
(link_editor.py) and for a widget (studio_place.py).

WhenRows is mixed into what draws the rest. It needs _put(key, control), _on(control, fn), _label(...) and _popup(...) as LinkEditor has
them, when_now() -> the `when` as it is, and when_is(new, draw): draw is False while a time is being typed.
"""

from __future__ import annotations

import datetime as dt

import AppKit

from mint.widgets import hours

WHENS = (("always", "Always"), ("hours", "At some hours"), ("day", "One day"), ("until", "For a while"))
WHILES = ((1, "1 hour"), (2, "2 hours"), (4, "4 hours"), (8, "8 hours"), (0, "The rest of today"))
KINDS = [key for key, _ in WHENS]


def for_a_while(long: int) -> dict:
    now = dt.datetime.now()
    end = now + dt.timedelta(hours=long) if long else dt.datetime.combine(now.date() + dt.timedelta(days=1), dt.time())
    return {"kind": "until", "until": end.timestamp(), "since": now.timestamp()}


class WhenRows:
    def when_tabs(self, x: float, y: float, w: float) -> None:
        tabs = AppKit.NSSegmentedControl.segmentedControlWithLabels_trackingMode_target_action_(
            [title for _, title in WHENS], AppKit.NSSegmentSwitchTrackingSelectOne, None, None)
        tabs.setSegmentDistribution_(AppKit.NSSegmentDistributionFillEqually)
        tabs.setSelectedSegment_(KINDS.index(self.when_now()["kind"]))
        tabs.setFrame_(AppKit.NSMakeRect(x, y, w, 24))
        tabs.setAccessibilityLabel_("When it shows")
        self._on(tabs, lambda c: self.set_when(KINDS[c.selectedSegment()]))
        self._put("when", tabs)

    def when_details(self, x: float, y: float, w: float, tall: float = 34.0) -> float:
        """The times that go with it, under each other where it is narrow. -> how high that is."""
        when, narrow = self.when_now(), w < 380
        if when["kind"] == "hours":
            self._hours(x, y)
            days = AppKit.NSSegmentedControl.segmentedControlWithLabels_trackingMode_target_action_(
                [f"{dt.date(2024, 1, 1 + d):%a}"[:2] for d in range(7)], AppKit.NSSegmentSwitchTrackingSelectAny, None, None)
            days.setControlSize_(AppKit.NSControlSizeSmall)
            days.setSegmentDistribution_(AppKit.NSSegmentDistributionFillEqually)
            for d in range(7):
                days.setSelected_forSegment_(d in when["days"], d)
                days.setToolTip_forSegment_(f"{dt.date(2024, 1, 1 + d):%A}", d)
            days.setFrame_(AppKit.NSMakeRect(x, y + tall, w, 22) if narrow else AppKit.NSMakeRect(x + 202, y + 2, w - 202, 22))
            days.setAccessibilityLabel_("On these days")

            def flipped(c):
                on = [d for d in range(7) if c.isSelectedForSegment_(d)]
                self.when_is({**self.when_now(), "days": on}, not on)               # (none at all: every day)
            self._on(days, flipped)
            self._put("days", days)
            return 2 * tall if narrow else tall
        if when["kind"] == "day":
            self._hours(x, y)
            left, top = (x, y + tall) if narrow else (x + 200, y)
            self._label("on", left, top + 5, 20)
            date = dt.date.fromisoformat(when["date"])
            self._date(left + 22, top, 130, AppKit.NSDatePickerElementFlagYearMonthDay, dt.datetime.combine(date, dt.time(12)), "The day",
                       lambda at: self.when_is({**self.when_now(), "date": at.date().isoformat()}, False))
            return 2 * tall if narrow else tall
        if when["kind"] == "until":
            from mint.widgets.links import clock
            end = dt.datetime.fromtimestamp(when["until"])
            self._label("from now, for", x, y + 5, 90)
            rows = [("Choose" if end <= dt.datetime.now() else f"Until {clock(end)}", None), None, *((title, None) for _, title in WHILES)]
            self._popup("while", x + 92, y, min(190, w - 92), rows, 0, "For how long", lambda n: n >= 2 and self.when_is(for_a_while(WHILES[n - 2][0]), True))
            return tall
        return 0.0

    def set_when(self, kind: str) -> None:
        """Another kind, with the times it had, or from this hour on."""
        now, was = dt.datetime.now(), self.when_now()
        if kind == was["kind"]:
            return
        start = now.replace(minute=0)
        times = {"from": was.get("from") or f"{start:%H:%M}", "to": was.get("to") or f"{start + dt.timedelta(hours=1):%H:%M}"}
        self.when_is({"always": dict(hours.ALWAYS), "hours": {"kind": "hours", **times, "days": was.get("days") or hours.ALL_DAYS},
                      "day": {"kind": "day", **times, "date": now.date().isoformat()}, "until": for_a_while(1)}[kind], True)

    def _hours(self, x: float, y: float) -> None:
        when = self.when_now()
        for key, at, name in (("from", x, "From"), ("to", x + 104, "To")):
            hour, minute = map(int, when[key].split(":"))
            self._date(at, y, 86, AppKit.NSDatePickerElementFlagHourMinute, dt.datetime(2024, 1, 1, hour, minute), name,
                       lambda t, k=key: self.when_is({**self.when_now(), k: f"{t:%H:%M}"}, False))
        self._label("to", x + 88, y + 5, 16)

    def _date(self, x, y, w, elements, value: dt.datetime, name: str, changed):
        picker = AppKit.NSDatePicker.alloc().initWithFrame_(AppKit.NSMakeRect(x, y, w, 26))
        picker.setDatePickerStyle_(AppKit.NSDatePickerStyleTextFieldAndStepper)
        picker.setDatePickerElements_(elements)
        picker.setDateValue_(AppKit.NSDate.dateWithTimeIntervalSince1970_(value.timestamp()))
        picker.setAccessibilityLabel_(name)
        self._on(picker, lambda c: changed(dt.datetime.fromtimestamp(c.dateValue().timeIntervalSince1970())))
        return self._put(name, picker)
