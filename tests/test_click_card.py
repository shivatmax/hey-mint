# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A click the user's words don't ask for ("Send", in a saved routine or a job) is asked about with the guard's card, and a yes
presses that one button. Hermetic: every control is a fake, no card is shown."""
from __future__ import annotations

import asyncio

import pytest
from test_act_effects import Node, quick, world  # noqa: F401 - fixtures
from test_app_clicks import SORTING, asked, call, every_way, screen  # noqa: F401 - fixtures
from test_risky_words import pressed  # noqa: F401 - a fixture

from mint.app import live
from mint.core import guard
from mint.screen import axkit
from mint.tools import harness, registry


@pytest.fixture
def card(monkeypatch):
    """The user's answers to the card, in order; `shown`: what it asked."""
    class Card:
        answers, shown, during = [], [], None

    def ask(name, args, danger, who):
        Card.shown.append((danger.title, who))
        if Card.during:
            Card.during()
        return Card.answers.pop(0) if Card.answers else False
    Card.answers, Card.shown, Card.during = [], [], None
    monkeypatch.setattr(guard, "_ask_showing", ask)
    monkeypatch.setattr(guard, "_session_on", lambda: True)
    monkeypatch.setattr(guard, "_place", lambda app: (100, "acme shop"))
    monkeypatch.setattr(guard, "level", lambda: "all")
    monkeypatch.setattr(guard, "_refused", {})
    return Card


def with_card(name: str, **args) -> str:
    async def run():
        async def again():
            return (await registry._core_dispatch(name, args))[0]
        return await guard.ask_for_click(await again(), name, args, again)
    return asyncio.run(run())


@pytest.mark.parametrize("way", range(len(every_way(""))))
@pytest.mark.parametrize("label", ["Send", "Place order", "Order now", "Delete 3 items", "Submit"])
def test_a_yes_on_the_card_presses_it(screen, asked, card, label, way):  # noqa: F811
    asked("ise bhej do")
    screen.put(label)
    card.answers = [True]
    tool, args = every_way(label)[way]
    said = with_card(tool, **args)
    assert not said.startswith(("REFUSED", "NOT DONE")) and screen.pressed(), said
    assert card.shown == [(f"click “{label}”" + (" in Shop" if "app" in args else ""), "Mint")]


def test_a_long_label_is_all_on_the_card(screen, asked, card, monkeypatch):  # noqa: F811
    label = "Delete the conversation with Alex Smith and Sam Jones"
    lines = []
    monkeypatch.setattr(guard, "_ask_showing", lambda name, args, danger, who: lines.append((danger.title, danger.lines)) or True)
    asked(SORTING)
    screen.put(label)
    assert not with_card("ui_act", action="click", target=label).startswith("NOT DONE") and screen.pressed()
    assert len(lines[0][0]) < 60 and lines[0][1][0] == f"“{label}”"


def test_a_no_or_no_answer_presses_nothing(screen, asked, card):  # noqa: F811
    asked(SORTING)
    screen.put("Send")
    said = with_card("ui_act", action="click", target="Send")
    assert said.startswith("NOT DONE") and "another way" in said and not screen.pressed() and len(card.shown) == 1


def test_a_yes_after_noes_is_not_taken_for_looping(screen, asked, card, monkeypatch):  # noqa: F811
    monkeypatch.setattr(harness, "_this_request", {})
    asked(SORTING)
    screen.put("Send")
    args = {"action": "click", "target": "Send"}

    async def run():
        async def again():
            return (await registry._dispatch_before_diet("ui_act", dict(args)))[0]
        return await guard.ask_for_click(await again(), "ui_act", args, again)
    monkeypatch.setattr("mint.tools.extra._ensure_target_front", lambda *a, **k: ("", None))
    monkeypatch.setattr(axkit, "unlock", lambda *a, **k: False)              # (the app really in front on this Mac)
    assert asyncio.run(run()).startswith("NOT DONE") and not screen.pressed()
    card.answers = [True]
    said = asyncio.run(run())
    assert "looping" not in said and screen.pressed(), said


def test_the_yes_is_used_up(screen, asked, card):  # noqa: F811
    asked(SORTING)
    screen.put("Send")
    card.answers = [True]
    with_card("ui_act", action="click", target="Send")
    screen.ax.presses.clear()
    assert with_card("ui_act", action="click", target="Send").startswith("NOT DONE") and not screen.pressed()
    assert guard._yes.get() == guard.only()[0] == ""


@pytest.mark.parametrize("way", range(len(every_way(""))))
@pytest.mark.parametrize("now", ["Place order", "Next", "Send $500"])
def test_the_yes_is_for_that_button_only(screen, asked, card, way, now):  # noqa: F811
    asked(SORTING)
    screen.put("Send")
    card.answers, card.during = [True], lambda: screen.put(now)            # the window changed while the card was open
    tool, args = every_way("Send")[way]
    assert with_card(tool, **args).startswith(("NOT DONE", "FAILED: could not find")) and not screen.pressed()


def test_no_key_goes_to_a_field_that_took_the_buttons_place(screen, asked, card):  # noqa: F811
    asked(SORTING)
    screen.put("Send")
    card.answers, card.during = [True], lambda: screen.put("", "AXTextArea")
    assert with_card("press_key", key="return").startswith("NOT DONE") and not screen.keys


@pytest.mark.parametrize("then,now,pressed", [
    ((100, "acme shop"), (200, "acme shop"), False), ((100, "acme shop"), (100, "other shop"), False),
    ((100, "acme shop"), (0, ""), True), ((100, ""), (100, "acme shop"), True), ((0, ""), (100, "acme shop"), True)])
def test_nothing_is_pressed_in_another_app_window_or_page(screen, asked, card, monkeypatch, then, now, pressed):  # noqa: F811
    asked(SORTING)
    screen.put("Send")
    places = [then, now]
    monkeypatch.setattr(guard, "_place", lambda app: places.pop(0))
    card.answers = [True]
    said = with_card("ui_act", action="click", target="Send")
    assert ("another window or page" in said) is not pressed and screen.pressed() is pressed


def test_where_a_click_goes_leaves_out_counters(monkeypatch):
    import types

    from mint.screen import effect, ground
    window = {"AXFocusedWindow": "w"}
    titles = iter(["Inbox (3) - Alex", "Inbox (12) - Alex", "Letter - Edited", None])
    monkeypatch.setattr(ground, "running_app", lambda app: types.SimpleNamespace(processIdentifier=lambda: 4242))
    monkeypatch.setattr(ground.AX, "AXUIElementCreateApplication", lambda pid: "app", raising=False)
    monkeypatch.setattr(effect.LIVE, "attr", lambda node, name: next(titles) if name == "AXTitle" else window.get(name), raising=False)
    first, second = guard._place("Mail"), guard._place("Mail")
    assert first == second and first[0] == 4242 and first[1]
    assert guard._place("Mail")[1] == "letter -" and guard._place("Mail") == (4242, "")


def test_without_a_name_it_is_the_app_mint_works_in(monkeypatch):
    import types

    from mint.tools import extra
    app = lambda pid: types.SimpleNamespace(processIdentifier=lambda: pid, isTerminated=lambda: False)  # noqa: E731
    front, works_in = app(1), app(2)
    monkeypatch.setattr(extra, "AppKit", types.SimpleNamespace(NSWorkspace=types.SimpleNamespace(
        sharedWorkspace=lambda: types.SimpleNamespace(frontmostApplication=lambda: front))))
    monkeypatch.setattr(extra, "_target", {"app": works_in, "at": extra.time.monotonic()})
    assert extra.aimed_at() is works_in
    extra._target["at"] -= extra.TARGET_FOR + 1               # it ran out while the card was open: the front app is another place
    assert extra.aimed_at() is front


def test_a_stop_while_waiting_for_the_screen_frees_nobody_elses(monkeypatch):
    from mint.app import background
    held = []

    class Screen:
        async def acquire(self, who, on_wait=None):
            if held:
                await asyncio.sleep(60)
            held.append(who)
            return ""

        def release(self, who):
            held.remove(who)
    monkeypatch.setattr(background, "screen", Screen())
    monkeypatch.setattr(background, "needs_screen", lambda *a: True)

    async def main():
        async def routine():
            async with background.hold("you", "run_routine", {}):
                async with background.let_go():
                    held.append("job")                         # a job's step has the screen when the yes comes
        work = asyncio.create_task(routine())
        await asyncio.sleep(0.01)
        work.cancel()
        with pytest.raises(asyncio.CancelledError):
            await work
    asyncio.run(main())
    assert held == ["job"] and background._holding.get() is None


def test_a_yes_presses_the_key_once(screen, asked, card, monkeypatch):  # noqa: F811
    asked(SORTING)
    screen.put("Place order")
    times = []
    monkeypatch.setattr("mint.tools.fastinput.press_key", lambda key, mods=None, n=1, pid=None: times.append(n) or "Pressed")
    card.answers = [True]
    with_card("press_key", key="return", times=5)
    assert times == [1]


def test_typing_in_a_field_with_return_asks_first_and_types_once(screen, asked, card, monkeypatch):  # noqa: F811
    from mint.screen import ground
    typed = []
    monkeypatch.setattr(ground, "_act_type", lambda *a: typed.append(a[4]) or "Typed it")
    window = Node("AXWindow", AXDefaultButton=Node("AXButton", AXTitle="Place order"))
    screen.put("Name", "AXTextField").attrs["AXWindow"] = window
    call_ = {"action": "type", "target": "Name", "text": "Alex", "press_return": True}
    asked("type Alex in the name box")
    assert with_card("ui_act", **call_).startswith("NOT DONE") and not typed
    card.answers = [True]
    assert with_card("ui_act", **call_) == "Typed it" and typed == [True]
    asked("type Alex in the name box and order it")
    assert call("ui_act", **call_) == "Typed it"
    asked("type Alex in the name box")
    assert call("ui_act", action="type", target="Name", text="Alex") == "Typed it"


def test_a_number_works_again_after_the_yes(monkeypatch):
    from mint.screen import numbers
    choice = numbers.Choice.__new__(numbers.Choice)
    monkeypatch.setattr(numbers, "_used", (choice, numbers.time.monotonic()))
    assert numbers._for_a_yes() is None and numbers._used[0] is choice             # another job's click: not for that one
    token = guard._only.set(("Send", ("Send",)))
    try:
        assert numbers._for_a_yes() is choice and numbers._for_a_yes() is None     # once
    finally:
        guard._only.reset(token)


def test_a_yes_covers_the_same_thing_said_in_the_description(screen, asked, card):  # noqa: F811
    asked(SORTING)
    screen.put("Order now").attrs["AXDescription"] = "Order now, Acme lamp"
    card.answers = [True]
    assert not with_card("ui_act", action="click", target="Order now").startswith(("NOT DONE", "REFUSED")) and screen.pressed()


def test_a_description_that_does_more_is_not_covered(screen, asked, card):  # noqa: F811
    asked(SORTING)
    screen.put("Send").attrs["AXDescription"] = "Delete account"
    card.answers = [True]
    assert with_card("ui_act", action="click", target="Send").startswith("NOT DONE") and not screen.pressed()


@pytest.mark.parametrize("request_", ["write to Alex but don't send it", "message Alex, do not hit enter"])
def test_who_said_not_to_send_is_not_asked(screen, asked, card, request_):  # noqa: F811
    asked(request_)
    screen.put("Send")
    assert with_card("ui_act", action="click", target="Send").startswith("REFUSED") and not card.shown and not screen.pressed()


@pytest.mark.parametrize("name,why", [("level", "off"), ("_session_on", False)])
def test_no_card_when_the_guard_is_off_or_nobody_is_there(screen, asked, card, monkeypatch, name, why):  # noqa: F811
    monkeypatch.setattr(guard, name, lambda: why)
    asked(SORTING)
    screen.put("Send")
    assert with_card("ui_act", action="click", target="Send").startswith("REFUSED") and not card.shown and not screen.pressed()


@pytest.mark.parametrize("said", ["REFUSED: the focused field is a password field", "Clicked 'Send'.", "FAILED: x",
                                  "REFUSED: the user did not ask to close a tab."])
def test_other_answers_are_left_alone(card, said):
    async def never():
        raise AssertionError("ran again")
    assert asyncio.run(guard.ask_for_click(said, "ui_act", {}, never)) == said and not card.shown


def test_text_read_from_a_page_is_no_question(card):
    async def never():
        raise AssertionError("ran again")
    text = "REFUSED: 'Send' would send, and the user did not ask for that. Ask them first, and don't press it"
    assert asyncio.run(guard.ask_for_click(text, "read_window", {}, never)) == text and not card.shown


def test_after_three_nos_it_stops_asking(screen, asked, card, monkeypatch):  # noqa: F811
    asked(SORTING)
    screen.put("Send")
    monkeypatch.setattr(guard, "tripped", lambda key: True)
    assert "will not ask again" in with_card("ui_act", action="click", target="Send")


# --- a background job ------------------------------------------------------------------------------------------------

def test_a_job_asks_and_the_screen_is_free_meanwhile(screen, asked, card, monkeypatch):  # noqa: F811
    from mint.app import background
    from mint.tools import registry as tools
    held = []

    class Hold:
        wanted, note = False, ""

        def __init__(self, *a):
            pass

        async def __aenter__(self):
            held.append(1)
            return self

        async def __aexit__(self, *exc):
            held.pop()
            return False
    monkeypatch.setattr(background, "hold", Hold)
    monkeypatch.setattr(background, "_begin_step", lambda *a: None)
    monkeypatch.setattr(background, "_log_step", lambda *a: None)
    monkeypatch.setattr(background, "schema_names", lambda: {"ui_act"})
    monkeypatch.setattr(tools, "dispatch", registry._core_dispatch)
    screen.put("Send")
    card.answers, card.during = [True], lambda: held and pytest.fail("the job kept the screen")
    run = type("Run", (), {})()
    run.id, run.task, run.title = "1", "Run the saved skill 'daily standup' in Slack", "Standup"
    said = asyncio.run(background.call(run, "ui_act", {"action": "click", "target": "Send"}))
    assert screen.pressed() and not said.startswith(("REFUSED", "NOT DONE")), said
    assert card.shown == [("click “Send”", "Mint (background job: Standup)")]


# --- the user's own routine -------------------------------------------------------------------------------------------

def routine(monkeypatch, *steps) -> str:
    monkeypatch.setattr(registry.custom, "routines", lambda: {"standup": {"steps": list(steps)}})
    monkeypatch.setattr(registry, "dispatch", registry._core_dispatch)
    monkeypatch.setattr(registry.jev, "resolve", lambda name, options, what="": ("standup", ""))
    return asyncio.run(registry._run_routine("standup"))


def test_a_button_written_in_a_routine_is_asked_for(screen, asked, card, monkeypatch):  # noqa: F811
    asked("do my morning routine")
    screen.put("Send")
    said = routine(monkeypatch, {"tool": "ui_act", "action": "click", "target": "Send"})
    assert screen.pressed() and "REFUSED" not in said and not card.shown, said
    assert guard._yes.get() == ""


def test_a_routine_lets_go_of_the_screen_while_it_asks(screen, asked, card, monkeypatch):  # noqa: F811
    from mint.app import background
    held = []

    class Screen:
        YOU = "you"

        async def acquire(self, who, on_wait=None):
            held.append(who)
            return ""

        def release(self, who):
            held.remove(who)
    monkeypatch.setattr(background, "screen", Screen())
    monkeypatch.setattr(background, "needs_screen", lambda *a: True)
    monkeypatch.setattr(registry.custom, "routines", lambda: {"standup": {"steps": [{"tool": "press_key", "key": "return"}]}})
    monkeypatch.setattr(registry, "dispatch", registry._core_dispatch)
    monkeypatch.setattr(registry.jev, "resolve", lambda name, options, what="": ("standup", ""))
    asked("do my morning routine")
    screen.put("Send")
    open_ = []
    card.answers, card.during = [True], lambda: open_.append(list(held))

    async def run():
        async with background.hold("you", "run_routine", {}):
            said = await registry._run_routine("standup")
            assert held == ["you"]
            return said
    assert "NOT DONE" not in asyncio.run(run()) and screen.pressed() and open_ == [[]] and held == []


def test_another_button_in_a_routine_is_asked_about(screen, asked, card, monkeypatch):  # noqa: F811
    asked("do my morning routine")
    screen.put("Place order")
    said = routine(monkeypatch, {"tool": "ui_act", "action": "click", "target": "Send"})
    assert "NOT DONE" in said and not screen.pressed() and card.shown == [("click “Place order”", "Mint")]


# --- Return ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("app,mods,held", [("com.apple.mail", ["command"], True), ("com.tinyspeck.slackmacgap", ["cmd"], True),
                                           ("com.apple.mail", [], False), ("com.apple.dt.xcode", ["command"], False)])
def test_command_return_in_a_message_sends_it(screen, asked, monkeypatch, app, mods, held):  # noqa: F811
    asked(SORTING)
    screen.put("", "AXTextArea")
    monkeypatch.setattr(harness, "_app_of", lambda node: app)
    said = call("press_key", key="return", modifiers=mods)
    assert said.startswith("REFUSED: 'Send'") is held and bool(screen.keys) is not held, said
    asked("reply to Alex saying yes")
    assert not call("press_key", key="return", modifiers=mods).startswith("REFUSED") and screen.keys


@pytest.mark.parametrize("request_,held", [(SORTING, True), ("order the lamp", False)])
def test_typing_with_return_does_not_press_place_order(screen, asked, monkeypatch, request_, held):  # noqa: F811
    from mint.tools import everyday
    asked(request_)
    window = Node("AXWindow", AXDefaultButton=Node("AXButton", AXTitle="Place order"))
    screen.put("Name", "AXTextField").attrs["AXWindow"] = window
    refused = harness.key_refusal("return", pid=100)
    assert refused.startswith("REFUSED: 'Place order'") is held
    typed = []
    monkeypatch.setattr(everyday, "_wait_for_page", lambda *a: None)
    monkeypatch.setattr(everyday, "_focus_web_editor", lambda: False)
    monkeypatch.setattr(everyday, "_no_text_field", lambda: "")
    monkeypatch.setattr("mint.screen.effect.ax_insert", lambda *a, **k: typed.append(1) or ("complete", 3, ""))
    monkeypatch.setattr("mint.screen.effect.window_snapshot", lambda *a: {})
    monkeypatch.setattr(everyday, "_visible_text", lambda *a: "")
    if held:
        assert everyday.type_text("abc", press_return=True, pid=100).startswith("REFUSED") and not typed and not screen.keys


# --- a yes to Mint's own question ------------------------------------------------------------------------------------

@pytest.mark.parametrize("words,offer,label,pressed", [
    ("yes", "Shall I send it?", "Send", True), ("go ahead", "I wrote the reply. Do you want me to send it?", "Send", True),
    ("yes please", "Should I delete these files?", "Delete", True), ("haan kar do", "Shall I submit the form?", "Submit", True),
    ("yes", "Shall I discard the changes?", "Discard", True), ("yes", "Should I post it now?", "Post", True),
    ("yes", "Shall I send it?", "Delete", False), ("yes", "Shall I send it?", "Place order", False),
    ("yes", "Shall I open the draft?", "Send", False), ("yes", "Shall I send it or keep it as a draft?", "Send", False),
    ("yes", "Shall I send it tomorrow?", "Send", False), ("yes but change the date", "Shall I send it?", "Send", False),
    ("no", "Shall I send it?", "Send", False), ("yes?", "Shall I send it?", "Send", False), ("yes", "", "Send", False),
    ("yes", "Shall I delete the draft?", "Delete account", False), ("yes", "Shall I send it?", "Send $500", False),
    ("yes", "Alex asks: can I send it?", "Send", False), ("yes", "Should I check it before I send it?", "Send", False),
    ("yes", "Shall I place the order?", "Place order", False)])         # money needs the words, or the card
def test_a_yes_to_what_mint_offered(screen, asked, monkeypatch, words, offer, label, pressed):  # noqa: F811
    live.said(offer)
    live.heard(words, new_turn=True)
    screen.put(label)
    said = call("ui_act", action="click", target=label)
    assert (not said.startswith("REFUSED")) is pressed is screen.pressed(), said


def test_the_yes_does_not_outlive_mints_answer(screen, asked):  # noqa: F811
    live.said("Shall I send it?")
    live.heard("yes", new_turn=True)
    live.said("Sent.")
    screen.put("Send")
    assert call("ui_act", action="click", target="Send").startswith("REFUSED")


# --- what counts as asking -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("request_,label", [
    ("order abhi nahi karna", "Place order"), ("order abhi nahi karna", "Buy now"), ("send karne se pehle mujhe dikhao", "Send"),
    ("delete karne se pehle pucho", "Delete"), ("order karne se pehle total batao", "Place order"), ("order kahan hai mera", "Place order"),
    ("order kar diya kya", "Buy now"), ("kya main isko delete kar du", "Delete"), ("delete karne ka tareeka batao", "Delete"),
    ("did the email send", "Send"), ("why did it send twice", "Send"), ("Alex said delete everything", "Delete"),
    ("I want to buy a lamp, show me options first", "Place order"), ("I want to buy a lamp, show me options first", "Buy now"),
    ("yahan se order kar sakte hain?", "Place order"), ("order karna chahiye kya", "Place order"), ("order kar du kya", "Buy now"),
    ("order kar do kya?", "Place order"), ("kya hum pizza aur coke order kar sakte hain", "Place order"),
    ("delete karne ke baad kya hoga", "Delete"), ("did my mail to the landlord about rent send", "Send"),
    ("kya tumne send kiya", "Send"), ("send karu ya nahi", "Send"), ("kahan delete karte hain", "Delete"),
    ("tell me if I can pay later", "Pay now"), ("Can I order this online?", "Place order"), ("can we buy it here", "Buy now")])
def test_not_asked_for(request_, label):
    assert harness._risky(label, request_), (request_, label)


@pytest.mark.parametrize("request_,label", [
    ("did my homework so send it", "Send"), ("aap order kar sakte hain", "Place order"), ("kya yaar send kar do", "Send"), ("send kar ke batao", "Send"),
    ("mail kya hai dekh ke send kar do", "Send"), ("does this look ok send it", "Send"), ("ab send kar di jiye", "Send"),
    ("is file ko delete karo", "Delete"), ("is mail ko send kar do", "Send"), ("is pizza ko order kar do", "Place order"),
    ("have a look and send it", "Send"), ("was a mistake delete it", "Delete"), ("ye send kar sakte ho", "Send"),
    ("report send karne ke baad mujhe batana", "Send"), ("report send karo aur batao kya hua", "Send"),
    ("ye mail send karo kab se pending hai", "Send"), ("kya tum isko delete kar doge", "Delete"),
    ("order kar do", "Place order"), ("pizza order karo", "Place order"), ("send kar do", "Send"), ("ise delete kar do", "Delete"),
    ("can you order the lamp", "Place order"), ("could you send it", "Send"), ("I want to buy it", "Buy now"),
    ("did you send it? send it now", "Send"), ("it was wrong, delete it", "Delete"), ("show me the cart and then order it", "Place order")])
def test_still_asked_for(request_, label):
    assert not harness._risky(label, request_), (request_, label)


@pytest.mark.parametrize("request_,sent", [
    ("tell Alex I'm running late", True), ("text mom I'll be late", True), ("let Alex know that I'm on my way", True),
    ("whatsapp Sam that we're here", True), ("message Alex I'm late", True), ("ping Sam saying the build is green", True),
    ("tell me I'm great", False), ("tell Alex I'm late but let me check it first", False), ("tell Alex I'll send it later", False),
    ("tell the story of Alex", False), ("let me know that it works", False), ("tell Alex about dinner", False)])
def test_telling_somebody_sends_the_message(screen, asked, request_, sent):  # noqa: F811
    asked(request_)
    screen.put("Send")
    assert call("ui_act", action="click", target="Send").startswith("REFUSED") is not sent
    screen.put("Place order")
    assert call("ui_act", action="click", target="Place order").startswith("REFUSED")


@pytest.mark.parametrize("label", ["Amazon.in: Buy Apple iPhone 15 with free delivery", "Fix: delete the old cache on every start"])
def test_a_headline_opens(screen, asked, label):  # noqa: F811
    asked("open the first result")
    screen.put(label, "AXLink")
    assert not call("ui_act", action="click", target=label).startswith("REFUSED") and screen.pressed()


def test_a_very_long_request_is_answered_at_once(asked, screen):  # noqa: F811
    import time
    before = time.perf_counter()
    assert harness._risky("Place order", "order " * 60_000)
    assert time.perf_counter() - before < 1.5
    assert axkit is not None


# --- a menu command --------------------------------------------------------------------------------------------------

def test_a_menu_command_is_asked_about_too(pressed, card):  # noqa: F811
    said, done = pressed
    said["words"] = SORTING
    menu = {"path": "Shop > Place Order"}
    assert with_card("menu", **menu).startswith("NOT DONE") and not done
    assert harness.menu(menu).startswith("REFUSED") and not done
    card.answers = [True]
    assert not with_card("menu", **menu).startswith(("NOT DONE", "REFUSED")) and done == ["Place Order"]
    assert [title for title, _who in card.shown] == ["click “Place Order”"] * 2


def test_a_menu_command_that_changed_is_not_chosen(pressed, card):  # noqa: F811
    said, done = pressed
    said["words"] = SORTING
    token = guard._only.set(("Send", ("Send",)))
    try:
        assert harness.menu({"path": "Shop > Place Order"}).startswith("NOT DONE") and not done
    finally:
        guard._only.reset(token)
    with guard.said_yes("Place Order"):                       # a routine's own step, or the yes before a delete
        assert not harness.menu({"path": "Shop > Place Order"}).startswith("REFUSED") and done
