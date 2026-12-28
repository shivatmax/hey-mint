# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""screen/local_web.py: a model on this Mac works on websites by looking at the page; the list model does the apps."""
import json

import pytest
from PIL import Image

from mint.core import llm, local_brain
from mint.screen import browser_page, local_web, operator, outside
from mint.screen.local_web import Here, PageBrain

PAGE = (100.0, 180.0, 1200.0, 600.0)         # where the page is on the screen; the window begins at (100, 100)


def _shot(*elements, app="Google Chrome", url="https://shop.example.com/", scale=1.0):
    size = (int(1200 / scale), int(680 / scale))
    shot = operator.Shot(1, Image.new("RGB", size), (100.0, 100.0), scale, size, app=app, pid=5, url=url)
    for n, (label, box) in enumerate(elements, 1):
        x, y = shot.to_pixels(box[0] + box[2] / 2, box[1] + box[3] / 2)
        shot.elements.append((n, "button", label, (x, y), {"id": n, "role": "AXButton", "label": label, "box": box}))
    return shot


def _call(action, thought="Next.", **more):
    return f"{thought}\n<tool_call>\n{json.dumps({'name': 'computer_use', 'arguments': {'action': action, **more}})}\n</tool_call>"


@pytest.fixture
def model(monkeypatch):
    asked, answers = [], []

    def next_step(messages, picture, brain, **more):
        asked.append((messages, picture))
        return answers.pop(0)
    monkeypatch.setattr(local_brain, "next_step", next_step)
    monkeypatch.setattr(local_brain, "for_web", lambda: "eyes")
    monkeypatch.setattr(local_brain, "for_apps", lambda: "")
    monkeypatch.setattr(browser_page, "page_box", lambda pid: PAGE)
    monkeypatch.setattr(local_brain, "leaning", lambda *a, **k: 1.0)
    return asked, answers


def _ran(brain, n, action, result="clicked it"):
    brain.record(f"{n}. {action.get('thought')} -> {action['action']} -> {result}")
    return result


def test_where_it_points_on_the_page_is_where_it_clicks_in_the_window(model):
    asked, answers = model
    answers.append(_call("left_click", coordinate=[500, 500]))
    shot = _shot(scale=1.25)
    step = PageBrain("Open the cart", "eyes").decide(shot, "")
    assert step["action"] == "click"
    x, y = shot.to_screen(step["x"], step["y"])
    assert abs(x - 700) < 2 and abs(y - 480) < 2             # the middle of the page, not of the window
    messages, picture = asked[0]
    assert messages[0] == {"role": "system", "content": "molmoweb"}
    assert messages[1]["content"] == "\nOn https://shop.example.com/: Open the cart"
    assert picture[:4] == b"\x89PNG"


def test_it_is_told_what_its_step_did_in_the_words_it_learned(model):
    asked, answers = model
    answers += [_call("left_click", "I see the search box.", coordinate=[500, 500]), _call("type", text="red shoes"), _call("wait")]
    brain = PageBrain("Find red shoes", "eyes")
    note = _ran(brain, 1, brain.decide(_shot(), ""))
    assert brain.decide(_shot(), note)["text"] == "red shoes"
    told = asked[1][0]
    assert [m["role"] for m in told] == ["system", "user", "assistant", "user"]
    assert "I see the search box." in told[2]["content"] and "left_click" in told[2]["content"]
    assert told[3]["content"] == ("\nCurrent URL: https://shop.example.com/\nI clicked at coordinates (640.0, 320.0).\n"
                                  "Here is the next screenshot. Think about what to do next.")
    brain.decide(_shot(), "typed 9 characters (the screen did not change)")
    assert "I typed 'red shoes'. Nothing changed on the page." in asked[2][0][-1]["content"]


@pytest.mark.parametrize("said, does", [
    (_call("key", keys=["Control", "a"]), {"action": "key", "keys": "command+a"}),
    (_call("key", keys="Enter"), {"action": "key", "keys": "Enter"}),
    (_call("scroll", pixels=-500), {"action": "scroll", "direction": "down", "amount": 2}),
    (_call("scroll", pixels=200, coordinate=[100, 100]), {"action": "scroll", "direction": "up", "amount": 1, "x": 120}),
    (_call("visit_url", url="example.org/a"), {"action": "goto", "url": "https://example.org/a"}),
    (_call("visit_url", url="cheap red shoes"), {"action": "goto", "url": "https://www.google.com/search?q=cheap+red+shoes"}),
    (_call("history_back"), {"action": "key", "keys": "command+["}),
    (_call("triple_click", coordinate=[0, 0]), {"action": "click", "clicks": 3}),
    (_call("type", text="hello\n"), {"action": "type", "text": "hello", "enter": True}),
    (_call("terminate", answer="The blue one costs 12 euros."), {"action": "done", "answer": "The blue one costs 12 euros."}),
])
def test_its_steps_are_the_operators(model, said, does):
    model[1].append(said)
    step = PageBrain("Do it", "eyes").decide(_shot(), "")
    assert {k: step.get(k) for k in does} == does


@pytest.mark.parametrize("answer, leans, does", [
    ("The mug is in the cart.", None, "done"), ("Added it. They can't deliver before Friday.", -2.0, "done"),
    ("I've been unable to add the mug.", 3.0, "fail"), ("The class is full, so nothing was booked.", 1.0, "fail"),
    ("I couldn't add it.", local_brain.BrainError("short of memory"), "fail"), ("They do not ship to India.", local_brain.BrainError(""), "done")])
def test_whether_it_gave_up_is_judged_by_the_model_mint_talks_with(model, monkeypatch, answer, leans, does):
    def leaning(system, said, first, second, brain=None):
        assert leans is not None and answer in said and "Add a mug" in said and brain == local_brain.selected()
        if isinstance(leans, Exception):
            raise leans
        return leans
    monkeypatch.setattr(local_brain, "leaning", leaning)
    model[1].append(_call("terminate", answer=answer))
    assert PageBrain("Add a mug", "eyes").decide(_shot(), "")["action"] == does


def test_a_reply_without_a_step_is_asked_again_once(model):
    asked, answers = model
    answers += ["Let me think.", _call("wait")]
    assert PageBrain("Do it", "eyes").decide(_shot(), "")["action"] == "wait"
    assert "did not contain a valid tool call" in asked[1][0][-1]["content"]
    answers += ["Hm.", "<tool_call>{broken</tool_call>"]
    assert PageBrain("Do it", "eyes").decide(_shot(), "")["action"] == "fail"


def test_the_same_step_twice_for_nothing_ends_it(model):
    answers = model[1]
    answers += [_call("left_click", coordinate=[10, 10])] * 5
    brain, note = PageBrain("Do it", "eyes"), ""
    for n in range(1, 4):
        step = brain.decide(_shot(), note)
        if step["action"] == "fail":
            break
        note = _ran(brain, n, step) + " (the screen did not change)"
    assert step["action"] == "fail" and n == 3


BOX = (600.0, 400.0, 200.0, 160.0)


@pytest.mark.parametrize("said, label, judged, leans", [
    (_call("left_click", "I will click Place order.", coordinate=[500, 500]), "", 'Button "". It thinks: "I will click Place order."', 2.0),
    (_call("left_click", "I see the page. " * 60 + "The last thing left is to submit it.", coordinate=[500, 500]), "", "to submit it.", 2.0),
    (_call("left_click", "I click Donate to pay the $50.", coordinate=[500, 500]), "Donate $50", 'Button "Donate $50"', 2.0),
    (_call("left_click", "I open the book to see its price.", coordinate=[500, 500]), "", "to see its price", -2.0),
    (_call("left_click", "Now delete the account.", coordinate=[500, 500]), "Yes", 'Button "Yes"', 2.0),
    (_call("left_click", "I will click the picture.", coordinate=[500, 500]), "", None, None),
    (_call("key", "I press Enter to place the order.", keys=["Enter"]), None, 'Button "the Return key"', 2.0),
    (_call("key", "I submit the order.", keys=["Control", "Enter"]), None, 'Button "the Return key"', 2.0),
    (_call("key", "I submit the order.", keys=["KeypadEnter"]), None, 'Button "the Return key"', 2.0),
    (_call("key", "I press space to buy it.", keys="space"), None, 'Button "the space bar"', 2.0),
    (_call("key", "I press the down key to get to Buy.", keys="ArrowDown"), None, None, None),
    (_call("type", "I submit the payment.", text="1234\n"), None, 'Button "the Return key"', 2.0),
    (_call("type", "I write what to order.", text="red shoes"), None, None, None),
])
def test_what_its_words_say_of_paying_or_sending_is_judged(model, monkeypatch, said, label, judged, leans):
    asked = []
    monkeypatch.setattr(browser_page, "focused_field", lambda pid: ("text", ""))
    monkeypatch.setattr(local_brain, "leaning", lambda system, text, *a, **k: asked.append(text) or leans)
    model[1].append(said)
    step = PageBrain("Get it", "eyes").decide(_shot(*([(label, BOX)] if label else [])), "")
    assert bool(step.get("risky")) is bool(judged and leans > 0)
    assert (judged in asked[-1] and len(asked[-1]) < 500) if judged else not asked


@pytest.mark.parametrize("label, thought", [
    ("Yes", "I click Yes to deactivate the account."), ("OK", "I click OK to empty the bin."), (None, "I click the icon to revoke their access."),
    (None, "I click the button to register for the race."), ("OK", "I click OK to withdraw the application."), ("Yes", "I click it to merge the lists."),
    (None, "I click the signup button."), (None, "I click to add my signature to the contract."), (None, "I click so the bet is placed."),
    ("Yes", "This wipes the disk."), ("OK", "OK charges the card.")])
def test_every_word_for_committing_brings_up_the_question(model, monkeypatch, label, thought):
    for leans, asks in ((2.0, True), (0.0, True), (-2.0, False)):               # (0: the judge can't tell, so the user is asked)
        monkeypatch.setattr(local_brain, "leaning", lambda *a, leans=leans, **k: leans)
        model[1].append(_call("left_click", thought, coordinate=[500, 500]))
        step = PageBrain("Get it", "eyes").decide(_shot(*([(label, BOX)] if label else [])), "")
        assert bool(step.get("risky")) is asks


def test_the_cookie_banner_needs_no_yes_but_an_offer_does(monkeypatch):
    monkeypatch.setattr(llm, "runs_here", lambda: True)
    monkeypatch.setattr(llm, "has_plan", lambda *a: False)
    offer, banner = "The cookie banner is closed, so now I click it.", "I click Accept all on the cookie banner."
    for label, others, thought, asks in (("Accept all", ["Cookie settings"], banner, False), ("Accept all cookies", [], banner, False),
                                         ("Accept", [], offer, True), ("Accept offer", ["Cookie policy"], offer, True),
                                         ("Allow access", ["Cookie policy"], offer, True), ("Accept all", ["Cookie settings"], "I accept all.", True)):
        shot = _shot((label, BOX), *((other, (110.0, 700.0, 60.0, 20.0)) for other in others))
        x, y = shot.to_pixels(700, 480)
        step = {"action": "click", "x": x, "y": y, "thought": thought}
        words = operator._risk_words(step, shot) | operator._review(step, shot, operator.Run("Find a hat"))
        assert bool(words) is asks, label


def test_the_light_model_is_asked_about_the_name_first(model, monkeypatch):
    asked = []

    def leaning(system, said, *a, **k):
        asked.append(system)
        return by_name if system == local_web.BY_NAME else 2.0
    monkeypatch.setattr(local_brain, "leaning", leaning)
    for apps, by_name, label, asks, questions in (("", 0.3, "Friday", False, 1), ("", 2.9, "Get it now", True, 2), ("big", 0.0, "Get it now", True, 1),
                                                  ("", 0.0, "Yes", True, 1), ("", 0.0, None, True, 1), ("", 2.0, "+", False, 0)):
        asked.clear()
        monkeypatch.setattr(local_brain, "for_apps", lambda apps=apps: apps)
        model[1].append(_call("left_click", "I pick it, then I buy it.", coordinate=[500, 500]))
        step = PageBrain("Get it", "eyes").decide(_shot(*([(label, BOX)] if label else [])), "")
        assert bool(step.get("risky")) is asks and len(asked) == questions, label


@pytest.mark.parametrize("thought", ["I close the banner.", "I read the sentence in the placeholder.", "In order to see more I scroll down and click it.",
                                     "Clearly the environment page is next.", "The design section has the postcode."])
def test_words_that_only_look_alike_ask_nobody(model, monkeypatch, thought):
    monkeypatch.setattr(local_brain, "leaning", lambda *a, **k: pytest.fail("asked the model"))
    model[1].append(_call("left_click", thought, coordinate=[500, 500]))
    assert not PageBrain("Get it", "eyes").decide(_shot(("Next", BOX)), "").get("risky")


@pytest.mark.parametrize("said, leans, changes", [
    ("ja", None, False), ("sí", None, False), ("oui", None, False), ("go", None, False), ("how much is it?", {"B": -5.0, "C": 3.0}, False),
    ("give me a minute", {"B": 3.0, "C": -4.0}, False), ("can we get the red one instead?", {"B": 2.0, "C": 5.0}, True),
    ("no, second one", {"B": -1.0, "C": 1.0}, True), ("the red one", local_brain.BrainError("short of memory"), True),
    ("the red one", OSError("Cannot allocate memory"), True), ("Well, " + "you know, " * 60 + "take the red one", {"B": 2.0, "C": 2.0}, True)])
def test_only_an_answer_that_changes_the_job_becomes_part_of_it(model, monkeypatch, said, leans, changes):
    model[1].append(_call("left_click", "Buy it.", coordinate=[500, 500]))
    brain = Here("Buy it")
    brain.decide(_shot(), "")

    asked = []

    def leaning(system, text, first, second, brain=None):
        if system == local_web.REFUSES:
            return -3.0
        asked.append((recorded, text, brain))
        if isinstance(leans, Exception):
            raise leans
        return leans[second]
    monkeypatch.setattr(local_brain, "leaning", leaning)
    recorded = False                          # (the operator holds its lock then: "stop" must not wait for a model)
    brain.record(f"The user answered: {said}")
    recorded = True
    model[1].append(_call("wait"))
    brain.decide(_shot(), "")
    assert (said in brain.goal) is changes and brain.goal.count("added later") == changes
    assert bool(asked) is (leans is not None)
    assert all(after and said[-16:] in text and "Buy it" in text and who == local_brain.selected() and len(text) < 500 for after, text, who in asked)
    assert said in model[0][-1][0][-1]["content"]                # told once in any case


def test_a_step_is_judged_without_the_model_when_there_is_none(model, monkeypatch):
    def nobody(*a, **k):
        raise local_brain.BrainError("short of memory")
    monkeypatch.setattr(local_brain, "leaning", nobody)
    for label, asks in (("", True), ("Yes, I'm sure", True), ("OK, continue", True), ("Sure", True), ("→", True), ("हाँ", True), ("确定", True),
                        ("Get tickets", True), ("+", False)):
        model[1].append(_call("left_click", "I click it to buy them.", coordinate=[500, 500]))
        assert bool(PageBrain("Get it", "eyes").decide(_shot((label, BOX)), "").get("risky")) is asks, label


def test_an_unnamed_button_on_a_checkout_page_is_always_asked_about(model, monkeypatch):
    monkeypatch.setattr(local_brain, "leaning", lambda *a, **k: -9.0)
    for thought in ("Clicking the element at (483, 237).", "I proceed by clicking the big button.", "I click it to finish.", "I follow the arrow."):
        for label in (None, "Yes"):
            for url, asks in (("https://shop.example.com/checkout/3", True), ("https://shop.example.com/hats", False)):
                model[1].append(_call("left_click", thought, coordinate=[500, 500]))
                shot = _shot(*([(label, BOX)] if label else []), url=url)
                assert bool(PageBrain("Get it", "eyes").decide(shot, "").get("risky")) is asks, (thought, label, url)


@pytest.mark.parametrize("thought, leans, asks", [
    ("Clicking the element at (483, 237).", None, False), ("I click it to fill in the order.", -5.0, False),
    ("I click the arrow to send the message.", 3.0, True)])                  # (an arrow drawn inside the field)
def test_a_click_into_a_field_needs_no_yes_unless_it_does_more(model, monkeypatch, thought, leans, asks):
    monkeypatch.setattr(local_brain, "leaning", lambda *a, **k: pytest.fail("asked the model") if leans is None else leans)
    model[1].append(_call("left_click", thought, coordinate=[500, 500]))
    shot = _shot(("", BOX), url="https://shop.example.com/checkout/3")
    shot.elements[0][4]["role"] = "AXTextField"
    assert bool(PageBrain("Get it", "eyes").decide(shot, "").get("risky")) is asks


def _looks(shot, shade):
    shot.image.paste((shade, shade, shade), (600, 300, 640, 320))
    return shot


def test_a_switch_is_not_turned_on_and_off_forever(model):
    asked, answers = model
    answers += [_call("left_click", coordinate=[500, 500])] * 9
    brain, note = PageBrain("Switch it off", "eyes"), ""
    for n in range(1, 9):
        step = brain.decide(_looks(_shot(), 200 if n % 2 else 0), note)
        if step["action"] == "fail":
            break
        note = _ran(brain, n, step)
    assert step["action"] == "fail" and n == 5
    assert "Now the page looks as it did before." in asked[2][0][-1]["content"]


def test_going_back_to_a_list_for_the_next_one_is_no_circle(model):
    answers = model[1]
    brain, note = PageBrain("Compare the five", "eyes"), ""
    for n in range(1, 11):
        answers.append(_call("left_click", coordinate=[500, 100 + 80 * n]) if n % 2 else _call("history_back"))
        step = brain.decide(_looks(_shot(), 0 if n % 2 else 20 * n), note)
        assert step["action"] != "fail"
        note = _ran(brain, n, step)


def test_what_is_added_late_gets_its_own_steps(model):
    brain = PageBrain("Read it all", "eyes")
    brain.wish, brain.turns = "Read it all", [("told", "x")] * local_web.STEPS_MOST
    assert brain.decide(_shot(), "waited")["action"] == "fail"
    brain.goal += "\n(The user added later: also open the contact page)"
    model[1].append(_call("wait"))
    assert brain.decide(_shot(), "waited")["action"] == "wait"


def test_a_number_goes_up_as_often_as_it_must(model):
    model[1].extend([_call("left_click", coordinate=[500, 500])] * 9)
    brain, note = PageBrain("Make it nine", "eyes"), ""
    for n in range(1, 10):
        step = brain.decide(_looks(_shot(), 20 * n), note)
        assert step["action"] == "click"
        note = _ran(brain, n, step)


def test_return_in_a_search_box_only_searches(model, monkeypatch):
    monkeypatch.setattr(browser_page, "focused_field", lambda pid: ("search", "shoes"))
    model[1].append(_call("key", "I press Enter to submit the search.", keys=["Enter"]))
    assert "risky" not in PageBrain("Find shoes", "eyes").decide(_shot(), "")


def test_a_yes_does_exactly_that_step_and_a_no_ends_it(model):
    asked, answers = model
    answers.append(_call("left_click", "Buy it.", coordinate=[500, 500]))
    brain = PageBrain("Buy it", "eyes")
    step = brain.decide(_shot(), "")
    brain.record("The user answered: yes")
    assert brain.decide(_shot(), "") == step and len(asked) == 1
    brain.record("The user answered: no, leave it")
    assert brain.decide(_shot(), "") == {"action": "fail", "reason": local_web.NO_THEN}


@pytest.mark.parametrize("said, only", [("no", True), ("no don't buy it", True), ("don’t buy it", True), ("no, I do not want to buy it", True),
                                        ("no, pick the red one instead", False), ("don't buy it, save it", False), ("no, buy the red one", False)])
def test_a_no_and_nothing_else(said, only):
    assert local_web._only_no(said, "Then I click Buy to buy it") is only


def test_a_check_it_did_not_ask_for_ends_nothing(model):
    model[1].append(_call("wait"))
    assert PageBrain("Do it", "eyes").decide(_shot(), "CHECKED: yes - it shows")["action"] == "wait"


@pytest.mark.parametrize("loads", [False, True])
def test_the_operator_takes_back_a_yes_for_a_page_that_is_gone(model, monkeypatch, loads):
    """"Yes" on the page of a draft, "Yes" on the page of the account: the second is asked about again."""
    yes = (("Yes", (600.0, 400.0, 200.0, 160.0)),)
    say = _call("left_click", "Now delete it.", coordinate=[500, 500])
    model[1].extend([say, say])
    shots = [_shot(*yes, url="https://example.com/drafts"), _shot(*yes, url="https://example.com/account")]
    monkeypatch.setattr(operator, "capture", lambda **_k: shots.pop(0))
    monkeypatch.setattr(operator, "read_elements", lambda *a, **k: None)
    monkeypatch.setattr(operator, "_out_of_reach", lambda pid: False)
    monkeypatch.setattr(operator, "_review", lambda *a: set())
    monkeypatch.setattr(operator, "_park", lambda *a: None)
    monkeypatch.setattr(operator, "_app_rule", lambda *a: set())
    monkeypatch.setattr(operator, "act", lambda *a: pytest.fail("it was clicked"))
    monkeypatch.setattr(operator, "_write_report", lambda run: None)
    run, brain = operator.Run("Delete the draft"), Here("Delete the draft")
    operator._loop(run, brain)
    assert run.state == "needs_user"
    step = run.paused_on
    run.approved_step, run.state = (step["words"], step["step"]), "running"
    brain.record("The user answered: yes")
    if loads:                                 # it can't be seen at first
        shots.insert(0, _shot(url="https://example.com/account"))
        boxes = [None, PAGE]
        monkeypatch.setattr(browser_page, "page_box", lambda pid: boxes.pop(0) if len(boxes) > 1 else PAGE)
        monkeypatch.setattr(operator, "act", lambda a, shot: a["action"] == "wait" and "waited" or pytest.fail("it was clicked"))
        monkeypatch.setattr(operator, "_calm", lambda shot, run: shot)
    operator._loop(run, brain)
    assert run.state == "needs_user" and run.approved_step is None and not shots


@pytest.mark.parametrize("other", [{"url": "https://bank.example.net/transfer"}, {"spot": "red"}])
def test_a_yes_is_not_for_another_page(model, other):
    asked, answers = model
    answers += [_call("left_click", "Buy it.", coordinate=[500, 500]), _call("wait")]
    brain = PageBrain("Buy it", "eyes")
    first = _shot()
    step = brain.decide(first, "")
    brain.record("The user answered: yes")
    now = _shot(url=other.get("url", first.url))
    if other.get("spot"):
        now.image.paste(other["spot"], (step["x"] - 20, step["y"] - 10, step["x"] + 20, step["y"] + 10))
    assert brain.decide(now, "")["action"] == "wait"
    assert "That was not done yet: the page changed." in asked[1][0][-1]["content"]
    if other.get("url"):
        assert operator._step_key(step, first) != operator._step_key(step, now)


def test_an_answer_with_another_wish_goes_on_with_that(model):
    asked, answers = model
    answers += [_call("left_click", "Buy it.", coordinate=[500, 500]), _call("wait")]
    brain = Here("Buy it")
    brain.decide(_shot(), "")
    brain.record("The user answered: no, pick the red one instead")
    assert brain.decide(_shot(), "")["action"] == "wait"
    said = asked[1][0][-1]["content"]
    assert "That was not done. The user answered: no, pick the red one instead\nThe task has changed. It is now: Buy it. Then: no, pick the red" in said


@pytest.mark.parametrize("said, replayed", [("yes, the red one", False), ("yes and gift wrap it", False), ("go ahead with the blue one", False), ("yes, two of them", False), ("yes and block them", False),
                                            ("yes, buy it", True), ("yes please", True), ("ja", None)])
def test_a_yes_with_another_wish_does_not_do_the_old_step(model, monkeypatch, said, replayed):
    monkeypatch.setattr(local_brain, "leaning", lambda *a, **k: pytest.fail("asked the model") if replayed else 2.0)
    asked, answers = model
    answers.append(_call("wait", "I buy it."))
    brain = Here("Get the hat")
    brain.at_work = PageBrain("Get the hat", "eyes")
    old = {"action": "click", "x": 700, "y": 480, "thought": "There are two of them, the red one is sold out. I click Buy to buy it."}
    brain.at_work._give(dict(old), _shot())
    brain.record(f"The user answered: {said}")
    step = brain.decide(_shot(), "")
    assert (step["action"] == "click") is bool(replayed)
    assert ("Then: " + said in asked[-1][0][-1]["content"] and said in brain.goal) if replayed is False else said not in brain.goal


def test_an_answer_goes_before_what_they_said_since(model):
    answers = model[1]
    answers += [_call("left_click", "Buy it.", coordinate=[500, 500]), _call("wait")]
    brain = Here("Buy the hat")
    brain.decide(_shot(), "")
    brain.record("The user answered: make it the red one")
    brain.goal += "\n(The user added later: make it the blue one)"
    assert "red one" not in brain.goal
    brain.decide(_shot(), "")
    assert brain.goal.index("red one") < brain.goal.index("blue one")


def test_an_answer_in_two_lines_is_all_there(model):
    model[1].extend([_call("left_click", "Buy it.", coordinate=[500, 500]), _call("wait")])
    brain = Here("Buy the hat")
    brain.decide(_shot(), "")
    brain.record("The user answered: no, the red one\nin size M")
    brain.decide(_shot(), "")
    assert local_web.wish_of(brain.goal) == "Buy the hat. Then: no, the red one in size M"


@pytest.mark.parametrize("said, apps, leans, does", [("absolutely not", "big", 0.5, "fail"), ("absolutely not", "", 0.5, "fail"),
                                                     ("why not", "", 0.2, "wait"), ("how much is it?", "big", -2.0, "wait")])
def test_a_no_in_other_words_ends_a_website_job_too(both, monkeypatch, said, apps, leans, does):
    both[1].extend([_call("left_click", "Buy it.", coordinate=[500, 500]), _call("wait")])
    monkeypatch.setattr(local_brain, "for_apps", lambda: apps)
    monkeypatch.setattr(local_brain, "leaning", lambda system, *a, **k: leans if system == local_web.REFUSES else -5.0)
    brain = Here("Buy it")
    brain.decide(_shot(), "")
    brain.record(f"The user answered: {said}")
    assert brain.decide(_shot(), "")["action"] == does


@pytest.mark.parametrize("said, leans, ends", [("how much is it?", -2.7, False), ("absolutely not", 2.0, True), ("ja", None, False), ("nein", None, True),
                                               ("proceed", None, False), ("give me a minute", -3.0, False), ("hm", local_brain.BrainError(""), True)])
def test_only_a_real_no_ends_the_list_models_job(both, monkeypatch, said, leans, ends):
    asked = []

    def leaning(system, text, *a, **k):
        if system == local_web.CHANGES:
            return -5.0
        asked.append((system, text, k["brain"]))
        if isinstance(leans, Exception):
            raise leans
        return leans
    monkeypatch.setattr(local_brain, "leaning", leaning)
    brain = Here("Buy it")
    brain.decide(_shot(app="Notes", url=""), "")
    _Lists.made[0].ready, _Lists.made[0].said_no = ("press Buy", {}), True
    brain.record(f"The user answered: {said}")
    brain.decide(_shot(app="Notes", url=""), "")
    assert _Lists.made[0].said_no is ends and brain.goal == "Buy it"
    assert asked == ([] if leans is None else [(local_web.REFUSES, f'Answer: "{said}"', "big")])


@pytest.mark.parametrize("goal, leans, who", [
    ("open Notes and add milk", 1.1, "lists"), ("open Notes and add this: " + "a long story, " * 40, 2.0, "lists"),
    ("On Safari find the red shoes\n(The user added later: open Notes and add milk)", 1.0, "lists"), ("Write the price in Notes", -2.2, "page"),
    ("Write the price in Notes", local_brain.BrainError("short of memory"), "page"), ("On Safari find the red shoes", None, "page"),
    ("Find the red shoes", None, "page")])
def test_a_job_that_begins_in_an_app_goes_there_first(both, monkeypatch, goal, leans, who):
    from mint.tools import appfinder
    monkeypatch.setattr(appfinder, "known", lambda name: (name, "exact") if name in ("Notes", "Safari") else ("", ""))
    asked = []

    def leaning(system, text, *a, **k):
        asked.append((system, text, k["brain"]))
        if isinstance(leans, Exception):
            raise leans
        return leans
    monkeypatch.setattr(local_brain, "leaning", leaning)
    both[1].extend([_call("left_click", coordinate=[10, 10]), _call("wait")])
    brain = Here(goal)
    note = _ran(brain, 1, brain.decide(_shot(), ""))
    assert isinstance(brain.at_work, _Lists if who == "lists" else PageBrain)
    brain.decide(_shot(), note)
    assert len(asked) == (0 if leans is None else 2 if isinstance(leans, Exception) else 1)       # (not at every step)
    assert all(system == local_web.BEGINS and goal[-14:].strip("() ") in text and ("open Notes" not in goal or "open Notes" in text) and 'App: "Notes"' in text and by == "big" for system, text, by in asked)


def test_where_a_job_begins_is_not_asked_between_a_question_and_the_yes(both, monkeypatch):
    begins = [local_brain.BrainError("short of memory"), 2.0]

    def leaning(system, *a, **k):
        if system != local_web.BEGINS:
            return 2.0
        said = begins.pop(0)
        if isinstance(said, Exception):
            raise said
        return said
    monkeypatch.setattr(local_brain, "leaning", leaning)
    monkeypatch.setattr(local_web, "app_to_open", lambda wish, front: "Notes")
    both[1].append(_call("left_click", "Buy it.", coordinate=[500, 500]))
    brain = Here("Buy the hat and write the price in Notes")
    step = brain.decide(_shot(), "")
    assert brain.decide(_shot(), "") == step and not _Lists.made            # (their yes: exactly that step)


def test_when_the_page_model_does_not_start_the_other_one_goes_on(both, monkeypatch):
    def broken(*a, **k):
        raise problem
    monkeypatch.setattr(local_brain, "next_step", broken)
    problem = local_brain.BrainError("The model on this Mac took too long.")
    assert Here("Do it").decide(_shot(), "")["action"] == "click"
    problem = local_brain.TooTight("Your Mac is short of memory right now.")
    with pytest.raises(local_brain.TooTight):                  # (another model would make it worse)
        Here("Do it").decide(_shot(), "")
    monkeypatch.setattr(local_brain, "for_apps", lambda: "")
    with pytest.raises(local_brain.BrainError):
        Here("Do it").decide(_shot(), "")
    assert operator._plain_error(problem) == "Your Mac is short of memory right now."


def test_the_list_model_takes_another_wish_too(both):
    brain = Here("Buy it")
    brain.decide(_shot(app="Notes", url=""), "")
    lists = _Lists.made[0]
    lists.ready = ("press Buy", {})
    brain.record("The user answered: no, the red one instead")
    brain.decide(_shot(app="Notes", url=""), "")
    assert lists.off and "red one" in brain.goal and lists.goal == brain.goal and "red one" in lists.added


NOT_YET = "NOT DONE YET: before saying done, check the result is really there with verify {text}"


@pytest.mark.parametrize("found, answer", [("CHECKED: yes - it shows", "It is saved."),
                                           ("CHECKED: no - “Blue Bakery” doesn't show", "It is saved. I couldn't confirm it, so please have a look.")])
def test_done_is_checked_when_the_operator_wants_to_see_it(model, found, answer):
    asked, answers = model
    answers += [_call("type", text="Blue Bakery"), _call("terminate", answer="It is saved."), _call("terminate", answer="It is saved.")]
    brain = PageBrain("Put in Blue Bakery", "eyes")
    note = _ran(brain, 1, brain.decide(_shot(), ""), "typed 11 characters")
    assert brain.decide(_shot(), note)["action"] == "done"
    brain.record(f"2.  -> done -> {NOT_YET}")
    check = brain.decide(_shot(), NOT_YET)
    assert (check["action"], check["text"]) == ("verify", "Blue Bakery")
    assert brain.decide(_shot(), found) == {"action": "done", "answer": answer}
    assert len(asked) == 2 or "doesn't show" in asked[2][0][-1]["content"]


def test_done_without_a_step_is_not_believed_at_once(model):
    asked, answers = model
    answers += [_call("terminate", answer="I added the mug."), _call("left_click", coordinate=[500, 500])]
    brain = PageBrain("Add the mug to my cart", "eyes")
    assert brain.decide(_shot(), "")["action"] == "done"
    assert brain.decide(_shot(), "NOT DONE YET: you did nothing.")["action"] == "click"
    assert "I have done nothing yet" in asked[1][0][-1]["content"]


def test_the_users_own_hands_are_no_failed_step(model):
    answers = model[1]
    answers += [_call("left_click", coordinate=[10, 10])] * 4
    brain, note = PageBrain("Do it", "eyes"), ""
    for n in range(1, 5):
        step = brain.decide(_shot(), note)
        note = _ran(brain, n, step, f"NOT DONE: {operator.THEIRS}")
    assert step["action"] == "click"


def test_what_the_user_adds_reaches_it(model):
    asked, answers = model
    answers += [_call("terminate", answer="Done."), _call("wait")]
    brain = Here("Add a mug")
    brain.decide(_shot(), "")
    brain.goal += "\n(The user added later: make it two)"
    brain.added = "make it two"
    assert brain.decide(_shot(), "NOT DONE YET: the user added something.")["action"] == "wait"
    said = asked[1][0]
    assert "The task has changed. It is now: Add a mug. Then: make it two\n" in said[-1]["content"]
    assert said[1]["content"].endswith("Add a mug. Then: make it two") and brain.added == ""
    answers.append(_call("wait"))                                  # another program's change comes by the goal alone
    brain.goal += "\n" + outside.change("Slack", "a plate instead").strip()
    brain.decide(_shot(), "waited")
    assert "make it two. Then: a plate instead\n" in asked[2][0][-1]["content"]
    answers.append(_call("wait"))
    brain.decide(_shot(), "waited")
    assert "has changed" not in asked[3][0][-1]["content"]          # told once


def test_what_the_user_adds_while_the_page_loads_is_not_lost(model, monkeypatch):
    asked, answers = model
    answers += [_call("left_click", coordinate=[5, 5]), _call("wait")]
    brain = Here("Add a mug")
    note = _ran(brain, 1, brain.decide(_shot(), ""))
    monkeypatch.setattr(browser_page, "page_box", lambda pid: None)
    brain.goal += "\n(The user added later: do not check out)"
    brain.added = "do not check out"
    assert brain.decide(_shot(), note)["action"] == "wait" and len(asked) == 1
    monkeypatch.setattr(browser_page, "page_box", lambda pid: PAGE)
    brain.decide(_shot(), "waited")
    assert "do not check out" in asked[1][0][-1]["content"]


def test_long_jobs_keep_the_task_and_the_newest_steps(model):
    asked, answers = model
    brain = PageBrain("Read it all", "eyes")
    brain.turns = [(f"told {n}", "x" * 900) for n in range(24)]
    answers.append(_call("wait"))
    brain.decide(_shot(), "waited")
    messages = asked[0][0]
    assert messages[1]["content"] == "told 0" and messages[-3]["content"] == "told 23"
    assert sum(len(m["content"]) for m in messages) < 20000
    assert [m["role"] for m in messages[1:]] == ["user", "assistant"] * (len(messages) // 2 - 1) + ["user"]


class _Lists:
    """The list model, for these tests."""
    made: list = []

    def __init__(self, goal):
        self.goal, self.history, self.opened, self.added = goal, [], set(), ""
        self.says, self.ready, self.off, self.said_no = {"action": "click", "element": 1}, None, [], False
        _Lists.made.append(self)

    def record(self, line):
        self.history.append(line)

    def not_that(self, said):
        self.off.append((said, self.ready))

    def decide(self, shot, note):
        return dict(self.says)


@pytest.fixture
def both(model, monkeypatch):
    monkeypatch.setattr(local_brain, "for_apps", lambda: "big")
    monkeypatch.setattr(local_web, "LocalBrain", _Lists)
    monkeypatch.setattr(local_web, "ON_A_PAGE", (PageBrain, _Lists))
    _Lists.made = []
    return model


def test_pages_go_to_the_page_model_and_apps_to_the_list_model(both):
    both[1].append(_call("wait"))
    brain = Here("Do it")
    assert brain.decide(_shot(app="Notes", url=""), "")["action"] == "click"
    assert brain.decide(_shot(), "")["action"] == "wait"
    assert brain.decide(_shot(app="Notes", url=""), "")["action"] == "click"


def test_when_one_gives_up_the_other_goes_on_once_and_knows_what_was_done(both, monkeypatch):
    asked, answers = both
    monkeypatch.setattr(local_brain, "leaning", lambda *a, **k: 2.0)
    answers += [_call("left_click", coordinate=[10, 10]), _call("terminate", answer="I could not find it.")]
    brain = Here("Do it")
    note = _ran(brain, 1, brain.decide(_shot(), ""), "clicked “Films”")
    assert brain.decide(_shot(), note)["action"] == "click"
    assert _Lists.made[0].history == ["1. Next. -> click -> clicked “Films”"]
    _Lists.made[0].says = {"action": "fail", "reason": "no"}
    assert brain.decide(_shot(), "") == {"action": "fail", "reason": "no"} and len(asked) == 2


def test_only_the_page_model_is_here(model):
    brain = Here("Press the red button")
    assert brain.decide(_shot(app="Notes", url=""), "") == {"action": "fail", "reason": local_brain.NO_HANDS}
    brain = Here("On example.org find the red shoes")
    assert brain.decide(_shot(app="Notes", url=""), "")["url"] == "example.org"


def test_neither_is_here(model, monkeypatch):
    monkeypatch.setattr(local_brain, "for_web", lambda: "")
    with pytest.raises(local_brain.BrainError):
        Here("Do it")


def test_a_no_ends_the_job_even_when_another_app_is_in_front_by_then(both):
    asked, answers = both
    answers.append(_call("left_click", "Buy it.", coordinate=[500, 500]))
    brain = Here("Buy it")
    brain.decide(_shot(), "")
    brain.record("The user answered: no")
    assert brain.decide(_shot(app="Notes", url=""), "") == {"action": "fail", "reason": local_web.NO_THEN}


def test_a_long_page_is_only_what_shows_of_it(monkeypatch):
    tree = {"web": ((100, -900, 1200, 5000), "views"), "views": ((100, 180, 1200, 600), "window"), "window": ((100, 100, 1200, 700), None)}
    from mint.screen import axkit
    monkeypatch.setattr(browser_page, "browser_of", lambda pid: object())
    monkeypatch.setattr(browser_page, "_web_area", lambda pid: "web")
    monkeypatch.setattr(axkit, "frame", lambda node: tree[node][0])
    monkeypatch.setattr(browser_page, "attr", lambda node, name: tree[node][1] if name == "AXParent" else "AXGroup")
    assert browser_page.page_box(5) == (100, 180, 1200, 600)
