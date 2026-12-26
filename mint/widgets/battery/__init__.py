# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""How full the battery is, and how long it lasts."""

from mint.widgets import kit


class Battery(kit.Widget):
    id, title, symbol, tint = "battery", "Battery", "battery.75percent", "green"
    about = "How full it is, and how long it lasts."
    sizes = ("1x1", "2x1")
    every = 10.0

    def available(self):
        from mint.ui import notch_battery
        return bool(notch_battery.available())

    def read(self, chosen):
        from mint.ui import notch_battery
        info = notch_battery.status()
        state, time = notch_battery.describe(info)
        return {"percent": int(info.get("percent") or 0), "state": state, "time": time,
                "plugged": bool(info.get("plugged") or info.get("charging")), "low": bool(info.get("low_power"))}

    def sample(self):
        return {"percent": 76, "state": "On battery", "time": "6:20 remaining", "plugged": False, "low": False}

    def card(self, state, size, chosen):
        percent = state.get("percent", 0)
        tint = "amber" if state.get("low") else "green" if state.get("plugged") or percent > 20 else "red"
        ring = kit.ring(percent / 100, tint=tint, symbol="bolt.fill" if state.get("plugged") else "")
        words = [kit.text(f"{percent}%" if state else "…", "l", bold=True)]
        words.append(kit.text(state.get("state", ""), "s", dim=True))
        if size.w > 1 and state.get("time"):
            words.append(kit.text(state["time"], "s", dim=True))
        return kit.row(ring, kit.column(*words, gap=0), gap=10)


WIDGET = Battery()
