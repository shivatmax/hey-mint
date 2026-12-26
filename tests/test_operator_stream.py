# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Steps run while the model is still writing them (operator._Live). The real loop and ClaudeBrain; the screen, the
hands and the Claude session are fakes that write a reply in pieces and note what had run at each piece. What is
checked: every guard still comes before its step, nothing runs twice, and what ran is told as it was."""
import json
import sys
import threading
from contextlib import nullcontext
from pathlib import Path

import pytest

from mint.agents import claude_plan
from mint.app import control
from mint.core import llm, prefs
from mint.screen import hands
from mint.screen import operator as op

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
import operator_speed  # noqa: E402

LABELS = [(1, "button", "Name"), (2, "button", "City"), (3, "button", "Delete"), (4, "button", "OK")]


def click(element, label=None, **more):
    return {"action": "click", "element": element, **({"label": label} if label else {}), **more}


def typed(text, **more):
    return {"action": "type", "text": text, **more}


def batch(*steps, **more):
    head = {"thought": "fill it", "action": "steps", "risky": False, **more}
    return json.dumps({**head, "steps": list(steps)})


DONE = json.dumps({"action": "done", "answer": "ok"})


class Session:
    """Replies are strings, or (string, what happens) with what happens = "break" (the CLI dies half way) or
    "restart" (written again from the start)."""
    model = "fake"

    def __init__(self, world):
        self.w = world

    def alive(self):
        return True

    def close(self):
        pass

    def ask(self, content, timeout, on_text=None):
        w = self.w
        w.prompts.append(content[-1]["text"] if isinstance(content, list) else content)
        reply = w.replies.pop(0) if w.replies else DONE
        how = ""
        if isinstance(reply, tuple):
            reply, how = reply
        sent = reply
        if isinstance(how, list):                  # streamed `reply`, then the result says something else
            sent, reply, how = reply, how[0], ""
        if how.startswith("break"):
            sent = reply[:reply.index(how[len("break:"):])]
        if on_text is not None:
            if how == "restart":
                for c in reply[:len(reply) // 2]:
                    on_text(c)
                on_text(None)
            for c in sent:                          # a character at a time: every split there is
                on_text(c)
                if w.during:
                    w.during(sent, w)
        w.at_reply_end.append(len(w.acted))
        if how.startswith("break"):
            raise claude_plan.ClaudeError("Claude Code stopped (unreachable)", "gone")
        return reply


class World:
    def __init__(self, monkeypatch):
        self.replies, self.prompts, self.acted, self.at_reply_end = [], [], [], []
        self.during = None
        self.fails = set()                          # texts / labels that can't be done
        self.stop = False
        patch = monkeypatch.setattr
        patch(op, "capture", lambda *a, **k: self.shot())
        patch(op, "read_elements", lambda shot, **k: None)
        patch(op, "act", self.act)
        patch(op, "SETTLE", 0)
        patch(op, "CALM_GAP", 0)
        patch(op, "_brains", lambda: [])
        patch(op, "_brain", lambda goal: op.ClaudeBrain(goal))
        patch(op, "_stay_here", lambda brain, run: brain)
        patch(op, "_my_turn", lambda kind: nullcontext())
        for name in ("_trace", "_journal", "_remember_run", "_write_report", "_follow"):
            patch(op, name, lambda *a, **k: None)
        patch(claude_plan, "seeing_session", lambda *a, **k: Session(self))
        patch(control, "stopped", lambda: self.stop)
        patch(control, "generation", lambda: 1)
        patch(llm, "think", lambda *a, **k: {"irreversible": False})
        patch(hands, "front_pid", lambda: 4242)
        patch(hands, "reset", lambda: None)
        patch(hands, "new_step", lambda pid: None)
        patch(hands, "needs_front", lambda pid: None)
        hands._unseen_at.clear()
        for held in (op._paused, op._parked, op._parked_before, op._queue):
            held.clear()

    def shot(self):
        from PIL import Image
        shot = op.Shot(1, Image.new("RGB", (400, 300), (10 * len(self.acted) % 250, 9, 9)), (0.0, 0.0), 1.0,
                       (400, 300), 0, "Acme", "Form")
        shot.pid = 4242
        shot.elements = [(n, role, label, (50, 30 * n), {"role": role, "label": label, "box": (40, 30 * n - 8, 20, 16)})
                         for n, role, label in LABELS]
        return shot

    def act(self, a, shot):
        what = f"{a['action']}:{a.get('text') or a.get('element') or a.get('keys') or ''}"
        if str(a.get("text") or a.get("element")) in self.fails:
            raise ValueError("it wouldn't")
        self.acted.append(what)
        return f"did {what}"

    def run(self, *replies, goal="do the thing", run=None):
        self.replies = list(replies)
        run = run or op.Run(goal)
        op._loop(run)
        return run


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch)


GOOD = batch(click(1, "Name"), typed("Alex"), click(2, "City"), typed("Pune"))
ALL = ["click:1", "type:Alex", "click:2", "type:Pune"]


def test_steps_run_while_the_reply_is_written(world):
    seen = []
    world.during = lambda sent, w: seen.append(len(w.acted))
    r = world.run(GOOD)
    assert world.acted == ALL and r.state == "done"
    first = GOOD.index("}", GOOD.index('"steps"'))
    assert seen[first - 1] == 0 and seen[first] == 1            # the moment its object closes, not before
    assert world.at_reply_end[0] == 4


def test_the_switch_turns_it_off(world, monkeypatch):
    get = prefs.get
    monkeypatch.setattr(prefs, "get", lambda key: False if key == "operator_stream" else get(key))
    world.run(GOOD)
    assert world.acted == ALL and world.at_reply_end[0] == 0


@pytest.mark.parametrize("reply", [
    json.dumps({"action": "steps", "steps": [click(1), typed("Alex")]}),                      # no "risky": false
    json.dumps({"action": "steps", "steps": [click(1), typed("Alex")], "risky": False}),      # ... only after
    json.dumps({"risky": False, "steps": [click(1), typed("Alex")], "action": "steps"}),      # action not yet known
    'I see "{\\"action\\": \\"steps\\"}" on screen.\n' + batch(click(1), typed("Alex")),      # words first
])
def test_nothing_runs_early_until_the_whole_batch_rules_are_known(world, reply):
    world.run(reply)
    assert world.at_reply_end[0] == 0 and world.acted == ["click:1", "type:Alex"]


def test_a_fenced_reply_runs_early(world):
    world.run("```json\n" + GOOD + "\n```")
    assert world.at_reply_end[0] == 4 and world.acted == ALL


def test_braces_and_the_word_steps_inside_text_dont_confuse_it(world):
    reply = json.dumps({"thought": 'a "steps": [{"action": "key"}] label', "action": "steps", "risky": False,
                        "steps": [typed('}] , {"action": "key", "keys": "return"}'), click(2)]})
    world.run(reply)
    assert world.acted == ['type:}] , {"action": "key", "keys": "return"}', "click:2"]


def test_a_risky_step_ends_the_early_run_and_asks(world):
    r = world.run(batch(click(1), typed("Alex"), click(3, "Delete"), click(4, "OK"), then_done="Deleted."))
    assert world.acted == ["click:1", "type:Alex"]                     # nothing from Delete on
    assert r.state == "needs_user" and "Delete" in r.answer and "OK" in r.answer and "Alex" not in r.answer
    assert len(r.did) == 1 and "type text" in r.did[0]
    assert "these ran" in r.carry and "2. type: did type:Alex" in r.carry and "did click:3" not in r.carry
    # their yes: the model is told what ran, sends the rest, and only the rest runs
    op._paused.clear()
    op._paused.update(r.paused_on)
    r.confirmed = "yes"
    op._carry_pause(r)
    world.replies = [batch(click(3, "Delete"), click(4, "OK"))]
    r.state = "running"
    op._loop(r, op.ClaudeBrain(r.goal))
    assert world.acted == ["click:1", "type:Alex", "click:3", "click:4"] and r.state == "done"
    assert "don't do them again" in world.prompts[1]


def test_a_risky_first_step_pauses_the_batch_exactly_as_before(world, monkeypatch):
    early = world.run(batch(click(3, "Delete"), typed("Alex")))
    get = prefs.get
    monkeypatch.setattr(prefs, "get", lambda key: False if key == "operator_stream" else get(key))
    plain = world.run(batch(click(3, "Delete"), typed("Alex")))
    assert not world.acted and early.answer == plain.answer and early.paused_on["step"] == plain.paused_on["step"]


def test_the_reviewers_no_holds_even_if_asked_again(world, monkeypatch):
    verdicts = [{"irreversible": True}, {"irreversible": False}, {"irreversible": False}]
    monkeypatch.setattr(llm, "think", lambda *a, **k: verdicts.pop(0))
    real = world.shot

    def shot():
        s = real()
        n, role, _l, at, e = s.elements[3]
        s.elements[3] = (n, role, "Confirm", at, dict(e, label="Confirm"))
        return s
    world.shot = shot
    r = world.run(batch(click(1), click(4)))
    assert world.acted == ["click:1"] and r.state == "needs_user" and "Confirm" in r.answer


def test_a_risky_batch_runs_nothing(world):
    r = world.run(batch(click(1), typed("Alex"), risky=True))
    assert not world.acted and r.state == "needs_user"


def test_a_never_app_runs_nothing(world, monkeypatch):
    get = prefs.get
    monkeypatch.setattr(prefs, "get", lambda key: {"Acme": "never"} if key == "operator_apps" else get(key))
    r = world.run(GOOD)
    assert not world.acted and r.state == "failed" and "doesn't let Mint" in r.answer


def test_the_first_failed_step_ends_it(world):
    world.fails = {"Alex"}
    world.run(GOOD)
    assert world.acted == ["click:1"]
    told = world.prompts[1]
    assert "NOT ALL DONE: 1. click: did click:1 | 2. type: NOT DONE: it wouldn't | (stopped there; 2 not done)" in told


@pytest.mark.parametrize("bad, why", [
    ({"action": "open_app", "name": "Mail"}, "steps can hold only"),
    ({"action": "click", "x": 5, "y": 5}, "element id, not pixels"),
    (click(4, "City"), None),                                       # a number that is another control's: put right
    (click(9, "Town"), None),
])
def test_a_wrong_later_step_stops_there(world, bad, why):
    world.run(batch(click(1), bad, typed("Pune")))
    if bad.get("label") == "City":
        assert world.acted == ["click:1", "click:2", "type:Pune"]
    elif bad.get("element") == 9:
        assert world.acted[0] == "click:1"
    else:
        assert world.acted == ["click:1"] and why in world.prompts[1] and "(stopped there; 1 not done)" in world.prompts[1]


def test_no_more_than_eight(world):
    world.run(batch(*[typed(str(n)) for n in range(10)]))
    assert world.acted == [f"type:{n}" for n in range(8)]
    assert "at most 8" in world.prompts[1]


def test_stop_while_it_writes(world):
    def during(sent, w):
        if len(w.acted) == 2:
            w.stop = True
    world.during = during
    r = world.run(GOOD)
    assert world.acted == ["click:1", "type:Alex"] and r.state == "stopped"


def test_something_the_user_adds_stops_the_rest(world):
    run = op.Run("do the thing")

    def during(sent, w):
        if len(w.acted) == 2 and not run.changes:
            if not run.inbox:
                run.inbox.append("use Berlin instead")
    world.during = during
    world.run(GOOD, run=run)
    assert world.acted == ["click:1", "type:Alex"]
    assert "Berlin" in world.prompts[1] and "the user added something first" in world.prompts[1]


@pytest.mark.parametrize("cut", ['{"action": "type", "text": "Pune"', '"City"', "]}"])
def test_a_reply_that_breaks_off_never_runs_a_step_twice(world, cut):
    r = world.run((GOOD, "break:" + cut), DONE)
    assert world.acted == ALL[:len(world.acted)] and world.acted[:2] == ["click:1", "type:Alex"]
    assert len(world.acted) == len(set(world.acted)) and r.state == "done"
    assert "broke off" in world.prompts[1] and "2. type: did type:Alex" in world.prompts[1]


def test_a_cut_off_result_never_runs_an_inner_step_again(world):
    cut = GOOD[:GOOD.index('{"action": "type", "text": "Pune"')]        # its last whole object is a click that ran
    world.run((GOOD[:len(cut)], [cut]), DONE)
    assert world.acted == ["click:1", "type:Alex", "click:2"]
    assert not any("had no action" in p for p in world.prompts)        # not asked to "say it again"
    assert "wasn't whole" in world.prompts[1]


def test_a_result_that_says_something_else_is_not_followed(world):
    other = batch(typed("Sam"), typed("Berlin"))
    world.run((GOOD, [other]), DONE)
    assert world.acted == ALL and "changed or wasn't whole" in world.prompts[1]


def test_a_reply_written_again_runs_each_step_once(world):
    world.run((GOOD, "restart"))
    assert world.acted == ALL


def test_a_bug_while_running_early_runs_nothing_twice(world, monkeypatch):
    real = op._note_step

    def breaks(run, what, state):
        if state == "done" and "type" in what:
            raise OSError("disk full")
        real(run, what, state)
    monkeypatch.setattr(op, "_note_step", breaks)
    world.run(GOOD)
    assert world.acted == ["click:1", "type:Alex"] and "something went wrong" in world.prompts[1]


@pytest.mark.parametrize("change", ["guide", "source", "approved", "stuck", "unseen"])
def test_runs_that_need_the_whole_reply_first(world, change):
    run = op.Run("x")
    brain, shot = op.ClaudeBrain("x"), world.shot()
    recent, note = [], ""
    assert op._may_stream(brain, run, shot, note, recent, 0)
    if change == "guide":
        run.guide = True
    elif change == "source":
        run.source = "another app"
    elif change == "approved":
        run.approved_step = (frozenset({"delete"}), "x")
    elif change == "stuck":
        recent = [("a", True), ("a", True)]
    else:
        hands._unseen_at[4242] = (1, 1, "click")
    assert not op._may_stream(brain, run, shot, note, recent, 0)
    hands._unseen_at.clear()


def test_the_screen_turn_covers_the_whole_batch_and_is_given_back(world, monkeypatch):
    held, lock = [], threading.Lock()

    class Turn:
        def __enter__(self):
            assert lock.acquire(blocking=False)
            held.append("in")

        def __exit__(self, *a):
            lock.release()
            held.append("out")
    monkeypatch.setattr(op, "_my_turn", lambda kind: Turn())
    for reply in (GOOD, (GOOD, "break:]}"), batch(click(1), click(3, "Delete"))):
        held.clear()
        world.run(reply)
        assert held == ["in", "out"] and not lock.locked()


def test_the_step_reader_gives_each_step_once_however_it_is_split():
    reply = batch(click(1), typed("a}b"), click(2), then_done="ok")
    for size in (1, 2, 3, 7, 40, len(reply)):
        reader, got = op._StepReader(), []
        for i in range(0, len(reply), size):
            got += reader.feed(reply[i:i + size])
        assert got == json.loads(reply)["steps"], size


def test_the_bench_runs_and_streaming_is_quicker():
    early = operator_speed.run_job("fill a form", stream=True, jitter=False)
    late = operator_speed.run_job("fill a form", stream=False, jitter=False)
    assert early["state"] == late["state"] == "done" and early["actions"] == late["actions"]
    assert early["first_action"] < late["first_action"] and early["total"] < late["total"] - 0.3


def test_the_claude_session_passes_text_on_as_it_comes(monkeypatch):
    def delta(text, uuid):
        return json.dumps({"type": "stream_event", "uuid": uuid,
                           "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}})
    start = json.dumps({"type": "stream_event", "event": {"type": "message_start"}})
    session = claude_plan._Session.__new__(claude_plan._Session)
    import io
    import queue
    import types
    session.proc = types.SimpleNamespace(stdin=io.StringIO(), kill=lambda: None)
    session.lines, session.used, session.model, session.native_misses = queue.Queue(), 0, "m", []
    for line in (start, delta("ab", "1"), delta("ab", "1"), delta("cd", "2"), start, delta("ab", "3"),
                 json.dumps({"type": "result", "subtype": "success", "result": "abcd"})):
        session.lines.put(line)
    monkeypatch.setattr(claude_plan, "_count_usage", lambda *a, **k: None)
    got = []
    assert session.ask("hi", 5, on_text=got.append) == "abcd"
    assert got == ["ab", "cd", None, "ab"]                        # the repeat dropped, the new start said


def test_a_result_with_no_action_after_steps_ran_is_not_asked_for_again(world):
    world.run((GOOD, ["Sorry, something went wrong."]), batch(*[typed("again")]))
    assert world.acted == ALL + ["type:again"]                     # the second is the next turn's, on a new picture
    assert not any("had no action" in p for p in world.prompts) and "wasn't whole" in world.prompts[1]
