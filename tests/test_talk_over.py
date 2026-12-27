# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Talking to Mint while a tool runs: the server no longer cancels the call, a repeat of it is not run twice, and a
new request does not wait for it. Fake Live session, no network."""
import asyncio
import time
from types import SimpleNamespace as NS

import pytest
from google.genai import types
from test_tool_storm import _Live, _slow_tool, mint  # noqa: F401  (the fixture)

from mint.agents.runtime import hub
from mint.app import session


def _call(*calls):
    return NS(function_calls=[NS(id=i, name=n, args=a) for i, n, a in calls])


def _said(message):
    return NS(data=None, tool_call=message, server_content=None, usage_metadata=None, go_away=None,
              session_resumption_update=None, tool_call_cancellation=None)


def _go(m, scenario):
    async def go():
        m.loop = asyncio.get_running_loop()
        m.session = _Live()
        await scenario()
        for task in asyncio.all_tasks():
            if task is not asyncio.current_task():
                task.cancel()
    asyncio.run(go())


def _answers(m) -> dict:
    return {r.id: r.response["result"] for batch in m.session.responses for r in batch}


async def _until(check, seconds=5.0):
    end = time.monotonic() + seconds
    while not check() and time.monotonic() < end:
        await asyncio.sleep(0.02)
    assert check()


def test_slow_lookups_are_declared_so_the_user_can_talk_over_them():
    declared = [types.Tool(function_declarations=[types.FunctionDeclaration(name=n, description="x")
                                                  for n in ("web_answer", "open_app", "use_tool")])]
    out = {d.name: d.behavior for t in session._talk_over(declared) for d in t.function_declarations}
    assert out["web_answer"] == out["use_tool"] == types.Behavior.NON_BLOCKING
    assert out["open_app"] is None                       # quick and on the screen: the model waits for it
    assert all(d.behavior is None for d in declared[0].function_declarations)      # the shared ones stay as they were


def test_what_the_session_declares():
    declared = {d.name: d.behavior for t in session._live_config().tools for d in t.function_declarations or []}
    assert declared["web_answer"] == types.Behavior.NON_BLOCKING
    assert declared["type_text"] is None and declared["stop_listening"] is None


def test_the_same_call_again_while_it_runs_is_not_run_twice(mint, monkeypatch):  # noqa: F811
    started = _slow_tool(mint, monkeypatch, 0.3)

    async def scenario():
        await mint._handle(_said(_call(("a", "use_tool", {"name": "set_timer", "args": {"minutes": 5}}))))
        await _until(lambda: started)
        mint._last_chunk_at = time.monotonic()                       # "by the way, what's seven plus five?"
        await mint._handle(_said(_call(("b", "use_tool", {"args": {"minutes": 5}, "name": "set_timer"}))))
        await _until(lambda: len(_answers(mint)) == 2)
        assert len(started) == 1
        assert "ALREADY DONE" in _answers(mint)["b"] and "answer to" in _answers(mint)["b"]
    _go(mint, scenario)


def test_the_same_call_after_it_ended_runs_again(mint, monkeypatch):  # noqa: F811
    started = _slow_tool(mint, monkeypatch, 0.05)

    async def scenario():
        for i in ("a", "b"):
            await mint._handle(_said(_call((i, "use_tool", {"name": "set_timer", "args": {"minutes": 5}}))))
            await _until(lambda i=i: i in _answers(mint))
        assert len(started) == 2                                     # "another timer for five minutes"
    _go(mint, scenario)


def test_a_failed_call_may_be_tried_again(mint, monkeypatch):  # noqa: F811
    tried = []

    async def run_one(name, args):
        tried.append(name)
        await asyncio.sleep(0.2)
        return "FAILED: no internet", None
    monkeypatch.setattr(mint, "_run_one", run_one)

    async def scenario():
        await mint._handle(_said(_call(("a", "weather", {"place": "Lisbon"}))))
        await _until(lambda: tried)
        await mint._handle(_said(_call(("b", "weather", {"place": "Lisbon"}))))
        await _until(lambda: len(_answers(mint)) == 2)
        assert len(tried) == 2
    _go(mint, scenario)


def test_a_new_request_does_not_wait_for_the_slow_one(mint, monkeypatch):  # noqa: F811
    started = []

    async def run_one(name, args):
        started.append(name)
        await asyncio.sleep(3 if name == "web_answer" else 0.01)
        return f"{name} answered", None
    monkeypatch.setattr(mint, "_run_one", run_one)

    async def scenario():
        await mint._handle(_said(_call(("a", "web_answer", {"question": "gold price"}))))
        await _until(lambda: started)
        began = time.monotonic()
        mint._last_chunk_at = time.monotonic()                      # the last words of the first request, late
        await mint._handle(_said(_call(("x", "read_url", {"url": "https://example.com"}))))
        await asyncio.sleep(0.05)
        assert not mint._detach_now.is_set()
        mint._batch_at -= 2                                         # ... and said two seconds into the work
        await mint._handle(_said(_call(("b", "weather", {"place": "Lisbon"}))))
        await _until(lambda: "b" in _answers(mint))
        assert time.monotonic() - began < 1.5
        assert _answers(mint)["b"] == "weather answered"
        assert _answers(mint)["a"].startswith("STILL RUNNING")      # its answer comes as a report when it ends
        assert any(r.agent.get("runner") == "detached" for r in hub.runs.values())
    _go(mint, scenario)


def test_the_models_own_next_call_waits_its_turn(mint, monkeypatch):  # noqa: F811
    """No words from the user in between: one step after another, as before."""
    started = _slow_tool(mint, monkeypatch, 0.4)

    async def scenario():
        mint._last_chunk_at = time.monotonic() - 5
        await mint._handle(_said(_call(("a", "weather", {"place": "Lisbon"}))))
        await _until(lambda: started)
        await mint._handle(_said(_call(("b", "weather", {"place": "Porto"}))))
        await _until(lambda: len(_answers(mint)) == 2)
        assert not _answers(mint)["a"].startswith("STILL RUNNING")
    _go(mint, scenario)


@pytest.mark.parametrize("name", sorted(session.TALK_OVER))
def test_talked_over_tools_exist(name):
    from mint.tools import diet, registry
    names = {d.name for t in registry.tools() for d in t.function_declarations or []} | set(diet.BRIDGE)
    assert name in names


def test_a_repeat_of_a_call_still_waiting_its_turn_is_not_run_twice(mint, monkeypatch):  # noqa: F811
    started = _slow_tool(mint, monkeypatch, 0.3)

    async def scenario():
        await mint._handle(_said(_call(("a", "web_answer", {"question": "gold"}))))
        await _until(lambda: started)
        await mint._handle(_said(_call(("b", "use_tool", {"name": "set_timer", "args": {"minutes": 5}}))))
        await mint._handle(_said(_call(("c", "use_tool", {"name": "set_timer", "args": {"minutes": 5}}))))
        await _until(lambda: len(_answers(mint)) == 3)
        assert len(started) == 2 and "ALREADY DONE" in _answers(mint)["c"]
        assert not mint._open_calls
        await mint._handle(_said(_call(("d", "use_tool", {"name": "set_timer", "args": {"minutes": 5}}))))
        await _until(lambda: "d" in _answers(mint))
        assert "ALREADY DONE, not repeated: you asked" not in _answers(mint)["d"]      # later: a new request
    _go(mint, scenario)


def test_which_one_is_no_message_sent(mint, monkeypatch):  # noqa: F811
    """Two fields match: nothing was typed yet, so the answer "number 2" is not a second message."""
    done = []

    async def tool(name, args):
        done.append(args["target"])
        return ("WHICH ONE? Nothing was done yet: 2 controls match" if len(done) == 1 else "CONFIRMED: typed, sent"), None
    monkeypatch.setattr(mint, "_run_detachable", tool)
    monkeypatch.setattr(session, "_messaging_front", lambda: True)      # whatever is in front on this Mac

    async def scenario():
        for i, target in enumerate(("message", "number 2", "number 2")):
            await mint._run_tools(_call((str(i), "ui_act", {"action": "type", "target": target, "text": "on my way",
                                                            "press_return": True})))
        assert done == ["message", "number 2"]
        assert "CONFIRMED" in _answers(mint)["1"]
        assert "NOT SENT AGAIN" in _answers(mint)["2"] or "ALREADY" in _answers(mint)["2"]
    _go(mint, scenario)


def test_what_was_typed_but_held_back_can_still_be_sent(mint, monkeypatch):  # noqa: F811
    """ "Write it but don't send it", then "send it now": nothing was sent the first time."""
    done = []

    async def tool(name, args):
        done.append(args["target"])
        return "CONFIRMED: Typed 'on my way'; NOT sent: the user said not to send it", None
    monkeypatch.setattr(mint, "_run_detachable", tool)
    monkeypatch.setattr(session, "_messaging_front", lambda: True)      # whatever is in front on this Mac

    async def scenario():
        for i, target in enumerate(("message", "the message box")):
            await mint._run_tools(_call((str(i), "ui_act", {"action": "type", "target": target, "text": "on my way",
                                                            "press_return": True})))
        assert done == ["message", "the message box"], _answers(mint)
    _go(mint, scenario)
