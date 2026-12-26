# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A widget for every Mint app that is installed. What is on it is in the app's own folder (app.json, "widget": its buttons and
switches, each with a short name and a symbol); an app that says nothing gets its commands, named as well as Mint can."""

from __future__ import annotations

from mint.widgets import kit

SMALL = {"a", "all", "an", "and", "as", "at", "for", "from", "in", "is", "it", "its", "of", "on", "or", "the", "them", "this", "to",
         "was", "what", "with"}
SIGNS = (("lock", "lock.fill"), ("remove", "trash"), ("delete", "trash"), ("forget", "eraser.fill"), ("clear", "eraser.fill"),
         ("add", "plus"), ("new", "plus"), ("make", "plus"), ("change", "slider.horizontal.3"), ("hide", "eye.slash"),
         ("start", "play.fill"), ("stop", "stop.fill"), ("copy", "doc.on.doc.fill"), ("open", "macwindow"), ("show", "eye.fill"))
AWAY = ("remove", "delete", "uninstall")
SWITCH = "set:"


def brief(title: str) -> str:
    """The first words of a sentence, for a small button: "Forget what was just copied" -> "Forget"."""
    out: list = []
    for word in title.split(",")[0].split():
        if out and (word.lower() == "or" or len(" ".join([*out, word])) > 16):
            break
        out.append(word)
    while len(out) > 1 and out[-1].lower() in SMALL:
        out.pop()
    return " ".join(out)[:18]


def sign(title: str, usual: str) -> str:
    first = title.split()[0].lower().strip(",.") if title.split() else ""
    return next((symbol for word, symbol in SIGNS if word == first), usual)


class AppWidget(kit.Widget):
    group = "Mint apps"
    sizes = ("2x1", "1x1", "1x2", "2x2", "3x1", "4x1")

    def __init__(self, app) -> None:
        self.app = app
        self.id, self.title, self.about, self.symbol = f"app:{app.id}", app.name, app.about, app.symbol
        self.tint = "#%02x%02x%02x" % tuple(max(0, min(255, round(c * 255))) for c in app.tint)
        titles = {**dict(app.commands), **{SWITCH + row.key: row.title for row in app.rows if row.kind == "switch"}}
        self.parts = {(SWITCH if part.switch else "") + part.key: (part.title, part.symbol) for part in app.widget}
        usual = list(self.parts)
        if not usual:                                            # (one button per name: "Compress" twice tells nobody anything)
            named = {brief(title): key for key, title in reversed(app.commands) if title.split()[0].lower() not in AWAY}
            usual = [key for key, _ in app.commands if key in named.values()][:4]
        for key, title in app.commands:                          # (the others can be picked too)
            self.parts.setdefault(key, (brief(title), sign(title, app.symbol)))
        self.said = {key: titles[key] for key in self.parts}
        if len(self.parts) > 1:
            self.options = (kit.several("which", "Buttons", tuple(self.said.items()), usual),)
        self.usual = usual

    def read(self, chosen):
        from mint.tools import mint_apps
        return {"on": mint_apps.is_on(self.app.id),
                "set": {row.key: mint_apps.value(self.app, row.key) for row in self.app.rows if row.kind == "switch"}}

    def sample(self):
        return {"on": True, "set": {row.key: row.default for row in self.app.rows if row.kind == "switch"}}

    def card(self, state, size, chosen):
        head = kit.tile(self.app.symbol, self.tint, "l" if size.h > 1 and size.w > 1 else "m", "go", f"settings:app:{self.app.id}",
                        f"{self.app.name} settings")
        if state and not state["on"]:
            on = kit.button("turn_on", "Turn on", tint=self.tint, soft=True, tip=f"Turn {self.app.name} on")
            words = kit.column(kit.text(self.app.name, bold=True), kit.text("Off", "s", dim=True), gap=0)
            if size.w > 1:
                return kit.wash(kit.row(head, words, kit.space(), on, gap=9), self.tint)
            return kit.wash(kit.column(kit.row(head, words, gap=8), on, gap=8) if size.h > 1 else kit.grid(on), self.tint)
        now = (state or {}).get("set", {})
        shown = [self._button(key, now) for key in chosen.get("which") or self.usual if key in self.parts]
        if size == (1, 1):
            return kit.wash(kit.grid(*shown[:1]), self.tint)
        if size.h == 1:
            return kit.wash(kit.row(head, kit.grid(*shown[:3 * size.w - 2], cols=min(len(shown), 3 * size.w - 2)), gap=9), self.tint)
        if size.w == 1:
            return kit.wash(kit.column(kit.row(head, kit.text(self.app.name, "s", bold=True), gap=7), kit.grid(*shown[:2], cols=1), gap=7), self.tint)
        words = kit.column(kit.text(self.app.name, bold=True), kit.text(self.app.about, "s", dim=True), gap=0)
        return kit.wash(kit.column(kit.row(head, words, gap=10), kit.grid(*shown[:8], cols=min(4, len(shown)) if len(shown) != 6 else 3), gap=9),
                        self.tint)

    def _button(self, key: str, now: dict) -> dict:
        title, symbol = self.parts[key]
        if key.startswith(SWITCH):
            on = now.get(key[len(SWITCH):]) is True
            return kit.button("switch", title, symbol, value=key[len(SWITCH):], on=on, tint=self.tint, tip=f"{self.said[key]}: {'on' if on else 'off'}")
        return kit.button("command", title, symbol, value=key, tint=self.tint, soft=True, tip=self.said[key])

    def do(self, action, value, chosen):
        from mint.tools import mint_apps
        if action == "turn_on":
            mint_apps.turn(self.app.id, True)
            return None
        if action == "switch":
            mint_apps.set_value(self.app, value, not mint_apps.value(self.app, value))
            return None
        return kit.went_wrong(mint_apps.control(str(value), self.app.name))


def _widget(app) -> kit.Widget | None:
    return AppWidget(app) if app is not None and (app.commands or app.widget) else None


def get(ident: str) -> kit.Widget | None:
    from mint.tools import mint_apps
    return _widget(mint_apps.get(ident))


def every() -> list:
    from mint.tools import mint_apps
    return [one for one in map(_widget, mint_apps.installed().values()) if one is not None]
