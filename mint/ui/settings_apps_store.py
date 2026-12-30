# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ Mint apps, below its bar (settings_apps_find.py), made for a hundred apps:

    Get apps        its front: a few featured ones (the list says which: mint-apps/store.json), the categories, what is new, and a
                    short shelf per category with "See all". A category, a filter or a search is one list of rows.
    On your Mac     what is here, as rows by category: its shortcut, Open, pin, and a switch. What has a new version is on top.

The items come from settings_apps.items. A row is made of few views, and only the featured ones have a moving scene, so that a long
list is drawn at once."""

from __future__ import annotations

import threading
from datetime import date

import AppKit
import objc
import Quartz

from mint.core import parts, prefs
from mint.tools import mint_apps
from mint.ui import settings as _sw
from mint.ui import settings_art
from mint.ui import settings_apps_find as find

SHELF = 4                                        # rows of a category on the front
HERO_H, HERO_SCALE = 164.0, 1.7
GAP = 14.0
CELL_H = 62.0                                    # a row of the store: two beside each other
ROW_H = 48.0                                     # a row of what is on this Mac
KIND_H = 50.0


# --- small parts ---------------------------------------------------------------------------------------------------------

def _apps():
    from mint.ui import settings_apps
    return settings_apps


def count(n: int) -> str:
    return f"{n} app" + "s" * (n != 1)


def heading(owner, page, title: str, icon=None, also: str = "", button: str = "", act=None) -> None:
    """A title over a shelf, with what there is to do about all of it at the right."""
    x = 4.0
    if icon:
        image = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(icon[0], None)
        view = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(3, page.y + 1, 20, 18))
        view.setImage_(image.imageWithSymbolConfiguration_(
            AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(13, AppKit.NSFontWeightSemibold)))
        view.setContentTintColor_(_sw._rgb(icon[1]))
        page.doc.addSubview_(view)
        x = 29.0
    w = min(_sw._text_width(title, 15, bold=True) + 8, page.width - x - 120)
    owner._label(page.doc, title, x, page.y, w, h=20, size=15, bold=True)
    if also:
        owner._label(page.doc, also, x + w + 4, page.y + 3, 110, h=16, size=12, alpha=0.5)
    if button:
        w = _sw._text_width(button, 12) + 12
        link = AppKit.NSButton.alloc().initWithFrame_(AppKit.NSMakeRect(page.width - w, page.y, w, 20))
        link.setBordered_(False)
        link.setAttributedTitle_(AppKit.NSAttributedString.alloc().initWithString_attributes_(button, {
            AppKit.NSFontAttributeName: AppKit.NSFont.systemFontOfSize_(12), AppKit.NSForegroundColorAttributeName: AppKit.NSColor.linkColor()}))
        link.setAccessibilityLabel_(f"{button}: {title}")
        owner._on(link, lambda _control: act())
        page.doc.addSubview_(link)
    page.gap(30)


def line(owner, page, words: str) -> None:
    owner._label(page.doc, words, 4, page.y, page.width - 8, h=18, size=12, alpha=0.6).setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
    page.gap(28)


def _cut(label):
    label.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
    return label


def pill(owner, view, item, right: float, mid_y: float):
    """The one thing to do with an app, or how it stands. -> the view (None: nothing to say)."""
    tint, title = item.tint, item.title
    if item.busy:                                # (the old copy isn't opened while a new one goes in)
        return owner._chip(view, item.state, right, mid_y, "off", max_w=112)
    if item.act is not None:                     # Install, Update
        chip = owner._chip(view, item.state, right, mid_y, tint, handler=item.act)
        chip.layer().setBackgroundColor_(_sw._cgc(_sw._rgb(tint)))
        chip.label.setTextColor_(AppKit.NSColor.whiteColor())
        chip.button.setAccessibilityLabel_(f"{item.state} {title}")
        return chip
    if item.here and item.opens is not None:
        chip = owner._chip(view, "Open", right, mid_y, tint, handler=item.opens)
        chip.button.setAccessibilityLabel_(f"Open {title}")
        return chip
    if item.here:
        return owner._chip(view, "On" if item.on else "Off", right, mid_y, tint if item.on else "off")
    return owner._chip(view, item.state, right, mid_y, "off", max_w=112) if item.state else None


def _press(view, item, owner, words: str) -> None:
    view.on_click = lambda _view: owner.select(item.key)
    view.setAccessibilityElement_(True)
    view.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
    view.setAccessibilityLabel_(words)


def _speak(view, *behind) -> None:
    """What shows only under the pointer, for who has none: VoiceOver offers it as actions of the row."""
    def does(button):
        def act() -> bool:
            button.performClick_(None)
            return True
        return AppKit.NSAccessibilityCustomAction.alloc().initWithName_handler_(str(button.accessibilityLabel()), act)
    view.setAccessibilityCustomActions_([does(getattr(part, "button", part)) for part in behind])


# --- the store -----------------------------------------------------------------------------------------------------------

class MintAppCell(_sw._SettingsTile):
    """One app of the store in a list: its symbol, its name, what it does, and Install or Open."""


def cells(owner, page, items: list) -> None:
    """Two beside each other. Why one can't be installed stands under its name: it is too long for the corner."""
    w = (page.width - GAP) / 2
    for n, item in enumerate(items):
        cell = MintAppCell.alloc().initWithFrame_(AppKit.NSMakeRect(n % 2 * (w + GAP), page.y + n // 2 * (CELL_H + 8), w, CELL_H))
        cell.setWantsLayer_(True)
        cell.layer().setCornerRadius_(12)
        cell.layer().setMasksToBounds_(True)
        cell.layer().setBackgroundColor_(_sw._cgc(AppKit.NSColor.controlBackgroundColor()))
        cell.layer().setBorderColor_(_sw._cgc(AppKit.NSColor.separatorColor()))
        cell.layer().setBorderWidth_(0.5)
        _sw._symbol_icon(item.symbol, item.tint)(cell, 11, 11, 40)
        words = f"{item.about}. {item.why}." if item.why else item.about
        chip = pill(owner, cell, item, w - 11, CELL_H / 2) if not item.why else None
        room = w - 61 - 11 - (chip.frame().size.width + 8 if chip is not None else 0)
        _cut(owner._label(cell, item.title, 61, 8, room, h=17, size=13, bold=True))
        about = owner._label(cell, words, 61, 26, room, h=28, size=11, alpha=0.6, lines=2)
        about.cell().setTruncatesLastVisibleLine_(True)
        about.setToolTip_(words)
        _press(cell, item, owner, f"{item.title}, {item.about}, {state_words(item)}")
        page.doc.addSubview_(cell)
    page.gap((len(items) + 1) // 2 * (CELL_H + 8) + (12 if items else 0))


def state_words(item) -> str:
    return "On your Mac" if item.here and item.act is None and not item.busy else item.state


class MintAppHero(_sw._SettingsTile):
    """The first of the featured ones: its scene, large, as it is in the end; it plays once more when the pointer comes."""

    def mouseEntered_(self, event):
        if self.scene is not None:
            self.scene.again()

    def mouseExited_(self, event):
        """(It stays as it is.)"""

    @objc.python_method
    def _glow(self, amount: float) -> None:
        """(Its own colours are bright enough.)"""


def hero(owner, page, item) -> None:
    view = MintAppHero.alloc().initWithFrame_(AppKit.NSMakeRect(0, page.y, page.width, HERO_H))
    view.setWantsLayer_(True)
    view.layer().setCornerRadius_(16)
    view.layer().setMasksToBounds_(True)
    view.scene = _apps()._band(view, item.key, item.symbol, item.tint, page.width, HERO_H, HERO_SCALE, page.width * 0.745)
    if view.scene is not None:
        view.scene.settle()
    words = page.width * 0.49
    for text, y, h, size, bold, alpha in (("Featured", 24, 15, 11, True, 0.75), (item.title, 41, 30, 23, True, 1.0), (item.about, 74, 34, 13, False, 0.9)):
        label = owner._label(view, text, 24, y, words, h=h, size=size, bold=bold, lines=2 if size == 13 else 1)
        label.setTextColor_(AppKit.NSColor.whiteColor().colorWithAlphaComponent_(alpha))
        label.cell().setTruncatesLastVisibleLine_(True)
    act, title = (None, item.state) if item.busy else (item.act, item.state) if item.act is not None else (item.opens, "Open") if item.here and item.opens is not None else (None, "")
    title = title or ("See its page" if item.here else item.state or "See its page")
    w = _sw._text_width(title, 12, bold=True) + 30
    button = _sw._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(24, HERO_H - 46, w, 26))
    button.setWantsLayer_(True)
    button.layer().setCornerRadius_(13)
    button.layer().setBackgroundColor_(Quartz.CGColorCreateSRGB(1, 1, 1, 0.95))
    label = owner._label(button, title, 0, 5, w, h=16, size=12, bold=True)
    label.setAlignment_(AppKit.NSTextAlignmentCenter)
    label.setTextColor_(_sw._rgb(tuple(c * 0.62 for c in item.tint)))
    click = AppKit.NSButton.alloc().initWithFrame_(button.bounds())
    click.setTransparent_(True)
    click.setBordered_(False)
    click.setTitle_("")
    click.setAccessibilityLabel_(f"{title} {item.title}")
    owner._on(click, lambda _control: act() if act is not None else owner.select(item.key))
    button.addSubview_(click)
    view.addSubview_(button)
    _press(view, item, owner, f"Featured: {item.title}, {item.about}, {state_words(item)}")
    page.doc.addSubview_(view)
    page.gap(HERO_H + GAP)


class MintKindTile(_sw._SettingsTile):
    """A category: a click shows all of its apps."""


def kinds(owner, page, every: list) -> None:
    have = [(key, title, [item for item in every if item.kind == key]) for key, title in mint_apps.KINDS.items()]
    have = [row for row in have if row[2]]
    w, across = (page.width - 2 * 10) / 3, 3
    for n, (key, title, items) in enumerate(have):
        symbol, tint = find.KIND_ICONS[key]
        tile = MintKindTile.alloc().initWithFrame_(AppKit.NSMakeRect(n % across * (w + 10), page.y + n // across * (KIND_H + 10), w, KIND_H))
        _sw._tint(tile, tint, 0.10, 0.25)
        tile.layer().setCornerRadius_(12)
        _sw._symbol_icon(symbol, tint)(tile, 10, 11, 28)
        _cut(owner._label(tile, title, 46, 9, w - 52, h=16, size=12, bold=True))
        owner._label(tile, count(len(items)), 46, 26, w - 52, h=15, size=11, alpha=0.55)
        tile.on_click = lambda _tile, key=key: find.reset(owner, kind=key)
        tile.setAccessibilityElement_(True)
        tile.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
        tile.setAccessibilityLabel_(f"{title}, {count(len(items))}")
        page.doc.addSubview_(tile)
    page.gap((len(have) + across - 1) // across * (KIND_H + 10) + 14)


def by_place(items: list) -> list:
    """The featured ones first, then by name."""
    return sorted(items, key=lambda item: (item.star, item.title.lower()))


def picks(every: list, today: date | None = None) -> list:
    """Up to three featured ones, others every day; first those that aren't here yet."""
    chosen, turn = sorted((item for item in every if item.star < find.NO_STAR and not item.why), key=lambda item: item.star), (today or date.today()).toordinal()
    out = []
    for group in ([item for item in chosen if not item.here], [item for item in chosen if item.here]):
        at = turn % len(group) if group else 0
        out += group[at:] + group[:at]
    return out[:3]


def front(owner, page, every: list) -> None:
    first = picks(every)
    owner._anchor(page, "get_more")
    if first:
        hero(owner, page, first[0])
        if len(first) == 3:
            _apps()._tiles(owner, page, first[1:])
            page.gap(12)
    if not mint_apps.catalogue():                # (only Mint's own until the list is here)
        line(owner, page, owner._apps_said)
    heading(owner, page, "Categories")
    kinds(owner, page, every)
    new = find.newest(every)
    if new:
        heading(owner, page, "New", ("sparkles", (0.95, 0.62, 0.18)), button="See all" if len(new) > SHELF else "",
                act=lambda: find.reset(owner, only="new"))
        cells(owner, page, new[:SHELF])
    for key, title in mint_apps.KINDS.items():
        items = by_place([item for item in every if item.kind == key])
        if items:
            heading(owner, page, title, find.KIND_ICONS[key], button=f"See all {len(items)}" if len(items) > SHELF else "",
                    act=lambda key=key: find.reset(owner, kind=key))
            cells(owner, page, items[:SHELF])
    rest = by_place([item for item in every if not item.kind])
    if rest:
        heading(owner, page, "More")
        cells(owner, page, rest)
    owner._anchor(page, "make_own")
    page.section()
    owner._row_buttons(page, "Make your own", [("Open the guide", 120, lambda: _sw._open(_apps().GUIDE))],
                       hint="A Mint app is a small folder on GitHub. The guide starts with one you can build in five minutes.",
                       icon=_sw._symbol_icon("hammer.fill", _apps().MINT))
    page.end("All apps are free, and checked before they show here. What you don't install never runs.")


def listing(owner, page, items: list, state) -> None:
    """What was asked for: a category, a filter, a search."""
    title = "Found" if state.query.strip() else mint_apps.KINDS.get(state.kind) or dict(find.ONLY[state.view]).get(state.only) or "Apps"
    heading(owner, page, title, find.KIND_ICONS.get(state.kind) if not state.query.strip() else None, count(len(items)),
            "Back to all apps", lambda: find.start_again(owner))
    if state.view == "here":
        rows(owner, page, items)
    else:
        cells(owner, page, items)


# --- what is on this Mac -------------------------------------------------------------------------------------------------

class MintAppRow(_sw._SettingsTile):
    """One app that is here. Its shortcut makes way for Open while the pointer is on it."""

    @objc.python_method
    def over(self, on: bool) -> None:
        for view, shows in self.changes:
            view.setHidden_(shows != on)

    def mouseEntered_(self, event):
        objc.super(MintAppRow, self).mouseEntered_(event)
        self.over(True)

    def mouseExited_(self, event):
        objc.super(MintAppRow, self).mouseExited_(event)
        self.over(False)


def rows(owner, page, items: list) -> None:
    """In one card."""
    page.section()
    for item in items:
        card, top = page.block(ROW_H)
        row = MintAppRow.alloc().initWithFrame_(AppKit.NSMakeRect(0, top, page.width, ROW_H))
        row.setWantsLayer_(True)
        row.changes = []
        right = page.width - 14
        if item.turn is not None:
            switch = owner._switch(row, right - 38, (ROW_H - 22) / 2, item.on, item.turn)
            switch.setAccessibilityLabel_(item.title)
        right -= 38 + 14                         # (kept free where there is no switch: the shortcuts stay in one column)
        pinned = item.key in owner._pinned
        pin = _apps().row_pin(owner, row, item.key, item.title, right - 22, (ROW_H - 22) / 2, pinned)
        if not pinned:
            pin.setHidden_(True)
            row.changes.append((pin, True))
        right -= 22 + 8
        left = right
        chip = None
        if item.act is not None:                 # Update
            left = pill(owner, row, item, right, ROW_H / 2).frame().origin.x
        else:
            if item.state:
                w = min(_sw._text_width(item.state, 12) + 6, 130)
                said = _cut(owner._label(row, item.state, right - w, (ROW_H - 16) / 2, w, h=16, size=12, alpha=0.5))
                said.setAlignment_(AppKit.NSTextAlignmentRight)
                left = right - w
            if item.opens is not None and not item.busy:
                chip = pill(owner, row, item, right, ROW_H / 2)
                chip.setHidden_(True)
                left = min(left, chip.frame().origin.x)
                row.changes.append((chip, True))
                if item.state:
                    row.changes.append((said, False))
        _sw._symbol_icon(item.symbol, item.tint)(row, 14, 9, 30)
        _cut(owner._label(row, item.title, 56, 7, left - 64, h=17, size=13, bold=True))
        _cut(owner._label(row, item.about, 56, 25, left - 64, h=15, size=11, alpha=0.55)).setToolTip_(item.about)
        _press(row, item, owner, f"{item.title}, {item.about}, {item.state}")
        _speak(row, pin, *([chip] if chip is not None else []))
        card.addSubview_(row)
    page.end()
    page.gap(-4)


def library(owner, page, items: list) -> None:
    fresh = [item for item in items if item.update]
    if fresh:
        ready = [item for item in fresh if item.act is not None]
        heading(owner, page, "New versions", ("arrow.down.circle.fill", (0.2, 0.55, 0.95)), button="Update all" if len(ready) > 1 else "",
                act=lambda: [item.act() for item in ready])
        rows(owner, page, fresh)
    for key, title in [*mint_apps.KINDS.items(), ("", "More")]:
        some = sorted((item for item in items if item.kind == key and not item.update), key=lambda item: item.title.lower())
        if some:
            heading(owner, page, title, find.KIND_ICONS.get(key))
            rows(owner, page, some)


def turner(owner, key: str):
    """What the switch of an app in the list does. None: it has no switch (Mint Windows and Mint Switches have several, on their page)."""
    if key.startswith(_sw.ADDED):
        ident = key.partition(":")[2]
        return lambda on: _turned(owner, "mint_apps", lambda: mint_apps.turn(ident, on))
    pref = parts.SWITCHED.get(key)

    def own(on: bool) -> None:
        _turned(owner, pref, lambda: prefs.set(pref, on))
        if on and key == "meetings":
            owner._say_meeting_needs()           # (as the switch on its page does)
    return own if pref else None


def _turned(owner, pref: str, turn) -> None:
    turn()
    owner._drawn[pref] = prefs.get(pref)         # (this page did it: the switch may finish its move before it is drawn anew)
    _sw.AppHelper.callLater(0.35, _apps()._again, owner, "mint_apps")


def opener(owner, key: str, app):
    """Opens it, as its icon in Applications does (app/lite_apps.py ▸ open). None: it has nothing to open but its page."""
    from mint.core import own_apps
    own = own_apps.APPS.get(key)
    if own is not None:
        if own.mac_app in ("", "settings") or not parts.on(key):
            return None
    elif mint_apps.mac_app(app) in ("", "settings") or not mint_apps.is_on(app.id) or mint_apps.why_not(app):
        return None

    def ask() -> None:
        from mint.app import lite_client
        if not lite_client.request("open_app", 12.0, id=key.rpartition(":")[2]).get("ok"):
            _sw.AppHelper.callAfter(owner.select, key)       # (its page says what is wrong)
    return lambda: threading.Thread(target=ask, daemon=True, name="mint-app-open").start()


def page(owner, page, every: list) -> None:
    state = find.shown(owner)
    owner._apps_first = ""
    if state.asked:                              # what fits, in one list
        fits = find.found(every, state)
        owner._apps_first = fits[0].key if fits and state.query.strip() else ""
        listing(owner, page, fits, state) if fits else find.nothing(owner, page, every)
        return
    if state.view == "get":
        front(owner, page, every)
        return
    ours = [item for item in every if item.here]
    library(owner, page, ours) if ours else find.nothing(owner, page, every)
    owner._anchor(page, "apps_auto")
    page.section()
    owner._row_switch(page, mint_apps.AUTO, "Update apps automatically",
                      "New versions go in while you're away from the Mac. Each app's page has a switch of its own too.") \
        .setAccessibilityLabel_("Update apps automatically")
    owner._anchor(page, "mac_apps")
    _apps().icons_row(owner, page)
    page.end()
