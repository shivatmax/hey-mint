# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Several requests, long ones, and ones handed to the background: the screen operator's line of requests, changes to a
running one, answers that reach the right one, a background job using the operator, one actor on the screen at a time,
and nothing called done that isn't. No test moves the pointer, presses a key or calls a model."""
import asyncio
import threading
import time

import pytest

from mint.agents import providers, runtime
from mint.app import background, control, job_store, pending_work, session, tasks
from mint.screen import operator as op
from mint.tools import fastinput

from test_parallel import _attach, _told, hub, run  # noqa: F401  (the hub fixture and its helpers)
from test_screen_operator import FakeBrain, _shot


def _wait(ready, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if ready():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def desk(monkeypatch):
    """The real line of requests and loop, with a fake screen, hands and one scripted brain per request."""
    class Desk:
        scripts: dict = {}
        brains: dict = {}
        acted: list = []
        told: list = []
    d = Desk()
    d.scripts, d.brains, d.acted, d.told = {}, {}, [], []

    def brain(goal):
        first = goal.split("\n")[0]
        b = FakeBrain(d.scripts.get(first, []))
        b.goal, b.lines = goal, []
        b.record = b.lines.append
        d.brains[first] = b
        return b
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    monkeypatch.setattr(op, "capture", lambda *a, **k: _shot(
        elements=[(1, "button", "Delete", (10, 10), {}), (2, "button", "OK", (20, 20), {})]))
    monkeypatch.setattr(op, "read_elements", lambda shot, **k: None)
    monkeypatch.setattr(op, "act", lambda a, shot: d.acted.append(a) or f"did {a['action']}")
    monkeypatch.setattr(op, "SETTLE", 0)
    monkeypatch.setattr(op, "CALM_GAP", 0)
    monkeypatch.setattr(op, "_brains", lambda: [])
    monkeypatch.setattr(op, "_brain", brain)
    monkeypatch.setattr(op, "_first_target", lambda goal="": None)
    monkeypatch.setattr(op, "_escape_stops", lambda *a: None)
    monkeypatch.setattr(op, "_write_report", lambda r: None)
    monkeypatch.setattr(op, "_remember_run", lambda r: None)
    monkeypatch.setattr(op, "_follow", lambda *a: None)
    monkeypatch.setattr(op, "_cue", lambda s: None)
    monkeypatch.setattr(op, "_trace", lambda *a: None)
    from mint.tools import work
    monkeypatch.setattr(work, "_notify_mint", d.told.append)
    monkeypatch.setattr(op, "_run", None)
    for state in (op._paused, op._parked, op._parked_before, op._queue, op._tried):
        state.clear()
    control.resume()
    yield d
    op.stop()
    _wait(lambda: op._run is None or op._run.state != "running")
    for state in (op._paused, op._parked, op._parked_before, op._queue):
        state.clear()




def _hold(desk, goal, gate, after=None):
    """`goal`'s brain waits at its first look until `gate` is set."""
    desk.scripts[goal] = list(after or [{"action": "done", "answer": f"{goal}: ok"}])
    real = op._brain

    def brain(g):
        b = real(g)
        if g.split("\n")[0] == goal:
            decide = b.decide

            def waits(shot, note):
                gate.wait(5)
                return decide(shot, note)
            b.decide = waits
        return b
    op._brain = brain                       # (monkeypatched already: put back at the end of the test)


# --- the line ---------------------------------------------------------------------------------------------------

def test_requests_run_one_after_another_and_each_is_reported(desk):
    gate = threading.Event()
    _hold(desk, "open the report", gate)
    desk.scripts["rename the folder"] = [{"action": "done", "answer": "Renamed."}] * 2   # (asked once: is it?)
    desk.scripts["add a reminder"] = [{"action": "fail", "reason": "no such list"}]
    assert op.start("open the report").startswith("STARTED, not finished")
    assert "in line (1 ahead" in op.start("rename the folder")
    assert "in line (2 ahead" in op.start("add a reminder")
    assert op.snapshot()["waiting"] == 2 and "rename the folder" in op.status()
    gate.set()
    assert _wait(lambda: len(desk.told) == 3)
    assert "FINISHED" in desk.told[0] and "open the report" in desk.told[0] and "Next in line" in desk.told[0]
    assert "Renamed." in desk.told[1]
    assert "FAILED" in desk.told[2] and "no such list" in desk.told[2]      # one failing doesn't end the others
    assert not op.busy()


def test_the_same_request_twice_is_one(desk):
    gate = threading.Event()
    _hold(desk, "open the report", gate)
    op.start("open the report")
    assert op.start("Open  the report").startswith("ALREADY WORKING ON IT")
    op.start("rename the folder")
    assert "waiting its turn" in op.start("rename the folder") and len(op._queue) == 1
    gate.set()


def test_the_line_has_a_limit(desk):
    gate = threading.Event()
    _hold(desk, "open the report", gate)
    op.start("open the report")
    for n in range(op.QUEUE_MAX):
        op.start(f"request number {n}")
    assert op.start("one too many").startswith("NOT STARTED")
    gate.set()


@pytest.mark.parametrize("how", ["operate stop", "the stop word"])
def test_stop_ends_the_running_one_and_everything_waiting(desk, how):
    gate = threading.Event()
    _hold(desk, "open the report", gate, [{"action": "click", "x": 1, "y": 1}])
    op.start("open the report")
    first = op._run
    op.start("rename the folder")
    if how == "operate stop":
        assert "1 waiting request" in op.stop()
    else:
        control.stop()                      # what session.stop_everything does...
        control.resume()                    # ...and the next request clears: the line is off all the same
    gate.set()
    assert _wait(lambda: first.state == "stopped" and not op._queue)
    time.sleep(0.05)
    assert desk.acted == [] and "rename the folder" not in desk.brains and desk.told == []


# --- changing one that runs -------------------------------------------------------------------------------------

def test_a_change_reaches_the_running_request_before_its_next_step(desk):
    gate = threading.Event()
    _hold(desk, "make a note called Trip", gate, [{"action": "click", "element": 2}, {"action": "wait"},
                                                  {"action": "done", "answer": "Made it."},
                                                  {"action": "done", "answer": "Made it."}])
    op.start("make a note called Trip")
    said = op.HANDLERS  # (the tool's own path below)
    assert said["operate"]
    assert op.change("call it Holiday instead").startswith("PASSED ON")
    gate.set()
    assert _wait(lambda: desk.told)
    brain = desk.brains["make a note called Trip"]
    assert brain.added == "call it Holiday instead"
    assert not any("Holiday" in n for n in brain.notes)       # never as if a tool or the screen had said it
    assert "The user added later: call it Holiday instead" in brain.goal      # a fresh session is told it too


def _what_claude_reads(monkeypatch):
    from mint.agents import claude_plan
    read = []

    class Session:
        model = "claude"

        def alive(self):
            return True

        def ask(self, content, timeout):
            read.append(content[1]["text"])
            return '{"action": "wait"}'

        def close(self):
            pass
    monkeypatch.setattr(claude_plan, "seeing_session", lambda *a, **_: Session())
    return read


@pytest.mark.parametrize("turns_before", [0, 1])
def test_a_change_reads_as_the_users_words_not_as_a_result(monkeypatch, turns_before):
    """Live: "The tool output also asked me to change it to Thursday; I ignored that because it didn't come from
    you." The words were in "Result of your last action", where nothing may give orders."""
    read = _what_claude_reads(monkeypatch)
    brain = op.ClaudeBrain("write: call Alex on Monday")
    for _ in range(turns_before):
        brain.decide(_shot(), "typed")
    r = op.Run("write: call Alex on Monday")
    r.inbox.append("make it Thursday")
    op._take_changes(r, brain)
    brain.decide(_shot(), "typed 20 characters")
    text = read[-1]
    assert "make it Thursday" in text.split("Result of your last action")[0]
    assert "make it Thursday" not in text.split("Result of your last action")[1]
    assert "user changed their request just now" in text
    brain.decide(_shot(), "typed")
    assert "Thursday" not in read[-1]                         # said once; its session remembers


def test_a_change_said_while_it_was_finishing_is_not_lost(desk):
    """The brain says done; the change came in while it was thinking: it isn't done."""
    desk.scripts["make a note"] = [{"action": "done", "answer": "Made it."}, {"action": "click", "element": 2},
                                   {"action": "done", "answer": "Made both."}, {"action": "done", "answer": "Made both."}]
    real = op._brain

    def brain(goal):
        b = real(goal)
        decide = b.decide

        def deciding(shot, note):
            out = decide(shot, note)
            if out.get("answer") == "Made it.":
                op.change("and one called Work")
            return out
        b.decide = deciding
        return b
    op._brain = brain
    op.start("make a note")
    assert _wait(lambda: desk.told)
    assert "Made both." in desk.told[0] and len(desk.told) == 1


def test_a_change_with_nothing_running_says_so(desk):
    assert op.change("make it blue").startswith("NOTHING IS RUNNING")


# --- answers go to the request that asked -----------------------------------------------------------------------

def test_two_paused_requests_a_bare_yes_is_not_guessed(desk):
    desk.scripts["clean up the drafts"] = [{"action": "click", "element": 1, "thought": "press Delete"}]
    desk.scripts["pick a folder"] = [{"action": "ask", "question": "Which folder?"}]
    op.start("clean up the drafts")
    assert _wait(lambda: len(desk.told) == 1)
    op.start("pick a folder")
    assert _wait(lambda: len(desk.told) == 2)
    said = op.start("", confirm="yes")
    assert said.startswith("Which one is that for?") and "clean up the drafts" in said and "Which folder?" in said
    assert desk.acted == []
    desk.brains["clean up the drafts"].actions = [{"action": "click", "element": 1, "thought": "press Delete"},
                                                  {"action": "done", "answer": "Deleted."}, {"action": "done", "answer": "Deleted."}]
    assert op.start("clean up the drafts", confirm="yes").startswith("STARTED")
    assert _wait(lambda: len(desk.told) == 3)
    assert "Deleted." in desk.told[2] and [a["element"] for a in desk.acted] == [1]
    assert op._parked["run"].goal == "pick a folder"            # still waiting for its own answer


def test_an_answer_while_another_runs_goes_next_in_line(desk):
    desk.scripts["pick a folder"] = [{"action": "ask", "question": "Which folder?"}]
    op.start("pick a folder")
    assert _wait(lambda: desk.told)
    gate = threading.Event()
    _hold(desk, "open the report", gate)
    op.start("open the report")
    desk.brains["pick a folder"].actions = [{"action": "done", "answer": "Saved in Work."}]
    assert "in line" in op.start("pick a folder", confirm="the Work folder")
    gate.set()
    assert _wait(lambda: len(desk.told) == 3)
    assert "Saved in Work." in desk.told[2]
    assert any("the Work folder" in line for line in desk.brains["pick a folder"].lines)


def test_the_question_names_the_real_button_not_the_models_words(desk):
    desk.scripts["tidy the inbox"] = [{"action": "click", "element": 1, "thought": "open the preview"}]
    op.start("tidy the inbox")
    assert _wait(lambda: desk.told)
    assert "click “Delete” in Finder" in desk.told[0]
    batch = {"action": "steps", "steps": [{"action": "type", "text": "See you at 5", "enter": True},
                                          {"action": "key", "keys": "cmd+return"}]}
    assert op._ask_words(batch, _shot()) == "type “See you at 5” and press Return, then press cmd+return in Finder"


# --- judging whether a step did something -------------------------------------------------------------------------

def test_a_blinking_cursor_is_not_a_change():
    from PIL import Image, ImageDraw
    before = Image.new("RGB", (400, 300), "white")
    caret, box = before.copy(), before.copy()
    ImageDraw.Draw(caret).line((50, 50, 50, 66), fill="black", width=2)
    ImageDraw.Draw(box).rectangle((50, 50, 60, 60), fill="black")
    assert not op._changed(before, caret) and op._changed(before, box) and not op._changed(before, before)


def test_the_same_step_over_and_over_is_pointed_out_even_if_the_picture_moves(desk, monkeypatch):
    shade = iter(range(10_000))
    monkeypatch.setattr(op, "capture", lambda *a, **k: _with_shade(next(shade) % 200))
    monkeypatch.setattr(op, "act", lambda a, shot: "clicked")
    desk.scripts["press play"] = [{"action": "click", "x": 5, "y": 5}] * 4 + [{"action": "done", "answer": "x"}] * 2
    op.start("press play")
    assert _wait(lambda: desk.told)
    assert any("4 times in a row" in n for n in desk.brains["press play"].notes)


def test_a_window_still_drawing_is_waited_for(desk, monkeypatch):
    from PIL import Image
    shades = iter([10, 20, 30, 30, 30, 30, 30, 30])

    def capture(*a, **k):
        s = _shot()
        s.image = Image.new("RGB", (100, 100), (next(shades, 30),) * 3)
        return s
    monkeypatch.setattr(op, "capture", capture)
    r = op.Run("x")
    assert op._calm(capture(), r).image.getpixel((0, 0)) == (30, 30, 30) and r.restless == 0
    monkeypatch.setattr(op, "capture", lambda *a, c=iter(range(1000)), **k: _with_shade(next(c) % 200))
    op._calm(_with_shade(250), r)
    op._calm(_with_shade(250), r)
    assert r.restless == 2
    taken = _with_shade(1)
    assert op._calm(taken, r) is taken                      # a video: not waited for any more


def _with_shade(v):
    from PIL import Image
    s = _shot()
    s.image = Image.new("RGB", (100, 100), (v, v, v))
    return s


# --- one actor on the screen at a time ----------------------------------------------------------------------------

def test_the_operators_step_and_a_jobs_step_never_overlap():
    async def go():
        s = background.Screen()
        s.idle_seconds = lambda: 99.0
        assert await s.operator_begin(1)
        job = asyncio.create_task(s.acquire("task-1"))
        await asyncio.sleep(0.2)
        assert not job.done()
        s.operator_end()
        await asyncio.wait_for(job, 2)
        assert not await s.operator_begin(0.2)            # the job's step is on
        s.release("task-1")
        assert await s.operator_begin(0.2)                # between a job's steps the operator may go...
        s.operator_end()
        assert await asyncio.wait_for(s.acquire("task-1"), 1) == ""     # ...and the job still holds its turn
        s.release("task-1")
    run(go())


def test_the_operators_clicks_are_not_taken_for_the_users():
    s = background.Screen()
    now = {"t": 100.0, "input": 100.0}
    s.clock = lambda: now["t"]
    s.idle_seconds = lambda: now["t"] - now["input"]
    s.operator_steps = 1
    now["t"] = 100.2
    s.operator_end()
    assert not s._user_since(50.0)
    now["input"] = now["t"] = 103.0
    assert s._user_since(50.0)


def test_the_operator_waits_on_its_thread_and_lets_go(hub, monkeypatch):  # noqa: F811
    async def go():
        _attach(hub)
        await background.screen.acquire("task-1")
        order = []

        def step():
            with background.operator_turn():
                order.append("operator")
        thread = threading.Thread(target=step)
        thread.start()
        await asyncio.sleep(0.3)
        assert order == []
        background.screen.release("task-1")
        await asyncio.to_thread(thread.join, 3)
        assert order == ["operator"]
        await asyncio.sleep(0.05)
        assert background.screen.operator_steps == 0
    run(go())


# --- a background job on the screen -------------------------------------------------------------------------------

def _job(monkeypatch, replies):
    """The worker's model, scripted; what it was sent is kept."""
    seen, left = [], list(replies)

    def chat(agent, system, messages, schema, effort=None):
        seen.append([dict(m) for m in messages])
        out = left.pop(0) if left else "Finished."
        calls = [] if isinstance(out, str) else [{"id": f"c{len(seen)}-{i}", "name": n, "args": a}
                                                  for i, (n, a) in enumerate(out)]
        return {"text": out if isinstance(out, str) else "", "tool_calls": calls, "provider": "gemini", "model": "fake"}
    monkeypatch.setattr(providers, "chat", chat)
    monkeypatch.setattr(background, "system", lambda r: "sys")
    monkeypatch.setattr(background, "first_message", lambda r: r.task)
    monkeypatch.setattr(background, "schemas", lambda: [{"name": n, "description": "", "parameters": {
        "type": "object", "properties": {}}} for n in ("operate", "web_search")])

    async def ok(*a, **k):
        return ""
    from mint.core import guard
    from mint.tools import registry
    monkeypatch.setattr(guard, "check", ok)

    async def dispatch(name, args):
        return f"{name} ok", None
    monkeypatch.setattr(registry, "dispatch", dispatch)
    return seen


async def _ended(h, seconds=10.0):
    end = time.monotonic() + seconds
    while any(r.active for r in h.runs.values()) and time.monotonic() < end:
        await asyncio.sleep(0.05)


def test_a_job_gets_the_operators_real_outcome(hub, desk, monkeypatch):  # noqa: F811
    desk.scripts["read the number in Calculator"] = [{"action": "done", "answer": "It shows 144."}]
    seen = _job(monkeypatch, [[("operate", {"goal": "read the number in Calculator"})], "It is 144."])

    async def go():
        mint = _attach(hub)
        await asyncio.to_thread(background.start, "read the Calculator display", "", "calc")
        await _ended(hub)
        assert seen[1][-1]["content"] == "DONE on the screen: It shows 144."
        assert desk.told == []                              # told through the job, not twice
        assert "It is 144." in await _told(mint, "It is 144.")
    run(go())


def test_a_jobs_risky_step_is_approved_only_by_the_user(hub, desk, monkeypatch):  # noqa: F811
    desk.scripts["empty the drafts"] = [{"action": "click", "element": 1}, {"action": "click", "element": 1},
                                        {"action": "done", "answer": "Emptied."}, {"action": "done", "answer": "Emptied."}]
    seen = _job(monkeypatch, [[("operate", {"goal": "empty the drafts", "confirm": "yes"})], "Emptied the drafts."])

    async def go():
        mint = _attach(hub)
        said = await asyncio.to_thread(background.start, "empty the drafts folder", "", "drafts")
        job = hub.runs[said.split()[1]]
        for _ in range(100):
            if job.status == "asking":
                break
            await asyncio.sleep(0.05)
        assert job.status == "asking" and "Delete" in job.question and desk.acted == []
        assert op._resumable("", "yes") is None              # a "yes" to the voice about something else never reaches it
        assert op.start("", confirm="yes") == "What should I do on the screen?" and desk.acted == []
        assert "asks:" in await _told(mint, "asks:")
        hub.reply(job.id, "yes")
        await _ended(hub)
        assert [a["element"] for a in desk.acted] == [1] and job.status == "done"
        assert "DONE on the screen: Emptied." in seen[1][-1]["content"]
    run(go())


def test_a_no_to_a_jobs_risky_step_does_nothing(hub, desk, monkeypatch):  # noqa: F811
    desk.scripts["empty the drafts"] = [{"action": "click", "element": 1}, {"action": "fail", "reason": "You said no."}]
    seen = _job(monkeypatch, [[("operate", {"goal": "empty the drafts"})], "Left them."])

    async def go():
        _attach(hub)
        said = await asyncio.to_thread(background.start, "empty the drafts folder", "", "drafts")
        job = hub.runs[said.split()[1]]
        for _ in range(100):
            if job.status == "asking":
                break
            await asyncio.sleep(0.05)
        hub.reply(job.id, "no, leave them")
        await _ended(hub)
        assert desk.acted == [] and seen[1][-1]["content"].startswith("FAILED on the screen: You said no.")
    run(go())


def test_stopping_a_job_stops_its_screen_work(hub, desk, monkeypatch):  # noqa: F811
    gate = threading.Event()
    _hold(desk, "fill in the form", gate, [{"action": "click", "element": 2}] * 5)
    _job(monkeypatch, [[("operate", {"goal": "fill in the form"})]])

    async def go():
        _attach(hub)
        said = await asyncio.to_thread(background.start, "fill in the form for Acme", "", "form")
        for _ in range(100):
            if op._run is not None and op._run.state == "running":
                break
            await asyncio.sleep(0.02)
        await asyncio.to_thread(hub.cancel, said.split()[1])
        await _ended(hub)
        await asyncio.to_thread(_wait, op._run.stop_flag.is_set)     # (its own thread may still be starting it)
        assert op._run.stop_flag.is_set()
        gate.set()
        await asyncio.to_thread(_wait, lambda: op._run.state == "stopped")
        assert op._run.state == "stopped" and desk.acted == []
    run(go())


def test_a_job_stopped_while_its_screen_work_starts_leaves_nothing_running(monkeypatch):
    """The stop came before the operator had said which run it was: that run went on by itself."""
    import types
    started, go_on, stopped = threading.Event(), threading.Event(), []
    screen_run = types.SimpleNamespace(state="running", answer="", steps=[])

    def slow_start(goal, on_end):
        started.set()
        go_on.wait(5)
        return screen_run, ""
    monkeypatch.setattr(op, "start_for", slow_start)
    monkeypatch.setattr(op, "stop_run", stopped.append)

    async def go():
        work = asyncio.ensure_future(background._operate(types.SimpleNamespace(stop=False), {"goal": "fill it in"}))
        await asyncio.to_thread(started.wait, 5)
        work.cancel()
        with pytest.raises(asyncio.CancelledError):
            await work
        go_on.set()
        for _ in range(100):
            if stopped:
                break
            await asyncio.sleep(0.02)
        assert stopped == [screen_run]
    run(go())


@pytest.fixture
def aim(monkeypatch):
    """act() with a pretend hand and a pretend second look."""
    import types

    import PIL.Image

    from mint.screen import hands, stale
    clicks, looks = [], []

    def click(x, y, **k):
        clicks.append((x, y))
        return hands.Result("press", "confirmed", "")
    monkeypatch.setattr(hands, "click", click)
    monkeypatch.setattr(stale, "check", lambda shot, target, point=None: looks.pop(0))
    monkeypatch.setattr(control, "stopped", lambda: False)
    monkeypatch.setattr(op, "_own_pids", lambda: set())
    monkeypatch.setattr(op, "_run", op.Run(goal="x"))
    shot = op.Shot(1, PIL.Image.new("RGB", (400, 300)), (0, 0), 1.0, (400, 300))
    shot.pid = 200
    return types.SimpleNamespace(clicks=clicks, looks=looks, shot=shot, stale=stale)


def test_a_click_goes_where_the_button_is_now(aim):
    aim.looks.append(aim.stale.Check(aim.stale.MOVED, (90.0, 40.0)))
    op.act({"action": "click", "x": 50, "y": 40}, aim.shot)
    assert aim.clicks == [(90.0, 40.0)]


def test_a_click_on_something_that_changed_is_looked_at_again_once(aim):
    """A dialog that opened while the model thought got the click meant for what was under it."""
    changed = aim.stale.Check(aim.stale.CHANGED, None, "something else is there - look again")
    aim.looks += [changed, changed, changed]
    with pytest.raises(ValueError, match="look again"):
        op.act({"action": "click", "x": 50, "y": 40}, aim.shot)
    with pytest.raises(ValueError):                                     # another target: its own first look
        op.act({"action": "type", "text": "hi", "click_x": 200, "click_y": 200}, aim.shot)
    assert aim.clicks == []
    aim.looks[:] = [changed, changed]
    with pytest.raises(ValueError):
        op.act({"action": "click", "x": 50, "y": 40}, aim.shot)
    op.act({"action": "click", "x": 50, "y": 40}, aim.shot)              # a video under it: not refused for ever
    assert aim.clicks == [(50.0, 40.0)]


@pytest.mark.parametrize("error, says", [
    (RuntimeError("Gemini Live didn't answer (1008 None. API key not valid. Please pass a valid API key.)"), "key was"),
    (RuntimeError("429 RESOURCE_EXHAUSTED. {'error': ...}"), "used up"),
    (RuntimeError("Gemini Live didn't answer (1011 internal)"), "didn't answer"),
])
def test_a_model_that_cannot_be_reached_is_said_in_plain_words(error, says):
    said = op._plain_error(error)
    assert says in said and not any(ch.isdigit() for ch in said) and "None" not in said


def test_waiting_for_the_user_is_not_the_jobs_time(hub, desk, monkeypatch):  # noqa: F811
    """A question inside a tool call: the deadline was fixed when the call began, so an answer after it came too late."""
    monkeypatch.setattr(background, "JOB_DEADLINE", 0.8)
    desk.scripts["pick a folder"] = [{"action": "ask", "question": "Which folder?"},
                                     {"action": "done", "answer": "Saved in Work."}]
    _job(monkeypatch, [[("operate", {"goal": "pick a folder"})], "Saved in Work."])

    async def go():
        _attach(hub)
        said = await asyncio.to_thread(background.start, "save it in a folder", "", "save")
        job = hub.runs[said.split()[1]]
        await asyncio.sleep(1.6)
        assert job.status == "asking"
        hub.reply(job.id, "Work")
        await _ended(hub)
        assert job.status == "done", job.result
    run(go())


# --- done means done ------------------------------------------------------------------------------------------------

def test_a_job_whose_last_step_failed_is_sent_back_once(hub, desk, monkeypatch):  # noqa: F811
    desk.scripts["open the report"] = [{"action": "fail", "reason": "not found"}]
    seen = _job(monkeypatch, [[("operate", {"goal": "open the report"})], "All done!", "I couldn't open the report."])

    async def go():
        _attach(hub)
        said = await asyncio.to_thread(background.start, "open the report", "", "report")
        await _ended(hub)
        assert hub.runs[said.split()[1]].result == "I couldn't open the report."
        assert "last step didn't work" in seen[2][-1]["content"]
    run(go())


@pytest.mark.parametrize("task,parts", [
    ("Research the best laptops and put them in a note", 2),
    ("Find three flats in Goa, make a spreadsheet of them, then email it to Alex", 3),
    ("Tell me about salt and pepper", 1), ("Read the Calculator display", 1),
    ("1. rename the folder 2. add a reminder for Friday 3. open the report", 3)])
def test_how_many_things_a_job_asks_for(task, parts):
    assert background.job_parts(task) == parts


class _Fake:
    loop = None

    def __init__(self):
        self.task, _ = tasks.start("write it up", ["open Notes", "type it"])

        class UI:
            def __getattr__(self, name):
                return lambda *a, **k: None
        self.ui = UI()
    _print = staticmethod(lambda *a: None)
    _step_doubt, _step_done = session.Mint._step_doubt, session.Mint._step_done
    _show_progress = session.Mint._show_progress


@pytest.fixture
def plan(monkeypatch, tmp_path):
    monkeypatch.setattr(tasks, "STORE", tmp_path / "tasks.json")
    return _Fake()


def test_a_step_is_not_done_right_after_its_call_failed(plan):
    plan._last_work = ("click_text", "FAILED: no 'New Note' on screen")
    said = plan._step_done("1", "opened Notes", False)
    assert said.startswith("NOT MARKED") and "New Note" in said and tasks.progress(plan.task)[0] == 0
    assert plan._step_done("1", "it was open already", False).startswith("Recorded")      # looked again, says so
    plan._last_work = ("click_text", "FAILED: no")
    assert plan._step_done("2", "gave up", True).startswith("All steps finished")        # failed=true: always taken


def test_a_step_is_not_done_while_its_work_still_runs(plan, monkeypatch):
    plan._last_work = ("operate", pending_work.started("the operator is on it"))
    monkeypatch.setattr(pending_work, "running", lambda jobs=True: ["the screen operator"])
    for _ in range(2):
        assert "still being done" in plan._step_done("1", "done", False)
    monkeypatch.setattr(pending_work, "running", lambda jobs=True: [])
    assert plan._step_done("1", "it says it made the note", False).startswith("Recorded")


def test_a_page_that_says_failed_is_not_a_failed_step(plan):
    plan._last_work = ("read_window", "Build #12: failed to compile. Cannot find module")
    assert plan._step_done("1", "read it", False).startswith("Recorded")


# --- where a request goes ---------------------------------------------------------------------------------------------

@pytest.fixture
def operator_on(monkeypatch):
    monkeypatch.setattr(op, "enabled", lambda: True)


@pytest.mark.parametrize("task", [
    "Search GitHub for voice assistants and open the best ones to compare",
    "Go to the web and search for reviews of the X200",
    "Open Telegram, find the Acme group, then copy the last invoice number, and put it in a reminder"])
def test_lookups_and_long_jobs_may_go_to_the_background(operator_on, task):
    assert background.keep_in_front(task, task) == ""


def test_a_quick_thing_on_screen_stays_in_front(operator_on):
    said = background.keep_in_front("Open Telegram and search BotFather", "open Telegram and search BotFather")
    assert said.startswith("NOT STARTED in the background") and "operate" in said


# --- Mint stays loaded, and remembers what a restart cut off ----------------------------------------------------------

def test_mint_stays_loaded_while_the_operator_works_or_waits(desk):
    from mint.app import updater
    assert not op.busy()
    gate = threading.Event()
    _hold(desk, "open the report", gate, [{"action": "ask", "question": "Which one?"}])
    op.start("open the report")
    assert op.busy() and updater._others_busy() == "doing something on the screen"
    gate.set()
    assert _wait(lambda: desk.told)
    assert op.busy()                                        # it asked: the answer still has something to go to
    op.stop()
    assert not op.busy()


def test_a_job_cut_off_by_a_restart_is_offered_again_with_what_it_had_done(monkeypatch):
    job_store.begin("job", "task-1", "Compare three laptops and put them in a note", "for Alex")
    job_store.step("task-1", "web search")
    job_store.step("task-1", "notes")
    assert job_store.prompt_text() == "" and job_store.earlier("Compare three laptops and put them in a note") == ""
    monkeypatch.setattr(job_store, "_mine", "another run of Mint")          # Mint started again
    said = job_store.prompt_text()
    assert "Compare three laptops" in said and "Say so once" in said
    note = job_store.earlier("compare three laptops and put them in a note")
    assert "web search; notes" in note and "for Alex" in note and "never send" in note
    job_store.begin("job", "task-1", "Compare three laptops and put them in a note")     # started again
    assert job_store.prompt_text() == ""
    job_store.end("task-1")
    assert not job_store.STORE.exists()


def test_cut_off_jobs_are_brought_up_once_then_only_when_asked_and_expire(monkeypatch):
    job_store.begin("screen", "screen-1", "fill in the Acme form")
    monkeypatch.setattr(job_store, "_mine", "another run of Mint")
    now = time.time()
    assert "Say so once" in job_store.prompt_text()
    monkeypatch.setattr(job_store.time, "time", lambda: now + job_store.TELL_FOR + 60)
    assert "only if the user asks" in job_store.prompt_text()
    monkeypatch.setattr(job_store.time, "time", lambda: now + job_store.KEEP + 60)
    assert job_store.prompt_text() == ""


def test_the_store_is_private_and_forgets_what_is_dropped(monkeypatch):
    job_store.begin("screen", "screen-1", "fill in the Acme form")
    assert job_store.STORE.stat().st_mode & 0o777 == 0o600
    monkeypatch.setattr(job_store, "_mine", "another run of Mint")
    assert job_store.forget("acme form") == 1 and job_store.prompt_text() == ""


def test_a_request_is_noted_until_it_ends(desk):
    gate = threading.Event()
    _hold(desk, "open the report", gate)
    op.start("open the report")
    op.start("rename the folder")
    assert [r["task"] for r in job_store._load()] == ["open the report", "rename the folder"]
    gate.set()
    assert _wait(lambda: len(desk.told) == 2)
    assert job_store._load() == []


# --- Escape -------------------------------------------------------------------------------------------------------------

def test_escape_twice_stops_from_any_app_but_mints_own_do_not(monkeypatch):
    from mint.screen import hands
    stops = []
    monkeypatch.setattr(op, "stop", lambda: stops.append(1))
    monkeypatch.setattr(hands, "front_pid", lambda: 7)              # the user is in another app
    r = op.Run("x")
    r.target_pid = 42
    monkeypatch.setattr(op, "_run", r)
    monkeypatch.setattr(op, "_escape_at", [-1e9])
    monkeypatch.setattr(op, "_own_escape_at", [-1e9])

    class Escape:
        keyCode = staticmethod(lambda: 53)
    op._on_key(Escape)
    assert stops == []
    op._on_key(Escape)
    assert stops == [1]
    op._own_escape_at[0] = time.monotonic()                        # Mint closes a menu with it
    monkeypatch.setattr(hands, "front_pid", lambda: 42)
    op._on_key(Escape)
    op._on_key(Escape)
    assert stops == [1]
