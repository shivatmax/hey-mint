# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Setup's "use apps by itself" page: off unless chosen, as easy to skip as to accept, honest about missing
permissions, and three harmless things to say once it is on."""
import re

import pytest

pytest.importorskip("AppKit")
try:
    from mint.core import prefs
    from mint.ui import onboarding
except ImportError:                                             # pragma: no cover - the flat private layout
    from mint import onboarding, prefs


@pytest.fixture
def page(monkeypatch, tmp_path):
    import AppKit
    AppKit.NSApplication.sharedApplication()
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    monkeypatch.setattr(prefs, "_listeners", [])
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    allowed = {"accessibility", "screen"}
    monkeypatch.setattr(onboarding.Onboarding, "_status",
                        lambda self, kind: "allowed" if kind in allowed else "ask")
    o = onboarding.Onboarding()
    monkeypatch.setattr(o, "_drift", lambda page, animated=True: None)
    o._build()
    o._go(onboarding.PAGES.index("apps"))
    o.allowed = allowed
    yield o
    o._leave()
    o.timer.invalidate()
    o.window.close()


def _words(view) -> str:
    out = []
    if hasattr(view, "stringValue") and not view.isHidden():
        out.append(str(view.stringValue()))
    out += [_words(v) for v in view.subviews() if not v.isHidden()]
    return " ".join(out)


def test_it_comes_right_after_permissions():
    assert onboarding.PAGES.index("apps") == onboarding.PAGES.index("permissions") + 1


def test_off_until_chosen_and_skipping_is_as_easy(page):
    words = _words(page.view)
    assert re.search("sending, deleting or paying", words) and re.search("Esc twice", words)
    yes, no = page.apps_yes, page.apps_no
    assert yes.frame().size == no.frame().size and yes.frame().origin.y == no.frame().origin.y
    assert page.next_button.isHidden()                      # no third button pushing one way
    assert not prefs.get("operator_enabled")
    no.on_click()
    assert onboarding.PAGES[page.page] == "hear" and not prefs.get("operator_enabled")


def test_return_never_turns_it_on(page):
    class Return:
        def keyCode(self):
            return 36
    page.key(Return())
    assert not prefs.get("operator_enabled")


def test_turning_it_on_shows_three_safe_things_to_say(page):
    page.apps_yes.on_click()
    assert prefs.get("operator_enabled") is True
    words = _words(page.view)
    assert len(onboarding.APP_TRIES) == 3
    for _symbol, say, _hint in onboarding.APP_TRIES:
        assert f"“{say}”" in words
        assert not re.search(r"\b(send|delete|remove|buy|pay|order|post|empty|install)\b", say, re.I)
    assert not page.next_button.isHidden()
    page.apps_off.on_click()
    assert prefs.get("operator_enabled") is False and page.apps_yes is not None


def test_a_missing_permission_is_said_plainly_and_nothing_is_offered_to_try(page):
    page.allowed.discard("screen")
    page.apps_yes.on_click()
    words = _words(page.view)
    assert "can't use apps yet" in words and "Screen Recording" in words
    assert not any(say in words for _s, say, _h in onboarding.APP_TRIES)
    page.allowed.add("screen")                              # allowed in System Settings: the page notices
    page._ticks = 29
    page.window.isVisible = lambda: True
    page.tick()
    assert any(say in _words(page.view) for _s, say, _h in onboarding.APP_TRIES)


def test_no_gemini_key_is_said_too(page, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    page.apps_yes.on_click()
    assert "Gemini key" in _words(page.view)


def test_already_on_is_not_asked_again(page):
    prefs.set("operator_enabled", True)
    page._go(onboarding.PAGES.index("apps"))
    assert page.apps_yes is None and "It's on" in _words(page.view)


def test_the_voice_session_reconnects_so_it_works_at_once():
    from mint.app import main
    assert "operator_enabled" in main.RECONNECT_KEYS
