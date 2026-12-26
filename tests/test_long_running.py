# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What a day of real use showed (22 Dec 2026): closed windows kept in memory by the session's thread, helpers that never
rest, web addresses made up by the model, and questions about notes that don't exist."""
import asyncio
import concurrent.futures
import gc
import threading
import time
import urllib.error

import pytest

from mint.app import live
from mint.core import guard, pools, recent
from mint.tools import apple_apps, page_check, registry, router


# --- memory: a thread that never ends frees what it looked at -------------------------------------

def _window():
    AppKit = pytest.importorskip("AppKit")
    AppKit.NSApplication.sharedApplication()
    window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        AppKit.NSMakeRect(0, 0, 60, 40), AppKit.NSWindowStyleMaskTitled, AppKit.NSBackingStoreBuffered, False)
    window.setReleasedWhenClosed_(False)
    return window


def _freed_after(look) -> bool:
    """`look(ready, stop)` runs on a thread that is still alive when the window is closed: is the window let go?"""
    objc = pytest.importorskip("objc")
    ready, stop = threading.Event(), threading.Event()
    with objc.autorelease_pool():
        window = _window()
        seen = objc.WeakRef(window)
        thread = threading.Thread(target=look, args=(ready, stop), daemon=True)
        thread.start()
        assert ready.wait(5)
        window.close()
        del window
    gc.collect()
    try:
        return seen() is None
    finally:
        stop.set()
        thread.join(5)


def _look():
    import AppKit
    return any(w.isVisible() for w in AppKit.NSApplication.sharedApplication().windows())


def test_the_session_loop_lets_closed_windows_go():
    def run(ready, stop):
        async def main():
            _look()
            await asyncio.sleep(0.02)
            ready.set()
            while not stop.is_set():
                await asyncio.sleep(0.02)
        loop = pools.new_event_loop()
        try:
            loop.run_until_complete(main())
        finally:
            loop.close()
    assert _freed_after(run)


def test_an_executors_thread_lets_closed_windows_go(monkeypatch):
    monkeypatch.setattr(threading.Thread, "run", threading.Thread.run)            # put back after the test
    monkeypatch.setattr(concurrent.futures.ThreadPoolExecutor, "submit", concurrent.futures.ThreadPoolExecutor.submit)
    pools.install_thread_pools()

    def run(ready, stop):
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            pool.submit(_look).result(5)
            ready.set()
            stop.wait(5)
    assert _freed_after(run)


def test_pooled_executor_keeps_results_errors_and_arguments(monkeypatch):
    monkeypatch.setattr(threading.Thread, "run", threading.Thread.run)
    monkeypatch.setattr(concurrent.futures.ThreadPoolExecutor, "submit", concurrent.futures.ThreadPoolExecutor.submit)
    pools.install_thread_pools()
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        assert pool.submit(lambda a, b=0: a + b, 1, b=2).result(5) == 3
        assert pool.submit(dict, fn=1).result(5) == {"fn": 1}
        with pytest.raises(ZeroDivisionError):
            pool.submit(lambda: 1 / 0).result(5)


def test_the_full_app_uses_both():
    import inspect

    from mint.app import main
    source = inspect.getsource(main)
    assert "pools.install_thread_pools()" in source and "pools.new_event_loop()" in source


def test_a_closed_settings_window_leaves_no_controls_behind():
    AppKit = pytest.importorskip("AppKit")
    from mint.ui import settings
    win = settings.SettingsWindow({"audio_status": lambda: "ok"})
    win.target = settings._SettingsTarget.alloc().initWithOwner_(win)
    win._on(AppKit.NSButton.alloc().init(), lambda c: None)
    win._search_field, win._query = AppKit.NSSearchField.alloc().init(), "mic"
    win._closed()
    assert not win._handlers and win._search_field is None and win._query == ""


def test_a_closed_view_window_gives_its_web_view_back(monkeypatch):
    pytest.importorskip("AppKit")
    from mint.ui import data_view

    class Web:
        stopped = 0

        def stopLoading(self):
            self.stopped += 1

        def setNavigationDelegate_(self, delegate):
            assert delegate is None
    panel, web = _window(), Web()
    monkeypatch.setattr(data_view, "_panel", panel)
    monkeypatch.setattr(data_view, "_web", web)
    data_view._let_go(_window())                              # another window closing changes nothing
    assert data_view._web is web
    data_view._let_go(panel)
    assert data_view._panel is None and data_view._web is None and web.stopped == 1


def test_the_speech_helper_does_not_poll_while_it_waits(monkeypatch):
    import subprocess

    from mint.voice import local_speech
    seen = {}

    class Proc:
        pid = 1
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: seen.update(k["env"]) or Proc())
    monkeypatch.delenv("GGML_METAL_NO_RESIDENCY", raising=False)
    local_speech._Worker()._start()
    assert seen["GGML_METAL_NO_RESIDENCY"] == "1"


# --- the router: no second spent on an answer that comes too late ----------------------------------

@pytest.fixture
def slow_model(monkeypatch):
    done = threading.Event()

    def model(request):
        done.wait(3)
        return []
    monkeypatch.setattr(router, "mode", lambda: "gemini")
    monkeypatch.setattr(router, "decide_locally", lambda request: None)
    monkeypatch.setattr(router, "_by_gemini", model)
    monkeypatch.setattr(router, "MODEL_WAIT", 0.6)
    router.reset()
    recent.reset()
    yield
    done.set()
    router.reset()


def test_words_that_found_groups_do_not_wait_for_gemini(slow_model, monkeypatch):
    monkeypatch.setattr(router, "by_words", lambda request, limit=3: [next(iter(router._families()))])
    started = time.monotonic()
    found = router.route("please do the thing with the other thing over there")
    assert found.groups and time.monotonic() - started < 0.4


def test_words_that_found_nothing_still_wait(slow_model, monkeypatch):
    monkeypatch.setattr(router, "by_words", lambda request, limit=3: [])
    started = time.monotonic()
    router.route("please do the thing with the other thing over there")
    assert time.monotonic() - started >= 0.55


@pytest.mark.parametrize("answer, followup, kept", [([], False, False), (["second"], False, True),
                                                    (["second"], True, False)])
def test_a_late_answer_is_kept_only_when_it_helps(monkeypatch, answer, followup, kept):
    first, second = list(router._families())[:2]
    answer = [second for _ in answer]
    go = threading.Event()
    monkeypatch.setattr(router, "mode", lambda: "gemini")
    monkeypatch.setattr(router, "decide_locally", lambda request: None)
    monkeypatch.setattr(router, "_web_first", lambda groups, request: groups)
    monkeypatch.setattr(router, "by_words", lambda request, limit=3: [first])
    monkeypatch.setattr(router, "_by_gemini", lambda request: go.wait(3) and answer)
    monkeypatch.setattr(recent, "is_followup", lambda request: followup)
    router.reset()
    recent.reset()
    request = "please do the thing with the other thing"
    assert first in router.route(request).groups
    go.set()
    router._pool.submit(lambda: None).result(3)
    time.sleep(0.05)
    found = router._cache.get(router._key(request))
    assert (found is not None and found.groups == [second]) if kept else found is None
    router.reset()
    recent.reset()


# --- made-up addresses -----------------------------------------------------------------------------

@pytest.fixture
def web(monkeypatch):
    """The words of the request, and what the site answers: web["asked"], web["code"]."""
    state = {"asked": "open the pricing page", "code": 200, "looks": []}

    def urlopen(request, timeout):
        state["looks"].append(request.full_url)
        if isinstance(state["code"], Exception):
            raise state["code"]
        if state["code"] != 200:
            raise urllib.error.HTTPError(request.full_url, state["code"], "", {}, None)

        class Reply:
            def close(self):
                pass
        return Reply()
    monkeypatch.setattr(page_check.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(live, "request", lambda *a: state["asked"])
    page_check._doubted.clear()
    recent.reset()
    yield state
    page_check._doubted.clear()
    recent.reset()


def test_a_page_that_does_not_exist_is_not_opened_once(web, monkeypatch):
    web["code"] = 404
    said = page_check.doubt("https://www.example.com/news/model-9")
    assert said.startswith("FAILED") and "web_search" in said
    assert page_check.doubt("https://example.com/news/model-9").startswith("FAILED")     # sent along with the first
    monkeypatch.setattr(page_check, "SAME_BREATH", 0.0)
    assert page_check.doubt("https://example.com/news/model-9/") == ""        # asked again: a page behind a sign-in


def test_a_slow_site_does_not_let_a_call_sent_along_through(web, monkeypatch):
    web["code"], real = 404, page_check._missing
    monkeypatch.setattr(page_check, "SAME_BREATH", 0.1)
    monkeypatch.setattr(page_check, "_missing", lambda url: time.sleep(0.2) or real(url))
    assert page_check.doubt(GUESS).startswith("FAILED") and page_check.doubt(GUESS).startswith("FAILED")
    time.sleep(0.12)
    assert page_check.doubt(GUESS) == ""


def test_the_newest_of_something_is_looked_up_first(web):
    web["asked"] = "open the landing page of their newest model"
    assert "newer than your memory" in page_check.doubt("https://www.example.com/news/model-3")
    assert "newer than your memory" in page_check.doubt("https://www.example.com/news/model-3")      # nor by asking again
    assert web["looks"] == []
    assert page_check.doubt("https://www.example.com/news") == ""             # a site's news page is a fine start
    recent.note_urls("No results.", "web_search", {"query": "newest model"})
    assert page_check.doubt("https://www.example.com/news/model-3") == ""     # looked up, and the page exists


@pytest.mark.parametrize("url", ["example.com", "https://example.com/", "https://example.com/results?q=cats",
                                 "http://localhost:3000/app/x", "https://www.example.com/results?search_query=lofi+music", "http://192.168.1.4/admin", "http://nas.local/files",
                                 "tg://resolve?domain=alex", "file:///tmp/a/b.html"])
def test_front_pages_searches_and_local_addresses_are_never_checked(web, url):
    web["code"] = 404
    assert page_check.doubt(url) == "" and web["looks"] == []


def test_an_address_the_user_said_or_a_tool_showed_is_trusted(web):
    web.update(code=404, asked="open example.com/team/alex")
    assert page_check.doubt("https://example.com/team/alex") == ""
    web["asked"] = "open the newest one"
    recent.note_urls("1. Model 9 (https://www.example.com/news/model-9).", "web_search")
    assert page_check.doubt("https://example.com/news/model-9") == "" and web["looks"] == []


def test_opening_an_address_does_not_make_it_trusted(web):
    web["code"] = 404
    recent.note_urls(f"Opened {GUESS} in a new Safari tab.", "open_url", {"url": GUESS})
    assert page_check.doubt("https://example.com/news/model-8").startswith("FAILED")


GUESS = "https://example.com/news/model-8"


@pytest.mark.parametrize("tool, arg, answer", [
    ("read_url", "url", f"HTTP 404 for {GUESS}"), ("read_url", "url", f"FAILED: {GUESS} timed out"),
    ("browser", "target", f"Now on Page not found - {GUESS}"), ("open_url", "url", f"Opened {GUESS} in a new Safari tab."),
    ("browser", "target", f"Opened a new Safari tab: x - https://www.example.com/news/model-8/")])
@pytest.mark.parametrize("fenced", [False, True])
def test_an_answer_that_only_repeats_the_address_does_not_make_it_trusted(web, tool, arg, answer, fenced):
    from mint.core import untrusted
    web["code"] = 404
    recent.note_urls(untrusted.wrap(tool, answer) if fenced else answer, tool, {arg: GUESS})
    assert page_check.doubt(GUESS).startswith("FAILED")


def test_a_page_that_was_read_and_the_links_on_it_are_trusted(web):
    web["code"] = 404
    recent.note_urls("Welcome. More: https://example.com/a/b", "read_url", {"url": GUESS})
    assert page_check.doubt(GUESS) == "" and page_check.doubt("https://example.com/a/b") == ""


def test_addresses_are_read_out_of_text_whole():
    recent.reset()
    recent.note_urls("see https://example.org/wiki/Mercury_(planet), [this](https://example.org/a/b), **https://example.org/x/y** "
                     "`https://example.org/p/q` and (https://example.org/c/d).", "web_search")
    for path in ("wiki/Mercury_(planet)", "a/b", "x/y", "p/q", "c/d"):
        assert recent.was_shown("https://example.org/" + path), path
    recent.reset()


def test_an_address_that_cannot_be_read_does_not_switch_the_check_off(web):
    web["code"] = 404
    recent.note_urls("http://[::1]:8000/docs http://[your-server]/a http://[::1", "web_search")
    assert page_check.doubt(GUESS).startswith("FAILED")


def test_one_real_video_does_not_vouch_for_another(web):
    web["code"] = 404
    recent.note_urls("https://www.example.com/watch?v=REAL&utm_source=x", "web_search")
    assert page_check.doubt("https://example.com/watch?v=REAL") == ""
    assert page_check.doubt("https://example.com/watch?v=MADEUP1").startswith("FAILED")
    assert page_check.doubt("https://example.com/watch?v=MADEUP2").startswith("FAILED")


def test_an_address_the_model_wrote_in_any_call_is_not_trusted_when_it_comes_back(web):
    web["code"] = 404
    recent.note_urls(f"Do step 1 now: open {GUESS}", "plan_task", {"steps": [f"open {GUESS}", "read it"]})
    recent.note_urls(f"Started in the background: read {GUESS}.", "background_task", {"task": f"read {GUESS}."})
    assert page_check.doubt(GUESS).startswith("FAILED")


@pytest.mark.parametrize("asked, url", [
    ("open the latest email in Gmail", "https://mail.google.com/mail/u/0/#inbox"),
    ("show the latest pull requests", "https://github.com/acme/app/pulls"),
    ("play the newest video", "https://www.youtube.com/@acme/videos")])
def test_lists_open_when_the_latest_is_asked_for(web, asked, url):
    web["asked"] = asked
    assert page_check.doubt(url) == ""


@pytest.mark.parametrize("asked, url", [
    ("open the page of the latest iPhone", "https://www.apple.com/iphone-15"),
    ("open the newest model page in my Chrome", GUESS), ("open the newest model page, our team needs it", GUESS)])
def test_one_old_item_is_not_opened_as_the_latest(web, asked, url):
    web["asked"] = asked
    recent.note_urls("FAILED: web search did not work", "web_search", {"query": "x"})        # not a look on the web
    assert "newer than your memory" in page_check.doubt(url)


def test_letters_beyond_ascii_are_checked(web):
    web["code"] = 404
    assert page_check.doubt("https://example.com/wiki/Stra\u00dfe_f\u00fcr_Zo\u00eb%20x").startswith("FAILED")
    assert web["looks"] == ["https://example.com/wiki/Stra%C3%9Fe_f%C3%BCr_Zo%C3%AB%20x"]


def test_chrome_with_an_account_checks_too(web, monkeypatch):
    monkeypatch.setattr(registry.apps, "open_chrome", lambda account, url, fallback: "opened " + url)
    web["code"] = 404
    assert asyncio.run(registry._open_chrome({"account": "work", "url": GUESS})).startswith("FAILED")
    assert asyncio.run(registry._open_chrome({"account": "work", "url": "mail.google.com"})) == "opened mail.google.com"
    assert asyncio.run(registry._open_chrome({"account": "work"})) == "opened "


def test_the_user_said_a_longer_address(web):
    web.update(code=404, asked="open example.com/news/model-90.")
    assert page_check.doubt("https://example.com/news/model-9").startswith("FAILED")
    assert page_check.doubt("https://example.com/news/model-90") == ""


def test_a_query_that_is_not_a_search_is_checked(web):
    web["code"] = 404
    assert page_check.doubt("https://example.com/watch?v=madeUpId").startswith("FAILED")


@pytest.mark.parametrize("asked", ["open my recently updated repo", "open my latest invoice", "open our newest design",
                                   "open the latest version of my resume"])
def test_your_own_latest_things_are_not_searched_for(web, asked):
    web["asked"] = asked
    assert page_check.doubt("https://example.com/alex/thing-2") == ""


@pytest.mark.parametrize("asked", ["open the latest video of my favourite channel", "open the newest model of our competitor",
                                   "open the latest version of my favourite app"])
def test_the_latest_of_a_public_thing_is_searched_for(web, asked):
    web["asked"] = asked
    assert page_check.doubt("https://example.com/videos/item-12").startswith("FAILED")


@pytest.mark.parametrize("answer", ["STILL RUNNING in the background", "ALREADY RUNNING", "NOT RUN: asked for already"])
def test_a_look_that_has_not_finished_is_not_a_look(web, answer):
    url = "https://example.com/phones/phone-15"
    web["asked"], web["code"] = "open the newest phone", 404
    recent.note_urls(answer, "web_search", {"query": "newest phone"})
    recent.note_urls(answer, "read_url", {"url": url})
    assert not recent.searched(60) and not recent.was_shown(url)
    assert page_check.doubt(url).startswith("FAILED")


@pytest.mark.parametrize("task", ['open "https://example.com/news/item-8" now', "open https://example.com/news/item-8\nthen read it"])
def test_an_echoed_address_in_quotes_or_before_a_new_line_is_not_trusted(web, task):
    recent.note_urls("Started: " + task, "background_task", {"steps": [{"task": task}]})
    assert not recent.was_shown("https://example.com/news/item-8")


@pytest.mark.parametrize("action", ["new_tab", "go"])
def test_the_browser_tool_checks_too(web, monkeypatch, action):
    from mint.tools import browser_choice, harness

    def chosen(*a):
        raise AssertionError("went on to open it")
    monkeypatch.setattr(browser_choice, "choose", chosen)
    web["code"] = 404
    assert harness.browser({"action": action, "target": "example.com/news/model-9"}) == page_check.GONE


@pytest.mark.parametrize("code", [401, 403, 429, 500, TimeoutError("slow"), OSError("offline")])
def test_a_site_that_gives_no_clear_answer_opens(web, code):
    web["code"] = code
    assert page_check.doubt("https://example.com/news/model-9") == ""


def test_open_url_asks_first(web, monkeypatch):
    opened = []
    monkeypatch.setattr(registry.macos, "open_url", lambda url, browser="": opened.append(url) or "Opened")
    web["code"] = 404
    assert registry._SYNC["open_url"]({"url": "https://example.com/news/model-9"}).startswith("FAILED") and not opened
    web["code"] = 200
    assert registry._SYNC["open_url"]({"url": "https://example.com/news/model-10"}) == "Opened" and len(opened) == 1


# --- no question about a note that isn't there -------------------------------------------------------

@pytest.mark.parametrize("sync", [True, False])
def test_no_question_about_a_note_that_does_not_exist(monkeypatch, sync):
    asked = []
    monkeypatch.setattr(guard, "wanted", lambda danger: danger is not None)
    monkeypatch.setattr(guard, "_ask_showing", lambda *a: asked.append(a) or True)
    monkeypatch.setattr(apple_apps, "_find_note", lambda note, folder="", change=False: (
        ({"id": "1", "name": note}, "") if note == "Groceries" else (None, f"No note called '{note}'.")))

    def check(note):
        args = {"action": "delete", "note": note}
        return guard.check_sync("notes", args, "Mint") if sync else asyncio.run(guard.check("notes", args))
    assert check("Grocery repot") == "No note called 'Grocery repot'." and not asked
    assert check("Groceries") == "" and len(asked) == 1


# --- the second try really opens ---------------------------------------------------------------------

def test_the_same_address_asked_again_at_once_is_tried_again(monkeypatch):
    import types as pytypes

    from google.genai import types

    from mint.app import session as app_session
    from mint.knowledge import conversation
    monkeypatch.setattr(app_session, "_trace", lambda *a: None)
    monkeypatch.setattr(conversation.memory, "add", lambda *a, **k: None)
    answers = {"open_url": ["FAILED: nothing was opened.", "Opened it."], "open_app": ["Opened it.", "again"]}
    sent = []

    class Session:
        async def send_tool_response(self, function_responses):
            sent.extend(r.response["result"] for r in function_responses)

    class Fake:
        _IDEMPOTENT = app_session.Mint._IDEMPOTENT
        _send_results = app_session.Mint._send_results
        _suppress_turn = _hush = False
        session = Session()
        _print = staticmethod(lambda *a: None)
        _verdict_pending = staticmethod(lambda: False)
        _duplicate_call = staticmethod(lambda name, args: "")

        def __init__(self):
            self._recent_calls = {}

        async def _run_detachable(self, name, args):
            return answers[name].pop(0), None
    fake = Fake()
    for name in ("open_url", "open_url", "open_app", "open_app"):
        call = types.FunctionCall(id="c", name=name, args={"url": "https://example.com/a/b", "name": "Notes"})
        asyncio.run(app_session.Mint._run_batch(fake, pytypes.SimpleNamespace(function_calls=[call])))
    assert sent[0].startswith("FAILED") and sent[1].startswith("Opened it.")
    assert sent[3].startswith("ALREADY DONE")                       # a call that worked is still not repeated
