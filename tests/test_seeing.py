# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""See my screen while I talk: when a picture goes to the model and when it must not. No real window is looked at."""
import asyncio

import pytest
from test_voice_path import _run, mint  # noqa: F401  (the fixture)

from mint.app import seeing, session
from mint.core import prefs
from mint.screen import memory_sources as sources

NOTES = {"pid": 1, "bundle": "com.apple.Notes", "name": "Notes"}


@pytest.fixture
def window(monkeypatch):
    """What is in front, as the parts of seeing.window_now see it."""
    now = {"app": NOTES, "seen": {"title": "Plan", "window_id": 7, "secure": False}, "picture": b"one", "private": False}
    monkeypatch.setattr(sources, "front", lambda: now["app"])
    monkeypatch.setattr(sources, "read", lambda pid, **k: now["seen"])
    monkeypatch.setattr(sources, "browsers", lambda: frozenset({"com.google.Chrome", "com.vivaldi.Vivaldi"}))
    monkeypatch.setattr(sources, "private_window", lambda *a: now["private"])
    monkeypatch.setattr(sources, "window_image", lambda i: now["picture"] or None)
    monkeypatch.setattr(sources, "jpeg", lambda image, *a: image)
    monkeypatch.setattr(seeing, "nothing_to_see", lambda: b"NOT SHOWN")
    return now


def _goes(ahead):
    """What is sent now, as the session does it."""
    picture, real = ahead.next()
    if picture:
        ahead.sent(picture, real)
    return picture


def test_a_picture_only_when_the_window_has_changed(window):
    ahead = seeing.Ahead()
    assert _goes(ahead) == b"one" and _goes(ahead) == b""
    window["picture"] = b"two"
    assert ahead.next() == (b"two", True)             # (not sent after all)
    assert _goes(ahead) == b"two" and _goes(ahead) == b""
    ahead.reset()                                    # a new connection
    assert _goes(ahead) == b"two"


@pytest.mark.parametrize("front", [
    {"app": {"pid": 1, "bundle": "com.1password.1password", "name": "1Password"}},
    {"app": {"pid": 1, "bundle": "com.google.Chrome", "name": "Chrome"}, "private": True},
    {"app": {"pid": 1, "bundle": "com.vivaldi.Vivaldi", "name": "Vivaldi"}},
    {"seen": {"title": "", "secure": True, "window_id": 7}},
    {"seen": {"title": "Acme - Private Browsing", "window_id": 7}},
    {"picture": b""},
    {"app": None}])
def test_what_is_never_shown_and_that_the_model_is_told_once(window, front):
    ahead = seeing.Ahead()
    before = dict(window)
    window.update(front)
    assert _goes(ahead) == b""                       # nothing was shown before: nothing to correct
    window.update(before)
    assert _goes(ahead) == b"one"
    window.update(front)
    assert ahead.next() == (b"NOT SHOWN", False)     # (it did not go: said again next time)
    assert _goes(ahead) == b"NOT SHOWN" and _goes(ahead) == b""
    window.update(before)
    assert _goes(ahead) == b"one"


def test_the_picture_that_says_so_is_a_jpeg():
    assert seeing.nothing_to_see()[:2] == b"\xff\xd8"


def test_one_utterance_one_beginning():
    ahead = seeing.Ahead()
    assert [ahead.begins(t) for t in (0, 0.1, 1.0, 2.0, 4.0)] == [True, False, False, False, True]


@pytest.fixture
def seeing_mint(mint, window, monkeypatch):  # noqa: F811
    m = mint
    m.frames = []

    async def send(**kinds):
        if "video" in kinds:
            m.frames.append(kinds["video"].data)
    m.session.send_realtime_input = send
    m.asleep = m.paused = False
    monkeypatch.setitem(prefs.DEFAULTS, seeing.PREF, True)
    monkeypatch.setattr(seeing, "_sent_at", float("-inf"))
    return m


def test_it_goes_as_the_user_begins_to_speak(seeing_mint):
    m = seeing_mint

    async def scenario():
        for _ in range(5):
            m._see_ahead()
        await asyncio.sleep(0.1)
        assert m.frames == [b"one"] and seeing.seen_lately()
    _run(m, scenario)


@pytest.mark.parametrize("case", ["off", "mint talks", "no connection", "asleep by then", "too late", "reconnected"])
def test_when_it_does_not_go(seeing_mint, monkeypatch, case):
    m = seeing_mint
    if case == "off":
        monkeypatch.setitem(prefs.DEFAULTS, seeing.PREF, False)
    elif case == "mint talks":
        m.audio.playing = True
    elif case == "no connection":
        m.session = None
    elif case == "too late":
        monkeypatch.setattr(seeing, "LATEST", -1)

    async def scenario():
        m._see_ahead()
        if case == "asleep by then":
            m.asleep = True
        elif case == "reconnected":
            m.session = object()
        await asyncio.sleep(0.1)
        assert m.frames == [] and not seeing.seen_lately()
    _run(m, scenario)


def test_words_begun_over_mints_voice_get_their_picture_once_it_stops(seeing_mint):
    m = seeing_mint

    async def scenario():
        m.audio.playing = True
        m._see_ahead()
        m.audio.playing = False
        m._see_ahead()                                 # the same sentence goes on
        await asyncio.sleep(0.1)
        assert m.frames == [b"one"]
    _run(m, scenario)


def test_an_out_of_date_picture_is_put_right_even_late_or_after_an_error(seeing_mint, window, monkeypatch):
    m = seeing_mint

    async def scenario():
        await m._send_seen(m.session)
        window["picture"] = b""
        working = m.session.send_realtime_input

        async def broken(**_):
            raise ConnectionError
        m.session.send_realtime_input = broken
        await m._send_seen(m.session)
        m.session.send_realtime_input = working
        monkeypatch.setattr(seeing, "LATEST", -1)
        await m._send_seen(m.session)
        assert m.frames == [b"one", b"NOT SHOWN"]
    _run(m, scenario)


def test_a_picture_is_no_check_for_updates(monkeypatch):
    from mint.app import autopilot, pending_work
    monkeypatch.setattr(autopilot, "looked", lambda: False)
    monkeypatch.setattr(seeing, "_sent_at", float("inf"))
    assert pending_work.unchecked_version("No, you're on the latest version.", "is there an update?")
    assert not pending_work.unbacked("The upload is finished.", "check if the upload is finished")


def test_the_model_is_told_about_the_pictures_only_with_the_setting_on(monkeypatch):
    def prompt():
        return session._live_config().system_instruction.parts[0].text
    assert prefs.DEFAULTS[seeing.PREF] is False and seeing.NOTE not in prompt()
    monkeypatch.setitem(prefs.DEFAULTS, seeing.PREF, True)
    assert seeing.NOTE in prompt()
    from mint.app import main
    assert seeing.PREF in main.RECONNECT_KEYS
