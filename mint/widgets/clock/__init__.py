# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The time and the date, here or in another city."""

import datetime as dt
import zoneinfo

from mint.widgets import kit

CITIES = (("", "Here"), ("America/Los_Angeles", "Los Angeles"), ("America/Chicago", "Chicago"), ("America/New_York", "New York"),
          ("America/Sao_Paulo", "São Paulo"), ("Europe/London", "London"), ("Europe/Paris", "Paris"), ("Europe/Berlin", "Berlin"),
          ("Africa/Lagos", "Lagos"), ("Europe/Istanbul", "Istanbul"), ("Asia/Dubai", "Dubai"), ("Asia/Kolkata", "Mumbai"),
          ("Asia/Singapore", "Singapore"), ("Asia/Shanghai", "Shanghai"), ("Asia/Tokyo", "Tokyo"), ("Australia/Sydney", "Sydney"),
          ("Pacific/Auckland", "Auckland"))


class Clock(kit.Widget):
    id, title, symbol, tint = "clock", "Clock", "clock.fill", "blue"
    about = "The time and the date, here or in another city."
    sizes = ("1x1", "2x1", "0.5x1", "1x0.5", "0.5x0.5")
    every = 5.0
    options = (kit.choice("city", "Which city", CITIES, ""),
               kit.switch("long", "24-hour clock", True))

    def read(self, chosen):
        now = dt.datetime.now().astimezone()
        there = now.astimezone(zoneinfo.ZoneInfo(chosen["city"])) if chosen["city"] else now
        return {"at": there.replace(second=0, microsecond=0, tzinfo=None),
                "apart": (there.utcoffset() - now.utcoffset()).total_seconds() / 3600}

    def sample(self):
        return {"at": dt.datetime(2026, 9, 9, 9, 41), "apart": 0.0}

    def card(self, state, size, chosen):
        at = state.get("at")
        if at is None:
            return kit.text("…", "m" if size.small else "xl", dim=True, align="center" if size.small else "")
        if size.small:
            short = f"{at:%H:%M}" if chosen["long"] else f"{at.hour % 12 or 12}:{at:%M}"
            day = dict(CITIES)[chosen["city"]] if chosen["city"] else f"{at:%a} {at.day}" + (f" {at:%b}" if size.w >= 1 else "")
            if size.h >= 1:
                return kit.column(kit.text(short, "l", bold=True, align="center"), kit.text(day, "s", dim=True, align="center"), gap=0)
            return kit.column(kit.text(short, bold=True, align="center")) if size.w < 1 else \
                kit.row(kit.text(short, bold=True), kit.space(), kit.text(day, "s", dim=True))
        time = f"{at:%H:%M}" if chosen["long"] else f"{at.hour % 12 or 12}:{at:%M}" + (" am" if at.hour < 12 else " pm")
        if chosen["city"]:
            apart = state.get("apart", 0.0)
            under = dict(CITIES)[chosen["city"]] + (f", {abs(apart):g} h {'later' if apart > 0 else 'earlier'}" if apart else "")
        else:
            under = f"{at:%A}, {at.day} {at:%B}" if size.w > 1 else f"{at:%a} {at.day} {at:%b}"
        return kit.column(kit.text(time, "xl" if chosen["long"] or size.w > 1 else "l", bold=True), kit.text(under, "s", dim=True), gap=0)


WIDGET = Clock()
