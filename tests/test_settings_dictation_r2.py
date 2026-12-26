# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ Dictation, round 2 (6 Dec 2026): a recent-dictations tile with Copy near the top, See all -> a history
sheet, only the selected speech model on the page (Show other models -> a sheet), storage rows behind More."""
import inspect

import pytest

try:
    from mint.core import prefs
    from mint.ui import settings as settings_window
    from mint.ui import settings_sheets, settings_speech
    from mint.voice import fn_key
except ImportError:
    from mint import fn_key, prefs, settings_sheets, settings_speech, settings_window

AppKit = pytest.importorskip("AppKit")


def _model(i, installed=False, selected=False, role=""):
    return {"id": f"m{i}", "name": f"Model {i}", "blurb": "A model", "langs_label": "English", "size": 600_000_000,
            "errors": {"en": 5.0}, "speed": 20.0, "installed": installed, "selected": selected, "role": role,
            "job": None, "shared": False}


SPEECH = {"models": [_model(1, True, True), _model(2), _model(3), _model(4, True, role="vad"),
                     _model(5, role="speakers")],
          "engine_ok": True, "engine_now": "local", "local_ready": True, "loaded": "m1", "handy_words": [],
          "history": [{"at": 1_764_000_000.0 + i, "text": f"dictation number {i}", "seconds": 2.0, "engine": "gemini",
                       "audio": ""} for i in range(8, 0, -1)]}


@pytest.fixture
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    monkeypatch.setattr(prefs, "_listeners", [])
    settings_window._FACTS_CACHE.clear()
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: None)
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: None)
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_speech", lambda self: dict(SPEECH))
    monkeypatch.setitem(settings_speech._fn, "state", "")
    monkeypatch.setattr(fn_key, "current_usage", lambda: 0)       # fn is only for dictation: no "The fn key" card on top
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


def _window():
    win = settings_window.SettingsWindow({"audio_status": lambda: "ok"})
    win.target = settings_window._SettingsTarget.alloc().initWithOwner_(win)
    win.refresh = lambda keep_scroll=False: None
    return win


def _views(view, out=None):
    out = [] if out is None else out
    out.append(view)
    for sub in view.subviews():
        _views(sub, out)
    return out


def _texts(view):
    return [str(v.stringValue()) for v in _views(view) if isinstance(v, AppKit.NSTextField)]


def _buttons(view):
    return [v for v in _views(view) if isinstance(v, AppKit.NSButton) and not isinstance(v, AppKit.NSPopUpButton)
            and str(v.title())]


def _titled(view, title):
    return [b for b in _buttons(view) if str(b.title()).rstrip("….") == title]


def _build(win, facts=SPEECH, width=520):
    win.page_key = "speech"
    column = settings_window._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, width, 10))
    page = settings_window._Page(win, column, width)
    win._anchors = {}
    win._page_speech(page, facts)
    return page


def _top(view, ancestor):
    y, v = 0.0, view
    while v is not ancestor and v is not None:
        y += v.frame().origin.y
        v = v.superview()
    return y


def _capture_sheets(monkeypatch):
    opened = []
    real = settings_sheets.open_sheet
    monkeypatch.setattr(settings_sheets, "open_sheet", lambda w, title, build, *a, **k: opened.append(
        (title, real(w, title, build, present=False))) or opened[-1][1])
    return opened


def test_recent_tile_is_near_the_top_and_copy_uses_the_clipboard(fresh, theme, monkeypatch):
    copied = []
    monkeypatch.setattr(settings_speech, "_copy", copied.append)
    page = _build(_window())
    words = _texts(page.doc)
    assert words.index("Recent dictations") < words.index("Dictate key")
    for n in (8, 7, 6):
        assert f"dictation number {n}" in words
    assert "dictation number 5" not in words                     # three on the page
    copies = _titled(page.doc, "Copy")
    assert len(copies) == 3
    key = next(v for v in _views(page.doc) if isinstance(v, AppKit.NSTextField) and str(v.stringValue()) == "Dictate key")
    assert max(_top(b, page.doc) for b in copies) < _top(key, page.doc)   # near the top: above the first setting
    assert _top(copies[0], page.doc) < 250                        # (fonts differ between Macs: no tight bound)
    copies[0].performClick_(None)
    assert copied == ["dictation number 8"]
    assert str(copies[0].toolTip()) == "Copied"                   # a green check for a moment, not words
    assert copies[0].contentTintColor() == AppKit.NSColor.systemGreenColor()


def test_on_a_mac_just_set_up_the_fn_key_comes_first(fresh, monkeypatch):
    """macOS opens Emoji & Symbols on fn until it is told not to: that is said, with Fix it, above the recent dictations."""
    assert "The fn key" not in _texts(_build(_window()).doc)
    monkeypatch.setattr(fn_key, "current_usage", lambda: None)
    page = _build(_window())
    words = _texts(page.doc)
    assert words.index("The fn key") < words.index("Recent dictations") < words.index("Dictate key")
    fix = _titled(page.doc, "Fix it")
    assert len(fix) == 1 and _top(fix[0], page.doc) < _top(_titled(page.doc, "Copy")[0], page.doc)


def test_see_all_opens_the_full_history_with_copy_again_delete(fresh, theme, monkeypatch):
    opened = _capture_sheets(monkeypatch)
    copied = []
    monkeypatch.setattr(settings_speech, "_copy", copied.append)
    win = _window()
    page = _build(win)
    [b for b in _buttons(page.doc) if str(b.title()).startswith("See all")][0].performClick_(None)
    assert [t for t, _ in opened] == ["Dictation history"]
    sheet = opened[0][1]
    words = _texts(sheet.doc)
    for n in range(1, 9):
        assert f"dictation number {n}" in " ".join(words)
    assert len(_titled(sheet.doc, "Copy")) == 8 and len(_titled(sheet.doc, "Delete")) == 8
    _titled(sheet.doc, "Copy")[-1].performClick_(None)
    assert copied == ["dictation number 1"]
    assert "Clear history" in [t for t, _ in sheet.extra_buttons]


def test_delete_removes_the_row_from_the_facts(fresh, theme, monkeypatch):
    gone = []
    try:
        from mint.voice import dictation
    except ImportError:
        from mint import dictation
    monkeypatch.setattr(dictation, "forget", gone.append)
    monkeypatch.setattr(settings_speech, "_redraw", lambda *a, **k: None)
    monkeypatch.setattr(settings_speech.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    monkeypatch.setattr(settings_speech.threading, "Thread",                # (forget runs on a thread: here at once)
                        lambda target, **k: type("T", (), {"start": lambda self: target()})())
    win = _window()
    win._put_facts("speech", dict(SPEECH))
    settings_speech._delete(win, SPEECH["history"][0]["at"])
    assert gone == [SPEECH["history"][0]["at"]]
    ok, facts = win._facts("speech")
    assert ok and len(facts["history"]) == 7


def test_only_the_selected_model_is_on_the_page(fresh, theme, monkeypatch):
    opened = _capture_sheets(monkeypatch)
    page = _build(_window())
    words = _texts(page.doc)
    assert "Model 1  ✓ in use" in words
    assert "Model 2" not in words and "Model 3" not in words and "Model 4" not in words
    _titled(page.doc, "Show other models")[0].performClick_(None)
    assert [t for t, _ in opened] == ["Speech models"]
    sheet_words = _texts(opened[0][1].doc)
    assert "Model 2" in sheet_words and "Model 3" in sheet_words and "Model 1  ✓ in use" in sheet_words


def test_keep_recordings_and_speaker_labels_are_behind_more(fresh, theme, monkeypatch):
    opened = _capture_sheets(monkeypatch)
    page = _build(_window())
    words = _texts(page.doc)
    for hidden in ("Keep", "Keep the recordings", "Model 5", "Meeting transcripts"):
        assert hidden not in words
    _titled(page.doc, "Show")[0].performClick_(None)
    sheet_words = _texts(opened[0][1].doc)
    for shown in ("Keep", "Keep the recordings", "Model 5", "Meeting transcripts"):
        assert shown in sheet_words


def test_all_settings_shows_the_storage_rows_inline(fresh, theme):
    prefs.set("settings_advanced", True)
    words = _texts(_build(_window()).doc)
    assert "Keep the recordings" in words and "Meeting transcripts" in words


def test_empty_history_and_no_models_still_build(fresh, theme):
    empty = dict(SPEECH, models=[], history=[], engine_ok=False, engine_now="gemini")
    words = _texts(_build(_window(), empty).doc)
    assert "Recent dictations" in words and "Dictate key" in words


def test_no_wrapping_label_is_squeezed(fresh, theme):
    page = _build(_window())
    for v in _views(page.doc):
        if isinstance(v, AppKit.NSTextField) and str(v.stringValue()).strip() and v.frame().size.height > 24:
            assert v.frame().size.width >= settings_window.MIN_TEXT_W, str(v.stringValue())


def test_the_page_builder_makes_no_slow_calls():
    from_source = inspect.getsource(settings_speech.page) + inspect.getsource(settings_speech._recent_card) \
        + inspect.getsource(settings_speech._model_card)
    for call in ("subprocess.", "dictation.history(", "local_speech.status(", "open(", "json.load"):
        assert call not in from_source
