# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Setup's "Pick your Mint apps" page: the apps that can be added with a button each, and the ones every Mint has."""
import threading
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("AppKit")
from mint.core import parts, permissions, prefs
from mint.tools import mint_apps
from mint.ui import onboarding


def app(ident, **more):
    return SimpleNamespace(**{"id": ident, "name": f"Mint {ident.title()}", "symbol": "sparkles", "tint": (0.4, 0.5, 0.9),
                              "about": f"What {ident} does", "needs": (), **more})


@pytest.fixture
def store(monkeypatch):
    """The list and what is on this Mac, without files or network."""
    store = SimpleNamespace(listed={"tally": app("tally")}, here={}, looks=0, why="", fail="", gate=threading.Event(), net=threading.Event())
    store.gate.set()
    store.net.set()

    def install(ident):
        store.gate.wait(5)
        if store.fail:
            mint_apps.errors[ident] = store.fail
            raise mint_apps.Refused(store.fail)
        store.here[ident] = store.listed[ident]

    def look():
        store.looks += 1
        store.net.wait(5)
        return False
    for name, value in {"catalogue": lambda: dict(store.listed), "installed": lambda: dict(store.here), "get": lambda ident: store.here.get(ident),
                        "why_not": lambda a: store.why, "install": install, "look": look, "errors": {}, "working": {}}.items():
        monkeypatch.setattr(mint_apps, name, value)
    return store


@pytest.fixture
def page(monkeypatch, tmp_path, store):
    import AppKit
    AppKit.NSApplication.sharedApplication()
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    monkeypatch.setattr(prefs, "_listeners", [])
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    allowed = {"accessibility"}
    monkeypatch.setattr(onboarding.Onboarding, "_status", lambda self, kind: "allowed" if kind in allowed else "ask")
    later = []                                          # what the threads hand to the main thread
    monkeypatch.setattr(onboarding.AppHelper, "callAfter", lambda work, *args: later.append((work, args)))
    o = onboarding.Onboarding()
    monkeypatch.setattr(o, "_drift", lambda page, animated=True: None)
    o._build()

    def settle(until):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            while later:
                work, args = later.pop(0)
                work(*args)
            if until():
                return True
            time.sleep(0.01)
        return False
    o.settle, o.allowed = settle, allowed
    yield o
    settle(lambda: not o.extras_looks)                  # no thread left that would ask the real list
    o._leave()
    o.timer.invalidate()
    o.window.close()


def show(o):
    o._go(onboarding.PAGES.index("extras"))
    return o


def _words(view) -> str:
    out = [str(view.stringValue())] if hasattr(view, "stringValue") and not view.isHidden() else []
    return " | ".join(out + [w for v in view.subviews() if not v.isHidden() for w in [_words(v)] if w])


def test_it_comes_after_the_shortcuts_and_old_places_still_count():
    assert onboarding.PAGES.index("extras") == onboarding.PAGES.index("shortcuts") + 1
    assert "extras" not in onboarding.LEGACY_PAGES


def test_it_shows_what_can_be_added_and_what_is_always_there(page, store):
    words = _words(show(page).view)
    assert set(page.extra_buttons) == {"app:tally", "windows", "switches"}
    for name in ("Mint Tally", "What tally does", "Mint Windows", "Mint Switches", "Mint Files", "Mint Dictation",
                 "Mint Clipboard", "Mint Meetings", "Comes with Mint"):
        assert name in words, name
    assert page.settle(lambda: store.looks == 1)
    assert not page.next_button.isHidden() and not parts.has("windows") and not store.here       # nothing by itself


def test_adding_one_says_how_it_goes(page, store):
    show(page)
    store.gate.clear()
    page.extra_buttons["app:tally"].on_click()
    assert "Adding…" in _words(page.view) and "app:tally" not in page.extra_buttons              # not twice
    store.gate.set()
    assert page.settle(lambda: "✓ Added" in _words(page.view))
    assert list(store.here) == ["tally"] and mint_apps.working == {}


def test_one_that_comes_with_mint(page, monkeypatch):
    from mint.tools import windows
    monkeypatch.setattr(windows, "take_over", dict)
    show(page).extra_buttons["windows"].on_click()
    assert page.settle(lambda: "✓ Added" in _words(page.view))
    assert parts.has("windows") and not parts.has("switches") and "switches" in page.extra_buttons


def test_a_failed_download_is_said_and_can_be_tried_again(page, store):
    store.fail = "the download didn't work. Is the Mac online?"
    show(page).extra_buttons["app:tally"].on_click()
    assert page.settle(lambda: "Try again" in _words(page.view))
    assert "The download didn't work" in _words(page.view)
    store.fail = ""
    page.extra_buttons["app:tally"].on_click()
    assert page.settle(lambda: "✓ Added" in _words(page.view)) and "download" not in _words(page.view)


def test_what_changes_elsewhere_shows_within_a_second(page, store):
    """Installed from Settings meanwhile, a permission given in System Settings; and cards that say the same stay as they are."""
    store.listed = {"tally": app("tally", needs=("screen",))}
    mint_apps.working["tally"] = "Installing…"
    show(page)
    assert "Adding…" in _words(page.view)
    page.settle(lambda: store.looks and not page.extras_looks)
    cards = list(page.extras_box.subviews())
    page._extras_again()
    assert list(page.extras_box.subviews()) == cards
    store.here = dict(store.listed)
    mint_apps.working.clear()

    def a_second():
        for _ in range(30):
            page.tick()
    page.window = SimpleNamespace(isVisible=lambda: True, close=page.window.close, makeFirstResponder_=lambda _view: None,
                                  contentView=page.window.contentView, convertRectToScreen_=page.window.convertRectToScreen_)
    a_second()
    assert "✓ Added" in _words(page.view) and "Still needs" in _words(page.view)
    page.allowed.add("screen")
    a_second()
    assert "Still needs" not in _words(page.view)


def test_one_of_mints_own_that_fails_says_so_and_is_added_once_at_a_time(page, monkeypatch):
    from mint.tools import windows
    calls, gate = [], threading.Event()

    def take_over():
        calls.append(1)
        gate.wait(5)
        if len(calls) == 1:
            raise OSError("no")
        return {}
    monkeypatch.setattr(windows, "take_over", take_over)
    add = show(page).extra_buttons["windows"].on_click
    add()
    show(page)                                                          # away and back while it is being added
    assert "windows" not in page.extra_buttons and "Adding…" in _words(page.view)
    add()
    gate.set()
    assert page.settle(lambda: "Try again" in _words(page.view)) and len(calls) == 1
    assert "Something went wrong" in _words(page.view) and not parts.has("windows")
    page.extra_buttons["windows"].on_click()
    assert page.settle(lambda: "✓ Added" in _words(page.view)) and "went wrong" not in _words(page.view)


def test_it_looks_until_the_first_answer_and_again_while_offline(page, store):
    store.listed = {}
    store.net.clear()
    show(page)
    show(page)
    page.extras_looks -= 1                                              # the second one was answered at once
    page._extras_again()
    assert "Looking for more…" in _words(page.view)
    page.extras_looks += 1
    store.net.set()
    assert page.settle(lambda: "online" in _words(page.view)) and store.looks == 2 and page.extras_looks == 0
    monkeyed = page.window
    page.window = SimpleNamespace(isVisible=lambda: True, close=monkeyed.close, makeFirstResponder_=lambda _view: None,
                                  contentView=monkeyed.contentView, convertRectToScreen_=monkeyed.convertRectToScreen_)
    for _ in range(900):
        page.tick()
    assert page.settle(lambda: store.looks == 3 and page.extras_looks == 0)


def test_a_missing_permission_and_a_mint_that_is_too_old(page, store):
    store.listed = {"tally": app("tally", needs=("accessibility", "screen"))}
    store.here = dict(store.listed)
    assert f"Still needs {permissions.title('screen')}" in _words(show(page).view)
    page.allowed.add("screen")
    assert "Still needs" not in _words(show(page).view)
    store.here = {"tally": app("tally", needs=("accessibility", "calendar"))}      # only a part of it uses the calendar, and asks then
    assert "✓ Added" in _words(show(page).view) and "Still needs" not in _words(page.view)
    store.here = {"tally": app("tally", needs=("accessibility", "camera"))}        # the camera is the app's own: Mint can't know
    assert "✓ Added" in _words(show(page).view) and "Still needs" not in _words(page.view)
    store.here, store.why = {}, "Update Mint first"
    assert "Update Mint first" in _words(show(page).view) and "app:tally" not in page.extra_buttons


def test_without_a_list_the_two_of_mint_are_there(page, store):
    store.listed = {}
    words = _words(show(page).view)
    assert "Looking for more…" in words and set(page.extra_buttons) == {"windows", "switches"}
    assert page.settle(lambda: "Is the Mac online?" in _words(page.view))
    store.listed = {"tally": app("tally")}                                                        # it came
    page._extras_again()
    assert "app:tally" in page.extra_buttons and "online" not in _words(page.view)


@pytest.mark.parametrize("many", [0, 1, 4, 5, 9])
def test_everything_stays_on_the_page(page, store, many):
    store.listed = {f"app{n}": app(f"app{n}") for n in range(many)}
    show(page)
    assert page.settle(lambda: not page.extras_looks)
    frames = [v.frame() for v in page.extras_box.subviews()]
    assert all(f.origin.x >= 79 and f.origin.x + f.size.width <= onboarding.W - 79 for f in frames)
    low = max(f.origin.y + f.size.height for f in frames) + page.extras_box.frame().origin.y
    assert low <= page.next_button.frame().origin.y
    assert len(page.extra_buttons) == (many + 2 if many <= 4 else 5)
    assert (f"{many - 3} more in Settings" in _words(page.view)) == (many > 4)


def test_an_answer_that_comes_late_changes_no_other_page(page, store):
    show(page)
    assert page.settle(lambda: not page.extras_looks)
    store.gate.clear()
    page.extra_buttons["app:tally"].on_click()
    page._go(onboarding.PAGES.index("done"))
    drawn = list(page.extras_box.subviews())
    store.gate.set()
    assert page.settle(lambda: "tally" in store.here and not mint_apps.working)
    page._extras_again()
    assert list(page.extras_box.subviews()) == drawn            # (what it says has changed: it would be drawn anew)
    page.view = None                                            # the window was closed
    page.page = onboarding.PAGES.index("extras")
    page._extras_again()
    assert list(page.extras_box.subviews()) == drawn


def test_one_that_is_being_removed_is_not_called_added(page, store, monkeypatch):
    store.here = dict(store.listed)
    monkeypatch.setattr(mint_apps, "_going", {"tally"})
    words = _words(show(page).view)
    assert "Removing…" in words and "✓ Added" not in words and "app:tally" not in page.extra_buttons
