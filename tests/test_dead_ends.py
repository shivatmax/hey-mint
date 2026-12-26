# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Dead ends and silent failures in the interface: a "Try again" that forgot what was done, a question behind a
recording, an "undo" that reached something older, outcomes that vanished, a change said while a question waited.
No real screen, pointer or model; views are built and never shown."""
import asyncio
import sys
import threading
import time
import types

import pytest

from mint.app import background, control, job_store
from mint.core import guard, powerstate
from mint.screen import operator as op
from mint.tools import undo

from test_complex_jobs import _hold, _job, _wait, desk  # noqa: F401
from test_parallel import _attach, hub, run  # noqa: F401
from test_screen_operator import _shot

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="AppKit")
AppKit = pytest.importorskip("AppKit")

from mint.app import outcomes, questions  # noqa: E402
from mint.ui import island as isl  # noqa: E402

CLICK = {"action": "click", "element": 1}          # element 1 of desk's picture is "Delete": asks first
OK = {"action": "click", "element": 2}             # "OK": harmless
FAIL = {"action": "fail", "reason": "The page would not load."}


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(job_store, "STORE", tmp_path / "jobs.json")
    op._tried.clear()
    op._failed.clear()
    outcomes.clear()
    monkeypatch.setattr(op, "_unwatched", lambda run: True)
    monkeypatch.setattr(isl, "_later", lambda fn: fn())
    monkeypatch.setattr(isl, "_notify_mint", lambda text: None)
    monkeypatch.setattr(isl, "_announce", lambda words: None)
    yield
    op._tried.clear()
    op._failed.clear()
    outcomes.clear()


def _build(scene):
    assert scene.provide(time.time()) is scene
    width, height = scene.size()
    view = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, width, height))
    view.setWantsLayer_(True)
    scene._acts = []
    scene.build(view, width, height)
    buttons = {str(b.title()): b for b in view.subviews() if isinstance(b, AppKit.NSButton)}
    words = " | ".join(str(f.stringValue()) for f in view.subviews() if isinstance(f, AppKit.NSTextField))
    return view, buttons, words


def _ran(goal):
    assert _wait(lambda: op._run is not None and op._run.goal == goal and op._run.state != "running")
    return op._run


# --- 1. try again knows what was done -------------------------------------------------------------------------------

def test_try_again_is_told_what_the_earlier_try_did(desk):  # noqa: F811
    desk.scripts["send the report to Alex"] = [OK, FAIL]
    op.start("send the report to Alex")
    first = _ran("send the report to Alex")
    assert _wait(lambda: op.failed_card())
    assert "Last done: click “OK”" in op.failed_card()["run"].answer
    desk.scripts["send the report to Alex"] = [{"action": "done", "answer": "It had gone."}]
    assert op.retry(first)
    assert _wait(lambda: len(desk.told) == 2)
    told = desk.brains["send the report to Alex"].goal
    assert "click “OK”" in told and "twice" in told


def test_saying_carry_on_after_the_card_left_still_knows(desk):  # noqa: F811
    desk.scripts["send the report to Alex"] = [OK, FAIL]
    op.start("send the report to Alex")
    assert _wait(lambda: desk.told)
    op._failed.clear()
    desk.scripts["send the report to Alex"] = [{"action": "done", "answer": "ok"}]
    op.start("send the report to Alex")
    assert _wait(lambda: len(desk.told) == 2)
    assert "click “OK”" in desk.brains["send the report to Alex"].goal


# --- 2. a question is not behind a recording ------------------------------------------------------------------------

def test_a_question_is_over_recording_lesson_and_dictation(desk, monkeypatch):  # noqa: F811
    for scene in (isl.DictationScene, isl.TutorScene, isl.TeachScene):
        assert isl.AskScene.priority > scene.priority
    assert isl.AskScene.priority > 90                                 # a meeting being recorded
    assert isl.AskScene.priority < 97                                 # (a file being dragged onto Mint is the user's)
    from mint.tools import meetings
    monkeypatch.setattr(meetings, "phase", lambda: "recording")
    desk.scripts["tidy the drafts"] = [CLICK]
    op.start("tidy the drafts")
    assert _wait(lambda: op.asking())
    _, _, words = _build(isl.AskScene())
    assert "Still recording the meeting" in words


# --- 3. undo never reaches past screen work -----------------------------------------------------------------------

def test_undo_after_screen_work_leaves_older_things_alone(desk, monkeypatch):  # noqa: F811
    done = []
    monkeypatch.setitem(undo._INVERSES, "volume", lambda spec: done.append(spec) or "Volume back.")
    undo.record("volume", "volume 80", {"kind": "volume", "value": 40})
    desk.scripts["tidy the drafts"] = [OK, OK, {"action": "done", "answer": "Tidied."}]
    op.start("tidy the drafts")
    assert _wait(lambda: desk.told)
    said = undo.undo_last()
    assert done == [] and "Can't undo working in" in said and "tidy the drafts" in said
    assert sum(r["kind"] == "screen" for r in undo._load()) == 1


def test_a_run_that_only_looked_leaves_the_journal_alone(desk):  # noqa: F811
    desk.scripts["what is open"] = [{"action": "done", "answer": "Notes."}]
    op.start("what is open")
    assert _wait(lambda: desk.told)
    assert undo._load() == []


# --- 4. the guard card ------------------------------------------------------------------------------------------------

def test_the_guard_card_ignores_mints_own_click(monkeypatch):
    answered = []
    monkeypatch.setattr(guard, "answer", lambda *a: answered.append(a))
    card = guard._GuardCard()
    card.pending, card.ready_at = types.SimpleNamespace(ident="1"), 0.0
    monkeypatch.setattr(isl, "_mints_own_click", lambda: True)
    card._press(True)
    card._press(False)
    assert answered == []
    monkeypatch.setattr(isl, "_mints_own_click", lambda: False)
    card._press(True)
    assert answered == [("1", True, "click")]


def test_a_guard_timeout_is_said_on_screen(monkeypatch):
    for name in ("_card_show", "_card_done", "_audit"):
        monkeypatch.setattr(guard, name, lambda *a: None)
    monkeypatch.setattr(guard, "_from_phone", lambda: False)
    monkeypatch.setattr(guard, "_away", lambda: False)
    monkeypatch.setattr(powerstate, "away", lambda: False)
    assert guard.ask(guard.Danger("delete", "move 3 files to the Trash"), timeout=0.3) is False
    item = outcomes.card()
    assert item["state"] == "unanswered" and "I didn't move 3 files to the Trash" in item["answer"]


# --- 5. a background job's question gets the card -------------------------------------------------------------------

def _asking_job(h, why=""):
    from mint.agents.runtime import Run
    r = Run({"name": "Mint", "runner": "mint"}, "tidy the drafts for Acme")
    r.title, r.status, r.question, r.asking_why = "tidy drafts", "asking", "Delete the old draft?", why
    r.answer = h.loop.create_future()
    h.runs[r.id] = r
    return r


@pytest.mark.parametrize("why, press, got", [("risk", "Yes", "yes"), ("risk", "No", "No, don't do that.")])
def test_a_jobs_question_has_a_card_and_the_click_reaches_it(hub, monkeypatch, why, press, got):  # noqa: F811
    async def go():
        _attach(hub)
        r = _asking_job(hub, why)
        scene = isl.AskScene()
        _, buttons, words = _build(scene)
        assert "Delete the old draft?" in words and "tidy drafts" in words
        scene.ready_at = 0.0
        buttons[press].performClick_(None)
        assert await asyncio.wait_for(r.answer, 2) == got
    run(go())


def test_a_jobs_own_question_is_never_a_yes_button(hub):  # noqa: F811
    async def go():
        _attach(hub)
        _asking_job(hub, "")
        _, buttons, _ = _build(isl.AskScene())
        assert "Yes" not in buttons and "Type an answer" in buttons
    run(go())


def test_an_old_card_never_answers_a_newer_question(hub):  # noqa: F811
    async def go():
        _attach(hub)
        r = _asking_job(hub, "risk")
        (q,) = questions.waiting()
        r.answer = hub.loop.create_future()                       # asked anew since the card was built
        assert q["send"]("yes") == ""
        await asyncio.sleep(0.05)
        assert not r.answer.done()
    run(go())


# --- 6. outcomes stay findable -------------------------------------------------------------------------------------

def test_a_finished_and_a_stopped_run_leave_a_card_and_a_row(desk):  # noqa: F811
    desk.scripts["tidy the drafts"] = [{"action": "done", "answer": "Tidied 3 drafts."}]
    op.start("tidy the drafts")
    assert _wait(lambda: desk.told)
    assert outcomes.card()["answer"] == "Tidied 3 drafts."
    _, buttons, words = _build(isl.ResultScene())
    assert "Done" in words and "Tidied 3 drafts." in words and "Close" in buttons
    gate = threading.Event()
    _hold(desk, "open the report", gate, [OK])
    op.start("open the report")
    op.stop()
    gate.set()
    assert _wait(lambda: outcomes.recent()[0]["state"] == "stopped")
    assert [r["state"] for r in outcomes.recent()] == ["stopped", "done"]


def test_no_card_when_the_user_was_looking_but_it_is_listed(desk, monkeypatch):  # noqa: F811
    monkeypatch.setattr(op, "_unwatched", lambda run: False)
    desk.scripts["tidy the drafts"] = [{"action": "done", "answer": "Tidied."}]
    op.start("tidy the drafts")
    assert _wait(lambda: desk.told)
    assert outcomes.card() is None and outcomes.recent()[0]["state"] == "done"


def test_an_expired_question_is_mentioned(desk):  # noqa: F811
    desk.scripts["tidy the drafts"] = [CLICK]
    op.start("tidy the drafts")
    assert _wait(lambda: op.asking())
    op._parked["at"] = time.time() - op.PAUSE_KEEPS - 1
    scene = isl.ResultScene()
    assert _wait(lambda: scene.provide(time.time()) is scene)
    _, buttons, words = _build(scene)
    assert "stopped waiting" in words and "Ask again" in buttons
    assert not op._parked


def test_the_menu_lists_recent_without_the_answer():
    outcomes.add("screen", "done", "send “a very long private message to nobody at all” to Alex", "typed text here")
    (row,) = outcomes.menu_rows()
    assert "private" not in row and "typed text" not in row and row.startswith("Done")


def test_one_ending_is_listed_once():
    outcomes.add("screen", "failed", "tidy the drafts", "No.")
    outcomes.add("screen", "failed", "tidy the drafts", "No.")
    assert len(outcomes.recent()) == 1


def test_a_jobs_end_is_listed(hub):  # noqa: F811
    from mint.agents.runtime import Run
    r = Run({"name": "Mint", "runner": "mint"}, "look up the price")
    r.title, r.status, r.on_end = "price", "done", None
    hub.runs[r.id] = r
    outcomes.on_agent({"kind": "done", "run": r.id, "text": "It is 40."}, hub)
    assert outcomes.card()["answer"] == "It is 40." and outcomes.recent()[0]["title"] == "price"


# --- 7. changing one's mind --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("words", ["send it to Sam instead", "yes", "yes, go ahead and delete"])
def test_a_change_while_it_waits_replans_and_is_never_a_yes(desk, words):  # noqa: F811
    desk.scripts["tidy the drafts"] = [CLICK, {"action": "done", "answer": "Changed."}]
    op.start("tidy the drafts")
    assert _wait(lambda: op.asking())
    brain = desk.brains["tidy the drafts"]
    said = op.change(words)
    assert "PASSED ON" in said
    assert _wait(lambda: any("Changed." in t for t in desk.told)), desk.told
    assert desk.acted == [] and any("not approved" in line for line in brain.lines)
    assert words in brain.goal and not op._paused


def test_a_change_after_which_it_tries_the_same_step_asks_again(desk):  # noqa: F811
    desk.scripts["tidy the drafts"] = [CLICK, CLICK]
    op.start("tidy the drafts")
    assert _wait(lambda: op.asking())
    at = op.asking()[0]["at"]
    op.change("yes")
    assert _wait(lambda: op.asking() and op.asking()[0]["at"] != at)
    assert desk.acted == []


def test_a_correction_to_a_job_reaches_its_screen_part(hub, desk, monkeypatch):  # noqa: F811
    gate = threading.Event()
    _hold(desk, "add milk to the list", gate, [OK, {"action": "done", "answer": "Added."}])
    _job(monkeypatch, [[("operate", {"goal": "add milk to the list"})], "Did it."])

    async def go():
        _attach(hub)
        said = await asyncio.to_thread(background.start, "add milk and then look up the price", "", "milk")
        job = hub.runs[said.split()[1]]
        for _ in range(100):
            if op._run is not None and op._run.state == "running":
                break
            await asyncio.sleep(0.05)
        hub.steer(job.id, "make it oat milk")
        for _ in range(60):
            if "make it oat milk" in op._run.inbox + op._run.changes:
                break
            await asyncio.sleep(0.05)
        assert "make it oat milk" in op._run.inbox + op._run.changes
        gate.set()
        for _ in range(200):
            if not job.active:
                break
            await asyncio.sleep(0.05)
    run(go())


def test_a_correction_while_a_job_waits_for_a_yes_is_not_a_yes(hub, desk, monkeypatch):  # noqa: F811
    desk.scripts["tidy the drafts"] = [CLICK, {"action": "done", "answer": "Changed."}]
    seen = _job(monkeypatch, [[("operate", {"goal": "tidy the drafts"})], "Done it."])

    async def go():
        _attach(hub)
        said = await asyncio.to_thread(background.start, "tidy the drafts and report back", "", "tidy")
        job = hub.runs[said.split()[1]]
        for _ in range(100):
            if job.status == "asking":
                break
            await asyncio.sleep(0.05)
        assert job.asking_why == "risk"
        hub.steer(job.id, "yes keep them, only rename")
        for _ in range(200):
            if not job.active:
                break
            await asyncio.sleep(0.05)
        assert desk.acted == [] and any("Changed." in str(m.get("content")) for m in seen[-1])
    run(go())


# --- 8. one visible Stop ------------------------------------------------------------------------------------------

def test_the_menu_has_stop_only_while_something_runs():
    from mint.ui import menubar
    fired, work = [], {"running": False, "asks": False, "recent": []}
    item = menubar.MenuBarItem({"stop": lambda: fired.append(1)}, work=lambda: work)
    item.loaded, item.state = True, "awake"

    def rows():
        menu = AppKit.NSMenu.alloc().init()
        item.fill(menu)
        return [str(menu.itemAtIndex_(i).title()) for i in range(menu.numberOfItems())]
    assert menubar.STOP not in rows()
    work["running"] = True
    assert menubar.STOP in rows()
    item.perform("stop")
    assert fired == [1]
    work["running"], item.state = False, "speaking"
    assert menubar.STOP in rows()
    work["recent"] = ["Done · tidy the drafts"]
    assert "Recent" in rows()


def test_running_covers_screen_work_and_jobs(hub, desk):  # noqa: F811
    assert not outcomes.running()
    gate = threading.Event()
    _hold(desk, "open the report", gate)
    op.start("open the report")
    assert outcomes.running()
    gate.set()
    assert _wait(lambda: desk.told)
    assert _wait(lambda: not outcomes.running())
    from mint.agents.runtime import Run
    r = Run({"name": "Mint", "runner": "mint"}, "look up the price")
    r.status = "working"
    hub.runs[r.id] = r
    assert outcomes.running()


def test_the_menus_stop_ends_jobs_as_well_as_speech(hub, monkeypatch):  # noqa: F811
    from mint.app import main
    did = []
    monkeypatch.setattr(hub, "cancel", lambda ref: did.append(ref))

    async def stop_everything(source):
        did.append(source)
    run(main.stop_all(types.SimpleNamespace(stop_everything=stop_everything)))
    assert did == ["all", "menu"]


# --- 9. failure words -----------------------------------------------------------------------------------------------

def _errors():
    from mint.agents import claude_plan, codex_plan
    return [KeyError("x"), RuntimeError("{'error': 400}"), ValueError("Traceback"),
            claude_plan.ClaudeError("Mint's Claude needs signing in again: {..}", "auth"),
            claude_plan.ClaudeError("usage limit reached {..}", "limit"),
            codex_plan.CodexError("403 plan", "plan"), TimeoutError("x")]


@pytest.mark.parametrize("error", _errors(), ids=lambda e: f"{type(e).__name__}-{getattr(e, 'kind', '')}")
def test_no_raw_error_reaches_the_user(error):
    said = op._plain_error(error)
    assert "{" not in said and "Error" not in said and "Traceback" not in said and "403" not in said
    if getattr(error, "kind", "") == "auth":
        assert "Claude" in said and "sign in" in said
    if getattr(error, "kind", "") == "limit":
        assert "limit" in said


def test_a_stuck_run_never_shows_the_models_thought(desk, monkeypatch):  # noqa: F811
    monkeypatch.setattr(op, "act", lambda a, shot: "NOT DONE: nothing there")
    desk.scripts["tidy the drafts"] = [dict(OK, thought="I wonder about the blue blob")] * 5
    op.start("tidy the drafts")
    assert _wait(lambda: desk.told)
    answer = op._run.answer
    assert "blob" not in answer and "stuck on one step" in answer and "carry on" in answer


# --- 10. answer without voice ----------------------------------------------------------------------------------

def test_a_typed_answer_counts_and_only_a_plain_yes_approves(desk):  # noqa: F811
    from mint.ui import answer_window
    desk.scripts["tidy the drafts"] = [CLICK, CLICK]
    op.start("tidy the drafts")
    assert _wait(lambda: op.asking())
    (q,) = questions.waiting()
    window = answer_window.build(q)
    window.field.setStringValue_("")
    window.submit()
    assert op.asking() and desk.acted == []                  # an empty Return is never a yes
    window.field.setStringValue_("yes")
    window.submit()
    assert _wait(lambda: desk.acted)


def test_the_card_says_when_the_wake_phrase_is_needed(desk, monkeypatch):  # noqa: F811
    desk.scripts["tidy the drafts"] = [CLICK]
    op.start("tidy the drafts")
    assert _wait(lambda: op.asking())
    monkeypatch.setattr(isl, "_hearing", lambda: "asleep")
    _, buttons, words = _build(isl.AskScene())
    assert "Hey Mint" in words and "Type an answer" in buttons
    monkeypatch.setattr(isl, "_hearing", lambda: "off")
    assert "microphone is off" in _build(isl.AskScene())[2]


# --- 11. no answer is no -------------------------------------------------------------------------------------------

def test_no_answer_to_a_job_is_not_a_licence_to_guess(hub, monkeypatch):  # noqa: F811
    from mint.agents import runtime
    monkeypatch.setattr(runtime, "ANSWER_TIMEOUT", 0.2)
    monkeypatch.setattr(powerstate, "away", lambda: False)

    async def go():
        _attach(hub)
        r = runtime.Run({"name": "Mint", "runner": "mint"}, "clear out old drafts")
        hub.runs[r.id] = r
        said = await hub.ask(r, "Delete them all?")
        assert said.startswith("(no answer") and "assumption" not in said
        assert all(w in said for w in ("send", "delete", "buy"))
    run(go())


# --- 12. sleep and lock don't use up the question -------------------------------------------------------------------

def test_time_away_does_not_count(desk, monkeypatch):  # noqa: F811
    clock = [0.0]
    monkeypatch.setattr(powerstate, "away_time", lambda: clock[0])
    desk.scripts["tidy the drafts"] = [CLICK]
    op.start("tidy the drafts")
    assert _wait(lambda: op.asking())
    op._parked["at"] -= 3600
    clock[0] = 3600.0
    assert op.asking() and op._waiting_parked()


def test_away_time_adds_up(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(powerstate, "time", types.SimpleNamespace(time=lambda: now[0], monotonic=time.monotonic))
    monkeypatch.setattr(powerstate, "_state", {"asleep": False, "locked": False, "until": 1e12, "gen": 0,
                                                "stamp": 0, "lpm": False, "lpm_until": 0})
    monkeypatch.setattr(powerstate, "_wake_fns", [])
    powerstate._notice(locked=True, trust=1e12)
    now[0] += 50
    assert powerstate.away_time() == 50
    powerstate._notice(locked=False, trust=1e12)
    now[0] += 50
    assert powerstate.away_time() == 50


def test_a_job_question_waits_out_a_locked_screen(hub, monkeypatch):  # noqa: F811
    from mint.agents import runtime
    monkeypatch.setattr(runtime, "ANSWER_TIMEOUT", 0.2)
    locked = [True]
    monkeypatch.setattr(powerstate, "away", lambda: locked[0])

    async def go():
        _attach(hub)
        r = runtime.Run({"name": "Mint", "runner": "mint"}, "clear out old drafts")
        hub.runs[r.id] = r
        task = asyncio.create_task(hub.ask(r, "Which one?"))
        await asyncio.sleep(0.8)
        assert not task.done()
        locked[0] = False
        assert (await asyncio.wait_for(task, 3)).startswith("(no answer")
    run(go())


# --- 13. the end of setup ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("key, mic, title", [(False, "allowed", "Almost ready"), (True, "denied", "Almost ready"),
                                             (True, "allowed", "You're all set")])
def test_setup_says_what_is_still_off(monkeypatch, tmp_path, key, mic, title):
    from mint.core import prefs
    from mint.ui import onboarding
    AppKit.NSApplication.sharedApplication()
    monkeypatch.setattr(prefs, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(prefs, "_values", {})
    monkeypatch.setattr(onboarding.Onboarding, "_has_key", staticmethod(lambda: key))
    monkeypatch.setattr(onboarding.Onboarding, "_status",
                        lambda self, kind: mic if kind == "microphone" else "allowed")
    monkeypatch.setattr(onboarding.AppHelper, "callLater", lambda *a: None)
    o = onboarding.Onboarding()
    words = []

    def walk(v):
        if isinstance(v, AppKit.NSTextField):
            words.append(str(v.stringValue()))
        for sub in v.subviews():
            walk(sub)
    view = onboarding._OnbFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, onboarding.W, onboarding.H))
    view.setWantsLayer_(True)
    o._page_done(view)                                     # built on its own: no window, nothing on screen
    walk(view)
    said = " | ".join(words)
    assert title in said
    assert ("Gemini key" in said) == (not key) and ("Microphone" in said) == (mic != "allowed")


# --- 14. motion and cost -----------------------------------------------------------------------------------------

def test_a_waiting_card_is_drawn_slowly_after_a_moment():
    island = isl.Island()
    island.shown, island.opened = True, 100.0
    island.scene = isl.AskScene()
    assert island.pace(101.0, inside=False) == isl.gfx.FAST
    assert island.pace(104.0, inside=False) >= 0.1
    assert island.pace(104.0, inside=True) == isl.gfx.FAST
    island.scene = isl.OperatorScene()
    assert island.pace(104.0, inside=False) == isl.gfx.FAST


def test_reduce_motion_stills_the_island(monkeypatch):
    from mint.ui import kinetics
    view = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 40, 40))
    view.setWantsLayer_(True)
    for reduced, animated in ((True, False), (False, True)):
        monkeypatch.setattr(kinetics, "reduce_motion", lambda r=reduced: r)
        assert bool(isl.Scene.dot(view, 0, 0, 8, isl.RED, blink=True).animationKeys()) is animated
        assert bool(isl.Scene.spinner(view, 0, 0).animationKeys()) is animated
