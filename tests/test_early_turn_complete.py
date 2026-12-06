# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""gemini-3.8-live and gemini-4-live end their turn (turn_complete) right after a tool call and speak the answer only
after the tool result, as the next messages of the same connection (7 Dec benchmark; gemini-3.1 does not). Mint must
read on, not treat that early end as "the model went quiet", and not strike or nudge a model that is about to answer."""
import asyncio
import time
from types import SimpleNamespace as NS

import pytest

from mint.app import session


class _Live:
    def __init__(self):
        self.sent = []

    async def send_realtime_input(self, text=None, **_):
        self.sent.append(text)

    async def send_tool_response(self, **_):
        self.sent.append("tool_response")

    async def close(self):
        self.sent.append("closed")


class _Audio:
    full_duplex, playing, status, on_reconfigure = True, False, "fake", None

    def __getattr__(self, name):
        return lambda *a, **k: None


def _msg(**kw):
    base = dict(data=None, tool_call=None, server_content=None, usage_metadata=None, go_away=None,
                session_resumption_update=None, tool_call_cancellation=None)
    base.update(kw)
    return NS(**base)


def _content(**kw):
    base = dict(turn_complete=False, interrupted=False, input_transcription=None, output_transcription=None,
                generation_complete=False)
    base.update(kw)
    return NS(**base)


@pytest.fixture
def mint(monkeypatch):
    import mint.voice.engine as engine
    monkeypatch.setattr(engine, "VoiceAudio", lambda *a, **k: _Audio())
    m = session.Mint(text_mode=True)
    m.loop = asyncio.new_event_loop()
    m.session = _Live()
    m.printed = []
    m._print = m.printed.append
    m.played = []
    m._play_reply = m.played.append
    yield m
    m.loop.close()


@pytest.mark.parametrize("by_voice", [False, True])
def test_the_answer_after_an_early_turn_complete_is_played_and_nothing_is_nudged(mint, monkeypatch, by_voice):
    m = mint
    benched = []
    from mint.voice import live_models
    monkeypatch.setattr(live_models, "strike", lambda *a, **k: benched.append(a))
    monkeypatch.setattr(live_models, "record", lambda *a, **k: benched.append(a))

    async def run_batch(tool_call):                       # a tool that takes a moment, like a search
        m._busy = True
        await asyncio.sleep(0.3)
        m._busy = False
        m._tools_at = time.monotonic()
        await m.session.send_tool_response()
    monkeypatch.setattr(m, "_run_batch", run_batch)

    async def run():
        m.loop = asyncio.get_running_loop()
        m._stop_epoch = 1
        m._heard = "what's the temperature in Springfield today"
        m._typed_turn = not by_voice
        if by_voice:
            m._voice_turn, m._verdict, m._kind, m._after_wake = True, "act", "wake", True
            m._spoke_at = time.monotonic() - 0.5
        m._asked_at = time.monotonic() - 0.4
        call = NS(function_calls=[NS(id="c1", name="web_search", args={"query": "temperature Springfield"})])
        await m._handle(_msg(tool_call=call))
        await m._handle(_msg(server_content=_content(turn_complete=True)))       # the early end of the turn
        await asyncio.sleep(0.7)                                                   # the tool finishes, result goes back
        await m._handle(_msg(data=b"\0\0" * 100))                                  # the answer, on the next message
        await m._handle(_msg(server_content=_content(output_transcription=NS(text="It is 21 degrees."))))
        await m._handle(_msg(server_content=_content(turn_complete=True)))
        await asyncio.sleep(0.6)                                                   # watchers get their look
    asyncio.run(run())
    assert m.played == [b"\0\0" * 100]                     # the answer is played
    assert m._tools_unspoken == 0 and m._answered_at > 0
    assert benched == []                                    # no model is struck
    assert "closed" not in m.session.sent and not [s for s in m.session.sent if s and "Mint note" in s]
    assert not [p for p in m.printed if "went quiet" in p or "autopilot" in p or "didn't start" in p]
