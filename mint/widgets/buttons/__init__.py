# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Buttons of your own: ask Mint something, run a shortcut, open a link or an app."""

import re
import subprocess

from mint.widgets import kit

SYMBOLS = {"ask": "sparkles", "shortcut": "bolt.fill", "link": "link", "app": "app.fill"}


def address(what: str) -> str:
    """A link as typed ("example.com") as one that opens; "" for what isn't a web or mail address."""
    what = what.strip()
    if re.match(r"(https?://|mailto:)\S+$", what, re.I):
        return what
    return f"https://{what}" if re.match(r"[\w-]+(\.[\w-]+)+(:\d+)?(/\S*)?$", what) else ""


class Buttons(kit.Widget):
    id, title, symbol, tint = "buttons", "My buttons", "button.programmable", "mint"
    about = "Ask Mint something, run a shortcut, open a link: your own buttons."
    sizes = ("2x1", "1x1", "1x2", "2x2", "4x1", "0.5x1", "1x0.5", "0.5x0.5")
    options = (kit.buttons("mine", "Buttons", (
        {"title": "My day", "symbol": "sun.max.fill", "kind": "ask", "what": "What does my day look like?"},
        {"title": "Tidy windows", "symbol": "rectangle.3.group", "kind": "ask", "what": "Put my windows side by side"})),)

    def holds(self, size, chosen):
        return "mine", {(0.5, 1): 1, (1, 0.5): 1, (0.5, 0.5): 1}.get(tuple(size), 60)

    def card(self, state, size, chosen):
        if not chosen["mine"]:
            return kit.button("go", "Add", "plus", tip="Make your first button") if size.small else kit.message("Make your first button.", "Make one", "go")
        return kit.grid(*(kit.button("ask" if b["kind"] == "ask" else "press", b["title"], b.get("symbol") or SYMBOLS[b["kind"]],
                                     value=b["what"] if b["kind"] == "ask" else n, tint="mint", tip=b["title"] or b["what"] or "A button without a name")
                          for n, b in enumerate(chosen["mine"][:self.holds(size, chosen)[1]])))

    def do(self, action, value, chosen):
        one = chosen["mine"][int(value)]
        if one["kind"] == "shortcut":
            from mint.tools import shortcuts
            if one["what"] not in shortcuts.names(fresh=True):
                return f"There is no shortcut called “{one['what']}”."
            said = shortcuts.run(one["what"])
            return None if said.startswith("Ran ") else said.partition(": ")[2] or said
        if one["kind"] == "link":
            place = address(one["what"])
            if not place:
                return f"“{one['what']}” isn’t a web address."
            return None if subprocess.run(["open", place], timeout=20).returncode == 0 else "That link didn’t open."
        done = subprocess.run(["open", "-b", one["what"]], capture_output=True, timeout=20)
        return None if done.returncode == 0 else f"{kit.app_name(one['what'])} isn’t on this Mac."


WIDGET = Buttons()
