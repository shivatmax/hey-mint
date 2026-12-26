# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint Windows and Mint Switches are installed by who wants them (core/parts.py): nothing of them shows before, who used one
keeps it after an update, and removing one puts the Mac back as it was."""
import json
import types

import AppKit
import pytest

from mint.app import lite_windows
from mint.core import own_settings, parts, prefs
from mint.tools import mint_apps, windows
from mint.ui import menubar, notch, settings, settings_apps
from test_mint_apps import Hot, _all, _words
from test_settings_redesign import _built, _fake_facts, _window, agy, fresh_prefs  # noqa: F401


@pytest.fixture(autouse=True)
def quiet(monkeypatch, fresh_prefs):  # noqa: F811
    monkeypatch.setattr(windows, "rectangle_settings", lambda: None)
    monkeypatch.setattr(windows, "rectangle_runs", lambda: False)
    drags = []
    monkeypatch.setattr(windows, "set_drag", lambda on: (drags.append(on), prefs.set("window_drag", on)))
    monkeypatch.setattr(parts, "refused", set())
    return drags


@pytest.mark.parametrize("saved,kept", [
    ({}, {}), ({"notch_mode": True}, {"switches": True}), ({"notch_mode": True, "notch_switches": False}, {}),
    ({"window_keys_on": True}, {"windows": True}), ({"window_drag": True, "notch_mode": True}, {"windows": True, "switches": True}),
    ({"window_gap": 8, "window_keys_on": False}, {"windows": True}), ({"window_rectangle_seen": True, "window_glow": True}, {}),
    ({"theme": "mint"}, {}), ({"mint_parts": {}, "window_keys_on": True}, {})])
def test_who_used_one_keeps_it_and_a_new_mint_has_none(fresh_prefs, saved, kept):  # noqa: F811
    if saved:
        fresh_prefs.PATH.write_text(json.dumps({"migrated_unload_never": True, "display_version": 2, **saved}))
    assert prefs.get("mint_parts") == kept
    prefs.set("theme", "pink")                                                   # and it stays so the next time Mint starts
    prefs._values.clear()
    prefs._mtime = None
    assert prefs.get("mint_parts") == kept and {k for k in parts.OPTIONAL if parts.has(k)} == set(kept)
    if saved:
        assert json.loads(fresh_prefs.PATH.read_text())["mint_parts"] == kept


def test_install_makes_it_ready_and_remove_puts_everything_back(quiet):
    assert parts.has("files") and not parts.has("windows")
    parts.add("windows")
    assert parts.has("windows") and prefs.get("window_keys_on") and prefs.get("notch_windows") and quiet == []
    windows.set_shortcut("left_half", "ctrl+cmd+a")
    windows.set_drag(True)
    parts.remove("windows")
    assert not parts.has("windows") and quiet == [True, False]       # macOS's dragging is back
    parts.add("windows")
    assert prefs.get("window_keys_on") and quiet == [True, False, True] and windows.shortcut("left_half") == "ctrl+cmd+a"
    prefs.set("notch_switches", False)
    parts.add("switches")
    assert prefs.get("notch_switches") and parts.has("windows") and parts.has("switches")


def test_what_was_left_off_stays_off_and_the_notch_forgets_a_tab_that_goes(quiet):
    parts.add("windows")
    prefs.set("window_keys_on", False)
    prefs.set("notch_open_to", "windows")
    parts.remove("windows")
    assert prefs.get("notch_open_to") == "auto"
    parts.add("windows")
    assert not prefs.get("window_keys_on") and quiet == []


def test_it_stays_when_macos_does_not_take_its_dragging_back(monkeypatch):
    prefs.set("mint_parts", {"windows": True})
    prefs.set("window_drag", True)
    monkeypatch.setattr(windows, "set_drag", lambda on: (_ for _ in ()).throw(RuntimeError("no")))
    assert not parts.remove("windows") and parts.has("windows") and prefs.get("window_drag")
    assert mint_apps.control("remove", "Mint Windows").startswith("FAILED")


def test_a_setting_of_one_that_is_not_there_is_not_switched_by_voice():
    keys, tab = own_settings.find("Keyboard shortcuts"), own_settings.find("Mac switches")
    for setting in (keys, tab):
        for said in (own_settings.change(setting, "on"), own_settings.describe(setting)):
            assert "isn't installed" in said and "Mint " in said
    assert not prefs.get("window_keys_on")
    prefs.set("mint_parts", {"windows": True, "switches": True})
    assert "is now on" in own_settings.change(keys, "on") and "already on" in own_settings.change(tab, "on")


def test_someone_with_rectangle_gets_its_choices_when_installing(monkeypatch, quiet):
    monkeypatch.setattr(windows, "rectangle_settings", lambda: {"window_keys_on": True, "window_gap": 8, "window_drag": True})
    parts.add("windows")
    assert prefs.get("window_gap") == 8 and quiet == [True] and parts.has("windows")


def test_lite_holds_no_key_and_watches_nothing_without_it(monkeypatch):
    prefs.set("window_keys_on", True)
    hot = Hot()
    service = lite_windows.Service(hot)
    watched = []
    monkeypatch.setattr(service, "watch_others", lambda: (watched.append(True), setattr(service, "_watch", object())))
    monkeypatch.setattr(service, "_unwatch", lambda: (watched.append(False), setattr(service, "_watch", None)))
    monkeypatch.setattr(service, "sync_drag", lambda: None)
    service.start()
    assert hot.keys == {} and True not in watched
    prefs.set("mint_parts", {"windows": True})
    service.prefs_changed("mint_parts")
    assert len(hot.keys) > 5 and watched[-1] is True
    prefs.set("mint_parts", {"windows": False})
    service.prefs_changed("mint_parts")
    assert hot.keys == {} and watched[-1] is False


def test_the_notch_and_the_menu_show_only_what_is_installed():
    cls = next(c for c in vars(notch).values() if isinstance(c, type) and hasattr(c, "_switches_mod"))
    bare = cls.__new__(cls)
    bare._mod = lambda name: name
    assert bare._switches_mod() is None and bare._windows_mod() is None
    prefs.set("mint_parts", {"windows": True, "switches": True})
    assert bare._switches_mod() == "notch_switches" and bare._windows_mod() == "notch_windows"

    def rows() -> list:
        bar = menubar.MenuBarItem({}, bar=AppKit.NSStatusBar.systemStatusBar())
        try:
            menu = AppKit.NSMenu.alloc().init()
            bar.fill(menu)
            return [str(menu.itemAtIndex_(n).title()) for n in range(menu.numberOfItems())]
        finally:
            getattr(bar, "remove", lambda: None)()
    assert "Windows" in rows()
    prefs.set("mint_parts", {})
    assert "Windows" not in rows()


def test_settings_offers_them_and_a_page_has_install_or_remove(monkeypatch, agy):  # noqa: F811
    _fake_facts(monkeypatch)
    monkeypatch.setattr(settings_apps, "threading", types.SimpleNamespace(
        Thread=lambda target, **k: types.SimpleNamespace(start=target)))         # (at once)
    monkeypatch.setattr(settings.AppHelper, "callAfter", lambda fn, *a: None)
    win = _window()

    def tiles() -> list:
        return [str(t.accessibilityLabel()) for t in _all(_built(win, "mint_apps").doc, settings_apps.MintAppTile)]
    assert [t.split(",")[0] for t in tiles()] == ["Mint Files", "Mint Dictation", "Mint Clipboard", "Mint Meetings",
                                                 "Mint Windows", "Mint Switches"]
    assert all(t.endswith("Install") for t in tiles()[4:]) and "Get more" in _words(_built(win, "mint_apps"))
    page = _built(win, "windows")
    assert "A Windows tab" in _words(page) and "Keyboard shortcuts" not in _words(page)
    press = next(b for b in _all(page.doc, AppKit.NSButton) if str(b.title()) == "Install")
    press.target().performSelector_withObject_(press.action(), press)
    assert parts.has("windows") and [t.split(",")[0] for t in tiles()][0] == "Mint Windows"
    page = _built(win, "switches")
    settings_apps.put_in(win, "switches")
    page = _built(win, "switches")
    monkeypatch.setattr(win, "select", lambda *a: None)
    press = next(b for b in _all(page.doc, AppKit.NSButton) if str(b.title()) == "Remove")
    press.target().performSelector_withObject_(press.action(), press)
    assert not parts.has("switches") and settings.page_for("mac switches") == "switches"


def test_remove_that_fails_says_so_on_the_page(monkeypatch, agy):  # noqa: F811
    _fake_facts(monkeypatch)
    prefs.set("mint_parts", {"windows": True})
    prefs.set("window_drag", True)
    works = windows.set_drag
    monkeypatch.setattr(windows, "set_drag", lambda on: (_ for _ in ()).throw(RuntimeError("no")))
    win = _window()
    assert "so it is still here" not in _words(_built(win, "windows"))
    parts.remove("windows")
    assert "so it is still here" in _words(_built(win, "windows"))
    prefs.set("window_drag", False)                  # turned off by hand since: nothing is in its way now
    assert "so it is still here" not in _words(_built(win, "windows"))
    prefs.set("window_drag", True)
    monkeypatch.setattr(windows, "set_drag", works)
    parts.remove("windows")
    parts.add("windows")
    assert "so it is still here" not in _words(_built(win, "windows"))


def test_by_voice(monkeypatch):
    say = mint_apps.control
    assert "Mint Windows: can be installed." in say("list")
    assert say("install", "Mint Windows").startswith("Mint Windows is installed") and parts.has("windows")
    assert "already" in say("on", "windows") and "Mint Windows: installed." in say("list")
    assert say("remove", "the windows app").startswith("Mint Windows is removed") and not parts.has("windows")
    assert say("remove", "windows") == "Mint Windows isn't installed."
    assert say("install", "Mint Switches").startswith("Mint Switches is installed")
    assert say("dance", "Mint Clipboard").startswith("FAILED") and say("dance", "switches").startswith("FAILED")


def test_two_added_at_the_same_moment_are_both_there(monkeypatch):
    """The welcome window's Add buttons work side by side."""
    import threading
    import time
    real = prefs.get

    def slow(key):
        value = real(key)
        if key == parts.PREF:
            time.sleep(0.05)
        return value
    monkeypatch.setattr(prefs, "get", slow)
    threads = [threading.Thread(target=parts._set, args=(key, True)) for key in parts.OPTIONAL]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert parts.has("windows") and parts.has("switches")
