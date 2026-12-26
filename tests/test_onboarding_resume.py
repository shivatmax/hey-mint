# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Setup keeps its place. macOS makes people "Quit & Reopen" after allowing Screen Recording, which quits Mint without
closing the window: the page has to be saved as it is shown, not only when the window is closed."""
import pytest

pytest.importorskip("AppKit")
try:
    from mint.core import prefs
    from mint.ui import onboarding
except ImportError:                                             # pragma: no cover - the flat private layout
    from mint import onboarding, prefs


@pytest.fixture
def settings(monkeypatch, tmp_path):
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    monkeypatch.setattr(prefs, "_listeners", [])
    monkeypatch.setattr(onboarding.Onboarding, "_status", lambda self, kind: "ask")   # not this Mac's permissions
    return prefs


@pytest.fixture
def make(monkeypatch, settings):
    import AppKit
    AppKit.NSApplication.sharedApplication()
    made = []

    def build():
        o = onboarding.Onboarding()
        monkeypatch.setattr(o, "_drift", lambda page, animated=True: None)
        made.append(o)
        return o
    yield build
    for o in made:
        if o.window is not None:
            o._leave()
            o.timer.invalidate()
            o.window.orderOut_(None)


def _resumed(monkeypatch) -> str:
    """The page the next launch opens (a quit: no windowWillClose, nothing else runs first)."""
    shown = []
    monkeypatch.setattr(onboarding, "show", lambda page=0: shown.append(page))
    onboarding.resume()
    return onboarding.PAGES[shown[-1]]


def test_quit_and_reopen_comes_back_to_the_page(monkeypatch, make):
    o = make()
    o.show(0)
    o._go(onboarding.PAGES.index("permissions"))
    assert _resumed(monkeypatch) == "permissions"
    assert onboarding.due()


def test_an_earlier_close_does_not_win_over_the_page_reached_since(monkeypatch, make):
    o = make()
    o.show(onboarding.PAGES.index("about"))
    o.closed()                                                  # the red button, on About you
    o.show(onboarding.PAGES.index("about"))
    o._go(onboarding.PAGES.index("permissions"))                # then on, and macOS quits Mint
    assert _resumed(monkeypatch) == "permissions"


def test_finishing_forgets_the_place(monkeypatch, make):
    o = make()
    o.show(onboarding.PAGES.index("permissions"))
    o.finish()
    assert not onboarding.due() and not prefs.get("onboarding_step")


def test_the_tour_from_the_menu_starts_again_and_survives_a_quit(monkeypatch, make):
    prefs.set("onboarded", True)
    o = make()
    o.show(0)                                                   # menu ▸ Welcome tour…
    assert prefs.get("onboarding_step") == "welcome"
    o._go(onboarding.PAGES.index("permissions"))
    assert onboarding.due() and not onboarding.needed()         # quit here: the next launch opens it again
    assert _resumed(monkeypatch) == "permissions"


def test_a_closed_tour_does_not_come_back_by_itself(make):
    prefs.set("onboarded", True)
    o = make()
    o.show(onboarding.PAGES.index("voice"))
    o.closed()
    assert not onboarding.due()


def test_what_i_can_do_is_not_a_place_to_come_back_to(make):
    prefs.set("onboarded", True)
    o = make()
    o.show(onboarding.PAGES.index("tour"), tour_only=True)
    assert not onboarding.due() and not prefs.get("onboarding_step")


def test_a_leftover_step_from_an_older_version_does_not_reopen_setup(settings):
    prefs.set("onboarded", True)
    prefs.set("onboarding_step", "permissions")                 # older versions never cleared it
    assert not onboarding.due()


def test_a_step_that_no_longer_exists_starts_at_the_beginning(monkeypatch, settings):
    prefs.set("onboarding_step", "a-page-since-removed")
    assert _resumed(monkeypatch) == "welcome"


def test_the_permissions_page_says_it_will_come_back(make):
    o = make()
    o.show(onboarding.PAGES.index("permissions"))
    assert "come back to this page" in _words(o.view)


def _words(view) -> str:
    out = []
    if hasattr(view, "stringValue"):
        out.append(str(view.stringValue()))
    out += [_words(v) for v in view.subviews()]
    return " ".join(out)


def _press(o, code):
    import types
    return o.key(types.SimpleNamespace(keyCode=lambda: code))


def test_escape_puts_setup_off_and_does_not_end_it(monkeypatch, make):
    o = make()
    o.show(onboarding.PAGES.index("permissions"))
    assert _press(o, 53)
    assert not prefs.get("onboarded") and onboarding.needed()       # it comes back, on this page
    assert _resumed(monkeypatch) == "permissions"


def test_escape_on_the_last_page_ends_it(make):
    o = make()
    o.show(onboarding.PAGES.index("done"))
    assert _press(o, 53) and prefs.get("onboarded")
