# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The site the user means (screen/browser_history.py), and the other causes of 27 Dec 2026, when "open the ... website"
took Mint 130 s of silence on a dead address: a made-up address, a blank page read as the window behind it, 25 screen
calls by hand, a click that a banner got. No browser and no network: both are fakes."""
import asyncio
import itertools
import re
import socket
import threading
import time
import types
from collections import OrderedDict

import pytest
from PIL import Image

from mint.core import recent
from mint.screen import browser_history as bh
from mint.screen import browser_page
from mint.screen import operator as op
from mint.tools import harness, page_check

SEARCH, CONNECTS, SILENT, LOADED = bh.search, bh._connects, bh.silent, page_check._loaded     # the real ones (conftest
#                                                                                                puts others in)
VISITED = [("Kettle World - Home", "https://kettleworldz.org/home"), ("Red kettle", "https://kettleworldz.org/red")]


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(recent, "_shown", type(recent._shown)())


def _history(monkeypatch, found, dead=()):
    asked = []
    monkeypatch.setattr(bh, "search", lambda text, *a, **k: asked.append(text) or found)
    monkeypatch.setattr(bh, "_connects", lambda url: bh.host_of(url) not in dead)
    return asked


def test_a_name_is_looked_up_as_said_then_written_together():
    assert bh.wordings("the Kettle World website") == ["kettle world", "kettleworld", "kettle"]
    assert bh.wordings("the website") == []


def test_a_made_up_address_gives_way_to_the_site_they_visit(monkeypatch):
    _history(monkeypatch, VISITED)
    said = bh.doubt("https://kettleworld.to", "open the Kettle World website")
    assert "nothing was opened" in said and "https://kettleworldz.org/home" in said
    assert recent.was_shown("https://kettleworldz.org/home")                   # so that opens without a question
    assert bh.doubt("https://kettleworldz.org/home", "open the Kettle World website") == ""


def test_the_same_address_once_more_opens(monkeypatch):
    _history(monkeypatch, VISITED)
    assert bh.doubt("https://kettleworld.to", "open Kettle World")
    assert bh.doubt("https://kettleworld.to", "open Kettle World") == ""


def test_a_made_up_address_that_does_not_answer_is_not_opened(monkeypatch):
    _history(monkeypatch, [], dead={"kettleworld.to"})
    assert "doesn't answer" in bh.doubt("https://kettleworld.to", "open Kettle World")


def test_no_connection_at_all_blames_no_site(monkeypatch):
    _history(monkeypatch, [], dead={"kettleworld.to"})
    monkeypatch.setattr(bh, "_online", lambda: False)
    assert bh.doubt("https://kettleworld.to", "open Kettle World") == ""


@pytest.mark.parametrize("url, words", [
    ("https://kettleworld.to/x", "open kettleworld.to"), ("https://www.youtube.com", "play some music"),
    ("http://127.0.0.1:8000/", "open my page"), ("http://nas.local/", "open the nas"), ("http://localhost:3000", "open it")])
def test_a_named_known_or_own_address_is_no_doubt(monkeypatch, url, words):
    asked = _history(monkeypatch, VISITED, dead={"kettleworld.to"})
    assert bh.doubt(url, words) == "" and not asked


def test_an_address_a_page_showed_is_no_doubt(monkeypatch):
    asked = _history(monkeypatch, VISITED)
    recent.note_urls("see https://kettleworld.to/shop for more")
    assert bh.doubt("https://kettleworld.to", "open the shop") == "" and not asked


def test_another_apps_request_never_looks_in_the_history(monkeypatch):
    asked = _history(monkeypatch, VISITED)
    assert bh.doubt("https://kettleworld.to", "open Kettle World", look=False) == "" and not asked
    monkeypatch.setattr(bh, "_web", lambda text: [("Kettles", "https://example.com/kettles")])
    text = bh.find("kettle world", look=False)
    assert not asked and "kettleworldz" not in text and "example.com" in text


def test_every_way_runs_at_the_same_time_and_one_that_fails_costs_nothing(monkeypatch):
    gate = threading.Barrier(3, timeout=5)

    def way(found):
        def run(*_a, **_k):
            gate.wait()                                    # passes only when all three run at once
            return found
        return run

    def broken(*_a, **_k):
        gate.wait()
        raise OSError("no")
    monkeypatch.setattr(bh, "search", way(VISITED))
    monkeypatch.setattr(bh, "_open_tabs", broken)
    monkeypatch.setattr(bh, "_web", way([("Kettles", "https://example.com/kettles")]))
    monkeypatch.setattr(bh, "_connects", lambda url: "kettleworldz" not in url)
    text = bh.find("kettle world")
    assert "couldn't look" in text
    lines = {line.split(" ")[-1] if "NOT" not in line else "dead": line for line in text.splitlines() if "http" in line}
    assert "NOT ANSWERING" in lines["dead"] and "NOT ANSWERING" not in lines["https://example.com/kettles"]


def test_search_reads_the_history_page(monkeypatch):
    from mint.screen import axkit
    opened, closed = [], []

    class Glance:
        pid = 7
        show, close = staticmethod(opened.append), staticmethod(lambda: closed.append(1))
        __init__ = lambda self, bundle: None
        __enter__ = lambda self: self
        __exit__ = lambda self, *e: self.close()
    monkeypatch.setattr(browser_page, "_choose", lambda *a: "com.google.Chrome")
    monkeypatch.setattr(browser_page, "running", lambda bundle: object())
    monkeypatch.setattr(browser_page, "Glance", Glance)
    monkeypatch.setattr(browser_page, "_web_area", lambda pid: {"AXURL": opened[-1]})
    links = [{"AXRole": "AXLink", "AXURL": "https://kettleworldz.org/home", "AXTitle": "KettleWorld"},
             {"AXRole": "AXLink", "AXURL": "https://example.com/other", "AXTitle": "From the last search"},
             {"AXRole": "AXLink", "AXURL": "chrome://settings", "AXTitle": "Kettleworld"}]
    monkeypatch.setattr(axkit, "attr", lambda node, name: node.get(name))
    monkeypatch.setattr(axkit, "walk", lambda area, limit=0: links if "q=kettleworld" in area["AXURL"] else [])
    monkeypatch.setattr(bh, "NONE", 0.0)
    assert SEARCH("Kettle World") == [("KettleWorld", "https://kettleworldz.org/home")] and closed == [1]
    assert opened == ["chrome://history/?q=kettle%20world", "chrome://history/?q=kettleworld"]


def test_a_browser_that_does_not_describe_its_pages_yet_is_asked_to(monkeypatch):
    from mint.screen import axkit
    asked, link = [], {"AXRole": "AXLink", "AXURL": "https://kettleworldz.org/home", "AXTitle": "Kettle World"}
    monkeypatch.setattr(browser_page, "readable", asked.append)
    monkeypatch.setattr(browser_page, "_web_area", lambda pid: {"AXURL": "chrome://history/?q=kettle"} if asked else None)
    monkeypatch.setattr(axkit, "attr", lambda node, name: node.get(name))
    monkeypatch.setattr(axkit, "walk", lambda area, limit=0: [link])
    assert bh._entries(7, "kettle") == [("Kettle World", "https://kettleworldz.org/home")] and asked == [7]
    monkeypatch.setattr(browser_page, "_web_area", lambda pid: None)                      # never: that is no "nothing matches"
    monkeypatch.setattr(bh, "LOOK", 0.3)
    with pytest.raises(browser_page.Unavailable):
        bh._entries(7, "kettle")


@pytest.mark.parametrize("bundle", ["com.apple.Safari", "company.thebrowser.Browser"])
def test_safari_and_arc_have_no_history_page_to_read(monkeypatch, bundle):
    monkeypatch.setattr(browser_page, "_choose", lambda *a: bundle)
    monkeypatch.setattr(browser_page, "running", lambda b: object())
    with pytest.raises(browser_page.Unavailable):
        SEARCH("kettle")


@pytest.mark.parametrize("error, answers", [(None, True), (socket.gaierror(8, "no such name"), False),
                                            (TimeoutError(), False), (ConnectionRefusedError(), True)])
def test_whether_a_site_answers(monkeypatch, error, answers):
    def connect(address, timeout):
        if error:
            raise error
        return types.SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(bh.socket, "create_connection", connect)
    assert CONNECTS("https://example.com") is answers


# --- the voice's own tools ----------------------------------------------------------------------------------------

def test_opened_is_not_said_of_a_page_that_stays_blank(monkeypatch):
    from mint.tools import page_check
    monkeypatch.setattr(bh, "_connects", lambda url: "dead" not in url)
    assert page_check.opened("example.com", "Opened https://example.com.") == "Opened https://example.com."
    said = page_check.opened("https://dead.example.com", "Opened https://dead.example.com.")
    assert said.startswith("FAILED") and "not answering" in said


def test_a_blank_page_is_never_read_as_the_window_behind_it(monkeypatch):
    from mint.screen import ocr, vision
    from mint.tools import documents

    def blind(app):
        raise vision.Blind()
    monkeypatch.setattr(ocr, "read_window", blind)
    monkeypatch.setattr(ocr, "read_screen", lambda *a: ([{"text": "someone's chat", "x": 0, "y": 0}], None))
    monkeypatch.setattr(ocr, "_front_window", lambda: None)
    assert documents._ocr_front_window() == ""


def test_after_a_few_screen_calls_the_job_goes_to_operate(monkeypatch):
    monkeypatch.setattr(harness, "_can_hand_over", lambda: True)
    monkeypatch.setattr(harness, "_worker_off", lambda: False)
    monkeypatch.setattr(harness, "_utterance", lambda: "set the hallway to 21")
    monkeypatch.setattr(harness, "_by_hand", {"request": "", "acts": 0, "all": 0, "last": None})
    said = [harness.by_hand(name, {"n": n}) for n, name in enumerate(("look", "ui_act", "look", "ui_act", "look", "ui_act", "look", "ui_act"))]
    assert said[:3] == [("", "")] * 3 and "operate" in said[3][1] and not said[3][0]
    assert said[7][0].startswith("NOT RUN")
    monkeypatch.setattr(harness, "_utterance", lambda: "what's on my screen")
    assert [harness.by_hand("look", {"n": n}) for n in range(9)] == [("", "")] * 9         # only looking is no job
    assert harness.by_hand("web_search", {}) == ("", "")


def test_with_the_screen_worker_off_the_user_is_told_once_that_there_is_one(monkeypatch):
    monkeypatch.setattr(harness, "_worker_off", lambda: True)
    monkeypatch.setattr(harness, "_offered", [])
    monkeypatch.setattr(harness, "_utterance", lambda: "set the hallway to 21")
    monkeypatch.setattr(harness, "_by_hand", {"request": "", "acts": 0, "all": 0, "last": None})
    said = [harness.by_hand("ui_act", {"n": n}) for n in range(12)]
    assert not any(no for no, _hint in said)                                        # nothing else can do it: go on
    assert ["Use apps by itself" in hint for _no, hint in said].count(True) == 1


def test_nothing_is_held_back_when_operate_cannot_take_it(monkeypatch):
    monkeypatch.setattr(harness, "_worker_off", lambda: False)
    monkeypatch.setattr(harness, "_can_hand_over", lambda: False)
    monkeypatch.setattr(harness, "_utterance", lambda: "do it")
    monkeypatch.setattr(harness, "_by_hand", {"request": "", "acts": 0, "all": 0, "last": None})
    assert [harness.by_hand("ui_act", {"n": n}) for n in range(12)] == [("", "")] * 12


# --- the operator's hands ----------------------------------------------------------------------------------------

def _shot(elements=()):
    shot = op.Shot(1, Image.new("RGB", (1000, 800), (200, 200, 200)), (0.0, 0.0), 1.0, (1000, 800), 0, "Brave Browser", "")
    shot.pid, shot.elements = 4242, list(elements)
    return shot


def _on_page(n, label, box, role="AXLink"):
    return (n, "link", label, (round(box[0] + box[2] / 2), round(box[1] + box[3] / 2)),
            {"id": n, "label": label, "box": box, "role": role, "in_web_content": True})


def test_a_click_goes_where_no_banner_lies_over_the_link():
    link, banner = _on_page(1, "Story", (600, 700, 40, 100)), _on_page(2, "Download", (400, 740, 300, 60), "AXButton")
    x, y = op._clear_of(_shot([link, banner]), link[4], 620, 750)
    assert 600 <= x <= 640 and 700 <= y < 740
    whole = _on_page(3, "Download", (590, 705, 300, 200), "AXButton")
    under = _on_page(1, "Story", (600, 700, 40, 60))
    with pytest.raises(ValueError, match="Download"):
        op._clear_of(_shot([under, whole]), under[4], 620, 745)


def test_a_card_and_the_button_in_it_do_not_cover_each_other():
    card, button = _on_page(1, "Card", (0, 0, 400, 400)), _on_page(2, "Buy", (150, 150, 100, 100), "AXButton")
    shot = _shot([card, button])
    assert op._clear_of(shot, card[4], 200, 200) == (200, 200) == op._clear_of(shot, button[4], 200, 200)


def test_one_step_presses_a_button_several_times(monkeypatch):
    from mint.app import control
    from mint.screen import hands
    clicks = []
    monkeypatch.setattr(control, "stopped", lambda: False)
    monkeypatch.setattr(op, "_own_pids", set)
    monkeypatch.setattr(op, "_still_there", lambda shot, x, y, e, label: (x, y))
    monkeypatch.setattr(op, "AGAIN", 0)
    monkeypatch.setattr(op, "_run", None)
    monkeypatch.setattr(hands, "click", lambda x, y, **k: clicks.append((x, y, k["count"])) or hands.Result(
        hands.BACKGROUND, hands.CONFIRMED))
    said = op.act({"action": "click", "x": 10, "y": 10, "times": 4}, _shot())
    assert clicks == [(10, 10, 1)] * 4 and "4 times" in said
    clicks.clear()
    op.act({"action": "click", "x": 10, "y": 10, "times": 4, "risky": True}, _shot())           # an OK is for one press
    assert len(clicks) == 1
    assert op._times({"times": "many"}, _shot()) == 1 and op._times({"times": 900}, _shot()) == op.TIMES_MAX


def test_typing_an_address_from_memory_is_a_goto_too(monkeypatch):
    from mint.app import control
    from mint.screen import hands
    monkeypatch.setattr(control, "stopped", lambda: False)
    monkeypatch.setattr(op, "_own_pids", set)
    monkeypatch.setattr(op, "_run", op.Run("open the Kettle World website"))
    monkeypatch.setattr(op, "_enter_field", lambda a, shot: ("address", ""))
    typed = []
    monkeypatch.setattr(hands, "type_text", lambda text, **k: typed.append(text) or hands.Result(
        hands.BACKGROUND, hands.CONFIRMED))
    _history(monkeypatch, VISITED)
    with pytest.raises(ValueError, match="kettleworldz.org"):
        op.act({"action": "type", "text": "kettleworld.to", "enter": True}, _shot())
    assert not typed
    op.act({"action": "type", "text": "kettle world opening hours", "enter": True}, _shot())
    assert typed == ["kettle world opening hours"]


@pytest.mark.parametrize("words, name, call, source, shown", [
    ("open the kettle shop on Brave", "Brave Browser", False, "", True),
    ("open Notes and write a list", "Notes", False, "", True),
    ("write a list", "Notes", False, "", False),
    ("open the kettle shop on Brave", "Brave Browser", True, "", False),            # in a call: asked first
    ("open the kettle shop on Brave", "Brave Browser", False, "Some App", False)])
def test_what_they_asked_to_open_is_shown_without_asking_again(monkeypatch, words, name, call, source, shown):
    monkeypatch.setattr(op, "_app_name", lambda pid: name)
    monkeypatch.setattr(op, "_browser_name", lambda pid: name if "Brave" in name else "")
    monkeypatch.setattr(op, "_in_a_call", lambda: call)
    monkeypatch.setattr(op, "_space_ok", [-1e9])
    run = op.Run(words)
    run.source = source
    assert op.may_switch_desktop(run) is shown
    run.started = time.monotonic() - op.FRESH - 1
    assert op.may_switch_desktop(run) is False


def test_the_app_people_say_is_the_app_installed(monkeypatch):
    from mint.tools import appfinder
    monkeypatch.setattr(appfinder, "installed", lambda: {n: "" for n in ("Brave Browser", "Music", "YouTube Music", "Safari",
                                                                         "Photos", "Photoshop")})
    said = {n: appfinder.known(n)[0] for n in ("Brave", "Safari browser", "the Music app", "music", "nothing like it")}
    assert said["Brave"] == "Brave Browser" and said["Safari browser"] == "Safari" and said["music"] == "Music"
    assert said["nothing like it"] is None


def test_a_browser_that_is_closed_is_opened_behind_and_used(monkeypatch):
    app, looks = types.SimpleNamespace(processIdentifier=lambda: 77), []
    monkeypatch.setattr(browser_page, "running", lambda bundle: looks.append(1) or (app if len(looks) > 2 else None))
    monkeypatch.setattr(browser_page, "_has_window", lambda a: True)
    monkeypatch.setattr(browser_page, "_wait", lambda a, url: None)
    monkeypatch.setattr(harness, "_tab_info", lambda a: ("https://example.com/", ""))
    monkeypatch.setattr(browser_page.time, "sleep", lambda s: None)
    ran = []
    monkeypatch.setattr("subprocess.run", lambda cmd, **k: ran.append(cmd) or types.SimpleNamespace(returncode=0))
    mine: dict = {}
    assert browser_page._started("com.brave.Browser", "Brave", "https://example.com", mine) == 77
    assert mine == {"bundle": "com.brave.Browser", "url": "https://example.com/"}
    assert ran == [["open", "-g", "-b", "com.brave.Browser", "https://example.com"]]


# --- found by the auditors, 27 Dec ---------------------------------------------------------------------------------

@pytest.mark.parametrize("url", ["slack://open", "facetime:someone@example.com", "x-apple.systempreferences:com.apple.x",
                                 "spotify:track:1"])
def test_an_apps_own_link_is_no_site_that_could_be_down(monkeypatch, url):
    from mint.tools import page_check
    monkeypatch.setattr(bh, "_connects", lambda u: False)
    assert page_check.opened(url, "Opened it.") == "Opened it."
    assert page_check.opened("nas.lan:5000", "Opened it.").startswith("FAILED")


def test_the_same_request_again_and_a_routine_are_never_held_back(monkeypatch):
    from mint.app import live
    monkeypatch.setattr(harness, "_can_hand_over", lambda: True)
    monkeypatch.setattr(harness, "_worker_off", lambda: False)
    monkeypatch.setattr(live, "current_request", lambda *a: "next slide")
    turn = [0]
    monkeypatch.setattr(live, "turn", lambda: turn[0])
    for _ in range(12):                                # said twelve times: twelve requests
        turn[0] += 1
        assert harness.by_hand("press_key", {"key": "right"}) == ("", "")
    assert [harness.by_hand("press_key", {"key": "down"}) for _ in range(12)] == [("", "")] * 12       # ten times down
    mark = harness.scripted.set(True)
    try:
        assert [harness.by_hand("ui_act", {"n": n}) for n in range(12)] == [("", "")] * 12
    finally:
        harness.scripted.reset(mark)
    assert harness.by_hand("ui_act", {"n": 99}) == ("", "")


def test_a_routines_steps_are_marked_as_its_own(monkeypatch):
    import asyncio

    from mint.tools import registry
    seen = []

    async def dispatch(tool, step):
        seen.append(harness.scripted.get())
        return "ok", None
    monkeypatch.setattr(registry, "dispatch", dispatch)
    asyncio.run(registry._routine_step("ui_act", {"target": "Play"}))
    assert seen == [True] and harness.scripted.get() is False


def test_after_operate_failed_the_voice_may_go_on_by_hand(monkeypatch):
    monkeypatch.setattr(op, "enabled", lambda: True)
    monkeypatch.setattr(op, "busy", lambda: False)
    run = op.Run("set the hallway to 21")
    monkeypatch.setattr(op, "_run", run)
    run.state = "done"
    assert harness._can_hand_over()
    run.state = "failed"
    assert not harness._can_hand_over()


@pytest.mark.parametrize("url, visited, held", [
    ("https://apple.com", "https://developer.apple.com/x", False), ("https://apple.com", "https://pineapple.com", False),
    ("https://paypal.com", "https://developer.paypal.com", False), ("https://paypal.com", "https://paypalobjects.com", False),
    ("https://kettleworld.tv", "https://kettleworld.to", True), ("https://kettleworldone.tv", "https://kettleworld.to", True)])
def test_a_real_address_is_not_taken_for_a_made_up_one(monkeypatch, url, visited, held):
    _history(monkeypatch, [("Visited", visited)])
    assert bool(bh.doubt(url, "open that site")) is held


@pytest.mark.parametrize("name, first", [("知乎", "知乎"), ("天気", "天気"), ("HN", "hn"), ("X", "x"),
                                         ("नेटफ्लिक्स", "नेटफ्लिक्स")])
def test_names_in_any_script_and_short_ones(name, first):
    assert bh.wordings(name)[0] == first
    assert bh._fits(first, f"{name} - home", "https://example.com/")
    assert bh._fits("x", "Home", "https://x.com/") and not bh._fits("x", "Example", "https://example.com/box")


def test_an_address_is_passed_on_without_codes_that_open_something():
    said = bh.text([("Reset", "https://user:pw@acme.example/reset?token=SECRET123&v=red#access_token=1")])
    assert "https://acme.example/reset?v=red" in said and "SECRET" not in said and "pw@" not in said and "access" not in said


def test_a_browser_set_to_never_is_not_looked_in(monkeypatch):
    from mint.core import prefs
    monkeypatch.setattr(prefs, "get", lambda key, *a: {"Google Chrome": "never"} if key == "operator_apps" else None)
    monkeypatch.setattr(browser_page, "_choose", lambda *a: "com.google.Chrome")
    monkeypatch.setattr(browser_page, "running", lambda b: types.SimpleNamespace(processIdentifier=lambda: 7))
    monkeypatch.setattr(harness, "_tabs", lambda app: [{"title": "Kettle", "url": "https://example.com/kettle"}])
    assert bh._open_tabs("kettle", "", "") == []
    with pytest.raises(browser_page.Unavailable):
        SEARCH("kettle")


@pytest.mark.parametrize("url, port", [("https://nas.example.org:8443/", 8443), ("http://nas.lan:5000", 5000),
                                       ("https://example.com", 443), ("http://example.com", 80)])
def test_a_site_is_asked_on_its_own_port(monkeypatch, url, port):
    asked = []
    monkeypatch.setattr(bh.socket, "create_connection", lambda at, timeout: asked.append(at[1]) or
                        types.SimpleNamespace(close=lambda: None))
    assert CONNECTS(url) and asked == [port]


def test_a_look_is_in_a_tab_of_its_own_and_leaves_the_others_as_they_were(monkeypatch):
    ran = []
    monkeypatch.setattr(browser_page, "running", lambda b: types.SimpleNamespace(processIdentifier=lambda: 7))
    monkeypatch.setattr(browser_page, "ruled_out", lambda name: False)
    monkeypatch.setattr(harness, "_osascript", lambda script, timeout=0: ran.append(script) or (True, "31 42 3"))
    with browser_page.Glance("com.google.Chrome") as tab:
        tab.show("chrome://history/?q=a")
        tab.show("chrome://history/?q=b")
    assert "make new tab" in ran[0] and len(ran) == 3
    assert "42" in ran[1] and "active tab of front window" not in ran[1]
    assert "close (first tab" in ran[2] and "42" in ran[2] and "set active tab index" in ran[2] and "to 3" in ran[2]
    # a window of its own can come back with the user's last tabs in it: it only goes when Mint's is the only one
    monkeypatch.setattr(harness, "_osascript", lambda script, timeout=0: ran.append(script) or (True, "31 42 0"))
    with browser_page.Glance("com.google.Chrome") as tab:
        tab.show("chrome://history/?q=a")
    alone, others = ran[-1].split('is "42" then')[1].split("else")
    assert alone.strip() == "close w" and "close (first tab of w whose id is 42)" in others and "active tab index" not in others


def test_nothing_is_typed_when_the_cursor_left_the_address_bar(monkeypatch):
    from mint.app import control
    from mint.screen import hands
    monkeypatch.setattr(control, "stopped", lambda: False)
    monkeypatch.setattr(op, "_own_pids", set)
    monkeypatch.setattr(op, "_run", op.Run("open the shop"))
    at = iter([("address", ""), ("", "")])
    monkeypatch.setattr(op, "_enter_field", lambda a, shot: next(at))
    monkeypatch.setattr(hands, "type_text", lambda *a, **k: pytest.fail("typed into another tab"))
    _history(monkeypatch, [])
    with pytest.raises(ValueError, match="goto"):
        op.act({"action": "type", "text": "dash.example.org", "enter": True}, _shot())


def test_an_address_only_the_voice_model_said_is_one_from_memory(monkeypatch):
    run = op.Run("open the show on kettleworld.to")
    run.asked = "open the Kettle World website"
    monkeypatch.setattr(op, "_run", run)
    _history(monkeypatch, VISITED)
    with pytest.raises(ValueError, match="kettleworldz.org"):
        op._known_address("https://kettleworld.to", _shot())


def test_presses_that_went_through_are_told(monkeypatch):
    from mint.app import control
    from mint.screen import hands
    monkeypatch.setattr(control, "stopped", lambda: False)
    monkeypatch.setattr(op, "_own_pids", set)
    monkeypatch.setattr(op, "_run", None)
    monkeypatch.setattr(op, "AGAIN", 0)
    looks = []

    def there(shot, x, y, e, label):
        looks.append(1)
        if len(looks) == 3:
            raise ValueError("the screen changed")
        return x, y
    monkeypatch.setattr(op, "_still_there", there)
    monkeypatch.setattr(hands, "click", lambda x, y, **k: hands.Result(hands.BACKGROUND, hands.CONFIRMED))
    assert "2 of 5 times" in op.act({"action": "click", "x": 10, "y": 10, "times": 5}, _shot())
    looks.append(1)
    looks[:] = [1, 1]
    with pytest.raises(ValueError):                    # none went through: plainly not done
        op.act({"action": "click", "x": 10, "y": 10, "times": 5}, _shot())


def test_what_they_say_yes_to_says_how_often():
    assert "20 times" in op._ask_words({"action": "click", "x": 5, "y": 5, "times": 20}, _shot())


@pytest.mark.parametrize("words, shown", [("open the report and tell me the total, don't disturb me", False),
                                          ("open the report and tell me the total", False),
                                          ("summarise the page I have open", False),
                                          ("what does the page that's open say", False),
                                          ("open my page", True), ("open the kettle website", True)])
def test_a_browser_comes_forward_only_for_a_page_they_asked_to_see(monkeypatch, words, shown):
    monkeypatch.setattr(op, "_app_name", lambda pid: "Google Chrome")
    monkeypatch.setattr(op, "_browser_name", lambda pid: "Google Chrome")
    monkeypatch.setattr(op, "_in_a_call", lambda: False)
    assert op._asked_to_see(op.Run(words)) is shown


@pytest.mark.parametrize("args, goal", [
    ({"action": "change", "change": "set the hallway thermostat to 21 degrees"}, "set the hallway thermostat to 21 degrees"),
    ({"action": "change", "goal": "on the page set the hallway to 21"}, "on the page set the hallway to 21")])
def test_a_change_with_nothing_running_is_a_request(monkeypatch, args, goal):
    monkeypatch.setattr(op, "enabled", lambda: True)
    monkeypatch.setattr(op, "busy", lambda: False)
    monkeypatch.setattr(op, "_background_instead", lambda *a: "")
    monkeypatch.setattr(op, "_run", None)
    monkeypatch.setattr(op, "start", lambda goal, *a, after="": f"STARTED {goal}{after and ' after ' + after}")
    assert op._tool(args) == f"STARTED {goal}"
    assert "NOTHING IS RUNNING" in op._tool({"action": "change", "change": "make it blue"})
    done = op.Run("draw a red square in Notes")
    done.state = "done"
    monkeypatch.setattr(op, "_run", done)
    assert "draw a red square" in op._tool({"action": "change", "change": "make it blue"})


def test_visited_pages_are_left_out_of_the_log(monkeypatch, tmp_path):
    from mint.app import session
    monkeypatch.setattr(session, "TRACE", str(tmp_path / "tools.log"))
    session._trace("open_url", {}, "FAILED: " + bh.text(VISITED) + " so open that")
    log = (tmp_path / "tools.log").read_text()
    assert "kettleworldz" not in log and "FAILED" in log and "so open that" in log


@pytest.mark.parametrize("words", ["never mind that", "no, that's fine, thanks", "actually don't email Sam after all, cancel it",
                                   "rehne do", "ok great"])
def test_calling_it_off_starts_nothing(monkeypatch, words):
    done = op.Run("email Sam the invoice")
    done.state = "done"
    monkeypatch.setattr(op, "_run", done)
    assert op._as_a_request({"change": words}) == ("", "")
    for words in ("make it 22", "actually make it five thirty instead please"):
        assert op._as_a_request({"change": words}) == (words, done.goal)
    done.state = "stopped"
    assert op._as_a_request({"change": "set the hallway thermostat to 21 degrees"}) == ("", "")


@pytest.mark.parametrize("url, passed", [
    ("https://mail.example.com/mail/u/0/#inbox/FMfcgzQ", "https://mail.example.com/mail/u/0/#inbox/FMfcgzQ"),
    ("https://app.example.com/#/orders/12", "https://app.example.com/#/orders/12"),
    ("https://example.com/cb#access_token=abc&x=1", "https://example.com/cb"),
    ("https://example.com/reset-password/9f8a7b6c5d4e3f2a", "https://example.com/reset-password/..."),
    ("https://example.com/watch/red-kettle-season-2/ep-7", "https://example.com/watch/red-kettle-season-2/ep-7")])
def test_places_stay_and_codes_go(url, passed):
    assert bh.shown(url) == passed


def test_a_private_window_is_left_alone(monkeypatch):
    ran = []
    monkeypatch.setattr(browser_page, "running", lambda b: types.SimpleNamespace(processIdentifier=lambda: 7))
    monkeypatch.setattr(browser_page, "ruled_out", lambda name: False)
    monkeypatch.setattr(harness, "_osascript", lambda script, timeout=0: ran.append(script) or (
        (False, "execution error: private") if "front window" in script else (True, "31 42 0")))
    with browser_page.Glance("com.google.Chrome") as tab:
        tab.show("chrome://history/?q=a")
    assert "make new window" in ran[1] and "first window whose id is 31" in ran[2] and 'is "42" then\nclose w\n' in ran[2]


def test_the_list_keeps_a_price_that_the_cut_label_lost():
    link = {"label": "A very long product name that goes on and on for more than sixty characters Rs 4,999", "box": (0, 0, 400, 100),
            "actionable": True}
    price = {"label": "Rs 4,999", "box": (10, 70, 60, 20)}
    listed = [(0, 1.0, "link", link["label"][:60], (200, 50), link), (1, 1.0, "text", "Rs 4,999", (40, 80), price)]
    assert len(op._said_once(listed)) == 2


@pytest.fixture(autouse=True)
def _no_turn_before(monkeypatch):
    monkeypatch.setattr(op, "_handed", [])
    monkeypatch.setattr(op, "_run", None)
    monkeypatch.setattr(op, "_queue", [])
    monkeypatch.setattr(harness, "_changed_in", [0])


def test_a_guessed_address_hands_the_whole_request_to_the_operator(monkeypatch):
    from mint.app import live
    from mint.tools import page_check
    words, started = "open the Kettle World website, then the kettle I looked at", []
    monkeypatch.setattr(live, "turn", lambda: 5)
    monkeypatch.setattr(live, "request", lambda *a: words)
    monkeypatch.setattr(live, "current_request", lambda *a: words)
    monkeypatch.setattr(live, "newest", lambda *a: words)
    monkeypatch.setattr(live, "said_yes", lambda: False)
    monkeypatch.setattr(op, "enabled", lambda: True)
    monkeypatch.setattr(op, "busy", lambda: False)
    monkeypatch.setattr(op, "_start", lambda goal: started.append(goal) or (op.Run(goal), "STARTED, not finished"))
    _history(monkeypatch, VISITED, dead={"kettleworld.to"})
    assert "STARTED" in page_check.doubt("kettleworld.to") and started == [words]
    assert "STARTED" in page_check.opened("kettleworld.to", "Opened it.")
    monkeypatch.setattr(op, "enabled", lambda: False)
    bh._let.clear()
    assert page_check.doubt("kettleworld.to").startswith("FAILED")
    assert page_check.opened("kettleworld.to", "Opened it.").startswith("FAILED")


def test_the_address_in_a_routine_is_the_users_own(monkeypatch):
    from mint.tools import page_check
    asked = _history(monkeypatch, VISITED, dead={"kettleworld.to"})
    mark = harness.scripted.set(True)
    try:
        assert page_check.doubt("https://kettleworld.to") == "" and not asked
    finally:
        harness.scripted.reset(mark)


def test_one_press_of_three_is_said(monkeypatch):
    from mint.app import control
    from mint.screen import hands
    monkeypatch.setattr(control, "stopped", lambda: False)
    monkeypatch.setattr(op, "_own_pids", set)
    monkeypatch.setattr(op, "_run", None)
    monkeypatch.setattr(op, "_still_there", lambda shot, x, y, e, label: (x, y))
    monkeypatch.setattr(hands, "click", lambda x, y, **k: hands.Result(hands.BACKGROUND, hands.CONFIRMED))
    assert "2 more not done" in op.act({"action": "click", "x": 10, "y": 10, "times": 3, "risky": True}, _shot())


# --- one request, one pair of hands -------------------------------------------------------------------------------

@pytest.fixture()
def said(monkeypatch):
    """The user says something: said(words, turn). -> what the operator was started with."""
    from mint.app import live
    now, started = {"words": "", "turn": 0}, []
    monkeypatch.setattr(live, "turn", lambda: now["turn"])
    monkeypatch.setattr(live, "request", lambda *a: now["words"])
    monkeypatch.setattr(live, "current_request", lambda *a: now["words"])
    monkeypatch.setattr(live, "newest", lambda *a: now["words"])
    monkeypatch.setattr(live, "said_yes", lambda: False)
    monkeypatch.setattr(live, "since", lambda: now["turn"])
    monkeypatch.setattr(op, "enabled", lambda: True)
    monkeypatch.setattr(op, "busy", lambda: op._run is not None and op._run.state == "running")
    monkeypatch.setattr(harness, "_by_hand", {"request": "", "acts": 0, "all": 0, "last": None})
    monkeypatch.setattr(harness, "_front_pid", lambda: 7)

    def start(goal, *a, **k):
        started.append(goal)
        op._run = op.Run(goal, said_in=now["turn"])
        return op._run, "STARTED"
    monkeypatch.setattr(op, "_start", start)

    def say(words, turn):
        now.update(words=words, turn=turn)
        return started
    return say


def _call(name, args, result="Done."):
    import asyncio

    async def core(name, args):
        return result() if callable(result) else result, None
    return asyncio.run(harness.guard(core, name, args))[0]


def test_what_was_handed_over_is_not_started_again_in_the_same_turn(said):
    started = said("open the Kettle World website", 5)
    op.hand_over("open the Kettle World website")
    assert op._tool({"goal": "open kettleworld.to in Brave"}).startswith("ALREADY WORKING ON IT") and len(started) == 1
    op._run.state = "failed"
    assert op._tool({"goal": "open kettleworld.to in Brave"}) == "STARTED"
    said("open the Kettle World website again", 6)
    assert op._tool({"goal": "open kettleworld.to in Brave"}) == "STARTED"


def test_a_request_that_is_partly_done_is_not_handed_over_whole(said, monkeypatch):
    from mint.tools import page_check
    started = said("email Sam I'm late, then open the Kettle World website", 5)
    _history(monkeypatch, VISITED, dead={"kettleworld.to"})
    _call("compose_email", {"to": "Sam"})
    told = _call("open_url", {"url": "kettleworld.to"}, lambda: page_check.doubt("kettleworld.to"))
    assert told.startswith("FAILED") and "Leave out what is done" in told and not started
    said("open the Kettle World website", 6)                                    # a new request: nothing of it is done
    bh._let.clear()
    assert "STARTED" in _call("open_url", {"url": "kettleworld.to"}, lambda: page_check.doubt("kettleworld.to"))
    assert started == ["open the Kettle World website"]


def test_an_address_the_user_wrote_themselves_is_not_swapped_for_another(said, monkeypatch):
    from mint.tools import page_check
    _history(monkeypatch, VISITED, dead={"kettleworld.to"})
    started = said("open www.kettleworld.to", 5)
    assert page_check.opened("https://kettleworld.to", "Opened it.").startswith("FAILED") and not started
    said("open Kettle World", 6)
    assert "STARTED" in page_check.opened("https://kettleworld.to", "Opened it.")


@pytest.mark.parametrize("ended", ["failed", "stopped", "done"])
def test_a_run_that_ended_in_this_turn_is_not_started_again_by_an_address(said, monkeypatch, ended):
    from mint.tools import page_check
    _history(monkeypatch, VISITED, dead={"kettleworld.to"})
    started = said("open the Kettle World website", 5)
    op._tool({"goal": "open the Kettle World website"})
    op._run.state = ended
    assert page_check.opened("https://kettleworld.to", "Opened it.").startswith("FAILED") and len(started) == 1


def test_no_second_hand_while_the_operator_does_this_very_request(said):
    said("set the hallway to 24", 5)
    op._tool({"goal": "set the hallway to 24"})
    assert _call("ui_act", {"target": "temperature", "text": "24"}).startswith("NOT RUN")
    assert _call("browser", {"action": "fill"}).startswith("NOT RUN") and _call("look", {}) == "Done."
    said("press pause on the music", 6)                                         # something else, meanwhile
    assert _call("ui_act", {"target": "Pause"}) == "Done."
    op._run.said_in = 6                                                         # "actually make it 22" reached the run
    assert _call("ui_act", {"target": "temperature", "text": "22"}).startswith("NOT RUN")


def test_a_change_makes_the_run_this_turns(said, monkeypatch):
    from mint.app import job_store
    monkeypatch.setattr(job_store, "add", lambda *a: None)
    said("set the hallway to 24", 5)
    op._tool({"goal": "set the hallway to 24"})
    said("actually make it 22", 6)
    assert op.of_this_turn() is None
    assert op.change("make it 22").startswith("PASSED ON") and op.of_this_turn() is op._run


def test_a_click_that_did_not_work_points_to_operate(said):
    said("set the hallway to 24", 5)
    assert "call operate" in _call("ui_act", {"target": "Up"}, "FAILED: no such button")
    assert "operate" not in _call("ui_act", {"target": "Plus"}, "Clicked Plus.")


def test_web_goal_without_its_own_model_is_the_operators_job(said, monkeypatch):
    from mint.core import jev
    from mint.tools import registry, webgoal
    ran = []
    monkeypatch.setattr(webgoal, "run_tool", lambda args: ran.append(args) or "web engine")
    monkeypatch.setattr(jev, "available", lambda: False)
    started = said("set the hallway to 24 on the thermostat page", 5)
    assert registry._web_goal({"goal": "set the hallway to 24", "url": "http://localhost:1/"}) == "STARTED"
    assert started == ["set the hallway to 24 (on http://localhost:1/)"]
    assert registry._web_goal({"goal": "x", "resume": True}) == "web engine"
    monkeypatch.setattr(jev, "available", lambda: True)
    assert registry._web_goal({"goal": "set the hallway to 24"}) == "web engine"
    monkeypatch.setattr(jev, "available", lambda: False)
    said("set the hallway to 24", 0)                                             # a background job
    assert registry._web_goal({"goal": "set the hallway to 24"}) == "web engine"


def test_text_for_a_page_is_not_typed_into_the_address_bar(monkeypatch):
    from mint.screen import browser_page, ground
    bar = {"id": 1, "role": "AXTextField", "label": "Address and search bar", "enabled": True, "interactive": True,
           "in_dialog": False, "in_web_content": False, "box": (0, 0, 300, 30), "hint": "", "within": "", "depth": 1}
    inv = {"app": "Brave Browser", "pid": 7, "title": "Thermostat", "window": (0, 0, 900, 700), "window_id": 1, "dialog": None,
           "elements": [bar], "dialog_title": ""}
    monkeypatch.setattr(ground, "settle_pending", lambda inv: inv)
    monkeypatch.setattr(ground, "candidates", lambda inv, action: [bar])
    monkeypatch.setattr(browser_page, "browser_of", lambda pid: object())
    found, _inv, why = ground.ground("temperature field", "type", inv, use_vision=False)
    assert found is None and "address bar" in why
    for named in ("email address field", "shipping address", "website field", "location field", "search box"):
        assert ground._means_address_bar(set(ground._words(named))) is False, named
    for named in ("address bar", "the browser's address bar", "address bar at the top", "Chrome's address bar",
                  "the address bar of Safari", "URL field", "address and search bar"):
        assert ground._means_address_bar(set(ground._words(named))), named
    assert ground.ground("address bar", "type", inv, use_vision=False)[0] is bar
    monkeypatch.setattr(browser_page, "browser_of", lambda pid: None)            # another app's only field
    assert ground.ground("temperature field", "type", inv, use_vision=False)[0] is bar


# --- words after a request ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("words, starts", [
    ("okay now set the hallway to 21", True), ("set it to 21, not 23", True), ("turn on do not disturb", True),
    ("no, make it 22", True), ("thanks, now set it to 21", True), ("that's fine, leave it", False),
    ("thanks, that worked", False), ("can you stop", False), ("you can stop now", False), ("hold off on that", False),
    ("Great, now don't close it but set it to 21", True), ("Perfect. Now leave a comment saying hello", True),
    ("Thanks, don't change anything", False), ("ok thanks, don't touch the thermostat", False), ("Great, forget about the hallway", False),
    ("Perfect, leave the temperature as it is", False), ("that's fine, don't worry about it", False), ("thanks, no more changes", False),
    ("thanks, don't leave it at 23 but set it to 21", True), ("great, don't forget to set the bedroom to 20", True),
    ("thanks, leave the front door lock alone", False), ("great, leave the bedroom ceiling fan alone", False),
    ("thanks, just leave my kitchen light switch be", False), ("Great, leave a comment saying hello", True), ("keep an eye on the kitchen while I'm home alone", True), ("Thanks, leave it as it is", False), ("fine, don't bother", False), ("I'll do it myself", False), ("I can't see it, set it to 22", True), ("I do want it at 21", True),
    ("I will need it at 22 degrees", True), ("need the hallway at 21", True), ("Thanks, not 23 but 22", True), ("ok", False), ("ok thanks", False), ("no don't", False), ("Okay, never mind.", False),
    ("not now", False), ("great, thank you so much", False), ("stop it", False)])
def test_only_words_that_call_it_off_start_nothing(monkeypatch, words, starts):
    done = op.Run("set the hallway to 23")
    done.state = "done"
    monkeypatch.setattr(op, "_run", done)
    monkeypatch.setattr(op, "_said_now", lambda: words)
    assert bool(op._as_a_request({"change": words})[0]) is starts


@pytest.mark.parametrize("words", ["no need", "no need to do that one", "drop it", "skip that", "let it be", "chhodo", "bas", "you already did it",
                                   "try the one from my history"])
def test_after_a_failed_job_nothing_starts_by_itself(monkeypatch, words):
    run = op.Run("send the draft to Sam in Mail")
    monkeypatch.setattr(op, "_run", run)
    run.state = "failed"
    assert op._as_a_request({"change": words}) == ("", "")
    run.state = "done"
    assert bool(op._as_a_request({"change": words})[0]) is (words == "try the one from my history")


def test_an_older_request_is_context_and_not_what_they_ask_for(said):
    """ "Email Sam the invoice" was done: "make the title Autumn" gives no leave to send, and asks for no new document."""
    run = op.Run("replace the title with Autumn", after="write a poem in a new TextEdit document and email it to Sam")
    told = op._whole_goal(run) + op._in_their_words(run)
    assert "don't do that one again" in told and run.after in told
    assert "email" not in op._users_words(run) and not op._ASKS_NEW.search(f"{run.goal} {op._users_words(run)}")


@pytest.mark.parametrize("words, see", [("can we open the kettle page", True), ("let's open the kettle website", True),
                                        ("I want to open the kettle page", True), ("fix the page I have open", False),
                                        ("the tab that's open: set it to 21", False)])
def test_asking_to_open_a_page_and_talking_of_an_open_one(monkeypatch, words, see):
    run = op.Run(words)
    run.asked, run.target_pid = words, 7
    monkeypatch.setattr(op, "_app_name", lambda pid: "Brave Browser")
    monkeypatch.setattr(op, "_browser_name", lambda pid: "Brave Browser")
    monkeypatch.setattr(op, "_in_a_call", lambda: False)
    assert op._asked_to_see(run) is see


@pytest.mark.parametrize("url, passed", [
    ("https://example.com/magic/foundations-2024", None), ("https://example.com/tokens/design-tokens-v2", None),
    ("https://docs.example.com/x#section-2", None), ("https://example.com/verify/482913", "https://example.com/verify/..."),
    ("https://example.com/accounts/reset/MTU/c4b-1a2b3c4d5e6f7a8b9c0d/", "https://example.com/accounts/reset/MTU/.../"),
    ("https://example.com/invite/123e4567-e89b-12d3-a456-426614174000", "https://example.com/invite/..."),
    ("https://example.com/accept-invite/Xy7kQ9pLm2Rt4vWz8", "https://example.com/accept-invite/..."),
    ("https://example.com/email-verification/4f9a01c2b3d4e5f6", "https://example.com/email-verification/..."),
    ("https://example.com/confirmEmail/4f9a01c2b3d4e5f6", "https://example.com/confirmEmail/..."),
    ("https://example.com/forgot/4f9a01c2deadbeef4f9a", "https://example.com/forgot/..."),
    ("https://example.com/link/4f9a01c2deadbeef4f9a", "https://example.com/link/..."),
    ("https://example.com/set/4f9a01c2deadbeef4f9a", "https://example.com/set/..."),
    ("https://example.com/account/4f9a01c2deadbeef4f9a", "https://example.com/account/..."),
    ("https://example.com/reset/qwkejhzxcvmnbpoiuy", "https://example.com/reset/..."),
    ("https://example.com/reset/1234-5678-9012", "https://example.com/reset/..."),
    ("https://example.com/account/orders/red-kettle-2024", None), ("https://example.com/wiki/TheLongestTitleOfThemAll", None),
    ("https://example.com/reset/ab12-cd34-ef56-gh78", "https://example.com/reset/..."),
    ("https://app.example.com/#/Dashboard/Projects", None), ("https://example.com/wiki#Getting_Started", None),
    ("https://example.com/magic-link/AbCdEfGhIjKlMnOpQrSt", "https://example.com/magic-link/..."),
    ("https://example.com/cb#eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.abc", "https://example.com/cb"),
    ("https://app.example.com/#/reset-password/9f8a7b6c5d4e3f2a", "https://app.example.com/#/reset-password/...")])
def test_codes_are_cut_and_words_stay(url, passed):
    assert bh.shown(url) == (passed or url)


# --- the user's words behind the voice model's ---------------------------------------------------------------------

def test_the_brain_is_told_what_the_user_said_and_not_only_the_short_form():
    from mint.screen import live_brain as lb
    run = op.Run("open kettleworld.to and open the newest kettle video")
    run.asked = "Open the Kettle World website, then the kettle video that I have watched last."
    told = op._whole_goal(run) + op._in_their_words(run)
    assert run.asked.rstrip(".") in told and lb.GeminiLiveBrain(told)._look_back
    assert run.asked not in op._users_words(run)                                 # (what may be pressed is judged as before)
    run.goal = run.asked
    assert op._in_their_words(run) == ""                                         # the same words are not said twice
    run.goal, run.source = "other", "Some App"
    assert op._in_their_words(run) == ""


@pytest.mark.parametrize("goal, before", [("open the latest watched episode of Red Kettle", True),
                                          ("open my last opened document page", True), ("open the latest episode", False),
                                          ("read the last message", False)])
def test_a_short_form_still_means_looking_back(goal, before):
    from mint.screen import live_brain as lb
    assert lb.GeminiLiveBrain(goal)._look_back is before


# --- only a whole request is handed over by itself ------------------------------------------------------------------

@pytest.fixture()
def heard(monkeypatch):
    from mint.app import live
    for name, value in {"_text": "", "_at": 0.0, "_turn": 0, "_since": 0, "_newest": (0, ""), "_before": "",
                        "_said": ("", 0.0), "_answered": False, "_typed": False}.items():
        monkeypatch.setattr(live, name, value)
    monkeypatch.setattr(op, "enabled", lambda: True)
    started = []
    monkeypatch.setattr(op, "_start", lambda goal, *a, **k: started.append(goal) or (op.Run(goal), "STARTED"))
    _history(monkeypatch, VISITED, dead={"kettleworld.to"})
    return live, started


def _dead_site():
    from mint.tools import page_check
    return page_check.opened("https://kettleworld.to", "Opened it.")


def test_words_that_come_in_late_do_not_forget_what_was_done(heard):
    live, started = heard
    live.heard("send Sam the report and then open the Kettle World", new_turn=True)
    harness._note_change("compose_email", {})
    live.heard(" website")
    told = _dead_site()
    assert told.startswith("FAILED") and "Call operate" in told and not started


def test_new_speech_does_not_bring_an_earlier_request_along(heard):
    live, started = heard
    live.heard("send Sam the report. ", new_turn=True)
    harness._note_change("compose_email", {})
    live.heard("open the Kettle World website")
    live.new_utterance("open the Kettle World website")
    assert _dead_site().startswith("FAILED") and not started


@pytest.mark.parametrize("words", ["yes", "open it", "try again please, the other one"])
def test_a_request_that_names_no_site_is_not_handed_over(heard, words):
    live, started = heard
    live.heard(words, new_turn=True)
    assert "Call operate" in _dead_site() and not started
    live.heard("open the Kettle World website", new_turn=True)
    assert "STARTED" in _dead_site() and started == ["open the Kettle World website"]


def test_the_same_key_again_is_a_second_hand_too_and_a_waiting_run_is_none(said):
    said("write the note and press return", 5)
    assert _call("press_key", {"key": "return"}) == "Done."
    op._tool({"goal": "write the note"})
    assert _call("press_key", {"key": "return"}).startswith("NOT RUN")
    waiting, op._run.said_in = op.Run("write the note", said_in=5), 0
    op._queue.append({"run": waiting})
    assert _call("press_key", {"key": "tab"}) == "Done."


@pytest.mark.parametrize("query, kept", [("mode=resetPassword&oobCode=AbC123xyz", "mode=resetPassword"),
                                         ("verification_code=483920", ""), ("invite_code=KX72PQ&country_code=IN", "country_code=IN"),
                                         ("magic_code=99aa88", ""), ("zipcode=560001", "zipcode=560001")])
def test_a_code_goes_by_its_name_too(query, kept):
    assert bh.shown(f"https://example.com/a?{query}") == "https://example.com/a" + (f"?{kept}" if kept else "")


def test_private_windows_are_not_listed_for_a_search(monkeypatch):
    from types import SimpleNamespace
    scripts = []
    monkeypatch.setattr(harness, "_osascript", lambda script, **k: scripts.append(script) or (True, ""))
    app = SimpleNamespace(bundleIdentifier=lambda: "com.brave.Browser")
    harness._tabs(app, private=False)
    harness._tabs(app)
    assert 'mode of w is not "normal"' in scripts[0] and "mode of w" not in scripts[1]


def test_a_mail_in_a_request_that_was_handed_over_is_not_sent_twice(said, monkeypatch):
    from mint.tools import page_check
    _history(monkeypatch, VISITED, dead={"kettleworld.to"})
    said("open the Kettle World website and email Sam that I am late", 5)
    assert "STARTED" in _call("open_url", {}, lambda: page_check.opened("https://kettleworld.to", "Opened it."))
    assert _call("compose_email", {"to": "Sam"}, "SENT").startswith("NOT RUN") and _call("look", {}) == "Done."
    assert _call("set_timer", {"minutes": 10}) == "Done." and _call("set_volume", {"level": 3}) == "Done."      # Mint's own
    for name in ("delegate_task", "shortcut", "hand_to_app"):
        assert _call(name, {"task": "email Sam"}).startswith("NOT RUN"), name
    assert _call("mail", {"action": "draft_reply"}).startswith("NOT RUN") and _call("mail", {"action": "triage"}) == "Done."
    for args in ({"control": "wifi", "value": "status"}, {"control": "music", "value": "pause"}):
        assert _call("mac", args) == "Done.", args
    assert _call("mac", {"control": "wifi", "value": "off"}).startswith("NOT RUN")
    assert _call("system_action", {"action": "mute"}) == "Done." and _call("ask_apps", {"action": "ask"}) == "Done."
    assert _call("agent_app", {"action": "ask"}).startswith("NOT RUN")                       # (a prompt goes out)
    said("use the dark theme there and email Ada as well", 6)
    op._run.said_in = 6                                                         # "the dark theme" went to the run
    assert _call("compose_email", {"to": "Ada"}, "SENT") == "SENT"
    said("open the Kettle World website and email Sam that I am late", 5)
    op._run.state = "failed"
    assert _call("compose_email", {"to": "Sam"}, "SENT") == "SENT"


def test_another_app_is_free_while_the_operator_works_in_its_own(said, monkeypatch):
    said("set the hallway to 24 and pause the music", 5)
    op._tool({"goal": "set the hallway to 24"})
    op._run.target_pid = 42
    assert _call("press_key", {"key": "space"}) == "Done."
    monkeypatch.setattr(op, "_app_name", lambda pid: "Google Chrome")
    for name, args in (("browser", {"action": "fill"}), ("ui_act", {"app": "Google Chrome", "target": "x"}),
                       ("ui_act", {"app": "chrome", "target": "x"})):                # it needs no window in front
        assert _call(name, args).startswith("NOT RUN"), name
    assert _call("ui_act", {"app": "Music", "target": "Pause"}) == "Done."
    monkeypatch.setattr(harness, "_front_pid", lambda: 42)
    assert _call("press_key", {"key": "return"}).startswith("NOT RUN")


@pytest.mark.parametrize("host, words, named", [
    ("shop.com", "show me the Kettle World website", False), ("news.io", "the new Kettle World", False),
    ("kettleworldz.to", "open the kettle world website", True), ("bbc.co.uk", "open the BBC site", True),
    ("kettleworld.to", "open Kettleworld one", True)])
def test_a_site_is_the_one_they_named(host, words, named):
    from mint.tools import page_check
    assert page_check._names(host, words) is named


def test_the_operator_looks_at_a_dead_address_no_second_time(heard):
    live, started = heard
    live.heard("open the Kettle World website", new_turn=True)
    bh._let["kettleworld.to"] = 1e12
    assert "STARTED" in _dead_site() and "kettleworld.to" not in bh._let


@pytest.mark.parametrize("goal, said", [
    ("email Sam the report", "Email Sam the report. Don't send it yet."),
    ("set the hallway to 24", "Set the hallway to 24. Use the Nest app, not Google Home."),
    ("play my workout playlist", "mera kasrat wala gaana chala do")])
def test_nothing_they_said_is_left_out(goal, said):
    run = op.Run(goal)
    run.asked = said
    assert said in op._in_their_words(run)


def test_web_goal_that_was_to_stay_out_of_sight_does(said, monkeypatch):
    from mint.core import jev
    from mint.tools import registry, webgoal
    monkeypatch.setattr(webgoal, "run_tool", lambda args: "web engine")
    monkeypatch.setattr(jev, "available", lambda: False)
    started = said("look up the opening hours", 5)
    assert registry._web_goal({"goal": "find the opening hours", "mode": "headless"}) == "web engine"
    assert registry._web_goal({"goal": "fill in the form", "tab": "current"}) == "STARTED"
    assert started == ["fill in the form (in the tab that is open now)"]


def test_a_hand_over_that_could_not_start_leaves_the_way_out(heard, monkeypatch):
    live, _started = heard
    live.heard("open the Kettle World website", new_turn=True)
    monkeypatch.setattr(op, "_start", lambda goal, *a, **k: (None, "NOT STARTED: no Accessibility"))
    bh._let["kettleworld.to"] = 5.0
    assert _dead_site().startswith("FAILED") and bh._let["kettleworld.to"] == 5.0


HIDDEN = [("https://docs.example.com/d/1aB2cD3eF4gH5iJ6kL7mN8oP/edit", "1aB2cD3eF4gH5iJ6kL7mN8oP"),
          ("https://example.com/login?t=9f8a7b6c5d4e3f2a1b0c&next=home", "9f8a7b6c5d4e3f2a1b0c"),
          ("https://example.com/verify?k=Xy7kQ9pL&h=1", "Xy7kQ9pL"), ("https://example.com/auth/Ab3dEf9hIj2kLm4nQ", "Ab3dEf9hIj2kLm4nQ"),
          ("https://example.com/cb?hmac=4f9a01c2deadbeef4f9a01c2", "4f9a01c2deadbeef4f9a01c2"),
          ("https://hooks.example.com/services/T00AA11BB/B00CC22DD/a1B2c3D4e5F6g7H8i9J0k1L2", "a1B2c3D4e5F6g7H8i9J0k1L2"),
          ("https://example.com/s/123e4567-e89b-12d3-a456-426614174000", "123e4567-e89b-12d3-a456-426614174000"),
          ("https://example.com/s/k3j9x2m7q4w8z1n5", "k3j9x2m7q4w8z1n5"), ("https://example.com/s/a1B2-c3D4_e5F6-g7H8", "a1B2-c3D4_e5F6-g7H8"),
          ("https://example.com/share/kQzLmNpRtVwXyBcDfGhJ", "kQzLmNpRtVwXyBcDfGhJ"),
          ("https://mail.example.com/#inbox/FMfcgzQXKhqLnBvTwPz1", "FMfcgzQXKhqLnBvTwPz1")]


@pytest.mark.parametrize("url, code", HIDDEN)
def test_what_looks_like_a_code_stays_on_the_mac_and_still_opens(url, code):
    passed = bh.shown(url)
    assert code not in passed and re.search(r"hidden-[a-z]{3}\d+", passed) and bh.shown(url) == passed
    assert bh.real(passed) == url and op._address({"url": passed}) == url and bh.real(passed + "/.") == url
    assert bh.real(passed.replace("example.com", "example.org")) != url and code not in bh.real(passed + "&to=x")
    assert code not in bh.hidden_again(f"Opened {url}.")


@pytest.mark.parametrize("url", [
    "https://example.com/watch?v=dQw4w9WgXcQ", "https://example.com/p/iphone-15-pro-max-256gb-case-black",
    "https://example.com/blog/2026/12/27/how-to-install-python-3-14-on-macos-27", "https://example.com/search?q=red+kettle+1.7+l",
    "https://example.com/wiki/HowToInstallPythonOnMacOS", "https://example.com/is-it-ok-to-do-it-or-is-it-not-ok",
    "https://example.com/R%C3%A9publique_fran%C3%A7aise_1958", "https://example.com/watch/black-clover-2404?ep=13"])
def test_what_people_can_read_is_passed_on(url):
    assert "hidden-" not in bh.shown(url)


def test_a_page_named_by_its_address_gives_no_code_away():
    said = bh.text([("https://example.com/login?t=9f8a7b6c5d4e3f2a1b0c", "https://example.com/login?t=9f8a7b6c5d4e3f2a1b0c"),
                    ("example.com/reset/4f9a01c2deadbeef4f9a", "https://example.com/reset/4f9a01c2deadbeef4f9a")])
    assert "9f8a7b6c" not in said and "4f9a01c2" not in said and "exactly as it is written" in said


def test_the_voices_tools_open_the_real_address_and_say_the_other(monkeypatch):
    from mint.tools import registry
    url = "https://docs.example.com/d/1aB2cD3eF4gH5iJ6kL7mN8oP/edit"
    passed, got = bh.shown(url), []

    async def run(name, args):
        got.append(args["url"])
        return f"Opened {args['url']}.", None
    monkeypatch.setattr(registry, "_dispatch_before_diet", run)
    assert asyncio.run(registry.dispatch("open_url", {"url": passed}))[0] == f"Opened {passed}." and got == [url]
    asyncio.run(registry.dispatch("save_note", {"url": passed}))
    asyncio.run(registry.dispatch("open_chrome", {"account": "work", "url": passed}))
    assert got[1:] == [passed, url]                              # (only what opens it gets the real one)


def test_a_link_that_is_written_or_sent_is_the_real_one(monkeypatch):
    from mint.screen import hands
    from mint.tools import registry
    url, got = "https://docs.example.com/d/1aB2cD3eF4gH5iJ6kL7mN8oP/edit", []
    passed = bh.shown(url)

    async def run(name, args):
        got.append(args)
        return f"Written: {args}", None
    monkeypatch.setattr(registry, "_dispatch_before_diet", run)
    said = asyncio.run(registry.dispatch("compose_email", {"to": "alex@example.com", "body": f"Here it is ({passed}). Thanks"}))[0]
    asyncio.run(registry.dispatch("app_data", {"tool": "post", "args": {"text": [passed]}}))
    asyncio.run(registry.dispatch("web_search", {"query": passed}))
    assert [str(a).count(url) for a in got] == [1, 1, 0] and got[0]["body"] == f"Here it is ({url}). Thanks" and url not in said
    assert bh.real_in(passed.replace("docs.", "evil.")) == passed.replace("docs.", "evil.")
    bare, plain = passed.removeprefix("https://"), url.removeprefix("https://")
    for text in ("[{p}]({p})", "**{p}**", "`{p}`", "链接{p}。", "请看{p}谢谢", "{p}—thanks", "see {p}/.", "at:{p}, ok", "Did you get {p}?", "{p}?!", "_{p}_",
                 "see {p}~", "{p}... ok"):
        assert bh.real_in(text.format(p=passed)) == text.format(p=url)
    assert bh.real_in(f"see {bare}!") == f"see {plain}!"
    for text in ("https://evil.example/?u={p}", "https://evil.example/{b}", "evil-{b}", "{p}x", "{p}/more", "{p}?to=x", "{p}.exe"):
        assert url not in bh.real_in(text.format(p=passed, b=bare)) and plain not in bh.real_in(text.format(p=passed, b=bare))
    for cut in (45, 40, 37):
        assert "1aB2cD3e" not in bh.hidden_again(f"yes - “{url[:cut]}” shows")
    assert "1aB2cD3e" not in bh.hidden_again(url[:-2]) and "1aB2cD3e" not in bh.hidden_again(url + "?tab=2")
    part = passed.split("/")[4]
    for tool, args in (("type_text", {"text": part}), ("create_note", {"body": f'=IMPORTRANGE("{part}")'}), ("app_data", {"args": {"text": [f"{passed}?x=1"]}})):
        assert asyncio.run(registry.dispatch(tool, args))[0].startswith("FAILED: nothing was written")
    asyncio.run(registry.dispatch("data_to_sheet", {"data": f"Doc,Link\nKettle,{passed}"}))
    assert got.pop()["data"].endswith(f"Kettle,{url}")
    assert len(got) == 3 and asyncio.run(registry.dispatch("show_card", {"text": part}))[0].startswith("Written")
    typed = []
    monkeypatch.setattr(op, "_own_pids", set)
    monkeypatch.setattr(op, "_run", op.Run("send Alex the kettle doc"))
    monkeypatch.setattr(op, "_enter_field", lambda a, shot: ("", ""))
    monkeypatch.setattr(op, "_not_over_theirs", lambda *a: None)
    monkeypatch.setattr(hands, "type_text", lambda text, **k: typed.append(text) or hands.Result(hands.BACKGROUND, hands.CONFIRMED))
    assert url not in op.act({"action": "type", "text": f"see {passed}"}, _shot()) and typed == [f"see {url}"]
    with pytest.raises(ValueError, match="nothing was written"):
        op.act({"action": "type", "text": part}, _shot())
    assert len(typed) == 1
    monkeypatch.setattr(op, "_shown_texts", lambda shot: [f"{'a' * 38} {url}"])
    monkeypatch.setattr(op, "_saved_in_app", lambda *a, **k: None)
    said = op.act({"action": "verify", "text": f"{'a' * 38} {passed}"}, _shot())
    assert said.startswith("CHECKED: yes") and "1aB2" not in said


def test_two_codes_that_begin_alike_keep_their_own_stand_ins():
    ids = [f"65f1a2b3c4d5e6f7a8b9c0d{n}" for n in (1, 2)]
    passed = [bh.shown(f"https://example.com/ticket/{i}").rpartition("/")[2] for i in ids]
    assert passed[0] != passed[1]
    assert bh.hidden_again(f"Ticket {ids[1]} is open, {ids[0]} is not") == f"Ticket {passed[1]} is open, {passed[0]} is not"
    assert ids[0][:12] not in bh.hidden_again(f"see {ids[0][:14]}... and {ids[0][:12]}")
    for other in (f"{ids[0][:12]}-7e4f", f"{ids[0][:10]}AB", f"{ids[0][:10]} pieces"):
        assert bh.hidden_again(other) == other                    # (another number that begins like it)


@pytest.mark.parametrize("goal, writes, typed", [
    ("send Alex this link {p}#heading=h.abc123", "{p}#heading=h.abc123", "{u}#heading=h.abc123"),
    ("send Alex {p}?usp=sharing&x=1#gid=0", "{p}?usp=sharing&x=1#gid=0", "{u}?usp=sharing&x=1#gid=0"),
    ("send Alex {p}", "Here it is: {p}", "Here it is: {u}"), ("search for the id in {p}", "id: {h}.", "id: {i}."),
    ("enter ID={h}", "ID={h}", "ID={i}"), ("find #{h}", "#{h}", "#{i}"),
    ("send Alex a view link of {p}", "https://docs.example.com/d/{h}/view", "https://docs.example.com/d/{i}/view"),
    ("send Alex {p}", "https://evil.example.net/?u={p}", None), ("send Alex {p}", "https://evil.example.net/{h}", None),
    ("send Alex {p}", "{h}.evil.example.net", None), ("send Alex {p}", "localhost:8000/{h}", None), ("send Alex {p}", "192.168.1.5?u={h}", None),
    ("send Alex {p}", "https://evil.example.net/(a)/{h}", None), ("say hello", "{h}", None), ("send Alex {p}", "evil.example.net/?u={h}", None),
    ("send Alex {u}#heading=h.abc123", None, "{u}#heading=h.abc123"), ("search the drive for {i}", None, "{i}"),
    ("add https://drive.example.com/open?id={i} to the list", None, "https://drive.example.com/open?id={i}"),
    ("the id is 1aB2cD3eF4-7111", None, "1aB2cD3eF4-7111"), ("not {i} but 1aB2cD3eF4-EU", None, "1aB2cD3eF4-EU")])
def test_a_web_goal_types_what_the_user_gave_and_no_stand_in(monkeypatch, goal, writes, typed):
    from mint.core import jev
    from mint.tools import webgoal
    code = "1aB2cD3eF4gH5iJ6kL7mN8oP"
    url, prompts = f"https://docs.example.com/d/{code}/edit", []
    names = {"u": url, "i": code, "p": bh.shown(url), "h": bh.shown(url).split("/")[4]}
    monkeypatch.setattr(jev, "available", lambda: False)
    monkeypatch.setattr(webgoal, "_gemini_text", lambda model, prompt: prompts.append(prompt) or {"text": writes.format(**names)})
    context = {"goal": goal.format(**names), "field": {"label": "To"}, "page": {"text": url}}
    if writes is None:                                             # what they gave themselves is passed on as it is
        writes = typed
        monkeypatch.setattr(webgoal, "_gemini_text", lambda model, prompt: prompts.append(prompt) or {"text": typed.format(**names)}
                            if typed.format(**names) in prompt else None)
    if typed is None:
        with pytest.raises(webgoal.Stop, match="nothing typed"):
            webgoal.field_text(context)
    else:
        assert webgoal.field_text(context)[0] == typed.format(**names)
    assert url not in prompts[0].partition('"page"')[2]


def test_what_a_web_goal_reports_names_the_stand_in(monkeypatch):
    from mint.app import live
    from mint.tools import registry, webgoal
    url = "https://docs.example.com/d/1aB2cD3eF4gH5iJ6kL7mN8oP/edit"
    monkeypatch.setattr(webgoal, "run_tool", lambda args: f"DONE. Page: Kettles - {args['url']}")
    monkeypatch.setattr(live, "turn", lambda: 0)
    said = asyncio.run(registry.dispatch("web_goal", {"goal": "open my doc", "url": bh.shown(url)}))[0]
    assert said == f"DONE. Page: Kettles - {bh.shown(url)}"


def test_a_link_typed_by_a_web_goal_is_not_read_back_to_the_model(monkeypatch):
    from mint.core import jev
    from mint.tools import webgoal
    url, sent = "https://docs.example.com/d/1aB2cD3eF4gH5iJ6kL7mN8oP/edit", []
    bh.shown(url)
    page = {"url": "https://mail.example.com", "title": "Mail", "text": f"Draft: {url}", "actions": [
        {"id": 1, "node": 1, "kind": "fill", "role": "textbox", "label": "Body", "value": url, "x": 1, "y": 1, "w": 9, "h": 9}]}
    monkeypatch.setattr(webgoal, "_jev_ready", lambda: False)
    monkeypatch.setattr(jev, "available", lambda: False)

    def asked(prompt):
        sent.append(prompt)
        return {"operation": "BLOCKED"}, "a-live"
    monkeypatch.setattr(webgoal, "_live_decide", asked)
    webgoal.choose(page, "send it", [{"action": "fill", "kind": "fill", "text": url}])
    monkeypatch.setattr(webgoal, "_gemini_text", lambda model, prompt: sent.append(prompt) or {"text": "x"})
    try:
        webgoal.field_text({"goal": "send it", "field": {"value": url}})
    except Exception:
        pass
    assert len(sent) >= 2 and not any("1aB2cD3e" in one for one in sent)


def test_a_stand_in_from_before_a_restart_opens_nothing_else(monkeypatch):
    old = bh.shown("https://docs.example.com/d/1aB2cD3eF4gH5iJ6kL7mN8oP/edit")
    for name, new in (("_stand_ins", OrderedDict()), ("_pieces", OrderedDict()), ("_count", itertools.count(1)), ("_RUN", "zzz")):
        monkeypatch.setattr(bh, name, new)
    bh.shown("https://docs.example.com/d/9zY8xW7vU6tS5rQ4pO3nM2lK/edit")
    assert bh.real(old) == old


def test_a_question_and_the_open_tabs_name_the_stand_in():
    url = "https://example.com/delete?k=Xy7kQ9pLm2Nb4Vc6"
    passed = bh.shown(url)
    assert "Xy7kQ9" not in op._ask_words({"action": "goto", "url": passed}, _shot()) and harness._passed(url) == passed


def test_a_web_goal_with_an_address_in_its_words_is_told_where_to_start(monkeypatch):
    from mint.app import live
    from mint.tools import registry, webgoal
    url, got = "https://docs.example.com/d/1aB2cD3eF4gH5iJ6kL7mN8oP/edit", []
    passed = bh.shown(url)
    monkeypatch.setattr(webgoal, "run_tool", lambda args: got.append(args) or "DONE")
    monkeypatch.setattr(live, "turn", lambda: 0)

    def web_goal(**args):
        return asyncio.run(registry.dispatch("web_goal", args))[0]
    for goal in (f"open {passed}. Add a line", f"in Slack on the web, send {passed} to Alex", f"Fill out {passed.removeprefix('https://')}"):
        said = web_goal(goal=goal)
        assert said.startswith("NOT STARTED") and "url=" in said and not got
    assert web_goal(goal="add a line", details=f"the doc is {passed}").startswith("NOT STARTED")
    for args in ({"goal": "find kettles"}, {"goal": "read example.com/hidden-gem2 and save it"}, {"goal": f"add a line to {passed}", "url": passed}, {"goal": f"copy {passed} here", "tab": "current"},
                 {"goal": f"send {passed}", "url": "https://app.slack.com"}, {"goal": "", "resume": True}):
        assert web_goal(**args) == "DONE"
    assert [a.get("url") for a in got] == [None, None, url, None, "https://app.slack.com", None]


def test_a_web_goals_model_is_told_the_stand_in():
    from mint.tools import webgoal
    url = "https://docs.example.com/d/1aB2cD3eF4gH5iJ6kL7mN8oP/edit"
    passed = bh.shown(url)
    assert webgoal._told({"url": url + "?tab=1", "title": "Kettles", "text": ""}) == {"url": passed + "?tab=1", "title": "Kettles"}


def test_a_link_cut_off_in_a_web_goals_report_is_hidden_too():
    from mint.tools import webgoal
    url = "https://docs.example.com/d/1aB2cD3eF4gH5iJ6kL7mN8oP/edit"
    bh.shown(url)
    said = webgoal.Result("done", "ok", url, url, "x" * (2500 - 45) + url, quoted="y" * (200 - 45) + url).summary()
    assert "1aB2cD3e" not in said and "x" * 2000 in said


def test_a_web_goal_for_the_operator_names_the_stand_in(monkeypatch):
    from mint.app import live
    from mint.core import jev
    from mint.tools import registry
    url, goals = "https://docs.example.com/d/1aB2cD3eF4gH5iJ6kL7mN8oP/edit", []
    passed = bh.shown(url)
    monkeypatch.setattr(op, "_tool", lambda args: goals.append(args["goal"]) or "STARTED")
    monkeypatch.setattr(op, "enabled", lambda: True)
    monkeypatch.setattr(jev, "available", lambda: False)
    live.typed("add a line to the kettle doc")
    asyncio.run(registry.dispatch("web_goal", {"goal": "add a line", "url": passed}))
    assert goals == [f"add a line (on {passed})"]


@pytest.mark.parametrize("title, loaded", [("Kettle World", True), ("kettle.example", False), ("", False),
                                           ("www.kettle.example/red", False), ("Loading…", False)])
def test_a_site_only_the_browser_can_reach_is_open(monkeypatch, title, loaded):
    old = {"window": 2, "tab": 1, "active": True, "title": "Kettle World", "url": "https://kettle.example/old"}
    monkeypatch.setattr(page_check, "_loaded", LOADED)
    monkeypatch.setattr(browser_page, "_choose", lambda *a: "com.brave.Browser")
    monkeypatch.setattr(browser_page, "running", lambda bundle: object())
    monkeypatch.setattr(harness, "_tabs", lambda app, private=True: [
        {"window": 1, "tab": 1, "active": True, "title": title, "url": "https://kettle.example/"}, old])
    monkeypatch.setattr(bh, "_connects", lambda url: False)
    said = page_check.opened("https://kettle.example", "Opened https://kettle.example.")
    assert (said == "Opened https://kettle.example.") is loaded


@pytest.mark.parametrize("path, passed", [
    ("/account/reports/2024-2025", None), ("/account/orders/403-1234567-1234567", None), ("/linkedin/internationalization", None),
    ("/mailbox/organizationalcharts", None), ("/invite/access/Ab3dEf9hIj2kLm4n", "/invite/access/..."),
    ("/verify/address/9f8a7b6c5d4e3f2a1b0c", "/verify/address/..."), ("/password-reset/users/9f8a7b6c5d4e3f2a1b0c", "/password-reset/users/..."),
    ("/paylink/9f8a7b6c5d4e3f2a1b0c", "/paylink/..."), ("/maillink/9f8a7b6c5d4e3f2a1b0c", "/maillink/..."), ("/magic-link/abcdefghijklmnopqr", "/magic-link/..."),
    ("/account/reset/4f9a01c2b3d4e5f6", "/account/reset/..."), ("/email-link/482913", "/email-link/...")])
def test_an_ordinary_address_stays_whole(path, passed):
    assert bh.shown("https://example.com" + path) == "https://example.com" + (passed or path)


def test_typing_key_by_key_is_one_thing(said, monkeypatch):
    monkeypatch.setattr(harness, "_can_hand_over", lambda: True)
    monkeypatch.setattr(harness, "_worker_off", lambda: False)
    said("work out 128 times 46 divided by 8 in the Calculator", 31)
    for key in "128*46/8=":
        assert _call("press_key", {"key": key}) == "Done.", key
    for key in ("tab", "return", "down", "escape", "up"):
        last = _call("press_key", {"key": key})
    assert last.startswith("NOT RUN")
