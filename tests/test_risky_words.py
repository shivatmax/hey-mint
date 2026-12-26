# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A button that buys, sends or deletes is pressed only when the request asks for that action, not when the same word
is in it by chance: "sort my files in alphabetical order" was taken as a yes to "Place order"."""
from __future__ import annotations

import time
import types

import pytest

from mint.app import live
from mint.tools import fastinput, harness

NOT_ASKED = [
    # the reported one, and other everyday uses of "order"
    ("Place order", "sort my files in alphabetical order"),
    ("Place order", "put the tabs in order"),
    ("Place order", "open settings in order to change the wallpaper"),
    ("Place order", "the printer is out of order, find the manual"),
    ("Place order", "order these files by date"),
    ("Place order", "sort and order the list"),
    ("Place order", "sort in alphabetical order these files"),
    ("Place order", "put the slides in the right order"),
    ("Place order", "place the icons in order"),
    ("Place order", "place in order of size"),
    ("Place order", "where is my order"),
    ("Place order", "cancel my order"),
    ("Place order", "track the order from yesterday"),
    ("Place order", "open my order history"),
    ("Place order", "choose my order from the list"),
    ("Place order", "play law and order"),
    ("Place order", "did you order the pizza"),
    ("Place order", "how do I order a pizza here"),
    ("Place order", "remind me to order milk"),
    ("Place order", "should I order it"),
    ("Buy now", "list them in order of price"),
    ("Buy now", "open Best Buy"),
    ("Buy now", "add it to my list of things to buy"),
    ("Checkout", "put the rows in order"),
    ("Checkout", "run git checkout main"),
    # pay
    ("Pay now", "open the payment folder"),
    ("Pay now", "open PayPal"),
    ("Pay now", "show me the payroll sheet"),
    ("Pay now", "pay attention to the second row"),
    ("Pay now", "remind me to pay the rent"),
    ("Pay now", "find my pay slip"),
    # send, submit, post, publish
    ("Send", "send the picture to back"),
    ("Send", "send this shape backward"),
    ("Send", "check my mail"),
    ("Send", "open my email"),
    ("Send", "open the latest post"),
    ("Send", "open my email settings"),
    ("Send", "who is the sender of this"),
    ("Send", "when did I send it"),
    ("Send", "remind me to send the report"),
    ("Submit", "apply the filter"),
    ("Post", "read the first post"),
    ("Post", "postpone the meeting"),
    ("Post", "share my screen"),
    ("Post", "open the shared folder"),
    ("Publish", "open the release notes"),
    # delete, trash, discard, empty
    ("Delete", "is the sky clear today"),
    ("Delete", "explain this clearly"),
    ("Delete", "make a clean copy of this"),
    ("Delete", "show recently deleted files"),
    ("Delete", "press the delete key"),
    ("Delete", "how do I delete a file"),
    ("Move to Trash", "open Bing"),
    ("Move to Trash", "show me what is in the trash"),
    ("Discard", "open Dropbox"),
    ("Discard", "drop it in the photos folder"),
    ("Empty Trash", "find empty folders"),
    ("Empty Trash", "is the trash empty"),
    # close, quit, confirm
    ("Close", "find the closest cafe"),
    ("Close", "how close to done is it"),
    ("Quit Safari", "what does exit code 1 mean"),
    ("Confirm", "open the file from yesterday"),
    ("Confirm", "open my confirmation email"),
    ("Confirm", "confirm with me before you do anything"),
    # somebody else's action, or one only talked about
    ("Place order", "ask Alex to buy milk"),
    ("Place order", "is it cheaper to buy or rent"),
    ("Place order", "add buy milk to my list"),
    ("Place order", "fill the cart, I'll order it myself"),
    ("Place order", "show my first order"),
    ("Place order", "make a purchase order template"),
    ("Place order", "confirm the order of the slides"),
    ("Pay now", "in order to pay less, find a coupon"),
    ("Pay now", "make a payment reminder"),
    ("Send", "prepare the email so I can send it"),
    ("Send", "draft a reply to Alex"),
    ("Submit", "apply dark mode"),
    ("Send", "I want to see what I sent"),
    ("Send", "do you have the message Alex sent today"),
    ("Send", "I need the file Alex sent"),
    ("Send", "I need to check whether it got sent"),
    ("Send", "can you get the invoice he sent"),
    ("Send", "I want to send it myself"),
    ("Send", "not sure if I should send it"),
    ("Send", "can he send it"),
    ("Send", "add a task to send the invoice"),
    ("Send", "what happens when I press send"),
    ("Send", "write an email to Alex asking him to send the report"),
    ("Send", "draft an email to Alex asking if he can send the file"),
    ("Send", "type please send the doc in the message box"),
    ("Pay now", "I want to check the amount paid"),
    ("Pay now", "I need to see how much I paid"),
    ("Place order", "I want to see what I bought"),
    ("Delete", "show files I can delete"),
    ("Place order", "where can I buy this"),
    ("Place order", "find out how much it would cost to buy it"),
    ("Submit", "fill the form, I'll review and submit"),
    ("Confirm", "yes show me the details first"),
    ("Confirm", "go ahead and read it to me"),
    ("Place order", "order the list from newest to oldest"),
    ("Place order", "order them from low to high"),
    ("Place order", "open order 12345"),
    ("Place order", "order 12345 status"),
    ("Send", "message Alex saying please send it"),
    ("Delete", "google how to delete it"),
    ("Post", "post 42 is broken"),
    ("Send", "I need the invoice sent by the vendor"),
    ("Send", "do we have the invoice sent"),
    ("Send", "have this sent to me"),
    ("Pay now", "can you check I have the rent paid"),
    ("Pay now", "do you have the invoice paid"),
    ("Pay now", "when do I get my salary paid"),
    ("Pay now", "how much do I have to pay"),
    ("Pay now", "do I need to pay"),
    ("Place order", "I have the tickets bought"),
    ("Place order", "I'm not sure I want to order it"),
    ("Place order", "where should we go to buy it"),
    ("Place order", "give me the link to buy it"),
    ("Place order", "is it worth it to buy it"),
    ("Place order", "sort these and order them"),
    ("Place order", "please order my desktop"),
    ("Confirm", "yes but wait"),
    ("Submit", "apply this to all slides"),
    ("Submit", "apply to all slides"),
    ("Send", "fast forward the video"),
    ("Place order", "copy the address from my previous order"),
    ("Place order", "in alphabetical order please"),
    ("Delete", "did it finish deleting"),
    ("Delete", "why did it start deleting my photos"),
    ("Delete", "how do I start deleting"),
    ("Delete", "what happens if I keep deleting"),
    ("Delete", "he lost it by deleting the folder, find the backup"),
    ("Close", "why does it keep closing"),
    ("Close", "my apps keep closing, what do I do"),
    ("Post", "why did it start sharing"),
    ("Send", "did he get it sent"),
    ("Send", "do you think I want this sent"),
    ("Send", "I need to respond to Sam but not now"),
    ("Pay now", "did Alex get it paid"),
    ("Pay now", "does she want it paid"),
    ("Pay now", "my landlord wants the rent paid, what's in my calendar"),
    ("Place order", "everything is in good order"),
    ("Send", "fast forward the file"),
    ("Send", "fast forward my message"),
    ("Send", "kya main bhej do"),
    ("Send", "bring forward the invite"),
    ("Send", "put forward my message"),
    ("Place order", "where is my to go order"),
    ("Place order", "what happened after that order"),
    ("Place order", "use Finder to order these files by date"),
    ("Place order", "open the sheet to order the rows"),
    ("Place order", "keep the same order"),
    ("Place order", "repeat the order of the slides"),
]

ASKED = [
    ("Place order", "place the order"),
    ("Place order", "place order"),
    ("Place order", "place my order please"),
    ("Place order", "okay now place the order"),
    ("Place order", "place an order for two pizzas"),
    ("Place order", "order it"),
    ("Place order", "yes, order it"),
    ("Place order", "Order a pizza from Acme"),
    ("Place order", "I'd like to order a pizza"),
    ("Place order", "I want to order the blue one"),
    ("Place order", "can you order some milk"),
    ("Place order", "find the cheapest one and order it"),
    ("Place order", "add it to the cart and order"),
    ("Place order", "that one looks good order it"),
    ("Place order", "complete my order"),
    ("Place order", "sort by price and order the cheapest one"),
    ("Place order", "buy it"),
    ("Place order", "click place order"),
    ("Place order", "order kar do"),
    ("Place order", "make the purchase"),
    ("Buy now", "order it on example.com"),
    ("Buy now", "buy milk"),
    ("Buy now", "I need to buy this one"),
    ("Checkout", "go to checkout"),
    ("Checkout", "add it to the cart and checkout"),
    ("Pay now", "pay the bill"),
    ("Pay now", "make the payment"),
    ("Pay now", "complete the payment"),
    ("Send", "email Alex that I'm late"),
    ("Send", "send Alex the notes"),
    ("Send", "reply to Alex saying yes"),
    ("Send", "email it to Alex"),
    ("Send", "write to Alex and send it"),
    ("Send", "hit send"),
    ("Send", "press the send button"),
    ("Send", "send it to the front desk"),
    ("Send", "send a reply"),
    ("Send", "Alex ko email kar do"),
    ("Send to Back", "send the picture to back"),
    ("Send Backward", "move it behind the text"),
    ("Submit", "fill the form and submit it"),
    ("Submit", "apply for the job"),
    ("Submit order", "submit the order"),
    ("Post", "post this on LinkedIn"),
    ("Post", "make a post saying hello"),
    ("Post", "tweet that we shipped"),
    ("Post", "share this with the team"),
    ("Publish", "release it"),
    ("Delete", "delete the draft"),
    ("Delete", "can you remove this file"),
    ("Delete", "clean up my Downloads"),
    ("Delete", "clear the list"),
    ("Delete", "get rid of the old ones"),
    ("Delete", "the wrong file is there delete it"),
    ("Delete", "I want it deleted"),
    ("Delete", "isko delete karo"),
    ("Delete", "move it to the trash"),
    ("Move to Trash", "trash this file"),
    ("Move to Trash", "put it in the bin"),
    ("Empty Trash", "empty the trash"),
    ("Discard", "undo the changes"),
    ("Discard", "throw away my edits"),
    ("Close", "close the tab"),
    ("Close", "close Safari"),
    ("Close", "can you please close this window"),
    ("Close", "the gmail tab close it"),
    ("Quit Safari", "quit Safari"),
    ("Quit Safari", "close Safari"),
    ("Uninstall", "delete the docker extension"),
    ("Restart", "restart my Mac"),
    ("Shut Down", "shut down the computer"),
    ("Log Out", "sign me out and log out"),
    ("Unsubscribe", "unsubscribe from this list"),
    ("Confirm", "yes go ahead"),
    ("Confirm", "confirm it"),
    # as it is spoken: no commas
    ("Delete", "no delete it"),
    ("Send", "stop the timer and send it"),
    ("Send", "next send it to Sam"),
    ("Send", "open Slack to send Alex the file"),
    ("Send", "why wait just send it"),
    ("Close", "play some music close the tab"),
    ("Place order", "check my calendar order a pizza"),
    ("Pay now", "make the credit card payment"),
    ("Send", "send it to Alex, don't send it to Sam"),
    ("Send", "don't send that one, send this one"),
    ("Send", "type hi send it"),
    ("Send", "send karo na"),
    ("Send", "text Alex I'll be late and send it"),
    ("Delete", "delete the draft but don't delete the notes"),
    ("Confirm", "yes, do it"),
    ("Confirm", "go ahead and confirm it"),
    ("Send", "type a message saying I'm late send it"),
    ("Send", "search for the design doc send it to Sam"),
    ("Send", "google sheet send it to Alex"),
    ("Delete", "google drive delete the old backups"),
    ("Close", "google chrome close all tabs"),
    ("Buy now", "order 500 ml milk"),
    ("Buy now", "order 100 roses"),
    ("Buy now", "order in some food"),
    ("Buy now", "order pizza from Old Town Pizza"),
    ("Buy now", "order from the new place on Main Street"),
    ("Buy now", "order food from work to home"),
    ("Buy now", "order it to my office"),
    ("Buy now", "in the Acme app order it"),
    ("Buy now", "by the way order it"),
    ("Submit", "apply there"),
    ("Submit", "apply to this job"),
    ("Delete", "clear that list"),
    ("Empty Trash", "empty all of the trash"),
    ("Post", "post 3 photos on Instagram"),
    ("Confirm", "confirm that booking"),
    ("Delete", "cleanup my downloads"),
    ("Delete", "I need help cleaning up downloads"),
    ("Delete", "I'd love these removed"),
    ("Send", "follow up by sending the invoice"),
    ("Send", "make sure the email is sent"),
    ("Send", "email Alex the report don't send the draft"),
    ("Send", "reply to Alex but don't send the photos"),
    ("Send", "send na"),
    ("Send", "before you go send this"),
    ("Close", "tab close kr do"),
    ("Delete", "I don't want this file delete it"),
    ("Delete", "don't keep it, move it to the trash"),
    ("Delete", "delete this one don't delete the other one"),
    ("Place order", "sort by price and order the first one"),
    ("Confirm", "yes, continue"),
    ("Confirm", "yes absolutely"),
    ("Confirm", "yes, all of them"),
    ("Confirm", "yes the first one"),
    ("Confirm", "go ahead with the order"),
    ("Confirm", "haan yes kar do"),
    ("Send", "hey reply to Alex"),
    ("Send", "um email Alex the notes"),
    ("Send", "actually email him"),
    ("Send", "Alex ko mail bhejo"),
    ("Send", "Alex ko ek mail likho aur bhej do"),
    ("Send", "proceed with sending"),
    ("Send", "the user wants this email sent"),
    ("Send", "respond to this email"),
    ("Send", "drop him a mail"),
    ("Send", "fire off a reply"),
    ("Send", "forward him the mail"),
    ("Send", "send it to the team but don't send it to Sam"),
    ("Place order", "um order a pizza"),
    ("Place order", "tomorrow order milk"),
    ("Place order", "from Acme order biryani"),
    ("Close", "hey close Safari"),
    ("Delete", "this needs to be deleted"),
    ("Delete", "delete it and forget it"),
    ("Submit", "apply to every job on the page"),
    ("Restart", "give it a restart"),
    ("Send", "please keep sending"),
    ("Send", "can you make sure the email is sent"),
    ("Close", "alright close Safari"),
    ("Close", "thanks close Safari"),
    ("Send", "cool email Alex"),
    ("Empty Trash", "empty the recycle bin"),
    ("Delete", "delete these files, don't delete anything else"),
    ("Delete", "delete the spam, don't delete the email from Alex"),
    ("Delete", "delete everything except the pdf, don't delete that"),
    ("Send", "send this one, don't send that"),
    ("Send", "send him an email saying not now"),
    ("Send", "send a reply saying not yet"),
    ("Send", "send it and tell him never mind"),
    ("Send", "email him that I'll join once I give my exam"),
    ("Send", "write it and show me first. Looks good, send it"),
    ("Send", "don't send it until I say. Okay send it now"),
    ("Delete", "this one is old delete it"),
    ("Close", "the meeting is over close it"),
    ("Send", "do you mind sending it"),
    ("Delete", "make sure it's deleted"),
    ("Delete", "send it to the trash"),
    ("Place order", "go ahead with the order"),
    ("Confirm", "yes, no problem"),
    ("Confirm", "yes, why not"),
    ("Send", "save the draft and send it"),
    ("Send", "send it and keep a copy in drafts"),
    ("Send", "send this and keep the rest as drafts"),
    ("Send", "send the email and save the attachment to drafts"),
    ("Send", "send it, don't keep a draft"),
    ("Send", "go ahead and send, no need to keep it as a draft"),
    ("Send", "reply and say not yet"),
    ("Send", "reply with not yet"),
    ("Send", "report ki mail bhej do"),
    ("Send", "Alex ko kal ki report mail bhej do"),
    ("Send", "kal wali meeting ke notes mail bhej do"),
    ("Send", "Alex ko mail bhejna"),
    ("Close", "go close Chrome"),
    ("Close", "after that close Chrome"),
    ("Place order", "go order pizza"),
    ("Pay now", "payment kar do"),
    ("Delete", "I want it deleted from my drive"),
    ("Place order", "use Acme to order dinner"),
    ("Place order", "open the Acme app to order food"),
    ("Place order", "use my saved address to order"),
    ("Place order", "reorder my last order"),
    ("Place order", "can you repeat my last order"),
    ("Place order", "get my usual order"),
    ("Place order", "put in my usual order"),
    ("Place order", "same order again please"),
    ("Send", "reply saying I'm in but hold my seat"),
]

TOLD_NOT_TO = [
    ("Send", "type hi, do not send it"),
    ("Send", "reply to Alex but don't send it"),
    ("Send", "write the email and show me before you send it"),
    ("Send", "email bana do but send mat karna"),
    ("Place order", "go to checkout but don't place the order"),
    ("Place order", "stop before you place the order"),
    ("Pay now", "go to checkout but don't pay"),
    ("Pay now", "fill in the card page without paying"),
    ("Submit", "fill it in without submitting"),
    ("Delete", "never delete my files"),
    ("Send", "do not hit send"),
    ("Send", "hold off on sending it"),
    ("Place order", "do not under any circumstances place the order"),
    ("Place order", "stop it, I didn't want to order"),
    ("Send", "I don't want this email to be sent"),
    ("Send", "I want this checked before it is sent"),
    ("Send", "do not click on the blue send button"),
    ("Send", "don't press that big send button"),
    ("Send", "I don't want you to send it"),
    ("Send", "don't go ahead and send it"),
    ("Send", "do not under any circumstance hit send"),
    ("Send", "send it no wait don't send it"),
    ("Send", "send it, actually never mind"),
    ("Send", "send it mat karo"),
    ("Send", "send karo mat"),
    ("Send", "reply to Sam but not now"),
    ("Send", "send karna nahi hai"),
    ("Send", "email karna nahi"),
    ("Send", "send mt karo"),
    ("Send", "mail draft karo bhejna mat"),
    ("Delete", "I don't want you to delete anything"),
    ("Place order", "I don't want you to order it"),
    ("Submit", "I don't want you to submit it"),
    ("Place order", "order it no don't order it"),
    ("Delete", "delete it no don't delete it"),
    ("Delete", "move these to Archive, not to the trash"),
    ("Delete", "move the old report to Documents not to the trash"),
    ("Move to Trash", "move it to the desktop not to the trash"),
    ("Move to Trash", "put it in Documents never in the trash"),
    ("Move to Trash", "move it out of the way but not into the bin"),
    ("Delete", "clean up my downloads, no deleting"),
    ("Delete", "clean up my downloads but delete nothing"),
    ("Place order", "order a pizza but don't place it"),
    ("Send", "reply to Alex but don't send it okay"),
    ("Send", "reply to Alex but don't send it let me see"),
    ("Send", "reply to Alex but don't send it leave it as a draft"),
    ("Send", "reply to Alex but don't send it right away"),
    ("Send", "reply to Alex but do not send it keep it in drafts"),
    ("Send", "reply to Alex but don't send him anything"),
    ("Send", "reply to Alex but only send it when I say so"),
    ("Send", "reply to Alex but don't send until I say send"),
    ("Send", "ask me first then send it"),
    ("Send", "reply but don't send it to Alex yet"),
    ("Send", "reply to Alex but don't send the response"),
    ("Send", "reply but don't send that email to Alex"),
    ("Send", "Alex ko mail likho par bhejo mat"),
    ("Send", "I don't really want the file sent"),
    ("Send", "I don't think I want it sent"),
    ("Send", "nobody wants it sent"),
    ("Pay now", "I'm not sure I want it paid"),
    ("Send", "abhi nahi, kal bhej do"),
    ("Send", "pehle mujhe dikhao, phir bhej do"),
    ("Send", "jab main bolu tab bhej do"),
    ("Send", "bina pooche mat ye bhejo"),
    ("Send", "mat isko bhejo"),
    ("Send", "ruko, abhi mat karna, bhej do baad mein"),
    ("Send", "we cannot just send it"),
    ("Send", "reply to it but keep it as a draft"),
    ("Send", "email Alex but just save the draft"),
    ("Send", "reply to Alex but leave it unsent"),
    ("Send", "reply to Alex but show me first"),
    ("Send", "baadmein bhej do"),
    ("Send", "draft likho, mujhe dikhao, phir bhej do"),
    ("Send", "usko message karo ki address bhej do"),
    ("Send", "agar wo haan bole toh bhej do"),
    ("Send", "mail likho, baadme bhej dena"),
    ("Send", "kal mail bhej do"),
    ("Send", "reply but wait for my ok"),
    ("Send", "reply but hold it"),
    ("Send", "kal subah mail bhej do"),
    ("Send", "mail kal bhej do"),
    ("Send", "kal Alex ko mail bhej do"),
    ("Send", "reply but first wait for my ok"),
]


@pytest.mark.parametrize("label,request_words", NOT_ASKED)
def test_a_word_in_an_unrelated_request_is_not_a_yes(label, request_words):
    assert harness._risky(label, request_words)


@pytest.mark.parametrize("label,request_words", ASKED)
def test_a_real_request_still_works(label, request_words):
    assert harness._risky(label, request_words) == ""


@pytest.mark.parametrize("label,request_words", TOLD_NOT_TO)
def test_told_not_to_is_never_a_yes(label, request_words):
    assert harness._risky(label, request_words)


def test_words_that_were_never_a_yes_stay_refused():
    """The request must hold the action's word (the old rule) as well as ask for it: nothing new gets through."""
    for label, words in (("Delete", "did it finish deleting"), ("Pay now", "did Alex get it paid"),
                         ("Send", "bhej do kya"),
                         ("Send", "I want to see what he sent"), ("Send", "forward him the file")):
        assert not any(harness._asked(words.lower(), w) for w in harness._RISKY[harness._risky(label, words)])


def test_no_request_allows_nothing_risky():
    assert harness._risky("Place order", "") == "place order"
    assert harness._risky("Export as PDF…", "") == ""


def test_a_very_long_request_is_read_quickly():
    for words in ("send the ", "don't really send ", "remind me to order ", "until I say ", "send it "):
        started = time.thread_time()                       # (its own work: a busy Mac doesn't count)
        harness._risky("Place order and send", words * 2000)
        assert time.thread_time() - started < 2


# --- the tools that ask it ------------------------------------------------------------------------------------

SORTING = "sort my files in alphabetical order"


@pytest.fixture
def pressed(monkeypatch):
    """A page and a menu with a Place order button; nothing real is touched. The list holds what was pressed."""
    done = []
    monkeypatch.setattr(live, "request", lambda *a: said["words"])
    said = {"words": ""}
    monkeypatch.setattr(harness, "_osascript", lambda script, timeout=30: (done.append(script), (True, "ok"))[1])

    page = types.SimpleNamespace(localizedName=lambda: "Google Chrome",
                                 bundleIdentifier=lambda: "com.google.Chrome",
                                 processIdentifier=lambda: 0)
    monkeypatch.setattr(harness, "_pick_browser", lambda *a: page)
    monkeypatch.setattr(harness, "_tab_info", lambda app: ("https://shop.example.com/cart", "Cart"))
    monkeypatch.setattr("mint.ui.window_glow.glow", lambda **k: None)
    monkeypatch.setattr("mint.screen.ground.bring_forward", lambda *a, **k: True)

    def js(app, code):
        if "(true &&" in code:
            return True, "RISKY place order"
        done.append("place order")
        return True, "CLICKED button: 'Place order'"
    monkeypatch.setattr(harness, "_js", js)
    monkeypatch.setattr(harness.time, "sleep", lambda s: None)

    order = {"AXRole": "AXMenuItem", "AXTitle": "Place Order", "AXEnabled": True}
    bar = {"AXChildren": [{"AXTitle": "Apple"},
                          {"AXTitle": "Shop", "AXChildren": [{"AXRole": "AXMenu", "AXChildren": [order]}]}]}
    front = types.SimpleNamespace(localizedName=lambda: "Acme")
    monkeypatch.setattr(fastinput, "has_accessibility", lambda: True)
    monkeypatch.setattr(harness, "_ax", lambda: types.SimpleNamespace(
        AXUIElementPerformAction=lambda node, action: (done.append(node["AXTitle"]), 0)[1]))
    monkeypatch.setattr(harness, "_front", lambda: (front, {"AXMenuBar": bar}, None))
    monkeypatch.setattr(harness, "_attr", lambda node, name: (node or {}).get(name))
    monkeypatch.setattr(harness, "_highlight", lambda *a, **k: None)
    monkeypatch.setattr(harness, "_shortcut", lambda item: "")
    return said, done


TOOLS = [(harness.browser, {"action": "click", "target": "Place order"}),
         (harness.browser, {"action": "click", "target": "Continue"}),          # the page's button says more
         (harness.menu, {"path": "Shop > Place Order"}),
         (harness.run_applescript, {"script": 'tell application "Shop" to place order'})]


@pytest.mark.parametrize("tool,args", TOOLS)
def test_the_tools_refuse_an_order_nobody_asked_for(pressed, tool, args):
    said, done = pressed
    said["words"] = SORTING
    assert "REFUSED" in tool(args) and done == []


@pytest.mark.parametrize("tool,args", TOOLS)
def test_the_tools_place_an_order_that_was_asked_for(pressed, tool, args):
    said, done = pressed
    said["words"] = "place the order"
    assert "REFUSED" not in tool(args) and len(done) == 1
