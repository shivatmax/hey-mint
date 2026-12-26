# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What an independent audit of the flow of work found (22 Dec): requests mixed up, changes lost, half-typed text
forgotten, the line jumped, a form that took nothing called filled."""
import threading
import time
from types import SimpleNamespace as NS

import pytest

from mint.app import background
from mint.screen import operator as op

from test_complex_jobs import _wait, desk  # noqa: F401


@pytest.mark.parametrize("old, said, changed", [
    ("add a reminder to call Alex tomorrow at nine", "add a reminder to call Sam tomorrow at nine", False),
    ("add a reminder to call Alex tomorrow at nine", "also add a reminder to call Sam tomorrow at nine", False),
    ("add a reminder to call Alex tomorrow at nine", "just add a reminder to call Sam tomorrow at nine", False),
    ("add a reminder to call Alex tomorrow at nine", "actually add a reminder to call Sam tomorrow at nine instead", True),
    ("add a reminder to call Alex tomorrow at nine", "no, add a reminder to call Sam tomorrow at nine", True),
])
def test_a_new_request_never_overwrites_a_running_one(monkeypatch, old, said, changed):
    from mint.agents.runtime import hub
    from mint.app import live
    run = NS(id="task-1", task=old, active=True, stop=False, agent={"runner": "mint"}, started=1.0)
    monkeypatch.setattr(hub, "runs", {"task-1": run})
    monkeypatch.setattr(hub, "steer", lambda *a: None)
    monkeypatch.setattr(live, "request", lambda: said)
    assert bool(background._meant_for_a_running_one("add a reminder to call Sam tomorrow at nine")) is changed


@pytest.mark.parametrize("answers, missed, first", [
    (["FAILED: no field"], True, "FAILED"), (["FAILED: no field", "Typed it."], False, "Filled 1 of 2"),
    (["Typed it."], False, "Filled")])
def test_a_form_that_took_nothing_is_not_filled(monkeypatch, answers, missed, first):
    from mint.tools import harness
    said = iter(answers)
    monkeypatch.setattr(harness, "_js", lambda a, c: (False, "off"))
    monkeypatch.setattr(harness, "_ax_fill", lambda a, f, v: next(said))
    got = harness._fill_form(None, [{"field": f"Name {n}", "value": "Alex"} for n in range(len(answers))])
    assert bool(background._MISSED.match(got)) is missed and got.startswith(first)


def test_card_fields_and_agreements_stay_the_users_without_page_scripting(monkeypatch):
    from mint.tools import harness
    typed = []
    monkeypatch.setattr(harness, "_js", lambda a, c: (False, "off"))
    monkeypatch.setattr(harness, "_ax_fill", lambda a, f, v: typed.append(f) or "Filled it.")
    got = harness._fill_form(None, {"Name": "Alex", "Card number": "4242", "I agree to the terms": "yes"})
    assert typed == ["Name"] and got.startswith("Filled 1 of 3") and "left for the user" in got


def _tab(url, goal):
    return NS(tab=NS(js=lambda c: url, close=lambda: None), page={"url": url}, mode="headless", goal=goal,
              url="", details="", keep_open=False, current=False, history=[])


@pytest.fixture
def web(monkeypatch):
    from mint.tools import webgoal as w
    got = []
    monkeypatch.setattr(w, "Task", lambda goal, *a: got.append(goal) or NS())
    for n, f in (("_run", lambda t: None), ("_finish", lambda t, r: "ok"), ("_progress_hook", lambda: None)):
        monkeypatch.setattr(w, n, f)
    yield w, got
    w.release_held()


def test_a_resumed_web_task_is_the_one_meant(web):
    w, got = web
    w._keep(_tab("https://a.example/f", "order flowers"))
    w._keep(_tab("https://b.example/f", "book a table"))
    said = w.run_tool({"resume": True, "goal": "order flowers", "details": "the card message"})
    assert not got and "book a table" in said
    w.run_tool({"resume": True, "goal": "book a table", "details": "for two"})
    assert got == ["book a table"]


@pytest.mark.parametrize("now, resumes", [("https://shop.example/edit?id=2", False),
                                          ("https://shop.example/edit?id=1&utm_source=x", True),
                                          ("https://shop.example/edit?id=1#/orders/9", False)])
def test_resume_is_for_the_same_page_not_the_same_path(web, now, resumes):
    w, got = web
    tab = _tab(now, "fill this form")
    tab.page = {"url": "https://shop.example/edit?id=1"}
    w._keep(tab)
    w.run_tool({"resume": True})
    assert bool(got) is resumes


def _refused(monkeypatch, desk, then, words):
    desk.scripts["g"] = [{"action": "type", "text": "x" * 40}, then, then]

    def act(a, s):
        raise ValueError(words)
    monkeypatch.setattr(op, "act", act)
    run, _ = op.start_for("g", None)
    assert _wait(lambda: run.state != "running")
    return run


def test_text_that_only_partly_went_in_is_remembered(desk, monkeypatch):  # noqa: F811
    assert _refused(monkeypatch, desk, {"action": "fail"}, "typed, but Return was not pressed").did


def test_text_that_only_partly_went_in_is_checked(desk, monkeypatch):  # noqa: F811
    from mint.tools import fastinput
    words = fastinput.stopped_words(5, 40, "another window came to the front")
    run = _refused(monkeypatch, desk, {"action": "done"}, words)
    assert run.asked_to_check and run.did


def test_text_that_never_went_in_is_no_change(desk, monkeypatch):  # noqa: F811
    from mint.tools import fastinput
    words = fastinput.stopped_words(0, 40, "another window came to the front")
    run = _refused(monkeypatch, desk, {"action": "done"}, words)
    assert not run.asked_to_check and not run.did


def test_a_change_said_while_a_run_fails_goes_with_try_again(desk, monkeypatch):  # noqa: F811
    real, made = op._brain, []

    def brain(goal):
        b = real(goal)
        made.append(b)
        if len(made) == 1:
            b.decide = lambda s, n: (op.change("send to Sam"), {"action": "fail"})[1]
        return b
    monkeypatch.setattr(op, "_brain", brain)
    run, _ = op.start_for("mail", None)
    assert _wait(lambda: op._failed.get("run") is run)
    op.retry(run)
    assert _wait(lambda: len(made) == 2 and op._run.state != "running")
    assert "Sam" in made[1].goal + " ".join(made[1].lines)


def test_nobody_jumps_the_line(desk, monkeypatch):  # noqa: F811
    gate, ending, go = threading.Event(), threading.Event(), threading.Event()
    order, real = [], op._brain
    for goal in "ABC":
        desk.scripts[goal] = [{"action": "done"}]

    def brain(goal):
        order.append(goal[0])
        b = real(goal)
        if goal[0] == "A":
            b.decide = lambda s, n: (gate.wait(5), {"action": "done"})[1]
        return b
    monkeypatch.setattr(op, "_brain", brain)
    monkeypatch.setattr(op, "_write_report", lambda r: (ending.set(), go.wait(5)) if r.goal == "A" else None)
    op.start("A")
    op.start("B")
    gate.set()
    assert ending.wait(5)
    op.start("C")
    time.sleep(0.2)
    go.set()
    assert _wait(lambda: len(order) == 3)
    assert order == ["A", "B", "C"]


def test_a_finishing_check_reads_what_the_other_app_added(desk, monkeypatch):  # noqa: F811
    real = op._brain

    def brain(goal):
        b = real(goal)

        def decide(s, n):
            if b.lines:
                return {"action": "done"}
            op.change_from_app(op._run, "also y")
            return {"action": "steps", "then_done": "ok", "steps": [{"action": "verify", "text": "x"}]}
        b.decide = decide
        return b
    monkeypatch.setattr(op, "_brain", brain)
    monkeypatch.setattr(op, "act", lambda a, s: "CHECKED: yes")
    run, _ = op.start_for("job", lambda r: None, source="Other")
    assert _wait(lambda: run.state != "running")
    assert not run.app_inbox


# --- the second round -------------------------------------------------------------------------------------------------

def _meant(monkeypatch, jobs, said, task):
    from mint.agents.runtime import hub
    from mint.app import live
    steered = []
    monkeypatch.setattr(hub, "runs", {f"task-{n}": NS(id=f"task-{n}", task=t, title=t, active=True, stop=False,
                                                      agent={"runner": "mint"}, started=float(n))
                                      for n, t in enumerate(jobs, 1)})
    monkeypatch.setattr(hub, "steer", lambda ref, *a: steered.append(ref))
    monkeypatch.setattr(live, "request", lambda: said)
    return background._meant_for_a_running_one(task), steered


@pytest.mark.parametrize("said, changed", [
    ("also do the same for Globex", False), ("also research Globex funding", False), ("also Globex", False),
    ("actually research Globex funding instead", True), ("also include their investors", True)])
def test_the_same_for_someone_else_is_a_job_of_its_own(monkeypatch, said, changed):
    task = "research Globex funding and save a report in my Documents folder"
    if "investors" in said:
        task = "research Acme funding and its investors and save a report in my Documents folder"
    got, steered = _meant(monkeypatch, ["research Acme funding and save a report in my Documents folder"], said, task)
    assert bool(steered) is changed


ALEX, SAM = "add a reminder to call Alex tomorrow at nine", "add a reminder to call Sam tomorrow at nine"


@pytest.mark.parametrize("said, task, which", [
    ("no, change the Alex one to ten", "add a reminder to call Alex tomorrow at ten", ["task-1"]),
    ("no, make the Alex one ten", "add a reminder to call Alex tomorrow at ten", ["task-1"]),
    ("no, make the Sam one ten", "add a reminder to call Sam tomorrow at ten", ["task-2"]),
    ("no, make it ten", "add a reminder to call tomorrow at ten", [])])
def test_a_correction_goes_to_the_job_it_names(monkeypatch, said, task, which):
    got, steered = _meant(monkeypatch, [ALEX, SAM], said, task)
    assert steered == which and (which or ("WHICH" in got and "task-1" in got and "task-2" in got))


@pytest.mark.parametrize("ago, runs", [(3600, True), (1, False)])
def test_an_old_stop_is_not_for_a_jobs_screen_part(desk, monkeypatch, ago, runs):  # noqa: F811
    import asyncio

    from mint.app import control
    desk.scripts["g"] = [{"action": "done", "answer": "ok"}]
    control.stop()
    monkeypatch.setattr(control, "_stopped_at", time.monotonic() - ago)
    said = asyncio.run(background._operate(NS(id="task-9", inbox=[], stop=False, deadline_at=None), {"goal": "g"}))
    control.resume()
    assert said.startswith("DONE" if runs else "STOPPED")


@pytest.mark.parametrize("kept, goal, same", [
    ("order flowers for Alex", "order flowers for Sam", False), ("book a table", "book a flight", False),
    ("order flowers for Alex", "Order the flowers for Alex, with the card message", True),
    ("order flowers for Alex on shop.example", "order flowers for Alex", True)])
def test_resume_knows_two_like_tasks_apart(web, kept, goal, same):
    w, got = web
    w._keep(_tab("https://a.example/f", kept))
    w.run_tool({"resume": True, "goal": goal})
    assert bool(got) is same


@pytest.mark.parametrize("goal, files", [
    ("sort the files in Google Drive by date", False), ("file a ticket in Jira about the missing folders", False),
    ("clean up the junk folder in Outlook on the web", False), ("in Acme Drive, tidy the shared folders", False),
    ("go to the expenses portal and file my travel documents", False),
    ("sort my downloads folder by file type into subfolders", True), ("please tidy up the Documents folder", True),
    ("organize the files on my Desktop by month", True), ("clean up ~/Projects/old", True)])
def test_only_folders_of_this_mac_go_to_the_file_tools(monkeypatch, goal, files):
    went = []
    monkeypatch.setattr(op, "enabled", lambda: True)
    monkeypatch.setattr(op, "_named_app", lambda g: None)
    monkeypatch.setattr(op, "_desktop_icons", lambda g: False)
    monkeypatch.setattr(op, "start", lambda *a: went.append("screen") or "")
    monkeypatch.setattr(background, "start", lambda *a: went.append("files") or "")
    op._tool({"goal": goal})
    assert went == ["files" if files else "screen"]


def test_plain_fields_are_filled_without_page_scripting(monkeypatch):
    from mint.tools import harness
    typed = []
    monkeypatch.setattr(harness, "_js", lambda a, c: (False, "off"))
    monkeypatch.setattr(harness, "_ax_fill", lambda a, f, v: typed.append(f) or "Filled it.")
    harness._fill_form(None, {"Search terms": "mugs", "PIN code": "560001", "Card PIN": "1", "PIN": "1", "Terms": "yes",
                              "Terms and conditions": "yes", "Subscribe": "true"})
    assert typed == ["Search terms", "PIN code"]


# --- the third round --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("old, said, task, changed", [
    ("Search flights to Delhi on Google Flights for Friday", "use Google Flights to find flights to Goa for Friday",
     "Search flights to Goa on Google Flights for Friday", False),
    ("Draft an email to Alex about the Monday meeting", "use Gmail to draft an email to Sam about the Monday meeting",
     "Draft an email in Gmail to Sam about the Monday meeting", False),
    ("Send the standup notes to Alex in Slack", "use Slack to message Sam the standup notes",
     "Send the standup notes to Sam in Slack", False),
    ("Draft an email to Alex about the Monday meeting", "use Sam for that email",
     "Draft an email to Sam about the Monday meeting", True),
    ("Find three hotels in Goa under 5000 rupees and note them", "use Pune", "Find three hotels in Pune under 5000 rupees "
     "and note them", True),
    ("Find three hotels in Goa under 5000 rupees and note them", "use Pune, not Goa", "Find three hotels in Pune under "
     "5000 rupees and note them", True),
    ("Compare laptop prices under 1000 dollars on Amazon and Flipkart", "only check Amazon",
     "Compare laptop prices under 1000 dollars on Amazon", True),
    ("Find five cafes near the office and save them in a Google Sheet", "also add their phone numbers",
     "Find five cafes near the office with phone numbers and save them in a sheet", True)])
def test_a_swap_is_a_new_job_and_a_narrowing_is_a_change(monkeypatch, old, said, task, changed):
    got, steered = _meant(monkeypatch, [old], said, task)
    assert bool(steered) is changed


@pytest.mark.parametrize("field, filled", [("Card PIN code", False), ("ATM PIN code", False), ("UPI PIN code", False),
                                           ("PIN", False), ("Security code", False), ("PIN code", True),
                                           ("Postal PIN code", True)])
def test_a_card_pin_is_never_filled(monkeypatch, field, filled):
    from mint.tools import harness
    typed = []
    monkeypatch.setattr(harness, "_js", lambda a, c: (False, "off"))
    monkeypatch.setattr(harness, "_ax_fill", lambda a, f, v: typed.append(f) or "Filled it.")
    harness._fill_form(None, {field: "4321"})
    assert bool(typed) is filled


@pytest.mark.parametrize("goal, files", [
    ("Clean up my documents in Google Docs", False), ("Organise the documents in iCloud", False),
    ("Sort the documents in Box by date", False), ("tidy the documents in the Acme app", False),
    ("sort my downloads folder into app installers and everything else", True)])
def test_documents_kept_elsewhere_are_not_this_macs(monkeypatch, goal, files):
    assert bool(op._AS_FILES.search(goal) and not op._ELSEWHERE.search(goal)) is files


def test_already_done_without_a_step_is_checked_first(desk):  # noqa: F811
    desk.scripts["add a reminder called buy stamps"] = [{"action": "done", "answer": "It is already there."}] * 2
    run, _ = op.start_for("add a reminder called buy stamps", None)
    assert _wait(lambda: run.state != "running")
    assert run.asked_to_check
    desk.scripts["what is on the screen"] = [{"action": "done", "answer": "A list."}]
    run, _ = op.start_for("what is on the screen", None)
    assert _wait(lambda: run.state != "running")
    assert not run.asked_to_check


# --- the fourth round -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("said, changed", [
    ("use Pune for that", True), ("use Pune for the hotels", True), ("use my work one, Pune please", True),
    ("use Pune please instead of that", True), ("use Booking to find three hotels in Pune under 5000 rupees", False),
    ("use Pune for the booking", True), ("use Pune for that search", True), ("use Pune and save it", True),
    ("use Pune and check the prices", True), ("use Pune and add the ratings", True), ("use Pune and send me the list", True),
    ("use Pune and check the hotel prices too", True), ("use Booking and find the Pune hotels", False),
    ("use Pune and find the hotels", True), ("use Pune and book the cheapest one", True), ("use Pune and make the list", True), ("use Maps and find a cafe near the office", False),
    ("use Booking and find three hotels in Pune under 5000 rupees and note them", False)])
def test_use_names_a_correction_unless_a_whole_request_follows(monkeypatch, said, changed):
    got, steered = _meant(monkeypatch, ["Find three hotels in Goa under 5000 rupees and note them"], said,
                          "Find three hotels in Pune under 5000 rupees and note them")
    assert bool(steered) is changed


@pytest.mark.parametrize("goal, files", [
    ("organize the documents inside the DEVONthink app", False), ("clean up the Bear app's documents", False),
    ("organize the documents in Google Classroom", False), ("sort the documents in my Google account", False),
    ("clean up my downloads folder and delete each app's old installer", True),
    ("sort my documents from Google Takeout by year", True),
    ("organize the Bear app's old documents", False), ("clean up the DEVONthink app's project documents", False),
    ("clean up my downloads and delete each app's old files", True),
    ("clean up my downloads and remove the old app's installer files", True),
    ("organize my documents from the Google Classroom", False),
    ("clean up my downloads and remove an app's leftover files", True), ("clean up my desktop and delete that app's files", True),
    ("organize this app's documents", False), ("sort that app's downloads folder", False), ("tidy the new app's documents", False),
    ("sort my downloads and delete the installers from Google Chrome", True),
    ("sort the photos from Google Photos in my Downloads folder", True),
    ("clean up my desktop screenshots from Google Earth", True),
    ("sort the documents within Acme app", False), ("sort the documents in Google Sheets", False),
    ("sort my downloads folder and put Google Meet recordings in Videos", True)])
def test_documents_inside_an_app_are_not_this_macs(goal, files):
    assert bool(op._AS_FILES.search(goal) and not op._ELSEWHERE.search(goal)) is files


@pytest.mark.parametrize("field, card", [
    ("Bank branch PIN code", False), ("Debit card delivery PIN code", False), ("Transaction PIN", True),
    ("Card PIN code", True), ("atm pin atm pin same as at any branch", True),
    ("bank pin pin postal statements are unaffected", True)])
def test_a_postal_code_is_no_card_pin(field, card):
    import re

    from mint.tools import harness
    assert harness._is_card_field(field) is card
    js = harness._FILL_MANY_JS
    postal, secret = re.search(r"replace\(/(.*?)/gi", js)[1], re.search(r"/(password\|passcode.*?)/i\.test", js)[1]
    assert bool(re.search(secret, re.sub(postal, " ", field, flags=re.I), re.I)) is card


@pytest.mark.parametrize("pause, answer", [({"action": "click", "element": 1}, "Yes"),
                                           ({"action": "ask", "question": "Which one?"}, "the second")])
def test_done_after_a_yes_with_nothing_done_is_checked(desk, pause, answer):  # noqa: F811
    desk.scripts["send the draft"] = [pause, {"action": "done", "answer": "Sent."}, {"action": "fail", "reason": "it isn't"}]
    op.start("send the draft")
    assert _wait(lambda: op.asking())
    ask = op.asking()[0]
    op.click_answer(ask["run"], ask["at"], answer)
    assert _wait(lambda: op._run.state != "running")
    assert op._run.state == "failed"


@pytest.mark.parametrize("answer", ["No, don't do that.", "never mind then"])
def test_done_after_the_users_answer_is_done(desk, answer):  # noqa: F811
    desk.scripts["send the draft"] = [{"action": "ask", "question": "Which one?"}, {"action": "done", "answer": "Not sent."},
                                      {"action": "fail"}]
    op.start("send the draft")
    assert _wait(lambda: op.asking())
    ask = op.asking()[0]
    op.click_answer(ask["run"], ask["at"], answer)
    assert _wait(lambda: op._run.state != "running")
    assert op._run.state == "done" and op._run.answer == "Not sent."


@pytest.mark.parametrize("answer, off", [
    ("No, don't do that.", True), ("never mind then", True), ("No, stop here and end the job.", True), ("no", True),
    ("don't send it", True), ("No, the second one", False), ("no need to ask, go ahead", False), ("yes", False),
    ("don't worry, yes, send it", False), ("yes, the Cancel subscription one", False), ("ok", False),
    ("No, send it now", False), ("No, do it now", False), ("don't stop, send it", False), ("don't cancel it", False),
    ("do not send it", True), ("No, do not do that.", True), ("Cancel it now", True), ("don't send it now", True),
    ("no, don't. Do it now", False), ("cancel the other one", False), ("not now", True), ("no, not yet", True), ("stop now", True), ("nevermind", True)])
def test_only_a_plain_no_calls_it_off(answer, off):
    assert bool(op._CALLED_OFF.fullmatch(op._plain(answer))) is off


@pytest.mark.parametrize("between, nothing", [({"action": "scroll", "x": 1, "y": 1}, True),     # a look is not the thing
                                               ({"action": "nonsense"}, True), ({"action": "click", "element": 2}, False)])
def test_after_a_yes_only_a_change_counts(desk, between, nothing):  # noqa: F811
    desk.scripts["send the draft"] = [{"action": "click", "element": 1}, between, {"action": "done", "answer": "Sent."},
                                      {"action": "fail", "reason": "it isn't"}]
    op.start("send the draft")
    assert _wait(lambda: op.asking())
    ask = op.asking()[0]
    op.click_answer(ask["run"], ask["at"], "Yes")
    assert _wait(lambda: op._run.state not in ("running", "needs_user"))
    assert any("you did nothing since their yes" in line for line in desk.brains["send the draft"].lines) is nothing


@pytest.mark.parametrize("answer", ["The one from work, not personal.", "Actually the work one", "the work one"])
def test_a_yes_still_waiting_is_checked_after_another_answer(desk, answer):  # noqa: F811
    desk.scripts["send the draft"] = [{"action": "scroll", "x": 1, "y": 1}, {"action": "click", "element": 1},
                                      {"action": "ask", "question": "From which account?"},
                                      {"action": "done", "answer": "Sent."}, {"action": "fail", "reason": "it isn't"}]
    op.start("send the draft")
    for said in ("Yes", answer):
        assert _wait(lambda: op.asking())
        ask = op.asking()[0]
        op.click_answer(ask["run"], ask["at"], said)
        assert _wait(lambda: not any(q["at"] == ask["at"] for q in op.asking()))
    assert _wait(lambda: op._run.state != "running")
    assert op._run.state == "failed"


@pytest.mark.parametrize("goal", ["empty the bin", "reply to Alex", "submit the form"])
def test_a_yes_with_nothing_done_is_checked_whatever_the_request(desk, goal):  # noqa: F811
    desk.scripts[goal] = [{"action": "click", "element": 1}, {"action": "done", "answer": "Done."},
                          {"action": "fail", "reason": "it isn't"}]
    op.start(goal)
    assert _wait(lambda: op.asking())
    ask = op.asking()[0]
    op.click_answer(ask["run"], ask["at"], "Yes")
    assert _wait(lambda: op._run.state != "running")
    assert op._run.state == "failed"


def test_each_yes_gets_its_own_check(desk):  # noqa: F811
    desk.scripts["send the draft"] = [{"action": "done", "answer": "Sent."}, {"action": "click", "element": 1},
                                      {"action": "done", "answer": "Sent."}, {"action": "fail", "reason": "it isn't"}]
    op.start("send the draft")
    assert _wait(lambda: op.asking())
    ask = op.asking()[0]
    op.click_answer(ask["run"], ask["at"], "Yes")
    assert _wait(lambda: op._run.state != "running")
    assert op._run.state == "failed"


def test_a_step_done_after_its_yes_is_not_questioned_again(desk):  # noqa: F811
    desk.scripts["empty the bin"] = [{"action": "click", "element": 1}, {"action": "click", "element": 1},
                                     {"action": "verify", "text": "x"}, {"action": "done", "answer": "Emptied."},
                                     {"action": "done", "answer": "Emptied."}]
    op.start("empty the bin")
    assert _wait(lambda: op.asking())
    ask = op.asking()[0]
    op.click_answer(ask["run"], ask["at"], "Yes")
    assert _wait(lambda: op._run.state != "running")
    assert op._run.state == "done" and not any("did nothing" in line for line in desk.brains["empty the bin"].lines)


def test_another_errand_is_a_job_of_its_own(monkeypatch):
    got, steered = _meant(monkeypatch, ["Find three hotels in Goa under 5000 rupees and note them"],
                          "use Maps and find the nearest petrol pump", "Find the nearest petrol pump in Maps")
    assert not steered


@pytest.mark.parametrize("job, said, task, changed", [
    ("Create a shopping list in Notes", "use Notes and create my packing list", "Create a packing list in Notes", False),
    ("Create a shopping list in Notes", "use Notes and create my todos", "Create todos in Notes", False),
    ("Create a shopping list in Notes", "use Notes and make my list for packing", "Create a list for packing in Notes", False),
    ("Create a shopping list in Notes", "use Notes and create the todos", "Create todos in Notes", False),
    ("Create a shopping list in Notes", "use Notes and make the shopping list longer", "Create a longer shopping list in Notes",
     True),
    ("Make a launch presentation in Keynote", "use Keynote and make the launch presentation shorter",
     "Make a shorter launch presentation in Keynote", True),
    ("Create a shopping list in Notes", "use Notes and make the list for packing", "Create a list for packing in Notes", False),
    ("Create a shopping list in Notes", "use Notes and create the list of guests", "Create a list of guests in Notes", False),
    ("Create a shopping list in Notes", "use Notes and create the shopping todos", "Create shopping todos in Notes", False),
    ("Create a shopping list in Notes", "use Notes and create the shopping budget", "Create a shopping budget in Notes", False),
    ("Create a launch presentation in Keynote", "use Keynote and create the launch brief", "Create a launch brief in Keynote", False),
    ("Create a shopping list in Notes", "use Notes and make the list much longer", "Create a much longer shopping list in Notes", True),
    ("Make a birthday poster in Canva", "use Canva and make the poster red", "Make a red birthday poster in Canva", True),
    ("Write a cover letter in Pages", "use Pages and make the letter more professional", "Write a more professional cover letter in "
     "Pages", True),
    ("Find hotels in Goa for the offsite", "use MakeMyTrip and book the flights",
     "Book flights to Goa for the offsite using MakeMyTrip", False),
    ("Create a shopping list in Notes", "use Reminders and make the list", "Create a shopping list in Reminders", True),
    ("Find three hotels in Goa and note them", "use Pune and check the Pune hotels", "Find three hotels in Pune and note them", True),
    ("Find three hotels in Goa and note them", "use Booking and find the Pune hotels", "Find three hotels in Pune and note them",
     False)])
def test_a_new_thing_never_writes_over_the_one_under_way(monkeypatch, job, said, task, changed):
    got, steered = _meant(monkeypatch, [job], said, task)
    assert bool(steered) is changed


def test_a_no_takes_back_a_yes_not_used_yet(desk):  # noqa: F811
    click = {"action": "click", "element": 1}
    desk.scripts["send the draft"] = [click, {"action": "ask", "question": "The other one too?"},
                                      {"action": "done", "answer": "Left it."}, click, {"action": "done", "answer": "Sent."}]
    op.start("send the draft")
    for answer in ("Yes", "No, don't bother."):
        assert _wait(lambda: op.asking())
        ask = op.asking()[0]
        op.click_answer(ask["run"], ask["at"], answer)
        assert _wait(lambda: not any(q["at"] == ask["at"] for q in op.asking()))
    assert _wait(lambda: op._run.state != "running")
    assert op._run.state == "needs_user" and not desk.acted        # the model tries it anyway: a question, not a click


@pytest.mark.parametrize("answer", ["No, don't bother", "no, leave it as it is", "actually don't", "No thanks, I'll do it myself",
                                    "No, send it now"])
def test_mint_never_says_do_it_after_a_no(desk, answer):  # noqa: F811
    desk.scripts["send the draft"] = [{"action": "ask", "question": "Should I send it?"},
                                      {"action": "done", "answer": "Not sent."}, {"action": "done", "answer": "Not sent."}]
    op.start("send the draft")
    assert _wait(lambda: op.asking())
    ask = op.asking()[0]
    op.click_answer(ask["run"], ask["at"], answer)
    assert _wait(lambda: op._run.state != "running")
    nudges = [line for line in desk.brains["send the draft"].lines if "NOT DONE YET" in line]
    assert op._run.state == "done" and len(nudges) == 1
    assert "do NOT" not in nudges[0] and "if not, do it" not in nudges[0] and "If it was a no" in nudges[0]
