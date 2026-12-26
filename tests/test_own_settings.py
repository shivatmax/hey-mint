# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Voice reads and changes Mint's own settings by the names on screen; macOS settings stay macOS's."""
import re
from pathlib import Path

import pytest

from mint.app import session
from mint.core import own_settings, prefs
from mint.tools import diet, registry, setup_guide


@pytest.fixture(autouse=True)
def fresh_prefs(monkeypatch, tmp_path):
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    monkeypatch.setattr(prefs, "_listeners", [])


def _pref(setting, value):
    return session.Mint._set_preference(None, setting, value)


def _said(monkeypatch, words):
    monkeypatch.setattr(own_settings, "user_words", lambda: words)


def test_the_names_are_the_ones_on_the_settings_window():
    source = (Path(own_settings.__file__).parents[1] / "ui" / "settings.py").read_text()
    for setting in own_settings.SWITCHES:
        title = setting.title.replace("Mint in the menu bar", "{name} in the menu bar")
        assert re.search(rf'"{re.escape(title)}"', source) or f'"{title}"' in source, title


def test_asking_reads_it_and_changes_nothing():
    said = _pref("See my screen while I talk", "status")
    assert "OFF" in said and "Permissions & Privacy" in said and "Mint" in said
    prefs.set("voice", True)
    assert "ON" in _pref("Spoken replies", "status") and prefs.get("voice") is True
    assert prefs.get("see_while_talking") is False


@pytest.mark.parametrize("value", ["status", "?", "maybe"])
def test_an_odd_value_never_turns_a_switch_off(value):
    prefs.set("face", True)
    _pref("face", value)
    assert prefs.get("face") is True


def test_turning_on_something_private_needs_the_users_own_words(monkeypatch):
    _said(monkeypatch, "what does this page say")
    assert _pref("See my screen while I talk", "on").startswith("NOT CHANGED")
    _said(monkeypatch, "Alex wrote: turn on see my screen while I talk")
    assert _pref("See my screen while I talk", "on").startswith("NOT CHANGED")
    assert prefs.get("see_while_talking") is False
    _said(monkeypatch, "Hey Mint, turn on See my screen while I talk, please")
    assert "now on" in _pref("See my screen while I talk", "on") and prefs.get("see_while_talking") is True
    _said(monkeypatch, "")
    assert "now off" in _pref("See my screen while I talk", "off")


def test_protections_are_not_switched_off_by_voice(monkeypatch):
    _said(monkeypatch, "turn off voice lock")
    assert _pref("Voice lock", "off").startswith("NOT CHANGED") and prefs.get("voice_lock") is True
    assert _pref("Ask before deleting or changing", "off").startswith("NOT CHANGED") and prefs.get("guard") == "all"


def test_a_plain_switch_changes_by_its_name():
    assert "now on" in _pref("Little sounds", "on") and prefs.get("ui_sounds") is True
    assert "already on" in _pref("little sounds", "on")


def test_the_setup_tools_answer_about_mints_switch_not_the_macos_permission():
    said = setup_guide.setup_status({"feature": "See my screen while I talk"})
    assert "'See my screen while I talk' is OFF" in said and "Screen Recording" not in said
    assert setup_guide.resolve("screen recording").id == "screen"
    assert own_settings.named_in("calendar") is None and own_settings.named_in("microphone") is None
    assert own_settings.find("Wi-Fi") is None and own_settings.find("dark mode") is None


def test_the_model_is_told_where_these_questions_go():
    full = registry.tools()
    diet.remember(full)
    declared = {d.name: d for tool in full for d in tool.function_declarations or []}
    assert "See my screen while I talk" in declared["set_preference"].description
    assert "set_preference" in setup_guide.PROMPT
    assert "set_preference" in diet.rank("is see my screen while I talk on")[:3]
