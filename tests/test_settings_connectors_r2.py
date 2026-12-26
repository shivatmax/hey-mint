# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ Connectors, round 2 (6 Dec 2026): what works first as coloured tiles with chips (Ready / Needs setup / Not
tested), everything else behind one "Add a connector…" button (a searchable picker sheet), no "Suggested for you",
every row described with its own app (never Brave as "Google Chrome is installed"), Make your own as tiles."""
import inspect

import pytest

try:
    from mint.core import prefs
    from mint.tools import app_library, connectors, hub
    from mint.ui import settings as settings_window
    from mint.ui import settings_connectors, settings_sheets
except ImportError:
    from mint import app_library, connectors, hub, prefs, settings_connectors, settings_sheets, settings_window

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


def _window(facts=None, monkeypatch=None):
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


def _titles(view):
    return [str(v.title()).rstrip("….") for v in _views(view) if isinstance(v, AppKit.NSButton)
            and not isinstance(v, AppKit.NSPopUpButton)]


def _tiles(view):
    return [v for v in _views(view) if isinstance(v, settings_window._SettingsTile)]


def _tile(view, title):
    return next(t for t in _tiles(view) if t.item["title"] == title)


def _build(win, facts, width=520):
    win.page_key = "connectors"
    page = settings_window._Page(win, settings_window._SettingsFlipped.alloc().initWithFrame_(
        AppKit.NSMakeRect(0, 0, 560, 10)), width)
    win._anchors = {}
    win._page_connectors(page, facts)
    return page


def _app(name, state, **extra):
    row = {"id": name.lower().replace(" ", "-"), "name": name, "state": state, "category": "x", "what": f"Use {name}",
           "how": "", "how_words": "with a one-time OK", "kind": "app", "detail": "Ready" if state == "connected"
           else "", "action": "" if state == "connected" else "connect", "button": "Set up", "installed": True,
           "bundle_id": "", "path": "", "slug": "", "color": (0.3, 0.5, 0.7), "common": 1, "extra": False,
           "browser_ok": False, "aliases": [], "connector": ""}
    row.update(extra)
    return row


def _service(name):
    return next(s for s in hub.services() if s.name == name)


def _facts(failed=None):
    linear, slack, notion = _service("Linear"), _service("Slack"), _service("Notion")
    real = [{"service": linear, "status": "connected", "state": {}},
            {"service": slack, "status": "failing", "state": {"last_error": "token expired"}},
            {"service": notion, "status": "off", "state": {}}]
    chrome = _app("Google Chrome", "ready", id="chrome", connector="chrome", bundle_id="com.google.Chrome",
                  what="Browses, clicks and fills in pages for you.", how_words="Built into Mint", detail="Ready")
    brave = _app("Brave", "ready", id="brave", connector="chrome", bundle_id="com.brave.Browser",
                 what="Browses, clicks and fills in pages for you.", how_words="Built into Mint")
    groups = {
        "connected": [_app("Claude", "connected"), _app("Keynote", "connected")],
        "on_mac": [chrome, brave, _app("Pages", "ready")],
        "suggested": [_app("Zoom", "get", button="Get it", common=1)],
        "accounts": [_app("iCloud", "setup", detail="Not set up")],
        "get": [], "browser": [], "more_on_mac": []}
    return {"snap": {"custom": [{"id": "whatsapp", "name": "WhatsApp", "detail": "3 actions · tested ✓",
                                 "enables": "Send and read WhatsApp messages from the desktop app. It opens the chat "
                                            "and types it for you.", "actions": ["open", "send", "read"],
                                 "tested": {"ok": True, "at": "2026-12-01"}, "slug": ""}]},
            "groups": groups, "real": real, "failed": failed or {}}


@pytest.fixture
def facts(monkeypatch):
    data = _facts()
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_connectors", lambda self: data)
    return data


def _capture(monkeypatch):
    opened = {}
    real = settings_sheets.open_sheet
    monkeypatch.setattr(settings_sheets, "open_sheet",
                        lambda w, title, build, *a, **k: opened.setdefault(title, real(w, title, build,
                                                                                     present=False)))
    return opened


def test_connected_come_first_as_tiles_with_chips(fresh_prefs, theme, facts):
    page = _build(_window(), facts)
    doc, words = page.doc, _texts(page.doc)
    assert "Connected" in words and "Add a connector" in _titles(doc)
    assert words.index("Connected") < words.index("On this Mac") < words.index("Make your own")
    chips = {t.item["title"]: t.item["chip"] for t in _tiles(doc)}
    assert chips["Linear"] == ("Ready", "ok") and chips["Claude"] == ("Ready", "ok")
    assert chips["Slack"] == ("Needs setup", "warn")
    assert chips["Brave"] == ("Not tested", "off")
    assert any(w.startswith("3 connected") and "1 needs setup" in w for w in words)
    # a connector that is not connected is not on the page: it is behind the button
    assert "Notion" not in words and "Zoom" not in words and "iCloud" not in words


def test_no_suggested_for_you(fresh_prefs, theme, facts):
    assert not any("Suggested" in w for w in _texts(_build(_window(), facts).doc))
    assert not any("Show all" in t and "Suggested" in t for t in _titles(_build(_window(), facts).doc))


def test_add_a_connector_opens_a_searchable_picker(fresh_prefs, theme, facts, monkeypatch):
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    win = _window()
    page = _build(win, facts)
    opened = _capture(monkeypatch)
    next(b for b in _views(page.doc) if isinstance(b, AppKit.NSButton)
         and str(b.title()).rstrip("….") == "Add a connector").performClick_(None)
    sheet = opened["Add a connector"]
    words = _texts(sheet.doc)
    for wanted in ("Notion", "Zoom", "iCloud"):
        assert wanted in words
    assert "Linear" not in words                              # connected ones are tiles, not in the picker
    field = next(v for v in _views(sheet.doc) if isinstance(v, AppKit.NSSearchField))
    field.setStringValue_("not")
    sheet._changed(field)                                     # typing: the sheet rebuilds around the same field
    words = _texts(sheet.doc)
    assert "Notion" in words and "Zoom" not in words and "iCloud" not in words
    assert next(v for v in _views(sheet.doc) if isinstance(v, AppKit.NSSearchField)) is field
    field.setStringValue_("zzzz")
    sheet._changed(field)
    assert any("Nothing in the list" in w for w in _texts(sheet.doc)) and "Find it online" in _titles(sheet.doc)


def test_typing_lin_leaves_linear(fresh_prefs, theme, facts, monkeypatch):
    facts["real"][0]["status"] = "off"                        # Linear is not connected: it is in the picker
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    win = _window()
    page = _build(win, facts)
    opened = _capture(monkeypatch)
    next(b for b in _views(page.doc) if isinstance(b, AppKit.NSButton)
         and str(b.title()).rstrip("….") == "Add a connector").performClick_(None)
    sheet = opened["Add a connector"]
    assert {"Linear", "Notion"} <= set(_texts(sheet.doc))
    field = next(v for v in _views(sheet.doc) if isinstance(v, AppKit.NSSearchField))
    field.setStringValue_("lin")
    sheet._changed(field)
    words = _texts(sheet.doc)
    assert "Linear" in words and "Notion" not in words and "Zoom" not in words


def _details(facts, monkeypatch, title):
    win = _window()
    page = _build(win, facts)
    opened = _capture(monkeypatch)
    _tile(page.doc, title).on_click(None)
    return opened[title]


def test_brave_never_mentions_chrome(fresh_prefs, theme, facts, monkeypatch):
    page = _build(_window(), facts)
    brave = _tile(page.doc, "Brave")
    assert "Chrome" not in " ".join([brave.item["title"], brave.item["sub"], brave.item["chip"][0],
                                     brave.item.get("tooltip") or ""])
    sheet = _details(facts, monkeypatch, "Brave")
    assert not any("Chrome" in w for w in _texts(sheet.doc)), _texts(sheet.doc)
    assert "Test" in _titles(sheet.doc)                       # its own check, not the connector's first app


def test_a_failed_check_of_brave_names_only_brave(fresh_prefs, theme, monkeypatch):
    data = _facts(failed={"brave": "✗ Brave: Checked: Google Chrome is installed (Connected - Google Chrome + Brave)"})
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_connectors", lambda self: data)
    page = _build(_window(), data)
    tip = _tile(page.doc, "Brave").item["tooltip"]
    assert "Chrome" not in tip and "Brave" in tip
    assert _tile(page.doc, "Brave").item["chip"] == ("Needs setup", "warn")


def test_set_up_on_brave_checks_brave_itself(fresh_prefs, facts, monkeypatch):
    calls = []
    monkeypatch.setattr(app_library, "check", lambda app_id: calls.append(("check", app_id)) or "✓ Brave works.")
    monkeypatch.setattr(app_library, "connect", lambda *a, **k: calls.append(("connect",) + a) or "Chrome")
    monkeypatch.setattr(settings_connectors.threading.Thread, "start", lambda self: self.run())
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    monkeypatch.setattr(settings_connectors, "_scroll_view", lambda win: None)
    win = _window()
    page = _build(win, facts)
    item = win._connectors_ui["model"]["by_id"]["brave"]
    assert [b[0] for b in item["buttons"]] == ["Test"]
    item["buttons"][0][2]()
    assert calls == [("check", "brave")]


def test_make_your_own_is_a_tile_with_a_one_line_summary(fresh_prefs, theme, facts):
    page = _build(_window(), facts)
    tile = _tile(page.doc, "WhatsApp")
    assert tile.item["chip"] == ("3 actions · tested", "ok")
    assert "\n" not in tile.item["sub"] and len(tile.item["sub"]) <= 151 and tile.item["sub"].startswith("Send and read")
    labels = [v for v in _views(tile) if isinstance(v, AppKit.NSTextField)]
    assert all(v.maximumNumberOfLines() != 0 for v in labels)   # nothing wraps into a narrow column
    sheet_words = _texts(_details_for_custom(facts))
    assert any("Actions: open, send, read" in w for w in sheet_words)


def _details_for_custom(facts):
    win = _window()
    page = _build(win, facts)
    opened = {}
    real = settings_sheets.open_sheet
    settings_sheets.open_sheet = lambda w, title, build, *a, **k: opened.setdefault(
        title, real(w, title, build, present=False))
    try:
        _tile(page.doc, "WhatsApp").on_click(None)
    finally:
        settings_sheets.open_sheet = real
    return opened["WhatsApp"].doc


def test_no_wrapping_label_is_narrower_than_the_minimum(fresh_prefs, theme, facts):
    doc = _build(_window(), facts).doc
    narrow = [(str(v.stringValue())[:30], v.frame().size.width) for v in _views(doc)
              if isinstance(v, AppKit.NSTextField) and not v.isEditable() and v.maximumNumberOfLines() == 0
              and v.superview() is not None and str(v.stringValue()).strip()
              and v.frame().size.width < settings_window.MIN_TEXT_W - 1]
    assert not narrow, narrow


def test_the_page_builds_without_any_connectors(fresh_prefs, theme, monkeypatch):
    empty = {"snap": {"custom": []}, "groups": {}, "real": [], "failed": {}}
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_connectors", lambda self: empty)
    words = _texts(_build(_window(), empty).doc)
    assert "Nothing connected yet" in words and "Make your own" in words


def test_the_builder_does_no_slow_calls():
    source = inspect.getsource(settings_connectors.page)
    lines, body, nested = source.splitlines(), [], None
    indent = len(lines[0]) - len(lines[0].lstrip())
    for line in lines[1:]:
        depth = len(line) - len(line.lstrip())
        if nested is not None and line.strip() and depth <= nested:
            nested = None
        if nested is None and line.lstrip().startswith("def ") and depth > indent:
            nested = depth
            continue
        if nested is None:
            body.append(line)
    text = "\n".join(body)
    for slow in ("subprocess.", "connectors.snapshot(", "app_library.all_rows(", "hub.status(", "hub.state(",
                 "installed_apps(", "check_basics(", "urllib", "requests."):
        assert slow not in text, slow
    assert "failed" in inspect.getsource(settings_connectors.facts)     # per-row check results come from facts()


def test_clean_drops_other_apps_and_shared_status():
    brave = {"name": "Brave"}
    assert "Chrome" not in settings_connectors._clean(
        brave, "Checked: Google Chrome is installed (Connected - Google Chrome + Brave).")
    assert settings_connectors._clean(brave, "✓ Brave works: Brave is installed (Connected - Brave).") == \
        "✓ Brave works: Brave is installed."
    assert "Chrome" in settings_connectors._clean({"name": "Google Chrome"}, "Google Chrome is installed")
    assert connectors.BY_ID["chrome"].bundles                                   # (the shared connector is real)


def _quiet_window():
    """A window whose page never starts the background app scan (deep_refresh): it counts as already running."""
    win = _window()
    win._connectors_ui = {"desc": "", "plan": None, "status": "", "msgs": {}, "deep_at": 0.0, "deep_busy": True,
                          "all": False, "planning": False, "creating": False}
    return win


def test_composio_is_optional_and_says_where_sign_ins_live(fresh_prefs, theme, monkeypatch):
    import threading
    before = set(threading.enumerate())
    for has_key, button in ((False, "Add your key"), (True, "Add an app")):
        data = {"snap": {"custom": []}, "groups": {}, "real": [], "failed": {}, "composio_key": has_key}
        monkeypatch.setattr(settings_window.SettingsWindow, "_facts_connectors", lambda self, d=data: d)
        page = _build(_quiet_window(), data)
        words, titles = " ".join(_texts(page.doc)), _titles(page.doc)
        assert "Composio (optional)" in words and "Composio's cloud" in words
        assert "Mail, Calendar, Notes, Reminders, Messages and Finder always stay on your Mac" in words
        assert button in titles and ("Remove key" in titles) == has_key
    new = [t for t in threading.enumerate() if t not in before and t.name.startswith("settings-")]
    assert new == []                                                   # no background scan from this test
