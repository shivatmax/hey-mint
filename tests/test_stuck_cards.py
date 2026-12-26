# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The island's cards for screen work that can't go on by itself ("Needs you", "Couldn't finish") and the Stop on
the working capsule. No real screen, pointer or brain: the runs are made with a fake brain, the cards are built into
a view that is never shown."""
import sys
import time
import types

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="AppKit")

AppKit = pytest.importorskip("AppKit")

from mint.app import control  # noqa: E402
from mint.screen import operator as op  # noqa: E402
from mint.ui import island as isl  # noqa: E402


class Brain:
    name = "fake"

    def __init__(self, *actions):
        self.actions, self.said, self.closed = list(actions), [], False

    def decide(self, shot, note):
        return self.actions.pop(0) if self.actions else {"action": "done", "answer": "ok"}

    def record(self, line):
        self.said.append(line)

    def close(self):
        self.closed = True


def _clear():
    op._parked.clear()
    op._parked_before.clear()
    op._queue.clear()
    op._paused.clear()
    op._failed.clear()
    op._run = None


@pytest.fixture
def world(monkeypatch):
    from PIL import Image

    def capture(*a, **k):
        shot = op.Shot(1, Image.new("RGB", (640, 400), (200, 200, 200)), (0.0, 0.0), 1.0, (640, 400), 0,
                       "Finder", "Done")
        shot.pid, shot.elements = 4242, [(1, "button", "Delete", (10, 10), {})]
        return shot
    launched, told = [], []
    monkeypatch.setattr(op, "capture", capture)
    monkeypatch.setattr(op, "read_elements", lambda shot, **k: None)
    monkeypatch.setattr(op, "_brains", lambda: [])
    monkeypatch.setattr(op, "_cue", lambda state: None)
    monkeypatch.setattr(op, "_write_report", lambda run: None)
    monkeypatch.setattr(op, "_forget_job", lambda run: None)
    monkeypatch.setattr(op, "_first_target", lambda goal: None)
    monkeypatch.setattr(op, "_app_name", lambda pid: "Notes")
    monkeypatch.setattr(op, "_launch", lambda run, brain=None: launched.append((run, brain)))
    monkeypatch.setattr("mint.tools.work._notify_mint", lambda text: None)
    monkeypatch.setattr(isl, "_notify_mint", told.append)
    monkeypatch.setattr(isl, "_later", lambda fn: fn())
    _clear()

    def pause(goal="tidy the notes", action=None, on_end=None):
        brain = Brain(action or {"action": "click", "element": 1, "thought": "press it"})
        monkeypatch.setattr(op, "_brain", lambda goal: brain)
        run = op.Run(goal, on_end=on_end)
        op._loop(run)
        return run, brain
    yield types.SimpleNamespace(pause=pause, launched=launched, told=told)
    _clear()
    control.resume()


ASK = {"action": "ask", "question": "Which folder?"}


def _failed_run(goal="book a table", on_end=None):
    run = op.Run(goal, on_end=on_end)
    run.state, run.answer = "failed", "The page would not load."
    op._finish(run)
    return run


# --- the operator's side ----------------------------------------------------------------------------------------

def test_the_question_waiting_is_listed_without_the_voice_boilerplate(world):
    run, _ = world.pause()
    (ask,) = op.asking()
    assert ask["run"] is run and ask["why"] == "risk"
    assert "Delete" in ask["question"] and "Say yes" not in ask["question"]


def test_a_jobs_question_is_not_listed_a_second_time(world):
    world.pause(on_end=lambda r: None)
    assert op.asking() == []


def test_an_expired_question_is_not_listed(world):
    _, brain = world.pause()
    op._parked["at"] = time.time() - op.PAUSE_KEEPS - 1
    assert op.asking() == [] and not brain.closed          # looking never closes anything


def test_a_click_answers_that_run_only(world):
    first, brain1 = world.pause("same words")
    second, brain2 = world.pause("same words")
    older = next(a for a in op.asking() if a["run"] is first)
    assert op.click_answer(first, older["at"], "yes")
    assert world.launched == [(first, brain1)] and first.approved_step is not None
    assert second.state == "needs_user" and [a["run"] for a in op.asking()] == [second]


def test_a_click_on_a_question_that_moved_on_does_nothing(world):
    run, _ = world.pause()
    (ask,) = op.asking()
    assert op.click_answer(run, ask["at"] - 5, "yes") == ""
    assert world.launched == [] and run.state == "needs_user"


def test_a_click_after_an_earlier_stop_still_goes_on(world):
    run, _ = world.pause()
    control.stop()
    assert op.click_answer(run, op.asking()[0]["at"], "yes")
    assert not control.stopped()


def test_no_to_bringing_an_app_forward_stops_that_run(world, monkeypatch):
    monkeypatch.setattr(op, "_out_of_reach", lambda pid: True)
    run, brain = world.pause()
    (ask,) = op.asking()
    assert ask["why"] == "space"
    op.click_answer(run, ask["at"], "No, don't do that.")
    assert run.state == "stopped" and brain.closed and not world.launched and op.asking() == []


def test_an_answer_while_another_run_is_on_waits_its_turn(world):
    run, _ = world.pause()
    op._run = op.Run("something else")
    assert "in line" in op.click_answer(run, op.asking()[0]["at"], "yes")
    assert [q["run"] for q in op._queue] == [run] and not world.launched and op.asking() == []


def test_only_the_users_own_failures_are_kept(world):
    _failed_run(on_end=lambda r: None)
    assert op.failed_card() == {}
    run = _failed_run()
    assert op.failed_card()["run"] is run


def test_try_again_starts_the_same_request_once(world, monkeypatch):
    monkeypatch.setattr("mint.tools.fastinput.has_accessibility", lambda: True)
    monkeypatch.setattr("mint.app.job_store.begin", lambda *a: None)
    run = _failed_run()
    run.changes = ["for two"]
    assert op.retry(run)
    assert op.retry(run) == ""                              # a second click
    (again, _), = world.launched
    assert again is not run and again.goal == run.goal and again.inbox == ["for two"]
    assert op.failed_card() == {}


def test_try_again_that_cannot_start_says_why_on_the_card(world, monkeypatch):
    monkeypatch.setattr("mint.tools.fastinput.has_accessibility", lambda: False)
    run = _failed_run()
    op.retry(run)
    assert not world.launched and "Accessibility" in op.failed_card()["run"].answer


def test_couldnt_finish_leaves_after_a_while_once_seen(world, monkeypatch):
    run = _failed_run()
    clock = [time.time() + 300]                              # not seen yet: still there
    monkeypatch.setattr(op.time, "time", lambda: clock[0])
    assert op.failed_card()
    op.failed_seen(run)
    clock[0] += op.FAILED_SHOWS - 1
    assert op.failed_card()
    clock[0] += 2
    assert op.failed_card() == {}


def test_stop_takes_the_old_failure_down(world):
    _failed_run()
    op.stop()
    assert op.failed_card() == {}


# --- the cards --------------------------------------------------------------------------------------------------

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


@pytest.fixture
def clock(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(isl, "time", types.SimpleNamespace(monotonic=lambda: now[0], time=time.time,
                                                           strftime=time.strftime))
    return now


def test_needs_you_shows_the_question_with_yes_and_no(world, clock, monkeypatch):
    spoken = []
    monkeypatch.setattr(isl, "_announce", spoken.append)
    world.pause()
    scene = isl.AskScene()
    _, buttons, words = _build(scene)
    assert set(buttons) == {"Yes", "No", "Close", "Type an answer"}
    assert "Needs you" in words and "Delete" in words and "tidy the notes" in words
    assert all(str(b.accessibilityLabel()) for b in buttons.values())
    _build(scene)
    assert len(spoken) == 1 and spoken[0].startswith("Needs you.")


def test_a_question_that_is_not_an_approval_has_no_yes(world, clock):
    world.pause(action=ASK)
    _, buttons, words = _build(isl.AskScene())
    assert set(buttons) == {"Close", "Type an answer"} and "Which folder?" in words and "voice" in words


def test_yes_waits_a_moment_and_then_counts(world, clock):
    run, _ = world.pause()
    scene = isl.AskScene()
    _, buttons, _ = _build(scene)
    buttons["Yes"].performClick_(None)
    assert not world.launched
    clock[0] += isl.APPROVE_SETTLE + 0.3
    buttons["Yes"].performClick_(None)
    buttons["Yes"].performClick_(None)
    assert [r for r, _ in world.launched] == [run] and len(world.told) == 1
    assert scene.provide(time.time()) is None


def test_no_counts_at_once(world, clock):
    run, brain = world.pause()
    _, buttons, _ = _build(isl.AskScene())
    buttons["No"].performClick_(None)
    assert [r for r, _ in world.launched] == [run] and run.approved_step is None
    assert any("No" in line for line in brain.said)


def test_close_hides_it_and_answers_nothing(world, clock):
    first, _ = world.pause("first")
    second, _ = world.pause("second")
    scene = isl.AskScene()
    _, buttons, words = _build(scene)
    assert "second" in words and "1 more waiting" in words
    buttons["Close"].performClick_(None)
    _, _, words = _build(scene)
    assert "first" in words and not world.launched and second.state == "needs_user"


def test_a_click_mint_made_itself_is_no_answer(world, clock, monkeypatch):
    world.pause()
    monkeypatch.setattr(isl, "_mints_own_click", lambda: True)
    _, buttons, _ = _build(isl.AskScene())
    clock[0] += 5
    for button in buttons.values():
        button.performClick_(None)
    assert not world.launched and len(op.asking()) == 1


def test_no_yes_to_words_that_are_not_all_shown(world, clock, monkeypatch):
    world.pause()
    monkeypatch.setattr(isl.AskScene, "MOST", 20)
    _, buttons, words = _build(isl.AskScene())
    assert "Yes" not in buttons and "Too long" in words


def test_couldnt_finish_has_try_again_and_close(world, monkeypatch):
    spoken = []
    monkeypatch.setattr(isl, "_announce", spoken.append)
    _failed_run()
    scene = isl.FailedScene()
    _, buttons, words = _build(scene)
    assert set(buttons) == {"Try again", "Close"} and "The page would not load." in words
    assert spoken == ["Couldn't finish. The page would not load."]
    assert op._failed["seen"]
    buttons["Close"].performClick_(None)
    assert scene.provide(time.time()) is None


def test_the_capsule_has_stop_and_says_how_many_wait(world, monkeypatch):
    run = op.Run("book a table")
    op._run = run
    op._queue.append({"run": op.Run("next"), "generation": 0, "parked": None, "answer": ""})
    stopped = []
    monkeypatch.setattr(op, "stop", lambda: stopped.append(True) or "Stopping.")
    scene = isl.OperatorScene()
    view, buttons, words = _build(scene)
    assert "1 waiting" in words
    (halt,) = [b for b in view.subviews() if isinstance(b, AppKit.NSButton)]
    assert str(halt.accessibilityLabel()) == "Stop the screen work"
    halt.performClick_(None)
    assert stopped and "Stop" in world.told[0]
    op._queue.clear()
    assert scene.provide(time.time()) and scene.signature() == "operator"


def test_the_guard_cards_yes_waits_a_moment_too(monkeypatch):
    from mint.core import guard
    answered = []
    monkeypatch.setattr(guard, "answer", lambda ident, yes, how: answered.append(yes))
    card = guard._GuardCard.__new__(guard._GuardCard)
    card.pending = types.SimpleNamespace(ident="x")
    card.ready_at = time.monotonic() + 60
    card._press(True)
    assert answered == []
    card._press(False)
    card.ready_at = 0.0
    card._press(True)
    assert answered == [False, True]


def test_a_pause_and_a_failure_wake_the_resting_island(world, monkeypatch):
    poked = []
    monkeypatch.setattr(op.nudge, "poke", lambda: poked.append(True))
    world.pause()
    assert poked
    poked.clear()
    _failed_run()
    assert poked
