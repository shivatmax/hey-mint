# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ Mint apps: finding one among many. The bar above the apps (it stays while they scroll): a search field beside the
page's title, and under it Get apps | On your Mac, a menu with the categories (mint_apps.KINDS) and one with filters (ONLY). What is
below it is drawn by settings_apps_store.py.

A change draws only the page below the bar again (SettingsWindow.redraw_page), so the field is never taken away while someone types
in it. What is chosen stays while the window is open: an app's page and back is the same list."""

from __future__ import annotations

from dataclasses import dataclass

import AppKit

from mint.core import own_apps
from mint.tools import mint_apps
from mint.ui import settings as _sw
from mint.ui import settings_art

VIEWS = (("get", "Get apps"), ("here", "On your Mac"))                    # (Get apps has all of them; the ones here can be opened)
ONLY = {"get": (("", "All apps"), ("away", "Not on your Mac"), ("new", "New")),
        "here": (("", "All apps"), ("on", "Switched on"), ("off", "Switched off"), ("update", "New version"), ("pinned", "Pinned"))}
GREY = (0.5, 0.54, 0.62)
NO_STAR = 999
BAR_H = 38.0
TABS_W, ONLY_W = 190.0, 150.0
FIELD_W = 200.0
KIND_ICONS = {"windows": ("macwindow.on.rectangle", (0.36, 0.52, 0.96)), "files": ("doc.on.doc.fill", (0.18, 0.66, 0.79)),
              "voice": ("waveform", (0.95, 0.45, 0.45)), "pictures": ("photo.on.rectangle.angled", (0.62, 0.42, 0.93)),
              "sound": ("speaker.wave.2.fill", (0.93, 0.36, 0.56)), "write": ("text.cursor", (0.30, 0.62, 0.42)),
              "focus": ("timer", (0.35, 0.45, 0.85)), "mac": ("slider.horizontal.3", (0.95, 0.62, 0.18)),
              "dev": ("chevron.left.forwardslash.chevron.right", (0.40, 0.46, 0.55)), "fun": ("gamecontroller.fill", (0.85, 0.42, 0.75))}


@dataclass
class Shown:
    """What the page shows of all the apps."""
    view: str = "get"
    kind: str = ""
    query: str = ""
    only: str = ""

    @property
    def asked(self) -> bool:
        """Is it a list of what was found, rather than the page as it is?"""
        return bool(self.kind or self.only or self.query.strip())


@dataclass(frozen=True)
class Item:
    """One app, as the page and the search need it."""
    key: str
    title: str
    here: bool
    kind: str
    words: str                               # what it is found by, besides its name
    symbol: str = ""
    about: str = ""                          # one line
    tint: tuple = ()
    state: str = ""                          # its shortcut, Install, Update, Off
    on: bool = False                         # switched on (it may still wait for something: state says it)
    act: object = None                       # what a click on the state does
    opens: object = None                     # opens it (None: it has only its page)
    turn: object = None                      # switches it on or off (None: not from here)
    update: bool = False                     # there is a new version
    pinned: bool = False
    star: int = NO_STAR                      # its place among the featured ones
    day: str = ""                            # when it came to the list, if it is new
    busy: bool = False                       # it is being installed or updated: state says how it goes
    why: str = ""                            # it can't be installed here: why


def shown(owner) -> Shown:
    return owner.__dict__.setdefault("_apps_shown", Shown())


def forget(owner) -> None:
    owner.__dict__.pop("_apps_shown", None)
    owner._apps_field = None


def everything(owner) -> None:
    """All of them again: nothing typed, nothing chosen."""
    owner._apps_shown = Shown()
    if getattr(owner, "_apps_field", None) is not None:
        owner._apps_field.setStringValue_("")


def reveal(owner, anchor: str) -> str:
    """Before the page opens at a part of it (a search in the sidebar): that part is there. -> the anchor to scroll to."""
    everything(owner)
    if anchor in ("apps_auto", "mac_apps"):
        owner._apps_shown.view = "here"
    if anchor != "get_more":
        return anchor
    return ""


# --- which ones ---------------------------------------------------------------------------------------------------------

def kind_of(key: str) -> str:
    """Of a page's key: one of mint_apps.KINDS, or "" when the app doesn't say."""
    own = own_apps.APPS.get(key)
    return own.kind if own is not None else mint_apps.kind_of(key.partition(":")[2])


def own_words(key: str) -> str:
    """What one that comes with Mint is found by: the same words as in the sidebar's search."""
    return " ".join(f"{label.rpartition(' ▸ ')[2]} {keys}" for page, _, label, keys in _sw.SEARCH if page == key)


SMALL = frozenset("a an the my your me i to of for on in with and or is it do does how can want make get take app apps mint".split())


def _one(word: str, y: bool = False) -> str:
    """One of several is as good as the one: "screenshots", "volumes". `y`: battery for batteries (movies are no "movy")."""
    if y and len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _fitting(items: list, words: list) -> list:
    scored, begins = [], []
    for item in items:
        hay = f"{item.title} {item.words} {mint_apps.KINDS.get(item.kind, '')}"
        score = _sw.search_score(words, hay, item.title)
        if score:
            tokens = _sw.search_words(hay)
            scored.append((score, item))
            if all(any(token.startswith(word) for token in tokens) for word in words):
                begins.append((score, item))
    # In the middle of a word only when nothing begins with it: "art" is no search for "start".
    return [item for _, item in sorted(begins or scored, key=lambda pair: -pair[0])]


def newest(items: list) -> list:
    """The new ones, the newest first (of the same day: by name)."""
    return sorted(sorted((item for item in items if item.day), key=lambda item: item.title.lower()), key=lambda item: item.day, reverse=True)


FITS = {"away": lambda item: not item.here, "new": lambda item: bool(item.day), "on": lambda item: item.on, "off": lambda item: not item.on,
        "update": lambda item: item.update, "pinned": lambda item: item.pinned}


def found(items: list, state: Shown) -> list:
    """The items to show, the best first when something is typed."""
    left = [item for item in items if (state.view == "get" or item.here) and (not state.kind or item.kind == state.kind)
            and (not state.only or FITS[state.only](item))]
    if not state.query.strip():
        return newest(left) if state.only == "new" else sorted(left, key=lambda item: (item.star if state.view == "get" else 0, item.title.lower()))
    words = [word for word in (typed.strip("'") for typed in _sw.search_words(state.query)) if word]
    if not words:                            # (only signs)
        return []
    large = [word for word in words if word not in SMALL]
    for some in (words, large):              # (all of them, then without the small ones: "make a video smaller")
        for y in (False, True):
            if some and (fits := _fitting(left, [_one(word, y) for word in some])):
                return fits
    return []


def kinds(items: list, chosen: str) -> list:
    """[(value, words, icon)] for the menu: the kinds that have an app, and the chosen one."""
    have = {item.kind for item in items} | {chosen}
    return [("", "All categories", ("square.grid.2x2.fill", GREY))] + [
        (key, title, KIND_ICONS[key]) for key, title in mint_apps.KINDS.items() if key in have]


# --- the bar ------------------------------------------------------------------------------------------------------------

def field(owner, view, right: float, y: float) -> None:
    """The search field, ending at `right`. Kept when the window is drawn again, with what is typed in it."""
    box = getattr(owner, "_apps_field", None)
    if box is None:
        box = owner._apps_field = AppKit.NSSearchField.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, FIELD_W, 26))
        box.setPlaceholderString_("Search Mint apps")
        box.setDelegate_(owner.target)
        box.setSendsWholeSearchString_(False)
        box.setSendsSearchStringImmediately_(True)
        box.setAccessibilityLabel_("Search Mint apps")
        box.setStringValue_(shown(owner).query)
    box.setFrame_(AppKit.NSMakeRect(right - FIELD_W, y, FIELD_W, 26))
    owner._on(box, lambda control: typed(owner, control))
    box.removeFromSuperview()
    view.addSubview_(box)


def typed(owner, control) -> None:
    state, query = shown(owner), str(control.stringValue() or "")
    event = AppKit.NSApp.currentEvent() if AppKit.NSApp is not None else None
    at = event.timestamp() if event is not None else None
    if query != state.query:                 # (each key is told twice: by the field, and as its action)
        state.query = query
        owner._apps_typed = at
        owner.redraw_page()
        return
    if at is not None and at == getattr(owner, "_apps_typed", None):
        return                               # the Return that ends a word of an input method isn't one that opens
    enter = event is not None and event.type() == AppKit.NSEventTypeKeyDown and event.keyCode() in (36, 76)
    if enter and query.strip() and getattr(owner, "_apps_first", ""):
        owner.select(owner._apps_first)


def bar(owner, view, x: float, y: float, w: float, items: list) -> None:
    """Get apps | On your Mac, the categories, and the filters."""
    state = shown(owner)
    switch = AppKit.NSSegmentedControl.segmentedControlWithLabels_trackingMode_target_action_(
        [title for _, title in VIEWS], AppKit.NSSegmentSwitchTrackingSelectOne, None, None)
    switch.setFrame_(AppKit.NSMakeRect(x, y, TABS_W, 26))
    switch.setSegmentDistribution_(AppKit.NSSegmentDistributionFillProportionally)
    names = [key for key, _ in VIEWS]
    switch.setSelectedSegment_(names.index(state.view))
    switch.setAccessibilityLabel_("Which apps")

    def viewed(control) -> None:
        state.view = names[control.selectedSegment()]
        if state.only not in dict(ONLY[state.view]):
            state.only = ""
        owner.refresh()                      # (the filters are others)
    owner._on(switch, viewed)
    view.addSubview_(switch)
    owner._apps_views = switch

    def menu(options: list, name: str, words: str, right: float, least: float):
        popup = _sw._menu(settings_art.popup(AppKit.NSMakeRect(right - least, y, least, 26)), options)
        settings_art.fit(popup, least)       # (wide enough for its longest choice: it doesn't change with what is chosen)
        popup.selectItemAtIndex_([value for value, *_ in options].index(getattr(state, name)))
        popup.setAccessibilityLabel_(words)

        def chosen(control) -> None:
            setattr(state, name, options[control.indexOfSelectedItem()][0])
            owner.redraw_page()
        owner._on(popup, chosen)
        view.addSubview_(popup)
        return popup
    owner._apps_only = menu(list(ONLY[state.view]), "only", "Which apps", x + w, ONLY_W)
    owner._apps_kinds = menu(kinds(items, state.kind), "kind", "Category", owner._apps_only.frame().origin.x - 8, 150)


def start_again(owner) -> None:
    """All of the apps of this view, from the top."""
    view = shown(owner).view
    everything(owner)
    reset(owner, view=view)


def reset(owner, **change) -> None:
    """From a button on the page: another choice, which the bar shows too."""
    state = shown(owner)
    for name, value in change.items():
        setattr(state, name, value)
    owner.refresh()


def nothing(owner, page, items: list) -> None:
    """Nothing to show: say so, and the way on."""
    state = shown(owner)
    query, also = state.query.strip(), ""
    wider = found(items, Shown(query=state.query)) if query else []
    if not state.asked:
        said, button, act = "Nothing on your Mac yet.", "Get apps", lambda: reset(owner, view="get")
    elif wider:
        n = len(wider)
        said = f"Not here, but {n} other Mint app{'s fit' if n > 1 else ' fits'}."
        button, act = "Show it" if n == 1 else "Show them", lambda: reset(owner, view="get", kind="", only="")
    else:
        short = query if len(query) <= 24 else query[:23].rstrip() + "…"
        said = f"No Mint app for “{short}”." if query else "Everything is up to date." if state.only == "update" and not state.kind else "No app here."
        if not mint_apps.catalogue():        # (it may be in the list that isn't here yet)
            from mint.ui import settings_apps
            also = settings_apps.nothing_to_get()

        def act() -> None:
            start_again(owner)
        button = "Show all"
    page.gap(56)
    for words, size, alpha in ((said, 14, 0.7), (also, 12, 0.6)) if also else ((said, 14, 0.7),):
        label = owner._label(page.doc, words, 4, page.y, page.width - 8, h=20, size=size, alpha=alpha)
        label.setAlignment_(AppKit.NSTextAlignmentCenter)
        label.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        page.gap(22)
    page.gap(10)
    w = settings_art.button_width(button, 100)
    owner._button(page.doc, button, (page.width - w) / 2, page.y, w, act)
    page.gap(56)


def in_field(owner, first):
    """The search field (this one or the sidebar's) that `first`, the first responder, is typing in."""
    for box in (getattr(owner, "_search_field", None), getattr(owner, "_apps_field", None)):
        if box is not None and first is not None and first == box.currentEditor():
            return box
    return None


