# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings round 2, part 3 (6 Dec): Microphone & voice, Speaking, Shortcuts, File actions, Skills & Memory and Usage
are colourful and short - a hero card, tiles, the rare rows behind More. Nothing here plays a sound, records audio or
reads the real Mac."""
import pytest

from test_settings_pages import (_buttons, _built, _fake_facts, _plain, _press, _sheets, _texts, _tiles,  # noqa: F401
                                 _titles, _views, _window, fresh_prefs, prefs, settings_window)

try:
    from mint.ui import brain as brain_window
    from mint.voice import voices
except ImportError:
    from mint import brain_window, voices

AppKit = pytest.importorskip("AppKit")
REAL_APPLE = settings_window.SettingsWindow._apple_shortcuts_sections
PAGES = ("voice", "speaking", "shortcuts", "files", "brain", "usage")


def _cards(doc):
    return [v for v in _views(doc) if isinstance(v, settings_window._SettingsFlipped) and v.layer() is not None
            and abs(v.layer().cornerRadius() - 10) < 0.01]


def _rows(doc):
    return sum(1 for card in _cards(doc) for v in card.subviews() if isinstance(v, AppKit.NSTextField)
               and v.maximumNumberOfLines() == 1)


def _apple(monkeypatch, theirs=(), have=("Mint Do Not Disturb",)):
    registry = [{"name": "Mint Do Not Disturb", "purpose": "Switches Do Not Disturb"},
                {"name": "Mint Image Playground", "purpose": "Makes pictures"}]
    monkeypatch.setattr(settings_window.SettingsWindow, "_apple_shortcuts_sections", REAL_APPLE)
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_apple_shortcuts", lambda self: {
        "have": list(have), "registry": registry, "theirs": list(theirs), "allowed": {}})


@pytest.mark.parametrize("key", ["voice", "speaking", "shortcuts", "files"])
def test_essentials_shows_less_than_all_settings(key):
    essentials = _rows(_built(_window(), key).doc)
    prefs.set("settings_advanced", True)
    assert essentials < _rows(_built(_window(), key).doc), key


@pytest.mark.parametrize("advanced", [False, True])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_no_wrapping_label_is_narrower_than_min_text_w(monkeypatch, theme, advanced):
    _apple(monkeypatch, theirs=[f"Shortcut {n}" for n in range(8)])
    prefs.set("settings_advanced", advanced)
    app = AppKit.NSApplication.sharedApplication()
    before = app.appearance()
    app.setAppearance_(AppKit.NSAppearance.appearanceNamed_(
        AppKit.NSAppearanceNameAqua if theme == "light" else AppKit.NSAppearanceNameDarkAqua))
    narrow = []
    try:
        for key in PAGES:
            for width in (540, 440):
                doc = _built(_window(), key, width=width).doc
                assert not any(w.startswith("This page couldn't load") for w in _texts(doc)), key
                for card in _cards(doc):
                    for label in card.subviews():
                        if isinstance(label, AppKit.NSTextField) and not label.isEditable() \
                                and label.maximumNumberOfLines() == 0 and str(label.stringValue()).strip() \
                                and label.frame().size.width < settings_window.MIN_TEXT_W - 1:
                            narrow.append((key, width, str(label.stringValue())[:40]))
    finally:
        app.setAppearance_(before)
    assert not narrow, narrow


def test_voice_opens_with_the_test_and_the_training_in_one_tinted_hero():
    page = _built(_window(), "voice")
    words = _texts(page.doc)
    assert words[0] == "Is Mint hearing me?"
    assert {"Test microphone", "Retrain my voice"} <= set(_titles(page.doc))
    assert {"Voice trained today", "Voice lock", "Listening for", "Sensitivity", "Microphone", "Speaker",
            "During calls", "More voice options"} <= set(words)
    for rare in ("Echo cancellation", "Voice lock strictness", "New wake phrase", "Other call apps",
                 "Listen with AirPods' mic"):
        assert rare not in words, rare
    assert "“Hey Mint”" in words                              # the wake word is a chip
    hero = _cards(page.doc)[0]
    assert hero.layer().borderWidth() == 1.0 and "Is Mint hearing me?" in _texts(hero)
    # the test is never started by building the page
    assert any(isinstance(v, AppKit.NSLevelIndicator) for v in _views(hero))
    assert "Not tested yet - press Test microphone." in words


def test_untrained_voice_asks_to_train_it():
    voice = {"active": ["Hey Mint"], "stale": False, "enrolled": False, "enrolled_at": "", "status": "",
             "plain_enrolled": False, "plain_at": "", "inputs": [("", "System default")],
             "outputs": [("", "System default")], "mic_users": []}
    from test_settings_pages import settings_window as sw
    sw.SettingsWindow._facts_voice = lambda self: dict(voice)
    page = _built(_window(), "voice")
    assert "Not tested yet - press Test microphone." in _texts(page.doc) and "Not trained yet" in _texts(page.doc)
    assert "Train my voice" in _titles(page.doc)


def test_the_rest_of_voice_is_in_one_sheet(monkeypatch):
    built = _sheets(monkeypatch)
    win = _window()
    page = _built(win, "voice")
    more = [b for b in _buttons(page.doc) if _plain(b.title()) == "Show"]
    assert len(more) == 1
    _press(win, more[0])
    words = _texts(built[0].doc)
    for expected in ("Voice lock strictness", "Listen with AirPods' mic", "Echo cancellation", "Other call apps",
                     "Your own wake phrase", "New wake phrase", "Forget my voice"):
        assert expected in words, expected
    prefs.set("settings_advanced", True)
    words = _texts(_built(_window(), "voice").doc)
    assert "Echo cancellation" in words and "New wake phrase" in words and "Other call apps" in words


def test_speaking_hero_shows_the_voice_and_listen_and_keeps_the_language_up_front(monkeypatch):
    page = _built(_window(), "speaking")
    words = _texts(page.doc)
    assert words[0] == "Mint speaks with Puck"
    assert "▶ Listen" in _titles(page.doc)
    assert {"Voice", "Replies", "Spoken replies", "Answer in", "Speaking style"} <= set(words)
    assert "Word-by-word captions" not in words and "Style" not in words
    prefs.set("settings_advanced", True)
    words = _texts(_built(_window(), "speaking").doc)
    assert "Style" in words and "Word-by-word captions" in words


def test_listen_says_what_it_does_in_the_heros_words(monkeypatch):
    started = []
    monkeypatch.setattr(voices, "preview", lambda voice, said, done: started.append(voice))
    win = _window()
    page = _built(win, "speaking")
    _press(win, next(b for b in _buttons(page.doc) if _plain(b.title()) == "▶ Listen"))
    assert started == ["Puck"]
    assert "Getting a sample of Puck…" in _texts(page.doc)


def test_shortcuts_are_a_compact_list_with_tiles_for_the_related_pages(monkeypatch):
    _apple(monkeypatch)
    win = _window()
    page = _built(win, "shortcuts")
    words = _texts(page.doc)
    assert {"Open or close the chat", "Hold to talk to Mint", "Dictate at the cursor (hold)", "More shortcuts"} <= set(words)
    assert "Open the clipboard" not in words
    tiles = {t.item["title"]: t for t in _tiles(page.doc)}
    assert {"File actions", "Dictation"} <= set(tiles)
    shown = []
    win.show = lambda key: shown.append(key)
    tiles["File actions"].on_click(tiles["File actions"])
    tiles["Dictation"].on_click(tiles["Dictation"])
    assert shown == ["files", "speech"]
    assert "shortcuts" in win._anchors


def test_apple_shortcuts_are_tiles_and_a_long_list_folds_into_more(monkeypatch):
    _apple(monkeypatch, theirs=[f"Shortcut {n}" for n in range(9)])
    built = _sheets(monkeypatch)
    win = _window()
    page = _built(win, "shortcuts")
    tiles = {t.item["title"]: t for t in _tiles(page.doc)}
    assert str(tiles["Mint Do Not Disturb"].chip.label.stringValue()) == "Added"
    assert str(tiles["Mint Image Playground"].chip.label.stringValue()) == "Add"
    words = _texts(page.doc)
    assert "Shortcut 4" in words and "Shortcut 5" not in words and "4 more shortcuts" in words
    more = next(b for b in _buttons(page.doc) if _plain(b.title()) == "Show"
                and "Shortcut" not in "".join(_texts(b.superview())).replace("4 more shortcuts", ""))
    _press(win, [b for b in _buttons(page.doc) if _plain(b.title()) == "Show"][-1])
    assert "Shortcut 8" in _texts(built[-1].doc) and more is not None
    prefs.set("settings_advanced", True)
    assert "Shortcut 8" in _texts(_built(_window(), "shortcuts").doc)


def test_files_hero_has_the_switches_and_the_kinds_are_behind_more(monkeypatch):
    built = _sheets(monkeypatch)
    win = _window()
    page = _built(win, "files")
    words = _texts(page.doc)
    assert words[0] == "File actions"
    assert {"AI actions", "Right-click menu in Finder", "Wheel", "Quick wheel", "Wheel shortcut",
            "Full card shortcut", "Which files, and Finder"} <= set(words)
    assert "Kinds of file" not in words and "PDFs" not in [b.title() for b in _buttons(page.doc)]
    assert _cards(page.doc)[0].layer().borderWidth() == 1.0
    _press(win, next(b for b in _buttons(page.doc) if _plain(b.title()) == "Show"))
    sheet = built[0]
    assert "PDFs" in [str(b.title()) for b in _buttons(sheet.doc)] and "Kinds of file" in _texts(sheet.doc)
    assert "Quick Action" in _texts(sheet.doc)


def test_a_kind_checkbox_still_saves_the_kinds(monkeypatch):
    built = _sheets(monkeypatch)
    win = _window()
    page = _built(win, "files")
    _press(win, next(b for b in _buttons(page.doc) if _plain(b.title()) == "Show"))
    sheet = built[0]
    box = next(b for b in _buttons(sheet.doc) if str(b.title()) == "PDFs")
    box.setState_(AppKit.NSControlStateValueOff)
    _press(sheet, box)
    assert "pdf" not in prefs.get("file_actions_kinds")


def test_brain_is_two_tinted_tiles_that_open_their_windows(monkeypatch):
    opened = []
    monkeypatch.setattr(brain_window, "open_window", lambda which: opened.append(which))
    page = _built(_window(), "brain")
    tiles = _tiles(page.doc)
    assert [t.item["title"] for t in tiles] == ["2 learned how-tos (1 reliable)", "3 facts, 1 fixed"]
    assert all(t.item["rgb"] and str(t.chip.label.stringValue()) == "See and edit" for t in tiles)
    for tile in tiles:
        tile.on_click(tile)
    assert opened == ["skills", "memory"]


def test_usage_hero_has_the_total_and_the_period_control(monkeypatch):
    rows = [{"model": "gemini-test", "requests": 3, "input": 900, "output": 100}]
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_usage", lambda self: {
        "rows": rows, "daily": [("2026-12-01", 5)] * 14, "claude_limits": {}, "claude_app_limits": {}})
    page = _built(_window(), "usage")
    words = _texts(page.doc)
    assert words[0] == "1,000 tokens today" and "Total" in words and "1,000" not in words[1:2]
    assert any(isinstance(v, AppKit.NSSegmentedControl) for v in _views(page.doc))
    assert "gemini-test" in words and "Last 14 days" in words


def test_usage_with_nothing_yet_still_shows_the_period_control():
    page = _built(_window(), "usage")
    assert _texts(page.doc)[0] == "Nothing used today yet"
    assert any(isinstance(v, AppKit.NSSegmentedControl) for v in _views(page.doc))
