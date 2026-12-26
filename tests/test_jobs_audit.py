# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What two audits of the request line and the background jobs found: a stop that a question survived, a yes that
reached another request's step, work told as new after a restart, and a "no" taken for a "stop"."""
import asyncio
import threading
import time
import types

import pytest

from mint.app import background, control, job_store
from mint.screen import hands, stale
from mint.screen import operator as op

from test_complex_jobs import _ended, _hold, _job, _wait, desk  # noqa: F401
from test_parallel import _attach, hub, run  # noqa: F401
from test_screen_operator import _shot


def _restart(monkeypatch, name="the next run of Mint"):
    monkeypatch.setattr(job_store, "_mine", name)


# --- stop --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("step", [{"action": "click", "element": 1}, {"action": "ask", "question": "Which one?"}])
def test_a_question_that_comes_after_stop_is_not_asked(desk, step):  # noqa: F811
    gate = threading.Event()
    _hold(desk, "tidy the drafts", gate, [step])
    op.start("tidy the drafts")
    r = op._run
    assert _wait(lambda: r.doing == "thinking")
    control.stop()                                     # said while the model was thinking
    gate.set()
    assert _wait(lambda: r.state != "running")
    time.sleep(0.05)
    assert r.state == "stopped" and not op._parked and op.asking() == [] and desk.told == []


def test_a_spoken_stop_ends_what_waits_for_an_answer_too(desk):  # noqa: F811
    from mint.app.session import Mint
    desk.scripts["tidy the drafts"] = [{"action": "click", "element": 1}]
    op.start("tidy the drafts")
    assert _wait(lambda: op.asking())
    asked = op._parked["run"]
    op._space_ok[0] = time.monotonic()
    Mint._stop_screen_work(types.SimpleNamespace())
    assert _wait(lambda: not op.asking())
    assert asked.state == "stopped" and op._space_ok[0] < 0 and job_store._load() == []


def test_stop_lets_go_of_the_model_of_an_answered_request_in_line(desk):  # noqa: F811
    desk.scripts["tidy the drafts"] = [{"action": "click", "element": 1}]
    op.start("tidy the drafts")
    assert _wait(lambda: op.asking())
    closed = []
    desk.brains["tidy the drafts"].close = lambda: closed.append(1)
    gate = threading.Event()
    _hold(desk, "open the report", gate)
    op.start("open the report")
    assert "in line" in op.start("tidy the drafts", confirm="yes")
    op.stop()
    gate.set()
    assert closed


# --- a yes is for the request that asked -------------------------------------------------------------------------

def test_a_yes_to_one_request_never_approves_anothers_step(desk):  # noqa: F811
    desk.scripts["tidy the drafts"] = [{"action": "click", "element": 1}]
    desk.scripts["fill the form"] = [{"action": "ask", "question": "Is it for Alex?"}, {"action": "click", "element": 1}]
    op.start("tidy the drafts")
    assert _wait(lambda: len(op.asking()) == 1)
    op.start("fill the form")
    assert _wait(lambda: len(op.asking()) == 2)
    form = op._parked["run"]
    op.start("fill the form", confirm="yes")
    assert _wait(lambda: form.state == "needs_user")
    assert desk.acted == [] and form.parked == "risk"                 # its own Delete is asked for on its own
    op.start("tidy the drafts", confirm="yes")                        # and the first one's yes still counts
    assert _wait(lambda: len(desk.acted) == 1 or op._run.state != "running")


def test_a_yes_given_in_time_still_counts_after_a_long_wait_in_line(desk, monkeypatch):  # noqa: F811
    desk.scripts["tidy the drafts"] = [{"action": "click", "element": 1}, {"action": "click", "element": 1},
                                       {"action": "done", "answer": "Tidied."}, {"action": "done", "answer": "Tidied."}]
    op.start("tidy the drafts")
    assert _wait(lambda: op.asking())
    gate = threading.Event()
    _hold(desk, "open the report", gate)
    op.start("open the report")
    op.start("tidy the drafts", confirm="yes")
    now = time.time()
    monkeypatch.setattr(op.time, "time", lambda: now + op.PAUSE_KEEPS + 60)
    gate.set()
    assert _wait(lambda: any("Tidied." in t for t in desk.told)), desk.told
    assert [a["element"] for a in desk.acted] == [1]


def test_a_fifth_question_drops_the_oldest_and_says_so(desk):  # noqa: F811
    goals = [f"tidy folder number {n}" for n in range(op.PARKED_MAX + 1)]
    for n, goal in enumerate(goals):
        desk.scripts[goal] = [{"action": "ask", "question": "Which one?"}]
        op.start(goal)
        assert _wait(lambda: len(desk.told) == n + 1)
    assert [r["task"] for r in job_store._load()] == goals[1:]
    assert goals[0] in desk.told[-1] and not any(goals[0] in t for t in desk.told[1:-1])


# --- a change goes to the request that was meant --------------------------------------------------------------------

def test_a_change_that_names_no_known_request_is_not_guessed(desk):  # noqa: F811
    gate = threading.Event()
    _hold(desk, "email Alex the report", gate)
    op.start("email Alex the report")
    op.start("message Sam about dinner")
    first = op._run
    said = op.change("make it Friday", "message Sam about the dinner")
    assert "email Alex the report" in said and "message Sam about dinner" in said and "WHICH" in said
    assert first.inbox == [] and op._queue[0]["run"].inbox == []
    assert "PASSED ON" in op.change("make it Friday")                  # none named: the one on the screen
    gate.set()


# --- a target that changed ----------------------------------------------------------------------------------------

def test_a_changed_target_is_let_through_only_right_after_it_was_refused(monkeypatch):
    r = op.Run("x")
    monkeypatch.setattr(op, "_run", r)
    monkeypatch.setattr(stale, "check", lambda *a: types.SimpleNamespace(ok=False, reason="it changed", point=None))
    with pytest.raises(ValueError):
        op._still_there(None, 100, 100, None, "Save")
    r.steps += ["1. -> click -> NOT DONE"]
    assert op._still_there(None, 100, 100, None, "Save") == (100, 100)       # a spinner never blocks for ever
    with pytest.raises(ValueError):
        op._still_there(None, 100, 100, None, "Save")
    r.steps += ["2. -> click -> NOT DONE", "3. -> scroll -> scrolled", "4. -> type -> typed", "5. -> key -> pressed"]
    with pytest.raises(ValueError):                                         # another time: another look first
        op._still_there(None, 100, 100, None, "Save")


# --- a "no" is not a "stop" -----------------------------------------------------------------------------------------

def _far_away(monkeypatch):
    monkeypatch.setattr(op, "_first_target", lambda goal="": 42)
    monkeypatch.setattr(op, "_out_of_reach", lambda pid: True)
    monkeypatch.setattr(op, "_app_name", lambda pid: "Notes")
    monkeypatch.setattr(hands, "_forward", lambda pid: False)


@pytest.mark.parametrize("answer", ["no", "yes"])                          # (yes, but it can't be brought forward)
def test_an_app_left_on_its_desktop_leaves_nothing_to_carry_on_later(desk, monkeypatch, answer):  # noqa: F811
    _far_away(monkeypatch)
    op.start("add milk to the list")
    assert _wait(lambda: op.asking())
    op.start("", confirm=answer)
    assert job_store._load() == []


@pytest.mark.parametrize("answer, job_goes_on", [("no", True), ("no, stop everything", False)])
def test_a_no_to_switching_desktops_leaves_the_rest_of_the_job(hub, desk, monkeypatch, answer, job_goes_on):  # noqa: F811
    _far_away(monkeypatch)
    seen = _job(monkeypatch, [[("operate", {"goal": "add milk to the list"})], "Did the rest."])

    async def go():
        _attach(hub)
        said = await asyncio.to_thread(background.start, "add milk and then look up the price", "", "milk")
        job = hub.runs[said.split()[1]]
        for _ in range(100):
            if job.status == "asking":
                break
            await asyncio.sleep(0.05)
        hub.reply(job.id, answer)
        await _ended(hub)
        got = seen[1][-1]["content"]
        assert ("NOT DONE" in got and "rest" in got and "STOPPED" not in got) if job_goes_on else "STOPPED" in got
    run(go())


# --- the user's hands ------------------------------------------------------------------------------------------------

def test_the_users_click_before_the_operators_step_is_still_seen_by_a_job():
    s = background.Screen()
    now = {"t": 100.0, "input": 100.0}
    s.clock = lambda: now["t"]
    s.idle_seconds = lambda: now["t"] - now["input"]

    async def go():
        s.job_last["task-1"] = s.last_use = 101.0
        now["input"] = 105.0                                    # the user clicks
        now["t"] = 108.0
        assert await s.operator_begin(1)
        now["t"] = now["input"] = 110.0                         # the operator's own click
        s.operator_end()
        now["t"] = 111.0
        assert s._user_since(101.0)
        assert not s._user_since(106.0)
    run(go())


# --- cut off by a restart ------------------------------------------------------------------------------------------------

def test_a_screen_request_started_again_knows_what_was_done(desk, monkeypatch):  # noqa: F811
    gate = threading.Event()
    desk.scripts["send the report to Alex"] = []
    monkeypatch.setattr(op, "capture", lambda *a, **k: _shot(elements=[(1, "button", "Attach", (10, 10), {})]))
    real = op.act

    def act(a, shot):
        if a["action"] == "type":
            gate.wait(60)                                       # Mint quits during this one
        return real(a, shot)
    monkeypatch.setattr(op, "act", act)
    desk.scripts["send the report to Alex"] = [{"action": "click", "element": 1},
                                               {"action": "type", "text": "a private line", "enter": True}]
    op.start("send the report to Alex")
    assert _wait(lambda: any("unknown" in s and "type" in s for r in job_store._load() for s in r["steps"]), 30)
    op.change("cc Sam")                                          # (the click before it reads "unknown" for a moment too)
    assert "private" not in job_store.STORE.read_text()         # what was typed is not kept
    first = op._run
    left = job_store.STORE.read_text()
    gate.set()
    assert _wait(lambda: first.state != "running" and desk.told)
    job_store.STORE.write_text(left)
    _restart(monkeypatch)
    desk.scripts["send the report to Alex"] = [{"action": "done", "answer": "It had gone."}]
    op.start("send the report to Alex")
    assert _wait(lambda: len(desk.told) == 2)
    told = desk.brains["send the report to Alex"].goal
    assert "cut off" in told and "Attach" in told and "unknown" in told and "cc Sam" in told and "twice" in told
    assert op._run.goal == "send the report to Alex"


def test_what_was_done_survives_a_second_restart(monkeypatch):
    task = "Send the invoice to Acme and log it"
    job_store.begin("job", "task-1", task, "for Alex")
    job_store.step("task-1", "send email")
    _restart(monkeypatch, "second")
    job_store.begin("job", "task-2", task)
    job_store.step("task-2", "notes")
    _restart(monkeypatch, "third")
    note = job_store.earlier(task)
    assert "send email" in note and "notes" in note and "for Alex" in note


def test_a_job_cut_off_in_the_middle_of_a_step_says_so(hub, monkeypatch):  # noqa: F811
    _job(monkeypatch, [])
    from mint.tools import registry
    during = []

    async def dispatch(name, args):
        during.append(job_store._load()[0]["steps"][-1])
        return "done", None
    monkeypatch.setattr(registry, "dispatch", dispatch)
    job_store.begin("job", "task-1", "look up the price")
    r = types.SimpleNamespace(id="task-1", task="look up the price", title="price", stop=False)
    run(background.call(r, "web_search", {"query": "x"}))
    assert "web search" in during[0] and "unknown" in during[0]
    assert job_store._load()[0]["steps"] == ["web search"]


def test_a_yes_with_a_new_request_approves_nothing_while_several_questions_are_open(desk):  # noqa: F811
    for goal in ("tidy the drafts", "clear the list"):
        desk.scripts[goal] = [{"action": "click", "element": 1}]
        op.start(goal)
        assert _wait(lambda: goal in [a["run"].goal for a in op.asking()])
    desk.scripts["clean up the folder"] = [{"action": "click", "element": 1}]
    op.start("clean up the folder", confirm="yes")
    assert _wait(lambda: len(op.asking()) == 3)
    assert desk.acted == []
