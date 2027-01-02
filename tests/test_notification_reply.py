# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A reply to a notification is sent only when the user's own words ask for it. Otherwise it is typed, left there, and Mint
asks. Before, the model's send=true was enough."""
from __future__ import annotations

import asyncio
import time
import types

import pytest

from mint.app import background, live, telegram
from mint.tools import notifications, wanted

ASKED = [                       # (what the user says, the reply the model wrote)
    ("reply to it saying on my way", "On my way"), ("can you reply to that saying I'm on my way", "I'm on my way!"), ("Hey Mint, reply to Alex: on my way.", "On my way."),
    ("reply yes", "Yes"), ("reply to Alex on my way", "On my way"), ("reply to him yes", "Yes"), ("reply to the second one saying sounds good", "Sounds good"), ("reply to that saying I'll send it tomorrow", "I'll send it tomorrow."),
    ("reply saying don't wait for me", "Don\u2019t wait for me"),
    ("reply to Alex saying no", "No"), ("reply saying not yet", "Not yet."),
    ("reply saying that works for me", "That works for me"), ("I want to reply to Alex saying hi", "Hi!"),
    ("respond to it saying I'm on my way", "I'm on my way"), ("respond with on my way", "On my way"), ("answer him saying yes", "Yes"),
    ("tell Alex I'm late", "I'm late"), ("reply to Alex Smith saying on my way", "On my way"), ("reply to the Messages one saying on my way", "On my way"), ("let Alex know I'm running late", "I'm running late"),
    ("message Alex that I'm late", "I'm late"), ("tell her I'll call later", "I'll call later"), ("tell him yes", "Yes"), ("tell Alex I'm late, sorry", "I'm late, sorry"),
    ("text him back on my way", "On my way"), ("text back on my way", "On my way"), ("write back that I'm on my way", "I'm on my way"),
    ("send him a message saying hi", "Hi"), ("send a reply saying hi", "Hi"), ("reply saying on my way please", "On my way"),
    ("reply to Alex saying on my way and send it", "On my way"), ("reply to it, saying on my way", "On my way"), ("reply to Alex and say on my way", "On my way"),
]
SEND_IT = ["send it", "yes send it", "send the reply", "go ahead and send", "send it to Alex", "send that please", "Yes, send it now.", "perfect, send it",
           "yep send it", "can you send it?"]
NOT_ASKED = [
    "what did I miss", "read my notifications", "anything from Slack?", "read the last reply", "what did Alex reply", "no",
    "did I reply to Alex", "should I reply to Alex", "what should I reply", "I'll reply later", "reply later", "reply to Alex tomorrow",
    "remind me to reply to Alex", "remind me to respond to Alex", "help me reply to this", "answer my question, who wrote to me",
    "did he respond", "how do I respond to this", "draft a reply saying on my way", "write a reply saying on my way", "email Alex the report",
    "send Sam an email about lunch", "don't send it", "no, don't send it", "dont send it", "don't reply", "don't respond to it",
    "reply but don't send it", "reply to it saying on my way but don't send it", "respond to it saying on my way but don't send it",
    "type the reply, I'll send it", "reply but let me send it", "send me my notifications", "send the notifications to my phone", "reply but show me first", "reply to it saying on my way, let me check it first",
    "reply to it saying on my way, actually don't", "reply to it saying on my way, never mind", "",
    # held back in a clause after the message
    *(f"reply to it saying on my way{end}" for end in (
        " but not yet", " but not now", " and wait for my go ahead", " but wait for my ok", " but let me check", " but hold it", ", I'll press send",
        ", I'll hit send myself", ", just type it", " but only after I approve", " but confirm with me first", " but leave it there",
        ", but only send it when I say", ". Actually, send it later", ", send in ten minutes", ", I changed my mind", ". Oh wait, that's wrong", " but don't let it go out",
        " as a draft", " after I've read it", " and I'll send", " if he asks again")),
    "when Alex texts, reply saying on my way", "if Alex asks, reply saying on my way", "is it OK to send it?", "click reply", "reply likh do, send main karunga",
    "remind me to call Sam and tell her I'm late", "send karne se pehle dikhao", "send mat karo",
    *(f"reply to him saying on my way{end}" for end in (
        ". Does that sound okay?", ", how does that sound?", ", run it by me", ", I want to hear it", ", say it back to me", ", ignore that", " rehne do", ", chhodo",
        " at 5", " on Monday", " this evening")),
    # somebody else
    "reply to Sam saying on my way", "tell Sam that I'm on my way", "send it to Sam", "send a message to Sam saying on my way",
    # no words for it: they are read to the user first
    "reply to it", "reply to Alex", "reply to Alex with something polite", "reply to her with an apology", "reply with a few options",
    "reply with whatever you think is best", "reply to the message that I got from Alex", "answer the question that the teacher asked",
    "reply, but only after I approve",
    # later
    "send it on Monday", "send it in an hour", "send it at 5", "reply to Alex next week", "reply to Alex in the evening",
    # something else is sent, or it is only spoken of
    "send the file to Alex", "send Alex the photos", "send a text to Bob", "send him a calendar invite", "send it to the trash", "what did Alex send",
    "Alex asked me to send the report", "I didn't ask you to send it", "I didn't say send it", "I need to reply to Alex at some point",
    "I need to text him back", "she asked me to text her back", "I should reply to Alex",
]
OFFERS = [
    "Shall I send it?", "Should I send it?", "Want me to send it?", "Okay to send?", "Would you like me to send the reply?",
    'I typed "On my way". Should I send it?', "It says: On my way. Send it?", "It says: On my way. Ready to send?",
    "I've typed: On my way. Send it to Alex?",
    "Shall I send it to Alex now?", 'Shall I send "On my way." to Alex?',
    "Should I send the reply to Alex Smith?", "Do you want me to send this?",
    'Alex asked "Where are you?" I typed "On my way". Shall I send it?',
]


@pytest.fixture
def mac(monkeypatch):
    """One Messages notification from Alex, in a made-up Notification Center: what was typed and pressed."""
    seen = types.SimpleNamespace(typed=[], pressed=[], kept=False)
    tree = {
        "window": {"AXChildren": ["banner", "field", "button"]},
        "banner": {"AXRole": "AXGroup"}, "field": {"AXRole": "AXTextField"},
        "button": {"AXRole": "AXButton", "AXDescription": "Send"},
    }

    class Panel:
        window, keep = "window", False

        def __enter__(self):
            return self

        def __exit__(self, *_):
            seen.kept = self.keep

    def put(element, name, value):
        if name == "AXValue":
            seen.typed.append(value)
        return 0
    monkeypatch.setattr(notifications, "_trusted", lambda: True)
    monkeypatch.setattr(notifications, "_Panel", Panel)
    monkeypatch.setattr(notifications, "_banners", lambda window: ["banner"])
    monkeypatch.setattr(notifications, "_item", lambda e: {"id": "1", "app": "Messages", "title": "Alex Smith", "subtitle": "",
                                                           "body": "Where are you?", "element": e})
    monkeypatch.setattr(notifications, "_attr", lambda e, name: tree[e].get(name))
    monkeypatch.setattr(notifications, "_named_action", lambda e, word: word)
    monkeypatch.setattr(notifications, "_perform", lambda e, action: seen.pressed.append((e, action)) or True)
    monkeypatch.setattr(notifications, "_ax", lambda: types.SimpleNamespace(AXUIElementSetAttributeValue=put))
    monkeypatch.setattr(notifications.time, "sleep", lambda s: None)
    seen.sent = lambda: ("button", "AXPress") in seen.pressed
    live.said("")
    notifications._sent_for.clear()
    monkeypatch.setattr(notifications, "_shown", ())
    yield seen
    live.said("")
    live.typed("")


def reply(text="On my way", send=True, **more):
    return notifications.tool({"action": "reply", "app": "Messages", "text": text, "send": send, **more})


def shown(mac, text="On my way", offer="Shall I send it?"):
    """Mint has typed the reply, left it there and asked."""
    live.typed("what did I miss")
    assert "NOT send" in reply(text)
    live.said(offer)
    mac.typed.clear()
    mac.pressed.clear()


def left_typed(mac, result, text="On my way"):
    return not mac.sent() and mac.typed == [text] and mac.kept and "NOT send" in result


@pytest.mark.parametrize("words, text", ASKED)
def test_sent_when_asked(mac, words, text):
    live.typed(words)
    assert reply(text).startswith("Sent") and mac.sent()


@pytest.mark.parametrize("words", NOT_ASKED)
def test_typed_but_not_sent_when_not_asked(mac, words):
    live.typed(words)
    assert left_typed(mac, reply())


@pytest.mark.parametrize("held", ["on my way but not yet", "on my way, I'll press send", "on my way and wait for my ok", "on my way, but don't send it",
                                  "on my way. Send it later"])
def test_an_order_to_mint_is_no_part_of_the_reply(mac, held):
    live.typed(f"reply to Alex saying {held}")
    assert left_typed(mac, reply(held), held)


@pytest.mark.parametrize("offer", OFFERS)
@pytest.mark.parametrize("answer, sent", [("yes", True), ("yeah, go ahead", True), ("send it", True), ("haan bhej do", True), ("हाँ", True), ("हाँ, भेज दो।", True), ("Sí.", True), ("मत भेजो", False), ("हाँ लेकिन बाद में", False), ("no", False), ("mat bhejo", False),
                                          ("don't send it", False), ("yes but don't send it", False),
                                          ("yes but make it later", False)])
def test_the_answer_to_mints_question(mac, offer, answer, sent):
    shown(mac, offer=offer)
    live.typed(answer)
    result = reply()
    assert mac.sent() if sent else left_typed(mac, result)


def test_a_yes_after_a_reply_that_is_a_question(mac):
    shown(mac, "Are you there?", 'I typed "Are you there?" to Alex. Shall I send it?')
    live.typed("yes")
    reply("Are you there?")
    assert mac.sent()


@pytest.mark.parametrize("offer", ["Should I read the rest?", "Does that look right, or should I change it?", "Want me to reply?",
                                   "Want me to reply to Alex?", "Should I send it or change it?", "Should I change it, or should I send it?", "Shall I delete it?",
                                   "Send it later?", "You have three messages.",
                                   "Should I send the file?", "Should I send Bob an email?", "Shall I send her the photos?",
                                   "Want me to send a calendar invite?", "Shall I send this notification to your phone?", "Should I send you a summary?",
                                   "Should I send it next week?", "Shall I send it on Monday?", "Should I send it at 5?", "Should I send it in an hour?",
                                   "Want me to reply now?", "Should I reply with something else?", "Want me to reply to the one from Alex Kumar Singh Junior?",
                                   "Shall I send it to the trash?", "Shall I send it to Sam?", "Want me to reply saying I can't make it?", "You don't want me to send it?", "Shall I send it? It also has your address."])
def test_a_yes_to_something_else(mac, offer):
    shown(mac, offer=offer)
    live.typed("yes")
    assert left_typed(mac, reply())


@pytest.mark.parametrize("offer, text", [
    ('I typed "Are you there?" to Alex. Send it?', "Are you there?"), ("It says: Are you there? Shall I send it?", "Are you there?"),
    ("Shall I send 'I'll call later' to Alex?", "I'll call later")])
def test_the_reply_read_out_in_the_question(mac, offer, text):
    shown(mac, text, offer)
    live.typed("yes")
    reply(text)
    assert mac.sent()


def test_an_old_request_asks_for_nothing_any_more(mac, monkeypatch):
    from mint.knowledge.learner import learner
    live.typed("reply to Alex saying on my way")
    monkeypatch.setattr(type(learner), "last_request", lambda self: "reply to Alex saying on my way", raising=False)
    monkeypatch.setattr(live, "_at", live._at - 600)
    assert left_typed(mac, reply())


def test_nor_does_the_last_one_before_mint_was_started(mac, monkeypatch):
    from mint.knowledge.learner import learner
    monkeypatch.setattr(type(learner), "last_request", lambda self: "reply to Alex saying on my way", raising=False)
    monkeypatch.setattr(live, "_text", "")
    monkeypatch.setattr(live, "_turn", 0)
    assert left_typed(mac, reply())


def test_a_long_request_is_judged_at_once():
    for words in ("reply to alex ", "send it , ", "what did ", "but ", "send it to ", "shall i send it "):
        started = time.process_time()
        for args in ((words * 2000, "", "", "hi"), ((words * 200)[:1990], "", "", "hi"), ("yes", "yes", words * 200 + "?", "hi")):
            wanted.gives_reply(args[0], args[3])
            wanted.agrees_to_send(*args)
        assert time.process_time() - started < 2, words


@pytest.mark.parametrize("offer, words", [("", "reply to Alex saying on my way"), ("Shall I send it?", "yes"), ("", "send it")])
def test_one_request_sends_one_reply(mac, offer, words):
    shown(mac, offer=offer)
    live.typed(words)
    reply()
    assert mac.sent()
    mac.pressed.clear()
    assert "NOT send" in reply() and not mac.sent()
    live.typed("send it")                                  # asked again
    reply()
    assert mac.sent()


def test_a_reply_that_could_not_be_sent_may_be_tried_again(mac, monkeypatch):
    live.typed("reply to Alex saying on my way")
    press = notifications._perform
    monkeypatch.setattr(notifications, "_perform", lambda e, action: e != "button")
    assert "Couldn't send" in reply()
    monkeypatch.setattr(notifications, "_perform", press)
    reply()
    assert mac.sent()


def test_a_job_sends_one_reply_too(mac, monkeypatch):
    live.typed("reply to Alex saying on my way")
    run = types.SimpleNamespace(id="once", task="reply to Alex", title="reply")
    background.remember_asker(run)
    monkeypatch.setattr(background, "schema_names", lambda: {"notifications"})
    args = {"action": "reply", "app": "Messages", "text": "On my way", "send": True}
    assert asyncio.run(background.call(run, "notifications", args)).startswith("Sent")
    assert "NOT send" in asyncio.run(background.call(run, "notifications", args))


@pytest.mark.parametrize("words", SEND_IT)
def test_send_it_sends_the_one_that_was_shown(mac, words):
    live.typed(words)
    assert "NOT send" in reply() and "NOT send" in reply() and not mac.sent()          # (not shown yet, nor by the model's second try)
    shown(mac)
    live.typed(words)
    reply()
    assert mac.sent()


@pytest.mark.parametrize("words", ["yes", "send it"])
def test_only_what_was_shown(mac, monkeypatch, words):
    shown(mac)
    live.typed(words)
    assert left_typed(mac, reply("I can't make it"), "I can't make it")
    shown(mac)
    item = notifications._item("banner")
    monkeypatch.setattr(notifications, "_item", lambda e: {**item, "id": "2"})          # another one came in
    live.typed(words)
    assert left_typed(mac, reply())


@pytest.mark.parametrize("words, text", [
    ("reply back", "I'll call you back"), ("reply to Alex back", "Will call you back"), ("reply to it now", "I'm on my way now"), ("reply Alex", "Hi Alex, sounds good!"),
    ("reply something", "Something came up"), ("tell Alex I'm late", "I'm running late, sorry!"), ("reply saying on my way", "On my way, love you"),
    ("reply to Alex Jones saying hi", "Hi"), ("reply to Al saying hi", "Hi"), ("reply to the Sam one saying hi", "Hi"), ("reply to the landlord saying hi", "Hi"),
    ("reply to the Slack one saying hi", "Hi")])
def test_only_the_users_own_words_to_whom_they_named(mac, words, text):
    live.typed(words)
    assert left_typed(mac, reply(text), text)


def test_a_word_to_one_person_is_not_for_their_group(mac, monkeypatch):
    item = notifications._item("banner")
    monkeypatch.setattr(notifications, "_item", lambda e: {**item, "subtitle": "Family trip"})
    for words in ("tell Alex I'm late", "tell him I'm late", "text her back I'm late", "send him a message saying I'm late"):
        mac.typed.clear()
        live.typed(words)
        assert left_typed(mac, reply("I'm late"), "I'm late")
    live.typed("reply to it saying I'm late")
    reply("I'm late")
    assert mac.sent()


def job(ident="j"):
    run = types.SimpleNamespace(id=ident, task="reply to Alex", title="reply")
    background.remember_asker(run)
    return run


def by(run, monkeypatch, text="On my way"):
    monkeypatch.setattr(background, "schema_names", lambda: {"notifications"})
    return asyncio.run(background.call(run, "notifications", {"action": "reply", "app": "Messages", "text": text, "send": True}))


@pytest.mark.parametrize("since", [["no, don't send it"], ["never mind"], ["stop"], ["don't send it", "what time is it"]])
def test_a_job_asks_once_the_user_has_said_more(mac, monkeypatch, since):
    live.typed("reply to Alex saying on my way")
    run = job()
    for words in since:
        live.typed(words)
    assert "NOT send" in by(run, monkeypatch) and not mac.sent()


@pytest.mark.parametrize("answer, sent", [("yes", True), ("no", False)])
@pytest.mark.parametrize("on_card", [True, False])
def test_a_job_may_ask_and_be_answered(mac, monkeypatch, answer, sent, on_card):
    live.typed("go through my notifications")
    run = job()
    assert "NOT send" in by(run, monkeypatch) and "NOT send" in by(run, monkeypatch)
    background.asks(run)
    if not on_card:
        live.said("Shall I send it?")
        live.typed(answer)
    background.heard_more(run, "Shall I send it?", answer if on_card else "", relayed=not on_card, passed=answer)
    by(run, monkeypatch)
    assert mac.sent() is sent


@pytest.mark.parametrize("no", ["no, don't send it", "never mind"])
def test_a_jobs_question_does_not_bring_the_old_words_back(mac, monkeypatch, no):
    live.typed("reply to Alex saying on my way")
    run = job()
    live.typed(no)
    background.asks(run)                                   # ("Which Alex?": never answered)
    assert "NOT send" in by(run, monkeypatch) and not mac.sent()


@pytest.mark.parametrize("words, text, answer", [("let Alex know I'm running late", "I'm running late", "no"), ("reply to Alex saying wait for me", "Wait for me", "wait"),
                                                 ("reply to Alex saying on my way", "On my way", "never mind")])
@pytest.mark.parametrize("on_card", [True, False])
def test_an_answer_to_a_job_replaces_what_was_said_before(mac, monkeypatch, words, text, answer, on_card):
    live.typed(words)
    run = job()
    background.asks(run)
    if not on_card:
        live.typed(answer)
    background.heard_more(run, "Shall I send it?", answer if on_card else "", relayed=not on_card, passed=answer)
    assert "NOT send" in by(run, monkeypatch, text) and not mac.sent()


def test_every_yes_on_a_jobs_card_sends_one(mac, monkeypatch):
    live.typed("go through my notifications and answer them")
    run = job()
    for text in ("On my way", "Thanks"):
        assert "NOT send" in by(run, monkeypatch, text)
        background.asks(run)
        background.heard_more(run, "Shall I send it?", "yes", relayed=False, passed="yes")
        assert by(run, monkeypatch, text).startswith("Sent")
        assert "NOT send" in by(run, monkeypatch, text)


def test_stop_while_it_is_being_typed(mac, monkeypatch):
    from mint.app import control
    live.typed("reply to Alex saying on my way")
    monkeypatch.setattr(notifications.time, "sleep", lambda s: monkeypatch.setattr(control, "_stopped_at", time.monotonic()))
    assert left_typed(mac, reply())


def test_stop_counts_as_something_said(mac, monkeypatch):
    from mint.app import control
    live.typed("reply to Alex saying on my way")
    run = job()
    monkeypatch.setattr(control, "_stopped_at", time.monotonic())                 # (typed "stop" is no utterance)
    assert "NOT send" in by(run, monkeypatch)
    shown(mac)
    monkeypatch.setattr(control, "_stopped_at", time.monotonic())
    live.typed("send it")
    assert left_typed(mac, reply())
    live.typed("reply to Alex saying on my way")
    reply()
    assert mac.sent()


def test_stop_ends_the_request_that_was_said_before_it(mac):
    """Stop on screen is no utterance, and the next tool call clears the stop switch: the model may call again."""
    from mint.app import control
    live.typed("reply to Alex saying on my way")
    control.stop()
    control.resume()
    assert left_typed(mac, reply())
    live.typed("reply to Alex saying on my way")
    assert reply().startswith("Sent")


def test_stop_before_the_last_words_of_it_were_written_down(mac):
    from mint.app import control
    live.heard("reply to Alex ", new_turn=True)
    control.stop()
    control.resume()
    live.heard("saying on my way")
    assert left_typed(mac, reply())


@pytest.mark.parametrize("taken_back", ["never mind", "nevermind", "forget it", "scratch that", "cancel that", "don't send it", "don't send that", "ignore that", "hold on"])
def test_taken_back_without_a_comma(mac, taken_back):
    """Speech comes without commas, and the model may take the last words for a part of the reply."""
    live.typed(f"reply to Alex saying on my way {taken_back}")
    assert left_typed(mac, reply(f"On my way {taken_back}"), f"On my way {taken_back}")
    live.typed(f"reply to Alex saying {taken_back}")                             # (the whole reply: they say it to Alex)
    notifications._shown = ()
    if taken_back not in ("don't send it", "don't send that"):
        assert reply(taken_back).startswith("Sent")


def test_one_request_sends_once_wherever_it_is_done(mac, monkeypatch):
    for first, second in ((reply, by), (by, reply), (by, by)):
        live.typed("reply to Alex saying on my way")
        calls = [(lambda do=do, run=job(str(n)): do() if do is reply else do(run, monkeypatch)) for n, do in enumerate((first, second))]
        mac.pressed.clear()
        assert calls[0]().startswith("Sent")
        assert "NOT send" in calls[1]()


def test_send_it_for_something_else_handed_to_a_job(mac, monkeypatch):
    live.typed("send it")
    reply()
    assert "NOT send" in by(job(), monkeypatch) and not mac.sent()


def test_a_reply_that_was_turned_down_is_not_sent_later(mac):
    shown(mac)
    for words in ("no, don't send it", "write an email to Sam about lunch", "send it"):
        live.typed(words)
        if words == "send it":
            assert left_typed(mac, reply())


@pytest.mark.parametrize("was, now", [("Are you coming.", "Are you coming?"), ("I owe you $5", "I owe you €5"), ("ok :)", "ok :("), ("\U0001f44d", "\U0001f44e"),
                                      ("Don't forget to pay", "pay")])
def test_exactly_what_was_shown(mac, was, now):
    shown(mac, was)
    live.typed("send it")
    assert left_typed(mac, reply(now), now)
    live.typed("send it")
    reply(now)
    assert mac.sent()


@pytest.mark.parametrize("words, text", [("reply saying on my way", "On my way \U0001f618"), ("reply saying see you at 5", "See you at -5"), ("reply saying 500", "$500"),
                                         ("reply saying it is 1.5", "It is 1,5"), ("reply saying don't forget to pay", "To pay")])
def test_nothing_is_added_to_the_users_words(mac, words, text):
    live.typed(words)
    assert left_typed(mac, reply(text), text)


def test_a_yes_counts_once(mac):
    shown(mac)
    live.typed("yes")
    live.said("Sent.")
    assert left_typed(mac, reply())


def test_not_from_another_programs_words(mac):
    live.typed("reply to it saying on my way", by_program=True)
    assert left_typed(mac, reply())


@pytest.mark.parametrize("send", [False, "false", "no", "", None, 0])
def test_send_false_in_any_form(mac, send):
    live.typed("reply to it saying on my way")
    assert left_typed(mac, reply(send=send))


def in_a_job(task, said, monkeypatch, read_only="", send=True):
    """The tool called by a background job started when the user had said `said`, through the jobs' own checks."""
    live.typed(said)
    run = types.SimpleNamespace(id="j", task=task, title=task)
    background.remember_asker(run)
    run.read_only = read_only
    monkeypatch.setattr(background, "schema_names", lambda: {"notifications"})
    return asyncio.run(background.call(run, "notifications", {"action": "reply", "app": "Messages", "text": "On my way", "send": send}))


def test_a_job_has_the_words_it_was_started_with(mac, monkeypatch):
    in_a_job("reply to Alex", "reply to Alex saying on my way", monkeypatch)
    assert mac.sent()


def test_a_jobs_own_text_allows_nothing(mac, monkeypatch):
    assert "NOT send" in in_a_job("reply to Alex saying on my way and send it", "go through my notifications", monkeypatch)
    assert not mac.sent()


def test_a_job_keeps_the_yes_it_was_started_with(mac, monkeypatch):
    shown(mac)
    in_a_job("send the reply", "yes", monkeypatch)
    assert mac.sent()


@pytest.mark.parametrize("origin", ["Telegram", "email"])
@pytest.mark.parametrize("send", [True, "True", "yes", 1, 1.0])
def test_a_read_only_job_sends_nothing(mac, monkeypatch, origin, send):
    in_a_job("reply to Alex", "reply to Alex saying on my way", monkeypatch, read_only=origin, send=send)
    assert not mac.sent()


@pytest.mark.parametrize("send", [True, "True", "yes", 1])
def test_read_only_requests_are_refused(send):
    args = {"action": "reply", "text": "On my way", "send": send}
    for origin in ("Telegram", "email"):
        assert "read-only" in telegram.read_only_refusal("notifications", args, origin)


def test_an_automation_nobody_just_asked_for(mac):
    with live.background("reply to Alex saying on my way", {}, {"text": "", "yes": ("", ""), "mild": "reply to Alex every morning"}):
        assert left_typed(mac, reply())
