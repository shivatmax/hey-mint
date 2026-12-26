# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A modifier brushed during a long dictation or talk hold does not throw the words away."""

import time

import pytest

from mint.core import hotkeys

FN, CONTROL, SHIFT = 1 << 23, 1 << 18, 1 << 17


class Event:
    def __init__(self, code, flags):
        self.code, self.flags = code, flags

    def keyCode(self):
        return self.code

    def modifierFlags(self):
        return self.flags


def _held(seconds):
    pytest.importorskip("PyObjCTools")
    calls = []
    hold = hotkeys.ModifierHold("fn", lambda: calls.append("hold"), lambda: calls.append("release"),
                                on_cancel=lambda: calls.append("cancel"), on_drop=lambda: calls.append("drop"))
    hold.down_at, hold.holding, hold.started = time.monotonic() - seconds, True, True
    return hold, calls


@pytest.mark.parametrize("code, flag", [(56, SHIFT), (59, CONTROL)])
def test_a_brushed_key_after_a_while_keeps_the_dictation(code, flag):
    hold, calls = _held(20.0)
    hold._flags(Event(code, FN | flag))          # pressed
    hold._flags(Event(code, FN))                 # and let go
    assert calls == []
    hold._flags(Event(63, 0))                    # fn up: typed as usual
    assert calls == ["release"]


def test_at_the_start_of_a_hold_it_is_still_a_shortcut():
    hold, calls = _held(0.5)
    hold._flags(Event(59, FN | CONTROL))
    assert calls == ["cancel"]


def _chord(seconds):
    calls = []
    chord = hotkeys.ModifierChord("fn+ctrl", lambda: calls.append("hold"), lambda: calls.append("release"))
    chord.down_at, chord.holding = time.monotonic() - seconds, True
    return chord, calls


def test_a_brushed_key_does_not_cut_a_long_talk_hold_short():
    chord, calls = _chord(20.0)
    chord.flags(Event(56, chord.mask | SHIFT))
    chord.flags(Event(56, chord.mask))
    assert calls == []
    chord.flags(Event(59, FN))                   # one of its own keys up: now it is over
    assert calls == ["release"]


def test_a_third_key_early_in_a_talk_hold_still_ends_it():
    chord, calls = _chord(0.5)
    chord.flags(Event(56, chord.mask | SHIFT))
    assert calls == ["release"]
