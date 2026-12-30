# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The Mac's quick switches you pick: dark mode, keep awake, hidden files…"""

from mint.widgets import kit


def _all():
    from mint.tools import switches
    return tuple((s.key, s.title) for s in switches.SWITCHES if switches.available(s.key))


class Switches(kit.Widget):
    id, title, symbol, tint = "switches", "Switches", "switch.2", "indigo"
    about = "Dark mode, keep awake, hidden files… the ones you pick."
    group = "Mac"
    sizes = ("2x1", "1x1", "1x2", "2x2", "4x1", "0.5x1", "1x0.5", "0.5x0.5")
    every = 3.0
    options = (kit.several("which", "Switches", _all, ("dark_mode", "keep_awake", "do_not_disturb", "mute")),)

    def read(self, chosen):
        from mint.tools import switches
        keys = [k for k in chosen["which"] if k in switches.BY_KEY]
        return {"on": switches.states(keys), "keys": keys}

    def sample(self):
        return {"on": {"dark_mode": True, "keep_awake": True, "do_not_disturb": False, "mute": False},
                "keys": ["dark_mode", "keep_awake", "do_not_disturb", "mute"]}

    def holds(self, size, chosen):
        return "which", {(0.5, 1): 4, (1, 0.5): 5, (0.5, 0.5): 2}.get(tuple(size), 60)

    def card(self, state, size, chosen):
        from mint.tools import switches
        keys = state.get("keys", [k for k in chosen["which"] if k in switches.BY_KEY])
        if not keys:
            return kit.button("go", "Pick", "switch.2", tip="Pick your switches") if size.small else \
                kit.message("Pick your switches.", "Choose", "go", symbol="switch.2")
        out = []
        for key in keys[:self.holds(size, chosen)[1]]:
            s, on = switches.BY_KEY[key], bool(state.get("on", {}).get(key))
            out.append(kit.button("throw", s.title, s.symbol if on or s.action else s.symbol_off, value=key, on=on,
                                  tint="#%02x%02x%02x" % tuple(round(c * 255) for c in s.rgb), tip=s.title))
        if size.small:
            return kit.grid(*out, cols=2 if size == (0.5, 1) and len(out) > 2 else 0, gap=4)
        return kit.grid(*out, cols=2 if size.h == 1 and size.w < 3 and len(out) in (3, 4) else 0, gap=5)

    def do(self, action, value, chosen):
        from mint.tools import switches
        if switches.BY_KEY[value].action:
            return kit.went_wrong(switches.run(value))
        said = switches.turn(value, not switches.state(value))
        if said.startswith("NOT DONE YET"):
            return "Shortcuts is open: click Add Shortcut (once for each), then press this again."
        return kit.went_wrong(said)


WIDGET = Switches()
