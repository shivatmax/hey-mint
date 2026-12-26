# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings redesign (6 Dec 2026): every page builds in light and dark, one sign-in row per subscription with Connect
and Disconnect, the plan and keys sheets, no status call on the main thread, skeletons that give way to the real
rows, cached facts, and page keys / aliases / anchors / search that still resolve."""
import sys
import threading
import time
import types

import pytest

try:
    from mint.core import permissions, prefs
    from mint.ui import settings_models, settings_sheets
    from mint.ui import settings as settings_window
    from mint.agents import catalog, claude_code, claude_plan, codex, codex_plan, registry
    from mint.tools import agent_watch, setup_guide
    from mint.core import gemini_keys
    PKG = "mint.agents"
except ImportError:
    from mint import (agent_watch, gemini_keys, permissions, prefs, settings_models, settings_sheets,
                      settings_window, setup_guide)
    from mint.agents import catalog, claude_code, claude_plan, codex, codex_plan, registry
    PKG = "mint.agents"

AppKit = pytest.importorskip("AppKit")


# --- helpers -----------------------------------------------------------------------------------------------------

@pytest.fixture
def fresh_prefs(monkeypatch, tmp_path):
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    monkeypatch.setattr(prefs, "_listeners", [])
    settings_window._FACTS_CACHE.clear()
    yield prefs
    settings_window._FACTS_CACHE.clear()


class FakeAgy(types.ModuleType):
    """agents/agy_plan.py's API (another builder adds it): a stand-in the tests control."""

    MODELS = {"gemini-4-hydrogen-low": "Hydrogen (fast)", "gemini-4-hydrogen-medium": "Hydrogen (balanced)",
              "gemini-4-hydrogen-high": "Hydrogen (best)"}
    DEFAULT_MODEL = "gemini-4-hydrogen-low"

    def __init__(self):
        super().__init__(f"{PKG}.agy_plan")
        self.state = {"installed": True, "signed_in": False, "email": "", "plan": "", "words": "Not signed in"}
        self.pending = False
        self.calls = []

    def binary(self):
        return "/fake/agy" if self.state["installed"] else ""

    def enabled(self):
        return prefs.get("brain") == "google"

    def model(self):
        return prefs.get("google_model") or self.DEFAULT_MODEL

    def status(self, fresh=False):
        self.calls.append(("status", threading.current_thread() is threading.main_thread()))
        return dict(self.state)

    def sign_in(self):
        self.calls.append(("sign_in", threading.current_thread() is threading.main_thread()))
        self.pending = True
        return "https://accounts.google.com/o/oauth2/auth?x=1"

    def login_pending(self):
        return self.pending

    def submit_code(self, text):
        self.calls.append(("submit_code", text, threading.current_thread() is threading.main_thread()))
        self.pending = False
        self.state.update(signed_in=True, email="me@example.com", plan="Google AI Pro", words="Signed in")
        return True

    def cancel_login(self):
        self.calls.append(("cancel_login",))
        self.pending = False

    def sign_out(self):
        self.calls.append(("sign_out", threading.current_thread() is threading.main_thread()))
        self.state.update(signed_in=False)
        return True

    def limits(self, fresh=False):
        return None

    def _forget_status(self):
        pass

    def clear_pauses(self):
        pass


@pytest.fixture
def agy(monkeypatch):
    fake = FakeAgy()
    monkeypatch.setitem(sys.modules, f"{PKG}.agy_plan", fake)
    import mint.agents as agents_pkg
    monkeypatch.setattr(agents_pkg, "agy_plan", fake, raising=False)
    return fake


@pytest.fixture(autouse=True)
def _no_real_readers(monkeypatch):
    """A sheet starts a fresh read of the page's facts behind the cached ones: never the real CLIs or network."""
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_models", lambda self: dict(MODELS))
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_plans", lambda self: {**CODY_FACTS,
                                                                                     **PLANS_SIGNED_OUT})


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
    """Button titles (the window drops trailing dots: "Connect…" shows as "Connect")."""
    return [_plain(b.title()) for b in _buttons(view)]


def _button(view, title):
    return next(b for b in _buttons(view) if _plain(b.title()) == _plain(title))


def _built(win, key, width=540):
    """The page as it is once every read it started has arrived (the first build may show skeletons)."""
    win.page_key = key
    win._build_page(_column(), width)
    for _ in range(3):
        for job in list(win._jobs.values()):
            job["done"].wait(5)
        page = win._build_page(_column(), width)
    return page


PLANS_SIGNED_OUT = {
    "claude": {"installed": True, "status": {"loggedIn": False}, "paused": False, "problem": "", "running": False},
    "chatgpt": {"installed": True, "status": {"loggedIn": False}, "paused": False, "blocked": False, "problem": "",
                "limits": None, "limits_age": None, "login_pending": False, "login_note": ""},
    "google": {"available": True, "installed": True, "status": {"installed": True, "signed_in": False},
               "pending": False, "limits": None},
}
PLANS_SIGNED_IN = {
    "claude": {"installed": True, "status": {"loggedIn": True, "authMethod": "claude.ai", "orgName": "Acme",
                                             "subscriptionType": "team"}, "paused": False, "problem": "",
               "running": False},
    "chatgpt": {"installed": True, "status": {"loggedIn": True, "authMethod": "chatgpt", "plan": "plus"},
                "paused": False, "blocked": False, "problem": "", "limits": None, "limits_age": 10,
                "login_pending": False, "login_note": ""},
    "google": {"available": True, "installed": True, "status": {"installed": True, "signed_in": True,
                                                                "plan": "Google AI Pro", "email": "a@b.c"},
               "pending": False, "limits": None},
}

MODELS = {"gemini_status": {}, "gemini_keys": 1, "keys": {p: "" for p in settings_models.KEYED}, "settings": {},
          "custom": {}, "typesafe": "", "agents": [
              {"name": "Cody", "color": "#10A37F", "runner": "cody", "off": False, "role": "Coding."},
              {"name": "Astra", "color": "#8B7CFF", "role": "Research", "models": ["gemini/x"]}],
          "pals": {}, "codex_models": {"list": [("gpt-6-luna", "GPT-6 Luna")], "selected": ""},
          "cody": {"engine": "claude", "model": "auto", "problems": {"claude": "Claude Code isn't signed in.",
                                                                     "codex": ""}}}
CODING = {"here": {"claude": True, "codex": True}, "hooks": False, "statusline": False, "limits": {}, "mcp": {}}


CODY_FACTS = {"coder": dict(MODELS["agents"][0]), "cody": dict(MODELS["cody"]),
              "codex_models": dict(MODELS["codex_models"])}


def _models_page(monkeypatch, plans, models=None):
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_models", lambda self: dict(models or MODELS))
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_plans", lambda self: {**CODY_FACTS, **plans})
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_coding", lambda self: dict(CODING))
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: None)
    win = _window()
    return win, _built(win, "models")


# --- every page builds, light and dark ----------------------------------------------------------------------------

def _fake_facts(monkeypatch):
    stat = {kind: "allowed" for kind, *_ in permissions.ALL}
    voice = {"active": ["Hey Mint"], "stale": False, "enrolled": False, "enrolled_at": "", "status": "",
             "plain_enrolled": False, "plain_at": "", "inputs": [("", "System default")],
             "outputs": [("", "System default")], "mic_users": []}
    fakes = {
        "general": {"login": False, "can_restart": False},
        "perms_important": {"perms": dict(stat)}, "perms_all": {"perms": dict(stat)},
        "voice": voice, "speaking": {"voices": [], "catalog": []},
        "models": dict(MODELS), "plans": dict(PLANS_SIGNED_OUT), "coding": dict(CODING),
        "accounts": {"telegram": {}, "email": {"mail_accounts": None}},
        "storage": {"folder": "/tmp"},
        "usage": {"rows": [], "daily": [("2026-12-01", 0)] * 14, "claude_limits": {}, "claude_app_limits": {}},
        "help": {"info": {"current": "0.9.4"}, "can_restart": False},
        "brain": {"skills": 2, "reliable": 1, "facts": 3, "fixed": 1},
        "files": {"installed": False}, "meetings": {"recent": []},
    }
    for key, value in fakes.items():
        if hasattr(settings_window.SettingsWindow, f"_facts_{key}"):
            monkeypatch.setattr(settings_window.SettingsWindow, f"_facts_{key}",
                                lambda self, v=value: dict(v) if isinstance(v, dict) else v)
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: None)
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: None)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_every_page_builds_in_light_and_dark(fresh_prefs, monkeypatch, agy, theme):
    _fake_facts(monkeypatch)
    app = AppKit.NSApplication.sharedApplication()
    before = app.appearance()
    app.setAppearance_(AppKit.NSAppearance.appearanceNamed_(
        AppKit.NSAppearanceNameAqua if theme == "light" else AppKit.NSAppearanceNameDarkAqua))
    broken = []
    try:
        for key, title, _ in settings_window.PAGES:
            if key in ("connectors", "speech", "shortcuts", "speaking"):   # real readers of their own (other tests)
                continue
            win = _window()
            words = _texts(_built(win, key).doc)
            if any(w.startswith("This page couldn't load") for w in words):
                broken.append((key, [w for w in words if "couldn't load" in w]))
    finally:
        app.setAppearance_(before)
    assert not broken


def test_page_order_puts_the_notch_and_ai_first_and_meetings_has_its_own_page():
    keys = [k for k, _, _ in settings_window.PAGES]
    assert keys[:3] == ["general", "notch", "models"]
    assert dict((k, t) for k, t, _ in settings_window.PAGES)["models"] == "AI models & agents"
    assert "meetings" in keys and keys.index("meetings") > keys.index("connectors")
    assert len(keys) == len(set(keys))


def test_meetings_rows_left_permissions_for_their_own_page(fresh_prefs, monkeypatch, agy):
    _fake_facts(monkeypatch)
    win = _window()
    storage = _texts(_built(win, "storage").doc)
    assert "Record meetings automatically" not in storage
    meetings = _texts(_built(win, "meetings").doc)
    assert "Record meetings automatically" in meetings          # Essentials (round 2: the rest is in More…)
    prefs.set("settings_advanced", True)
    meetings = _texts(_built(win, "meetings").doc)
    assert "Offer to take notes on calls" in meetings


# --- subscriptions: one row each, Connect and Disconnect -------------------------------------------------------

def _section_rows(doc, words):
    return [w for w in _texts(doc) if w == words]


@pytest.mark.parametrize("plans", [PLANS_SIGNED_OUT, PLANS_SIGNED_IN], ids=["signed-out", "signed-in"])
def test_one_row_per_subscription_and_no_other_sign_in_rows(fresh_prefs, monkeypatch, agy, plans):
    _, page = _models_page(monkeypatch, plans)
    words = _texts(page.doc)
    for title in ("Claude plan", "ChatGPT plan", "Google AI Pro plan"):
        assert words.count(title) == 1, (title, words)
    titles = _titles(page.doc)
    assert "Sign in" not in titles and "Sign out" not in titles         # sign-in happens on the plan rows only
    assert not any(w.startswith("Claude Code · ") for w in words)           # no second Claude account block


def _subscriptions_card(doc):
    label = next(v for v in _views(doc) if isinstance(v, AppKit.NSTextField) and str(v.stringValue()) == "Claude plan")
    return label.superview()


def test_each_subscription_row_offers_connect_or_disconnect(fresh_prefs, monkeypatch, agy):
    _, page = _models_page(monkeypatch, PLANS_SIGNED_OUT)
    card = _subscriptions_card(page.doc)
    assert _titles(card).count("Connect") == 3 and _titles(card).count("Details") == 3
    _, page = _models_page(monkeypatch, PLANS_SIGNED_IN)
    card = _subscriptions_card(page.doc)
    assert _titles(card).count("Disconnect") == 3 and "Connect" not in _titles(card)


def test_subscription_rows_say_connected_with_the_account(fresh_prefs, monkeypatch, agy):
    _, page = _models_page(monkeypatch, PLANS_SIGNED_IN)
    words = " | ".join(_texts(page.doc))
    assert "Acme" in words and "Team plan" in words and "Plus plan" in words and "Google AI Pro" in words


@pytest.mark.parametrize("kind", ["claude", "chatgpt", "google"])
def test_plan_sheet_has_connect_and_disconnect_and_a_model(fresh_prefs, monkeypatch, agy, kind):
    win = _window()
    for plans, enabled in ((PLANS_SIGNED_OUT, "Connect"), (PLANS_SIGNED_IN, "Disconnect")):
        settings_window._FACTS_CACHE["plans"] = (time.monotonic(), (True, dict(plans)))
        monkeypatch.setattr(settings_window.SettingsWindow, "_facts_plans", lambda self, p=plans: {**CODY_FACTS, **p})
        win._jobs.clear()
        sheet = settings_models.open_plan_sheet(win, kind, present=False)
        buttons = {_plain(b.title()): b for b in _buttons(sheet.doc)}
        assert "Connect" in buttons and "Disconnect" in buttons, buttons
        assert buttons[enabled].isEnabled()
        other = "Disconnect" if enabled == "Connect" else "Connect"
        assert not buttons[other].isEnabled()
        assert any(isinstance(v, AppKit.NSPopUpButton) for v in _views(sheet.doc))   # the model
        done = [b for b in _buttons(sheet.panel.contentView()) if _plain(b.title()) == "Done"]
        assert done


def test_google_sheet_paste_box_prefills_and_never_submits_by_itself(fresh_prefs, monkeypatch, agy):
    assert settings_models.clipboard_code("4/0AbCdEfGh-ijkl_mnop") == "4/0AbCdEfGh-ijkl_mnop"
    url = "https://antigravity.google/oauth-callback?code=4/0Abc&state=xyz"
    assert settings_models.clipboard_code(url) == url
    assert settings_models.clipboard_code("hello there, this is a sentence") == ""
    assert settings_models.clipboard_code("https://example.com/?code=1") == ""
    monkeypatch.setattr(settings_models, "_clipboard_text", lambda: url)
    ran = []
    monkeypatch.setattr(settings_models, "_in_background", lambda work: ran.append(work))
    agy.pending = True
    plans = dict(PLANS_SIGNED_OUT, google=dict(PLANS_SIGNED_OUT["google"], pending=True))
    settings_window._FACTS_CACHE["plans"] = (time.monotonic(), (True, plans))
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_plans", lambda self: {**CODY_FACTS, **plans})
    win = _window()
    sheet = settings_models.open_plan_sheet(win, "google", present=False)
    assert "Paste the code Google shows" in " ".join(_texts(sheet.doc))
    fields = [v for v in _views(sheet.doc) if isinstance(v, AppKit.NSTextField) and v.isEditable()]
    assert [str(f.stringValue()) for f in fields] == [url]
    assert not [c for c in agy.calls if c[0] == "submit_code"]            # nothing sent yet
    submit = _button(sheet.doc, "Submit")
    sheet._changed(submit)
    assert ran, "Submit hands the code to a thread"
    threading.Thread(target=ran[0]).start()
    for _ in range(50):
        if any(c[0] == "submit_code" for c in agy.calls):
            break
        time.sleep(0.02)
    sent = [c for c in agy.calls if c[0] == "submit_code"]
    assert sent and sent[0][1] == url and sent[0][2] is False             # off the main thread


def test_brain_popup_offers_every_plan_and_says_which_are_not_connected(fresh_prefs, monkeypatch, agy):
    _, page = _models_page(monkeypatch, PLANS_SIGNED_OUT)
    popup = next(v for v in _views(page.doc) if isinstance(v, AppKit.NSPopUpButton)
                 and "Gemini (default)" in [str(t) for t in v.itemTitles()])
    titles = [str(t) for t in popup.itemTitles()]
    assert len(titles) == 4 and titles[0] == "Gemini (default)"
    assert any(t.startswith("Google AI Pro plan") for t in titles)


def test_cody_problem_points_to_the_subscription_not_a_second_sign_in(fresh_prefs, monkeypatch, agy):
    opened = []
    monkeypatch.setattr(settings_models, "open_plan_sheet", lambda win, kind, present=True: opened.append(kind))
    win, page = _models_page(monkeypatch, PLANS_SIGNED_OUT)
    connect = _button(page.doc, "Connect Claude plan…")
    win._changed(connect)
    assert opened == ["claude"]


def test_api_keys_are_compact_and_add_or_remove_opens_the_keys_sheet(fresh_prefs, monkeypatch, agy):
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyTESTKEY1234")
    opened = []
    monkeypatch.setattr(settings_models, "open_keys_sheet", lambda win, present=True: opened.append(True))
    win, page = _models_page(monkeypatch, PLANS_SIGNED_OUT)
    titles = _titles(page.doc)
    assert "Remove" not in titles and "Change" not in titles and "Test" not in titles
    win._changed(_button(page.doc, "Add or remove keys…"))
    assert opened == [True]


def test_keys_sheet_lists_every_provider_with_add_change_remove(fresh_prefs, monkeypatch, agy):
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyTESTKEY1234")
    settings_window._FACTS_CACHE["models"] = (time.monotonic(), (True, dict(MODELS)))
    win = _window()
    sheet = settings_models.open_keys_sheet(win, present=False)
    words = _texts(sheet.doc)
    for name in ("OpenAI", "Groq", "xAI Grok", "TypeSafe (Jev)"):
        assert name in words, name
    titles = _titles(sheet.doc)
    assert "Change" in titles and "Remove" in titles and "Add key" in titles


def test_backups_come_right_after_api_keys(fresh_prefs, monkeypatch, agy):
    _, page = _models_page(monkeypatch, PLANS_SIGNED_OUT)
    words = _texts(page.doc)
    order = [w for w in words if w in ("API keys", "Backups", "Subscriptions", "Thinking brain", "Agents")]
    assert order[:3] == ["API keys", "Backups", "Subscriptions"]


# --- nothing slow on the main thread ------------------------------------------------------------------------------

def test_status_calls_never_run_on_the_main_thread(fresh_prefs, monkeypatch, agy, tmp_path):
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_models",
                        lambda self: settings_models.facts())
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_plans",
                        lambda self: settings_models.plan_facts())
    hits = []

    def spy(name, result):
        def call(*a, **k):
            hits.append((name, threading.current_thread() is threading.main_thread()))
            return result() if callable(result) else result
        return call
    monkeypatch.setattr(claude_plan, "binary", lambda: "/fake/claude")
    monkeypatch.setattr(claude_plan, "status", spy("claude_plan.status", {"loggedIn": False}))
    monkeypatch.setattr(claude_plan, "problem", spy("claude_plan.problem", ""))
    monkeypatch.setattr(codex_plan, "binary", lambda: "/fake/codex")
    monkeypatch.setattr(codex_plan, "status", spy("codex_plan.status", {"loggedIn": False}))
    monkeypatch.setattr(codex_plan, "problem", spy("codex_plan.problem", ""))
    monkeypatch.setattr(codex_plan, "limits_cached", lambda: None)
    monkeypatch.setattr(registry, "engine_problem", spy("registry.engine_problem", ""))
    monkeypatch.setattr(registry, "default_engine", spy("registry.default_engine", "claude"))
    monkeypatch.setattr(registry, "load", lambda: [dict(MODELS["agents"][0])])
    monkeypatch.setattr(claude_code, "problem", spy("claude_code.problem", ""))
    monkeypatch.setattr(codex, "problem", spy("codex.problem", ""))
    monkeypatch.setattr(permissions, "snapshot", spy("permissions.snapshot", lambda: {}))
    monkeypatch.setattr(agent_watch, "installed", spy("agent_watch.installed", {"claude": True, "codex": False}))
    monkeypatch.setattr(agent_watch, "refresh_live", lambda *a, **k: None)
    monkeypatch.setattr(agent_watch, "refresh_claude", lambda *a, **k: "")
    monkeypatch.setattr(agent_watch, "claude_account", lambda *a, **k: {})
    monkeypatch.setattr(catalog, "refresh_lists", lambda: None)
    monkeypatch.setattr(gemini_keys, "status", spy("gemini_keys.status", {}))
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: None)
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: None)
    monkeypatch.setattr(settings_models, "_in_background", lambda work: None)
    win = _window()
    for key in ("general", "models", "storage"):
        _built(win, key)
    for kind in ("claude", "chatgpt", "google"):
        settings_models.open_plan_sheet(win, kind, present=False)
    settings_models.open_keys_sheet(win, present=False)
    assert hits, "the readers ran"
    on_main = [name for name, main in hits if main]
    assert not on_main, on_main
    assert not [c for c in agy.calls if c[-1] is True and c[0] == "status"]


# --- skeletons and the facts cache --------------------------------------------------------------------------------

def test_skeleton_shows_while_slow_then_the_real_rows(fresh_prefs, monkeypatch):
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: None)
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: None)
    release = threading.Event()

    def slow(self):
        release.wait(5)
        return {"skills": 4, "reliable": 2, "facts": 9, "fixed": 3}
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_brain", slow)
    win = _window()
    win.page_key = "brain"
    started = time.monotonic()
    doc = win._build_page(_column(), 520).doc
    assert time.monotonic() - started < 0.5, "the main thread waited for a slow read"
    bones = [v for v in _views(doc) if isinstance(v, settings_window._SettingsSkeleton)]
    assert bones, "a skeleton stands in for the page"
    assert "Loading…" not in _texts(doc)
    assert any(b.layer() is not None and b.layer().animationKeys() for b in bones), "it shimmers"
    release.set()
    win._jobs["brain"]["done"].wait(5)
    doc = win._build_page(_column(), 520).doc
    assert not [v for v in _views(doc) if isinstance(v, settings_window._SettingsSkeleton)]
    assert "4 learned how-tos (2 reliable)" in _texts(doc)


def test_skeleton_keeps_the_shape_of_the_last_build(fresh_prefs, monkeypatch):
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: None)
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: None)
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_brain",
                        lambda self: {"skills": 1, "reliable": 1, "facts": 1, "fixed": 1})
    win = _window()
    real = _built(win, "brain")
    shape = settings_window._SHAPES["brain"]
    assert [title for title, _ in shape] == ["Skills", "Memory"]
    settings_window._FACTS_CACHE.clear()
    release = threading.Event()
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_brain",
                        lambda self: (release.wait(5), {"skills": 1, "reliable": 1, "facts": 1, "fixed": 1})[1])
    win = _window()
    win.page_key = "brain"
    skeleton = win._build_page(_column(), 540)
    assert abs(skeleton.y - real.y) < 40, (skeleton.y, real.y)     # the same height, give or take the notes
    release.set()


def test_cached_facts_build_at_once_and_refresh_behind(fresh_prefs, monkeypatch):
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: None)
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: None)
    reads = []

    def read(self):
        reads.append(time.monotonic())
        time.sleep(0.4)
        return {"skills": len(reads), "reliable": 0, "facts": 0, "fixed": 0}
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_brain", read)
    win = _window()
    _built(win, "brain")
    for job in win._jobs.values():
        job["done"].wait(5)
    cached = settings_window._FACTS_CACHE["brain"][1][1]["skills"]
    before = len(reads)
    other = _window()                                    # a new window (closed and opened again): the cache stays
    other.page_key = "brain"
    started = time.monotonic()
    doc = other._build_page(_column(), 520).doc
    assert time.monotonic() - started < 0.2
    assert f"{cached} learned how-tos (0 reliable)" in _texts(doc)      # the cached facts, at once
    assert not [v for v in _views(doc) if isinstance(v, settings_window._SettingsSkeleton)]
    other._jobs["brain"]["done"].wait(5)
    assert len(reads) == before + 1                      # and a fresh read behind it


# --- keys, aliases, anchors, search -------------------------------------------------------------------------------

def test_old_keys_aliases_and_anchors_resolve():
    keys = {k for k, _, _ in settings_window.PAGES}
    for old, new in {"audio": "voice", "apple_shortcuts": "shortcuts", "apps": "connectors", "models": "models",
                     "permissions": "storage", "privacy": "storage", "meetings": "meetings", "agents": "models",
                     "subscriptions": "models", "dictation": "speech", "": "general", "nope": "general"}.items():
        assert settings_window.page_for(old) == new, old
    for anchor, page in settings_window.ANCHOR_PAGES.items():
        assert page in keys, anchor
    assert settings_window.ANCHOR_PAGES["keys"] == "models"


def test_setup_guide_features_open_a_real_page():
    keys = {k for k, _, _ in settings_window.PAGES}
    for feature in setup_guide.FEATURES:
        page = settings_window.page_for(settings_window.ANCHOR_PAGES.get(feature.anchor, feature.page))
        assert page in keys, feature.id


def test_select_follows_a_moved_anchor(fresh_prefs):
    win = _window()
    win.select("accounts", anchor="keys")
    assert win.page_key == "models"
    win.select("storage", anchor="meetings")
    assert win.page_key == "meetings"


@pytest.mark.parametrize("query,page", [("wake", "voice"), ("theme", "looks"), ("claude", "models"),
                                        ("api key", "models"), ("telegram", "accounts"), ("record", "meetings"),
                                        ("permission", "storage"), ("language", "speaking"),
                                        ("backup", "models"), ("update", "help")])
def test_search_finds_the_page(query, page):
    found = settings_window.search(query)
    assert found and found[0][0] == page, found[:3]


@pytest.mark.parametrize("query", ["microphone sensitivity", "mic wake word", "microphone phrase", "mic lock", "listening"])
def test_the_voice_page_is_still_found_by_its_old_name(query):
    assert settings_window.search(query)[0][0] == "voice"


def test_search_with_nothing_typed_finds_nothing():
    assert settings_window.search("") == [] and settings_window.search("   ") == []


def test_sidebar_search_lists_results_and_opens_one(fresh_prefs, monkeypatch, agy):
    _fake_facts(monkeypatch)
    monkeypatch.setattr(settings_window.SettingsWindow, "_front", lambda self: None)
    monkeypatch.setattr(settings_window.SettingsWindow, "_perm_watch", lambda self, gen: None)
    win = settings_window.SettingsWindow({"audio_status": lambda: "ok"})
    win.show("general")
    try:
        groups = [v for v in win._sidebar_items.subviews() if isinstance(v, settings_window._SettingsSideItem)]
        assert len(groups) == 1 + len(settings_window.SIDE_ROWS)
        win._search_field.setStringValue_("wake")
        win._searched(win._search_field)
        found = [v for v in win._sidebar_items.subviews() if isinstance(v, settings_window._SettingsSideItem)]
        assert found and found[0].key == "voice"
        assert "Wake word" in _texts(win._sidebar_items)
        found[0].mouseDown_(None)
        assert win.page_key == "voice" and str(win._search_field.stringValue()) == ""
        assert len([v for v in win._sidebar_items.subviews()
                    if isinstance(v, settings_window._SettingsSideItem)]) == 1 + len(settings_window.SIDE_ROWS)
    finally:
        win.window.close()


# --- the screen probe never holds a page (reported 6 Dec: "Still loading…" for 30-60 s) -------------------------

def test_a_stalled_screen_probe_never_holds_general_or_permissions(fresh_prefs, monkeypatch):
    import Quartz
    try:
        from mint.screen import vision
    except ImportError:
        from mint import vision
    stuck = threading.Event()
    probes = []

    def hangs():
        probes.append(threading.current_thread() is threading.main_thread())
        stuck.wait(10)                             # CGWindowListCreateImage hanging, as on macOS 27
        return False
    monkeypatch.setattr(vision, "sees_other_apps", hangs)
    monkeypatch.setattr(Quartz, "CGPreflightScreenCaptureAccess", lambda: True)
    monkeypatch.setattr(permissions, "_blind_seen", {"at": -1e9, "blind": False})
    monkeypatch.setattr(permissions, "_blind_job", {"thread": None, "done": None, "started": -1e9})
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_general", lambda self: {"login": False,
                                                                                       "can_restart": False})
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_storage", lambda self: {"folder": "/tmp"})
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: None)
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: None)
    try:
        for key in ("general", "storage"):
            win = _window()
            win.page_key = key
            started = time.monotonic()
            doc = win._build_page(_column(), 520).doc
            assert time.monotonic() - started < 1.0, key
            if key == "storage":                       # a skeleton, or rows that say Checking…, or all of them already (the read is quick now)
                assert any(isinstance(v, settings_window._SettingsSkeleton) for v in _views(doc)) or \
                    {"Screen Recording ✓", "Checking…"} & set(_texts(doc))
            for job in list(win._jobs.values()):
                assert job["done"].wait(4.0), f"{key}: a permissions read waited on the screen probe"
            words = _texts(win._build_page(_column(), 520).doc)
            assert not any(w in ("Loading…", "Still loading…") for w in words)
            if key == "storage":
                assert "Screen Recording ✓" in words and "Permissions" in words      # an allowed chip
        assert len(probes) == 1 and probes == [False]          # one probe, on its own thread, never repeated
    finally:
        stuck.set()
        thread = permissions._blind_job["thread"]
        if thread is not None:
            thread.join(5)


def test_one_slow_permission_kind_does_not_hold_the_others(monkeypatch):
    monkeypatch.setattr(permissions, "KIND_TIMEOUT", 0.3)
    release = threading.Event()

    def status(kind, asked=(), wait=0.0):
        if kind == "automation":
            release.wait(5)
        return "allowed"
    monkeypatch.setattr(permissions, "status", status)
    started = time.monotonic()
    snap = permissions.snapshot()
    release.set()
    assert time.monotonic() - started < 1.0
    assert snap["microphone"] == "allowed" and snap["automation"] in ("ask", "allowed", "denied", "checking")


def test_raw_files_live_in_the_advanced_sheet_only(fresh_prefs, monkeypatch):
    _fake_facts(monkeypatch)
    prefs.set("settings_advanced", True)                  # even with every setting shown
    win = _window()
    words = _texts(_built(win, "help").doc)
    assert "Edit settings as text" not in words and "The settings file" not in words
    assert "Advanced" in words
    opened = []
    monkeypatch.setattr(settings_sheets, "open_sheet", lambda owner, title, fill, **k: opened.append(title))
    win._changed(_button(_built(win, "help").doc, "Show…"))
    assert opened == ["Advanced"]


def test_codex_limits_moved_to_the_usage_page(fresh_prefs, monkeypatch):
    now = time.time()
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_usage", lambda self: {
        "rows": [], "daily": [("2026-12-01", 0)] * 14, "claude_limits": {}, "claude_app_limits": {},
        "codex_limits": {"5h": 10.0, "week": 50.0, "at": now - 30}})
    win = _window()
    doc = _built(win, "usage").doc
    assert "Codex · your plan" in _texts(doc)
    try:
        from mint.ui import settings_art
    except ImportError:
        from mint import settings_art
    assert [(m.label, m.used) for m in _views(doc) if isinstance(m, settings_art.UsageMeter)] == \
        [("5 hours", 10.0), ("Week", 50.0)]


def test_keys_sheet_leaves_every_row_title_room(fresh_prefs, monkeypatch, agy):
    """A row with a badge and three buttons squeezed its title to one letter in a narrow sheet (6 Dec)."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-abcdefgh1234")
    settings_window._FACTS_CACHE["models"] = (time.monotonic(), (True, dict(MODELS)))
    sheet = settings_models.open_keys_sheet(_window(), present=False)
    for label in (v for v in _views(sheet.doc) if isinstance(v, AppKit.NSTextField)):
        if str(label.stringValue()) in ("OpenAI", "Anthropic (Claude)", "TypeSafe (Jev)", "Key 1"):
            assert label.frame().size.width >= 180, (str(label.stringValue()), label.frame().size.width)


# --- audit round 1 (threading) ------------------------------------------------------------------------------------

def test_a_failed_read_in_a_sheet_says_so_and_does_not_poll(fresh_prefs, monkeypatch, agy):
    reads, later = [], []

    def broken(self):
        reads.append(1)
        raise RuntimeError("the CLI said no")
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_plans", broken)
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: later.append(a))
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: None)
    monkeypatch.setattr(settings_window, "LOAD_WAIT", 30)     # the read is in before the sheet draws, on a busy Mac too
    win = _window()
    sheet = settings_models.open_plan_sheet(win, "claude", present=False)
    for job in win._jobs.values():
        job["done"].wait(5)
    sheet.presented = True
    sheet.refresh()
    assert any("couldn't load" in w and "the CLI said no" in w for w in _texts(sheet.doc))
    assert not later, "a failed read must not be polled again and again"


def test_an_older_read_never_overwrites_newer_facts(fresh_prefs, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_brain",
                        lambda self: (release.wait(5), {"skills": 1, "reliable": 0, "facts": 0, "fixed": 0})[1])
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: None)
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: None)
    win = _window()
    win.page_key = "brain"
    win._facts("brain")
    old = win._jobs["brain"]
    win._put_facts("brain", {"skills": 9, "reliable": 0, "facts": 0, "fixed": 0})
    release.set()
    old["done"].wait(5)
    assert settings_window._FACTS_CACHE["brain"][1][1]["skills"] == 9


def test_the_permissions_watch_waits_while_the_user_types(fresh_prefs, monkeypatch):
    win = _window()
    refreshed, later = [], []
    win.refresh = lambda keep_scroll=False: refreshed.append(keep_scroll)
    win.window = type("W", (), {"isVisible": lambda self: True})()
    win.page_key = "general"
    win._perm_seen = ("important", {"microphone": "ask"})
    monkeypatch.setattr(win, "_typing", lambda: True)
    monkeypatch.setattr(win, "_background", lambda label, work, then=None: then({"microphone": "allowed"}))
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: later.append(a))
    win._perm_check()
    assert refreshed == [] and later, "no rebuild while typing: it waits"
    monkeypatch.setattr(win, "_typing", lambda: False)
    later[-1][1](*later[-1][2:])
    assert refreshed == [True]


def test_a_hung_permission_kind_is_not_asked_again_while_it_hangs(monkeypatch):
    monkeypatch.setattr(permissions, "KIND_TIMEOUT", 0.2)
    monkeypatch.setattr(permissions, "_inflight", {})
    release = threading.Event()
    asked = []

    def status(kind, asked_=(), wait=0.0):
        if kind == "automation":
            asked.append(kind)
            release.wait(5)
        return "allowed"
    monkeypatch.setattr(permissions, "status", status)
    try:
        permissions.snapshot()
        permissions.snapshot()
        permissions.snapshot()
        assert asked == ["automation"]
    finally:
        release.set()


# --- audit round 1 (UI flow) --------------------------------------------------------------------------------------

def test_a_failed_chatgpt_or_google_sign_in_says_why(fresh_prefs, monkeypatch, agy):
    plans = dict(PLANS_SIGNED_OUT,
                 chatgpt=dict(PLANS_SIGNED_OUT["chatgpt"], login_note="Sign-in failed: port 1455 is busy."),
                 google=dict(PLANS_SIGNED_OUT["google"], login_note="Google sign-in timed out."))
    _, page = _models_page(monkeypatch, plans)
    words = " | ".join(_texts(page.doc))
    assert "port 1455 is busy" in words and "Google sign-in timed out" in words
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_plans", lambda self: {**CODY_FACTS, **plans})
    settings_window._FACTS_CACHE["plans"] = (time.monotonic(), (True, plans))
    sheet = settings_models.open_plan_sheet(_window(), "chatgpt", present=False)
    assert any("port 1455 is busy" in w for w in _texts(sheet.doc))


def test_a_google_sign_in_that_opens_nothing_says_so_and_opens_no_sheet(fresh_prefs, monkeypatch, agy):
    said, sheets = [], []
    agy.sign_in = lambda: ""
    agy.login_note = lambda: "Antigravity printed no sign-in link."
    monkeypatch.setattr(settings_models, "_in_background", lambda work: work())
    monkeypatch.setattr(settings_models.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    monkeypatch.setattr(settings_models.AppHelper, "callLater", lambda delay, fn, *a: None)
    monkeypatch.setattr(settings_models, "_confirm", lambda title, text="", only_ok=False: said.append(text))
    monkeypatch.setattr(settings_models, "_show_plan_sheet", lambda win, kind: sheets.append(kind))
    monkeypatch.setattr(settings_models, "plan_facts", lambda: dict(PLANS_SIGNED_OUT))
    settings_models.plan_connect(_window(), "google")
    assert said == ["Antigravity printed no sign-in link."] and sheets == []
    agy.sign_in = lambda: "https://accounts.google.com/x"
    waited = []
    agy.wait_login = lambda timeout=600: waited.append(timeout) or False
    settings_models.plan_connect(_window(), "google")
    assert sheets == ["google"] and waited                 # the sheet for the code, and a reload when it ends


# --- audit round 2 (threading) ------------------------------------------------------------------------------------

def test_many_permission_changes_while_typing_rebuild_once(fresh_prefs, monkeypatch):
    win = _window()
    refreshed, later = [], []
    win.refresh = lambda keep_scroll=False: refreshed.append(keep_scroll)
    win.window = type("W", (), {"isVisible": lambda self: True})()
    win.page_key = "general"
    typing = [True]
    monkeypatch.setattr(win, "_typing", lambda: typing[0])
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: later.append(a))
    for n in range(5):
        win._perm_seen = ("important", {"microphone": "ask"})
        monkeypatch.setattr(win, "_background", lambda label, work, then=None: then({"microphone": "allowed"}))
        win._perm_busy = False
        win._perm_check()
    typing[0] = False
    while later:
        call = later.pop(0)
        call[1](*call[2:])
    assert refreshed == [True]


def test_a_focused_field_does_not_hold_news_back_forever(fresh_prefs, monkeypatch):
    win = _window()
    refreshed, later = [], []
    win.refresh = lambda keep_scroll=False: refreshed.append(keep_scroll)
    win.window = type("W", (), {"isVisible": lambda self: True})()
    monkeypatch.setattr(win, "_typing", lambda: True)
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: later.append(a))
    win._refresh_when_free()
    for _ in range(100):
        if not later:
            break
        call = later.pop(0)
        call[1](*call[2:])
    assert refreshed == [True], "after a while the page is rebuilt anyway"


def test_the_newest_plans_read_wins(fresh_prefs, monkeypatch):
    slow, results = threading.Event(), []
    reads = iter([("old", slow), ("new", None)])

    def plan_facts():
        name, wait = next(reads)
        if wait is not None:
            wait.wait(5)
        return {"which": name}
    monkeypatch.setattr(settings_models, "plan_facts", plan_facts)
    monkeypatch.setattr(settings_models.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    win = _window()
    win._put_facts = lambda key, facts: results.append(facts["which"])
    threads = []
    monkeypatch.setattr(settings_models, "_in_background",
                        lambda work: threads.append(threading.Thread(target=work)) or threads[-1].start())
    settings_models._reload_plans(win)
    time.sleep(0.05)
    settings_models._reload_plans(win)
    threads[1].join(5)
    slow.set()
    threads[0].join(5)
    assert results == ["new"]


# --- audit round 2 (UI flow) --------------------------------------------------------------------------------------

def test_a_second_google_connect_while_one_waits_is_no_error(fresh_prefs, monkeypatch, agy):
    said, reloads = [], []
    agy.pending = True
    agy.sign_in = lambda: ""                               # its link isn't printed yet
    agy.login_note = lambda: ""
    monkeypatch.setattr(settings_models, "_in_background", lambda work: work())
    monkeypatch.setattr(settings_models.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    monkeypatch.setattr(settings_models.AppHelper, "callLater", lambda delay, fn, *a: None)
    monkeypatch.setattr(settings_models, "_confirm", lambda title, text="", only_ok=False: said.append(text))
    monkeypatch.setattr(settings_models, "_reload_plans", lambda win, then=None: reloads.append(then))
    settings_models.plan_connect(_window(), "google")
    assert said == [] and reloads, "no false error; the page shows the waiting sign-in"


def test_a_sign_in_note_never_hides_a_more_precise_problem():
    info = dict(PLANS_SIGNED_OUT["chatgpt"], paused=True, login_note="Sign-in timed out after 10 minutes.")
    assert "refused" in settings_models.plan_state("chatgpt", info)["trouble"]


def test_submitting_the_code_waits_for_the_login_when_nobody_else_does(fresh_prefs, monkeypatch, agy):
    waited, reloads = [], []
    agy.pending = True
    agy.wait_login = lambda timeout=600: waited.append(timeout) or True
    monkeypatch.setattr(settings_models, "_in_background", lambda work: work())
    monkeypatch.setattr(settings_models.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    monkeypatch.setattr(settings_models, "_reload_plans", lambda win, then=None: reloads.append(1))
    monkeypatch.setattr(settings_models, "_clipboard_text", lambda: "4/0AbCdEfGh-ijkl_mnop")
    monkeypatch.setattr(settings_models, "_google_waiter", [None])
    plans = dict(PLANS_SIGNED_OUT, google=dict(PLANS_SIGNED_OUT["google"], pending=True))
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_plans", lambda self: {**CODY_FACTS, **plans})
    settings_window._FACTS_CACHE["plans"] = (time.monotonic(), (True, plans))
    sheet = settings_models.open_plan_sheet(_window(), "google", present=False)
    sheet._changed(_button(sheet.doc, "Submit"))
    assert waited and reloads


# --- audit round 3 (UI flow) --------------------------------------------------------------------------------------

def test_a_new_google_sign_in_is_watched_even_while_the_old_waiter_ends(fresh_prefs, monkeypatch, agy):
    """Cancel, then Connect again while the first waiter is still winding down: the new login is waited for."""
    monkeypatch.setattr(settings_models, "_google_waiter", [None])
    monkeypatch.setattr(settings_models, "_reload_plans", lambda win, then=None: None)
    first_may_end, waits = threading.Event(), []
    pending = [True]

    def wait_login(timeout=600):
        waits.append(threading.current_thread().name)
        if len(waits) == 1:
            first_may_end.wait(5)                  # the old (cancelled) login winding down
        else:
            pending[0] = False                     # the new login ends
        return False
    agy.wait_login = wait_login
    agy.login_pending = lambda: pending[0]
    old = threading.Thread(target=settings_models._wait_google, args=(_window(), agy), name="old-waiter")
    old.start()
    while not waits:
        time.sleep(0.01)
    settings_models._wait_google(_window(), agy)    # the new Connect: the old waiter is still alive
    first_may_end.set()
    old.join(5)
    assert len(waits) == 2, waits                  # the new login was waited for (by the old waiter)


def test_googles_sign_in_note_beats_a_generic_could_not_check():
    info = {"available": True, "installed": True, "pending": False,
            "status": {"installed": True, "signed_in": False, "problem": "unknown",
                       "words": "Mint couldn't check the Google sign-in just now"},
            "login_note": "Sign-in timed out after 10 minutes. Press Sign in to try again."}
    assert "timed out" in settings_models.plan_state("google", info)["trouble"]


def test_an_older_plans_answer_shows_when_the_newer_read_fails(fresh_prefs, monkeypatch):
    slow, results = threading.Event(), []
    reads = iter(["old", "boom"])

    def plan_facts():
        name = next(reads)
        if name == "boom":
            raise RuntimeError("CLI crashed")
        slow.wait(5)
        return {"which": name}
    monkeypatch.setattr(settings_models, "plan_facts", plan_facts)
    monkeypatch.setattr(settings_models.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    win = _window()
    win._put_facts = lambda key, facts: results.append(facts["which"])
    threads = []
    monkeypatch.setattr(settings_models, "_in_background",
                        lambda work: threads.append(threading.Thread(target=work)) or threads[-1].start())
    settings_models._reload_plans(win)
    time.sleep(0.05)
    settings_models._reload_plans(win)
    threads[1].join(5)
    slow.set()
    threads[0].join(5)
    assert results == ["old"]


def test_closing_the_window_forgets_a_waiting_rebuild(fresh_prefs):
    win = _window()
    win._free_wanted, win._free_waiting, win._typed_at = [None], True, time.monotonic()
    win._closed()
    assert win._free_wanted == [] and not win._free_waiting and win._typed_at < 0


def test_slow_parts_of_one_page_share_one_wait_not_one_each(fresh_prefs, monkeypatch):
    """Perf (6 Dec): AI models & agents reads its page, then Subscriptions and the coding pop-ups; each part waited
    LOAD_WAIT on the main thread, one after the other (~150 ms blocked on a first visit). One build waits LOAD_WAIT in all."""
    monkeypatch.setattr(settings_window.AppHelper, "callAfter", lambda fn, *a: None)
    monkeypatch.setattr(settings_window.AppHelper, "callLater", lambda *a: None)
    release = threading.Event()

    def slow(self):
        release.wait(5)
        return {}
    monkeypatch.setattr(settings_window.SettingsWindow, "_facts_models", lambda self: dict(MODELS))
    for key in ("plans", "coding"):
        monkeypatch.setattr(settings_window.SettingsWindow, f"_facts_{key}", slow)
    monkeypatch.setattr(settings_window, "LOAD_WAIT", 0.2)
    # Time moves only when the main thread waits, so how long this Mac takes to draw the page does not count.
    now, waited = [1000.0], []

    class Clock:
        def monotonic(self):
            return now[0]

        def __getattr__(self, name):
            return getattr(time, name)
    monkeypatch.setattr(settings_window, "time", Clock())
    start_read = settings_window.SettingsWindow._start_read

    def timed_read(self, key, reader):
        job = start_read(self, key, reader)
        if key in ("plans", "coding"):
            def wait(timeout=None):
                waited.append(timeout)
                now[0] += timeout
                return False
        else:
            real = job["done"].wait

            def wait(timeout=None):
                return real(30)                      # the quick part: there, however busy this Mac is
        job["done"].wait = wait
        return job
    monkeypatch.setattr(settings_window.SettingsWindow, "_start_read", timed_read)
    win = _window()
    win.page_key = "models"
    try:
        win._build_page(_column(), 520)
        # outside a build (a sheet opening) a read gets its own full wait again
        assert win._wait_left() == 0.2
    finally:
        release.set()
    assert len(waited) >= 2, "both slow parts were read by this build"
    # one shared wait is 0.2 s, one wait each would be 0.4 s
    assert abs(sum(waited) - 0.2) < 1e-6, f"the slow parts blocked the main thread for {waited} s (0.2 s in all)"
