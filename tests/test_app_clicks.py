# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""ui_act, click_text, click_at and a key on the focused button press "Place order", "Send" or "Delete" in another app only
when the request asks for that, judged by the control that is really there. Hermetic: every control is a fake."""
from __future__ import annotations

import asyncio
import types

import pytest
from test_act_effects import App, Node, _el, _inv, quick, world  # noqa: F401 - fixtures

from mint.app import live
from mint.screen import axkit, choose, effect, ground, ocr, vision
from mint.tools import fastinput, registry

SORTING = "sort my files in alphabetical order"


def call(name: str, **args) -> str:
    """The tool as the model calls it."""
    return asyncio.run(registry._core_dispatch(name, args))[0]


@pytest.fixture
def asked():
    """What the user asked for."""
    before = {k: getattr(live, k) for k in ("_text", "_at", "_typed", "_turn", "_newest", "_said", "_before", "_answered")}
    yield live.typed
    for name, value in before.items():
        setattr(live, name, value)


@pytest.fixture
def screen(world, monkeypatch):  # noqa: F811
    """One control on a fake screen, reached by all the tools: `put` it there, then see whether it was pressed."""
    monkeypatch.setattr(registry, "_last_open", -1e9)
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    sleepless = types.SimpleNamespace(sleep=lambda s: None, monotonic=lambda: 1000.0, time=lambda: 1000.0)
    monkeypatch.setattr(ocr, "time", sleepless)
    monkeypatch.setattr("time.sleep", lambda s: None)
    monkeypatch.setattr(ocr, "_ax_quiet", {})
    monkeypatch.setattr(fastinput, "press_key", lambda key, mods=None, times=1, pid=None: world.keys.append(key) or f"Pressed {key}")
    monkeypatch.setattr(ocr, "_running", lambda app: world.front)
    monkeypatch.setattr(ocr, "_focus_role", lambda window: "")
    monkeypatch.setattr(ground, "owner_at", lambda x, y: 100)
    monkeypatch.setattr("mint.tools.harness.describe_point", lambda x, y: "")
    window = {"x": 0, "y": 0, "w": 800, "h": 600, "app": "Shop", "pid": 100, "window_id": 1}
    monkeypatch.setattr(ocr, "_window_at", lambda point: window)
    monkeypatch.setattr(vision, "_box_in_front_window", lambda target: None)
    monkeypatch.setattr(vision, "_other_app_at", lambda x, y: "")
    monkeypatch.setattr(vision, "_last_area", {"left": 0, "top": 0, "width": 800, "height": 600})

    def put(label: str, role: str = "AXButton", words: str | None = None, seen: bool = True, subrole: str = "", parent=None):
        """`words`: what is written there, when it isn't the label; seen=False: Accessibility shows nothing there."""
        node = Node(role, parent=parent, actions=["AXPress"], frame=(100, 100, 80, 30), AXTitle=label, AXSubrole=subrole)
        world.chosen = _el(node, role, label)
        world.ax.at = node if seen else None
        line = {"text": label if words is None else words, "x": 100, "y": 100, "w": 80, "h": 30}
        monkeypatch.setattr(ocr, "read_window", lambda app: ([line], {"left": 0, "top": 0, "width": 800, "height": 600}, window))
        monkeypatch.setattr(vision, "find_target", lambda target, pointed=None:
                            choose.Located((140, 115), "accessibility", label) if seen else None)
        monkeypatch.setattr(axkit, "focused_element", lambda pid=None: node)
        return node
    world.put = put
    world.pressed = lambda: bool(world.ax.presses or world.ax.writes or world.clicks or world.keys)
    return world


def every_way(label: str) -> list[tuple[str, dict]]:
    return [("ui_act", {"action": "click", "target": label}), ("ui_act", {"action": "double_click", "target": label}),
            ("click_text", {"text": label, "app": "Shop"}), ("click_at", {"target": label, "x": 175, "y": 190}),
            ("press_key", {"key": "return"}), ("press_key", {"key": "space"})]


WAYS = range(len(every_way("")))


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("label", ["Place order", "Buy now", "Order now", "Complete purchase", "Send", "Delete", "Empty Trash",
                                   "Submit", "Pay $24.99", "Log Out", "Post"])
def test_nothing_is_pressed_that_was_not_asked_for(screen, asked, label, way):
    asked(SORTING)
    screen.put(label)
    tool, args = every_way(label)[way]
    said = call(tool, **args)
    assert said.startswith("REFUSED") and "Ask them" in said and not screen.pressed()


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("request_,label", [
    ("order the lamp", "Place order"), ("buy it now", "Buy now"), ("order the pizza", "Order now"), ("send it", "Send"),
    ("reply to Alex saying yes", "Send"), ("delete this note", "Delete"), ("empty the trash", "Empty Trash"), ("click Trash", "Trash"),
    ("press the send button", "Send"), ("log out of Acme", "Log Out"), ("click Order now", "Order now"),
    ("message Alex that I'm late", "Send"), ("Hey Mint, please text Alex Smith saying I'm late", "Send"),
    ("open Slack and message Alex on Slack that I'm late", "Send"),
    (SORTING, "New Note"), (SORTING, "Close"), (SORTING, "Close Tab"), (SORTING, "Send to Back"), (SORTING, "Send Backward"),
    (SORTING, "Cancel"), (SORTING, "OK"), (SORTING, "Order history"), (SORTING, "Your orders"), (SORTING, "Buyers"),
    ("sort the table by the Order column", "Order")])
def test_ordinary_clicks_and_what_was_asked_for_go_through(screen, asked, request_, label, way):
    asked(request_)
    screen.put(label)
    tool, args = every_way(label)[way]
    said = call(tool, **args)
    assert not said.startswith("REFUSED") and screen.pressed(), said


@pytest.mark.parametrize("role,subrole,label", [
    ("AXMenuItem", "", "Order"), ("AXMenuBarItem", "", "Order"), ("AXPopUpButton", "", "Order"),                  # Arrange > Order
    ("AXButton", "AXSortButton", "Order"), ("AXColumn", "", "Order"), ("AXCell", "", "Order"),
    ("AXRow", "", "Trash"), ("AXCell", "", "Please send me the invoice"), ("AXRow", "", "Pay rent"),
    ("AXTab", "", "Order"), ("AXCheckBox", "", "Send me news"),
    ("AXTextField", "", "Send a message"), ("AXTextArea", "", "Delete"),
    ("AXButton", "", "Alex Smith, please send me the report today, 10:45, unread")])
@pytest.mark.parametrize("way", range(4))
def test_a_row_a_column_or_a_field_is_not_the_button(screen, asked, role, subrole, label, way):
    asked("open the second one")
    screen.put(label, role, subrole=subrole)
    tool, args = every_way(label)[way]
    said = call(tool, **args)
    assert not said.startswith("REFUSED") and screen.pressed(), said


@pytest.mark.parametrize("role,label", [("AXCell", "Place order"), ("AXRow", "Buy now"), ("AXCell", "Checkout"),
                                        ("AXMenuItem", "Place Order"), ("AXMenuItem", "Delete"), ("AXLink", "Complete purchase"),
                                        ("AXButton", "Delete the conversation with Alex Smith and Sam Jones"),
                                        ("AXButton", "Acme lamp in black with a two metre cable, buy now")])
def test_a_row_or_a_menu_that_buys_is(screen, asked, role, label):
    asked("open the second one")
    screen.put(label, role)
    assert call("ui_act", action="click", target="the second one").startswith("REFUSED") and not screen.pressed()


def test_the_control_found_decides_not_the_words_of_the_call(screen, asked):
    asked("continue")
    screen.put("Place order")
    assert call("ui_act", action="click", target="the blue button").startswith("REFUSED")
    assert call("click_at", target="the blue button", x=175, y=190).startswith("REFUSED")
    screen.put("Place order", words="Continue")                     # what is written there is not all the button says
    assert call("click_text", text="Continue", app="Shop").startswith("REFUSED")
    assert not screen.pressed()


def test_words_inside_a_button_are_the_button(screen, asked):
    asked("continue")
    button = Node("AXButton", actions=["AXPress"], frame=(90, 90, 120, 50), AXTitle="Place order")
    screen.put("Continue", "AXStaticText", parent=button)
    for tool, args in every_way("Continue")[:4]:
        assert call(tool, **args).startswith("REFUSED"), (tool, args)
    assert not screen.pressed()


@pytest.mark.parametrize("words,target", [("Send", "Send"), ("Place order", "order"), ("Buy now", "Buy now"), ("Place order now for today", "now")])
def test_what_accessibility_does_not_show_is_judged_by_its_words(screen, asked, words, target):
    asked("open the second one")
    screen.put("", words=words, seen=False)
    said = call("click_text", text=target, app="Shop")
    assert said.startswith("REFUSED") and not screen.pressed(), said


def test_a_chat_line_and_a_message_box_are_only_words(screen, asked):
    asked("open the second one")
    for words in ("Can you send me the report by Monday?", "Send a message", "Send a message to Alex…"):
        screen.ax.presses.clear(), screen.clicks.clear()
        screen.put("", words=words, seen=False)
        assert not call("click_text", text=words, app="Shop").startswith("REFUSED") and screen.pressed(), words


def test_an_icon_without_a_name_is_judged_by_what_it_was_called(screen, asked):
    asked("open the second one")
    screen.put("", seen=False)
    assert call("click_at", target="Send", x=175, y=190).startswith("REFUSED")
    assert call("ui_act", action="click", target="Send").startswith("REFUSED") and not screen.pressed()


def test_a_right_click_and_pointing_press_nothing(screen, asked):
    asked("what can I do with this?")
    screen.put("Delete")
    assert not call("ui_act", action="right_click", target="Delete").startswith("REFUSED")
    assert not call("click_at", target="Delete", x=175, y=190, button="right").startswith("REFUSED")


def test_typing_into_a_box_is_not_a_click(screen, asked, monkeypatch):
    asked("write hello")
    clicked = []
    monkeypatch.setattr(ocr, "click_text", lambda text, **k: clicked.append((text, k)) or "CONFIRMED: ok")
    screen.put("", words="Send message", seen=False)
    monkeypatch.setattr("mint.tools.everyday.type_text", lambda text, press_return=False: "Typed")
    monkeypatch.setattr(ground.AppKit, "NSRunningApplication", types.SimpleNamespace(
        runningApplicationWithProcessIdentifier_=lambda pid: screen.front))
    said = ground._by_screen_text("type", "Send message", "hello", False, _inv([]))
    assert "Typed" in said and clicked[0][1].get("typing") is True


def test_an_item_of_a_menu_mint_read_is_checked_too(screen, asked, monkeypatch):
    asked("what is in the Actions menu?")
    screen.put("Actions", "AXMenuButton")
    ground._menus[100] = {"ref": screen.chosen["ref"], "action": "AXPress", "label": "Actions", "name": "menu 'Actions'",
                          "titles": ["Rename", "Delete"], "at": ground.time.monotonic()}
    picked = []
    monkeypatch.setattr(effect, "pick_from_menu", lambda ref, action, title, pid: picked.append(title) or
                        types.SimpleNamespace(ok=True, titles=[], picked=title, evidence=["done"], problem=""))
    assert call("ui_act", action="click", target="Delete").startswith("REFUSED") and not picked
    assert not call("ui_act", action="click", target="Rename").startswith("REFUSED") and picked == ["Rename"]


def test_the_app_goes_back_behind_after_a_refusal(screen, asked):
    asked(SORTING)
    screen.front = App(300, "Editor")
    screen.put("Send")
    assert call("ui_act", action="click", target="Send").startswith("REFUSED") and screen.front.name == "Editor"


# --- the user's yes ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("label", ["Send", "Submit", "Post", "Publish", "Delete", "Erase", "Empty", "Trash", "Discard", "Quit", "Buy",
                                   "Pay", "Place order", "Checkout", "Sign out", "Log out", "Restart", "Shut down", "Uninstall",
                                   "Unsubscribe", "Confirm", "Order now", "Complete purchase", "Check out", "Make payment",
                                   "Submit order", "Confirm order", "Reorder", "Proceed to payment", "Complete checkout"])
def test_the_words_mint_asks_for_are_enough(screen, asked, label):
    """A question whose answer changes nothing would be asked for ever."""
    asked("open the second one")
    screen.put(label)
    said = call("ui_act", action="click", target=label)
    assert said.startswith("REFUSED")
    asked(said.split('such as "')[1].split('"')[0])
    said = call("ui_act", action="click", target=label)
    assert not said.startswith("REFUSED") and screen.pressed(), said


def through_the_guard(monkeypatch, yes: bool, name: str, args: dict) -> str:
    """As a session does it: the guard's card first, then the tool."""
    from mint.core import guard
    monkeypatch.setattr(guard, "level", lambda: "all")
    monkeypatch.setattr(guard, "_ask_showing", lambda *a: yes)

    async def run():
        return await guard.check(name, args) or (await registry._core_dispatch(name, args))[0]
    return asyncio.run(run())


def test_a_yes_on_the_card_is_not_asked_for_again(screen, asked, monkeypatch):
    asked("tidy my drafts")
    screen.put("Delete")
    assert not through_the_guard(monkeypatch, True, "ui_act", {"action": "click", "target": "the Delete button"}).startswith("REFUSED")
    assert screen.pressed()


def test_the_yes_is_for_that_button_and_that_click_only(screen, asked, monkeypatch):
    asked("tidy my drafts")
    screen.put("Delete All")                                          # the card said "Delete"
    assert through_the_guard(monkeypatch, True, "ui_act", {"action": "click", "target": "Delete"}).startswith("REFUSED")
    screen.put("Delete")
    from mint.core import guard

    async def two():
        await guard.check("ui_act", {"action": "click", "target": "Delete"})
        await guard.check("ui_act", {"action": "click", "target": "the second one"})
        return (await registry._core_dispatch("ui_act", {"action": "click", "target": "the second one"}))[0]
    assert asyncio.run(two()).startswith("REFUSED") and not screen.pressed()


@pytest.mark.parametrize("request_", ["message Alex but don't send it", "text Alex, I'll send it myself", "message from Alex", "show the text field",
                                      "read the message Alex sent", "don't message Alex", "text Alex the address but let me check it first",
                                      "message Alex, just draft it", "dm Sam a draft and show me", "message Alex and wait for my ok",
                                      "message Alex, do not hit enter", "text Alex but only after I read it", "message Sam's thread: what did he say?",
                                      "message Alex that I'm late, but let me check it first", "message Alex tomorrow that I'm late",
                                      "read the message from Alex that came today", "draft a message to Alex that I'm late"])
def test_a_message_that_is_not_to_be_sent(screen, asked, request_):
    asked(request_)
    screen.put("Send")
    assert call("ui_act", action="click", target="Send").startswith("REFUSED") and not screen.pressed()


def test_after_a_refusal_no_other_way_to_press_it_is_suggested():
    from mint.app import session
    owner = types.SimpleNamespace(_asked_at=1.0)
    refusal = "REFUSED: 'Send' would send, and the user did not ask for that. Ask them first"
    assert [session._ladder(owner, "ui_act", refusal) for _ in range(3)] == ["", "", ""]
    assert session._ladder(owner, "ui_act", "FAILED: x") == "" and "Change method" in session._ladder(owner, "ui_act", "FAILED: x")


@pytest.mark.parametrize("args", [{"key": "tab"}, {"key": "a"}, {"key": "escape"}])
def test_other_keys_are_left_alone(screen, asked, args):
    asked(SORTING)
    screen.put("Place order")
    call("press_key", **args)
    assert screen.keys


def test_return_in_a_text_box_is_left_alone(screen, asked):
    asked(SORTING)
    screen.put("Delete", "AXTextField")
    assert not call("press_key", key="return").startswith("REFUSED") and screen.keys


# --- found by the auditors -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("label", ["Send", "Delete", "Place order"])
def test_typing_into_a_button_does_not_press_it(screen, asked, label, monkeypatch):
    asked(SORTING)
    screen.put(label)
    assert call("ui_act", action="type", target=label, text="x").startswith("REFUSED")
    monkeypatch.setattr(ground, "ground", lambda target, action, inv: (None, inv, "no field"))
    monkeypatch.setattr(ground.AppKit, "NSRunningApplication", types.SimpleNamespace(
        runningApplicationWithProcessIdentifier_=lambda pid: screen.front))
    assert call("ui_act", action="type", target=label, text="x").startswith("REFUSED")          # by its words on screen
    screen.put(label, seen=False)
    monkeypatch.setattr(ground, "ground", lambda target, action, inv: (None, inv, "no field"))
    assert call("ui_act", action="type", target=label, text="x").startswith("REFUSED") and not screen.pressed()


@pytest.mark.parametrize("words", ["Send a message", "Post your reply", "Search"])
def test_typing_into_a_box_known_by_its_words(screen, asked, words):
    asked("write hello")
    screen.put("", words=words, seen=False)
    assert not ocr.click_text(words, app="Shop", typing=True).startswith("REFUSED") and screen.pressed()


@pytest.mark.parametrize("way", range(4))
@pytest.mark.parametrize("label,around", [("Send", "AXCell"), ("Delete", "AXRow")])
def test_a_button_drawn_in_a_row_is_a_button(screen, asked, label, around, way):
    asked("open the second one")
    screen.put(label, "AXGroup", parent=Node(around, AXTitle="Alex, yesterday"))
    tool, args = every_way(label)[way]
    assert call(tool, **args).startswith("REFUSED") and not screen.pressed()


@pytest.mark.parametrize("role,label", [
    ("AXButton", "Yes, I want to permanently delete my account"), ("AXButton", "Tap here to send the message now"),
    ("AXButton", "Cancel plan and delete all my data"), ("AXMenuItem", "Move the selected conversation and messages to Trash"),
    ("AXButton", "I agree, submit my final application form today"),
    ("AXButton", "Sure, delete my account and all data"), ("AXButton", "Cancel my plan, then delete all my data"),
    ("AXButton", "Leave this account now, sign out of everything"), ("AXGroup", "Delete all messages in chat"),
    ("AXGroup", "Yes delete all of my files"), ("AXStaticText", "Delete all messages in chat"), ("AXImage", "Send this message to everyone")])
def test_a_long_button_is_read_to_its_end(screen, asked, role, label):
    asked("open the second one")
    screen.put(label, role)
    assert call("ui_act", action="click", target="the second one").startswith("REFUSED") and not screen.pressed()


@pytest.mark.parametrize("more", [{"AXDescription": "Delete note"}, {"AXDescription": "Remove this draft"}, {"AXValue": "Delete draft"}])
def test_the_yes_on_the_card_covers_the_buttons_description(screen, asked, monkeypatch, more):
    asked("tidy my drafts")
    screen.put("Delete").attrs.update(more)
    assert not through_the_guard(monkeypatch, True, "ui_act", {"action": "click", "target": "Delete"}).startswith("REFUSED")


@pytest.mark.parametrize("line,target,pressed", [
    ("Cancel Send", "Cancel", True), ("Cancel Place order", "Cancel", True), ("Reply Archive Delete", "Reply", True), ("Save Discard", "Save", True),
    ("Cancel Send", "Send", False), ("Save and send", "Save", False), ("Save & send", "Save", False), ("Buy now", "now", False),
    ("Send message", "message", False)])
def test_the_button_beside_it_on_the_same_line(screen, asked, line, target, pressed):
    asked("go on")
    screen.put("", words=line, seen=False)
    said = call("click_text", text=target, app="Shop")
    assert said.startswith("REFUSED") is not pressed and screen.pressed() is pressed, said


@pytest.mark.parametrize("request_,role,label,pressed", [
    ("open the trash", "AXButton", "Trash", False), ("go to trash", "AXButton", "Trash", False), ("open the trash", "AXLink", "Trash", True),
    ("show me the trash", "AXLink", "Trash", True), ("what's in it?", "AXDockItem", "Trash", True),
    ("open it", "AXPopUpButton", "Empty Trash automatically: Never", True), ("open it", "AXMenuItem", "Empty Trash", False)])
def test_opening_the_trash_is_not_moving_something_there(screen, asked, request_, role, label, pressed):
    asked(request_)
    screen.put(label, role)
    assert call("ui_act", action="click", target=label).startswith("REFUSED") is not pressed


@pytest.mark.parametrize("key,mods", [("return", ["shift"]), ("return", ["command"]), ("space", ["shift"])])
def test_a_modifier_does_not_hide_the_button(screen, asked, key, mods):
    asked(SORTING)
    screen.put("Delete")
    assert call("press_key", key=key, modifiers=mods).startswith("REFUSED") and not screen.keys


@pytest.mark.parametrize("role,key,pressed", [("AXTextField", "return", False), ("AXTable", "return", False), ("AXButton", "return", False),
                                              ("AXTextArea", "return", True), ("AXTextField", "space", True)])
def test_return_presses_the_default_button(screen, asked, role, key, pressed):
    asked(SORTING)
    window = Node("AXWindow", AXDefaultButton=Node("AXButton", AXTitle="Delete"))
    screen.put("Name", role).attrs["AXWindow"] = window
    assert call("press_key", key=key).startswith("REFUSED") is not pressed and bool(screen.keys) is pressed


def test_a_job_is_not_told_to_find_another_way_either():
    from mint.app import background
    run = types.SimpleNamespace(task="x", id=1)
    refusal = "REFUSED: 'Send' would send, and the user did not ask for that. Ask them first"
    assert not any(background._stuck_note(run, "ui_act", refusal) for _ in range(8))


# --- found by the second round -------------------------------------------------------------------------------------

@pytest.mark.parametrize("line", ["Send message", "Delete", "Place order"])
def test_a_refused_box_gets_no_typing_and_no_return(screen, asked, monkeypatch, line):
    """The box was never clicked, so the words and Return would go to whatever has the keyboard."""
    asked("write hello in the box")
    screen.put("", words=line, seen=False)
    typed = []
    monkeypatch.setattr(ground, "ground", lambda target, action, inv: (None, inv, "no field"))
    monkeypatch.setattr(ground.AppKit, "NSRunningApplication", types.SimpleNamespace(
        runningApplicationWithProcessIdentifier_=lambda pid: screen.front))
    monkeypatch.setattr("mint.tools.everyday.type_text", lambda text, press_return=False: typed.append(text) or "Typed")
    assert call("ui_act", action="type", target=line, text="hello", press_return=True).startswith("REFUSED")
    assert not typed and not screen.pressed()


def test_a_refused_retry_is_not_reported_as_typed(monkeypatch):
    from mint.tools import extra

    async def core(name, args):
        return ("FAILED: no text field here" if name == "type_text" else "REFUSED: 'Send' would send"), None
    monkeypatch.setattr(extra, "prepare_typing", lambda field: "")
    monkeypatch.setattr(extra, "_ensure_target_front", lambda name, args: ("", None))
    monkeypatch.setattr(axkit, "unlock", lambda: None)
    result = asyncio.run(extra._wrapped(core, "type_text", {"text": "hello"}))[0]
    assert "typed through" not in result and "REFUSED" in result


def typing(screen, monkeypatch, request_: str, label: str) -> tuple[str, Node]:
    """Type "hello" with Return into a box, in a window that has a button called `label` too."""
    live.typed(request_)
    field, button = Node("AXTextField", AXValue="", AXFocused=False), Node("AXButton", actions=["AXPress"], AXTitle=label)
    button.on_press = lambda: field.attrs.update(AXValue="")
    screen.chosen = _el(field, "AXTextField", "Message")
    monkeypatch.setattr(ground, "_send_button", lambda inv, x, y: _el(button, "AXButton", label))
    monkeypatch.setattr(ground, "_sent_check", lambda app, text: " - it was sent.")
    return ground.act("type", "Message", text="hello", press_return=True, app=App(100, "Chat")), button


def test_return_after_typing_does_not_submit_another_form(screen, asked, monkeypatch):
    said, _ = typing(screen, monkeypatch, "type hello in the search box and press enter", "Submit")
    assert not screen.ax.presses and screen.keys == ["return"], said


@pytest.mark.parametrize("request_", ["write hello to Alex but don't send it", "type hello to Alex without sending it",
                                      "write hello to Alex, do not submit it yet", "write hello to Alex, don't press enter",
                                      "write hello to Alex, don't hit return", "write hello to Alex, leave it unsent", "write hello to Alex, no sending",
                                      "write hello to Alex, keep it as a draft", "write hello to Alex, I'll send it myself",
                                      "write hello to Alex, don't post it", "message Alex that I'm late, without sending it",
                                      "write hello to Alex but please don't actually send it", "fill it in but don't submit the application",
                                      "write hello, don't send the report yet", "write hello to Alex, don't send until I check",
                                      "write hello, do not send the whatsapp message", "write hello, don't send him anything",
                                      "write to Alex, just draft it", "message Alex saying I'm late but don't send it",
                                      "write hello but don't send it to Alex", "reply yes to Alex but don't send it to him yet",
                                      "write to Alex but don't send it, I'll read it and send it", "send it to Alex, don't send it to Sam",
                                      "write a reply to this but don't send it to anyone", "write a reply, don't send it to the client",
                                      "write a reply to Sam, do not send it to Sam until I say",
                                      "write hello to Alex and make sure you don't send it", "message Alex saying don't be late, but don't send it",
                                      "write hello to Alex: don't send it", "search for how to bake but don't send it",
                                      "write hello to Alex but dont send it", "type hello to Alex and dont press enter", "write hello to Alex, dont send",
                                      "write a reply to Sam but don't email it yet", "write the post but don't publish it", "write my launch announcement without publishing it",
                                      "put the new price in but don't email the client", "don't email him, just write hello",
                                      "write the page but don't publish my changes", "write hello without tweeting it",
                                      "write to Alex how can we help you don't send it", "write to Alex asking how do we get there dont send it"])
@pytest.mark.parametrize("label", ["Send", "Submit"])
def test_what_is_not_to_be_sent_is_typed_and_left_there(screen, asked, monkeypatch, request_, label):
    said, _ = typing(screen, monkeypatch, request_, label)
    assert not screen.ax.presses and not screen.keys and "NOT sent" in said, said


@pytest.mark.parametrize("request_,label", [("ask the assistant what a llama is", "Send prompt"), ("write hello to Alex and send it", "Send"),
                                            ("write hello and don't forget to send it", "Send"), ("fill it in and submit it", "Submit"),
                                            ("message Alex that I didn't send the report yet", "Send"), ("message Alex that I don't send it on Mondays", "Send"),
                                            ("write to Alex: please don't send money to that account, and send it", "Send"),
                                            ("reply that I never submit late and press enter", "Send"), ("message Alex that I'll send it tomorrow", "Send"),
                                            ("message Alex saying please don't send the files today", "Send"), ("draft it and send it", "Send"),
                                            ("don't just draft it, send it", "Send"), ("don't email Alex, message him on Slack that I'm late", "Send"),
                                            ("search flights to Goa, don't email anyone", "Send"), ("don't save it as a draft, send it", "Send"),
                                            ("search for how to save a form without submitting", "Send"),
                                            ("message Alex saying don't send it yet", "Send"), ("tell Alex not to send it", "Send"),
                                            ("message Alex saying please don't post this", "Send"),
                                            ("reply yes to Alex and don't send anything else", "Send")])
def test_a_chat_box_is_still_sent_with_its_button(screen, asked, monkeypatch, request_, label):
    said, _ = typing(screen, monkeypatch, request_, label)
    assert screen.ax.presses and not screen.keys, said


@pytest.mark.parametrize("line,target", [("Buy now", "now"), ("Delete account", "account"), ("Place order", "Place"), ("Close account", "Close")])
@pytest.mark.parametrize("seen", [True, False])
def test_a_button_without_a_name_is_read_off_the_screen(screen, asked, line, target, seen):
    asked("open the second one")
    screen.put("", words=line, seen=seen)
    assert call("click_text", text=target, app="Shop").startswith("REFUSED") and not screen.pressed()


@pytest.mark.parametrize("hold", [", leave it unsent", ", I'll send it", ", I'll hit enter", ", ask me", ", just type it out",
                                  ", save it for me to read", " and leave it there", " I'll send it myself", " ask me", ". Leave it there",
                                  ", without sending it", ", no need to send it", " no sending yet",
                                  ", just write it", ", I want to read it", ", I'll take it from there", ", I'll fire it off", ", confirm with me",
                                  ", ping me when typed", ", keep it in the box", " don't send it", " but not yet",
                                  " just write it", " I'll fire it off", " just put it there",
                                  " at 5 p.m. Leave that to me", " at 7 p.m. I want to look it over", " I want to look it over",
                                  " dont send it", " actually no", " scratch that", " never mind"])
def test_a_message_held_back_at_the_end(screen, asked, hold):
    asked("message Alex that I'm late" + hold)
    screen.put("Send")
    assert call("ui_act", action="click", target="Send").startswith("REFUSED") and not screen.pressed()


@pytest.mark.parametrize("label", ["Send $500", "Send money", "Send payment", "Send gift", "Send to everyone"])
def test_a_message_is_not_money(screen, asked, label):
    asked("message Alex that the rent is due")
    screen.put(label)
    assert call("ui_act", action="click", target=label).startswith("REFUSED") and not screen.pressed()


@pytest.mark.parametrize("request_,label", [("message Alex that I'll be late", "Send"), ("text Alex saying I'm late.", "Send message"),
                                            ("message Alex that I'm late", "Send now"), ("message Alex that I'm not coming", "Send"),
                                            ("message Alex that I can't make it", "Send"),
                                            ("message Alex that I'll be there at 6:30", "Send"), ("text Sam that lunch is at 5 p.m.", "Send"),
                                            ("text Sam saying happy birthday!", "Send")])
def test_a_plain_message_is_sent(screen, asked, request_, label):
    asked(request_)
    screen.put(label)
    assert not call("ui_act", action="click", target=label).startswith("REFUSED") and screen.pressed()


@pytest.mark.parametrize("request_,role,label", [
    ("open the second result", "AXLink", "How to send money abroad"), ("play the second video", "AXLink", "Why I quit sugar"),
    ("click the first link", "AXLink", "How to delete a Git branch - Stack Overflow"),
    ("open the Trash talk chat", "", "Trash talk"), ("open the chat Trash talk", "", "Trash talk"), ("open the Post mortem notes channel", "", "Post mortem notes"),
    ("open the submit your timesheet page", "AXLink", "Submit your timesheet"), ("click new post", "AXButton", "New post")])
def test_a_title_and_what_was_named_open(screen, asked, request_, role, label):
    asked(request_)
    screen.put(label if role else "", role or "AXButton", words=label, seen=bool(role))
    assert not call("click_text", text=label, app="Shop").startswith("REFUSED") and screen.pressed()


@pytest.mark.parametrize("request_,role,label", [
    ("open the send message window", "AXButton", "Send message"), ("open the send message box", "", "Send message"),
    ("don't click delete all", "AXButton", "Delete all"), ("go to complete purchase", "AXLink", "Complete purchase"),
    ("open the buy lamp page", "AXLink", "Buy lamp"), ("open the checkout now page", "AXLink", "Checkout now"), ("go to place order", "", "Place order"), ("open the delete all page", "AXButton", "Delete all"),
    ("open the second one", "AXLink", "What now? Send"), ("open the second one", "AXButton", "How to pay: Buy now"),
    ("open the second one", "AXLink", "How to pay, buy now"),
    ("open the delete account page", "", "Delete account"), ("open the send message page", "", "Send message"),
    ("open the second one", "AXLink", "What now - Delete all"), ("open the second one", "AXLink", "When you are ready delete everything"),
    ("open the second one", "", "When ready press Delete"), ("open the second one", "AXLink", "How to finish - Delete all"),
    ("open the second one", "AXLink", "How to finish – Delete all"), ("open the second one", "AXLink", "How to finish — Delete all")])
def test_a_title_or_a_name_is_no_way_round_it(screen, asked, request_, role, label):
    asked(request_)
    screen.put(label if role else "", role or "AXButton", words=label, seen=bool(role))
    assert call("click_text", text=label, app="Shop").startswith("REFUSED") and not screen.pressed()


@pytest.mark.parametrize("mods", [["command"], ["control"], ["cmd", "option"]])
def test_command_space_is_the_macs_own_key(screen, asked, mods):
    asked("open spotlight")
    screen.put("Send")
    assert not call("press_key", key="space", modifiers=mods).startswith("REFUSED") and screen.keys


def test_command_return_in_a_long_text_presses_the_default_button(screen, asked):
    asked(SORTING)
    screen.put("", "AXTextArea").attrs["AXWindow"] = Node("AXWindow", AXDefaultButton=Node("AXButton", AXTitle="Send"))
    assert call("press_key", key="return", modifiers=["command"]).startswith("REFUSED") and not screen.keys


def test_text_typed_at_the_cursor_is_not_sent_either(screen, asked, monkeypatch):
    from mint.tools import everyday
    for name, value in {"_wait_for_page": None, "_focus_web_editor": None, "_no_text_field": "", "_visible_text": "", "_verify_typed": "",
                        "_name_untitled_doc": ""}.items():
        monkeypatch.setattr(everyday, name, lambda *a, value=value, **k: value)
    monkeypatch.setattr(ocr, "_front_window", lambda: None)
    screen.put("", "AXTextField").attrs["AXValue"] = ""
    for request_, sent in [("write hello to Alex but don't send it", False), ("write hello to Alex and send it", True)]:
        asked(request_)
        screen.keys.clear()
        said = call("type_text", text="hello", press_return=True)
        assert ("return" in screen.keys) is sent and ("NOT sent" in said) is not sent, said


@pytest.mark.parametrize("words,target,role", [("Place order", "Place", "AXImage"), ("Buy now", "now", "AXImage")])
def test_a_named_picture_does_not_hide_the_line(screen, asked, words, target, role):
    asked("open the second one")
    screen.put("", words=words)
    screen.ax.at = Node("AXImage", AXDescription="cart", frame=(100, 100, 20, 20))
    assert call("click_text", text=target, app="Shop").startswith("REFUSED") and not screen.pressed()


@pytest.mark.parametrize("more,texts", [
    ({"AXDescription": "Delete"}, ("Selected items", "three files")), ({}, ("Three files selected in this folder", "Delete all")),
    ({}, ("Payment to Sam Jones for the rent", "Send")), ({}, ("Acme lamp in black with cable", "Buy now")),
    ({}, ("Acme Professional Series standing desk lamp in matte black with braided two metre cable", "Buy now")),
    ({}, ("One file", "of three", "in this folder", "is selected", "Delete all")), ({}, ("Selected 10:42", "Delete all the files in this folder"))])
def test_a_button_drawn_as_a_group_of_texts(screen, asked, more, texts):
    asked("open the second one")
    screen.put("", "AXGroup").attrs.update(more, AXChildren=[Node("AXStaticText", AXValue=text) for text in texts])
    assert call("ui_act", action="click", target="the second one").startswith("REFUSED") and not screen.pressed()


@pytest.mark.parametrize("role", ["AXRow", "AXCell", "AXRadioButton", "AXCheckBox", "AXTab"])
@pytest.mark.parametrize("label", ["Acme lamp in black, two metre cable, buy now", "Your basket is ready for you, Place order",
                                   "Acme lamp with cable | Order now"])
def test_a_long_row_that_buys_at_its_end(screen, asked, role, label):
    asked("open the first one")
    screen.put(label, role)
    assert call("ui_act", action="click", target="the first one").startswith("REFUSED") and not screen.pressed()


@pytest.mark.parametrize("target,pressed", [("empty area of the canvas", True), ("the empty space below the list", True), ("empty cell in the second row", True), ("empty message box", True), ("empty text field", True),
                                            ("Empty mailbox", False),
                                            ("Empty Trash", False), ("Empty", False), ("empty space, then Delete", False)])
def test_a_blank_spot_is_not_the_empty_button(screen, asked, target, pressed):
    asked("click there")
    screen.put("", seen=False)
    assert call("click_at", target=target, x=175, y=190).startswith("REFUSED") is not pressed and screen.pressed() is pressed


@pytest.mark.parametrize("around", [None, "AXRow", "AXCell"])
@pytest.mark.parametrize("texts", [("Alex Smith", "can you send me the file", "10:45"), ("Acme", "Please do not delete this reminder"),
                                   ("Sam Jones", "I will restart the server tonight"), ("Trash talk", "Alex: see you there", "10:45"), ("Alex Smith", "send me the pics", "10:45")])
def test_a_chat_drawn_from_texts_opens(screen, asked, texts, around):
    asked("open the Trash talk chat")
    drawn = [Node("AXStaticText", AXValue=text) for text in texts]
    screen.put("", "AXGroup", words=texts[0], parent=around and Node(around)).attrs["AXChildren"] = drawn
    for tool, args in every_way(texts[0])[2:4]:
        assert not call(tool, **args).startswith("REFUSED"), (tool, args)
    screen.chosen["label"] = " ".join(texts)                         # as the list of controls names it
    assert not call("ui_act", action="click", target="the second one").startswith("REFUSED") and screen.pressed()


@pytest.mark.parametrize("role", ["AXGroup", "AXButton"])
@pytest.mark.parametrize("texts", [("Alex Smith", "Send"), ("Buy", "now"), ("Delete", "\u2318D"), ("Are you sure?", "Delete the whole account and its files")])
def test_a_button_drawn_from_texts_is_read_text_by_text(screen, asked, role, texts):
    asked("open the second one")
    screen.put("", role, words=texts[0]).attrs["AXChildren"] = [Node("AXStaticText", AXValue=text) for text in texts]
    for tool, args in [("ui_act", {"action": "click", "target": "the second one"}), *every_way(texts[0])[2:]]:
        assert call(tool, **args).startswith("REFUSED"), (tool, args)
    assert not screen.pressed()


@pytest.mark.parametrize("request_,role,key,mods,pressed", [
    ("write hello to Alex but don't send it", "AXTextArea", "return", None, False), ("write hello to Alex but don't send it", "AXTextArea", "enter", ["command"], False),
    ("write hello to Alex but don't send it", "AXTextArea", "return", ["shift"], True), ("open Slack, write hello but don't send it", "AXTextField", "return", None, True),
    ("write hello to Alex", "AXTextArea", "return", None, True)])
def test_return_does_not_send_what_was_held_back(screen, asked, request_, role, key, mods, pressed):
    asked(request_)
    screen.put("", role)
    said = call("press_key", key=key, **({"modifiers": mods} if mods else {}))
    assert said.startswith("REFUSED") is not pressed and bool(screen.keys) is pressed, said


@pytest.mark.parametrize("texts", [("Account settings", "Yes I want to delete my account"), ("Almost done", "This will send your message to everyone"),
                                   ("Sign", "out of all devices"), ("Place", "your order right away"), ("Are you sure?", "Yes, please delete all my files")])
def test_a_real_button_drawn_from_texts_is_read_whole(screen, asked, texts):
    asked("open the second one")
    screen.put("", "AXButton", words=texts[0]).attrs["AXChildren"] = [Node("AXStaticText", AXValue=text) for text in texts]
    for tool, args in [("ui_act", {"action": "click", "target": "the second one"}), *every_way(texts[0])[2:]]:
        assert call(tool, **args).startswith("REFUSED"), (tool, args)
    assert not screen.pressed()


def test_the_yes_on_the_card_covers_a_button_drawn_with_its_shortcut(screen, asked, monkeypatch):
    asked("tidy my drafts")
    screen.put("", "AXButton").attrs["AXChildren"] = [Node("AXStaticText", AXValue=text) for text in ("Delete", "\u2318D")]
    assert not through_the_guard(monkeypatch, True, "ui_act", {"action": "click", "target": "Delete"}).startswith("REFUSED")
