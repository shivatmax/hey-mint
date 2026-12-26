# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ Mint apps: the search, All | On your Mac | Get more, and the kinds."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import AppKit
import pytest

from mint.core import own_apps, prefs
from mint.tools import mint_apps
from mint.ui import settings, settings_apps
from mint.ui import settings_apps_find as find
from test_settings_redesign import _fake_facts, agy, fresh_prefs  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
REPO = {path.parent.name: mint_apps.parse(json.loads(path.read_text(encoding="utf-8")) | {"mint": "1.0.0"})
        for path in (ROOT / "mint-apps").glob("*/app.json")}
OWN = {"Mint Windows", "Mint Switches", "Mint Files", "Mint Dictation", "Mint Clipboard", "Mint Meetings"}


def _all(view, kind) -> list:
    return ([view] if isinstance(view, kind) else []) + [v for sub in view.subviews() for v in _all(sub, kind)]


def _tiles(win) -> list:
    return [str(t.accessibilityLabel()).split(",")[0] for t in _all(win._scroll, settings_apps.MintAppTile)]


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
    monkeypatch.setattr(mint_apps, "installed", lambda: here)
    monkeypatch.setattr(mint_apps, "catalogue", lambda: REPO)
    monkeypatch.setattr(mint_apps, "get", lambda ident: here.get(ident))
    prefs.set("mint_parts", {"windows": True, "switches": False})
    window = settings.SettingsWindow({"audio_status": lambda: "ok"})
    window.show("mint_apps")
    yield window
    if window.window is not None:
        window.window.close()


def test_every_app_has_a_kind_and_every_kind_an_app_and_a_picture():
    kinds = {app.kind for app in own_apps.APPS.values()} | {app.kind for app in REPO.values()}
    assert kinds == set(mint_apps.KINDS) == set(find.KIND_ICONS)
    assert all(AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbol, None) for symbol, _ in find.KIND_ICONS.values())


def test_typing_shows_what_fits_and_leaves_the_field_alone(win):
    everything = _tiles(win)
    assert set(everything) == OWN | {app.name for app in REPO.values()}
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
        return find.Item(title, title, True, "", words, ())
    art, start, alarm = item("Mint Art", "paint"), item("Mint Go", "start"), item("Mint Bell", "alarm")
    assert find.found([start, art, alarm], find.Shown(query="art")) == [art]
    assert find.found([start, alarm], find.Shown(query="art")) == [start]
    assert find.found([start, alarm], find.Shown(query="  ")) == [start, alarm] and not find.Shown(query="  ").asked


def test_several_are_found_like_one(win):
    _type(win, "screenshot")
    one = _tiles(win)
    _type(win, "screenshots")
    assert _tiles(win) == one and len(one) > 1


def test_signs_alone_find_nothing_and_return_opens_nothing(win):
    for signs in ("!!!", "#", "''", "🎬"):
        _type(win, signs)
        assert not _tiles(win) and "No Mint app for" in _words(win) and not win._apps_first


def test_the_three_views_and_the_kinds(win):
    top = win._scroll.frame()
    _view(win, 1)
    assert set(_tiles(win)) == OWN - {"Mint Switches"} | {"Mint Peek", "Mint Video"}
    assert "Update apps automatically" in _words(win) and "Make your own" not in _words(win)
    _view(win, 2)
    assert set(_tiles(win)) == {"Mint Switches"} | {a.name for i, a in REPO.items() if i not in ("peek", "video")}
    assert "Make your own" in _words(win) and "Update apps automatically" not in _words(win)
    _view(win, 0)
    _kind(win, "Windows & desktop")
    assert set(_tiles(win)) == {"Mint Windows", "Mint Peek", "Mint Quit", "Mint Widgets"}
    _view(win, 1)
    assert set(_tiles(win)) == {"Mint Windows", "Mint Peek"}
    _type(win, "dock")
    assert _tiles(win) == ["Mint Peek"]
    assert win._scroll.frame() == top                                             # (the bar doesn't move)


def test_what_is_chosen_stays_when_an_app_was_looked_at_but_not_from_the_sidebar(win):
    _view(win, 2)
    _type(win, "mac")
    was = _tiles(win)
    win.select("app:face")
    win.select("mint_apps")                                                       # the way back
    assert _tiles(win) == was and str(win._apps_field.stringValue()) == "mac" and win._apps_views.selectedSegment() == 2
    win.select("general")
    card = next(v for v in win._sidebar_items.subviews() if isinstance(v, settings_apps.MintAppsCard))
    card.mouseDown_(None)
    assert set(_tiles(win)) == OWN | {app.name for app in REPO.values()} and str(win._apps_field.stringValue()) == ""
    _type(win, "zzz")
    win.select("general")
    win._open_result("mint_apps", "")                                             # "Mint apps", found in the sidebar's search
    assert len(_tiles(win)) == len(OWN) + len(REPO)
    _type(win, "zzz")
    win.show("mint_apps")                                                         # from the menu, or by voice
    assert len(_tiles(win)) == len(OWN) + len(REPO)


def test_a_part_of_the_page_that_is_asked_for_shows_whatever_was_typed(win):
    for anchor, words in (("make_own", "Make your own"), ("apps_auto", "Update apps automatically"), ("get_more", "Free, and checked")):
        _kind(win, "Mac controls")
        _type(win, "zzz")
        win._open_result("mint_apps", anchor)
        assert words in _words(win) and str(win._apps_field.stringValue()) == "", anchor
    assert win._apps_views.selectedSegment() == 2 and win._scroll.contentView().bounds().origin.y == 0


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
    assert len(_tiles(win)) == len(OWN) + len(REPO) and str(win._apps_field.stringValue()) == ""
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
    _press(win, "Get more")
    assert win._apps_views.selectedSegment() == 2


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
    assert len(_tiles(win)) == len(OWN) + len(REPO) and str(win._apps_field.stringValue()) == ""


def test_one_installed_before_apps_said_their_kind_has_the_one_of_the_list(monkeypatch):
    old = mint_apps.parse({**json.loads((ROOT / "mint-apps/peek/app.json").read_text()), "kind": "from a newer Mint"})
    assert old.kind == ""
    monkeypatch.setattr(mint_apps, "get", lambda ident: old if ident == "peek" else None)
    monkeypatch.setattr(mint_apps, "catalogue", lambda: REPO)
    assert find.kind_of("app:peek") == "windows" and find.kind_of("clipboard") == "files" and find.kind_of("app:gone") == ""


def test_the_list_gets_a_kind_without_a_new_version(monkeypatch, tmp_path):
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import mint_apps as tool
    finally:
        sys.path.pop(0)
    now = {"id": "peek", "version": "1.0.1", "kind": "windows", "words": "new"}
    monkeypatch.setattr(tool, "DIST", tmp_path / "dist")
    monkeypatch.setattr(tool, "every", lambda: ["peek"])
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
