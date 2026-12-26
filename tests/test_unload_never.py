# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Dec 2026: "Free memory when asleep" is Never by default (the notch answers a hover at once). Saved values were reset
to 0 once; a value chosen afterwards stays; a new user is on the default; the file is written atomically."""
import json
import os

from mint.core import prefs


def _settings(tmp_path, monkeypatch, stored):
    path = tmp_path / "settings.json"
    if stored is not None:
        path.write_text(json.dumps(stored))
    monkeypatch.setattr(prefs, "PATH", path)
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)
    return path


def _reload(monkeypatch):
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(prefs, "_mtime", None)


def test_the_default_is_never():
    assert prefs.DEFAULTS["unload_after_minutes"] == 0


def test_a_saved_value_is_reset_to_never_once_and_the_marker_is_kept(tmp_path, monkeypatch):
    path = _settings(tmp_path, monkeypatch, {"unload_after_minutes": 10, "mic": True})
    assert prefs.get("unload_after_minutes") == 0
    saved = json.loads(path.read_text())
    assert saved["unload_after_minutes"] == 0 and saved[prefs.UNLOAD_NEVER_KEY] is True and saved["mic"] is True


def test_a_choice_made_after_the_move_stays(tmp_path, monkeypatch):
    path = _settings(tmp_path, monkeypatch, {"unload_after_minutes": 10})
    assert prefs.get("unload_after_minutes") == 0
    prefs.set("unload_after_minutes", 20)
    _reload(monkeypatch)
    assert prefs.get("unload_after_minutes") == 20
    assert json.loads(path.read_text())["unload_after_minutes"] == 20


def test_an_old_file_without_the_setting_just_gets_the_marker(tmp_path, monkeypatch):
    path = _settings(tmp_path, monkeypatch, {"mic": False})
    assert prefs.get("unload_after_minutes") == 0
    assert json.loads(path.read_text())[prefs.UNLOAD_NEVER_KEY] is True


def test_a_new_user_is_on_never_and_a_later_choice_stays(tmp_path, monkeypatch):
    path = _settings(tmp_path, monkeypatch, None)
    assert prefs.get("unload_after_minutes") == 0 and not path.exists()      # reading writes nothing
    prefs.set("unload_after_minutes", 20)                                    # the marker goes in with the first save
    assert json.loads(path.read_text())[prefs.UNLOAD_NEVER_KEY] is True
    _reload(monkeypatch)
    assert prefs.get("unload_after_minutes") == 20                           # not moved on the next start


def test_the_other_process_having_migrated_first_is_not_written_over(tmp_path, monkeypatch):
    """Mint Lite and the full Mint can load at the same moment: what one saved after migrating wins."""
    path = _settings(tmp_path, monkeypatch, {"unload_after_minutes": 10})
    real = prefs._load
    calls = []

    def other_got_there_first():
        if calls:                                  # the second look, right before writing
            path.write_text(json.dumps({"unload_after_minutes": 30, prefs.UNLOAD_NEVER_KEY: True}))
        calls.append(1)
        return real()
    monkeypatch.setattr(prefs, "_load", other_got_there_first)
    assert prefs.get("unload_after_minutes") == 30


def test_settings_are_replaced_atomically(tmp_path, monkeypatch):
    path = _settings(tmp_path, monkeypatch, {"mic": True})
    seen = []
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b: (seen.append((str(a), str(b))), real(a, b))[1])
    prefs.set("mic", False)
    assert seen and seen[-1][1] == str(path) and seen[-1][0] != str(path)
    assert json.loads(path.read_text())["mic"] is False
    assert {p.name for p in tmp_path.iterdir()} <= {"settings.json", "settings.json.lock"}      # no temp file left
