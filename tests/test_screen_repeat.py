# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Repeating screen work without a model (mint/screen/repeat.py), through the operator's own start and loop.
The app is a fake (windows, controls, menus): nothing real is looked at, clicked or typed."""
import json
import os
import stat
import types

import pytest

from mint.screen import operator as op
from mint.screen import repeat


def el(role, label, x=0, **extra):
    return {"role": role, "kind": role.removeprefix("AX").lower(), "label": label, "value": "",
            "box": (x, 10, 20, 20), "enabled": True, "focused": False, "in_dialog": False, "subrole": "", **extra}


class FakeApp:
    """A list app: "New Item" opens an empty field, "Save" puts its text in the list."""

    def __init__(self):
        self.app, self.pid = "Lists", 4242
        self.reset()
        self.done = []                       # what was really done, in order
        self.fail_on = None

    def reset(self):
        self.title, self.items, self.editing, self.text, self.version = "Lists", [], False, "", 0
        self.extra, self.renamed, self.dialog, self.states = [], {}, False, {}

    def elements(self):
        out = [el("AXButton", "New Item", 0), el("AXButton", "Archive All", 100)]
        if self.editing:
            out += [el("AXTextField", "Item name", 200, value=self.text, focused=True), el("AXButton", "Save", 300)]
        out += [el("AXStaticText", t, 400 + 30 * i) for i, t in enumerate(self.items)]
        out += [dict(e) for e in self.extra]
        for e in out:
            e["label"] = self.renamed.get(e["label"], e["label"])
        if self.dialog:
            out.append(el("AXButton", "Not now", 600, in_dialog=True))
        return out

    def shot(self, *a, **k):
        from PIL import Image
        shade = (self.version * 40) % 250
        shot = op.Shot(1, Image.new("RGB", (800, 100), (shade, shade, shade)), (0.0, 0.0), 1.0, (800, 100), 0,
                       self.app, self.title)
        shot.pid = self.pid
        return shot

    def read(self, shot, **k):
        found = self.elements()
        shot.inv = {"title": self.title, "elements": found, "offscreen": [], "truncated": "", "degraded": ""}
        shot.elements = [(n, e["kind"], e["label"], (round(e["box"][0] + 10), 20), e)
                         for n, e in enumerate(found, start=1)]

    def act(self, a, shot):
        kind = a["action"]
        if kind == "verify":
            seen = a["text"].lower() in [t.lower() for t in self.items]
            return f"CHECKED: yes - “{a['text']}” shows" if seen else "CHECKED: no - it doesn't show"
        if kind == "wait":
            return "waited"
        if kind == "click":
            _x, _y, _label = op._point(shot, a)
            label = op._element_of(shot, a, sx=_x, sy=_y)["label"]
        else:
            label = a.get("text") or a.get("path") or a.get("keys")
        if self.fail_on == label:
            raise ValueError("it didn't work")
        self.done.append((kind, label))
        real = {v: k for k, v in self.renamed.items()}.get(label, label)
        if kind == "click" and real == "New Item":
            self.editing, self.text = True, ""
        elif kind == "click" and real == "Save":
            self.items.append(self.text)
            self.editing = False
        elif kind == "type":
            self.text = a["text"]
        elif kind == "click" and label in self.states:
            self.states[label] = "0" if self.states[label] == "1" else "1"
        self.version += 1
        return f"{kind}ed “{label}”"


class Brain:
    name = "fake"

    def __init__(self, actions, goal=""):
        self.actions, self.goal, self.notes, self.records = list(actions), goal, [], []

    def decide(self, shot, note):
        self.notes.append(note)
        if not self.actions:
            return {"action": "done", "answer": "ok"}
        a = self.actions.pop(0)
        if callable(a):
            a = a(shot)
        return a

    def record(self, line):
        self.records.append(line)

    def close(self):
        pass


def click(label):
    """A model's click: the element id of the control with this name, in the picture it is looking at."""
    return lambda shot: {"action": "click", "thought": f"press {label}",
                         "element": next(i for i, _r, name, _p, _e in shot.elements if name == label)}


def add_item(text, typed=None):
    return [click("New Item"), {"action": "type", "text": typed or text, "thought": "type it"}, click("Save"),
            {"action": "verify", "text": typed or text}, {"action": "done", "answer": "Added."}]


@pytest.fixture
def rig(monkeypatch, tmp_path):
    fake = FakeApp()
    monkeypatch.setattr(op, "capture", fake.shot)
    monkeypatch.setattr(op, "read_elements", fake.read)
    monkeypatch.setattr(op, "act", fake.act)
    monkeypatch.setattr(op, "enabled", lambda: True)
    monkeypatch.setattr(op, "SETTLE", 0)
    monkeypatch.setattr(op, "CALM_GAP", 0)
    monkeypatch.setattr(op, "_first_target", lambda goal="": fake.pid)
    monkeypatch.setattr(op, "_app_name", lambda pid: fake.app)
    monkeypatch.setattr(op, "_out_of_reach", lambda pid: False)
    monkeypatch.setattr(op, "_load_memory", lambda: {})
    monkeypatch.setattr(op, "_remember_run", lambda run: None)
    monkeypatch.setattr(op, "_finish", lambda run: None)
    monkeypatch.setattr(op, "_write_report", lambda run: None)
    monkeypatch.setattr(op, "_review", lambda a, shot, run: set())
    monkeypatch.setattr(op, "_brains", lambda: [])
    monkeypatch.setattr(op, "_run", None)
    monkeypatch.setattr(op.threading, "Thread", lambda target, **k: types.SimpleNamespace(start=target))
    from mint.app import control, job_store
    from mint.screen import focus_guard, hands
    from mint.tools import fastinput
    monkeypatch.setattr(job_store, "begin", lambda *a: None)
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    monkeypatch.setattr(control, "stopped", lambda: False)
    monkeypatch.setattr(hands, "front_pid", lambda: fake.pid)
    monkeypatch.setattr(hands, "app_of", lambda pid: None)
    monkeypatch.setattr(hands, "new_step", lambda pid: None)
    monkeypatch.setattr(focus_guard, "_hands_idle", lambda: 30.0)
    monkeypatch.setattr(op, "_follow", lambda *a: None)
    monkeypatch.setattr(repeat, "enabled", lambda: True)
    monkeypatch.setattr(repeat, "_file", lambda: tmp_path / "repeats.json")
    monkeypatch.setattr(repeat, "_state", lambda e: fake.states.get(e["label"]))
    repeat._last.clear()
    for store in (op._queue, op._paused, op._parked, op._parked_before):
        store.clear()

    brains = []

    def make(goal, actions=()):
        brain = Brain(actions, goal)
        brains.append(brain)
        return brain

    def run(goal, actions=(), keep_screen=False, **start):
        """One request through operator.start(). `actions`: what the model would say, if it is asked."""
        if not keep_screen:
            items = fake.items
            fake.editing, fake.text = False, ""
            fake.items = items
        fake.done = []
        brains.clear()
        monkeypatch.setattr(op, "_brain", lambda g: make(g, actions))
        op._run = None
        said = op.start(goal, **start)
        return types.SimpleNamespace(run=op._run, said=said, done=list(fake.done), brains=list(brains), fake=fake)

    run.fake, run.path = fake, tmp_path / "repeats.json"
    return run


def kept(rig):
    return json.loads(rig.path.read_text())["routines"] if rig.path.exists() else []


MILK = [("click", "New Item"), ("type", "milk"), ("click", "Save")]


def learn(rig, request="add milk to my list", word="milk"):
    first = rig(request, add_item(word))
    assert first.run.state == "done" and len(kept(rig)) == 1
    return first


# --- what is kept ------------------------------------------------------------------------------------------------

def test_a_done_run_is_kept_without_coordinates_pictures_or_typed_text(rig):
    learn(rig)
    text = rig.path.read_text()
    recipe = kept(rig)[0]
    assert recipe["request"] == "add {0} to my list" and recipe["app"] == "Lists"
    assert [s["action"] for s in recipe["steps"]] == ["click", "type", "click", "verify"]
    assert recipe["steps"][0]["role"] == "AXButton" and recipe["steps"][0]["name"] == "New Item"
    assert "milk" not in text
    for gone in ('"box"', '"x"', '"y"', "element", "png", "jpg"):
        assert gone not in text
    assert stat.S_IMODE(os.stat(rig.path).st_mode) == 0o600


def test_do_that_again_replays_without_a_model(rig):
    learn(rig)
    again = rig("do that again")
    assert again.run.state == "done" and again.brains == [] and again.done == MILK
    assert again.fake.items == ["milk", "milk"]


def test_the_same_request_with_other_words_fills_the_slot(rig):
    learn(rig)
    other = rig("Please add oat bread to my list.")
    assert other.run.state == "done" and other.brains == [] and other.fake.items[-1] == "oat bread"


@pytest.mark.parametrize("request_", [
    "delete milk to my list", "add milk to my lists", "don't add milk to my list", "add milk to Alex's list",
    "add milk to my list and delete the old ones", "add milk and then archive everything to my list",
    "add milk to my list twice", "add to my list", "add milk, eggs to my list", "add milk or bread to my list",
    "add don't bother to my list", "add delete everything to my list"])
def test_a_request_that_is_not_the_same_takes_the_normal_path(rig, request_):
    learn(rig)
    other = rig(request_, [{"action": "done", "answer": "ok"}])
    assert len(other.brains) == 1 and other.done == []


@pytest.mark.parametrize("kept_,asked", [("archive the old list", "delete the old list"),
                                         ("open the chat with Alex", "open the chat with Alexa")])
def test_one_dangerous_word_or_name_apart_is_another_request(rig, kept_, asked):
    first = rig(kept_, [click("New Item"), {"action": "verify", "text": "x"}])
    first.fake.items.append("x")
    rig.path.unlink(missing_ok=True)
    rig(kept_, [click("New Item"), {"action": "verify", "text": "x"}, {"action": "done", "answer": "ok"}])
    assert len(kept(rig)) == 1
    assert rig(kept_).brains == []
    assert len(rig(asked, [{"action": "done", "answer": "ok"}]).brains) == 1


def test_typed_text_that_is_not_in_the_request_is_not_replayable(rig):
    first = rig("add the usual to my list", add_item("oat milk"))
    assert first.run.state == "done" and kept(rig) == []
    again = rig("do that again")
    assert again.run is None and again.said.startswith("NOT STARTED") and again.done == []


def test_a_run_that_needed_approval_is_never_kept(rig):
    rig.fake.items = ["x"]
    archive = {"action": "click", "element": 2, "risky": True}         # asked again after the yes, then done
    r = rig("archive everything", [dict(archive), dict(archive), {"action": "verify", "text": "x"}])
    assert r.run.state == "needs_user"
    rig.fake.done = []
    op.start("", confirm="yes")
    assert r.run.state == "done" and rig.fake.done and kept(rig) == []


def test_nothing_is_kept_from_a_window_with_a_password_field(rig):
    rig.fake.extra = [el("AXTextField", "Password", 500, subrole="AXSecureTextField")]
    assert rig("add milk to my list", add_item("milk")).run.state == "done" and kept(rig) == []


@pytest.mark.parametrize("actions", [
    [{"action": "scroll", "x": 5, "y": 5, "direction": "down"}],
    [{"action": "key", "keys": "cmd+n"}, {"action": "drag", "element": 1, "to_element": 2}]])
def test_a_run_with_a_step_it_cant_repeat_is_not_kept(rig, actions):
    rig("tidy the list", actions)
    assert kept(rig) == []


def test_an_unchecked_or_failed_run_is_not_kept(rig):
    rig("add milk to my list", [click("New Item"), {"action": "done", "answer": "a"},
                                {"action": "done", "answer": "a"}])          # never verified
    assert kept(rig) == []
    rig.fake.fail_on = "Save"
    rig("add milk to my list", add_item("milk"))
    assert kept(rig) == []


def test_off_means_nothing_is_kept_or_replayed(rig, monkeypatch):
    learn(rig)
    monkeypatch.setattr(repeat, "enabled", lambda: False)
    assert len(rig("add milk to my list", [{"action": "done", "answer": "ok"}]).brains) == 1
    rig.path.unlink()
    rig("add milk to my list", add_item("milk"))
    assert not rig.path.exists()


def test_off_by_default():
    from mint.core import prefs
    assert prefs.DEFAULTS["operator_repeat"] is False


# --- doubt: hand over, never a step twice ----------------------------------------------------------------------

def handed(result):
    assert len(result.brains) == 1, "the model should have taken over"
    return result.brains[0].goal


def test_a_renamed_control_hands_over_before_anything_is_done(rig):
    learn(rig)
    rig.fake.renamed = {"New Item": "New Entry"}
    again = rig("add eggs to my list", [{"action": "done", "answer": "ok"}])
    assert again.done == [] and handed(again) == "add eggs to my list"


def test_two_matching_controls_are_not_guessed_between(rig):
    learn(rig)
    rig.fake.extra = [el("AXButton", "New Item", 700)]
    again = rig("add eggs to my list", [{"action": "done", "answer": "ok"}])
    assert again.done == [] and len(again.brains) == 1


def test_a_greyed_out_control_is_not_pressed(rig):
    learn(rig)
    listed = rig.fake.elements
    rig.fake.elements = lambda: [dict(e, enabled=e["label"] != "New Item") for e in listed()]
    again = rig("do that again", [{"action": "done", "answer": "ok"}])
    assert again.done == [] and len(again.brains) == 1


def test_a_window_that_changes_half_way_hands_over_with_what_is_done(rig, monkeypatch):
    learn(rig)
    fake = rig.fake
    act = fake.act

    def then_dialog(a, shot):
        said = act(a, shot)
        fake.dialog = True                    # a dialog opens after the first step
        return said
    monkeypatch.setattr(op, "act", then_dialog)
    again = rig("add eggs to my list", [{"action": "done", "answer": "ok"}])
    goal = handed(again)
    assert again.done == [("click", "New Item")]
    assert "New Item" in goal and "Do not do" in goal and "Save" not in goal


def test_another_app_in_front_is_left_to_the_model(rig):
    learn(rig)
    rig.fake.app = "Mail"
    again = rig("add eggs to my list", [{"action": "done", "answer": "ok"}])
    assert again.done == [] and len(again.brains) == 1
    rig.fake.app = "Lists"


def test_no_double_step_after_hand_over(rig):
    """The model, taking over, tries the step already done: it is told once, and nothing is done twice."""
    learn(rig)
    rig.fake.renamed = {"Save": "Keep"}
    again = rig("add eggs to my list", [click("New Item"), click("Keep"), {"action": "verify", "text": "eggs"},
                                        {"action": "done", "answer": "ok"}])
    assert again.done == [("click", "New Item"), ("type", "eggs"), ("click", "Keep")]
    assert any("already done" in n for n in again.brains[0].notes)
    goal = handed(again)
    assert "New Item" in goal and "eggs" in goal


def test_a_step_that_failed_is_told_as_uncertain_not_done_again_blindly(rig):
    learn(rig)
    rig.fake.fail_on = "Save"
    again = rig("add eggs to my list", [{"action": "done", "answer": "ok"}])
    rig.fake.fail_on = None
    assert again.done == [("click", "New Item"), ("type", "eggs")]
    assert "may or may not" in handed(again) and "Save" in handed(again)


def test_a_field_with_something_in_it_is_not_typed_over(rig, monkeypatch):
    learn(rig)
    act = rig.fake.act

    def prefilled(a, shot):
        said = act(a, shot)
        rig.fake.text = "half a note"
        return said
    monkeypatch.setattr(op, "act", prefilled)
    again = rig("add eggs to my list", [{"action": "done", "answer": "ok"}])
    assert again.done == [("click", "New Item")] and len(again.brains) == 1


def test_a_switch_already_flipped_is_not_flipped_back(rig):
    rig.fake.extra = [el("AXCheckBox", "Dark mode", 700)]
    rig.fake.states = {"Dark mode": "0"}
    rig.fake.items = ["on"]
    rig("turn on dark mode", [click("Dark mode"), {"action": "verify", "text": "on"}])
    assert len(kept(rig)) == 1
    again = rig("turn on dark mode", [{"action": "done", "answer": "It is on."}])       # it is "1" now
    assert again.done == [] and len(again.brains) == 1


def test_a_stop_half_way_stops_and_nothing_more_is_done(rig, monkeypatch):
    learn(rig)
    act = rig.fake.act

    def stop_after_first(a, shot):
        said = act(a, shot)
        op.stop()
        return said
    monkeypatch.setattr(op, "act", stop_after_first)
    again = rig("do that again")
    assert again.run.state == "stopped" and again.done == [("click", "New Item")] and again.brains == []
    monkeypatch.setattr(op, "act", act)
    assert rig("do that again").said.startswith("NOT STARTED")           # a stopped run is not repeated


def test_the_per_app_rules_hold_for_a_replay(rig, monkeypatch):
    learn(rig)
    from mint.core import prefs
    monkeypatch.setattr(prefs, "get", lambda key, *a: {"Lists": "never"} if key == "operator_apps" else None)
    again = rig("do that again")
    assert again.run.state == "failed" and again.done == []


def test_an_ask_rule_pauses_a_replay_and_the_yes_goes_on_without_a_double(rig, monkeypatch):
    learn(rig)
    from mint.core import prefs
    monkeypatch.setattr(prefs, "get", lambda key, *a: {"Lists": "ask"} if key == "operator_apps" else None)
    again = rig("do that again")
    assert again.run.state == "needs_user" and again.done == []
    rig.fake.done = []
    op.start("", confirm="yes")
    assert rig.fake.done == MILK and again.run.state == "done"


def test_do_that_again_waits_while_another_run_is_on(rig):
    learn(rig)
    op._run = op.Run("something else")
    assert op.start("do that again").startswith("NOT STARTED")
    op._run = None


def test_two_misses_and_the_kept_steps_are_dropped(rig):
    learn(rig)
    rig.fake.renamed = {"New Item": "New Entry"}
    for _ in range(2):
        rig("add eggs to my list", [{"action": "done", "answer": "ok"}])
    assert kept(rig) == []


# --- menus and keys ----------------------------------------------------------------------------------------------

def test_a_menu_command_must_be_exactly_the_one_kept(rig, monkeypatch):
    menus = {("View", "Show Sidebar"): ""}

    def lookup(pid, parts, exact):
        for path, mark in menus.items():
            if list(path) == parts or (not exact and path[-1].startswith(parts[-1])):
                return list(path), mark
        return None
    monkeypatch.setattr(repeat, "_menu", lookup)
    rig.fake.items = ["Sidebar"]
    rig("show the sidebar", [{"action": "menu", "path": "View > Show"}, {"action": "verify", "text": "Sidebar"}])
    assert kept(rig)[0]["steps"][0]["path"] == ["View", "Show Sidebar"]
    assert rig("do that again").done == [("menu", "View > Show Sidebar")]
    menus.clear()
    menus[("View", "Show Sidebar Extras")] = ""
    again = rig("show the sidebar", [{"action": "done", "answer": "ok"}])
    assert again.done == [] and len(again.brains) == 1


# --- seeing, naming, forgetting ----------------------------------------------------------------------------------

def test_list_name_run_and_forget(rig):
    rig.fake.items = ["x"]
    rig("open a new item", [click("New Item"), {"action": "verify", "text": "x"}])
    tool = op.HANDLERS["operate"]
    assert "open a new item" in tool({"action": "kept"})
    assert "morning" in tool({"action": "name", "change": "morning"})
    assert "morning" in tool({"action": "kept"})
    named = rig("morning")
    assert named.brains == [] and named.done == [("click", "New Item")]
    assert "No kept steps" in tool({"action": "forget", "goal": "evening"}) and len(kept(rig)) == 1
    assert "Forgot" in tool({"action": "forget", "goal": "morning"}) and kept(rig) == []
    assert rig("do that again").said.startswith("NOT STARTED")


def test_run_routine_runs_a_named_one_by_its_exact_name_only(rig):
    import asyncio

    from mint.tools import registry
    rig.fake.items = ["x"]
    rig("open a new item", [click("New Item"), {"action": "verify", "text": "x"}])
    op.HANDLERS["operate"]({"action": "name", "change": "morning"})
    rig.fake.done, rig.fake.editing, op._run = [], False, None
    assert asyncio.run(registry._run_routine("Morning")).startswith("STARTED")
    assert rig.fake.done == [("click", "New Item")]
    rig.fake.done = []
    assert not asyncio.run(registry._run_routine("mornings")).startswith("STARTED") and rig.fake.done == []


def test_forget_conversation_history_forgets_kept_steps(rig, monkeypatch, tmp_path):
    learn(rig)
    from mint.knowledge import conversation, history_index, learner
    monkeypatch.setattr(conversation, "HISTORY", tmp_path / "h" / "history.jsonl")
    monkeypatch.setattr(conversation, "_state_path", lambda: tmp_path / "h" / "state.json")
    monkeypatch.setattr(conversation, "forgotten_files", lambda: [])      # (the real ones are the user's logs)
    monkeypatch.setattr(conversation, "forgotten_folders", lambda: [])
    monkeypatch.setattr(type(conversation.memory), "_wipe_derived", lambda self: None)
    monkeypatch.setattr(history_index, "reset", lambda path: None)
    monkeypatch.setattr(learner.learner, "forget", lambda: None)
    conversation.memory.clear()
    assert not rig.path.exists()
    assert rig("do that again").said.startswith("NOT STARTED")


def test_the_file_stays_small(rig, monkeypatch):
    monkeypatch.setattr(repeat, "KEEP", 3)
    rig.fake.items = ["x"]
    for word in ("one", "two", "three", "four", "five"):
        rig(f"open item {word}", [click("New Item"), {"action": "verify", "text": "x"}])
    assert [r["request"] for r in kept(rig)] == ["open item three", "open item four", "open item five"]


def test_what_the_user_adds_during_a_replay_hands_over(rig, monkeypatch):
    learn(rig)
    act = rig.fake.act

    def adds(a, shot):
        said = act(a, shot)
        op.change("call it eggs instead")
        return said
    monkeypatch.setattr(op, "act", adds)
    again = rig("do that again", [{"action": "done", "answer": "ok"}])
    assert again.done == [("click", "New Item")] and "eggs instead" in handed(again)


def test_a_model_that_fails_after_the_hand_over_is_told_what_is_done_too(rig, monkeypatch):
    learn(rig)
    rig.fake.renamed = {"Save": "Keep"}
    backup = []

    def boom(shot):
        raise RuntimeError("no answer")

    class Backup(Brain):
        name = "backup"

        def __init__(self, goal):
            super().__init__([], goal)
            backup.append(self)
    monkeypatch.setattr(op, "_brains", lambda: [Backup])
    again = rig("add eggs to my list", [boom])
    assert again.run.state == "done" and "Do not do" in backup[0].goal and "New Item" in backup[0].goal
    assert again.done == [("click", "New Item"), ("type", "eggs")]


def test_that_is_the_last_screen_job_not_the_one_before_it(rig):
    learn(rig)
    rig("archive everything", [{"action": "click", "element": 2, "risky": True}])     # paused, never answered
    op._parked.clear()
    assert rig("do that again").said.startswith("NOT STARTED")


def test_a_short_value_that_names_a_control_is_not_kept(rig):
    rig.fake.extra = [el("AXButton", "30", 700)]
    rig.fake.items = []
    rig("set the timer to 30", [click("New Item"), {"action": "type", "text": "30"}, click("30"), click("Save"),
                                {"action": "verify", "text": "30"}])
    assert kept(rig) == []


def test_a_menu_tick_that_has_changed_is_not_chosen_again(rig, monkeypatch):
    mark = [""]
    monkeypatch.setattr(repeat, "_menu", lambda pid, parts, exact: (["View", "Ruler"], mark[0]))
    rig.fake.items = ["x"]
    rig("show the ruler", [{"action": "menu", "path": "View > Ruler"}, {"action": "verify", "text": "x"}])
    assert len(kept(rig)) == 1
    mark[0] = "✓"
    again = rig("show the ruler", [{"action": "done", "answer": "ok"}])
    assert again.done == [] and len(again.brains) == 1


def test_menu_titles_must_be_exact_and_only_one(monkeypatch):
    from mint.tools import harness

    class Item:
        def __init__(self, title, *below):
            self.values = {"AXTitle": title, "AXChildren": list(below), "AXRole": "AXMenuItem"}

    view = Item("View", Item("Show Sidebar Extras"), Item("Hide All"), Item("Hide All"))
    bar = Item("", view)
    monkeypatch.setattr(harness, "_ax", lambda: types.SimpleNamespace(AXUIElementCreateApplication=lambda pid: None))
    monkeypatch.setattr(harness, "_attr", lambda node, name: bar if name == "AXMenuBar" else
                        node.values.get(name) if node is not None else None)
    monkeypatch.setattr(harness, "_menu_children", lambda node: node.values["AXChildren"])
    assert repeat._menu(1, ["View", "Show Sidebar"], False) == (["View", "Show Sidebar Extras"], "")
    assert repeat._menu(1, ["View", "Show Sidebar"], True) is None          # a longer title is another command
    assert repeat._menu(1, ["View", "Hide All"], True) is None              # two of them
    assert repeat._menu(1, ["View", "Show Sidebar Extras"], True)


def test_a_step_that_changes_nothing_hands_over(rig, monkeypatch):
    learn(rig)
    done = []
    monkeypatch.setattr(op, "act", lambda a, shot: done.append(a["action"]) or "sent")
    again = rig("do that again", [{"action": "done", "answer": "ok"}])
    assert done == ["click"] and "may or may not" in handed(again)


def test_the_settings_rows_show_each_kept_job_and_forget_it(rig):
    from mint.ui import settings
    learn(rig)
    rows, switches = [], []

    class Button:
        title, on = "", True

        def setEnabled_(self, on):
            self.on = on

        def setTitle_(self, title):
            self.title = title

    def buttons(page, title, specs, hint=""):
        rows.append((title, hint, specs[0][2], Button()))
        return [rows[-1][3]]
    window = types.SimpleNamespace(_row_switch=lambda page, key, *a: switches.append(key), _row_buttons=buttons)
    settings.SettingsWindow._repeat_rows(window, None, "Mint")
    assert switches == ["operator_repeat"] and rows[0][0] == "add … to my list" and "3" not in rows[0][0]
    rows[0][2]()
    assert kept(rig) == [] and rows[0][3].title == "Forgotten"


# --- with what the other parts of the operator do ------------------------------------------------------------------

def test_a_request_a_restart_cut_off_is_never_replayed(rig, monkeypatch):
    """Half of it may be done: the kept steps would do all of it again. A model looks first."""
    from mint.app import job_store
    learn(rig)
    monkeypatch.setattr(job_store, "earlier", lambda task: "(This job was cut off. Its last steps then: click “Save”.)")
    again = rig("add milk to my list", [{"action": "done", "answer": "It is there already."}])
    assert again.done == [] and len(again.brains) == 1 and "cut off" in again.brains[0].goal


def test_kept_steps_run_with_the_users_own_screen_model_too(rig, monkeypatch):
    learn(rig)
    monkeypatch.setattr(op, "_brains", lambda: [op.OwnModelBrain])       # their model alone, no fallback
    again = rig("add bread to my list")
    assert again.done == [("click", "New Item"), ("type", "bread"), ("click", "Save")] and again.brains == []


def test_a_handed_over_run_moves_to_the_users_own_model_once_they_pick_it(rig, monkeypatch):
    class Own(op.OwnModelBrain):
        def __init__(self, goal):
            self.goal = goal
    r = types.SimpleNamespace(replay={"routine": {"steps": []}, "values": []}, goal="add milk", changes=[], before="", source="", asked="", after="",
                              handed="\n(Done already: click “New Item”)", steps=["1. -> click -> clicked"], brain_name="x")
    player = repeat.Replayer(r, None)
    monkeypatch.setattr(op, "OwnModelBrain", Own)
    monkeypatch.setattr(op, "_brains", lambda: [Own])
    assert op._stay_here(player, r) is player                 # nothing asked online: it goes on
    player.real = Brain([])
    moved = op._stay_here(player, r)
    assert isinstance(moved, Own) and "Done already" in moved.goal


def test_typed_words_with_a_negation_are_repeated(rig):
    text = "I can't come today"
    rig(f"write {text} in my list", add_item(text))
    rig.fake.reset()
    rig.fake.done = []
    assert rig("do that again").said.startswith("STARTED") and rig.fake.items == [text]


def test_that_is_never_a_job_from_before_one_that_was_dropped(monkeypatch):
    import time
    monkeypatch.setattr(repeat, "enabled", lambda: True)
    repeat._last.clear()
    repeat._last.update(at=time.time(), id="old", values=[], why="")
    op._queue[:] = [op._waiting(op.Run("do the newer thing"))]
    op._drop_queue()
    assert repeat._last.get("id") is None and repeat._last.get("why")
