# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The voice model often picks the wrong tool for a job under way (bench/routing_eval.py): a change starts a second
job, or goes to the screen operator. The wrong tool does the right thing."""
import types

import pytest

from mint.agents.runtime import hub
from mint.app import background, live
from mint.screen import operator as op


def _run(ident, task, runner="mint", active=True):
    return types.SimpleNamespace(id=ident, task=task, title=task[:30], doing="reading", active=active, stop=False,
                                 started=float(ident[-1]), agent={"runner": runner}, status="working")


@pytest.fixture
def jobs(monkeypatch):
    j = types.SimpleNamespace(runs={}, steered=[], cancelled=[], said="")
    monkeypatch.setattr(hub, "runs", j.runs)
    monkeypatch.setattr(hub, "steer", lambda ref, words, *a: j.steered.append((ref, words)) or f"Sent to {ref}.")
    monkeypatch.setattr(hub, "cancel", lambda ref: j.cancelled.append(ref) or f"Stopping {ref}.")
    monkeypatch.setattr(live, "request", lambda *a: j.said)
    monkeypatch.setattr(op, "enabled", lambda: True)
    monkeypatch.setattr(op, "busy", lambda: False)
    j.runs["task-1"] = _run("task-1", "Find three hotels in Goa under 5000 rupees and put them in a note")
    return j


@pytest.mark.parametrize("said, task", [
    ("actually make it five hotels", "Find five hotels in Goa under 5000 rupees and put them in a note"),
    ("no, use Pune instead", "Find three hotels in Pune under 5000 rupees and put them in a note"),
    ("also add the phone numbers", "Find three hotels in Goa under 5000 rupees with phone numbers, in a note"),
    ("only ones with a pool", "Find hotels in Goa under 5000 rupees with a pool and put them in a note"),
])
def test_a_change_to_the_running_job_does_not_start_a_second(jobs, said, task):
    jobs.said = said
    got = background._meant_for_a_running_one(task)
    assert got.startswith("CHANGED task-1") and jobs.steered[0][0] == "task-1"
    assert said in jobs.steered[0][1] and task in jobs.steered[0][1]


@pytest.mark.parametrize("said, task", [
    ("find three cafes in Goa", "Find three cafes in Goa and put them in a note"),                      # no change words
    ("also remind me to call Alex", "Remind the user to call Alex tomorrow"),                           # nothing in common
    ("start another search for hotels in Pune instead of waiting", "Find three hotels in Pune under 5000 rupees"),
    ("also compare laptops under 5000 rupees", "Compare laptops under 5000 rupees and write a table of them"),
])
def test_a_job_of_its_own_is_started(jobs, said, task):
    jobs.said = said
    assert background._meant_for_a_running_one(task) == "" and jobs.steered == []


def test_the_same_job_twice_is_one(jobs):
    jobs.said = "find those hotels"
    assert "ALREADY RUNNING as task-1" in background._meant_for_a_running_one(jobs.runs["task-1"].task + ".")


def test_a_finished_or_detached_job_is_not_changed(jobs):
    jobs.said = "actually make it five hotels"
    jobs.runs["task-1"] = _run("task-1", jobs.runs["task-1"].task, runner="detached")
    jobs.runs["task-2"] = _run("task-2", jobs.runs["task-1"].task, active=False)
    assert background._meant_for_a_running_one("Find five hotels in Goa under 5000 rupees") == ""


def test_the_operator_passes_on_what_is_about_a_background_job(jobs):
    assert "task-1" in op._tool({"action": "status"})
    assert "Sent to task-1" in op._tool({"action": "change", "change": "make it five"}) and \
        jobs.steered == [("task-1", "make it five")]
    assert op._tool({"action": "stop"}) == "Stopping task-1." and jobs.cancelled == ["task-1"]


def test_with_two_jobs_it_asks_which(jobs):
    jobs.runs["task-2"] = _run("task-2", "Draft a mail to Acme")
    for action in ("stop", "change"):
        said = op._tool({"action": action, "change": "shorter"})
        assert "WHICH" in said and "task-1" in said and "task-2" in said
    assert jobs.steered == [] and jobs.cancelled == []


def test_screen_work_under_way_keeps_its_own_controls(jobs, monkeypatch):
    monkeypatch.setattr(op, "busy", lambda: True)
    seen = []
    monkeypatch.setattr(op, "stop", lambda: seen.append("stop") or "Stopping.")
    monkeypatch.setattr(op, "change", lambda *a: seen.append(a) or "PASSED ON")
    op._tool({"action": "stop"})
    op._tool({"action": "change", "change": "blue"})
    assert seen == ["stop", ("blue", "")] and jobs.cancelled == [] and jobs.steered == []


# --- work in one app, planned as clicks by the voice model ---------------------------------------------------------

STEPS = ["Open Freeform and create a board", "Add three sticky notes", "Line them up"]


@pytest.fixture
def apps(monkeypatch):
    from mint.tools import appfinder
    started = []
    monkeypatch.setattr(appfinder, "installed", lambda: dict.fromkeys(
        ["Freeform", "Numbers", "Notes", "Google Chrome", "Keynote", "Pages"], ""))
    monkeypatch.setattr(op, "enabled", lambda: True)
    monkeypatch.setattr(op, "start", lambda goal, *a: started.append(goal) or "STARTED, not finished")
    return started


@pytest.mark.parametrize("request_, steps, taken", [
    ("In Freeform, add three sticky notes and line them up in a row", STEPS, True),
    ("in Numbers make a sheet with hours and rate", ["Open Numbers", "Add the columns"], True),
    ("In Numbers, make a sheet and then open Keynote and put it on a slide", ["Open Numbers", "Open Keynote"], False),
    ("In Notes, write a packing list with ten things", ["Open Notes", "Write"], False),         # its own tools
    ("In Google Chrome find three flights and compare them", ["Open Google Chrome", "Search"], False),
    ("Write down the numbers of the three hotels and call them", ["Find the numbers", "Call"], False),
    ("Plan my week around the Acme demo", ["Read the calendar", "Add blocks"], False),
    ("In Freeform, add three sticky notes", ["Read the page", "Write it down"], False),         # its plan is about another
])
def test_a_plan_for_one_app_goes_to_the_operator_whole(apps, request_, steps, taken):
    said = op.instead_of_a_plan(request_, "do it", steps)
    assert bool(said) is taken and apps == ([request_] if taken else [])


def test_without_the_operator_a_plan_stays_a_plan(apps, monkeypatch):
    monkeypatch.setattr(op, "enabled", lambda: False)
    assert op.instead_of_a_plan("In Freeform, add three sticky notes", "x", STEPS) == "" and not apps


@pytest.mark.parametrize("goal, files", [("sort my downloads folder by file type into subfolders", True),
                                         ("tidy up my Downloads folder", True),
                                         ("sort the list of files in the Acme app window by name", False),
                                         ("add three sticky notes", False)])
def test_sorting_files_is_a_job_for_the_file_tools(apps, monkeypatch, goal, files):
    jobs = []
    monkeypatch.setattr(op, "busy", lambda: False)
    monkeypatch.setattr(op, "_named_app", lambda g: 1 if "Acme app" in g else None)
    monkeypatch.setattr(background, "start", lambda task, *a, **k: jobs.append(task) or "Started task-1")
    op._tool({"goal": goal})
    assert bool(jobs) is files and bool(apps) is not files


@pytest.mark.parametrize("task, cancelled", [("stop task-1.", ["task-1"]), ("Cancel the running job task-1", ["task-1"]),
                                             ("stop task-9", []),
                                             ("stop the timer app from opening at login, as task-1 did", [])])
def test_a_job_to_stop_a_job_stops_it(jobs, monkeypatch, task, cancelled):
    jobs.said = "drop the hotels, I don't need them"
    monkeypatch.setattr(hub, "_call", lambda c: c.close())
    said = background.start(task)
    assert jobs.cancelled == cancelled and said.startswith("Stopping task-1") is bool(cancelled)
