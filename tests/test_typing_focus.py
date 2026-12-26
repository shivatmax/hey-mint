# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors
"""Typing stays where it began (fastinput.TypingWatch): a click into another field, window or app in the middle of
a long text stops it, and what was typed is reported. Every system call is faked: nothing is really typed."""
import types

import pytest

from mint.screen import axkit, effect, hands
from mint.tools import fastinput


@pytest.fixture
def mac(monkeypatch):
    """A fake Mac: two fields in one window, one in another; who is in front; every character that was sent."""
    w = types.SimpleNamespace(front=200, idle=1e9, sent="", keys=[], events={}, at={})
    w.fields = {"to": "main", "body": "main", "chat": "other", "secret": "main"}
    w.focus = "body"

    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    monkeypatch.setattr(fastinput, "_front_pid", lambda: w.front)
    monkeypatch.setattr(fastinput, "_since_user_acted", lambda: w.idle)
    clock = [100.0]                              # typing takes its real time, without waiting for it
    monkeypatch.setattr(fastinput, "time", types.SimpleNamespace(
        monotonic=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s)))

    class Quartz:
        def CGEventCreateKeyboardEvent(self, source, code, down):
            return {"code": code, "down": down, "text": ""}

        def CGEventKeyboardSetUnicodeString(self, event, n, ch):
            event["text"] = ch

        def CGEventSetFlags(self, event, flags):
            pass

    monkeypatch.setattr(fastinput, "Quartz", Quartz())

    def post(event, pid=None):
        assert pid == 200, "keys went somewhere other than the app typing began in"
        if event["down"]:
            w.sent += event["text"] or {36: "\n", 48: "\t"}[event["code"]]
            w.at.pop(len(w.sent), lambda: None)()           # what happens after the n-th character

    monkeypatch.setattr(fastinput, "_post", post)
    monkeypatch.setattr(axkit, "focused_element", lambda pid=None: w.focus)

    def attr(element, name):
        if name == "AXWindow":
            return w.fields.get(element)
        if name == "AXSubrole":
            return "AXSecureTextField" if element == "secret" else ""
        return "AXTextArea" if name == "AXRole" else None

    monkeypatch.setattr(axkit, "attr", attr)
    yield w
    fastinput._stop.reason = ""


def after(mac, n, **changes):
    mac.at[n] = lambda: mac.__dict__.update(changes)


TEXT = "Dear Alex, the Acme order is ready."


def test_a_long_text_goes_in_whole_when_nothing_changes(mac):
    assert fastinput.type_unicode(TEXT, pid=200) == len(TEXT) and mac.sent == TEXT
    assert fastinput.why_stopped() == ""


def test_the_user_clicking_another_field_stops_the_typing(mac):
    after(mac, 5, focus="to", idle=0.0)
    sent = fastinput.type_unicode(TEXT, pid=200)
    assert sent == len(mac.sent) and 5 <= sent <= 6 and "another field" in fastinput.why_stopped()


def test_another_window_stops_it_whoever_moved_the_focus(mac):
    after(mac, 5, focus="chat")
    assert fastinput.type_unicode(TEXT, pid=200) <= 6 and "another window" in fastinput.why_stopped()


def test_switching_to_another_app_stops_it(mac):
    after(mac, 5, front=100)
    assert fastinput.type_unicode(TEXT, pid=200) <= 6 and "another app" in fastinput.why_stopped()


def test_a_password_field_never_gets_the_rest(mac):
    after(mac, 5, focus="secret")
    assert fastinput.type_unicode(TEXT, pid=200) <= 6 and "password" in fastinput.why_stopped()


def test_the_app_moving_the_focus_itself_is_not_the_user(mac):
    after(mac, 1, focus="to")                     # a cell editor opening on the first key, say
    assert fastinput.type_unicode(TEXT, pid=200) == len(TEXT)


def test_tab_may_move_on_to_the_next_field(mac):
    mac.focus = "to"
    after(mac, 5, focus="body", idle=0.0)         # the fifth character is the Tab
    assert fastinput.type_unicode("Alex\tHello", pid=200) == 10 and mac.sent == "Alex\tHello"


def test_an_app_already_behind_is_not_a_switch(mac):
    mac.front = 100
    assert fastinput.type_unicode(TEXT, pid=200) == len(TEXT)


def test_without_a_pid_the_keys_stay_with_the_app_that_was_in_front(mac):
    after(mac, 5, front=100)
    assert fastinput.type_unicode(TEXT) <= 6          # post() checks every event went to 200


@pytest.fixture
def forward(mac, monkeypatch):
    """hands.type_text down the key-event way (web content)."""
    from mint.screen import operator
    monkeypatch.setattr(hands, "password_focused", lambda pid=None: False)
    monkeypatch.setattr(hands, "front_pid", lambda: mac.front)
    monkeypatch.setattr(operator, "on_current_space", lambda pid: True)
    monkeypatch.setattr(effect, "ax_insert", lambda *a, **k: ("skipped", 0, "web content"))
    monkeypatch.setattr(fastinput, "press_key", lambda key, mods=None, times=1, pid=None: mac.keys.append(key))
    return mac


def test_hands_reports_how_much_went_in_and_does_not_press_return(forward):
    after(forward, 5, focus="chat", idle=0.0)
    done = hands.type_text(TEXT, pid=200, enter=True)
    assert done.effect == hands.REFUSED and f"of {len(TEXT)} characters" in done.detail
    assert f"only {len(forward.sent)} of" in done.detail and "another window" in done.detail
    assert forward.keys == []


def test_hands_does_not_press_return_when_the_focus_moved_after_the_last_character(forward):
    after(forward, len(TEXT), focus="chat")
    done = hands.type_text(TEXT, pid=200, enter=True)
    assert done.effect == hands.REFUSED and "Return was not pressed" in done.detail and forward.keys == []


def test_hands_never_selects_all_in_a_field_the_user_just_moved_to(forward, monkeypatch):
    class Front(hands.Front):
        def __enter__(self):                       # the user clicks elsewhere while Mint waits for the front
            forward.__dict__.update(focus="chat", idle=0.0)
            return self

    monkeypatch.setattr(hands, "Front", Front)
    done = hands.type_text(TEXT, pid=200, clear=True)
    assert done.effect == hands.REFUSED and "only 0 of" in done.detail
    assert forward.keys == [] and forward.sent == ""
