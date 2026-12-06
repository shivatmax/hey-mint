# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A voice lock that can't read its voiceprint keeps Mint deaf to live speech (fail closed): the user is told why,
once - not while it rebuilds itself from the saved recordings."""
try:
    from mint.app import session
    from mint.voice import voicelock
except ImportError:
    from mint import session, voicelock


class _Fake:
    def __init__(self):
        self.printed = []

    def _print(self, text):
        self.printed.append(text)


def test_a_broken_voice_lock_is_told_once(monkeypatch):
    told = []
    monkeypatch.setattr(session.skills, "notify", lambda title, text: told.append(text))
    monkeypatch.setattr(voicelock, "health", lambda: {"blocking": True, "message": "Your voiceprint could not be read."})
    fake = _Fake()
    tell = session.Mint._tell_if_voice_lock_broken
    tell(fake)
    tell(fake)
    assert told == ["Your voiceprint could not be read."] and len(fake.printed) == 1
    fake._recalibrating = True
    tell(fake)                                                  # rebuilding: no new notice
    fake._recalibrating = False
    monkeypatch.setattr(voicelock, "health", lambda: {"blocking": False, "message": ""})
    tell(fake)
    assert len(told) == 1
