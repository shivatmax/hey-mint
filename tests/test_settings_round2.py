# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings round 2 (6 Dec): words never squeezed into a narrow column, colour (tinted sections, a hero card on the
key pages), one Connect per thing - Mint's own plans (Subscriptions) apart from the user's own coding apps - and
Essentials that is truly shorter than All settings."""
import pytest

from test_settings_redesign import (CODING, CODY_FACTS, MODELS, PLANS_SIGNED_IN, PLANS_SIGNED_OUT, _built, _buttons,
                                    _fake_facts, _plain, _texts, _views, _window, agy, fresh_prefs,  # noqa: F401
                                    prefs, settings_models, settings_window)

AppKit = pytest.importorskip("AppKit")
PAGES = [k for k, _, _ in settings_window.PAGES if k not in ("connectors", "speech", "shortcuts", "speaking")]


def _cards(doc):
    return [v for v in _views(doc) if isinstance(v, settings_window._SettingsFlipped) and v.layer() is not None
            and abs(v.layer().cornerRadius() - 10) < 0.01]


def _wrapped_labels(doc):
    """Wrapping labels (a row's words or hint) that sit straight in a card."""
    out = []
    for card in _cards(doc):
        for label in card.subviews():
            if isinstance(label, AppKit.NSTextField) and not label.isEditable() and label.maximumNumberOfLines() == 0 \
                    and str(label.stringValue()).strip():
                out.append(label)
    return out


@pytest.mark.parametrize("advanced", [False, True])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_no_row_squeezes_its_words_into_a_narrow_column(fresh_prefs, monkeypatch, agy, theme, advanced):
    _fake_facts(monkeypatch)
    prefs.set("settings_advanced", advanced)
    app = AppKit.NSApplication.sharedApplication()
    before = app.appearance()
    app.setAppearance_(AppKit.NSAppearance.appearanceNamed_(
        AppKit.NSAppearanceNameAqua if theme == "light" else AppKit.NSAppearanceNameDarkAqua))
    narrow = []
    try:
        for key in PAGES:
            doc = _built(_window(), key, width=540).doc
            words = _texts(doc)
            assert not any(w.startswith("This page couldn't load") for w in words), (key, words[:5])
            for label in _wrapped_labels(doc):
                if label.frame().size.width < settings_window.MIN_TEXT_W - 1:
                    narrow.append((key, str(label.stringValue())[:40], round(label.frame().size.width)))
    finally:
        app.setAppearance_(before)
    assert not narrow, narrow


def test_a_row_with_wide_controls_puts_them_on_their_own_line(fresh_prefs):
    win = _window()
    page = settings_window._Page(win, settings_window._SettingsFlipped.alloc().initWithFrame_(
        AppKit.NSMakeRect(0, 0, 500, 10)), 480)
    page.section()
    made = win._row_buttons(page, "A row with long words in it", [("A very wide button", 200, lambda: None),
                                                                 ("Another wide one", 180, lambda: None)],
                            hint="Some words that would otherwise wrap into a column a few letters wide.")
    card = page.card
    page.end()
    label = next(v for v in card.subviews() if isinstance(v, AppKit.NSTextField)
                 and str(v.stringValue()).startswith("Some words"))
    assert label.frame().size.width >= settings_window.MIN_TEXT_W
    for button in made:                                   # the buttons sit under the words, inside the card
        assert button.frame().origin.y >= label.frame().origin.y + label.frame().size.height - 1
        assert button.frame().origin.y + button.frame().size.height <= card.frame().size.height


# --- one Connect per thing -------------------------------------------------------------------------------------

def _models(monkeypatch, plans, coding):
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_models", lambda self: dict(MODELS))
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_plans", lambda self: {**CODY_FACTS, **plans})
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_coding", lambda self: dict(coding))
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: None)
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: None)
    return _built(_window(), "models")


def _row_title_of(button):
    """The title of the row a button sits in (the first non-wrapping label left of it, on its line or above)."""
    card = button.superview()
    labels = [v for v in card.subviews() if isinstance(v, AppKit.NSTextField) and v.maximumNumberOfLines() == 1
              and v.frame().origin.x < button.frame().origin.x
              and v.frame().origin.y <= button.frame().origin.y + button.frame().size.height]
    labels.sort(key=lambda v: v.frame().origin.y)
    return str(labels[-1].stringValue()) if labels else ""


@pytest.mark.parametrize("plans", [PLANS_SIGNED_OUT, PLANS_SIGNED_IN], ids=["signed-out", "signed-in"])
@pytest.mark.parametrize("mcp", [{}, {"claude": False, "codex": False}, {"claude": True, "codex": True}])
def test_one_connect_control_per_plan_and_per_coding_app(fresh_prefs, monkeypatch, agy, plans, mcp):
    coding = dict(CODING, hooks=True, mcp=mcp)
    doc = _models(monkeypatch, plans, coding).doc
    owners = {}
    for button in _buttons(doc):
        title = _plain(button.title())
        if title in ("Connect", "Disconnect") or title.startswith(("Connect ", "Disconnect ")):
            owners.setdefault(_row_title_of(button), []).append(title)
    assert all(len(v) == 1 for v in owners.values()), owners
    words = _texts(doc)
    assert "Let them ask Mint" not in words
    assert words.count("Claude Code") == 1 and words.count("Codex") == 1
    assert {"Claude plan", "ChatGPT plan", "Google AI Pro plan", "Claude Code", "Codex"} <= set(owners) | {"Codex"} | (
        set(settings_models.PLAN_NAMES.values()) if plans is PLANS_SIGNED_IN else set())        # (connected: Details)


def test_plans_and_coding_apps_are_two_groups_in_two_colours(fresh_prefs, monkeypatch, agy):
    doc = _models(monkeypatch, PLANS_SIGNED_OUT, dict(CODING, hooks=False)).doc
    words = _texts(doc)
    assert words.index("Your own plan") < words.index("Your coding apps")
    assert settings_window.PLANS_TINT != settings_window.APPS_TINT


def test_the_ai_page_opens_with_what_mint_runs_on(fresh_prefs, monkeypatch, agy):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza" + "x" * 30)
    prefs.set("brain", "claude")
    doc = _models(monkeypatch, PLANS_SIGNED_IN, CODING).doc
    words = _texts(doc)
    assert words[0] == "What Mint runs on" and words.index("In use") < words.index("This Mac"), words[:8]


# --- one choice on top: Gemini or this Mac ------------------------------------------------------------------------

KEY = "AIza" + "x" * 30


def _local(**more):
    brain = {"id": "a", "name": "Small one", "size": 1, "blurb": "Quick.", "gb": 1.5, "mac": 8, "installed": True, "selected": True, "suits": True, "job": {}}
    return {"supported": True, "here": False, "ready": True, "memory": 8, "voice": "", "web": "", "brains": [brain],
            "setup": {"missing": [], "state": "", "done": 0, "total": 0, "error": ""},
            "natural": {"ready": False, "size": 1, "job": {}, "partial": 0}, **more}


MISSING = {"missing": ["The brain"], "state": "", "done": 0, "total": 2e9, "error": ""}


@pytest.fixture
def ai_page(fresh_prefs, monkeypatch, agy):
    """build(local facts) -> (window, facts, page); a click's rebuild is not run."""
    for n in ("", "_2", "_3", "_4", "_5"):
        monkeypatch.delenv(f"GEMINI_API_KEY{n}", raising=False)

    def build(**local):
        facts = dict(MODELS, local=_local(**local))
        monkeypatch.setattr(settings_window.SettingsWindow, "_facts_models", lambda self: facts)
        monkeypatch.setattr(settings_window.SettingsWindow, "_facts_plans", lambda self: {**CODY_FACTS, **PLANS_SIGNED_OUT})
        monkeypatch.setattr(settings_window.SettingsWindow, "_facts_coding", lambda self: dict(CODING))
        monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: None)
        monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: None)
        win = _window()
        return win, facts, _built(win, "models")
    return build


def _card(page, title):
    return next(v for v in _views(page.doc) if isinstance(v, settings_window._SettingsTile) and v.item["title"] == title)


def test_a_click_moves_mint_to_this_mac_and_back(ai_page, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    win, facts, page = ai_page()
    assert _card(page, "Gemini").item["chip"][0] == "In use" and _card(page, "This Mac").item["chip"] is None
    assert "Add or remove keys" in [_plain(b.title()) for b in _buttons(page.doc)] and "Models" not in _texts(page.doc)
    _card(page, "This Mac").on_click(None)
    assert prefs.get("runs_on") == "mac"
    page = _built(win, "models")
    assert _card(page, "This Mac").item["chip"][0] == "In use" and _card(page, "Gemini").item["chip"] is None
    words = _texts(page.doc)
    assert "Models" in words and words.count("API keys") == 1 and words.index("API keys") > words.index("More")
    _card(page, "Gemini").on_click(None)
    assert prefs.get("runs_on") == ""                            # Gemini while there is a key


def test_what_is_not_ready_is_shown_first_and_changes_nothing(ai_page, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    win, _, page = ai_page(ready=False, setup=MISSING)
    assert "2.0 GB" in _card(page, "This Mac").item["sub"]
    _card(page, "This Mac").on_click(None)
    page = _built(win, "models")
    assert prefs.get("runs_on") == "" and _card(page, "Gemini").item["chip"][0] == "In use"
    assert "One download first" in _texts(page.doc) and "Models" not in _texts(page.doc)
    assert _texts(page.doc).count("API keys") == 1


def test_models_here_can_be_reached_while_mint_runs_elsewhere_or_misses_one(ai_page, monkeypatch):
    """To remove them, or to talk with the other one, without switching Mint or getting the missing one again."""
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    win, _, page = ai_page()
    assert _texts(page.doc).index("Models on this Mac") > _texts(page.doc).index("More")
    brain = _local()["brains"][0]
    win, _, page = ai_page(ready=False, setup=MISSING, brains=[dict(brain, installed=False), dict(brain, id="b", name="Big one", selected=False)])
    win._runs_picked = "mac"
    words = _texts(_built(win, "models").doc)
    assert "One download first" in words and "Big one." in words
    _, _, page = ai_page(ready=False, setup=MISSING, brains=[dict(brain, installed=False)])
    assert "Models on this Mac" not in _texts(page.doc)          # nothing here: nothing to say


def test_a_link_to_the_gemini_key_goes_to_where_it_is_added(ai_page):
    win, _, page = ai_page()
    more = next(v for v in _views(page.doc) if isinstance(v, AppKit.NSTextField) and str(v.stringValue()) == "More")
    assert win._anchors["keys"] < more.convertPoint_toView_((0, 0), page.doc).y


def test_the_first_key_moves_mint_from_this_mac_to_gemini(ai_page, monkeypatch):
    prefs.set("runs_on", "mac")
    win, _, page = ai_page(here=True)
    _card(page, "Gemini").on_click(None)
    assert prefs.get("runs_on") == "mac"                         # no key yet: it goes on here
    page = _built(win, "models")
    asked = []
    monkeypatch.setattr(settings_models, "_ask_key", lambda *_a, **_k: asked.append(1))
    add = next(b for b in _buttons(page.doc) if _plain(b.title()) == "Add key")
    win._changed(add)                                            # cancelled: nothing changes
    assert asked == [1] and prefs.get("runs_on") == "mac"
    monkeypatch.setattr(settings_models, "_ask_key", lambda *_a, **_k: monkeypatch.setenv("GEMINI_API_KEY", KEY))
    win._changed(add)
    assert prefs.get("runs_on") == ""


def test_a_mac_that_cannot_says_so_and_offers_no_click(ai_page):
    _, _, page = ai_page(supported=False, ready=False)
    assert _card(page, "This Mac").on_click is None and "Apple silicon" in _card(page, "This Mac").item["sub"]


def test_long_jobs_name_what_mint_runs_on(ai_page, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    for local, first in (({}, "Gemini"), ({"here": True}, "This Mac")):
        settings_window._FACTS_CACHE.clear()
        _, _, page = ai_page(**local)
        popup = next(v for v in _views(page.doc) if isinstance(v, AppKit.NSPopUpButton) and "Claude plan" in map(str, v.itemTitles()))
        assert str(popup.itemTitleAtIndex_(0)) == first


@pytest.mark.parametrize("everything", [False, True])
@pytest.mark.parametrize("here", [False, True])
def test_every_place_that_is_linked_to_is_on_the_page(ai_page, monkeypatch, everything, here):
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    prefs.set("settings_advanced", everything)
    win, _, _ = ai_page(here=here)
    wanted = {anchor for anchor, page in settings_window.ANCHOR_PAGES.items() if page == "models"}
    assert wanted <= set(win._anchors), wanted - set(win._anchors)


def test_each_choose_button_opens_a_sheet_that_builds(ai_page, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    win, _, page = ai_page(here=True)
    opened, real = [], settings_sheets.open_sheet
    monkeypatch.setattr(settings_sheets, "open_sheet", lambda *a, **k: opened.append(real(*a, **{**k, "present": False})))
    for button in [b for b in _buttons(page.doc) if _plain(b.title()) in ("Choose", "See and edit")]:
        if _row_title_of(button) != "Voice":                     # (that one opens Voice > Speaking)
            win._changed(button)
    assert [s.title for s in opened] == ["Models on this Mac", "Astra", "What they may do, and when they pop up",
                                         "When a model can't answer", "Who looks at your screen"]
    for sheet in opened:
        assert not any("couldn't be shown" in w for w in _texts(sheet.doc)), _texts(sheet.doc)
    assert "Small one  ✓ in use" in _texts(opened[0].doc) and "Add an agent" in [_plain(b.title()) for b in _buttons(opened[1].doc)]


# --- Essentials is truly shorter ----------------------------------------------------------------------------------

def _row_count(doc):
    return sum(1 for card in _cards(doc) for v in card.subviews() if isinstance(v, AppKit.NSTextField)
               and v.maximumNumberOfLines() == 1)


@pytest.mark.parametrize("key", ["general", "voice", "looks", "files", "accounts", "meetings", "storage", "help"])
def test_essentials_shows_less_than_all_settings(fresh_prefs, monkeypatch, agy, key):
    _fake_facts(monkeypatch)
    essentials = _row_count(_built(_window(), key).doc)
    prefs.set("settings_advanced", True)
    everything = _row_count(_built(_window(), key).doc)
    assert essentials < everything, (key, essentials, everything)


def test_every_section_title_has_a_coloured_symbol(fresh_prefs, monkeypatch, agy):
    _fake_facts(monkeypatch)
    for key in PAGES:
        doc = _built(_window(), key).doc
        titles = [v for v in doc.subviews() if isinstance(v, AppKit.NSTextField)
                  and v.font().pointSize() == 13 and str(v.stringValue())]
        glyphs = [v for v in doc.subviews() if isinstance(v, AppKit.NSImageView)]
        for title in titles:
            assert any(abs(g.frame().origin.y - title.frame().origin.y) < 3 for g in glyphs), \
                (key, str(title.stringValue()))


def test_without_a_gemini_key_the_page_asks_for_it(fresh_prefs, monkeypatch, agy):
    for env in ("GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3", "GEMINI_API_KEY_4", "GEMINI_API_KEY_5"):
        monkeypatch.delenv(env, raising=False)
    doc = _models(monkeypatch, PLANS_SIGNED_OUT, CODING).doc
    assert "Add your Gemini key" in _texts(doc) and "In use" not in _texts(doc)
    assert "Add key" in [_plain(b.title()) for b in _buttons(doc)]


# --- audit round 1 (threading) ------------------------------------------------------------------------------------

import threading  # noqa: E402
import time  # noqa: E402

try:
    from mint.ui import settings_sheets, settings_speech
except ImportError:
    from mint import settings_sheets, settings_speech


def test_a_field_kept_across_a_sheet_rebuild_keeps_its_focus(fresh_prefs):
    keep = {}

    def build(sheet, page):
        page.section()
        card, top, x, h = page.row("", height=40)
        field = keep.get("field")
        if field is None:
            field = keep["field"] = AppKit.NSSearchField.alloc().initWithFrame_(AppKit.NSMakeRect(16, top + 7, 200, 26))
            field.setStringValue_("lin")
        field.setDelegate_(sheet.target)
        card.addSubview_(field)
        page.end()
    sheet = settings_sheets.open_sheet(_window(), "Picker", build, present=False)
    sheet.panel.makeFirstResponder_(keep["field"])
    assert keep["field"].currentEditor() is not None
    sheet.refresh(keep_scroll=True)                      # a background refresh of the page behind, say
    assert keep["field"].currentEditor() is not None, "typing must carry on in the same field"


def _on_main_recorder():
    seen = []
    return seen, lambda *a, **k: seen.append(threading.current_thread() is threading.main_thread())


def test_using_another_speech_model_unloads_off_the_main_thread(fresh_prefs, monkeypatch):
    try:
        from mint.voice import local_speech
    except ImportError:
        from mint import local_speech
    seen, unload = _on_main_recorder()
    engine = type("E", (), {"model_id": "old-model", "unload": staticmethod(unload)})()
    monkeypatch.setattr(local_speech, "_engine", engine)
    settings_speech._use_model(_window(), "new-model")
    for _ in range(100):
        if seen:
            break
        time.sleep(0.02)
    assert seen == [False] and prefs.get("speech_model") == "new-model"


def test_deleting_a_dictation_works_off_the_main_thread(fresh_prefs, monkeypatch):
    try:
        from mint.voice import dictation
    except ImportError:
        from mint import dictation
    seen, forget = _on_main_recorder()
    monkeypatch.setattr(dictation, "forget", forget)
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    settings_speech._delete(_window(), 123.0)
    for _ in range(100):
        if seen:
            break
        time.sleep(0.02)
    assert seen == [False]


def test_changing_a_call_rule_writes_off_the_main_thread(fresh_prefs, monkeypatch):
    try:
        from mint.ui import settings_meetings
    except ImportError:
        from mint import settings_meetings
    seen, apply = _on_main_recorder()
    monkeypatch.setattr(settings_meetings, "apply_change", apply)
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: None)
    win = _window()
    picked = []
    monkeypatch.setattr(win, "_menu_at", lambda view, choices: picked.extend(choices))
    page = settings_window._Page(win, settings_window._SettingsFlipped.alloc().initWithFrame_(
        AppKit.NSMakeRect(0, 0, 540, 10)), 520)
    page.section()
    win._call_tiles(page, [{"key": "zoom", "title": "Zoom", "mode": "ask", "explicit": False, "custom": False,
                            "generic": False}])
    page.end()
    tile = next(v for v in _views(page.doc) if isinstance(v, settings_window._SettingsTile))
    tile.mouseDown_(None)
    picked[0][1]()                                        # "Always record"
    for _ in range(100):
        if seen:
            break
        time.sleep(0.02)
    assert seen == [False]


# --- audit round 1 (UI flow) --------------------------------------------------------------------------------------

def test_claude_codes_own_switches_stay_reachable_with_the_pop_ups_off(fresh_prefs):
    win = _window()
    page = settings_window._Page(win, settings_window._SettingsFlipped.alloc().initWithFrame_(
        AppKit.NSMakeRect(0, 0, 560, 10)), 540)
    page.section()
    win._coding_option_rows(page, {"here": {"claude": True}, "hooks": False, "statusline": True, "mcp": {"claude": True}})
    page.end()
    words = _texts(page.doc)
    assert "Let Claude Code ask Mint" in words and "Claude Code's context size in the notch" in words
    assert "Send it back to fix failing tests" not in words          # that one needs the pop-ups (hooks)


def test_the_more_meeting_options_sheet_shows_a_changed_rule(fresh_prefs, monkeypatch):
    try:
        from mint.ui import settings_meetings
    except ImportError:
        from mint import settings_meetings
    modes = {"discord": "ask"}
    monkeypatch.setattr(settings_meetings, "row_models", lambda: [
        {"key": k, "title": k.title(), "mode": m, "explicit": False, "custom": False, "generic": False}
        for k, m in modes.items()])
    win = _window()
    old = [{"key": "discord", "title": "Discord", "mode": "ask", "explicit": False, "custom": False,
            "generic": False}]
    built = []

    def build(sheet, page):
        page.section()
        win._meeting_more_rows.__func__(sheet, page, old)
        built.append(page)
    modes["discord"] = "auto"                              # the rule was just changed
    sheet = settings_sheets.open_sheet(win, "More meeting options", build, present=False)
    chips = [str(t.chip.label.stringValue()) for t in _views(sheet.doc) if isinstance(t, settings_window._SettingsTile)]
    assert chips == ["Always"], chips


# --- final pass for 0.9.5 -----------------------------------------------------------------------------------------

def test_permissions_allowed_as_chips_and_a_missing_one_on_one_line(fresh_prefs, monkeypatch, agy):
    _fake_facts(monkeypatch)
    try:
        from mint.core import permissions
    except ImportError:
        from mint import permissions
    stat = {kind: "allowed" for kind, *_ in permissions.ALL}
    stat["screen"] = "denied"
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_perms_all", lambda self: {"perms": dict(stat)})
    doc = _built(_window(), "storage").doc
    words = _texts(doc)
    assert "Microphone ✓" in words and "Allowed ✓" not in words
    button = next(b for b in _buttons(doc) if _plain(b.title()) == "Open Settings")
    card = button.superview()
    title = next(v for v in card.subviews() if isinstance(v, AppKit.NSTextField) and str(v.stringValue()) == "Screen Recording")
    assert abs((button.frame().origin.y + 14) - (title.frame().origin.y + 9)) < 30, "same line as its words"
    assert button.frame().origin.x + button.frame().size.width > card.frame().size.width - 20      # right-aligned


def test_the_mint_folder_is_one_row_with_show_in_finder_and_a_menu(fresh_prefs, monkeypatch, agy):
    _fake_facts(monkeypatch)
    prefs.set("settings_advanced", True)
    doc = _built(_window(), "storage").doc
    titles = _titles = [_plain(b.title()) for b in _buttons(doc)]
    assert "Show in Finder" in titles and "Choose" not in titles and "Use the default" not in titles
    assert "Saved in" in _texts(doc)


def test_usage_total_is_labelled_and_no_cli_words(fresh_prefs, monkeypatch, agy):
    now = __import__("time").time()
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_usage", lambda self: {
        "rows": [{"model": "gemini-x", "requests": 38, "input": 141717, "output": 4721, "thinking": 0}],
        "daily": [("2026-12-01", 0)] * 14, "claude_limits": {"week": 5.0, "at": now},
        "claude_app_limits": {"week": 9.0, "at": now}, "codex_limits": {},
        "chatgpt_limits": {"5h": 12.0, "week": 40.0, "at": now}, "google_limits": {"week": 20.0, "at": now}})
    words = _texts(_built(_window(), "usage").doc)
    assert "38 requests · 141,717 in · 4,721 out" in words
    assert not any("claude auth login" in w for w in words)
    assert "ChatGPT plan" in words and "Google AI Pro plan" in words


def test_the_mic_test_shows_no_empty_meter_before_a_test(fresh_prefs, monkeypatch, agy):
    _fake_facts(monkeypatch)
    doc = _built(_window(), "voice").doc
    meters = [v for v in _views(doc) if isinstance(v, AppKit.NSLevelIndicator)]
    assert meters and all(m.isHidden() for m in meters)
    assert "Not tested yet - press Test microphone." in _texts(doc)
