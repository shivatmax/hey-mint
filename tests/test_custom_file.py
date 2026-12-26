# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""custom.json with a trailing comma loads; one that can't be read is said once, and never rewritten."""
import os
import sys
import types

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's tools import macOS frameworks")

from mint.core import custom  # noqa: E402


@pytest.fixture
def path(monkeypatch, tmp_path):
    file = tmp_path / "custom.json"
    monkeypatch.setattr(custom, "PATH", file)
    monkeypatch.setattr(custom, "_cache", {})
    monkeypatch.setattr(custom, "_mtime", -1.0)
    monkeypatch.setattr(custom, "_problem", "")
    monkeypatch.setattr(custom, "_said", "")
    return file


def _write(file, text, at):
    file.write_text(text)
    os.utime(file, (at, at))


def test_trailing_commas_load_and_the_file_is_left_alone(path):
    text = '{\n  "about_me": "I\'m Alex, at Acme,}",\n  "aliases": {"a": "b",},\n  "list": [1, 2,],\n}\n'
    _write(path, text, 100)
    found = custom.get()
    assert found["aliases"] == {"a": "b"} and found["list"] == [1, 2]
    assert found["about_me"] == "I'm Alex, at Acme,}"               # commas inside text are the user's
    assert path.read_text() == text and custom.unsaid_problem() == ""


@pytest.mark.parametrize("text", ['{"about_me": "Alex"\n "x": 1}', "[1, 2]", "\udcff"])
def test_an_unreadable_file_is_said_once_in_plain_words(path, text):
    _write(path, '{"about_me": "Alex"}', 100)
    assert custom.get() == {"about_me": "Alex"}
    path.write_bytes(text.encode("utf-8", "surrogateescape"))
    os.utime(path, (200, 200))
    assert custom.get() == {"about_me": "Alex"}                      # the last good one stays
    message = custom.unsaid_problem()
    assert "custom.json" in message and "JSON" not in message and "Error" not in message
    assert custom.unsaid_problem() == ""
    _write(path, '{"about_me": "Sam",}', 300)
    assert custom.get() == {"about_me": "Sam"} and custom.unsaid_problem() == ""


def test_the_session_puts_it_on_screen(path, monkeypatch):
    from mint.app import session
    shown = []
    monkeypatch.setattr(session.skills, "notify", lambda title, message="": shown.append(message))
    _write(path, "{oops", 100)
    fake = types.SimpleNamespace(_print=lambda *a: None)
    session.Mint._tell_if_custom_broken(fake)
    session.Mint._tell_if_custom_broken(fake)
    assert len(shown) == 1
