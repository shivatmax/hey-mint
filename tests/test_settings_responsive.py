# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings never blocks the main thread, settings listeners run off it, and the heartbeat Mint.app's
watchdog reads. (A hung main thread froze all of Mint, which has no Dock icon or Force Quit entry.)"""
import inspect
import os
import threading
import time

import pytest

try:
    from mint.app import ear, power
    from mint.core import permissions, prefs
    from mint.ui import brands, feel, settings_connectors, settings_models
    from mint.ui import settings as settings_window
except ImportError:
    from mint import brands, ear, permissions, power, prefs, settings_connectors, settings_models, settings_window

AppKit = pytest.importorskip("AppKit")


def _window():
    win = settings_window.SettingsWindow({"audio_status": lambda: "ok"})
    win.target = settings_window._SettingsTarget.alloc().initWithOwner_(win)     # show() makes it
    return win


def _texts(view, out=None):
    out = [] if out is None else out
    if isinstance(view, AppKit.NSTextField):
        out.append(str(view.stringValue()))
    for sub in view.subviews():
        _texts(sub, out)
    return out


def _column():
    return settings_window._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 500, 10))


USAGE = {"rows": [{"model": "gemini-test", "requests": 3, "input": 120, "output": 40, "thinking": 0}],
         "daily": [(f"2026-10-{d:02d}", d * 10) for d in range(1, 15)]}


# --- every page reads its facts off the main thread -------------------------------------------------

def test_every_page_reads_off_the_main_thread():
    pure = {"shortcuts", "looks", "notch", "meetings", "mint_apps"}   # prefs and key names only
    for key, _, _ in settings_window.PAGES:
        builder = getattr(settings_window.SettingsWindow, f"_page_{key}")
        assert list(inspect.signature(builder).parameters)[1:] == ["page", "facts"], key
        assert key in pure or hasattr(settings_window.SettingsWindow, f"_facts_{key}"), key


BLOCKING = ("subprocess.", "shortcut_library.installed(", "user_shortcuts(", "connectors.snapshot(",
            "usage.totals(", "usage.daily(", "updater.info(", "updater.install(", "telegram.status(",
            "telegram.unpair(", "audio_devices.", "skillbook.all_skills(", "membank.blocks(", "registry.load(",
            "catalog.settings(", "gemini_keys.status(", "active_phrases(", "voices.catalog(", "starts_at_login(",
            "switches.available(")


@pytest.mark.parametrize("source", [
    *[getattr(settings_window.SettingsWindow, name) for name in dir(settings_window.SettingsWindow)
      if name.startswith("_page_")],
    settings_window.SettingsWindow._telegram_card, settings_window.SettingsWindow._wake_section,
    settings_window.SettingsWindow._mic_test_section, settings_window.SettingsWindow._devices_section,
    settings_window.SettingsWindow._calls_section, settings_window.SettingsWindow._apple_shortcuts_sections,
    settings_window.SettingsWindow._email_card, settings_window.SettingsWindow._looks_more_rows,
    settings_connectors.page, settings_models.page, settings_models._gemini_section,
    settings_models._providers_section, settings_models._backup_rows, settings_models._agents_section,
    settings_models._agent_rows, settings_models._keys_row, settings_models._runs_section, settings_models._plan_section,
    settings_models._more_card, settings_models._cody_rows, settings_window.SettingsWindow._coding_section,
    settings_window.SettingsWindow._coding_option_rows,
], ids=lambda f: f.__name__)
def test_page_builders_do_not_call_slow_things(source):
    """What can block (a command, CoreAudio, another module's lock, files, the network) belongs in the
    page's _facts_ reader, which runs on a thread - not in the builder, which runs on the main thread.
    Calls inside a nested def are fine (they run later, in handlers that hand off to a thread)."""
    lines = inspect.getsource(source).splitlines()
    indent = len(lines[0]) - len(lines[0].lstrip())
    body, nested = [], None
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
    found = [call for call in BLOCKING if call in text]
    assert not found, f"{source.__name__} calls {found} on the main thread"


def test_slow_page_shows_a_skeleton_then_fills_in(monkeypatch):
    """Since 6 Dec: shimmering placeholder rows (a skeleton) instead of a "Loading…" spinner."""
    monkeypatch.setattr(settings_window, "LOAD_WAIT", 0.05)
    release = threading.Event()

    def slow(self):
        release.wait(5)
        return USAGE
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_usage", slow)
    win = _window()
    win.page_key = "usage"
    started = time.monotonic()
    doc = win._build_page(_column(), 480).doc
    assert time.monotonic() - started < 1.0, "the main thread waited for a slow read"
    assert any(isinstance(v, settings_window._SettingsSkeleton) for v in _views(doc))
    release.set()
    win._jobs["usage"]["done"].wait(5)
    doc = win._build_page(_column(), 480).doc
    words = _texts(doc)
    assert not any(isinstance(v, settings_window._SettingsSkeleton) for v in _views(doc))
    assert "gemini-test" in words and "Total" in words


def test_failed_read_says_so_with_try_again(monkeypatch):
    def broken(self):
        raise RuntimeError("the disk said no")
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_usage", broken)
    win = _window()
    win.page_key = "usage"
    page = win._build_page(_column(), 480)
    words = _texts(page.doc)
    assert any("couldn't load" in w and "the disk said no" in w for w in words)
    buttons = [str(v.title()) for v in page.doc.subviews()[0].subviews() if isinstance(v, AppKit.NSButton)]
    assert "Try again" in buttons


def test_a_builder_that_raises_shows_a_message_not_half_a_page(monkeypatch):
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_usage", lambda self: {"rows": None})
    win = _window()
    win.page_key = "usage"
    words = _texts(win._build_page(_column(), 480).doc)
    assert any(w.startswith("This page couldn't load") for w in words)


def test_stuck_read_is_logged_with_its_stack(monkeypatch, caplog):
    monkeypatch.setattr(settings_window, "LOAD_WAIT", 0.01)
    release = threading.Event()

    def stuck_reading_usage(self):
        release.wait(5)
        return USAGE
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_usage", stuck_reading_usage)
    win = _window()
    win.page_key = "usage"
    win._build_page(_column(), 480)
    job = win._jobs["usage"]
    with caplog.at_level("WARNING", logger="mint.settings"):
        win._check_slow("usage", job)
    release.set()
    assert job["slow"]
    assert "stuck_reading_usage" in caplog.text


def test_try_again_starts_a_new_read(monkeypatch):
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_usage", lambda self: USAGE)
    win = _window()
    win.page_key = "usage"
    win._facts("usage")
    first = win._jobs["usage"]
    win._retry("usage")                         # no window: refresh() does nothing
    win._facts("usage")
    assert win._jobs["usage"] is not first


# --- fewer pages, basic and advanced ----------------------------------------------------------------

def test_merged_pages_keep_their_old_keys():
    """Voice & wake word + Audio, Shortcuts + Apple Shortcuts are one page each; Accounts (Mint's own) and
    Connectors (apps and MCP servers) are apart again (5 Dec). show("audio") and the connectors' Settings… buttons
    (settings_page="apple_shortcuts") still land there."""
    keys = [key for key, _, _ in settings_window.PAGES]
    assert not {"audio", "apple_shortcuts"} & set(keys)
    assert dict((k, t) for k, t, _ in settings_window.PAGES)["voice"] == "Voice"
    assert dict((k, t) for k, t, _ in settings_window.PAGES)["accounts"] == "Accounts"
    assert dict((k, t) for k, t, _ in settings_window.PAGES)["connectors"] == "Connectors"
    assert dict((k, t) for k, t, _ in settings_window.PAGES)["storage"] == "Permissions & Privacy"
    for old, new in {"audio": "voice", "apple_shortcuts": "shortcuts", "connectors": "connectors", "apps": "connectors", "voice": "voice",
                     "models": "models", "": "general", "gone": "general", "permissions": "storage",
                     "privacy": "storage"}.items():
        assert settings_window.page_for(old) == new, old
    assert prefs.DEFAULTS["settings_advanced"] is False


VOICE = {"active": ["Hey Mint"], "stale": False, "enrolled": False, "enrolled_at": "", "status": "",
         "inputs": [("", "System default")], "outputs": [("", "System default")], "mic_users": []}


def _views(view, out=None):
    out = [] if out is None else out
    out.append(view)
    for sub in view.subviews():
        _views(sub, out)
    return out


def _built(win, width=480):
    """The page once every read it started has arrived (the first build may show skeletons)."""
    win._build_page(_column(), width)
    for _ in range(2):
        for job in list(win._jobs.values()):
            job["done"].wait(5)
        page = win._build_page(_column(), width)
    return page


def test_advanced_rows_show_only_when_asked(fresh_prefs, monkeypatch):
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_general", lambda self: {"login": False,
                                                                                       "can_restart": False})
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_voice", lambda self: dict(VOICE))
    win = _window()
    for key, technical in (("general", "Ask before deleting or changing"), ("voice", "Echo cancellation")):
        win.page_key = key
        words = _texts(_built(win).doc)
        assert technical not in words, key
        assert "Show advanced settings" not in words          # since 6 Dec: the switch at the top only
        assert any(w.startswith("More ") for w in words), key  # the rare rows sit behind a More… row
    win.page_key = "voice"
    buttons = [str(v.title()) for v in _views(win._build_page(_column(), 480).doc) if isinstance(v, AppKit.NSButton)]
    assert "Test microphone" in buttons and "Train my voice" in buttons and "Test" not in buttons
    assert "Test this phrase" not in buttons and "Record 4 takes" not in buttons     # the custom wake phrase

    prefs.set("settings_advanced", True)
    win.page_key = "general"
    assert "Ask before deleting or changing" in _texts(win._build_page(_column(), 480).doc)


def test_one_calls_choice_sets_both_prefs(fresh_prefs, monkeypatch):
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_voice", lambda self: dict(VOICE))
    win = _window()
    win.page_key = "voice"
    popup = next(v for v in _views(win._build_page(_column(), 480).doc)
                 if isinstance(v, AppKit.NSPopUpButton) and v.numberOfItems() == 3
                 and str(v.itemTitleAtIndex_(2)) == "Do nothing special")
    assert str(popup.titleOfSelectedItem()) == "Keep listening for the wake word"      # the defaults
    for index, expected in ((1, (True, False)), (2, (False, False)), (0, (True, True))):
        popup.selectItemAtIndex_(index)
        win._changed(popup)
        assert (prefs.get("share_mic"), prefs.get("listen_in_calls")) == expected, index


# --- permissions, the All settings switch, More providers --------------------------------------------

def _buttons(view):
    return [v for v in _views(view) if isinstance(v, AppKit.NSButton)]


def test_needs_your_ok_shows_only_missing_important_permissions(fresh_prefs, monkeypatch):
    allowed = {kind: "allowed" for kind in permissions.IMPORTANT}
    facts = {"login": False, "can_restart": False, "perms": allowed}
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_general", lambda self: dict(facts))
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_perms_important",
                        lambda self: {"perms": dict(facts["perms"])})
    win = _window()
    win.page_key = "general"
    _built(win)
    words = _texts(win._build_page(_column(), 480).doc)
    assert "Needs your OK" not in words and "Microphone" not in words
    assert win._perm_seen == ("important", allowed)          # the watch compares against what is shown

    facts["perms"] = dict(allowed, microphone="ask", screen="denied")
    settings_window._FACTS_CACHE.clear()
    win = _window()
    win.page_key = "general"
    doc = _built(win).doc
    words = _texts(doc)
    assert words[:1] == ["Needs your OK"]                     # at the top of General
    assert "Microphone" in words and "Screen Recording" in words and "Accessibility" not in words
    titles = [str(b.title()) for b in _buttons(doc)]
    assert "Allow" in titles and "Open Settings" in titles


def test_permissions_page_lists_every_permission(fresh_prefs, monkeypatch):
    statuses = {kind: "allowed" for kind, *_ in permissions.ALL}
    statuses["calendar"] = "ask"
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_storage", lambda self: {"folder": "/tmp"})
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_perms_all", lambda self: {"perms": dict(statuses)})
    win = _window()
    win.page_key = "storage"
    doc = _built(win).doc
    words = _texts(doc)
    assert words[0] == "Permissions"                          # first on the page
    for _, _, _, title, _, _ in permissions.ALL:              # missing: a row; allowed: a green chip "Title ✓"
        assert title in words or f"{title} ✓" in words, title
    assert "Calendars" in words and "Calendars ✓" not in words
    asked = []
    monkeypatch.setattr(permissions, "ask", lambda kind, already: asked.append(kind))
    allow = next(b for b in _buttons(doc) if str(b.title()) == "Allow")
    win._changed(allow)
    assert asked == ["calendar"]


def test_permission_snapshot_reads_each_kind(monkeypatch):
    monkeypatch.setattr(permissions, "status",
                        lambda kind, asked=(), wait=0.0: "denied" if kind == "screen" else "allowed")
    snap = permissions.snapshot((), permissions.IMPORTANT)
    assert set(snap) == set(permissions.IMPORTANT)
    assert permissions.missing_important(snap) == ["screen"]
    assert permissions.missing_important({k: "allowed" for k in permissions.IMPORTANT}) == []


def test_the_switch_at_the_top_flips_all_settings(fresh_prefs):
    win = _window()
    win.page_key = "voice"
    switch = win._advanced_switch(AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 300, 40)), 0, 0, 200)
    assert switch.selectedSegment() == 0 and not prefs.get("settings_advanced")
    switch.setSelectedSegment_(1)
    win._changed(switch)
    assert prefs.get("settings_advanced") is True
    switch.setSelectedSegment_(0)
    win._changed(switch)
    assert prefs.get("settings_advanced") is False
    assert "general" in settings_window.ADVANCED_PAGES and "usage" not in settings_window.ADVANCED_PAGES


MODELS = {"gemini_status": {}, "gemini_keys": 1, "keys": {p: "" for p in settings_models.KEYED}, "settings": {},
          "custom": {}, "agents": [], "codex_problem": "", "codex_models": {}}


def test_every_provider_is_in_the_keys_sheet(fresh_prefs, monkeypatch):
    """Since 6 Dec the page lists only the keys that are set (slim rows); Add or remove keys… opens a sheet with
    every provider - a set one shows its last four characters, the rest Not set and Add key…."""
    monkeypatch.setenv("GROQ_API_KEY", "gsk_abcdefgh1234")
    for env in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "XAI_API_KEY"):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_models",
                        lambda self: {**MODELS, "keys": dict(MODELS["keys"], groq="gsk_abcdefgh1234")})
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    win = _window()
    win.refresh = lambda keep_scroll=False: None
    settings_window._FACTS_CACHE["models"] = (time.monotonic(), (True, {**MODELS, "keys": dict(
        MODELS["keys"], groq="gsk_abcdefgh1234")}))
    words = _texts(settings_models.open_keys_sheet(win, present=False).doc)
    for name in ("OpenAI", "Anthropic (Claude)", "Groq", "xAI Grok", "Ollama (on this Mac)", "TypeSafe (Jev)"):
        assert name in words, name
    assert "Set ••••1234 ✓" in words and "Not set" in words
    assert not prefs.get("settings_advanced")


def test_icon_tiles_know_every_brand():
    for kind in ("google", "gmail", "calendar_app", "meet", "telegram", "email", "shortcuts", "gemini", "typesafe",
                 *settings_models.KEYED, "ollama"):
        assert kind in settings_window.BRANDS, kind
    for kind, *_ in permissions.ALL:
        background, glyph = settings_window._brand(f"perm:{kind}")
        assert glyph[0] == "symbol"
    tile = settings_window._icon_tile(AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 40, 40)), 0, 0,
                                      "google")
    assert tile.kind == "google" and tile.frame().size.width == settings_window.ICON


def test_every_drawn_brand_tile_draws(monkeypatch):
    """A drawing error is swallowed (a blank tile beats a broken window): make sure there are none."""
    failed = []
    monkeypatch.setattr(brands.log, "debug", lambda *a, **k: failed.append(a[1:]) if k.get("exc_info") else None)
    image = AppKit.NSImage.alloc().initWithSize_(AppKit.NSMakeSize(28, 28))
    image.lockFocus()
    try:
        for kind in [*brands.BRANDS, *(f"perm:{k}" for k, *_ in permissions.ALL)]:
            brands.draw_tile(kind, 28.0)
    finally:
        image.unlockFocus()
    assert not failed


def test_setup_guide_anchors_exist(fresh_prefs, monkeypatch):
    """The setup guide opens Settings at page#anchor: every anchor it uses is where it should be."""
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_voice", lambda self: dict(VOICE))
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_models", lambda self: dict(MODELS))
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_coding", lambda self: {
        "here": {"claude": True, "codex": True}, "hooks": False, "statusline": False, "mcp": {}, "limits": {}})
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_plans", lambda self: {})
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_storage", lambda self: {"folder": "/tmp"})
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_perms_all", lambda self: {
        "perms": {kind: "allowed" for kind, *_ in permissions.ALL}})
    win = _window()
    for page_key, anchor in (("voice", "voice"), ("models", "claude_code"), ("storage", "permissions"),
                             ("models", "keys"), ("models", "plans"), ("meetings", "meetings")):
        win.page_key = page_key
        doc = _built(win).doc
        assert anchor in win._anchors, (page_key, anchor)
        if page_key == "models":                  # connecting Claude Code is in the basic view
            assert "Connect" in [str(b.title()) for b in _buttons(doc)]
    source = inspect.getsource(settings_window.SettingsWindow._page_accounts)
    for anchor in ("keys", "google", "meet", "telegram", "email"):
        assert f'self._anchor(page, "{anchor}")' in source, anchor
    assert 'self._anchor(page, "add")' in inspect.getsource(settings_window.SettingsWindow._page_connectors)


# --- settings listeners run off the main thread -----------------------------------------------------

@pytest.fixture
def fresh_prefs(monkeypatch, tmp_path):
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    monkeypatch.setattr(prefs, "_listeners", [])
    return prefs


def test_listeners_of_a_main_thread_change_run_on_a_worker_in_order(fresh_prefs):
    assert threading.current_thread() is threading.main_thread()
    heard, done = [], threading.Event()

    def listener(key, value):
        time.sleep(0.2)                         # a listener doing real work (reloading a model…)
        heard.append((key, value, threading.current_thread() is threading.main_thread()))
        if len(heard) == 2:
            done.set()
    prefs.on_change(listener)
    started = time.monotonic()
    prefs.set("theme", "rose")
    prefs.set("theme", "mono")
    assert time.monotonic() - started < 0.15, "the main thread waited for a listener"
    assert prefs.get("theme") == "mono"          # saved at once, before the listeners ran
    assert done.wait(3)
    assert heard == [("theme", "rose", False), ("theme", "mono", False)]


def test_listeners_of_a_change_on_another_thread_run_right_there(fresh_prefs):
    heard = []
    prefs.on_change(lambda key, value: heard.append(threading.current_thread().name))
    worker = threading.Thread(target=lambda: prefs.set("face", False), name="a-tool")
    worker.start()
    worker.join()
    assert heard == ["a-tool"]


# --- the heartbeat ----------------------------------------------------------------------------------

@pytest.fixture
def beat_file(monkeypatch, tmp_path):
    path = tmp_path / "heartbeat"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
    monkeypatch.setitem(ear._beat, "fd", fd)
    monkeypatch.setitem(ear._beat, "count", 0)
    monkeypatch.setitem(ear._beat, "allow", ear.ALLOW)
    yield path
    os.close(fd)


def test_beats_are_what_the_ear_reads(beat_file):
    ear.beat()
    ear.beat()
    assert beat_file.read_text().split() == [str(os.getpid()), "2", str(ear.ALLOW)]
    ear.grace(75)                               # quitting: the Ear waits longer
    pid, count, allow = beat_file.read_text().split()
    assert (pid, count, allow) == (str(os.getpid()), "3", "75")


def test_beat_rewrites_in_place(beat_file):
    for _ in range(200):
        ear.beat()
    text = beat_file.read_text()
    assert text.split()[1] == "200" and len(text) == 40


def test_restart_needs_mint_app(monkeypatch):
    monkeypatch.delenv("MINT_EAR_SOCKET", raising=False)
    assert not power.can_restart()
    assert "isn't running from Mint.app" in power.restart("test")
    assert not power._quitting.is_set()


def test_notch_popups_row_leaves_its_label_and_hint_room(fresh_prefs, monkeypatch):
    """The "Notch pop-ups" pop-up must not run over the row's own words (hint included)."""
    win = _window()
    facts = {"here": {"claude": True}, "hooks": True, "statusline": True, "limits": {}, "mcp": {}}
    page = settings_window._Page(win, _column(), 560)
    page.section()
    win._coding_option_rows(page, facts)
    doc = page.doc
    popup = next(v for v in _views(doc) if isinstance(v, AppKit.NSPopUpButton) and v.numberOfItems() == 2
                 and str(v.itemTitleAtIndex_(1)) == "Every update")
    assert str(popup.itemTitleAtIndex_(0)) == "Finished or needs you"
    card = popup.superview()
    hint = next(v for v in card.subviews() if isinstance(v, AppKit.NSTextField)
                and str(v.stringValue()).startswith("Which moments pop up"))
    assert not AppKit.NSIntersectsRect(popup.frame(), hint.frame())
    assert hint.frame().size.width >= 200


def test_claude_blocks_name_the_account_and_say_when_it_is_unknown(fresh_prefs):
    win = _window()
    page = settings_window._Page(win, _column(), 560)
    page.section()
    win._claude_blocks(page, {})
    assert "Claude Code · checking account…" in _texts(page.doc)
    now = time.time()
    page = settings_window._Page(win, _column(), 560)
    page.section()
    win._claude_blocks(page, {
        "claude": {"week": 3.0, "at": now, "account": {"orgName": "Acme Co", "plan": "team"}},
        "claude_app": {"week": 21.0, "at": now - 5 * 3600, "source": "app"}})
    words = _texts(page.doc)
    assert "Claude Code · Acme Co (Team plan)" in words and "Claude app · your plan" in words
    assert any("AI models & agents ▸ Your own plan" in w for w in words)   # plain words, no CLI command


def test_status_line_offer_row_can_turn_it_on_again(fresh_prefs):
    """Since round 2 (6 Dec) the status line is a switch, among what the coding apps may do."""
    win = _window()
    page = settings_window._Page(win, _column(), 560)
    page.section()
    win._coding_option_rows(page, {"here": {"claude": True}, "hooks": True, "statusline": False, "mcp": {}})
    label = next(v for v in _views(page.doc) if isinstance(v, AppKit.NSTextField)
                 and str(v.stringValue()) == "Claude Code's context size in the notch")
    y = label.frame().origin.y
    switch = min((v for v in label.superview().subviews() if isinstance(v, AppKit.NSSwitch)), key=lambda v: abs(v.frame().origin.y - y))
    assert switch.state() == AppKit.NSControlStateValueOff


def test_status_line_confirm_button_matches_the_offer_row(fresh_prefs, monkeypatch):
    """Low audit item (5 Dec): the offer row says "Turn on", so the confirm alert's button does too."""
    try:
        from mint.tools import agent_hooks
    except ImportError:
        from mint import agent_hooks
    titles = []

    class FakeAlert:
        @classmethod
        def alloc(cls):
            return cls()

        def init(self):
            return self

        def __getattr__(self, name):
            return lambda *a: None

        def addButtonWithTitle_(self, title):
            titles.append(title)

        def runModal(self):
            return 0                                   # Cancel

    monkeypatch.setattr(agent_hooks, "statusline_installed", lambda: False)
    monkeypatch.setattr(agent_hooks, "statusline_preview", lambda on: "")
    monkeypatch.setattr(settings_window.AppKit, "NSAlert", FakeAlert)
    _window()._toggle_limits()
    assert titles[0] == "Turn on"


# --- Settings ▸ Models & agents ▸ Agents: Cody's row (engine, model, switch) -------------------------------

CODY = {"name": "Cody", "color": "#10A37F", "runner": "cody", "off": False,
        "role": "Coding: builds websites, apps and scripts in a project folder, runs and checks them, and takes "
                "follow-up changes. Works with Claude Code or Codex."}


def _cody_facts(engine="claude", model="auto", claude="", codex_="", offered=None, off=False):
    return {**MODELS, "agents": [dict(CODY, off=off)], "pals": {}, "codex_problem": codex_,
            "codex_models": offered if offered is not None else
            {"list": [("gpt-6-luna", "GPT-6 Luna"), ("gpt-6.1-sol", "GPT-6.1 Sol"), ("gpt-6-astra", "GPT-6 Astra")],
             "selected": ""},
            "cody": {"engine": engine, "model": model, "problems": {"claude": claude, "codex": codex_}}}


def _cody_page(facts, width=550):
    win = _window()
    win.refresh = lambda keep_scroll=False: None
    page = settings_window._Page(win, _column(), width)
    facts = dict(facts, coder=facts["agents"][0])
    page.section()
    settings_models._cody_rows(win, page, facts["coder"], facts)         # on the page
    settings_models._cody_model_row(win, page, facts["coder"], facts)    # in the agents' sheet
    page.end()
    return win, page


def _popups(doc):
    return [v for v in _views(doc) if isinstance(v, AppKit.NSPopUpButton)]


def _titles(popup):
    return [str(t) for t in popup.itemTitles()]


def test_cody_has_an_engine_popup_and_the_models_of_that_engine(fresh_prefs):
    _, page = _cody_page(_cody_facts("claude"))
    engine, model = _popups(page.doc)
    assert _titles(engine) == ["Claude Code", "Codex"] and str(engine.titleOfSelectedItem()) == "Claude Code"
    assert _titles(model) == ["Auto (Claude Code's default)", "Sonnet 5.5", "Opus 5.5", "Haiku 5.5"]
    _, page = _cody_page(_cody_facts("codex"))
    engine, model = _popups(page.doc)
    assert str(engine.titleOfSelectedItem()) == "Codex"
    assert _titles(model) == ["Auto (Codex's default)", "GPT-6 Luna", "GPT-6.1 Sol", "GPT-6 Astra"]
    words = _texts(page.doc)
    assert "Cody" in words and "Codex" not in words              # the row's name is Cody
    assert any(isinstance(v, AppKit.NSSwitch) for v in _views(page.doc))


def test_cody_popup_values_and_choices(fresh_prefs):
    assert settings_models.ENGINES == [("claude", "Claude Code"), ("codex", "Codex")]
    assert [v for v, _ in settings_models.cody_models("claude", {})] == \
        ["auto", "claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"]
    assert settings_models.cody_models("codex", {"list": [("a", "A")], "selected": "a"})[0] == ("auto", "Auto (A)")
    # a model the engine no longer lists is still shown, so the choice is never silently changed
    assert ("old-model", "old-model") in settings_models.cody_models("codex", {"list": [("a", "A")]}, "old-model")


def test_picking_an_engine_or_a_model_is_saved(fresh_prefs, monkeypatch):
    from mint.agents import registry
    calls = []
    monkeypatch.setattr(registry, "set_engine", lambda *a: calls.append(("engine",) + a))
    monkeypatch.setattr(registry, "set_model", lambda *a: calls.append(("model",) + a))
    monkeypatch.setattr(registry, "set_on", lambda *a: calls.append(("on",) + a))
    win, page = _cody_page(_cody_facts("claude"))
    engine, model = _popups(page.doc)
    engine.selectItemAtIndex_(1)
    win._changed(engine)
    model.selectItemAtIndex_(2)
    win._changed(model)
    switch = next(v for v in _views(page.doc) if isinstance(v, AppKit.NSSwitch))
    switch.setState_(AppKit.NSControlStateValueOff)
    win._changed(switch)
    assert calls == [("engine", "Cody", "codex"), ("model", "Cody", "claude-opus-5-5"), ("on", "Cody", False)]


@pytest.mark.parametrize("width", [480, 550, 700])
@pytest.mark.parametrize("engine,claude,codex_", [("claude", "", ""), ("codex", "", ""),
                                                  ("claude", "Claude Code isn't signed in.", ""),
                                                  ("codex", "", "Codex is not installed (it comes with the ChatGPT app).")])
def test_cody_row_fits_two_popups_and_the_switch(fresh_prefs, width, engine, claude, codex_):
    """Both pop-ups and the switch sit inside the card, clear of each other and of the row's words, and each
    pop-up is wide enough for its longest title (no "Auto (Claude Co…")."""
    facts = _cody_facts(engine, claude=claude, codex_=codex_)
    _, page = _cody_page(facts, width)
    card = _popups(page.doc)[0].superview()
    controls = [v for v in _views(card) if isinstance(v, (AppKit.NSPopUpButton, AppKit.NSSwitch))]
    assert len(controls) == 3
    for view in controls:
        frame = view.frame()
        assert frame.origin.x >= 0 and frame.origin.x + frame.size.width <= card.frame().size.width - 16 + 0.5
        assert frame.origin.y >= 0 and frame.origin.y + frame.size.height <= card.frame().size.height + 0.5
    labels = [v for v in _views(card) if isinstance(v, AppKit.NSTextField)]
    for i, one in enumerate(controls):
        for other in controls[i + 1:] + labels:
            assert not AppKit.NSIntersectsRect(one.frame(), other.frame()), (one, other)
    font = AppKit.NSFont.systemFontOfSize_(13)
    for popup in (v for v in controls if isinstance(v, AppKit.NSPopUpButton)):
        widest = max(AppKit.NSAttributedString.alloc().initWithString_attributes_(
            t, {AppKit.NSFontAttributeName: font}).size().width for t in _titles(popup))
        assert popup.frame().size.width >= widest + 36, (_titles(popup), popup.frame().size.width)
    for label in labels:                              # words keep a readable measure beside the controls
        if str(label.stringValue()).startswith("Coding"):
            assert label.frame().size.width >= 200


def test_cody_row_says_why_an_engine_cant_run(fresh_prefs, monkeypatch):
    """Since 6 Dec the button opens the Claude plan's sheet (one sign-in for the brain and Cody), not a second
    Sign in… row."""
    signed = []
    monkeypatch.setattr(settings_models, "open_plan_sheet", lambda win, kind, present=True: signed.append(kind))
    win, page = _cody_page(_cody_facts("claude", claude="Claude Code isn't signed in."))
    words = _texts(page.doc)
    assert any("Needs your Claude plan: connect it above" in w for w in words)      # its row is right there: one Connect
    switch = next(v for v in _views(page.doc) if isinstance(v, AppKit.NSSwitch))
    engine, model = _popups(page.doc)
    assert not switch.isEnabled() and not model.isEnabled()
    assert engine.isEnabled()                         # the other engine can still be picked
    _, page = _cody_page(_cody_facts("codex", codex_="Codex is not installed (it comes with the ChatGPT app). "
                                                     "The user needs to install the ChatGPT app."))
    assert any("Codex comes with the ChatGPT app" in w or "comes with the ChatGPT app" in w for w in _texts(page.doc))
    assert not any(str(b.title()).startswith(("Sign in", "Connect")) for b in _buttons(page.doc))


def test_cody_facts_resolve_the_engine_and_each_ones_problem(fresh_prefs, monkeypatch):
    from mint.agents import claude_code, codex, registry
    monkeypatch.setattr(claude_code, "problem", lambda: "Claude Code isn't signed in.")
    monkeypatch.setattr(codex, "problem", lambda: "")
    agent = dict(CODY, models=["auto"], engine_models={})
    facts = settings_models._cody_facts(agent)
    assert facts["engine"] == "codex" == registry.engine_of(agent)
    assert facts["problems"] == {"claude": "Claude Code isn't signed in.", "codex": ""}


# --- the history rows, icon buttons and the feel of Settings -------------------------------------------------

def _buttons(view, out=None):
    out = [] if out is None else out
    if isinstance(view, AppKit.NSButton):
        out.append(view)
    for sub in view.subviews():
        _buttons(sub, out)
    return out


def _entry_page(width):
    from mint.ui import settings_speech
    win = _window()
    column = settings_window._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, width, 10))
    page = settings_window._Page(win, column, width)
    return win, column, page, settings_speech


LONG = ("So the plan for the launch is to ship the new onboarding on Tuesday and send the announcement on "
        "Wednesday morning. " * 4)
ROW = {"at": 1_700_000_000.0, "text": LONG, "seconds": 8.1, "engine": "local",
       "model": "parakeet-unified-en-0.6b", "ms": 103, "audio": "a.wav"}


@pytest.mark.parametrize("width", [512, 400])
def test_dictation_row_has_icon_buttons_and_a_separate_details_line(fresh_prefs, monkeypatch, width):
    from mint.voice import local_speech
    monkeypatch.setattr(local_speech, "ready", lambda model_id=None: True)
    win, column, page, speech = _entry_page(width)
    page.section()
    speech._history_row(win, page, ROW, {}, lambda: None)
    page.end()
    buttons = [b for b in _buttons(column) if isinstance(b, feel.IconButton)]
    assert sorted(b.accessibilityLabel() for b in buttons) == ["Copy", "Delete", "Transcribe again"]
    assert all(b.toolTip() and b.frame().size.width == feel.SIZE for b in buttons)
    texts = _texts(column)
    assert "8.1 s · Parakeet Unified (English) · 103 ms" in texts          # its own small line
    body = next(t for t in texts if t.startswith("So the plan"))
    assert "103 ms" not in body and "Parakeet" not in body                  # not appended to the words
    # nothing is wider than the card, and the words get the whole width (not a column beside the buttons)
    for field in [v for v in column.subviews()[0].subviews() if isinstance(v, AppKit.NSTextField)]:
        assert field.frame().origin.x + field.frame().size.width <= width - 16 + 0.5, field.stringValue()
    body_field = next(v for v in column.subviews()[0].subviews()
                      if isinstance(v, AppKit.NSTextField) and str(v.stringValue()).startswith("So the plan"))
    assert body_field.frame().size.width >= width - 32 - 0.5
    assert body_field.maximumNumberOfLines() == 3
    assert body_field.toolTip() and body_field.toolTip().startswith("So the plan")       # the whole text on hover


def test_copy_icon_taps_the_trackpad_and_confirms(fresh_prefs, monkeypatch):
    from mint.voice import local_speech
    monkeypatch.setattr(local_speech, "ready", lambda model_id=None: False)
    taps, copied = [], []
    monkeypatch.setattr(feel, "haptic", lambda kind="generic": taps.append(kind))
    win, column, page, speech = _entry_page(512)
    monkeypatch.setattr(speech, "_copy", lambda text: copied.append(text))
    page.section()
    speech._history_row(win, page, dict(ROW, text="Hello Alex"), {}, lambda: None)
    page.end()
    copy = next(b for b in _buttons(column) if b.accessibilityLabel() == "Copy")
    copy.performClick_(None)
    assert copied == ["Hello Alex"]
    assert taps == ["generic", "level"]                         # the press, then "done"
    assert copy.contentTintColor() == AppKit.NSColor.systemGreenColor()      # the green check, for a moment


def test_haptics_use_the_system_performer_and_respect_the_switch(fresh_prefs, monkeypatch):
    calls = []

    class Performer:
        def performFeedbackPattern_performanceTime_(self, pattern, when):
            calls.append(pattern)
    import types
    monkeypatch.setattr(feel, "AppKit", types.SimpleNamespace(
        NSHapticFeedbackManager=types.SimpleNamespace(defaultPerformer=lambda: Performer()),
        NSHapticFeedbackPerformanceTimeDefault=0))
    feel.haptic("alignment")
    feel.haptic("level")
    assert calls == [1, 2]
    prefs.set("haptics", False)
    feel.haptic("generic")
    assert calls == [1, 2]


def test_a_switch_taps_alignment_and_obvious_buttons_become_icons(fresh_prefs, monkeypatch):
    taps = []
    monkeypatch.setattr(feel, "haptic", lambda kind="generic": taps.append(kind))
    win = _window()
    column = _column()
    page = settings_window._Page(win, column, 500)
    page.section()
    switch = win._row_switch(page, "ui_sounds", "Little sounds")
    switch.performClick_(None)
    assert taps == ["alignment"]
    made = win._row_buttons(page, "Folder", [("Open folder", 100, lambda: None), ("Clear history", 110, lambda: None)])
    assert isinstance(made[0], feel.IconButton) and made[0].frame().size.width == feel.SIZE
    assert not isinstance(made[1], feel.IconButton)              # a destructive action keeps its words


def test_tiles_that_do_something_light_up_and_press(fresh_prefs):
    win = _window()
    column = _column()
    page = settings_window._Page(win, column, 500)
    page.section()
    clicks = []
    tiles = win._tiles(page, [{"title": "Zoom", "on_click": lambda t: clicks.append(1)}, {"title": "Plain"}])
    tiles[0].mouseEntered_(None)
    assert tiles[0]._veil is not None
    tiles[0].mouseDown_(None)
    assert clicks == [1]
    assert tiles[0].accessibilityLabel() == "Zoom"


def test_a_dictation_with_a_bad_duration_still_draws(fresh_prefs):
    win, column, page, speech = _entry_page(512)
    page.section()
    speech._history_row(win, page, dict(ROW, seconds=None, audio=""), {}, lambda: None)
    speech._history_row(win, page, dict(ROW, seconds="x", audio=""), {}, lambda: None)
    page.end()
    assert sum(t.startswith("So the plan") for t in _texts(column)) == 2
