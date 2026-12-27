# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Gemini Live working the screen (screen/live_brain.py): what its answers become, the one session it keeps, and what
happens when a session, a model or a key gives out. No network: the session is a fake."""
import types

import pytest
from PIL import Image

from mint.core import gemini_keys
from mint.screen import live_brain as lb
from mint.screen import operator as op
from mint.voice import live_models


def _shot(w=1000, h=500, elements=None):
    shot = op.Shot(1, Image.new("RGB", (w, h), (200, 200, 200)), (0.0, 0.0), 1.0, (w, h), 0, "Finder", "Done")
    shot.pid, shot.elements = 4242, elements or []
    return shot


def _call(name="act", **args):
    return types.SimpleNamespace(id="1", name=name, args=args)


def _act(*steps, **more):
    return _call(thought="t", steps=list(steps), **more)


# --- what an answer becomes -----------------------------------------------------------------------------------

def test_places_are_0_to_1000_across_the_picture():
    a, left = lb.to_action([_act({"action": "drag", "x": 500, "y": 500, "to_x": 1000, "to_y": 0})], (1000, 500))
    assert (a["action"], a["x"], a["y"], a["to_x"], a["to_y"]) == ("drag", 500, 250, 999, 0) and not left


@pytest.mark.parametrize("step", [{"action": "click", "x": 5000, "y": 1}, {"action": "click", "x": 5},
                                  {"action": "click", "x": "left", "y": 2}])
def test_a_place_that_is_none_is_told_not_guessed(step):
    a, _ = lb.to_action([_act(step)], (1000, 500))
    assert a["action"] == "invalid" and "0 to 1000" in a["reason"]


def test_an_element_id_wins_over_a_place_beside_it():
    a, _ = lb.to_action([_act({"action": "click", "element": 7, "x": 1, "y": 1})], (1000, 500))
    assert a["element"] == 7 and "x" not in a


def test_steps_stay_together_and_the_same_click_is_pressed_that_often():
    plus = {"action": "click", "x": 600, "y": 600}
    a, left = lb.to_action([_act(plus, plus, dict(plus, times=2))], (1000, 1000))
    assert a["action"] == "click" and a["times"] == 4 and not left
    a, left = lb.to_action([_act({"action": "click", "element": 3}, {"action": "type", "text": "x", "enter": True})],
                           (1000, 1000))
    assert a["action"] == "steps" and [s["action"] for s in a["steps"]] == ["click", "type"] and not left


def test_what_opens_something_ends_the_batch_and_it_is_told_the_rest_did_not_run():
    a, left = lb.to_action([_act({"action": "goto", "url": "https://example.com"}, {"action": "type", "text": "x"})],
                           (1000, 1000))
    assert a["action"] == "goto" and "didn't run" in left
    a, left = lb.to_action([_act({"action": "type", "text": "x"}, {"action": "open_app", "name": "Notes"})], (9, 9))
    assert a["action"] == "type" and "open_app Notes" in left


def test_risky_anywhere_is_risky():
    a, _ = lb.to_action([_act({"action": "click", "element": 1}), _act({"action": "key", "keys": "return"}, risky=True)],
                        (9, 9))
    assert a["risky"] is True


@pytest.mark.parametrize("status, action, field", [("done", "done", "answer"), ("failed", "fail", "reason"),
                                                   ("ask", "ask", "question")])
def test_finish(status, action, field):
    a, _ = lb.to_action([_call("finish", status=status, words="So.")], (9, 9))
    assert a["action"] == action and a[field] == "So."


def test_finishing_in_the_same_breath_as_a_step_waits_for_the_result():
    a, _ = lb.to_action([_act({"action": "click", "element": 1}), _call("finish", status="done", words="Done.")], (9, 9))
    assert a["action"] == "click"


def test_search_is_a_web_search():
    a, _ = lb.to_action([_act({"action": "search", "text": "red & blue"})], (9, 9))
    assert a["action"] == "goto" and a["url"].endswith("?q=red+%26+blue")


def test_no_steps_is_told():
    assert lb.to_action([_call(thought="t")], (9, 9))[0]["action"] == "invalid"
    assert lb.to_action([], (9, 9))[0]["action"] == "invalid"


# --- the session ------------------------------------------------------------------------------------------------

class Rig:
    def __init__(self, monkeypatch, answers, keys=("k1", "k2")):
        self.opened, self.turns, self.answers = [], [], list(answers)
        monkeypatch.setattr(gemini_keys, "keys", lambda: [(f"KEY{n}", k) for n, k in enumerate(keys, 1)])
        monkeypatch.setattr(gemini_keys, "_bench", {})
        monkeypatch.setattr(live_models, "choose", lambda *a: "models/gemini-3.1-flash-live-preview")
        monkeypatch.setattr(live_models, "benched", lambda *a: 0.0)
        monkeypatch.setattr(live_models, "_turns", {})
        rig = self

        async def connect(brain, model, key):
            rig.opened.append((model, key))
            brain._session = brain._open = object()

        async def hang_up(brain):
            brain._session = brain._open = None

        async def turn(brain, text, picture, note):
            rig.turns.append(types.SimpleNamespace(text=text, note=note, pending=list(brain.pending)))
            answer = rig.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            calls, brain.context = answer if isinstance(answer, tuple) else (answer, 5000)
            return calls
        monkeypatch.setattr(lb.GeminiLiveBrain, "_connect", connect)
        monkeypatch.setattr(lb.GeminiLiveBrain, "_hang_up", hang_up)
        monkeypatch.setattr(lb.GeminiLiveBrain, "_turn", turn)


STEP = [_act({"action": "wait"})]


def test_one_session_is_kept_for_the_whole_job(monkeypatch):
    rig = Rig(monkeypatch, [STEP, STEP, STEP])
    brain = lb.GeminiLiveBrain("tidy up")
    for _ in range(3):
        assert brain.decide(_shot(), "ok")["action"] == "wait"
    brain.close()
    assert len(rig.opened) == 1
    assert "tidy up" in rig.turns[0].text and "tidy up" not in rig.turns[1].text and rig.turns[1].pending


def test_a_session_that_fails_is_replaced_and_told_what_was_done(monkeypatch):
    rig = Rig(monkeypatch, [STEP, TimeoutError(), STEP])
    brain = lb.GeminiLiveBrain("tidy up")
    brain.decide(_shot(), "")
    brain.record("1. opened the folder")
    assert brain.decide(_shot(), "clicked")["action"] == "wait"
    brain.close()
    assert len(rig.opened) == 2 and rig.opened[0] != rig.opened[1]
    assert "1. opened the folder" in rig.turns[-1].text and "clicked" in rig.turns[-1].text


def test_it_gives_up_so_that_another_brain_takes_over(monkeypatch):
    rig = Rig(monkeypatch, [RuntimeError("down")] * 9)
    with pytest.raises(RuntimeError, match="down"):
        lb.GeminiLiveBrain("x").decide(_shot(), "")
    assert len(rig.opened) == lb.TRIES == len(set(rig.opened))


def test_a_pair_set_aside_is_used_again_after_a_minute(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(lb, "time", types.SimpleNamespace(monotonic=lambda: clock[0]))
    rig = Rig(monkeypatch, [RuntimeError("down")] * 3 + [STEP], keys=("k1",))        # one key, three models
    monkeypatch.setattr(gemini_keys, "failed", lambda *a: None)
    brain = lb.GeminiLiveBrain("x")
    with pytest.raises(RuntimeError):
        brain.decide(_shot(), "")
    clock[0] += lb.ASIDE_S + 1
    assert brain.decide(_shot(), "")["action"] == "wait" and len(rig.opened) == 4


def test_a_change_from_the_user_is_never_told_as_the_screens_words(monkeypatch):
    rig = Rig(monkeypatch, [STEP, STEP])
    brain = lb.GeminiLiveBrain("write to Alex")
    brain.decide(_shot(), "")
    brain.added = "do NOT send it"
    brain.decide(_shot(), "typed")
    assert not rig.turns[1].pending and "do NOT send it" in rig.turns[1].text and "typed" in rig.turns[1].text


def test_stop_is_not_answered_with_another_try(monkeypatch):
    rig = Rig(monkeypatch, [RuntimeError("down")] * 9)
    brain = lb.GeminiLiveBrain("x")
    said = iter([False, True])
    brain.stopped = lambda: next(said)
    assert brain.decide(_shot(), "")["action"] == "wait" and len(rig.turns) == 1


def test_steps_past_the_eighth_are_told():
    a, left = lb.to_action([_act(*[{"action": "click", "element": n} for n in range(1, 12)])], (9, 9))
    assert len(a["steps"]) == op.STEPS_MAX and "3 did not" in left


def test_a_long_conversation_starts_afresh_with_its_notes(monkeypatch):
    rig = Rig(monkeypatch, [([_act({"action": "wait"}, )], lb.CONTEXT_MAX + 1), STEP])
    rig.answers[0][0][0].args["notes"] = "Acme: 40 EUR"
    brain = lb.GeminiLiveBrain("compare prices")
    brain.decide(_shot(), "")
    brain.decide(_shot(), "")
    brain.close()
    assert len(rig.opened) == 2 and "Acme: 40 EUR" in rig.turns[1].text


def test_near_the_keys_limit_the_next_step_goes_elsewhere(monkeypatch):
    rig = Rig(monkeypatch, [(STEP, 19_000)] * 4)
    brain = lb.GeminiLiveBrain("x")
    for _ in range(4):
        brain.decide(_shot(), "")
    brain.close()
    assert len(rig.opened) == 2 and rig.opened[0] != rig.opened[1]


def test_the_voices_model_and_key_come_last(monkeypatch):
    Rig(monkeypatch, [])
    order = lb.candidates()
    assert order[0][0] == lb.MODELS[0] and order[0][1] == "KEY2"
    assert [c[0] for c in order[-2:]] == ["gemini-3.1-flash-live-preview"] * 2
    monkeypatch.setattr(gemini_keys, "keys", lambda: [("KEY1", "k1")])          # one key is enough
    assert len(lb.candidates()) == 3


# --- the list it reads --------------------------------------------------------------------------------------------

def test_a_short_list_keeps_what_matters_and_places_only_what_needs_one():
    def e(n, label, web=True, kind="link"):
        return (n, kind, label, (n, n), {"label": label, "in_web_content": web, "actionable": True, "kind": kind,
                                         "box": (0, 0, 5, 5)})
    many = [e(n, f"Toolbar {n}", web=False, kind="button") for n in range(1, 30)] + \
        [e(n, f"Story {n}") for n in range(30, 60)] + [e(60, "Close"), e(61, "Close"), e(62, "The red kettle")]
    shot = _shot(elements=many)
    shot.app = "Google Chrome"
    text = op.elements_text(shot, most=20, about="find the kettle")
    assert '"The red kettle"\n' in text + "\n" and "more not listed" in text and text.count("Toolbar") == 0
    assert "at (" in op.elements_text(_shot(elements=many[-3:]), most=20).split("Close")[1]
    assert op.elements_text(shot).count("[") >= 62                             # the other brains: all of it


def test_every_step_it_may_name_is_one_the_operator_knows():
    for action in lb.ACTIONS:
        if action == "search":
            continue
        assert f'"{action}"' in open(op.__file__).read(), action
        assert f"- {action} {{" in lb.SYSTEM or f", {action} {{" in lb.SYSTEM, action


# --- which control it means ---------------------------------------------------------------------------------------

KEYS = {"7": [3], "multiply": [12], "add": [4, 9]}


@pytest.mark.parametrize("said, number, name", [
    ("e12 Multiply", 12, "Multiply"), ("[e12]* \"Multiply\"", 12, "Multiply"), ('e12 button "Multiply"', 12, "Multiply"),
    ("e12", 12, ""), ("12", 12, ""), (12, 12, ""),
    ("Multiply", 12, "Multiply"), ("7", 3, "7"), ("e7", 7, ""), ("", None, ""), (0, None, "")])
def test_an_element_is_its_id_and_its_name(said, number, name):
    assert lb._element(said, KEYS) == (number, name)


def test_a_name_with_quotes_in_it_stays_whole():
    names = {'delete "draft"': [5], "draft": [6]}
    assert lb._element('e5 Delete "Draft"', names) == (5, 'Delete "Draft"')
    assert lb._element('e5 button "Delete "Draft""', names)[1].startswith("Delete")


def test_a_name_that_fits_none_or_several_is_told():
    for said in ("Divide", "Add"):
        a, _ = lb.to_action([_act({"action": "click", "element": said})], (9, 9), KEYS)
        assert a["action"] == "invalid" and "e12" in a["reason"]


def test_a_neighbours_id_is_put_right_by_the_name():
    def key(n, label):
        return (n, "button", label, (n, n), {"label": label, "box": (0, 0, 5, 5)})
    shot = _shot(elements=[key(1, "1"), key(2, "2"), key(3, "3")])
    a, _ = lb.to_action([_act({"action": "click", "element": "e2 1"})], shot.size)
    assert not op._by_name(a, shot) and a["element"] == 1
    assert '[e2] button "2"' in op.elements_text(shot, mark="e")


# --- "done" needs something to show for it ------------------------------------------------------------------------

def test_a_part_it_has_not_seen_is_not_done(monkeypatch):
    end = [_call("finish", status="done", words="Bold now.", seen="list: there; bold: not seen")]
    Rig(monkeypatch, [end, end])
    brain = lb.GeminiLiveBrain("make it bold")
    first, second = brain.decide(_shot(), ""), brain.decide(_shot(), "")
    brain.close()
    assert first["action"] == "invalid" and "not seen" in first["reason"]
    assert second["action"] == "done"                                            # once: some things show nowhere


@pytest.mark.parametrize("selected, told", [("", True), ("milk", False)])
def test_bold_with_nothing_selected_says_so(monkeypatch, selected, told):
    from mint.screen import axkit, hands
    monkeypatch.setattr(axkit, "focused_element", lambda pid=None: object())
    monkeypatch.setattr(axkit, "attr", lambda el, name: {"AXRole": "AXTextArea", "AXSelectedText": selected,
                                                         "AXValue": "milk"}.get(name))
    monkeypatch.setattr(hands, "keys", lambda *a, **k: hands.Result(hands.KEYS, hands.UNVERIFIABLE, ""))
    said = op.act({"action": "key", "keys": "cmd+b"}, _shot())
    assert ("no text was selected" in said) is told


# --- the session's messages ---------------------------------------------------------------------------------------

def _message(*calls, end=False, talk=False):
    said = types.SimpleNamespace(turn_complete=end, model_turn=object() if talk else None) if end or talk else None
    return types.SimpleNamespace(usage_metadata=None, server_content=said,
                                 tool_call=types.SimpleNamespace(function_calls=list(calls)) if calls else None)


class _Session:
    """receive() as Google's client has it: it stops after the end of a turn."""

    def __init__(self, *messages):
        self.messages = list(messages)

    async def receive(self):
        while self.messages:
            message = self.messages.pop(0)
            yield message
            if message.server_content and message.server_content.turn_complete:
                return


def test_the_end_of_the_turn_before_is_not_this_turns_end():
    import asyncio
    brain, step = lb.GeminiLiveBrain("x"), _act({"action": "wait"})
    brain._session = _Session(_message(step), _message(end=True), _message(step), _message(end=True), _message(end=True))
    assert asyncio.run(brain._answer()) == [step]
    assert asyncio.run(brain._answer()) == [step]          # (it used to be [], and the model was asked again)
    assert asyncio.run(brain._answer()) == []              # a turn that really ended without a step


# --- "a new document" is a new one --------------------------------------------------------------------------------

@pytest.fixture
def page(monkeypatch):
    """A text area in front, and what is typed into it."""
    from mint.screen import axkit, hands
    now = {"AXRole": "AXTextArea", "AXValue": "", "AXSelectedText": ""}
    typed = []
    monkeypatch.setattr(axkit, "focused_element", lambda pid=None: now)
    monkeypatch.setattr(axkit, "attr", lambda el, name: now.get(name))
    fine = hands.Result(hands.KEYS, hands.CONFIRMED, "")
    monkeypatch.setattr(hands, "type_text", lambda text, **k: typed.append(text) or fine)
    monkeypatch.setattr(hands, "keys", lambda *a, **k: fine)
    now["typed"] = typed
    return now


def _run_for(monkeypatch, goal):
    run = op.Run(goal=goal)
    monkeypatch.setattr(op, "_run", run)
    return run


def test_a_new_document_is_never_written_over_an_old_one(monkeypatch, page):
    _run_for(monkeypatch, "in a new TextEdit document write a list")
    page["AXValue"] = "my old text"
    for step in ({"action": "type", "text": "milk"}, {"action": "type", "text": "milk", "at": "all"},
                 {"action": "key", "keys": "cmd+a"}):
        with pytest.raises(ValueError, match="new one"):
            op.act(step, _shot())
    assert not page["typed"]
    op.act({"action": "key", "keys": "cmd+n"}, _shot())
    page["AXValue"] = "a letter's template"
    op.act({"action": "type", "text": "milk"}, _shot())
    op.act({"action": "key", "keys": "cmd+a"}, _shot())                          # its own by now
    assert page["typed"] == ["milk"]


def test_adding_to_an_old_one_first_is_let_through_the_second_time(monkeypatch, page):
    _run_for(monkeypatch, "add milk to my list, then make a new note")
    page["AXValue"] = "eggs"
    with pytest.raises(ValueError):
        op.act({"action": "type", "text": "milk", "at": "end"}, _shot())
    op.act({"action": "type", "text": "milk", "at": "end"}, _shot())
    page["AXSelectedText"] = "eggs"
    with pytest.raises(ValueError):
        op.act({"action": "type", "text": "x"}, _shot())


@pytest.mark.parametrize("goal, new", [
    ("in a new TextEdit document write a list", True), ("make a note about the trip", True), ("open a blank page", True),
    ("ek naya note banao", True), ("write a new note about the trip", True), ("create me a new spreadsheet", True),
    ("replace the greeting in my note with a new message", False), ("reply to the new email from Sam", False),
    ("open the new file from Sam", False), ("change the title to a new page title", False)])
def test_which_requests_are_for_a_new_document(goal, new):
    assert bool(op._ASKS_NEW.search(goal)) is new


def test_an_empty_page_or_another_request_is_not_held_up(monkeypatch, page):
    _run_for(monkeypatch, "write a new note about the trip")
    op.act({"action": "type", "text": "Trip"}, _shot())
    page["AXValue"] = "Trip"
    op.act({"action": "type", "text": "Day 1"}, _shot())
    _run_for(monkeypatch, "replace the text with hello")
    op.act({"action": "type", "text": "hello", "at": "all"}, _shot())
    assert page["typed"] == ["Trip", "Day 1", "hello"]


# --- "the one I watched" -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("goal, back", [
    ("open the latest episode of the show that I have watched", True), ("open the article I was reading", True),
    ("continue watching the red kettle", True), ("wo video kholo jo maine kal dekhi thi", True),
    ("open the page I'd opened yesterday", True), ("I want to open the news", False), ("read my mail", False),
    ("can you watch the download", False), ("close all the tabs I have open", False), ("the show I'm watching", True),
    ("open the article I had open", True), ("move the file I left on the Desktop", False)])
def test_what_they_did_before_is_looked_up_in_the_history(monkeypatch, goal, back):
    ask = [_call("finish", status="ask", words="Which one?")]
    rig = Rig(monkeypatch, [ask, [_act({"action": "find", "text": "red kettle"})], ask])
    brain = lb.GeminiLiveBrain(goal)
    first = brain.decide(_shot(), "")
    assert ("history" in rig.turns[0].text) is back
    assert first["action"] == ("invalid" if back else "ask")
    if back:
        assert brain.decide(_shot(), "")["action"] == "find" and brain.decide(_shot(), "")["action"] == "ask"
    brain.close()


def test_talking_instead_of_acting_is_cut_short(monkeypatch):
    import asyncio
    clock = [0.0]

    def tick():
        clock[0] += 0.4
        return clock[0]
    monkeypatch.setattr(lb, "time", types.SimpleNamespace(monotonic=tick))
    brain, step, talk = lb.GeminiLiveBrain("x"), _act({"action": "wait"}), _message(talk=True)
    brain._session = _Session(*[talk] * 9, _message(end=True), _message(step))
    assert asyncio.run(brain._answer()) == [] and len(brain._session.messages) > 4      # not all of it was heard
    assert asyncio.run(brain._answer()) == [step]                                       # what was left of it is skipped


def test_a_search_box_on_the_way_is_not_the_new_document(monkeypatch, page):
    _run_for(monkeypatch, "make a new note about the trip")
    page["AXRole"] = "AXTextField"
    op.act({"action": "type", "text": "notes"}, _shot())
    page.update(AXRole="AXTextArea", AXValue="my old text")
    with pytest.raises(ValueError, match="new one"):
        op.act({"action": "type", "text": "Trip", "at": "all"}, _shot())


def test_verify_takes_its_words_from_wherever_they_are():
    for field in ("text", "find", "name"):
        assert lb.to_action([_act({"action": "verify", field: "20 degrees"})], (9, 9))[0]["text"] == "20 degrees"
