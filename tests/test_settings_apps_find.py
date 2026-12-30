# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ Mint apps: the store (Get apps), On your Mac, the search, the categories and the filters."""
import json
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import AppKit
import pytest

from mint.core import own_apps, prefs
from mint.tools import mint_apps
from mint.ui import settings, settings_apps, settings_art
from mint.ui import settings_apps_find as find
from mint.ui import settings_apps_store as store
from test_settings_redesign import _fake_facts, agy, fresh_prefs  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
REPO = {path.parent.name: mint_apps.parse(json.loads(path.read_text(encoding="utf-8")) | {"mint": "1.0.0"})
        for path in (ROOT / "mint-apps").glob("*/app.json")}
OWN = {"Mint Windows", "Mint Switches", "Mint Files", "Mint Dictation", "Mint Clipboard", "Mint Meetings"}


def _all(view, kind) -> list:
    return ([view] if isinstance(view, kind) else []) + [v for sub in view.subviews() for v in _all(sub, kind)]


def _tiles(win) -> list:
    """The apps in the lists, each once (the featured ones are above them once more)."""
    return list(dict.fromkeys(str(t.accessibilityLabel()).split(",")[0] for t in _all(win._scroll, (store.MintAppCell, store.MintAppRow))))


def _words(win) -> str:
    return "\n".join(str(v.stringValue()) for v in _all(win._scroll, AppKit.NSTextField))


def _type(win, text: str) -> None:
    win._apps_field.setStringValue_(text)
    win._changed(win._apps_field)


def _view(win, n: int) -> None:
    win._apps_views.setSelectedSegment_(n)
    win._changed(win._apps_views)


def _kind(win, title: str) -> None:
    win._apps_kinds.selectItemWithTitle_(title)
    win._changed(win._apps_kinds)


def _only(win, title: str) -> None:
    win._apps_only.selectItemWithTitle_(title)
    win._changed(win._apps_only)


def _press(win, title: str) -> None:
    win._changed(next(b for b in _all(win._scroll, AppKit.NSButton) if str(b.title()) == title))


@pytest.fixture
def win(fresh_prefs, monkeypatch, agy):  # noqa: F811
    """Mint's own but Switches, Peek and Video are here; the others of the repository can be added."""
    _fake_facts(monkeypatch)
    monkeypatch.setattr(settings.SettingsWindow, "_front", lambda self: None)
    monkeypatch.setattr(settings.SettingsWindow, "_perm_watch", lambda self, gen: None)
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    here = {ident: REPO[ident] for ident in ("peek", "video")}
    monkeypatch.setattr(mint_apps, "featured", lambda: ("studio", "peek", "sound", "clean"))
    monkeypatch.setattr(mint_apps, "installed", lambda: here)
    monkeypatch.setattr(mint_apps, "catalogue", lambda: REPO)
    monkeypatch.setattr(mint_apps, "get", lambda ident: here.get(ident))
    prefs.set("mint_parts", {"windows": True, "switches": False})
    window = settings.SettingsWindow({"audio_status": lambda: "ok"})
    window.show("mint_apps")
    yield window
    if window.window is not None:
        window.window.close()


def test_every_app_has_a_kind_and_every_kind_a_picture():
    kinds = {app.kind for app in own_apps.APPS.values()} | {app.kind for app in REPO.values()}
    assert kinds <= set(mint_apps.KINDS) == set(find.KIND_ICONS) and "" not in kinds
    assert all(AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbol, None) for symbol, _ in find.KIND_ICONS.values())


def test_typing_shows_what_fits_and_leaves_the_field_alone(win):
    everything = _tiles(win)
    assert set(everything) <= OWN | {app.name for app in REPO.values()} and len(everything) > 12
    content, box = win.window.contentView(), win._apps_field
    win.window.makeFirstResponder_(box)
    _type(win, "zip")
    assert set(_tiles(win)) == {"Mint Compress", "Mint Files"}
    assert "Update apps automatically" not in _words(win) and "Make your own" not in _words(win)
    assert win.window.contentView() is content and box.window() is win.window        # (a rebuild would end what an input method composes)
    assert win.window.firstResponder() == box.currentEditor() is not None
    _type(win, "mint compress")
    assert _tiles(win)[0] == "Mint Compress"
    _type(win, "")
    assert _tiles(win) == everything and "Make your own" in _words(win)


@pytest.mark.parametrize("asked,first", [("wind", "Mint Windows"), ("CLIP", "Mint Clipboard"), ("face", "Mint Face ID"), ("alt tab", "Mint Peek"),
                                         ("copy", "Mint Clipboard"), ("dark mode", "Mint Switches"), ("transcription", "Mint Dictation"),
                                         ("quit apps", "Mint Quit"), ("volumes", "Mint Sound"), ("trackpad", "Mint Touch"), ("make a video smaller", "Mint Video"),
                                         ("'zip'", "Mint Files"), ("does zip", "Mint Files"), ("batteries", "Mint Widgets"), ("lock my mac", "Mint Switches")])
def test_an_app_is_found_by_what_it_does(win, asked, first):
    _type(win, asked)
    assert _tiles(win)[0] == first


def test_the_middle_of_a_word_counts_only_when_nothing_begins_with_it():
    def item(title, words):
        return find.Item(title, title, True, "", words)
    art, start, alarm = item("Mint Art", "paint"), item("Mint Go", "start"), item("Mint Bell", "alarm")
    assert find.found([start, art, alarm], find.Shown(query="art")) == [art]
    assert find.found([start, alarm], find.Shown(query="art")) == [start]
    assert find.found([start, alarm], find.Shown(query="  ")) == [alarm, start] and not find.Shown(query="  ").asked


def test_several_are_found_like_one(win):
    _type(win, "screenshot")
    one = _tiles(win)
    _type(win, "screenshots")
    assert _tiles(win) == one and len(one) > 1


def test_signs_alone_find_nothing_and_return_opens_nothing(win):
    for signs in ("!!!", "#", "''", "🎬"):
        _type(win, signs)
        assert not _tiles(win) and "No Mint app for" in _words(win) and not win._apps_first


def test_the_two_sides_the_categories_and_the_filters(win):
    top, here = win._scroll.frame(), OWN - {"Mint Switches"} | {"Mint Peek", "Mint Video"}
    assert "Make your own" in _words(win) and "Update apps automatically" not in _words(win)
    _only(win, "Not on your Mac")
    assert set(_tiles(win)) == {"Mint Switches"} | {a.name for i, a in REPO.items() if i not in ("peek", "video")}
    _kind(win, "Windows & desktop")
    assert set(_tiles(win)) == {"Mint Quit", "Mint Widgets"}
    _view(win, 1)                                                                 # (that filter is of the other side; the category stays)
    assert set(_tiles(win)) == {"Mint Windows", "Mint Peek"} and win._apps_only.titleOfSelectedItem() == "All apps"
    _type(win, "dock")
    assert _tiles(win) == ["Mint Peek"]
    _type(win, "")
    _kind(win, "All categories")
    assert set(_tiles(win)) == here and "Update apps automatically" in _words(win) and "Make your own" not in _words(win)
    prefs.set("file_actions_on", False)
    _only(win, "Switched off")
    assert "Mint Files" in _tiles(win) and "Mint Clipboard" not in _tiles(win)
    off = set(_tiles(win))
    _only(win, "Switched on")
    assert set(_tiles(win)) == here - off
    _only(win, "New version")
    assert not _tiles(win) and "Everything is up to date." in _words(win)
    assert win._scroll.frame() == top                                             # (the bar doesn't move)


def test_the_bar_fits_and_nothing_in_it_lies_on_something_else(win):
    """The user's picture of 31 Dec: the categories lay on the end of "On your Mac"."""
    everything = [find.Item(key, key, True, key, "") for key in mint_apps.KINDS]
    for state in find.ONLY:
        find.shown(win).view = state
        box = settings._SettingsFlipped.alloc().initWithFrame_(((0, 0), (900, 40)))
        find.bar(win, box, 28, 4, 550, everything)
        frames = [view.frame() for view in (win._apps_views, win._apps_kinds, win._apps_only)]
        assert frames[0].origin.x == 28 and abs(frames[-1].origin.x + frames[-1].size.width - 578) < 1
        for left, right in zip(frames, frames[1:]):
            assert left.origin.x + left.size.width + 6 <= right.origin.x
        assert win._apps_views.fittingSize().width <= frames[0].size.width
        for menu in (win._apps_kinds, win._apps_only):                            # and each choice is shown whole
            assert settings_art.fit_width(menu, 1.0) <= menu.frame().size.width


def _made(n: int, **more) -> find.Item:
    kinds = list(mint_apps.KINDS)
    return find.Item(f"app:a{n}", f"Mint Number {n}", more.pop("here", n % 2 == 0), more.pop("kind", kinds[n % len(kinds)]), "", "sparkles",
                     "Free up storage and memory, all of it", (0.2, 0.6, 0.8), more.pop("state", "Install"), **more)


def test_a_hundred_apps_are_a_short_page_and_every_one_is_two_clicks_away(win, monkeypatch):
    every = [_made(n, on=True, turn=lambda on: None, state="⌃⌥A") if n % 2 == 0 else _made(n, act=lambda: None) for n in range(100)]
    monkeypatch.setattr(settings_apps, "items", lambda owner: every)
    _view(win, 0)
    assert len(_tiles(win)) == store.SHELF * len(mint_apps.KINDS)
    seen = set()
    for key, title in mint_apps.KINDS.items():
        find.reset(win, view="get", kind=key)                                     # what its tile and its See all do
        assert win._apps_kinds.titleOfSelectedItem() == title and "10 apps" in _words(win)
        seen |= set(_tiles(win))
    assert seen == {item.title for item in every}
    find.start_again(win)
    _view(win, 1)
    assert len(_tiles(win)) == 50 and len(_all(win._scroll, settings.AppKit.NSSwitch) or _tiles(win)) >= 50


def test_a_category_and_see_all_are_buttons(win):
    tile = next(t for t in _all(win._scroll, store.MintKindTile) if str(t.accessibilityLabel()).startswith("Files & clipboard"))
    tile.on_click(tile)
    assert win._apps_kinds.titleOfSelectedItem() == "Files & clipboard" and {"Mint Compress", "Mint Files"} <= set(_tiles(win))
    _press(win, "Back to all apps")
    assert win._apps_kinds.titleOfSelectedItem() == "All categories" and "Categories" in _words(win)


def test_the_featured_ones_change_every_day_and_start_with_what_isnt_here():
    every = [_made(n, star=n) for n in range(5)] + [_made(9)]                     # 1 and 3 aren't here
    days = [[item.title[-1] for item in store.picks(every, date(2027, 1, day))] for day in (1, 2, 3)]
    assert all(set(day[:2]) == {"1", "3"} and day[2] in "024" and len(day) == 3 for day in days)
    assert days[0][:2] == days[1][:2][::-1] and len({day[2] for day in days}) == 3
    assert store.picks([_made(9)]) == [] and len(store.picks(every[:2])) == 2


def test_the_featured_ones_are_drawn_and_without_a_list_there_are_none(win, monkeypatch):
    def hero():
        return [str(t.accessibilityLabel()) for t in _all(win._scroll, store.MintAppHero)]
    assert len(hero()) == 1 and hero()[0].startswith("Featured: Mint ") and len(_all(win._scroll, settings_apps.MintAppTile)) == 2
    monkeypatch.setattr(mint_apps, "featured", tuple)
    win.refresh()
    assert not hero() and "Categories" in _words(win)


def test_new_ones_have_a_shelf_the_newest_first(win, monkeypatch):
    every = [_made(n, day=f"2026-12-{n + 10}") for n in range(6)] + [_made(8)]
    monkeypatch.setattr(settings_apps, "items", lambda owner: every)
    win.refresh()
    assert _tiles(win)[:4] == [f"Mint Number {n}" for n in (5, 4, 3, 2)]
    _only(win, "New")
    assert _tiles(win) == [f"Mint Number {n}" for n in (5, 4, 3, 2, 1, 0)]


def test_the_list_of_this_mac_switches_opens_pins_and_updates(win, monkeypatch):
    done = []
    every = [_made(0, on=True, turn=lambda on: done.append(("turn", on)), opens=lambda: done.append("open"), state="⌃⌥A"),
             _made(2, on=False, state="Shortcuts off"),
             _made(4, update=True, state="Update", act=lambda: done.append("four")), _made(6, update=True, state="Update", act=lambda: done.append("six"))]
    monkeypatch.setattr(settings_apps, "items", lambda owner: every)
    _view(win, 1)
    assert _tiles(win)[:2] == ["Mint Number 4", "Mint Number 6"]                  # what has a new version is on top
    _press(win, "Update all")
    assert done == ["four", "six"]
    row = next(r for r in _all(win._scroll, store.MintAppRow) if str(r.accessibilityLabel()).startswith("Mint Number 0,"))
    assert row.changes and all(bool(view.isHidden()) == shows for view, shows in row.changes)
    row.over(True)
    assert all(bool(view.isHidden()) != shows for view, shows in row.changes)
    button = next(b for b in _all(row, AppKit.NSButton) if str(b.accessibilityLabel()) == "Open Mint Number 0")
    win._changed(button)
    assert done[-1] == "open"
    pin = next(b for b in _all(row, AppKit.NSButton) if str(b.accessibilityLabel()) == "Pin Mint Number 0")
    win._changed(pin)
    assert "app:a0" in prefs.get("mint_apps_pinned")
    said = {str(v.stringValue()): v for v in _all(win._scroll, AppKit.NSTextField)}
    ends = []
    for words in ("⌃⌥A", "Shortcuts off"):                                       # with a switch or without: one column
        frame = said[words].convertRect_toView_(said[words].bounds(), win._scroll.documentView())
        ends.append(frame.origin.x + frame.size.width)
    assert ends[0] == ends[1]


def test_a_switch_in_the_list_is_the_one_of_the_apps_page(win):
    assert prefs.get("clipboard_on") if "clipboard_on" in prefs.DEFAULTS else True
    from mint.core import parts
    for key, pref in parts.SWITCHED.items():
        turn = store.turner(win, key)
        turn(False)
        assert prefs.get(pref) is False and not parts.on(key)
        turn(True)
        assert prefs.get(pref) is True
    assert store.turner(win, "windows") is None and store.turner(win, "switches") is None


def test_what_is_chosen_stays_when_an_app_was_looked_at_but_not_from_the_sidebar(win):
    _view(win, 1)
    _type(win, "mac")
    was = _tiles(win)
    win.select("app:face")
    win.select("mint_apps")                                                       # the way back
    assert _tiles(win) == was and str(win._apps_field.stringValue()) == "mac" and win._apps_views.selectedSegment() == 1

    def all_again() -> bool:
        return win._apps_views.selectedSegment() == 0 and "Categories" in _words(win) and str(win._apps_field.stringValue()) == ""
    win.select("general")
    card = next(v for v in win._sidebar_items.subviews() if isinstance(v, settings_apps.MintAppsCard))
    card.mouseDown_(None)
    assert all_again()
    _type(win, "zzz")
    win.select("general")
    win._open_result("mint_apps", "")                                             # "Mint apps", found in the sidebar's search
    assert all_again()
    _type(win, "zzz")
    win.show("mint_apps")                                                         # from the menu, or by voice
    assert all_again()


def test_a_part_of_the_page_that_is_asked_for_shows_whatever_was_typed(win):
    for anchor, words in (("make_own", "Make your own"), ("apps_auto", "Update apps automatically"), ("get_more", "Categories")):
        _kind(win, "Mac controls")
        _type(win, "zzz")
        win._open_result("mint_apps", anchor)
        assert words in _words(win) and str(win._apps_field.stringValue()) == "", anchor
    assert win._apps_views.selectedSegment() == 0 and win._scroll.contentView().bounds().origin.y == 0


def test_nothing_found_says_so_and_has_a_way_on(win, monkeypatch):
    _view(win, 1)
    _type(win, "compress")
    assert not _tiles(win) and "other Mint app" in _words(win)
    _press(win, "Show it")
    assert _tiles(win) == ["Mint Compress"] and win._apps_views.selectedSegment() == 0
    _type(win, "a very long word that nobody would look for " * 3)
    assert not _tiles(win) and "No Mint app for “a very long" in _words(win)
    said = next(v for v in _all(win._scroll, AppKit.NSTextField) if "No Mint app" in str(v.stringValue()))
    assert said.cell().cellSize().width <= said.frame().size.width
    _press(win, "Show all")
    assert set(_tiles(win)) == OWN - {"Mint Switches"} | {"Mint Peek", "Mint Video"} or "Categories" in _words(win)
    assert str(win._apps_field.stringValue()) == ""
    monkeypatch.setattr(mint_apps, "catalogue", dict)                             # no list yet: it may be in there
    monkeypatch.setattr(mint_apps, "no_answer", lambda: True)
    _type(win, "WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW")
    assert settings_apps.NO_LIST in _words(win).splitlines()
    for label in _all(win._scroll, AppKit.NSTextField):
        assert label.cell().cellSize().width <= label.frame().size.width, label.stringValue()


def test_a_mac_without_apps_says_where_to_get_some(win, monkeypatch):
    monkeypatch.setattr(settings_apps, "items", lambda owner: [])
    _view(win, 1)
    assert "Nothing on your Mac yet." in _words(win)
    _press(win, "Get apps")
    assert win._apps_views.selectedSegment() == 0


def test_return_opens_the_first_one(win, monkeypatch):
    now = [1.0]
    event = SimpleNamespace(type=lambda: AppKit.NSEventTypeKeyDown, keyCode=lambda: 36, timestamp=lambda: now[0])
    monkeypatch.setattr(find.AppKit, "NSApp", SimpleNamespace(currentEvent=lambda: event))
    opened = []
    monkeypatch.setattr(win, "select", lambda key, anchor="": opened.append(key))
    win._changed(win._apps_field)                                                 # nothing typed
    _type(win, "zzz")
    now[0] = 2.0
    win._changed(win._apps_field)
    assert not opened
    _type(win, "face")                                                            # a Return that ends an input method's word
    win._changed(win._apps_field)                                                 # (told twice)
    assert not opened
    now[0] = 3.0
    win._changed(win._apps_field)
    assert opened == ["app:face"]


def test_the_page_drawn_anew_keeps_the_cursor_where_it_was(win):
    """An app was installed, or its list came, in the middle of a word."""
    win.window.makeFirstResponder_(win._apps_field)
    _type(win, "clipboard")
    win._apps_field.currentEditor().setSelectedRange_((2, 3))
    win.refresh(keep_scroll=True)
    editor = win._apps_field.currentEditor()
    assert win.window.firstResponder() == editor is not None and tuple(editor.selectedRange()) == (2, 3)
    assert _tiles(win)[0] == "Mint Clipboard"
    win.select("general")                                                         # another page: the field isn't there
    assert win._apps_field.window() is None


def test_many_searches_leave_nothing_behind(win):
    _type(win, "a")
    before = len(win._handlers)
    for n in range(30):
        _type(win, "mint " + "abcdefghij"[n % 10])
        _type(win, "a")
    assert len(win._handlers) == before


def test_a_window_opened_again_starts_with_all_of_them(win):
    _type(win, "zip")
    win.window.close()
    assert win.window is None
    win.show("mint_apps")
    assert "Categories" in _words(win) and str(win._apps_field.stringValue()) == ""


def test_one_installed_before_apps_said_their_kind_has_the_one_of_the_list(monkeypatch):
    old = mint_apps.parse({**json.loads((ROOT / "mint-apps/peek/app.json").read_text()), "kind": "from a newer Mint"})
    assert old.kind == ""
    monkeypatch.setattr(mint_apps, "get", lambda ident: old if ident == "peek" else None)
    monkeypatch.setattr(mint_apps, "catalogue", lambda: REPO)
    assert find.kind_of("app:peek") == "windows" and find.kind_of("clipboard") == "files" and find.kind_of("app:gone") == ""


def test_the_list_moves_the_version_that_is_here_to_another_category(monkeypatch):
    raw = json.loads((ROOT / "mint-apps/sound/app.json").read_text()) | {"mint": "1.0.0"}
    here = mint_apps.parse({**raw, "kind": "mac"})
    monkeypatch.setattr(mint_apps, "get", lambda ident: here)
    for change, kind in (({}, "sound"), ({"version": "9.0.0"}, "mac"), ({"kind": "a new one"}, "mac")):
        monkeypatch.setattr(mint_apps, "catalogue", lambda change=change: {"sound": mint_apps.parse({**raw, **change})})
        assert find.kind_of("app:sound") == kind, change
    monkeypatch.setattr(mint_apps, "catalogue", lambda: {"sound": mint_apps.parse(raw)})
    monkeypatch.setattr(mint_apps, "_maker_tries", lambda app: True)               # its maker's own build says it itself
    assert find.kind_of("app:sound") == "mac"


def test_the_list_gets_a_kind_without_a_new_version(monkeypatch, tmp_path):
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import mint_apps as tool
    finally:
        sys.path.pop(0)
    now = {"id": "peek", "version": "1.0.1", "kind": "windows", "words": "new"}
    monkeypatch.setattr(tool, "DIST", tmp_path / "dist")
    monkeypatch.setattr(tool, "every", lambda: ["peek"])
    (tmp_path / "store.json").write_text('{"featured": ["peek"], "added": {}}')
    monkeypatch.setattr(tool, "STORE", tmp_path / "store.json")
    monkeypatch.setattr(tool, "manifest", lambda ident: now)
    monkeypatch.setattr(tool.mint_apps, "_parse_index", lambda raw: json.loads(raw)["apps"])
    for version, kind in (("1.0.1", "windows"), ("1.0.2", None)):                 # (a newer one is out: an old run leaves it as it is)
        out = {"id": "peek", "version": version, "file": "peek.zip", "sha256": "a" * 64, "size": 5, "words": "old"}
        made = json.loads(tool.publish({"apps": [out]}).read_text())["apps"]
        assert made == [out | ({"kind": kind} if kind else {})]
    assert any("kind" in line for line in _problems(tool, monkeypatch, tmp_path))


def _problems(tool, monkeypatch, tmp_path) -> list:
    monkeypatch.undo()
    data = json.loads((ROOT / "mint-apps/peek/app.json").read_text())
    monkeypatch.setattr(tool, "manifest", lambda ident: data)
    data["kind"] = ["windows"]
    assert any("kind" in line for line in tool.problems("peek"))
    data.pop("kind")
    return tool.problems("peek")


@pytest.fixture
def tool(monkeypatch, tmp_path):
    """scripts/mint_apps.py with one app, a store.json and a place for what it makes, all of the test's own."""
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    sys.modules.pop("mint_apps", None)
    import mint_apps as made
    monkeypatch.setattr(made, "DIST", tmp_path / "dist")
    monkeypatch.setattr(made, "STORE", tmp_path / "store.json")
    monkeypatch.setattr(made, "every", lambda: ["peek"])
    monkeypatch.setattr(made, "manifest", lambda ident: {"id": "peek", "version": "1.0.1", "kind": "windows"})
    monkeypatch.setattr(made.mint_apps, "_parse_index", lambda raw: json.loads(raw)["apps"])

    def built(ident):
        (tmp_path / "Peek.app").mkdir(exist_ok=True)
        return tmp_path / "Peek.app"
    monkeypatch.setattr(made, "build", built)
    yield made
    sys.modules.pop("mint_apps", None)


def _shelf(tool, featured=("peek",), added=None) -> None:
    tool.STORE.write_text(json.dumps({"featured": featured, "added": added or {}}))


def test_the_list_says_what_is_featured_and_since_when_there_is_an_app(tool):
    today, out = date.today().isoformat(), {"id": "peek", "version": "1.0.1", "file": "peek.zip", "sha256": "a" * 64, "size": 5}
    old = {**out, "version": "1.0.0"}

    def day(before: list, added=None):
        _shelf(tool, ["peek", "windows"], added)
        made = json.loads(tool.publish({"apps": before}).read_text())
        assert made["featured"] == ["peek", "windows"]
        return made["apps"][0].get("added")
    assert day([]) == today                                                       # new: from today
    assert day([out]) is None and day([old]) is None                              # out for longer than the list can say: not new
    assert day([out], {"peek": "2026-12-24"}) == day([old], {"peek": "2026-12-24"}) == "2026-12-24"
    assert day([{**out, "added": "2026-12-20"}]) == day([{**old, "added": "2026-12-20"}], {"peek": "2026-12-24"}) == "2026-12-20"    # it stays


@pytest.mark.parametrize("wrong", [{"featured": ["gone"], "added": {}}, {"featured": ["peek", "peek"], "added": {}}, {"featured": "peek", "added": {}},
                                   {"added": {}}, {"featured": []}, {"featured": [], "added": {"peek": "yesterday"}}, {"featured": [], "added": {"peek": "2026-13-45"}},
                                   {"featured": [], "added": {"peek": 5}}, {"featured": [], "added": ["peek"]}, {"featured": [], "added": {"gone": "2026-12-24"}}])
def test_a_wrong_store_json_is_refused_before_anything_is_published(tool, wrong):
    tool.STORE.write_text(json.dumps(wrong))
    with pytest.raises(ValueError):
        tool.shelf()


def test_the_repositorys_store_json_is_right_and_an_app_cant_call_itself_new():
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import mint_apps as made
    finally:
        sys.path.pop(0)
    chosen = made.shelf()["featured"]
    assert len(chosen) >= 3 and all(settings.ADDED + ident in settings_apps.ADDED_SCENES or ident in own_apps.APPS for ident in chosen)
    assert "added" in made.FOR_LIST


def test_what_mint_reads_of_the_list(monkeypatch, tmp_path):
    raw = lambda featured: json.dumps({"apps": [], "featured": featured}).encode()  # noqa: E731
    assert mint_apps._parse_featured(raw(["peek", "clean", "peek", 5, "../x", None])) == ("peek", "clean")
    assert mint_apps._parse_featured(raw("peek")) == mint_apps._parse_featured(b'{"apps": []}') == ()
    assert len(mint_apps._parse_featured(raw([f"app{n}" for n in range(50)]))) == mint_apps.FEATURED_MOST
    said = json.loads((ROOT / "mint-apps/peek/app.json").read_text()) | {"file": "peek.zip", "size": 5, "sha256": "a" * 64}

    def new(day, today=date(2027, 1, 10)) -> bool:
        listed = mint_apps._parse_index(json.dumps({"apps": [{**said, "mint": "1.0.0", "added": day}]}).encode())
        return mint_apps.is_new(listed["peek"], today)                            # (whatever it says, the app is there)
    assert new("2027-01-01") and new("2026-12-01") and not new("2026-11-20")
    assert not any(new(day) for day in ("", None, 5, "soon", "2026-13-45", ["2027-01-01"]))


def test_an_app_that_is_on_but_has_no_shortcut_isnt_switched_off(win, monkeypatch):
    from mint.tools import meeting_needs
    prefs.set("shortcuts", {**prefs.get("shortcuts"), "clipboard": ""})
    monkeypatch.setattr(meeting_needs, "missing", lambda **_more: "key")
    asked = []
    monkeypatch.setattr(win, "_say_meeting_needs", lambda: asked.append(1))
    monkeypatch.setattr(settings.AppHelper, "callLater", lambda *_args: None)
    _view(win, 1)
    said = {item.key: (item.on, item.state) for item in settings_apps.items(win)}
    assert said["clipboard"] == (True, "No shortcut") and said["meetings"] == (True, "Needs setup")
    _only(win, "Switched off")
    assert not {"Mint Clipboard", "Mint Meetings"} & set(_tiles(win))
    store.turner(win, "meetings")(False)
    assert prefs.get("meetings_on") is False and not asked
    _only(win, "All apps")
    _only(win, "Switched off")
    assert "Mint Meetings" in _tiles(win)
    store.turner(win, "meetings")(True)
    assert asked == [1]                                                           # as on its page


def test_one_that_is_being_updated_says_so_everywhere_and_isnt_opened(win, monkeypatch):
    every = [_made(0, star=0, busy=True, state="Updating…", on=True, opens=lambda: pytest.fail("opened"), here=True)] + [_made(n, star=n) for n in (2, 4)]
    monkeypatch.setattr(settings_apps, "items", lambda owner: every)
    monkeypatch.setattr(store, "picks", lambda items: items)
    for view in (0, 1):
        _view(win, view)
        assert "Updating…" in _words(win)
        assert not [b for b in _all(win._scroll, AppKit.NSButton) if str(b.accessibilityLabel()) == "Open Mint Number 0"]


def test_items_know_what_is_being_installed_and_what_cant_be(win, monkeypatch):
    monkeypatch.setitem(mint_apps.working, "peek", "Updating…")
    monkeypatch.setattr(mint_apps, "why_not", lambda app: "Needs macOS 99.0" if app.id == "compress" else "")
    items = {item.key: item for item in settings_apps.items(win)}
    assert items["app:peek"].busy and items["app:peek"].state == "Updating…" and not items["app:video"].busy
    assert items["app:compress"].why == "Needs macOS 99.0" and items["app:compress"].act is None


def test_every_name_is_whole_and_a_reason_is_read_whole(win, monkeypatch):
    monkeypatch.setattr(mint_apps, "why_not", lambda app: "Update Mint first")
    monkeypatch.setattr(mint_apps, "featured", lambda: tuple(REPO))
    _only(win, "Not on your Mac")
    seen = 0
    for cell in _all(win._scroll, store.MintAppCell):
        for label in _all(cell, AppKit.NSTextField):
            size, room = label.cell().cellSizeForBounds_(((0, 0), (label.frame().size.width, 999))), label.frame().size
            assert size.height <= room.height + 1, label.stringValue()
            seen += "Update Mint first" in str(label.stringValue())
    assert seen >= 10
    _only(win, "All apps")
    assert {str(t.accessibilityLabel()).split(",")[0] for t in _all(win._scroll, settings_apps.MintAppTile)} <= {"Mint Peek", "Mint Video"}   # nothing featured that can't be had


def test_voiceover_can_open_and_pin_from_the_list(win, monkeypatch):
    done = []
    monkeypatch.setattr(settings_apps, "items", lambda owner: [_made(0, on=True, turn=lambda on: None, opens=lambda: done.append("open"), state="On")])
    _view(win, 1)
    row = _all(win._scroll, store.MintAppRow)[0]
    actions = {str(action.name()): action for action in row.accessibilityCustomActions()}
    assert set(actions) == {"Pin Mint Number 0", "Open Mint Number 0"}
    assert actions["Open Mint Number 0"].handler()() and done == ["open"]
