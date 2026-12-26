# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Sound and screen brightness as sliders."""

from mint.widgets import kit
from mint.widgets.levels import mac


class Levels(kit.Widget):
    id, title, symbol, tint = "levels", "Sound and brightness", "slider.horizontal.3", "blue"
    about = "Two sliders for the sound and the screen."
    group = "Mac"
    sizes = ("2x1", "1x1", "3x1")
    every = 2.0
    options = (kit.choice("which", "Show", (("both", "Both"), ("sound", "Sound"), ("light", "Brightness")), "both"),)

    def read(self, chosen):
        return {"sound": mac.sound() if chosen["which"] != "light" else None, "muted": mac.muted(),
                "light": mac.light() if chosen["which"] != "sound" else None}

    def sample(self):
        return {"sound": 0.55, "light": 0.8, "muted": False}

    def card(self, state, size, chosen):
        if not state:
            return kit.text("Looking…", "s", dim=True)
        rows = []
        if state["sound"] is not None:
            quiet = state["muted"] or state["sound"] == 0
            rows.append(kit.row(kit.button("mute", symbol="speaker.slash.fill" if quiet else "speaker.wave.2.fill", plain=True,
                                           tip="Sound on" if quiet else "Mute", value=not quiet),
                                kit.slider("sound", 0 if state["muted"] else state["sound"], tint="blue", tip="Sound"), gap=4))
        if state["light"] is not None:
            rows.append(kit.row(kit.button("dim", symbol="sun.max.fill", plain=True, tip="Half as bright, or full",
                                           value=0.5 if state["light"] > 0.75 else 1.0),
                                kit.slider("light", state["light"], tint="amber", tip="Brightness"), gap=4))
        if not rows:
            return kit.message("This screen or speaker has no level that a Mac can set.")
        return kit.column(*rows, gap=2)

    def do(self, action, value, chosen):
        if action == "mute":
            done = mac.set_muted(bool(value))
            if done and not value and not mac.sound():
                done = mac.set_sound(0.25)                          # (not muted, but at 0: still nothing to hear)
        elif action == "sound":
            done = mac.set_sound(value)
        else:
            done = mac.set_light(value)
        return None if done else "This one can’t be set from here."


WIDGET = Levels()
