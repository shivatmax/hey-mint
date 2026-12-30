# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ Mint apps (Dec 2026): the small apps inside Mint as tiles, each with a page of its own, out of the sidebar."""
import time

import pytest

from mint.core import prefs
from mint.tools import windows
from mint.ui import settings, settings_apps
from mint.ui import settings_apps_find as find
from mint.ui import settings_apps_store as store
from test_settings_redesign import _built, _fake_facts, _window, agy, fresh_prefs  # noqa: F401


def _all(view, kind) -> list:
    return ([view] if isinstance(view, kind) else []) + [v for sub in view.subviews() for v in _all(sub, kind)]


def _tiles_of(page) -> dict:
    return {str(t.accessibilityLabel()).split(",")[0]: t for t in _all(page.doc, store.MintAppCell)}


def test_the_lists_agree():
    keys = [key for key, _ in settings_apps.APPS]
    pages = dict((k, t) for k, t, _ in settings.PAGES)
    assert set(keys) == settings.MINT_APPS == set(settings_apps.SCENES) and set(keys) <= set(pages)
    assert all(pages[key].startswith("Mint ") and key in settings.PAGE_TINTS for key in keys)
    assert len({settings.PAGE_TINTS[key] for key in keys}) == len(keys)          # each has a colour of its own


def test_an_app_in_the_store_opens_its_page_and_all_of_it_shows(fresh_prefs, monkeypatch, agy):  # noqa: F811
    prefs.set("mint_parts", {"windows": True, "switches": True})
    win = _window()
    page = _built(win, "mint_apps")
    tiles = _tiles_of(page)
    assert list(tiles) == [f"Mint {n}" for n in ("Windows", "Clipboard", "Files", "Dictation", "Meetings", "Switches")]     # by category
    opened = []
    monkeypatch.setattr(win, "select", lambda key, anchor="": opened.append(key))
    for tile in tiles.values():
        frame = tile.frame()
        assert frame.origin.x >= 0 and frame.origin.x + frame.size.width <= page.width + 0.5
        about = next(v for v in tile.subviews() if hasattr(v, "stringValue") and str(v.toolTip() or ""))
        room = about.frame().size
        assert about.cell().cellSizeForBounds_(((0, 0), (room.width, 999))).height <= room.height, about.stringValue()
        tile.on_click(tile)
    assert opened == ["windows", "clipboard", "files", "speech", "meetings", "switches"]


def _front(win):
    return next(v for v in win._sidebar_items.subviews() if isinstance(v, settings_apps.MintAppsCard))


def test_mint_apps_is_a_card_of_its_own_above_the_pages(fresh_prefs, monkeypatch, agy, tmp_path):  # noqa: F811
    """What is here as small icons, how many more there are, always in the same place; a search has the sidebar to itself."""
    from types import SimpleNamespace

    from mint.tools import mint_apps
    _fake_facts(monkeypatch)
    monkeypatch.setattr(settings.SettingsWindow, "_front", lambda self: None)
    monkeypatch.setattr(settings.SettingsWindow, "_perm_watch", lambda self, gen: None)
    monkeypatch.setattr(mint_apps, "installed", dict)
    monkeypatch.setattr(mint_apps, "more", list)
    monkeypatch.setattr(mint_apps, "look", lambda: False)
    win = settings.SettingsWindow({"audio_status": lambda: "ok"})
    win.show("general")
    try:
        card = _front(win)
        assert card.accessibilityLabel() == "Mint apps, 4 on your Mac, 2 to add" and not card._chosen()
        others = [v.frame() for v in win._sidebar_items.subviews() if v is not card]
        assert all(f.origin.y >= card.frame().origin.y + card.frame().size.height for f in others)
        bottom = max(f.origin.y + f.size.height for f in others)
        assert bottom <= win._sidebar_items.frame().size.height                   # all of the sidebar still shows
        card.mouseDown_(None)
        assert win.page_key == "mint_apps" and _front(win)._chosen()
        prefs.set("mint_parts", {"windows": True, "switches": True})
        added = [SimpleNamespace(id=f"a{n}", name=f"Mint A{n}", symbol="sparkles", tint=(0.4, 0.5, 0.9), words="") for n in range(3)]
        monkeypatch.setattr(mint_apps, "installed", lambda: {a.id: a for a in added})
        win._fill_sidebar()
        card = _front(win)
        words = [str(f.stringValue()) for f in card.subviews() if hasattr(f, "stringValue")]
        assert "9 on your Mac" in words and "+4" in words                         # five icons and how many more
        too_new = SimpleNamespace(id="new", name="Mint New", words="")
        monkeypatch.setattr(mint_apps, "more", lambda: [too_new])                  # one that can't be added here doesn't count
        monkeypatch.setattr(mint_apps, "why_not", lambda app: "Update Mint first" if app is too_new else "")
        many = [SimpleNamespace(**{**vars(added[0]), "id": f"b{n}"}) for n in range(120)]
        monkeypatch.setattr(mint_apps, "installed", lambda: {a.id: a for a in many})
        win._fill_sidebar()
        card = _front(win)
        rest = next(f for f in card.subviews() if hasattr(f, "stringValue") and str(f.stringValue()).startswith("+"))
        assert str(rest.stringValue()) == "+121" and rest.cell().cellSize().width <= rest.frame().size.width
        assert "126 on your Mac" in [str(f.stringValue()) for f in card.subviews() if hasattr(f, "stringValue")]
        assert max(v.frame().origin.x + v.frame().size.width for v in card.subviews()) <= card.frame().size.width
        win._query = "clipboard"
        win._fill_sidebar()
        assert not [v for v in win._sidebar_items.subviews() if isinstance(v, settings_apps.MintAppsCard)]
    finally:
        win.window.close()


def test_the_card_counts_what_is_added_while_another_page_shows(fresh_prefs, monkeypatch, agy):  # noqa: F811
    """By voice, or an install that ends after the page was left."""
    from mint.core import parts
    from mint.tools import mint_apps
    _fake_facts(monkeypatch)
    monkeypatch.setattr(settings.SettingsWindow, "_front", lambda self: None)
    monkeypatch.setattr(settings.SettingsWindow, "_perm_watch", lambda self, gen: None)
    later = []                                      # what is handed to the main thread
    monkeypatch.setattr(settings.AppHelper, "callAfter", lambda work, *args: later.append((work, args)))
    monkeypatch.setattr(mint_apps, "installed", dict)
    monkeypatch.setattr(mint_apps, "more", list)
    win = settings.SettingsWindow({"audio_status": lambda: "ok"})
    win.show("general")
    try:
        assert "4 on your Mac, 2 to add" in _front(win).accessibilityLabel()
        parts.add("switches")
        settings._pref_changed(parts.PREF, prefs.get(parts.PREF))
        while later:
            work, args = later.pop(0)
            work(*args)
        assert "5 on your Mac, 1 to add" in _front(win).accessibilityLabel() and win.page_key == "general"
        monkeypatch.setattr(mint_apps, "more", lambda: [object()])
        monkeypatch.setattr(mint_apps, "why_not", lambda app: "")
        settings_apps._again(win, "mint_apps")
        assert "2 to add" in _front(win).accessibilityLabel()
    finally:
        win.window.close()


def test_what_there_is_to_get_always_has_its_place(fresh_prefs, monkeypatch, agy):  # noqa: F811
    import AppKit

    from mint.tools import mint_apps
    monkeypatch.setattr(mint_apps, "installed", dict)
    monkeypatch.setattr(mint_apps, "more", list)
    win = _window()
    opened = []
    monkeypatch.setattr(settings, "_open", opened.append)
    page = _built(win, "mint_apps")
    assert 0 <= win._anchors["get_more"] < win._anchors["make_own"] < page.y
    button = next(b for b in _all(page.doc, AppKit.NSButton) if b.title() == "Open the guide")
    button.target().performSelector_withObject_(button.action(), button)
    assert opened == [settings_apps.GUIDE]
    prefs.set("mint_parts", {"windows": True, "switches": True})                  # nothing to get: it stays, and says why
    page = _built(win, "mint_apps")
    assert 0 <= win._anchors["get_more"] < win._anchors["make_own"]
    assert settings_apps.nothing_to_get() in [str(v.stringValue()) for v in _all(page.doc, AppKit.NSTextField)]


def test_it_says_why_only_mints_own_are_there(fresh_prefs, monkeypatch, agy):  # noqa: F811
    import AppKit

    from mint.tools import mint_apps
    monkeypatch.setattr(mint_apps, "installed", dict)
    monkeypatch.setattr(mint_apps, "more", list)
    monkeypatch.setattr(mint_apps, "catalogue", dict)
    monkeypatch.setattr(mint_apps, "_looked", [-1e9])
    monkeypatch.setattr(mint_apps, "_failed", [-1e9])
    prefs.set("mint_parts", {"windows": True, "switches": True})
    win = _window()

    def said() -> list:
        return [str(v.stringValue()) for v in _all(_built(win, "mint_apps").doc, AppKit.NSTextField)]
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    assert settings_apps.LOOKING in said()
    monkeypatch.setattr(mint_apps, "_failed", [1000.0])
    assert settings_apps.NO_LIST in said()
    from test_settings_apps_find import REPO
    monkeypatch.setattr(mint_apps, "catalogue", lambda: REPO)
    assert not {settings_apps.LOOKING, settings_apps.NO_LIST} & set(said())        # an old list will do


def test_a_look_that_fails_is_said_once(fresh_prefs, monkeypatch, agy):  # noqa: F811
    """The page drawn anew looks again: that must not go round and round."""
    from mint.tools import mint_apps
    win, asked, fresh, again = _window(), [], [False], []
    win.page_key = "mint_apps"
    monkeypatch.setattr(mint_apps, "catalogue", dict)
    monkeypatch.setattr(mint_apps, "_failed", [-1e9])
    monkeypatch.setattr(mint_apps, "_looked", [-1e9])
    monkeypatch.setattr(mint_apps, "look", lambda: asked.append(1) or mint_apps._failed.__setitem__(0, 5.0) or fresh[0])

    def anew(owner, *keys):
        again.append(keys)
        owner._apps_said = settings_apps.nothing_to_get()
    monkeypatch.setattr(settings_apps, "_again", anew)
    monkeypatch.setattr(settings_apps._sw.AppHelper, "callAfter", lambda act, *args: act(*args))
    monkeypatch.setattr(settings_apps.threading, "Thread", lambda target, **_kw: type("Now", (), {"start": staticmethod(target)}))
    settings_apps._look(win)
    assert len(again) == 1
    settings_apps._look(win)
    assert len(asked) == 2 and len(again) == 1
    win._apps_said = settings_apps.LOOKING                                       # drawn anew while the look was out
    settings_apps._look(win)
    assert len(again) == 2
    fresh[0] = True
    settings_apps._look(win)
    assert len(again) == 3
    # Asked from an app's page, answered when Mint apps shows.
    fresh[0], win.page_key, win._apps_said = False, "app:peek", settings_apps.LOOKING
    monkeypatch.setattr(mint_apps, "look", lambda: setattr(win, "page_key", "mint_apps") or False)
    settings_apps._look(win)
    assert len(again) == 4 and "mint_apps" in again[-1]


def test_a_page_drawn_anew_stays_where_it_was_scrolled_to(fresh_prefs, monkeypatch, agy):  # noqa: F811
    """Make your own is so close to the end of the page that it can't come to the top: that isn't a page that still loads."""
    from mint.tools import mint_apps
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    monkeypatch.setattr(mint_apps, "installed", dict)
    monkeypatch.setattr(mint_apps, "more", list)
    prefs.set("mint_parts", {"windows": True, "switches": True})
    _fake_facts(monkeypatch)
    monkeypatch.setattr(settings.SettingsWindow, "_front", lambda self: None)
    monkeypatch.setattr(settings.SettingsWindow, "_perm_watch", lambda self, gen: None)
    win = settings.SettingsWindow({"audio_status": lambda: "ok"})
    win.show("mint_apps")
    at = lambda: win._scroll.contentView().bounds().origin.y  # noqa: E731
    try:
        win.select("mint_apps", anchor="make_own")
        end = at()
        assert end > 50
        win.refresh(keep_scroll=True)
        assert at() == end                                                        # not touched: it stays there
        win._scroll.contentView().scrollToPoint_((0, 10))
        win.refresh(keep_scroll=True)
        assert at() == 10
        # A page that is still short goes back to its place once it is long again, as before.
        win._pending_scroll = (end, at())
        win.refresh(keep_scroll=True)
        assert at() == end
    finally:
        win.window.close()


def test_the_sidebar_counts_what_the_page_offers(fresh_prefs, monkeypatch, agy):  # noqa: F811
    from mint.tools import mint_apps
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    monkeypatch.setattr(mint_apps, "installed", dict)
    monkeypatch.setattr(mint_apps, "more", list)
    prefs.set("mint_parts", {"windows": True, "switches": False})
    for talks, n in ((True, 1), (False, 0)):                                       # Mint Switches lives in the notch
        monkeypatch.setattr(prefs, "assistant", lambda talks=talks: talks)
        page = _built(_window(), "mint_apps")
        offered = [t for t in _all(page.doc, store.MintAppCell) if str(t.accessibilityLabel()).endswith(", Install")]
        assert settings_apps.to_get() == len(offered) == n


def test_the_sidebar_is_shorter_and_an_app_has_a_way_back(fresh_prefs, monkeypatch, agy):  # noqa: F811
    _fake_facts(monkeypatch)
    monkeypatch.setattr(settings.SettingsWindow, "_front", lambda self: None)
    monkeypatch.setattr(settings.SettingsWindow, "_perm_watch", lambda self, gen: None)
    win = settings.SettingsWindow({"audio_status": lambda: "ok"})
    win.show("clipboard")
    try:
        side = [v for v in win._sidebar_items.subviews() if isinstance(v, settings._SettingsSideItem)]
        assert [v.key for v in side if v.key in settings.MINT_APPS] == [] and len(side) == 1 + len(settings.SIDE_ROWS)
        assert [v.key for v in side if v._chosen()] == ["mint_apps"]              # its page is part of that entry
        import AppKit
        back = next(b for b in _all(win.window.contentView(), AppKit.NSButton) if b.toolTip() == "Back to Mint apps")
        back.target().performSelector_withObject_(back.action(), back)
        assert win.page_key == "mint_apps"
        assert not [b for b in _all(win.window.contentView(), AppKit.NSButton) if b.toolTip() == "Back to Mint apps"]
    finally:
        win.window.close()


def test_every_page_is_reached_from_the_sidebar_and_every_word_in_it_fits(fresh_prefs, monkeypatch, agy):  # noqa: F811
    """The user, 25 Dec: the sidebar's twelve rows are too much. A few rows, and blocks that are always in sight."""
    import AppKit
    _fake_facts(monkeypatch)
    monkeypatch.setattr(settings.SettingsWindow, "_front", lambda self: None)
    monkeypatch.setattr(settings.SettingsWindow, "_perm_watch", lambda self, gen: None)
    win = settings.SettingsWindow({"audio_status": lambda: "ok"})
    win.show("general")
    try:
        def entries():
            return [v for box in (win._sidebar_items, win._sidebar_foot) for v in box.subviews()
                    if isinstance(v, settings._SettingsSideItem)]
        keys = [v.key for v in entries()]
        assert len(keys) == len(set(keys))
        tabs = {key for home in settings.TABS for key, _ in settings.TABS[home]}
        assert set(keys) | tabs | settings.MINT_APPS == {key for key, _, _ in settings.PAGES}
        for entry in entries():
            for label in entry.subviews():
                if isinstance(label, AppKit.NSTextField):
                    assert label.attributedStringValue().size().width + 4 <= label.frame().size.width, label.stringValue()
            assert str(entry.accessibilityLabel())
        for key in [k for k in keys if k != "mint_apps"]:
            next(v for v in entries() if v.key == key).mouseDown_(None)
            assert win.page_key == key and [v.key for v in entries() if v._chosen()] == [key]
        foot = win._sidebar_foot.frame()
        assert foot.origin.y + foot.size.height == settings.H and foot.origin.y >= 74 + win._side.frame().size.height
        win._search_field.setStringValue_("wake")
        win._searched(win._search_field)
        assert win._sidebar_items.frame().size.height == settings.SIDE_H
        for query in ("s", "a", "voice"):                               # the longest lists: they scroll, from their top
            win._side_to(9999.0)
            win._search_field.setStringValue_(query)
            win._searched(win._search_field)
            found = [v for v in win._sidebar_items.subviews() if isinstance(v, settings._SettingsSideItem)]
            assert len(found) == len(settings.search(query)) and win._side.contentView().bounds().origin.y == 0
            for entry in found:
                for label in entry.subviews():
                    if isinstance(label, AppKit.NSTextField):
                        assert label.attributedStringValue().size().width + 4 <= label.frame().size.width, label.stringValue()
        assert {"Voice ▸ Speaking"} <= {str(label.stringValue()) for v in found for label in _all(v, AppKit.NSTextField)}
        assert [v.key for v in entries()][-7:] == [*settings.SIDE_BLOCKS, *settings.SIDE_FOOT]   # they stay while something is searched
    finally:
        win.window.close()


def test_voice_is_one_entry_with_a_switch_between_listening_and_speaking(fresh_prefs, monkeypatch, agy):  # noqa: F811
    import AppKit

    from mint.tools import setup_guide
    _fake_facts(monkeypatch)
    monkeypatch.setattr(settings.SettingsWindow, "_front", lambda self: None)
    monkeypatch.setattr(settings.SettingsWindow, "_perm_watch", lambda self, gen: None)
    win = settings.SettingsWindow({"audio_status": lambda: "ok"})
    win.show("speaking")                               # (Mint and older links open it by its own key)
    try:
        def switch():
            return next(v for v in _all(win.window.contentView(), AppKit.NSSegmentedControl) if v.labelForSegment_(0) == "Listening")
        assert win.page_key == "speaking" and win._side_lit() == "voice" and switch().selectedSegment() == 1
        assert "Voice" in [str(v.stringValue()) for v in win.window.contentView().subviews() if isinstance(v, AppKit.NSTextField)]
        assert not [b for b in _all(win.window.contentView(), AppKit.NSButton) if b.toolTip() == "Back to Mint apps"]
        control = switch()
        control.setSelectedSegment_(0)
        control.target().performSelector_withObject_(control.action(), control)
        assert win.page_key == "voice" and switch().selectedSegment() == 0
        scroll = win._scroll.frame()
        assert scroll.origin.y + scroll.size.height <= switch().frame().origin.y             # the page starts below it
        win.select("general")
        assert not [v for v in _all(win.window.contentView(), AppKit.NSSegmentedControl) if v.labelForSegment_(0) == "Listening"]
    finally:
        win.window.close()
    assert setup_guide.page_title("speaking") == "Voice ▸ Speaking" and setup_guide.page_title("voice") == "Voice"


@pytest.mark.parametrize("changed,key,said", [
    ({"window_keys_on": False}, "windows", ("Shortcuts off", False)),
    ({"window_keys_on": True}, "windows", ("⌃⌥ and arrows", True)),
    ({"window_keys_on": True, "window_keys": {"left_half": "ctrl+cmd+a"}}, "windows", ("Shortcuts on", True)),
    ({"notch_switches": True, "notch_mode": True}, "switches", ("In the notch", True)),
    ({"notch_switches": True, "notch_mode": False}, "switches", ("Notch is off", False)),
    ({"shortcuts": {"dictate_toggle": "ctrl+option+d"}}, "speech", ("⌃⌥D", True)),
    ({"notch_switches": False}, "switches", ("Off", False)), ({"file_actions_on": False}, "files", ("Off", False)),
    ({"shortcuts": {}}, "speech", ("No shortcut", False)), ({"shortcuts": {"dictate": "fn"}}, "speech", ("Hold fn", True)),
    ({"shortcuts": {"clipboard": "ctrl+option+v"}}, "clipboard", ("⌃⌥V", True)),
    ({"meeting_auto_record": True}, "meetings", ("Records by itself", True))])
def test_a_tile_says_how_its_app_is_set(monkeypatch, changed, key, said):
    real = prefs.get
    monkeypatch.setattr(prefs, "get", lambda name: changed[name] if name in changed else real(name))
    monkeypatch.setattr(windows, "rectangle_runs", lambda: False)
    assert settings_apps.status(key) == said
    if changed.get("window_keys_on"):                            # Rectangle has the keys while it runs
        monkeypatch.setattr(windows, "rectangle_runs", lambda: True)
        assert settings_apps.status(key) == ("Waits for Rectangle", False)


def test_the_scenes_move_and_go_back_and_stay_still_when_asked(monkeypatch):
    import Quartz

    from mint.ui import kinetics
    for key, draw in {**settings_apps.SCENES, **settings_apps.ADDED_SCENES}.items():
        scene = settings_apps.Scene(Quartz.CALayer.layer())
        draw(scene, settings.PAGE_TINTS.get(key, (0.2, 0.6, 0.8)))

        def now(scene=scene):
            return [(layer.frame().origin.x, layer.frame().origin.y, layer.frame().size.width, layer.frame().size.height)
                    for layer, *_ in scene.moves]
        rest = now()
        monkeypatch.setattr(kinetics, "reduce_motion", lambda: True)
        scene.play(True)
        assert now() == rest, key
        monkeypatch.setattr(kinetics, "reduce_motion", lambda: False)
        scene.play(True)
        assert scene.moves and now() != rest, key
        scene.play(False)
        assert now() == rest, key


def test_the_padlock_of_face_id_is_closed_and_then_open(monkeypatch):
    import Quartz

    from mint.ui import kinetics
    monkeypatch.setattr(kinetics, "reduce_motion", lambda: False)
    scene = settings_apps.Scene(Quartz.CALayer.layer())
    settings_apps._face(scene, (0.2, 0.7, 0.55))
    bow = next(line for line, rest, _there, _after in scene.lines if rest[0] is not None and line.lineWidth() == 4)

    def legs() -> tuple:
        """How far down its left leg and its right leg go. (The body begins at 33.)"""
        spots = []
        Quartz.CGPathApply(bow.path(), None, lambda _info, step: spots.append(step.points[1 if step.type == 2 else 0]))
        return spots[0].y, spots[-1].y
    assert min(legs()) > 33 and len(scene.blinks) == 2
    scene.play(True)
    assert legs()[0] < 30 and legs()[1] > 33                 # the left one is out, the right one stays in
    assert all(eye.animationForKey_("blink") for eye in scene.blinks)
    started = bow.animationForKey_("path").beginTime()
    assert started > Quartz.CACurrentMediaTime()             # first the blink, then the lock
    scene.play(False)
    assert min(legs()) > 33 and not any(eye.animationForKey_("blink") for eye in scene.blinks)       # gone before it blinked
    scene.play(True)                                         # back before it had closed: no waiting half open
    assert bow.animationForKey_("path").beginTime() < Quartz.CACurrentMediaTime()
    page = settings_apps.Scene(Quartz.CALayer.layer())       # the picture on its page: open, and nothing moves
    settings_apps._face(page, (0.2, 0.7, 0.55))
    page.play(True, still=True)
    assert not any(line.animationKeys() for line, *_ in page.lines) and not any(eye.animationForKey_("blink") for eye in page.blinks)
    bow = next(line for line, *_ in page.lines if line.lineWidth() == 4)
    assert legs()[0] < 30


def test_old_names_and_search_still_find_them():
    for old, new in {"dictation": "speech", "file actions": "files", "mac switches": "switches", "rectangle": "windows",
                     "recording": "meetings", "mint apps": "mint_apps"}.items():
        assert settings.page_for(old) == new
    for words, page in (("clipboard", "clipboard"), ("screenshot", "clipboard"), ("dictation", "speech"),
                        ("mint apps", "mint_apps"), ("get more", "mint_apps"), ("add-ons", "mint_apps"),
                        ("make your own", "mint_apps"), ("hidden files", "switches")):
        assert settings.search(words)[0][0] == page, words
    for words, page in (("mac switches", "switches"), ("clipboard shortcut", "clipboard"), ("clear history", "clipboard")):
        assert page in [row[0] for row in settings.search(words)], words


def test_clearing_the_clipboard_asks_first(fresh_prefs, monkeypatch, agy):  # noqa: F811
    import AppKit
    from types import SimpleNamespace

    from mint.tools import clipboard
    win, asked, ran = _window(), [], []
    monkeypatch.setattr(win, "_facts", lambda key: (True, {"clips": 1234, "bytes": 86_000_000}))
    page = _built(win, "clipboard")
    monkeypatch.setattr(win, "_background", lambda name, work, *a: (ran.append(name), work()))
    monkeypatch.setattr(clipboard, "clear_since", ran.append)
    answer = [AppKit.NSAlertSecondButtonReturn]

    class Alert:
        alloc = classmethod(lambda cls: SimpleNamespace(init=lambda: cls()))
        setMessageText_ = setInformativeText_ = lambda self, text: asked.append(text)
        addButtonWithTitle_ = lambda self, title: None
        runModal = lambda self: answer[0]
    monkeypatch.setattr(settings.AppKit, "NSAlert", Alert)
    menus = []
    monkeypatch.setattr(settings_apps, "_pop", lambda menu, button: menus.append(menu))
    clear = next(b for b in _all(page.doc, AppKit.NSButton) if str(b.accessibilityLabel()) == "Clear: 1,234 clips, 86 MB")
    clear.target().performSelector_withObject_(clear.action(), clear)
    hour, today, everything = menus[0].itemArray()
    everything.target().performSelector_withObject_(everything.action(), everything)
    assert asked and not ran
    answer[0] = AppKit.NSAlertFirstButtonReturn
    for item in (everything, hour, today):
        item.target().performSelector_withObject_(item.action(), item)
    assert ran[:2] == ["clipboard-clear", 0.0] and time.time() - 3700 < ran[3] <= time.time() - 3599 and ran[5] <= time.time()
    assert time.localtime(ran[5]).tm_hour == 0


def _pins(win) -> list:
    return [v for v in win._sidebar_items.subviews() if isinstance(v, settings._SettingsSideItem) and v.key in getattr(win, "_pinned", ())]


def _button(view, says: str):
    from AppKit import NSButton
    return next((b for b in _all(view, NSButton) if str(b.accessibilityLabel()) == says), None)


def _press(win, button) -> None:
    win._changed(button)


@pytest.fixture
def shown(fresh_prefs, monkeypatch, agy):  # noqa: F811
    from types import SimpleNamespace

    from mint.tools import mint_apps
    _fake_facts(monkeypatch)
    monkeypatch.setattr(settings.SettingsWindow, "_front", lambda self: None)
    monkeypatch.setattr(settings.SettingsWindow, "_perm_watch", lambda self, gen: None)
    added = {f"a{n}": SimpleNamespace(id=f"a{n}", name=f"Mint A{n}", symbol="sparkles", tint=(0.4, 0.5, 0.9), about="", words="", kind="", mac_app="")
             for n in range(20)}
    monkeypatch.setattr(mint_apps, "installed", lambda: added)
    monkeypatch.setattr(mint_apps, "more", list)
    monkeypatch.setattr(mint_apps, "look", lambda: False)
    win = settings.SettingsWindow({"audio_status": lambda: "ok"})
    win.show("general")
    yield win, added
    win.window.close()


def test_an_app_is_pinned_from_its_page_and_opens_from_the_sidebar(shown):
    win, _added = shown
    assert not _pins(win) and _button(win.window.contentView(), "Pin to the sidebar") is None      # (General is no app)
    win.select("speech")
    pin = _button(win.window.contentView(), "Pin to the sidebar")
    switch = win._advanced_control.frame()
    assert pin.frame().origin.x + pin.frame().size.width <= switch.origin.x                         # beside it, not under it
    _press(win, pin)
    assert prefs.get("mint_apps_pinned") == ["speech"]
    (row,) = _pins(win)
    card = _front(win)
    pages = [v for v in win._sidebar_items.subviews() if getattr(v, "key", None) in settings.SIDE_ROWS]
    assert row.frame().origin.y > max(v.frame().origin.y + v.frame().size.height for v in pages)       # under the pages
    assert row._chosen() and not card._chosen()                                                     # one thing is lit
    win.select("meetings")
    assert _front(win)._chosen() and not _pins(win)[0]._chosen()                                    # not pinned: the card is
    _press(win, _button(win.window.contentView(), "Pin to the sidebar"))
    assert [r.key for r in _pins(win)] == ["speech", "meetings"]                                    # in the order they were pinned
    win.select("general")
    _pins(win)[0].mouseDown_(None)
    assert win.page_key == "speech"
    _press(win, _button(win.window.contentView(), "Unpin"))
    assert prefs.get("mint_apps_pinned") == ["meetings"] and _front(win)._chosen()


def test_an_app_in_the_list_is_pinned_and_shows_it(shown):
    win, _added = shown
    find.shown(win).view = "here"
    win.select("mint_apps", anchor="apps_auto")

    def row_and_pin():
        row = next(t for t in _all(win.window.contentView(), store.MintAppRow) if str(t.accessibilityLabel()).startswith("Mint Dictation"))
        return row, next(b for b in _all(row, settings.AppKit.NSButton) if str(b.accessibilityLabel()) in ("Pin Mint Dictation", "Unpin Mint Dictation"))
    row, pin = row_and_pin()
    assert pin.isHidden()
    row.mouseEntered_(None)
    assert not pin.isHidden()
    row.mouseExited_(None)
    assert pin.isHidden()
    _press(win, pin)
    assert win.page_key == "mint_apps" and prefs.get("mint_apps_pinned") == ["speech"]               # the page stays
    row, pin = row_and_pin()
    row.mouseExited_(None)
    assert not pin.isHidden() and str(pin.accessibilityLabel()) == "Unpin Mint Dictation"


def test_only_what_is_on_this_mac_is_pinned(shown):
    win, added = shown
    for wrong in (None, "speech", [1, None, "general", "speech", "speech", "app:gone", "app:a1"]):
        prefs.set("mint_apps_pinned", wrong)
        win._fill_sidebar()
        assert [r.key for r in _pins(win)] == (["speech", "app:a1"] if isinstance(wrong, list) else [])
    del added["a1"]
    win._fill_sidebar()
    assert [r.key for r in _pins(win)] == ["speech"]
    settings_apps.pin("meetings", True)
    win._fill_sidebar()
    assert [r.key for r in _pins(win)] == ["speech", "meetings"]


def test_many_pins_scroll_and_the_sidebar_stays_where_it_was(shown):
    win, added = shown
    prefs.set("mint_apps_pinned", ["speech", "meetings", "files", "clipboard"])                          # four: no scrolling
    win._fill_sidebar()
    assert len(_pins(win)) == 4 and win._sidebar_items.frame().size.height == settings.SIDE_H
    prefs.set("mint_apps_pinned", [])
    win._fill_sidebar()
    assert win._sidebar_items.frame().size.height == settings.SIDE_H                                # none: nothing to scroll
    prefs.set("mint_apps_pinned", [*(f"app:{ident}" for ident in added), "speech"])
    win._fill_sidebar()
    bottom = max(v.frame().origin.y + v.frame().size.height for v in win._sidebar_items.subviews())
    assert settings.SIDE_H < bottom <= win._sidebar_items.frame().size.height
    win.select("speech")                                                 # its row is out of sight: the list goes there
    shown_at, row = win._side.contentView().bounds().origin.y, _pins(win)[-1].frame()
    assert _pins(win)[-1]._chosen() and shown_at <= row.origin.y and row.origin.y + row.size.height <= shown_at + settings.SIDE_H
    win._side_to(20.0)
    win.refresh()                                                       # the same page, or one in sight: it stays
    assert win._side.contentView().bounds().origin.y == 20
    win.select("looks")
    assert win._side.contentView().bounds().origin.y == 20
    prefs.set("mint_apps_pinned", [])
    win.select("audio")
    assert win._side.contentView().bounds().origin.y == 0


def test_pin_ends_a_shortcut_recording(shown, monkeypatch):
    """Pin draws the page again: a recording left running would take the next keys typed anywhere in Mint."""
    win, _added = shown
    win.select("speech")
    ended = []
    monkeypatch.setattr(settings, "cancel_recording", lambda: ended.append(1))
    _press(win, _button(win.window.contentView(), "Pin to the sidebar"))
    assert ended == [1]


def test_a_pin_comes_back_with_its_app(shown):
    """However the app went (Settings, by voice, while an update runs): its row goes with it and returns with it."""
    win, added = shown
    prefs.set("mint_apps_pinned", ["speech", "app:a1", "meetings"])
    a1 = added.pop("a1")
    settings_apps.pin("speech", False)
    win._fill_sidebar()
    assert [r.key for r in _pins(win)] == ["meetings"]
    added["a1"] = a1
    win._fill_sidebar()
    assert [r.key for r in _pins(win)] == ["app:a1", "meetings"]
