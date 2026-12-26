# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings cleanup (6 Dec 2026): the pages group related rows, rarely used ones sit behind More… rows (a sheet, or
inline with All settings), duplicates are gone (Show advanced settings, API keys on Accounts), Telegram and Email open
sheets, Meetings is grouped. Nothing here plays a sound or reads the real Mac."""
import time

import objc
import pytest

try:
    from mint.core import permissions, prefs
    from mint.ui import settings_sheets
    from mint.ui import settings as settings_window
except ImportError:
    from mint import permissions, prefs, settings_sheets, settings_window

AppKit = pytest.importorskip("AppKit")

PAGES = ("general", "notch", "voice", "speaking", "looks", "shortcuts", "files", "accounts", "storage", "meetings", "help",
         "brain", "usage")


@pytest.fixture
def fresh_prefs(monkeypatch, tmp_path):
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    monkeypatch.setattr(prefs, "_listeners", [])
    settings_window._FACTS_CACHE.clear()
    yield prefs
    settings_window._FACTS_CACHE.clear()


def _window():
    win = settings_window.SettingsWindow({"audio_status": lambda: "ok"})
    win.target = settings_window._SettingsTarget.alloc().initWithOwner_(win)
    win.refresh = lambda keep_scroll=False: None
    return win


def _column():
    return settings_window._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 560, 10))


def _views(view, out=None):
    out = [] if out is None else out
    out.append(view)
    for sub in view.subviews():
        _views(sub, out)
    return out


def _texts(view):
    return [str(v.stringValue()) for v in _views(view) if isinstance(v, AppKit.NSTextField)]


def _buttons(view):
    return [v for v in _views(view) if isinstance(v, AppKit.NSButton) and not isinstance(v, AppKit.NSPopUpButton)]


def _plain(title) -> str:
    return str(title).rstrip("…").rstrip(".")


def _titles(view):
    return [_plain(b.title()) for b in _buttons(view)]


def _press(win, button) -> None:
    win._handlers[objc.pyobjc_id(button)](button)


def _built(win, key, width=540):
    win.page_key = key
    win._build_page(_column(), width)
    for _ in range(3):
        for job in list(win._jobs.values()):
            job["done"].wait(5)
        page = win._build_page(_column(), width)
    return page


TELEGRAM = {"enabled": False, "error": "", "running": False, "bot": "", "paired": None, "code": "123456",
            "paired_at": ""}
EMAIL = {"enabled": False, "address": "", "backend": "mail", "chosen": "auto", "idle": False, "mail_account": "",
         "where": "Mail", "password_set": False, "secret_set": False, "running": False, "error": "",
         "checked": 0, "allow": "list", "mail_accounts": None}
VOICE = {"active": ["Hey Mint"], "stale": False, "enrolled": True, "enrolled_at": "today", "status": "",
         "plain_enrolled": False, "plain_at": "", "inputs": [("", "System default")],
         "outputs": [("", "System default")], "mic_users": []}


@pytest.fixture(autouse=True)
def _fake_facts(monkeypatch, fresh_prefs):
    stat = {kind: "allowed" for kind, *_ in permissions.ALL}
    fakes = {
        "general": {"login": False, "can_restart": True},
        "perms_important": {"perms": dict(stat)}, "perms_all": {"perms": dict(stat)},
        "voice": VOICE, "speaking": {"catalog": [("Puck", "male", "upbeat")], "labels": {"Puck": "Puck"},
                                     "default": "Puck"},
        "accounts": {"telegram": dict(TELEGRAM), "email": dict(EMAIL)},
        "storage": {"folder": "/tmp"},
        "usage": {"rows": [], "daily": [("2026-12-01", 0)] * 14, "claude_limits": {}, "claude_app_limits": {}},
        "help": {"info": {"current": "0.9.4"}, "can_restart": True},
        "brain": {"skills": 2, "reliable": 1, "facts": 3, "fixed": 1},
        "files": {"installed": False}, "apple_shortcuts": {},
    }
    for key, value in fakes.items():
        monkeypatch.setattr(settings_window.SettingsWindow, f"_facts_{key}", lambda self, v=value: dict(v))
    monkeypatch.setattr(settings_window.SettingsWindow, "_apple_shortcuts_sections", lambda self, page, facts: None)
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: None)
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: None)

    def no_sound(self, name):
        raise AssertionError("a test must never play a sound")
    monkeypatch.setattr(settings_window.SettingsWindow, "_sample_sound", no_sound)


def _sheets(monkeypatch):
    """Capture every sheet a page opens, built offscreen."""
    built = []
    real = settings_sheets.open_sheet
    monkeypatch.setattr(settings_sheets, "open_sheet",
                        lambda win, title, build, **kw: built.append(real(win, title, build, present=False)) or built[-1])
    return built


def test_more_pages_are_in_the_essentials_switch():
    for key in ("general", "notch", "voice", "speaking", "looks", "shortcuts", "files", "accounts", "meetings", "help"):
        assert key in settings_window.ADVANCED_PAGES


def test_general_has_no_duplicate_advanced_switch_and_one_closing_card():
    words = _texts(_built(_window(), "general").doc)
    assert "Show advanced settings" not in words and "Settings window" not in words
    assert "More behaviour options" in words and "Ask before deleting or changing" not in words
    assert "Getting to know Mint" in words and "Restart or quit Mint" in words and "Quit Mint" not in words
    assert "Behaviour" in words and "Assistant" in words
    assert "Mint in the menu bar" in words and "Personality" not in words   # Essentials: the basics (menu bar visible)


def test_general_more_row_opens_the_technical_rows_in_a_sheet(monkeypatch):
    built = _sheets(monkeypatch)
    win = _window()
    page = _built(win, "general")
    for row in [b for b in _buttons(page.doc) if _plain(b.title()) == "Show"]:
        _press(win, row)
    sheets = {s.title: s for s in built}
    assert "Ask before deleting or changing" in _texts(sheets["More behaviour options"].doc)
    assert "Visible in screen sharing" in _texts(sheets["More behaviour options"].doc)
    assert "Mint in the menu bar" not in _texts(sheets["More behaviour options"].doc)    # it is on the page itself
    assert "Personality" in _texts(sheets["Personality and about you"].doc)
    assert "Quit Mint" in _texts(sheets["Restart or quit Mint"].doc)


def test_more_rows_are_inline_with_all_settings():
    prefs.set("settings_advanced", True)
    words = _texts(_built(_window(), "general").doc)
    assert "Ask before deleting or changing" in words and "Visible in screen sharing" in words
    assert "More behaviour options" not in words
    looks = _texts(_built(_window(), "looks").doc)
    assert "Face on the orb" in looks and "Hear them" in looks
    assert "Face and animation" not in looks
    prefs.set("notch_mode", True)
    assert "Words in the notch" in _texts(_built(_window(), "notch").doc)


def test_looks_groups_view_and_sounds():
    words = _texts(_built(_window(), "looks").doc)
    assert "View" in words and "Sounds" in words and "Little sounds" in words and "Volume" in words
    for more in ("More view options", "Face and animation", "Which sounds"):
        assert more in words
    for rare in ("Face on the orb", "Words in the notch", "Hear them", "Expressions during conversation"):
        assert rare not in words
    assert "Customize your notch" not in words                     # only in notch mode
    prefs.set("notch_mode", True)
    words = _texts(_built(_window(), "looks").doc)
    assert words.index("View") + 1 == words.index("Customize your notch") < words.index("Where Mint lives")     # the first row


def test_the_notch_has_its_own_page_near_the_top_of_the_sidebar(monkeypatch):
    """The user, 26 Dec: customizing the notch is a main feature, and it was hard to find."""
    assert settings_window.SIDE_ROWS[:2] == ("general", "notch") and settings_window.page_title("notch") == "Customize notch"
    prefs.set("notch_mode", True)
    opened = []
    monkeypatch.setattr(settings_window.SettingsWindow, "_customize_notch", lambda self: opened.append(1))
    win = _window()
    page = _built(win, "notch")
    words = _texts(page.doc)
    assert words[0] == "Boards and widgets"
    _press(win, next(b for b in _buttons(page.doc) if _plain(b.title()) == "Customize"))
    assert opened == [1]
    for here in ("The open notch shows", "Beside Mint on Home", "File shelf", "Actions for a dragged file", "Fold it after you move away"):
        assert here in words, here
    assert settings_window.search("customize notch")[0][0] == "notch" and settings_window.page_for("your notch") == "notch"
    from mint.core import own_settings
    prefs.set("settings_advanced", True)
    words = _texts(_built(_window(), "notch").doc)
    for one in own_settings.SWITCHES:                              # where Mint says a setting is, it is
        if one.page == "notch" and one.key not in ("notch_windows", "notch_switches"):     # (only with those Mint apps)
            assert one.title in words, one.title


def test_what_the_notch_page_has_is_found_by_searching():
    for mode in (True, False):
        prefs.set("notch_mode", mode)
        for query in ("battery", "file shelf", "fold", "hover", "playful", "little mint", "airdrop"):
            assert "notch" in [page for page, _, _ in settings_window.search(query)], (mode, query)


def test_layouts_are_offered_only_where_they_can_be_chosen(monkeypatch):
    prefs.set("notch_mode", True)
    monkeypatch.setattr(settings_window.parts, "has", lambda key: True)
    assert "Layouts for a dragged window" in _texts(_built(_window(), "notch").doc)
    prefs.set("assistant_on", False)
    assert "Layouts for a dragged window" not in _texts(_built(_window(), "notch").doc)


def test_the_notch_page_offers_to_move_mint_there():
    prefs.set("notch_mode", False)
    win = _window()
    page = _built(win, "notch")
    words = _texts(page.doc)
    assert "Mint isn't in the notch" in words and "Boards and widgets" not in words
    for row in ("Beside Mint on Home", "File shelf", "Fold it after you move away"):         # still there to change, as search and the voice say
        assert row in words, row
    _press(win, next(b for b in _buttons(page.doc) if _plain(b.title()) == "Move it there"))
    assert prefs.get("notch_mode") is True


def test_voice_keeps_the_basics_and_folds_the_technical_rows():
    words = _texts(_built(_window(), "voice").doc)
    for basic in ("Is Mint hearing me?", "Voice lock", "Wake word", "Microphone and speaker", "Calls and meetings",
                  "During calls", "Sensitivity"):                     # round 2: the test and training are the hero
        assert basic in words, basic
    for rare in ("Echo cancellation", "Voice lock strictness", "Ignore talk meant for others", "New wake phrase"):
        assert rare not in words, rare
    assert "More voice options" in words                                  # round 2: one More… row
    prefs.set("settings_advanced", True)
    words = _texts(_built(_window(), "voice").doc)
    assert "Echo cancellation" in words and "New wake phrase" in words and "Voice lock strictness" in words


def test_speaking_groups_voice_language_and_replies():
    words = _texts(_built(_window(), "speaking").doc)
    assert {"Voice", "Replies", "Speaking style", "Answer in", "Spoken replies", "How loud"} <= set(words)
    assert "Style" not in words
    prefs.set("settings_advanced", True)
    assert "Style" in _texts(_built(_window(), "speaking").doc)


def test_shortcuts_and_files_do_not_repeat_each_other():
    shortcuts = _texts(_built(_window(), "shortcuts").doc)
    assert "Open or close the chat" in shortcuts and "More shortcuts" in shortcuts
    assert "File actions wheel (the files selected in Finder)" not in shortcuts
    assert "Open the clipboard" not in shortcuts
    prefs.set("settings_advanced", True)
    assert "Open the clipboard" in _texts(_built(_window(), "shortcuts").doc)
    prefs.set("settings_advanced", False)
    files = _texts(_built(_window(), "files").doc)
    assert {"Wheel", "AI actions", "Wheel shortcut", "Full card shortcut"} <= set(files)   # round 2: hero + More
    assert "Shortcuts" not in files and "In Finder" not in files and "Try it" not in files


def test_accounts_has_no_api_key_rows_but_a_link_to_the_ai_page(monkeypatch):
    win = _window()
    page = _built(win, "accounts")
    words, titles = _texts(page.doc), _titles(page.doc)
    assert "API keys" in words
    assert "Gemini, TypeSafe, OpenAI and the other AI keys are on AI models & agents." in words
    assert "Change" not in titles and "Remove" not in titles and "Add key" not in titles
    assert not [w for w in words if "Gemini key" in w or w.startswith("Set ••••")]
    picked = []
    win.select = lambda key, anchor="": picked.append((key, anchor))
    _press(win, next(b for b in _buttons(page.doc) if _plain(b.title()) == "AI models & agents"))
    assert picked == [("models", "keys")]
    assert "keys" in win._anchors and {"google", "meet", "telegram", "email"} <= set(win._anchors)


def _tiles(doc):
    return [v for v in _views(doc) if isinstance(v, settings_window._SettingsTile)]


def test_accounts_google_telegram_and_email_are_tiles_that_open_sheets(monkeypatch):
    built = _sheets(monkeypatch)
    win = _window()
    page = _built(win, "accounts")
    words = _texts(page.doc)
    assert "Your accounts" in words
    assert "Telegram remote control" not in words        # their cards are sheets
    tiles = {t.item["title"]: t for t in _tiles(page.doc)}
    assert set(tiles) == {"Google", "Telegram", "Email control"}
    assert tiles["Telegram"].chip.label.stringValue() == "Set up"
    for tile in tiles.values():
        tile.on_click(tile)
    sheets = {s.title: s for s in built}
    assert "Telegram remote control" in _texts(sheets["Telegram"].doc)
    assert "Email control" in _texts(sheets["Email control"].doc)
    assert "Gmail and Calendar" in _texts(sheets["Google"].doc)


def test_accounts_google_rows_are_inline_with_all_settings():
    prefs.set("settings_advanced", True)
    words = _texts(_built(_window(), "accounts").doc)
    assert "Gmail and Calendar" in words and "Google Meet (sign in once)" in words


def test_accounts_row_says_where_telegram_stands():
    words = settings_window.SettingsWindow._telegram_words
    assert words({}, False) == ("Not set up", False)
    assert words({"enabled": False, "paired": None}, True) == ("Off", True)
    assert words({"enabled": True, "paired": {"name": "Asha"}}, True) == ("On, paired with Asha", True)
    assert words({"enabled": True, "paired": None}, True) == ("On, not paired yet", True)
    email = settings_window.SettingsWindow._email_words
    assert email({}) == ("Not set up", False) and email({"address": "a@b.c"}) == ("Off", True)
    assert email({"enabled": True, "address": "a@b.c"}) == ("On, watching a@b.c", True)


def test_select_with_a_telegram_anchor_opens_its_sheet(monkeypatch):
    built = _sheets(monkeypatch)
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    win = _window()
    win.window = None
    win.page_key = "accounts"
    win._opened.add("telegram")
    _built(win, "accounts")
    assert [s.title for s in built] == ["Telegram"] and "telegram" not in win._opened


def test_meetings_have_a_hero_call_tiles_and_one_more_row():
    win = _window()
    page = _built(win, "meetings")
    words = _texts(page.doc)
    assert words[0] == "Mint Meetings" and "Record meetings automatically" in words
    assert "Open Mint notes" in _titles(page.doc)
    assert {"Zoom", "Google Meet", "Microsoft Teams"} <= {t.item["title"] for t in _tiles(page.doc)}
    assert "More meeting options" in words
    for rare in ("Offer to take notes on calls", "Suggest actions during the call", "Brief me before meetings",
                 "Add a site", "Stop recording after the call ends", "Keep the recording", "Recognise voices"):
        assert rare not in words, rare
    assert {"meetings", "meeting_rules"} <= set(win._anchors)
    prefs.set("settings_advanced", True)
    words = _texts(_built(_window(), "meetings").doc)
    for rare in ("Offer to take notes on calls", "Suggest actions during the call", "Brief me before meetings",
                 "Add a site", "Calendar events", "Recording log", "Stop recording after the call ends",
                 "Keep the recording", "Keep meetings for", "Recognise voices", "Transcribe with"):
        assert rare in words, rare


def test_storage_leaves_the_clipboard_to_its_own_page():
    words = _texts(_built(_window(), "storage").doc)
    assert "What Mint notes" in words and "Clipboard" not in words and "Privacy" not in words
    assert "Activity timeline" in words and "Screenshots go to" not in words and "8 of 8 allowed" in words
    prefs.set("settings_advanced", True)
    advanced = _texts(_built(_window(), "storage").doc)
    assert "Screenshots go to" not in advanced and "Timeline history" in advanced
    clipboard = _texts(_built(_window(), "clipboard").doc)
    assert {"Screenshots go to", "History", "Shortcut"} <= set(clipboard)


def test_help_keeps_editable_files_in_the_advanced_sheet():
    """Raw files are never rows on the page - not even with All settings on (6 Dec: users took them for broken)."""
    for advanced in (False, True):
        prefs.set("settings_advanced", advanced)
        words = _texts(_built(_window(), "help").doc)
        assert ("Advanced" in words) == advanced and ("Troubleshooting" in words) != advanced
        assert "Edit settings as text" not in words and "What Mint did" not in words


def test_pages_stay_quick(monkeypatch):
    started = time.monotonic()
    for key in PAGES:
        _built(_window(), key)
    assert time.monotonic() - started < 20
