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

PAGES = ("general", "voice", "speaking", "looks", "shortcuts", "files", "accounts", "storage", "meetings", "help",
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


@pytest.mark.parametrize("advanced", [False, True])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_every_cleaned_page_builds(monkeypatch, theme, advanced):
    prefs.set("settings_advanced", advanced)
    app = AppKit.NSApplication.sharedApplication()
    before = app.appearance()
    app.setAppearance_(AppKit.NSAppearance.appearanceNamed_(
        AppKit.NSAppearanceNameAqua if theme == "light" else AppKit.NSAppearanceNameDarkAqua))
    try:
        for key in PAGES:
            words = _texts(_built(_window(), key).doc)
            assert not [w for w in words if w.startswith("This page couldn't load")], key
    finally:
        app.setAppearance_(before)


def test_more_pages_are_in_the_essentials_switch():
    for key in ("general", "voice", "speaking", "looks", "shortcuts", "files", "accounts", "meetings", "help"):
        assert key in settings_window.ADVANCED_PAGES


def test_general_has_no_duplicate_advanced_switch_and_one_closing_card():
    words = _texts(_built(_window(), "general").doc)
    assert "Show advanced settings" not in words and "Settings window" not in words
    assert "More behaviour options" in words and "Ask before deleting or changing" not in words
    assert "Getting to know Mint" in words and "Quit Mint" in words and "Restart Mint" in words
    assert "Behaviour" in words and "Assistant" in words


def test_general_more_row_opens_the_technical_rows_in_a_sheet(monkeypatch):
    built = _sheets(monkeypatch)
    win = _window()
    page = _built(win, "general")
    row = next(b for b in _buttons(page.doc) if _plain(b.title()) == "Show")
    _press(win, row)
    assert built and "Ask before deleting or changing" in _texts(built[0].doc)
    assert "Visible in screen sharing" in _texts(built[0].doc)


def test_more_rows_are_inline_with_all_settings():
    prefs.set("settings_advanced", True)
    words = _texts(_built(_window(), "general").doc)
    assert "Ask before deleting or changing" in words and "Visible in screen sharing" in words
    assert "More behaviour options" not in words
    looks = _texts(_built(_window(), "looks").doc)
    assert "Face on the orb" in looks and "Words in the notch" in looks and "Hear them" in looks
    assert "Face and animation" not in looks


def test_looks_groups_view_and_sounds():
    words = _texts(_built(_window(), "looks").doc)
    assert "View" in words and "Sounds" in words and "Little sounds" in words and "Volume" in words
    for more in ("Face and animation", "Notch parts", "Which sounds"):
        assert more in words
    for rare in ("Face on the orb", "Words in the notch", "Hear them", "Expressions during conversation"):
        assert rare not in words
    assert "Open the full notch after" not in words                # only in notch mode
    prefs.set("notch_mode", True)
    assert "Open the full notch after" in _texts(_built(_window(), "looks").doc)


def test_voice_keeps_the_basics_and_folds_the_technical_rows():
    words = _texts(_built(_window(), "voice").doc)
    for basic in ("Microphone test", "Your voice", "Wake word", "Microphone and speaker", "Calls and meetings",
                  "During calls", "Sensitivity", "Voice lock"):
        assert basic in words, basic
    for rare in ("Echo cancellation", "Voice lock strictness", "Ignore talk meant for others", "New wake phrase"):
        assert rare not in words, rare
    for more in ("More voice lock options", "Your own wake phrase", "More microphone options", "Other call apps"):
        assert more in words, more
    prefs.set("settings_advanced", True)
    words = _texts(_built(_window(), "voice").doc)
    assert "Echo cancellation" in words and "New wake phrase" in words and "Voice lock strictness" in words


def test_speaking_groups_voice_language_and_replies():
    words = _texts(_built(_window(), "speaking").doc)
    assert {"Voice", "Replies", "Speaking style", "Answer in", "Spoken replies"} <= set(words)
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
    assert {"On or off", "Works on", "Wheel", "AI actions", "Wheel shortcut", "Full card shortcut",
            "Finder details"} <= set(files)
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


def test_accounts_telegram_and_email_are_one_row_each_and_open_sheets(monkeypatch):
    built = _sheets(monkeypatch)
    win = _window()
    page = _built(win, "accounts")
    words = _texts(page.doc)
    assert "Control Mint from anywhere" in words
    assert "Telegram remote control" not in words and "Email control" not in words        # their cards are sheets
    assert any(w.startswith("Not set up.") and "Telegram" in w for w in words)
    set_up = [b for b in _buttons(page.doc) if _plain(b.title()) == "Set up"]
    assert len(set_up) >= 2
    for button in set_up:
        _press(win, button)
    sheets = {s.title: s for s in built}
    assert "Telegram remote control" in _texts(sheets["Telegram"].doc)
    assert "Email control" in _texts(sheets["Email control"].doc)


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


def test_meetings_are_grouped():
    page = _built(_window(), "meetings")
    words = _texts(page.doc)
    assert {"Taking notes", "During and after the call", "Recording details"} <= set(words)
    assert "Offer to take notes on calls" in words and "Record meetings automatically" in words
    assert "Suggest actions during the call" in words and "Brief me before meetings" in words
    for rare in ("Stop recording after the call ends", "Keep the recording", "Keep meetings for", "Recognise voices",
                 "Transcribe with"):
        assert rare not in words, rare
    win = _window()
    _built(win, "meetings")
    assert "meetings" in win._anchors
    prefs.set("settings_advanced", True)
    words = _texts(_built(_window(), "meetings").doc)
    for rare in ("Stop recording after the call ends", "Keep the recording", "Keep meetings for", "Recognise voices",
                 "Transcribe with"):
        assert rare in words, rare


def test_storage_merges_clipboard_and_privacy():
    words = _texts(_built(_window(), "storage").doc)
    assert "Clipboard and privacy" in words and "Clipboard" not in words and "Privacy" not in words
    assert "Activity timeline" in words and "Screenshots go to" in words


def test_help_keeps_editable_files_in_the_advanced_sheet():
    """Raw files are never rows on the page - not even with All settings on (6 Dec: users took them for broken)."""
    for advanced in (False, True):
        prefs.set("settings_advanced", advanced)
        words = _texts(_built(_window(), "help").doc)
        assert "Advanced" in words and "Edit settings as text" not in words and "What Mint did" not in words


def test_pages_stay_quick(monkeypatch):
    started = time.monotonic()
    for key in PAGES:
        _built(_window(), key)
    assert time.monotonic() - started < 20
