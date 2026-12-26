# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The weather in a city you choose."""

from mint.widgets import kit
from mint.widgets.weather import sky


class Weather(kit.Widget):
    id, title, symbol, tint = "weather", "Weather", "cloud.sun.fill", "blue"
    about = "The weather in the city you choose (from Open-Meteo)."
    sizes = ("2x1", "1x1", "2x2", "3x1")
    every = 60.0                                        # (asks the internet only every 20 minutes: sky.FRESH)
    options = (kit.words("city", "City", "", "Only this name is sent, to Open-Meteo, while the widget shows."),
               kit.choice("unit", "Degrees", (("", "As on this Mac"), ("c", "Celsius"), ("f", "Fahrenheit")), ""))

    def read(self, chosen):
        return sky.look(chosen["city"], chosen["unit"]) if chosen["city"].strip() else {"city": ""}

    def sample(self):
        return {"city": "Lisbon", "now": 22, "code": 2, "day": True, "high": 25, "low": 16,
                "days": [("Thu", 1, 26, 17), ("Fri", 61, 21, 15), ("Sat", 3, 23, 15)]}

    def card(self, state, size, chosen):
        if not state and chosen["city"].strip():
            return kit.text("Looking…", "s", dim=True)
        if not state.get("city"):
            return kit.message("Which city?", "Choose", "go", symbol="cloud.sun.fill" if size.w > 1 and size.h > 1 else "")
        if state.get("problem"):
            return kit.message(state["problem"])
        symbol, words = sky.picture(state["code"], state["day"])
        now = kit.column(kit.text(f"{state['now']}°", "xl" if size.w > 1 else "l", bold=True),
                         kit.text(state["city"] if size.w == 1 else f"{state['city']}, {words.lower()}", "s", dim=True), gap=0)
        top = kit.row(kit.icon(symbol, "amber" if "sun" in symbol else "blue", "xl" if size.w > 1 else "l"), now, kit.space() if size.w > 1 else None,
                      kit.column(kit.text(f"↑ {state['high']}°", "s", dim=True), kit.text(f"↓ {state['low']}°", "s", dim=True))
                      if size.w > 1 else None, gap=10)
        if size.h == 1:
            return top
        return kit.column(top, kit.space(), kit.listing(*(kit.line(day, symbol=sky.picture(code, True)[0], tint="blue",
                                                                   side=f"{high}° / {low}°") for day, code, high, low in state["days"])))


WIDGET = Weather()
