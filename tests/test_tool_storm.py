# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""9 Dec tool storm: a slow web_answer got a realtime text line 0.6 s in, the Live server read it as the user talking
over the call and cancelled it, the call went to the background, the model asked the same question again - 14 runs
(task-13..26) of one question in 17 seconds. Fake Live session events, no network."""
import asyncio
from types import SimpleNamespace as NS

import pytest

from mint.agents.runtime import hub
from mint.app import background, session


class _Live:
    """Like the Live server: realtime input while a tool call is pending cancels it (the 9 Dec log)."""

    def __init__(self, on_input=None):
        self.texts, self.responses, self.on_input = [], [], on_input

    async def send_realtime_input(self, text=None, **_):
        self.texts.append(text)
        if self.on_input:
            self.on_input(text)

    async def send_tool_response(self, function_responses=None, **_):
        self.responses.append(function_responses)

    async def close(self):
        pass


class _Audio:
    full_duplex, playing, status, on_reconfigure = True, False, "fake", None

    def __getattr__(self, name):
        return lambda *a, **k: None


def _call(i, name="web_answer", **args):
    return NS(function_calls=[NS(id=f"c{i}", name=name, args=args)])


def _cancellation(i):
    return NS(data=None, tool_call=None, server_content=None, usage_metadata=None, go_away=None,
              session_resumption_update=None, tool_call_cancellation=NS(ids=[f"c{i}"]))


@pytest.fixture
def mint(monkeypatch):
    import mint.voice.engine as engine
    monkeypatch.setattr(engine, "VoiceAudio", lambda *a, **k: _Audio())
    monkeypatch.setattr(session, "_trace", lambda *a, **k: None)
    m = session.Mint(text_mode=True)
    m.loop = asyncio.new_event_loop()
    m.printed = []
    m._print = m.printed.append
    hub.runs.clear()
    yield m
    hub.runs.clear()
    m.loop.close()


def _slow_tool(m, monkeypatch, seconds=1.5):
    started = []

    async def run_one(name, args):
        started.append((name, dict(args)))
        await asyncio.sleep(seconds)
        return f"answer to {args.get('question')}", None
    monkeypatch.setattr(m, "_run_one", run_one)
    from mint.app import pending_work
    monkeypatch.setattr(pending_work, "slow_line", lambda n, a: "Reading the web, about 15 seconds")
    return started


def test_the_slow_line_never_reaches_the_server_while_the_call_is_pending(mint, monkeypatch):
    """The cause: that line cancelled the call. The fake server cancels on any realtime input."""
    m = mint
    started = _slow_tool(m, monkeypatch)
    m.session = _Live(on_input=lambda text: m.loop.create_task(m._handle(_cancellation(1))))
    m.loop.run_until_complete(m._run_tools(_call(1, question="three comedies")))
    assert m.session.texts == []                      # nothing said to the server mid-call
    assert not any("cancelled" in p for p in m.printed)
    assert len(started) == 1 and m.session.responses[0][0].response["result"].startswith("answer to")


def test_a_note_waits_for_the_pending_call(mint):
    m = mint
    m.session = _Live()
    m._batch = [("c1", "web_answer")]
    m.loop.run_until_complete(m._send_note("nudge"))
    m.loop.run_until_complete(m._send_note("nudge"))
    assert m.session.texts == []
    m._batch = []
    m.loop.run_until_complete(m._flush_held_notes())
    assert m.session.texts == ["nudge"]               # once


def test_the_same_question_again_joins_the_running_call(mint, monkeypatch):
    """After a cancel-to-background the model asked again (14x). Now: one run, the repeats are told so."""
    m = mint
    m.session = _Live()
    started = _slow_tool(m, monkeypatch, seconds=3)
    questions = ["recommend three comedy action movies in order", "three comedy action movies, recommend in order",
                 "recommend three comedy action movies in order and why"]

    async def go():
        t = asyncio.ensure_future(m._run_tools(_call(1, question=questions[0])))
        await asyncio.sleep(0.3)
        m._detach_now.set()                            # the server cancelled: it goes on in the background
        await t
        for i, q in enumerate(questions[1:], 2):
            await m._run_tools(_call(i, question=q))
        await asyncio.sleep(3.2)

    m.loop.run_until_complete(go())
    assert len(started) == 1
    told = [r[0].response["result"] for r in m.session.responses]
    assert told[0].startswith("STILL RUNNING")
    assert all(t.startswith("ALREADY") for t in told[1:])
    assert len([r for r in hub.runs.values() if r.agent.get("runner") == "detached"]) == 1


def test_the_answer_is_told_to_the_user_not_kept_quiet():
    run = NS(agent={"runner": "detached"}, why="interrupted", task="web_answer(q)", id="task-1", tool="web_answer")
    text = background.report(run, "done", "1. Hot Fuzz " * 100)
    assert text.startswith("The answer to your interrupted call") and len(text) > 600


def test_different_questions_run_side_by_side_up_to_a_cap(mint, monkeypatch):
    m = mint
    m.session = _Live()
    started = _slow_tool(m, monkeypatch, seconds=3)

    async def go():
        for i, q in enumerate(["weather in Paris", "stock market closing news", "best pasta recipe"], 1):
            t = asyncio.ensure_future(m._run_tools(_call(i, question=q)))
            await asyncio.sleep(0.3)
            m._detach_now.set()
            await t
        await asyncio.sleep(3.2)

    m.loop.run_until_complete(go())
    assert len(started) == 2                            # two ran; the third was told to wait, not run
    told = [r[0].response["result"] for r in m.session.responses]
    assert told[0].startswith("STILL RUNNING") and told[1].startswith("STILL RUNNING")
    assert told[2].startswith("NOT RUN: 2 web_answer")
    assert len({r.id for r in hub.runs.values()}) == 2  # each tracked under its own id


def test_a_read_just_answered_is_not_asked_again(mint, monkeypatch):
    m = mint
    m.session = _Live()
    started = _slow_tool(m, monkeypatch, seconds=0.01)

    async def go():
        await m._run_tools(_call(1, question="best comedy action movies"))
        await m._run_tools(_call(2, question="comedy action movies best"))
    m.loop.run_until_complete(go())
    assert len(started) == 1
    assert m.session.responses[1][0].response["result"].startswith("ALREADY ANSWERED")


def test_fuzzy_sets_agree():
    assert session._FUZZY_READS == background.FUZZY


def test_similar_is_strict_enough():
    assert background.similar("web_answer", {"question": "weather in Paris"}, {"question": "weather in Paris today"})
    assert not background.similar("web_answer", {"question": "weather in Paris"}, {"question": "best pasta recipe"})
    assert not background.similar("open_app", {"app": "Mail"}, {"app": "Mail2"})
