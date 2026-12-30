# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Your apps, one click away."""

import subprocess

from mint.widgets import kit


class Apps(kit.Widget):
    id, title, symbol, tint = "apps", "Apps", "square.grid.3x3.fill", "purple"
    about = "The apps you pick, one click away."
    sizes = ("2x1", "1x1", "4x1", "2x2", "1x2", "0.5x1", "1x0.5", "0.5x0.5")
    options = (kit.apps("which", "Apps", ("com.apple.Safari", "com.apple.mail", "com.apple.Notes", "com.apple.finder")),)

    def holds(self, size, chosen):
        return "which", {(0.5, 1): 4, (1, 0.5): 5, (0.5, 0.5): 2}.get(tuple(size), 60)

    def card(self, state, size, chosen):
        if not chosen["which"]:
            return kit.button("go", "Apps", "plus", tip="Pick your apps") if size.small else kit.message("Pick your apps.", "Choose", "go")
        return kit.grid(*(kit.button("open", app=app, value=app, tip=f"Open {kit.app_name(app)}", plain=True)
                          for app in chosen["which"][:self.holds(size, chosen)[1]]), gap=3 if size.small else 6)

    def do(self, action, value, chosen):
        done = subprocess.run(["open", "-b", value], capture_output=True, text=True, timeout=20)
        return None if done.returncode == 0 else f"{kit.app_name(value)} isn’t on this Mac."


WIDGET = Apps()
