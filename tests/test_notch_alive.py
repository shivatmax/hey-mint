# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A hidden notch must never look dead: Mint hidden (and the microphone off) was a plain black notch that looked
exactly like a crashed one, unlike Mint Ear's resting notch (a dot). It shows a sign of life, and a click on the
Ear's notch brings a hidden Mint out."""
import types

from mint.app import main as app_main
from mint.ui import notch


def test_hidden_plain_notch_shows_a_dot():
    assert notch.rest_dot("plain", True, True) == "on"
    assert notch.rest_dot("plain", True, False) == "mic_off"


def test_the_dot_only_belongs_to_a_hidden_plain_notch():
    assert notch.rest_dot("plain", False, True) is None      # the user's own plain notch (idle face off)
    assert notch.rest_dot("compact", True, True) is None
    assert notch.rest_dot("home", True, False) is None


def test_clicking_the_ear_notch_brings_a_hidden_mint_out(monkeypatch):
    calls = []
    from PyObjCTools import AppHelper
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn: fn())
    hud = types.SimpleNamespace(hidden=True, set_hidden=lambda on, peek=False: calls.append((on, peek)))
    assert app_main.peek_if_hidden("notch", hud) is True
    assert calls == [(False, True)]


def test_other_starts_and_a_shown_mint_are_left_alone():
    calls = []
    hud = types.SimpleNamespace(hidden=True, set_hidden=lambda on, peek=False: calls.append(on))
    assert app_main.peek_if_hidden("wake", hud) is False      # the wake word has its own peek
    assert app_main.peek_if_hidden("notch", types.SimpleNamespace(hidden=False, set_hidden=calls.append)) is False
    assert app_main.peek_if_hidden("notch", None) is False
    assert calls == []
