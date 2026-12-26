# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Your apps, one click away."""

import subprocess

from mint.widgets import kit


class Apps(kit.Widget):
    id, title, symbol, tint = "apps", "Apps", "square.grid.3x3.fill", "purple"
    about = "The apps you pick, one click away."
    sizes = ("2x1", "1x1", "4x1", "2x2", "1x2")
    options = (kit.apps("which", "Apps", ("com.apple.Safari", "com.apple.mail", "com.apple.Notes", "com.apple.finder")),)

    def card(self, state, size, chosen):
        if not chosen["which"]:
            return kit.message("Pick your apps.", "Choose", "go")
        return kit.grid(*(kit.button("open", app=app, value=app, tip=f"Open {kit.app_name(app)}", plain=True)
                          for app in chosen["which"]))

    def do(self, action, value, chosen):
        done = subprocess.run(["open", "-b", value], capture_output=True, text=True, timeout=20)
        return None if done.returncode == 0 else f"{kit.app_name(value)} isn’t on this Mac."


WIDGET = Apps()
