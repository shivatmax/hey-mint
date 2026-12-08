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


# --- hovering the Ear's resting notch starts Mint with the hover already up ---------------------------------

def test_near_zone_is_the_hover_zone_of_the_notch():
    cx, top, nw, nh = 720.0, 900.0, 160.0, 32.0
    assert notch.near_zone(cx, top - 5, cx, top, nw, nh)
    assert notch.near_zone(cx - nw / 2 - notch.WING + 1, top - 5, cx, top, nw, nh)       # on the wing beside it
    assert not notch.near_zone(cx - nw / 2 - notch.WING - 1, top - 5, cx, top, nw, nh)   # past it: menu titles
    assert not notch.near_zone(cx, top - nh - 5, cx, top, nw, nh)                         # below the camera row


def test_a_pointer_already_resting_peeks_at_once():
    from mint.ui.notch_state import NotchState
    st = NotchState()
    st.pointer(True, 100.0, (10, 10))
    assert not st.peeking(100.0)                         # normally it waits 0.3 s
    assert st.rest_already(100.0) is True
    assert st.peeking(100.0)
    assert NotchState().rest_already(5.0) is False       # not on the notch: nothing to show


def test_started_by_hover_shows_the_hover_when_the_pointer_is_still_there():
    from mint.ui.notch_state import NotchState
    obj = object.__new__(notch.Notch)
    obj.cx, obj.top, obj.nw, obj.nh, obj.st = 720.0, 900.0, 160.0, 32.0, NotchState()
    assert obj.start_hovered(types.SimpleNamespace(x=725.0, y=895.0)) is True
    assert obj.st.peeking(__import__("time").monotonic())
    obj.st = NotchState()
    assert obj.start_hovered(types.SimpleNamespace(x=100.0, y=500.0)) is False       # pointer went away meanwhile
    assert not obj.st.hover


def test_main_starts_the_hover_only_for_the_notch_reason():
    calls = []
    ui = types.SimpleNamespace(start_hovered=lambda: calls.append(1) or True)
    assert app_main.hover_start("notch", ui) is True
    assert app_main.hover_start("wake", ui) is False and app_main.hover_start("notch", None) is False
    assert calls == [1]


def test_a_pointer_there_long_ago_does_not_reload_mint_but_one_just_there_does():
    from mint.app import ear
    assert ear.unload_code(False, 600.0) == ear.UNLOADED                # long gone: no reload loop
    assert ear.unload_code(False, 2.0) == ear.UNLOADED_HOVERED          # was on it as Mint shut down: start again
    assert ear.unload_code(False, ear.HOVER_WINDOW + 0.1) == ear.UNLOADED
    assert ear.unload_code(True, 0.0) == ear.UNLOADED                   # (hovering now: it never unloads, see below)


def test_mint_does_not_unload_while_the_notch_is_hovered_or_open():
    from mint.app import ear
    assert ear.notch_in_use(True, False) and ear.notch_in_use(False, True)
    assert not ear.notch_in_use(False, False)


def test_the_unload_loop_postpones_while_the_notch_is_in_use(monkeypatch):
    from mint.app.session import Mint as Session
    from mint.ui.notch_state import NotchState
    st = NotchState()
    st.hover = True
    monkeypatch.setattr(notch, "enabled", lambda: True)
    monkeypatch.setattr(notch.notch, "st", st, raising=False)
    assert Session._notch_in_use(object.__new__(Session)) is True
    st.hover = False
    assert Session._notch_in_use(object.__new__(Session)) is False
