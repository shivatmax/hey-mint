# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""How loud Mint speaks (voice/loudness.py): changed where Mint plays its voice. Fakes only: no audio unit, no sound."""
import json
import os
import threading
import time

import numpy as np
import pytest
import test_voice_after_restart as after

from mint.core import prefs
from mint.voice import loudness

LOUD = (np.ones(2400) * 29000).astype(np.int16).tobytes()


@pytest.fixture
def speaker(monkeypatch):
    """A VoiceAudio with a fake player that notes its volume and what it was given."""
    set_to = []
    monkeypatch.setattr(after._Player, "setVolume_", lambda self, volume: set_to.append(round(volume, 4)))
    a, _, _, clock, players = after._make(monkeypatch)
    return a, players, set_to, clock


def after_a_moment(check):
    until = time.monotonic() + 5
    while not check() and time.monotonic() < until:
        time.sleep(0.005)
    assert check()


def given(players, n=-1):
    return np.frombuffer(players[-1].scheduled[n][0].data, dtype=np.float32)


def test_as_usual_nothing_is_touched(speaker):
    a, players, set_to, _ = speaker
    after._say(a, [after.CHUNK] * 2)
    assert set_to == [] and given(players)[0] == pytest.approx(1 / 32768)


def test_quieter_is_the_players_volume_so_that_it_is_heard_at_once(speaker):
    a, players, set_to, _ = speaker
    prefs.set("voice_loudness", 0.5)
    after._say(a, [LOUD])
    assert set_to == [0.25] and given(players).max() == pytest.approx(29000 / 32768)
    a.duck(True)                               # not sure whose voice cuts in: a quarter of that
    a.duck(False)
    assert set_to == [0.25, 0.0625, 0.25]


def test_louder_is_in_the_samples_and_never_past_full(speaker):
    a, players, set_to, _ = speaker
    prefs.set("voice_loudness", 1.5)
    after._say(a, [after.CHUNK, LOUD])
    assert set_to == [] and given(players, 0)[0] == pytest.approx(2.25 / 32768) and 0.9 < given(players).max() <= 1


def test_a_slider_moved_by_another_program_is_followed_while_mint_speaks(speaker, monkeypatch):
    a, players, set_to, clock = speaker
    after._say(a, [LOUD] * 3)
    prefs.PATH.write_text(json.dumps({**json.loads(prefs.PATH.read_text() if prefs.PATH.exists() else "{}"), "voice_loudness": 0.0}))
    os.utime(prefs.PATH, (1, 1))
    ran_on = []
    monkeypatch.setattr(prefs, "_listeners", [lambda key, value: ran_on.append((key, threading.current_thread().name))])
    players[-1].render(1)
    after_a_moment(lambda: not a._loudness_looks)
    assert set_to == [0.0]
    assert ran_on == [("voice_loudness", "voice-loudness")]      # never on the player's own thread: a rebuild waits for that one
    looks = []
    monkeypatch.setattr(prefs, "check_file", lambda: looks.append(1))
    players[-1].render(1)
    assert not a._loudness_looks and not looks                           # (a moment ago: not again for every piece of sound)


def test_a_new_player_gets_the_volume_too(speaker):
    a, players, set_to, _ = speaker
    prefs.set("voice_loudness", 0.5)
    after._say(a, [LOUD])
    players[-1].render()
    a.duck(True)
    a.restart("test")                          # other headphones: the engine is built anew
    assert len(players) == 2
    after._say(a, [LOUD])
    assert set_to == [0.25, 0.0625, 0.25]


def test_one_look_at_a_time(speaker, monkeypatch):
    a, players, _, clock = speaker
    looks, go_on = [], threading.Event()
    monkeypatch.setattr(prefs, "check_file", lambda: looks.append(1) or go_on.wait(5))
    after._say(a, [LOUD] * 2)
    for _ in range(2):
        clock.now += 1
        players[-1].render(1)
    after_a_moment(lambda: looks)
    assert looks == [1]                        # (a listener that takes long doesn't pile up threads)
    go_on.set()
    after_a_moment(lambda: not a._loudness_looks)


@pytest.mark.parametrize("value,level", [(0.4, 0.4), (9, 1.5), (-1, 0), ("x", 1), (None, 1), (float("nan"), 1), (True, 1), ("0.5", 0.5), (10**400, 1)])
def test_strange_levels(value, level):
    assert loudness.tidy(value) == level


def test_the_plain_speaker():
    assert loudness.adjusted(LOUD, 1.0) is LOUD
    quiet = np.frombuffer(loudness.adjusted(LOUD, 0.25), dtype=np.int16)
    loud = np.frombuffer(loudness.adjusted(LOUD, 2.25), dtype=np.int16)
    assert len(quiet) == 2400 and abs(int(quiet[0]) - 7250) < 3 and 29000 < loud[0] <= 32767
    assert loudness.adjusted(b"\x01", 0.5) == b"" and not any(loudness.adjusted(LOUD, 0.0))


def test_mint_sound_has_no_row_for_a_voice_that_is_off():
    prefs.set("voice_loudness", 0.7)
    assert loudness.shown() == {"level": 0.7, "silent": False}
    prefs.set("voice", False)                  # "Spoken replies": the row is there, and silent
    assert loudness.shown() == {"level": 0.7, "silent": True}
    assert loudness.wanted({"level": 7}) == {"level": 1.5, "silent": True}
    assert loudness.wanted({"silent": False}) == {"level": 0.7, "silent": False} and loudness.wanted("x") == loudness.shown()
    for key in ("voice_on", "assistant_on"):
        prefs.set(key, False)
        assert loudness.shown() is None, key
        prefs.set(key, True)
