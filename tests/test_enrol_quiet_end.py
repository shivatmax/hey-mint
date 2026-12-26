# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The try-it step at the end of voice training ends by its clock, also in a silent room."""

from mint.voice import enroll


def test_the_try_it_step_ends_when_nobody_speaks():
    done = []
    e = enroll.Enroller(lambda *a: None, lambda ok, message: done.append(ok), test_seconds=25.0)
    e.step, e._test_until = "test", 0.0                     # its time is up
    e.feed(b"\x00\x00" * 1600, 0.0)                         # the microphone hears a quiet room
    assert done == [True] and e.step == "done"
    e.feed(b"\x00\x00" * 1600, 0.0)
    assert done == [True]                                   # said once
