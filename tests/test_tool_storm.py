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
    questions = ["recommend three comedy action movies in order",
                 "Please recommend three comedy action movies in order?", "Recommend three comedy action movies in order."]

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


def test_different_questions_run_side_by_side_and_the_third_waits_its_turn(mint, monkeypatch):
    """Two at once; the third is queued (not refused and lost) and runs when a slot frees, each under its own id."""
    m = mint
    m.session = _Live()
    running, peak, started = [], [0], []

    async def run_one(name, args):
        started.append(args["question"])
        running.append(1)
        peak[0] = max(peak[0], len(running))
        await asyncio.sleep(1.5)
        running.pop()
        return f"answer to {args['question']}", None
    monkeypatch.setattr(m, "_run_one", run_one)

    async def go():
        for i, q in enumerate(["weather in Paris", "stock market closing news", "best pasta recipe"], 1):
            t = asyncio.ensure_future(m._run_tools(_call(i, question=q)))
            await asyncio.sleep(0.3)
            m._detach_now.set()
            await t
        await asyncio.sleep(4.5)

    m.loop.run_until_complete(go())
    assert len(started) == 3 and peak[0] == 2
    told = [r[0].response["result"] for r in m.session.responses]
    assert all(t.startswith("STILL RUNNING") for t in told)
    assert len({r.id for r in hub.runs.values()}) == 3


def test_the_cap_never_touches_action_tools(mint, monkeypatch):
    m = mint
    m.session = _Live()
    started = []

    async def run_one(name, args):
        started.append(args["n"])
        await asyncio.sleep(1)
        return "ok", None
    monkeypatch.setattr(m, "_run_one", run_one)

    async def go():
        for i in range(1, 4):
            t = asyncio.ensure_future(m._run_tools(_call(i, name="send_message", n=i)))
            await asyncio.sleep(0.3)
            m._detach_now.set()
            await t
    m.loop.run_until_complete(go())
    assert started == [1, 2, 3]                         # all three started at once


def test_a_read_just_answered_is_not_asked_again(mint, monkeypatch):
    m = mint
    m.session = _Live()
    started = _slow_tool(m, monkeypatch, seconds=0.01)

    async def go():
        await m._run_tools(_call(1, question="best comedy action movies"))
        await m._run_tools(_call(2, question="Best comedy action movies please"))
    m.loop.run_until_complete(go())
    assert len(started) == 1
    assert m.session.responses[1][0].response["result"].startswith("ALREADY ANSWERED")


def test_fuzzy_sets_agree():
    assert session._FUZZY_READS == background.FUZZY


def test_similar_is_strict_enough():
    assert background.similar("web_answer", {"question": "weather in Paris"}, {"question": "Weather in Paris"})
    assert not background.similar("web_answer", {"question": "weather in Paris"}, {"question": "best pasta recipe"})
    assert not background.similar("open_app", {"app": "Mail"}, {"app": "Mail2"})


@pytest.mark.parametrize("a,b", [
    ("weather in Paris today", "weather in London today"),
    ("weather in Paris today", "weather in Paris tomorrow"),
    ("stock price of AAPL", "stock price of MSFT"),
    ("flights from Delhi to Mumbai", "flights from Mumbai to Delhi"),
    ("flights from Delhi to Mumbai", "flights to Delhi from Mumbai"),
    ("best movies of 2023", "best movies of 2024"),
])
def test_different_questions_are_never_the_same(a, b):
    assert not background.similar("web_answer", {"question": a}, {"question": b})
    assert not background.similar("web_answer", {"question": b}, {"question": a})





def test_a_different_question_gets_its_own_answer(mint, monkeypatch):
    m = mint
    m.session = _Live()
    started = _slow_tool(m, monkeypatch, seconds=0.01)

    async def go():
        await m._run_tools(_call(1, question="weather in Paris today"))
        await m._run_tools(_call(2, question="weather in London today"))
    m.loop.run_until_complete(go())
    assert len(started) == 2


def test_asking_again_runs_it_again(mint, monkeypatch):
    m = mint
    m.session = _Live()
    started = _slow_tool(m, monkeypatch, seconds=0.01)
    from mint.app import live
    monkeypatch.setattr(live, "request", lambda *a, **k: "check the weather again")

    async def go():
        await m._run_tools(_call(1, question="weather in Paris today"))
        await m._run_tools(_call(2, question="weather in Paris today"))
    m.loop.run_until_complete(go())
    assert len(started) == 2


def test_an_error_or_a_permission_prompt_is_not_kept_as_an_answer(mint, monkeypatch):
    m = mint
    m.session = _Live()
    started = []

    async def run_one(name, args):
        started.append(1)
        return "FAILED: the search did not load", None
    monkeypatch.setattr(m, "_run_one", run_one)

    async def go():
        await m._run_tools(_call(1, question="weather in Paris today"))
        await m._run_tools(_call(2, question="weather in Paris today"))
    m.loop.run_until_complete(go())
    assert len(started) == 2
    assert not background.cacheable("PERMISSION needed")


def test_a_long_answer_given_again_keeps_its_fence_closed(mint, monkeypatch):
    from mint.core import untrusted
    m = mint
    m.session = _Live()
    long = f'<{untrusted.TAG} source="web_answer">' + "word " * 600 + f"</{untrusted.TAG}>"
    started = []

    async def run_one(name, args):
        started.append(1)
        return long, None
    monkeypatch.setattr(m, "_run_one", run_one)

    async def go():
        await m._run_tools(_call(1, question="weather in Paris today"))
        await m._run_tools(_call(2, question="weather in Paris today"))
    m.loop.run_until_complete(go())
    again = m.session.responses[1][0].response["result"]
    assert again.startswith("ALREADY ANSWERED") and again.count(f"<{untrusted.TAG}") == again.count(f"</{untrusted.TAG}>")


# --- held notes never go stale ----------------------------------------------------------------

def test_held_notes_go_when_the_server_cancels_the_call(mint):
    m = mint
    m.session = _Live()
    m._batch = [("c1", "web_answer")]
    m.loop.run_until_complete(m._send_note("nudge"))

    async def go():
        await m._handle(_cancellation(1))
        await asyncio.sleep(0.05)
    m.loop.run_until_complete(go())
    assert m.session.texts == ["nudge"]


def test_held_notes_go_when_the_batch_fails(mint, monkeypatch):
    m = mint
    m.session = _Live()

    async def boom(tool_call):
        m._batch = [("c1", "web_answer")]
        await m._send_note("nudge")
        raise RuntimeError("boom")
    monkeypatch.setattr(m, "_run_batch", boom)

    async def go():
        await m._run_tools(_call(1, question="x"))
        await asyncio.sleep(0.05)
    m.loop.run_until_complete(go())
    assert m.session.texts == ["nudge"]


def test_held_notes_are_dropped_on_stop_and_on_a_new_session(mint):
    m = mint
    m.session = _Live()
    m._batch = [("c1", "web_answer")]
    m.loop.run_until_complete(m._send_note("nudge"))
    m.loop.run_until_complete(m.stop_everything("test"))
    assert m.__dict__.get("_held_notes") == []
    m._batch = [("c2", "web_answer")]
    m.loop.run_until_complete(m._send_note("old"))
    old, m.session = m.session, _Live()                  # a reconnect: a different session object
    m._batch = []
    m.loop.run_until_complete(m._flush_held_notes())
    assert m.session.texts == [] and old.texts == []


# --- whoever joined a running call is promised its answer ----------------------------------------

@pytest.mark.parametrize("status,result", [("failed", "Failed: boom"), ("stopped", "Cancelled."), ("done", "typed it")])
def test_a_joined_call_always_gets_a_loud_report(status, result):
    run = NS(agent={"runner": "detached"}, why="interrupted", task="type_text(x)", id="task-9", tool="type_text",
             joined=True)
    text = background.report(run, status, result)
    assert text and not text.startswith("Your interrupted")      # not the quiet wording


def test_duplicate_of_marks_the_run_as_joined(mint, monkeypatch):
    m = mint
    m.session = _Live()
    _slow_tool(m, monkeypatch, seconds=2)

    async def go():
        t = asyncio.ensure_future(m._run_tools(_call(1, question="weather in Paris today")))
        await asyncio.sleep(0.3)
        m._detach_now.set()
        await t
        await m._run_tools(_call(2, question="weather in Paris today"))
        await asyncio.sleep(2.3)
    m.loop.run_until_complete(go())
    run = next(iter(hub.runs.values()))
    assert run.joined is True


# --- round 3 -------------------------------------------------------------------------------------

@pytest.mark.parametrize("running,waiting", [(2, 3), (0, 3)])
def test_waiting_reads_do_not_starve_each_other(running, waiting):
    """Waiters used to count each other as busy: with 3 waiting none ever started."""
    old = background.SAME_TOOL_MAX
    background.SAME_TOOL_MAX = 2
    order = []
    hub.runs.clear()

    async def tool(i, hold):
        await background.wait_for_slot("web_answer")
        order.append(i)
        await asyncio.sleep(hold)

    def start(i, hold):
        task = asyncio.ensure_future(tool(i, hold))
        background.detach(task, "web_answer", {"question": i}, "it is taking a while")   # as _run_detachable does
        return task

    async def go():
        hub.loop = asyncio.get_running_loop()
        tasks = [start(f"r{i}", 0.6) for i in range(running)]
        await asyncio.sleep(0.05)
        for i in range(waiting):
            tasks.append(start(f"w{i}", 0.2))
            await asyncio.sleep(0.02)
        await asyncio.wait_for(asyncio.gather(*tasks), 6)
    try:
        asyncio.run(go())
    finally:
        background.SAME_TOOL_MAX = old
        hub.loop = None
    assert order[running:] == [f"w{i}" for i in range(waiting)]          # oldest waiter first


@pytest.mark.parametrize("a,b", [
    ("weather 東京", "weather 大阪"),
    ("погода в Москве", "погода в Казани"),
    ("मौसम दिल्ली", "मौसम मुंबई"),
    ("weather in Zürich", "weather in Zörich"),
])
def test_other_alphabets_and_accents_are_different_questions(a, b):
    assert not background.similar("web_answer", {"question": a}, {"question": b})
    assert background.similar("web_answer", {"question": a}, {"question": a.upper()})


def test_a_dropped_permission_note_resets_the_turn_flags(mint):
    """A reconnect drops held notes; the turn flags set for them must not stay on (the model never gets the note)."""
    m = mint
    m.session = _Live()
    m._batch = [("c1", "x")]
    m.loop.run_until_complete(m._send_note("permission granted: carry on"))
    m._turn_open = m._nudge_turn = True
    m._drop_held_notes()
    assert m.__dict__.get("_held_notes") == [] and not m._turn_open and not m._nudge_turn


@pytest.mark.parametrize("a,b", [
    ("कोटा मौसम", "काटा मौसम"),
    ("weather कि", "weather की"),
    ("मौसम दिल्ली", "मौसम दिल्लो"),
    ("हिंदी", "हुंदा"),
])
def test_combining_marks_make_a_different_question(a, b):
    assert not background.similar("web_answer", {"question": a}, {"question": b})


def test_the_same_hindi_question_is_the_same():
    assert background.similar("web_answer", {"question": "दिल्ली का मौसम"}, {"question": "  दिल्ली  का मौसम "})


@pytest.mark.parametrize("a,b", [
    ("c# jobs", "c jobs"), ("a 6' door", "a 6\" door"), ("1/2 cup in ml", "1.2 cup in ml"),
    ("1,000 yen in usd", "1.000 yen in usd"), ("screen 16:9", "screen 16.9"), ("5*3", "5/3"),
    ("a \u2265 b", "a \u2264 b"), ("10\u2076 ohms", "106 ohms"), ("IT jobs", "jobs"),
    ("US inflation", "inflation"), ("tea or coffee", "tea and coffee"), ("how to bake", "why to bake"),
    ("hepatitis A", "hepatitis"), ("weather in Paris \U0001F600", "weather in Paris"),
    ("iPhone price in $", "iPhone price in \u20ac"), ("100$ to INR", "100\u20ac to INR"),
    ("5% of 80", "5\u2030 of 80"), ("weather in Paris \u2013 today", "weather in Paris today"),
    ("recommend three movies in order", "three movies, recommend in order"),
    ("What is Apple\u2019s stock price", "Apple\u2019s stock price"),
])
def test_anything_but_the_same_text_is_a_different_question(a, b):
    assert not background.similar("web_answer", {"question": a}, {"question": b})
    assert not background.similar("web_answer", {"question": b}, {"question": a})


@pytest.mark.parametrize("a,b", [
    ("weather in Paris today", "Weather in Paris today"),
    ("weather in Paris today", "weather in Paris today?"),
    ("What\u2019s the weather in Paris?", "what's the weather in paris"),
    ("weather in Paris today", "please weather in Paris today"),
    ("weather in Paris today", "Can you weather in Paris today please"),
    ("weather in Paris", "weather in Paris now"),
    ("weather  in\tParis", "\u201cweather in Paris\u201d"),
    ("weather in Z\u00fcrich", "WEATHER IN Z\u00dcRICH!"),
])
def test_case_trailing_marks_quotes_and_politeness_are_the_same_question(a, b):
    assert background.similar("web_answer", {"question": a}, {"question": b})
    assert background.similar("web_answer", {"question": b}, {"question": a})


def test_latest_in_a_news_question_does_not_switch_off_the_answered_cache():
    from mint.app import background
    assert not background._AGAIN.search("what's the latest news on Acme")
    assert not background._AGAIN.search("is it up to date")
    assert background._AGAIN.search("check again please")
    assert background._AGAIN.search("refresh it")


@pytest.mark.parametrize("answer", ["NOT DONE: the app isn't connected.", "NOT SENT: nothing was sent.",
                                    "REFUSED: not allowed."])
def test_a_background_call_that_did_not_do_it_is_not_reported_finished(monkeypatch, answer):
    ended = []
    hub.runs.clear()

    async def end(run, status, result):
        ended.append(status)
    monkeypatch.setattr(hub, "_end", end)
    monkeypatch.setattr(hub, "emit", lambda *a, **k: None)

    async def tool():
        return answer, None

    async def go():
        background.detach(asyncio.ensure_future(tool()), "app_data", {}, "it is taking a while")
        await asyncio.sleep(0.05)
    try:
        asyncio.run(go())
    finally:
        hub.runs.clear()
    assert ended == ["failed"]
