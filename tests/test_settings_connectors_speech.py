# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ Dictation and ▸ Connectors, redesigned (6 Dec 2026): both pages build in light and dark with realistic
facts, the rarely used groups are More… rows (a sheet) with All settings off and inline with it on, long lists show a
few rows and Show all N…, and no connector is listed twice."""
import pytest

try:
    from mint.core import prefs
    from mint.ui import settings as settings_window
    from mint.ui import settings_connectors, settings_sheets, settings_speech
    from mint.tools import hub
except ImportError:
    from mint import hub, prefs, settings_connectors, settings_sheets, settings_speech, settings_window

AppKit = pytest.importorskip("AppKit")


@pytest.fixture
def fresh_prefs(monkeypatch, tmp_path):
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    monkeypatch.setattr(prefs, "_listeners", [])
    settings_window._FACTS_CACHE.clear()
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: None)
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: None)
    yield prefs
    settings_window._FACTS_CACHE.clear()


@pytest.fixture(params=["light", "dark"])
def theme(request):
    app = AppKit.NSApplication.sharedApplication()
    before = app.appearance()
    app.setAppearance_(AppKit.NSAppearance.appearanceNamed_(
        AppKit.NSAppearanceNameAqua if request.param == "light" else AppKit.NSAppearanceNameDarkAqua))
    yield request.param
    app.setAppearance_(before)


@pytest.fixture(autouse=True)
def _facts_are_ours(monkeypatch):
    """A More… sheet reads the page's newest facts again: ours, never this Mac's models or apps."""
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_speech", lambda self: dict(SPEECH))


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
    """Button titles without their trailing dots (the window drops them: "Show…" is "Show")."""
    return [str(v.title()).rstrip("….") for v in _views(view) if isinstance(v, AppKit.NSButton)
            and not isinstance(v, AppKit.NSPopUpButton)]


def _build(win, key, facts):
    win.page_key = key
    page = settings_window._Page(win, _column(), 520)
    win._anchors = {}
    getattr(win, f"_page_{key}")(page, facts)
    return page


# --- Dictation ----------------------------------------------------------------------------------------------------

def _model(i, installed=False, selected=False, role=""):
    return {"id": f"m{i}", "name": f"Model {i}", "blurb": "A model", "langs_label": "English", "size": 600_000_000,
            "errors": {"en": 5.0}, "speed": 20.0, "installed": installed, "selected": selected, "role": role,
            "job": None, "shared": False}


SPEECH = {"models": [_model(1, True, True), _model(2), _model(3), _model(4, True, role="vad"),
                     _model(5, role="speakers")],
          "engine_ok": True, "engine_now": "local", "local_ready": True, "loaded": "m1", "handy_words": ["Brightlane"],
          "history": [{"at": 1_764_000_000.0 + i, "text": f"dictation number {i}", "seconds": 2.0, "engine": "gemini"}
                      for i in range(4)]}


def test_dictation_page_leads_with_the_common_things_and_hides_the_rest(fresh_prefs, theme):
    win = _window()
    doc = _build(win, "speech", SPEECH).doc
    words, buttons = _texts(doc), _buttons(doc)
    for wanted in ("Recent dictations", "Dictate key", "Language you speak", "Names, product words, jargon"):
        assert wanted in words
    assert words.index("Recent dictations") < words.index("Dictate key") < words.index("Names, product words, jargon")
    # one speech model, and the rarely used rows are one More row with a button
    assert "Model 1  ✓ in use" in words and "Model 2" not in words
    assert "Storage and more" in words
    assert "Meeting transcripts" not in words and "Keep the recordings" not in words
    assert "Show other models" in buttons and buttons.count("Show") == 1


def test_dictation_more_rows_open_sheets_with_the_hidden_rows(fresh_prefs, theme):
    win = _window()
    page = _build(win, "speech", SPEECH)
    opened = []
    real = settings_sheets.open_sheet
    settings_sheets.open_sheet = lambda w, title, build, *a, **k: opened.append(
        (title, real(w, title, build, present=False)))
    try:
        for name in ("Show other models", "Show"):
            for button in [v for v in _views(page.doc) if isinstance(v, AppKit.NSButton)
                           and str(v.title()).rstrip("….") == name]:
                button.performClick_(None)
    finally:
        settings_sheets.open_sheet = real
    assert [t for t, _ in opened] == ["Speech models", "Storage and more"]
    sheet_words = {t: _texts(s.doc) for t, s in opened}
    assert "Model 2" in sheet_words["Speech models"] and "Model 1  ✓ in use" in sheet_words["Speech models"]
    assert "Meeting transcripts" in sheet_words["Storage and more"] and "Model 4" in sheet_words["Storage and more"]
    assert "Keep the recordings" in sheet_words["Storage and more"]


def test_dictation_all_settings_shows_everything_inline(fresh_prefs, theme):
    prefs.set("settings_advanced", True)
    win = _window()
    doc = _build(win, "speech", SPEECH).doc
    words = _texts(doc)
    for wanted in ("Meeting transcripts", "Keep the recordings", "Model 4"):
        assert wanted in words
    assert "Show" not in _buttons(doc)


def test_dictation_without_history_or_models_still_builds(fresh_prefs, theme):
    win = _window()
    empty = dict(SPEECH, models=[], history=[], handy_words=[], engine_ok=False, engine_now="gemini")
    assert "Dictate key" in _texts(_build(win, "speech", empty).doc)


# --- Connectors ---------------------------------------------------------------------------------------------------

def _app(name, state, **extra):
    row = {"id": name.lower().replace(" ", "-"), "name": name, "state": state, "category": "x", "what": f"Use {name}",
           "how": "", "how_words": "with a one-time OK", "kind": "app", "detail": "Ready" if state == "connected"
           else "", "action": "" if state == "connected" else "connect", "button": "Set up", "installed": True,
           "bundle_id": "", "path": "", "slug": "", "color": (0.3, 0.5, 0.7), "common": 1, "extra": False,
           "browser_ok": False, "aliases": []}
    row.update(extra)
    return row


def _facts(n_ready=8):
    services = list(hub.services())[:n_ready]
    real = [{"service": s, "status": "connected" if i == 0 else "off", "state": {}} for i, s in enumerate(services)]
    first = services[0].name if services else "Linear"
    groups = {
        "connected": [_app(f"Connected App {i}", "connected") for i in range(7)],
        "on_mac": [_app(f"Mac App {i}", "ready") for i in range(9)] + [_app(first, "ready")],
        "suggested": [_app(f"Suggested {i}", "get", button="Get it") for i in range(6)] + [_app(first, "get")],
        "accounts": [_app("iCloud", "setup", detail="Not set up"), _app("Telegram", "setup", id="telegram")],
        "get": [], "browser": [], "more_on_mac": []}
    return {"snap": {"custom": [{"id": "things", "name": "Things", "detail": "3 actions", "enables": "Add to-dos",
                                 "actions": ["add", "list"], "slug": ""}]}, "groups": groups, "real": real}


def test_connectors_page_is_short_with_show_all_rows(fresh_prefs, theme):
    win = _window()
    doc = _build(win, "connectors", _facts()).doc
    words, buttons = _texts(doc), _buttons(doc)
    assert "Add a connector" in buttons                          # the hero's one button; the long list is behind it
    assert words.index("Connected") < words.index("On this Mac") < words.index("Make your own")
    for title in ("Connected App 0", "Connected App 6", "Mac App 0", "Mac App 3"):
        assert title in words                                    # tiles: what works, then installed apps
    for hidden in ("Mac App 4", "Mac App 8", "Suggested 0", "iCloud"):
        assert hidden not in words                               # the rest is in the Add a connector picker
    assert not any("Suggested" in w for w in words)
    # the rarely used actions are a More… row
    assert "Teach Mint an app's actions" in words and "Plan it" not in buttons and "Open" in buttons


def test_connectors_picker_opens_the_rest_in_a_sheet(fresh_prefs, theme, monkeypatch):
    data = _facts()                                              # (the sheet reads the page's facts again: ours)
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_connectors", lambda self: data)
    win = _window()
    page = _build(win, "connectors", data)
    opened = []
    real = settings_sheets.open_sheet
    settings_sheets.open_sheet = lambda w, title, build, *a, **k: opened.append(
        (title, real(w, title, build, present=False)))
    try:
        for button in [v for v in _views(page.doc) if isinstance(v, AppKit.NSButton)
                       and str(v.title()).startswith("Add a connector")]:
            button.performClick_(None)
    finally:
        settings_sheets.open_sheet = real
    assert [t for t, _ in opened] == ["Add a connector"]
    words = set(_texts(dict(opened)["Add a connector"].doc))
    assert {"Mac App 4", "Mac App 8", "Suggested 0", "Suggested 5", "iCloud"} <= words
    assert not words & {f"Connected App {i}" for i in range(7)}   # those are tiles on the page


def test_connectors_all_settings_builds_the_make_your_own_rows_inline(fresh_prefs, theme):
    prefs.set("settings_advanced", True)
    win = _window()
    doc = _build(win, "connectors", _facts()).doc
    buttons = _buttons(doc)
    assert "Plan it" in buttons and "Create" in buttons and "Things" in _texts(doc)


def test_no_connector_is_listed_twice(fresh_prefs, theme):
    facts = _facts()
    win = _window()
    doc = _build(win, "connectors", facts).doc
    # every app and every data connector once, whichever section it is in; names shown on the page only
    names = [w for w in _texts(doc) if any(w == r["name"] for r in facts["groups"]["on_mac"] + facts["groups"][
        "suggested"] + facts["groups"]["connected"] + facts["groups"]["accounts"])]
    assert len(names) == len(set(names))
    first = facts["real"][0]["service"].name
    assert _texts(doc).count(first) == 1                       # the data connector, not its app twin
    assert "Telegram" not in _texts(doc)                       # that one lives on Accounts


def test_connectors_page_without_any_apps_builds(fresh_prefs, theme):
    win = _window()
    doc = _build(win, "connectors", {"snap": {"custom": []}, "groups": {}, "real": []}).doc
    assert "Add a connector" in _buttons(doc) and "Nothing connected yet" in _texts(doc)
