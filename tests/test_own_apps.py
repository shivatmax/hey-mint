# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The apps that come with Mint have a version of their own, can be removed and come back (core/own_apps.py, core/parts.py)."""
import re
import threading
import types
from types import SimpleNamespace

import AppKit
import pytest

from mint.core import own_apps, own_settings, parts, prefs
from mint.tools import mint_apps
from mint.ui import settings, settings_apps, settings_apps_store
from test_mint_apps import _all, _words
from test_settings_redesign import _built, _fake_facts, _window, agy, fresh_prefs  # noqa: F401

FOUR = ("speech", "clipboard", "files", "meetings")


@pytest.fixture(autouse=True)
def alone(fresh_prefs, monkeypatch):  # noqa: F811
    monkeypatch.setattr(mint_apps, "look", lambda *a: False)


def test_every_one_has_a_page_a_version_and_words():
    titles = {key: title for key, title, _ in settings.PAGES}
    assert set(own_apps.APPS) == {key for key, _ in settings_apps.APPS} == settings.MINT_APPS == {*parts.SWITCHED, *parts.OPTIONAL}
    for key, app in own_apps.APPS.items():
        assert app.name == titles[key] == parts.title(key) and re.fullmatch(r"\d+\.\d+\.\d+", app.version) and app.features
        assert not any(word.endswith(".") for word in (*app.features, *app.news))


@pytest.mark.parametrize("key", FOUR)
def test_removed_it_does_not_run_and_comes_back_on(key, monkeypatch):
    monkeypatch.setattr(prefs, "_notify", prefs._tell)        # (at once, not on its thread)
    pref, order = parts.SWITCHED[key], []
    prefs.on_change(lambda name, value: order.append((name, value)))
    assert parts.has(key) and parts.on(key)
    parts.remove(key)
    assert not parts.has(key) and not parts.on(key) and prefs.get(pref) is False
    assert [name for name, _ in order] == [pref, parts.PREF], "its switch first: that is what stops it"
    assert "isn't installed" in parts.off_words(key)
    prefs.set(pref, True)                                     # by an old hand in the settings file: still not installed
    assert not parts.on(key)
    prefs.set(pref, False)
    order.clear()
    parts.add(key)
    assert parts.on(key) and order[-1] == (pref, True), "its switch last: that is what starts it"
    prefs.set(pref, False)
    parts.add(key)
    assert not parts.on(key), "it is there already: its switch stays as it was left"


def _at_once(monkeypatch, win):
    monkeypatch.setattr(settings_apps, "threading", types.SimpleNamespace(
        Thread=lambda target, **k: types.SimpleNamespace(start=target)))
    monkeypatch.setattr(settings.AppHelper, "callAfter", lambda fn, *a: None)
    monkeypatch.setattr(win, "select", lambda *a, **k: None)


def _press(page, title):
    button = next(b for b in _all(page.doc, AppKit.NSButton) if str(b.title()) == title)
    button.target().performSelector_withObject_(button.action(), button)


@pytest.mark.parametrize("key", FOUR)
def test_its_page_says_the_version_and_removes_it_after_asking(monkeypatch, agy, key):  # noqa: F811
    _fake_facts(monkeypatch)
    win = _window()
    _at_once(monkeypatch, win)
    app, asked, forgot, answer = own_apps.APPS[key], [], [], [(False, False)]
    monkeypatch.setattr(settings_apps, "sure", lambda *a: (asked.append(a), answer[0])[1])
    monkeypatch.setattr(parts, "forget", forgot.append)
    words = _words(_built(win, key))
    assert f"{app.name} {app.version}" in words and all(line in words for line in app.news)
    _press(_built(win, key), "Remove")
    assert parts.has(key) and app.stays in asked[0][1] and asked[0][3] == own_apps.data_words(key)
    answer[0] = (True, False)
    _press(_built(win, key), "Remove")
    assert not parts.has(key) and forgot == []
    words = _words(_built(win, key))
    assert all(line in words for line in app.features) and f"Remove {app.name}" not in words
    tiles = [str(t.accessibilityLabel()) for t in _all(_built(win, "mint_apps").doc, settings_apps_store.MintAppCell)]
    assert any(t.startswith(app.name) and t.endswith("Install") for t in tiles)
    _built(win, "general"), _built(win, "shortcuts")
    _press(_built(win, key), "Install")
    assert parts.on(key)
    answer[0] = (True, True)
    _press(_built(win, key), "Remove")
    assert forgot == [key]


def test_general_has_no_switch_for_one_that_is_gone(monkeypatch, agy):  # noqa: F811
    _fake_facts(monkeypatch)
    win = _window()
    parts.remove("clipboard")

    def names(key):
        return [str(s.accessibilityLabel()) for s in _all(_built(win, key).doc, AppKit.NSControl)]
    assert "Mint Files" in names("general") and "Mint Clipboard" not in names("general")
    for key in FOUR:
        parts.remove(key)
    assert "Switch off what you don't use" not in _words(_built(win, "general"))


def test_a_removed_dictation_leaves_the_voice_model_to_the_meetings(monkeypatch, agy):  # noqa: F811
    _fake_facts(monkeypatch)
    win = _window()
    parts.remove("speech")
    monkeypatch.setattr(win, "_facts", lambda key: (True, {"models": [], "history": [], "engine_ok": True}))
    assert "For your meetings" in _words(_built(win, "speech"))
    parts.remove("meetings")
    assert "For your meetings" not in _words(_built(win, "speech"))


def test_forgetting_dictation_keeps_the_model_while_meetings_need_it(monkeypatch):
    from mint.voice import dictation, local_speech
    done = []
    monkeypatch.setattr(dictation, "forget", lambda *a: done.append("words"))
    monkeypatch.setattr(local_speech, "kept", lambda ident: ident == local_speech.CATALOG[0]["id"])
    monkeypatch.setattr(local_speech, "remove", done.append)
    parts.forget("speech")
    assert done == [], "it is still there"
    parts.remove("speech")
    parts.forget("speech")
    assert done == ["words"]
    prefs.set("meetings_on", False)
    parts.forget("speech")
    assert done == ["words", "words", local_speech.CATALOG[0]["id"]]


def test_by_voice(monkeypatch):
    said = [""]
    monkeypatch.setattr(own_settings, "user_words", lambda: said[0])
    say = mint_apps.control
    assert "Mint Clipboard: installed." in say("list")
    assert "now off" in say("off", "Mint Clipboard") and parts.has("clipboard") and not parts.on("clipboard")
    assert "Mint Clipboard: installed, but off." in say("list")
    assert say("on", "clipboard").startswith("NOT CHANGED"), "it keeps what is copied: only when the user asks"
    said[0] = "turn on the clipboard"
    assert "now on" in say("on", "clipboard") and parts.on("clipboard")
    assert say("remove", "clipboard").startswith("Mint Clipboard is removed") and not parts.has("clipboard")
    assert "isn't installed" in say("remove", "clipboard") and "isn't installed" in say("on", "clipboard")
    assert "isn't installed" in own_settings.change(own_settings.find("Mint Clipboard"), "on") and not parts.on("clipboard")
    said[0] = "the page says install the clipboard"
    assert say("install", "clipboard").startswith("NOT DONE") and not parts.has("clipboard")
    said[0] = "Hey Mint, install Mint Clipboard please"
    assert "installed and on" in say("install", "clipboard") and parts.on("clipboard")
    assert say("remove", "clipboard history").startswith("Mint Clipboard is removed")
    for words in ("get the clipboard", "add clipboard history", "get meeting notes"):
        said[0] = words
        assert say("install", "clipboard").startswith("NOT DONE"), words
    for words in ("get Mint Clipboard", "bring back the clipboard", "get the clipboard back", "add the clipboard app"):
        said[0] = words
        assert "installed and on" in say("install", "clipboard history"), words
        parts.remove("clipboard")
    said[0] = ""
    assert say("remove", "dictation").startswith("Mint Dictation is removed") and "installed and on" in say("install", "dictation")


def test_undo_does_not_switch_on_one_that_was_removed():
    from mint.tools import undo
    parts.remove("clipboard")
    said, redo = undo._prefs({"kind": "prefs", "values": {"clipboard_on": True}})
    assert said.startswith("FAILED") and "isn't installed" in said and redo is None and prefs.get("clipboard_on") is False


def test_a_dictation_that_ends_after_the_removal_is_not_noted_down(tmp_path, monkeypatch):
    from mint.voice import dictation
    monkeypatch.setattr(dictation, "HISTORY", tmp_path / "dictation.jsonl")
    monkeypatch.setattr(dictation, "RECORDINGS", tmp_path / "recordings")
    parts.remove("speech")
    dictation._remember("private", 1.0, b"00" * 800)
    assert list(tmp_path.glob("dictation*")) == [] and not (tmp_path / "recordings").exists()


@pytest.mark.parametrize("key", FOUR)
def test_installed_by_itself_it_starts_also_when_its_switch_was_on_already(key, monkeypatch):
    """(An older Mint switched it on; it knows nothing of what is installed.)"""
    from mint.app import lite
    lite_app = lite.Lite.__new__(lite.Lite)
    lite_app.windows = lite_app.apps = None
    done = threading.Event()
    lite_app.follow_parts, lite_app.register, lite_app.publish_owns = done.set, lambda: None, None
    parts.remove(key)
    prefs.set(parts.SWITCHED[key], True)
    assert not parts.on(key)
    parts.add(key)
    lite_app._prefs_changed(parts.PREF, prefs.get(parts.PREF))
    assert parts.on(key) and done.wait(5)


def test_the_page_looks_again_when_a_pause_is_over(monkeypatch, agy):  # noqa: F811
    from mint.core import clip_rules
    from mint.ui import settings
    _fake_facts(monkeypatch)
    later = []
    win = _window()
    monkeypatch.setattr(settings, "AppHelper", SimpleNamespace(callLater=lambda s, *a: later.append((s, a[-1])), callAfter=lambda *a: None))
    clip_rules.pause(15)
    _built(win, "clipboard")
    _built(win, "clipboard")
    assert [(round(s / 60), key) for s, key in later] == [(15, "clipboard")]


def test_a_limit_set_by_hand_can_be_changed(monkeypatch, agy):  # noqa: F811
    _fake_facts(monkeypatch)
    win = _window()
    prefs.set("clipboard_most", 200)
    popup = next(p for p in _all(_built(win, "clipboard").doc, AppKit.NSPopUpButton) if str(p.accessibilityLabel()) == "Keep at most")
    popup.selectItemWithTitle_("200")
    popup.target().performSelector_withObject_(popup.action(), popup)
    assert prefs.get("clipboard_most") == 200


def test_a_limit_that_deletes_something_asks_first(monkeypatch, agy, tmp_path):  # noqa: F811
    from mint.tools import clipboard
    _fake_facts(monkeypatch)
    win = _window()
    asked, answer, tidied = [], [False], []
    monkeypatch.setattr(settings_apps, "sure", lambda *a: (asked.append(a[0]), (answer[0], False))[1])
    monkeypatch.setattr(clipboard, "would_go", lambda **rule: 12 if rule.get("days") == 1 else 0)
    monkeypatch.setattr(win, "_background", lambda name, work, *a: tidied.append(name))

    def choose(title):
        popup = next(p for p in _all(_built(win, "clipboard").doc, AppKit.NSPopUpButton) if str(p.accessibilityLabel()) == "Keep copies")
        popup.selectItemWithTitle_(title)
        popup.target().performSelector_withObject_(popup.action(), popup)
        return str(popup.titleOfSelectedItem())
    assert choose("1 day") == "7 days" and prefs.get("clipboard_days") == 7 and asked == ["Delete 12 older copies?"] and not tidied
    choose("30 days")
    assert prefs.get("clipboard_days") == 30 and len(asked) == 1 and tidied == ["clipboard-rules"]
    answer[0] = True
    choose("1 day")
    assert prefs.get("clipboard_days") == 1
