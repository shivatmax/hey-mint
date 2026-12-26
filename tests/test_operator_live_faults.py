# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Faults seen only when the screen operator worked in real apps (22 Dec): lines typed from behind ran together, a
yes to switching desktops was not used by the next step, the wrong Calculator buttons were pressed, and an app the
request never named was asked about. Every system call is faked."""
import types

import pytest

from mint.app import control
from mint.screen import axkit, effect, hands
from mint.screen import operator as op

from test_hands import _no_app_data, world  # noqa: F401
from test_screen_operator import _shot, rig  # noqa: F401


def _typing(monkeypatch, role):
    put = []
    monkeypatch.setattr(hands, "password_focused", lambda pid=None: False)
    monkeypatch.setattr(axkit, "focused_element", lambda pid=None: "field")
    monkeypatch.setattr(axkit, "attr", lambda el, name: role if name == "AXRole" else "")
    monkeypatch.setattr(effect, "ax_insert", lambda el, text, at="caret": put.append((text, at)) or
                        ("complete", len(text), ""))
    return put


def _in_app(pid):
    make = op.Run

    def run(*a, **k):
        r = make(*a, **k)
        r.target_pid = pid
        return r
    return run


# --- Return, with the app on another desktop --------------------------------------------------------------------

def test_a_line_typed_from_another_desktop_ends_with_a_line_break(world, monkeypatch):  # noqa: F811
    world.on_space = False
    put = _typing(monkeypatch, "AXTextArea")
    done = hands.type_text("milk", pid=200, enter=True)
    assert done.done and put == [("milk", "caret"), ("\n", "caret")]
    assert "new line" in done.detail and "not sent" in done.detail       # a chat's Return would have sent it
    assert world.front == 100


def test_return_that_could_not_be_pressed_in_a_one_line_field_is_not_done(world, monkeypatch):  # noqa: F811
    world.on_space = False
    put = _typing(monkeypatch, "AXTextField")
    done = hands.type_text("milk", pid=200, enter=True)
    assert not done.done and put == [("milk", "caret")]
    assert done.detail.startswith("typed, but Return was not pressed")      # not typed again, only Return is left


def test_the_steps_after_an_unpressed_return_are_not_done(world, monkeypatch):  # noqa: F811
    world.on_space = False
    _typing(monkeypatch, "AXTextField")
    shot = _shot(elements=[])
    shot.pid, shot.no_window = 200, False
    said = op._act_steps({"steps": [{"action": "type", "text": "milk", "enter": True}, {"action": "type", "text": "eggs"}]},
                         shot, op.Run("a list"), control.generation())
    assert said.startswith("NOT ALL DONE") and "1 not done" in said


# --- a yes to switching desktops --------------------------------------------------------------------------------

def test_a_yes_to_switching_desktops_covers_the_next_step_that_needs_the_front(world, monkeypatch):  # noqa: F811
    world.on_space = False
    monkeypatch.setattr(op, "_run", op.Run("x"))
    monkeypatch.setattr(op, "_space_ok", [op.time.monotonic()])
    with hands.Front(200) as front:
        assert front.ok
    assert world.front == 200                       # and it stays there: not back and forth between desktops


def test_another_apps_request_never_uses_the_users_own_yes(world, monkeypatch):  # noqa: F811
    world.on_space = False
    run = op.Run("x")
    run.source = "Claude"
    monkeypatch.setattr(op, "_run", run)
    monkeypatch.setattr(op, "_space_ok", [op.time.monotonic()])
    with hands.Front(200) as front:
        assert not front.ok and front.away
    run.apps_ok.add(op._SPACE)
    with hands.Front(200) as front:
        assert front.ok


def test_told_twice_that_it_needs_the_front_the_user_is_asked(rig, monkeypatch):  # noqa: F811
    monkeypatch.setattr(op, "_out_of_reach", lambda pid: False)
    front = hands.Front(200)
    front.away = True

    def act(a, shot):
        raise ValueError(front.why("for the keys"))
    monkeypatch.setattr(op, "act", act)
    monkeypatch.setattr(op, "Run", _in_app(200))
    r, _done, _ = rig([{"action": "key", "keys": "return"}, {"action": "key", "keys": "tab"},
                       {"action": "key", "keys": "down"}])
    assert r.state == "needs_user" and r.parked == "space" and "front" in r.answer
    assert len(r.steps) == 2


# --- an app the request never named -----------------------------------------------------------------------------

def test_the_app_that_just_happens_to_be_in_front_is_not_asked_about(rig, monkeypatch):  # noqa: F811
    monkeypatch.setattr(op, "_out_of_reach", lambda pid: pid == 55)
    monkeypatch.setattr(op, "Run", _in_app(55))
    monkeypatch.setattr(op, "_named_app", lambda goal="": None)
    monkeypatch.setattr(hands, "front_pid", lambda: 55)
    r, _done, _ = rig([{"action": "done", "answer": "Added."}], goal="In Reminders, add milk")
    assert r.state == "done"
    monkeypatch.setattr(op, "_named_app", lambda goal="": 55)           # named: asked as before
    r, _done, _ = rig([{"action": "done", "answer": "Added."}], goal="In Python, add milk")
    assert r.state == "needs_user" and r.parked == "space"


# --- the control its name says ----------------------------------------------------------------------------------

KEYS = [(4, "button", "9", (10, 10), {"label": "9"}), (5, "button", "3", (20, 10), {"label": "3"}),
        (6, "button", "Delete all", (30, 10), {"label": "Delete all"}), (7, "button", "", (40, 10), {}),
        (8, "button", "OK", (50, 10), {"label": "OK"}), (9, "button", "OK", (60, 10), {"label": "OK"}),
        (10, "field", "Search", (70, 10), {"label": "Search", "value": "milk"})]


@pytest.mark.parametrize("element, label, expected", [
    (4, "3", 5),                         # the number is off, the name is on one control only: that one
    (5, "3", 5), (5, None, 5), (7, "gear", 7),
    (10, "the search box", 10), (10, "milk", 10),
    (4, "OK", None),                     # on two controls: which one is not known
    (4, "7", None),                      # on none
    (6, "Delete", 6),
])
def test_a_click_that_names_its_control_never_hits_another(element, label, expected):
    a = {"action": "click", "element": element, **({"label": label} if label is not None else {})}
    problem = op._by_name(a, _shot(elements=KEYS))
    if expected is None:
        assert problem and "9" in problem                              # says what that number really is
    else:
        assert not problem and int(a["element"]) == expected


def test_nothing_of_a_batch_is_done_when_one_name_is_wrong(rig, monkeypatch):  # noqa: F811
    monkeypatch.setattr(op, "capture", lambda display=None, desktop_only=False, **k: _shot(elements=KEYS))
    r, done, _ = rig([{"action": "steps", "steps": [{"action": "click", "element": 5, "label": "3"},
                                                    {"action": "click", "element": 4, "label": "7"}]},
                      {"action": "steps", "steps": [{"action": "click", "element": 4, "label": "3"}]},
                      {"action": "done", "answer": "ok"}, {"action": "done", "answer": "ok"}])
    assert [a["action"] for a in done] == ["invalid", "click"] and done[1]["element"] == 5
    assert "“9”, not “7”" in done[0]["reason"]


def test_the_prompt_says_a_click_can_name_its_control():
    assert '"label"' in op.SYSTEM


# --- the bench and the user's own reports ------------------------------------------------------------------------

def test_reports_of_test_runs_stay_out_of_the_users_folder():
    from pathlib import Path
    folder = op._report_folder(types.SimpleNamespace(folder=None, goal="x"))
    assert folder is not None and not str(folder).startswith(str(Path.home() / "Documents"))


# --- what a half-done batch leaves, and numbers ------------------------------------------------------------------

def test_a_batch_that_stopped_half_way_is_not_done_without_a_look(rig, monkeypatch):  # noqa: F811
    """22 Dec: a reminder's title was typed, Return refused, and the next turn said "Added"."""
    half = ("NOT ALL DONE: 1. click: clicked “Add Reminder” | 2. type: NOT DONE: typed, but Return was not pressed | "
            "(stopped there; 1 not done)")
    monkeypatch.setattr(op, "_act_steps", lambda *a: half)
    batch = {"action": "steps", "steps": [{"action": "click", "element": 2}, {"action": "type", "text": "x"}]}
    r, _done, brain = rig([batch, {"action": "done", "answer": "Added it."}, {"action": "fail", "reason": "not saved"}])
    assert r.state == "failed" and r.asked_to_check


def test_a_batch_whose_first_step_failed_changed_nothing(rig, monkeypatch):  # noqa: F811
    monkeypatch.setattr(op, "_act_steps", lambda *a: "NOT ALL DONE: 1. click: NOT DONE: no such control | (stopped there; "
                                                     "1 not done)")
    batch = {"action": "steps", "steps": [{"action": "click", "element": 2}, {"action": "type", "text": "x"}]}
    r, _done, _ = rig([batch, {"action": "done", "answer": "It was there already."}])
    assert r.state == "done" and not r.asked_to_check


@pytest.mark.parametrize("asked, shown, found", [("1702", "1,702", True), ("1,702", "1702", True),
                                                 ("37", "1,370", False), ("1702", "17 02", False),
                                                 ("1234567", "1,234,567.50", True), ("12", "1,2", False)])
def test_a_number_is_found_however_its_thousands_are_written(monkeypatch, asked, shown, found):
    shot = _shot()
    shot.inv = {"elements": [{"label": "Result", "value": shown}]}
    monkeypatch.setattr(op, "_read_picture", lambda s: [])
    assert op._verify({"text": asked}, shot).startswith("CHECKED: yes" if found else "CHECKED: no")


def test_the_hint_about_a_click_from_behind_is_said_once_for_a_batch(monkeypatch):
    monkeypatch.setattr(op, "act", lambda a, shot: hands.Result(
        hands.ACCESSIBILITY, hands.UNVERIFIABLE, hands.FROM_BEHIND).words("clicked “3”"))
    monkeypatch.setattr(op.time, "sleep", lambda s: None)
    said = op._act_steps({"steps": [{"action": "click", "element": n} for n in range(4)]}, _shot(), op.Run("x"),
                         control.generation())
    assert said.count("do it once more") == 1 and said.count("clicked") == 4
