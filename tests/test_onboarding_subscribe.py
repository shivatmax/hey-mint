# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The "Connect a subscription" onboarding page: where it sits, how a saved position from before it existed still
lands on the same page, what each card says, and that a sign-in makes that plan Mint's one brain."""
import pytest

try:
    from mint.core import prefs
    from mint.ui import onboarding
except ImportError:                                             # pragma: no cover - the flat private layout
    from mint import onboarding, prefs

from mint.agents import agy_plan, claude_plan, codex_plan


@pytest.fixture
def brain(monkeypatch, tmp_path):
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    monkeypatch.setattr(prefs, "_listeners", [])
    return prefs


def test_the_page_follows_jev_and_the_gemini_key():
    pages = onboarding.PAGES
    assert pages.index("subscribe") == pages.index("jev") + 1 == pages.index("connect") + 2
    assert pages[pages.index("subscribe") + 1] == "voice"


def test_a_position_saved_before_the_page_existed_lands_on_the_same_page():
    for index, name in enumerate(onboarding.LEGACY_PAGES):
        assert onboarding.PAGES[onboarding.resume_page(index)] == name
    assert onboarding.resume_page(None) == 0 and onboarding.resume_page("junk") == 0
    assert onboarding.resume_page(99) == onboarding.PAGES.index("done")
    assert onboarding.resume_page("subscribe") == onboarding.PAGES.index("subscribe")
    assert onboarding.resume_page("nonsense") == 0


def test_resume_prefers_the_saved_name(monkeypatch, brain):
    shown = []
    monkeypatch.setattr(onboarding, "show", lambda page=0: shown.append(page))
    brain.set("onboarding_page", 4)                      # an old install: index 4 was "voice"
    onboarding.resume()
    assert onboarding.PAGES[shown[-1]] == "voice"
    brain.set("onboarding_step", "subscribe")
    onboarding.resume()
    assert onboarding.PAGES[shown[-1]] == "subscribe"


def test_card_words():
    w = onboarding.sub_words
    assert w(None, False) == ("checking", "Checking…")
    assert w({"installed": False, "signed_in": False}, False) == ("missing", "Get the app")
    assert w({"installed": False, "signed_in": False}, False, app="ChatGPT app") == ("missing", "Get the ChatGPT app")
    assert w({"installed": True, "signed_in": False}, False)[0] == "out"
    assert w({"installed": True, "signed_in": True}, False)[0] == "in"
    assert w({"installed": True, "signed_in": True}, True)[0] == "chosen"
    assert w({"installed": True, "signed_in": False}, False, busy=True)[0] == "busy"


def test_three_cards_with_a_download_each():
    names = [c[0] for c in onboarding.SUBSCRIPTIONS]
    assert names == ["google", "claude", "chatgpt"]
    assert set(names) <= set(prefs.BRAINS)
    for name, title, line, symbol, rgb, url, app in onboarding.SUBSCRIPTIONS:
        assert title and line and symbol and len(rgb) == 3 and url.startswith("https://")
        assert "Priya" not in repr((title, line)) and app
        assert not {"cli", "codex", "api", "terminal"} & set((line + " " + app).lower().replace(".", " ").split())


def test_facts_read_each_plans_own_status(monkeypatch):
    monkeypatch.setattr(agy_plan, "status", lambda fresh=False: {"installed": True, "signed_in": True})
    assert onboarding.sub_facts("google") == {"installed": True, "signed_in": True}
    monkeypatch.setattr(claude_plan, "binary", lambda: "")
    assert onboarding.sub_facts("claude") == {"installed": False, "signed_in": False}
    monkeypatch.setattr(codex_plan, "binary", lambda: "/x/codex")
    monkeypatch.setattr(codex_plan, "status", lambda fresh=False: {"loggedIn": True, "authMethod": "apikey"})
    assert onboarding.sub_facts("chatgpt") == {"installed": True, "signed_in": False}      # an API key is not the plan
    monkeypatch.setattr(codex_plan, "status", lambda fresh=False: {"loggedIn": True, "authMethod": "chatgpt"})
    assert onboarding.sub_facts("chatgpt")["signed_in"] is True


def test_signing_in_makes_it_the_brain_and_a_second_pick_switches(monkeypatch, brain):
    told = []
    monkeypatch.setattr(agy_plan, "sign_in", lambda: "https://accounts.google.com/x")
    monkeypatch.setattr(agy_plan, "wait_login", lambda timeout=0: True)
    assert onboarding.sub_sign_in("google", told.append) is True
    assert told == ["https://accounts.google.com/x"] and brain.get("brain") == "google"

    class Done:
        def wait(self, timeout=None):
            return 0
    monkeypatch.setattr(claude_plan, "sign_in", lambda: Done())
    monkeypatch.setattr(claude_plan, "status", lambda fresh=False: {"loggedIn": True})
    assert onboarding.sub_sign_in("claude") is True and brain.get("brain") == "claude"
    onboarding.sub_choose("chatgpt")
    assert brain.get("brain") == "chatgpt"


def test_a_failed_sign_in_keeps_the_brain(monkeypatch, brain):
    monkeypatch.setattr(agy_plan, "sign_in", lambda: "https://accounts.google.com/x")
    monkeypatch.setattr(agy_plan, "wait_login", lambda timeout=0: False)
    assert onboarding.sub_sign_in("google") is False and brain.get("brain") == "gemini"
    monkeypatch.setattr(agy_plan, "sign_in", lambda: "")
    assert onboarding.sub_sign_in("google") is False
    monkeypatch.setattr(codex_plan, "sign_in", lambda: None)
    assert onboarding.sub_sign_in("chatgpt") is False and brain.get("brain") == "gemini"


@pytest.mark.parametrize("dark", [False, True])
def test_the_page_builds_offscreen_with_every_state(monkeypatch, brain, dark):
    AppKit = pytest.importorskip("AppKit")
    facts = {"google": {"installed": True, "signed_in": True}, "claude": {"installed": True, "signed_in": False},
             "chatgpt": {"installed": False, "signed_in": False}}
    monkeypatch.setattr(onboarding, "sub_facts", lambda name: facts[name])
    monkeypatch.setattr(onboarding.AppHelper, "callAfter", lambda f, *a: f(*a))
    brain.set("brain", "google")
    o = onboarding.Onboarding()
    o._build()
    o.window.setAppearance_(AppKit.NSAppearance.appearanceNamed_(
        AppKit.NSAppearanceNameDarkAqua if dark else AppKit.NSAppearanceNameAqua))
    o._go(onboarding.PAGES.index("subscribe"))
    import time
    deadline = time.time() + 5
    def checking():
        return any(str(e["words"].stringValue()).startswith("Checking") for e in o.sub_cards.values())
    # the facts arrive first, the cards redraw right after: wait for both (a busy machine ran the asserts between)
    while (len(o.sub_facts) < 3 or checking()) and time.time() < deadline:
        time.sleep(0.02)
    assert set(o.sub_cards) == {"google", "claude", "chatgpt"}
    words = {n: str(e["words"].stringValue()) for n, e in o.sub_cards.items()}
    assert words["google"] == "Signed in - Mint's brain"
    assert words["claude"] == "Sign in" and words["chatgpt"] == "Get the ChatGPT app"
    assert o.sub_code_box.isHidden() and o.sub_code_go.isHidden()          # the code box only shows mid-sign-in
    o._sub_ask_code()
    assert not o.sub_code_box.isHidden()
    o._sub_cancel()
    assert o.sub_code_box.isHidden()
    assert str(o.next_button.label.stringValue()) == "Continue"             # a plan is chosen
    brain.set("brain", "gemini")
    o._paint_chrome(animated=False)
    assert str(o.next_button.label.stringValue()) == "Skip"
    o._leave()
    o.timer.invalidate()
    o.window.close()
