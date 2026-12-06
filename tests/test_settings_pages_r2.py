# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings round 2, pages redone by the pages builder (6 Dec): Meetings (hero, recent meetings, call tiles with
Always / Ask / Never), General's Essentials, Accounts tiles, Permissions' summary chip, Help's hero. Nothing here
plays a sound or reads the real Mac."""
import threading

import pytest

from test_settings_pages import (_buttons, _built, _fake_facts, _plain, _press, _sheets, _texts, _tiles,  # noqa: F401
                                 _titles, _views, _window, fresh_prefs, prefs, settings_window)

try:
    from mint.tools import meetings, meeting_rules  # noqa: F401
    from mint.ui import meeting_notes_window, settings_meetings
except ImportError:
    from mint import meeting_notes_window, meeting_rules, meetings, settings_meetings  # noqa: F401

AppKit = pytest.importorskip("AppKit")

RECENT = [{"title": "Standup", "when": "Today 09:30", "name": "2026-12-06 09.30 Standup"},
          {"title": "Acme call", "when": "Yesterday 15:00", "name": "2026-12-05 15.00 Acme call"},
          {"title": "Planning", "when": "Fri 4 Dec 11:00", "name": "2026-12-04 11.00 Planning"}]


@pytest.fixture
def recent(monkeypatch):
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_meetings", lambda self: {"recent": list(RECENT)})


def _tile(doc, title):
    return next(t for t in _tiles(doc) if t.item["title"] == title)


def test_meetings_open_with_a_hero_and_the_last_three_meetings(recent):
    page = _built(_window(), "meetings")
    words = _texts(page.doc)
    assert words[:2] == ["Meeting notes", "Mint takes notes on your calls."]
    assert "Open Mint notes" in _titles(page.doc)
    shown = [t for t in _tiles(page.doc) if t.item.get("sub") in {m["when"] for m in RECENT}]
    assert [t.item["title"] for t in shown] == ["Standup", "Acme call", "Planning"]


def test_the_hero_button_and_every_recent_meeting_open_the_notes_window(recent, monkeypatch):
    opened = []
    monkeypatch.setattr(meeting_notes_window, "open_notes", lambda *a, **k: opened.append(a))
    win = _window()
    monkeypatch.setattr(win, "_background", lambda label, work, then=None: work())
    page = _built(win, "meetings")
    _press(win, next(b for b in _buttons(page.doc) if _plain(b.title()) == "Open Mint notes"))
    assert len(opened) == 1
    tile = _tile(page.doc, "Acme call")
    tile.on_click(tile)
    assert len(opened) == 2


def test_with_no_meetings_yet_the_hero_still_has_its_button(monkeypatch):
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_meetings", lambda self: {"recent": []})
    page = _built(_window(), "meetings")
    assert "Open Mint notes" in _titles(page.doc)
    assert not [t for t in _tiles(page.doc) if t.item.get("sub", "").startswith(("Today", "Yesterday"))]


def test_recent_meetings_are_read_off_the_main_thread(monkeypatch):
    seen = []

    def listing(limit=20):
        seen.append(threading.current_thread())
        return [{"name": "2026-12-04 11.00 Planning", "title": "Planning", "folder": "/tmp/x/2026-12-04 11.00 Planning",
                 "started": "2026-12-04T11:00:00", "seconds": 60, "status": "done"}]
    monkeypatch.setattr(meetings, "list_meetings", listing)
    win = _window()
    page = _built(win, "meetings")
    assert seen and all(t is not threading.main_thread() for t in seen)
    assert "Planning" in [t.item["title"] for t in _tiles(page.doc)]
    # the builder itself never lists meetings: a rebuild from the cached facts does not call it
    monkeypatch.setattr(meetings, "list_meetings", lambda limit=20: (_ for _ in ()).throw(AssertionError("main")))
    win._build_page(settings_window._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 540, 10)), 540)


def test_call_app_tiles_show_always_ask_never_and_change_a_rule_by_menu(recent, monkeypatch):
    prefs.set("meeting_rules", {"zoom": "auto", "slack": "never"})
    win = _window()
    page = _built(win, "meetings")
    chips = {t.item["title"]: str(t.chip.label.stringValue()) for t in _tiles(page.doc) if getattr(t, "chip", None)}
    assert chips["Zoom"] == "Always" and chips["Slack huddles"] == "Never" and chips["Microsoft Teams"] == "Ask"
    menus, changed = [], []
    win._menu_at = lambda view, choices: menus.append((view, list(choices)))
    monkeypatch.setattr(settings_meetings, "apply_change", lambda key, mode: changed.append((key, mode)) or "DONE")
    win.refreshed = []
    win.refresh = lambda keep_scroll=False: win.refreshed.append(keep_scroll)
    win._background = lambda label, work, then=None: then(work())      # (it runs on a thread: here at once)
    tile = _tile(page.doc, "Microsoft Teams")
    tile.on_click(tile)
    view, choices = menus[0]
    assert view is tile
    assert [c[0] for c in choices] == ["Always record", "Ask me", "Never"] and [c[2] for c in choices] == [False, True, False]
    choices[0][1]()
    assert changed == [("teams", "auto")] and win.refreshed == [True]


def test_more_meeting_options_open_in_a_sheet_with_the_rest(monkeypatch, recent):
    built = _sheets(monkeypatch)
    win = _window()
    page = _built(win, "meetings")
    assert "Discord" not in [t.item["title"] for t in _tiles(page.doc)]
    _press(win, next(b for b in _buttons(page.doc) if _plain(b.title()) == "Show"))
    sheet = built[0]
    words = _texts(sheet.doc)
    assert "Discord" in [t.item["title"] for t in _tiles(sheet.doc)]
    for expected in ("Add a site…", "Calendar events", "Recording log", "Offer to take notes on calls",
                     "Review action items after a call", "Recording"):
        assert expected in words, expected
    added = []
    monkeypatch.setattr(settings_meetings, "add_site", lambda text, mode="ask": added.append(text) or "DONE")
    field = next(v for v in _views(sheet.doc) if isinstance(v, AppKit.NSTextField)
                 and str(v.placeholderString() or "") == "meet.example.com")
    field.setStringValue_("meet.example.org")
    _press(sheet, next(b for b in _buttons(sheet.doc) if _plain(b.title()) == "Add"))
    assert added == ["meet.example.org"]


def test_meetings_do_not_use_the_old_rules_rows(recent, monkeypatch):
    def old(*a, **k):
        raise AssertionError("build_rules_rows is not used any more")
    monkeypatch.setattr(settings_meetings, "build_rules_rows", old)
    for advanced in (False, True):
        prefs.set("settings_advanced", advanced)
        assert "Meeting notes" in _texts(_built(_window(), "meetings").doc)


def test_general_essentials_are_the_basics_and_a_pair_of_tiles(monkeypatch):
    win = _window()
    page = _built(win, "general")
    words = _texts(page.doc)
    for kept in ("Name", "Your name", "Hidden until needed", "Start Mint when I log in"):
        assert kept in words, kept
    for moved in ("Personality", "About you", "Keep listening while it works", "Restart Mint"):
        assert moved not in words, moved
    called = []
    monkeypatch.setattr(win, "_show_tour", lambda: called.append("tour"))
    monkeypatch.setattr(win, "_show_setup", lambda: called.append("setup"))
    for title in ("What Mint can do", "Welcome tour"):
        tile = _tile(page.doc, title)
        tile.on_click(tile)
    assert called == ["tour", "setup"]


def test_the_google_chip_follows_what_macos_has():
    chip = settings_window.SettingsWindow._google_chip
    assert chip(None) == ("Set up", "info") and chip({}) == ("Not connected", "warn")
    assert chip({"me@gmail.com": ["Home"]}) == ("Connected", "ok")
    remote = settings_window.SettingsWindow._remote_chip
    assert remote("Not set up", False, False) == ("Set up", "info") and remote("Off", True, False) == ("Off", "off")
    assert remote("On, paired with Asha", True, True) == ("On", "ok")
    assert remote("On, not paired yet", True, False) == ("Pair", "warn")


def test_permissions_start_with_a_count_chip(monkeypatch):
    from test_settings_pages import permissions
    stat = {kind: "allowed" for kind, *_ in permissions.ALL}
    stat["microphone"] = "ask"
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_perms_all", lambda self: {"perms": dict(stat)})
    page = _built(_window(), "storage")
    words = _texts(page.doc)
    assert f"{len(stat) - 1} of {len(stat)} allowed" in words and "1 to allow" in words


def test_help_opens_with_the_version_and_check_for_updates(monkeypatch):
    info = {"current": "0.9.4", "latest": "1.0.0", "can_update": True, "status": "", "ready": False}
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_help", lambda self: {"info": dict(info),
                                                                                     "can_restart": False})
    page = _built(_window(), "help")
    words = _texts(page.doc)
    assert words[0].startswith("Hey Mint 0.9.4") and "1.0.0 is out" in words[0]
    titles = _titles(page.doc)
    assert "Check for updates" in titles and "Install 1.0.0" in titles
    assert {"The guide", "Check setup", "Report a bug"} <= {t.item["title"] for t in _tiles(page.doc)}
