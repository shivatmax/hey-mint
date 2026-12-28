# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint without Gemini in the rest of the app: which connection, plain requests, the web answer, Settings and the
welcome window."""
import asyncio
from types import SimpleNamespace

import pytest

from mint.app import local_live, session
from mint.core import config, llm, local_brain, prefs
from mint.tools import web_answer


def _mint(**more):
    mint = session.Mint.__new__(session.Mint)
    mint.session, mint._resume_handle, mint.told = None, "old", []
    mint._print = mint.told.append
    mint._state = lambda kind, words="": mint.told.append((kind, words))
    mint.__dict__.update(more)
    return mint


def test_the_connection_is_this_mac_when_chosen(monkeypatch):
    monkeypatch.setattr(local_live, "chosen", lambda: True)
    monkeypatch.setattr(session, "_client", lambda: pytest.fail("Gemini was asked"))
    mint = _mint()
    connection, answers = mint._connection()
    assert isinstance(connection, local_live.LocalLive) and answers == "the models on this Mac" and mint._resume_handle is None


def test_watches_made_for_gemini_stay_off(monkeypatch):
    mint = _mint(session=local_live.LocalLive())
    assert mint._on_this_mac() and not mint._foreign("こんにちは")
    mint.loop = SimpleNamespace(create_task=lambda _w: pytest.fail("a watch was started"))
    mint._watch_stall(1.0)
    mint._watch_answer(1.0)
    mint.session = object()
    assert not mint._on_this_mac() and mint._foreign("こんにちは")


def test_it_waits_for_a_key_or_a_model_and_says_which(monkeypatch):
    state = {"chosen": False, "ready": False}
    monkeypatch.setattr(local_live, "chosen", lambda: state["chosen"])
    monkeypatch.setattr(local_live, "ready", lambda: state["ready"])
    monkeypatch.setattr(local_live, "setup", lambda: {"state": "downloading" if len(naps) > 2 else ""})
    monkeypatch.delenv(config.API_KEY_ENV, raising=False)
    mint, naps = _mint(), []

    async def nap(_s):
        naps.append(1)
        state["chosen"], state["ready"] = len(naps) > 1, len(naps) > 3
    monkeypatch.setattr(session.asyncio, "sleep", nap)
    asyncio.run(mint._until_it_can_think())
    assert [t for t in mint.told if isinstance(t, tuple)] == [("offline", "Add a Gemini key"),
        ("offline", "Download the models for this Mac"), ("offline", "Getting the models for this Mac")]
    assert len(naps) == 4


@pytest.mark.parametrize("wish, asked", [("mac", False), ("", True)])
def test_nothing_goes_to_google_when_mint_runs_here(monkeypatch, wish, asked):
    """With a key still set: memories, skills, dictation and the rest asked Gemini behind its back."""
    from mint.core import gemini_keys
    from mint.knowledge import memory
    from mint.screen import live_brain
    from mint.voice import dictation
    calls = []
    monkeypatch.setenv(config.API_KEY_ENV, "a-key-for-a-test-0000000")
    monkeypatch.setattr(local_brain, "supported", lambda: True)
    monkeypatch.setattr(prefs, "get", lambda key, _get=prefs.get: wish if key == "runs_on" else _get(key))

    def real(key, options):
        calls.append(key)
        raise RuntimeError("no network in tests")
    monkeypatch.setattr(gemini_keys, "_real", real)
    for work in (lambda: memory._embed(["the locker code"]), lambda: gemini_keys.client().aio, lambda: gemini_keys.live_key(),
                 lambda: gemini_keys.client().models.generate_content(model="x", contents="y")):
        with pytest.raises(RuntimeError):
            if work() and asked:
                raise RuntimeError("(a key came back)")
    assert bool(calls) is asked and bool(live_brain.candidates()) is asked
    if not asked:
        assert dictation.engine() == "local"
        assert "this Mac" in dictation.gemini_reason(gemini_keys.Off("x"))


@pytest.mark.parametrize("wish, here", [("mac", True), ("", False)])
def test_nor_do_words_to_typesafe_or_a_call_to_google(monkeypatch, wish, here):
    from mint.core import jev
    from mint.tools import copilot, meetings
    from mint.voice import local_speech
    monkeypatch.setenv(config.API_KEY_ENV, "a-key-for-a-test-0000000")
    monkeypatch.setattr(jev, "_key", "a-typesafe-key-for-a-test")
    monkeypatch.setattr(local_brain, "supported", lambda: True)
    monkeypatch.setattr(local_speech, "ready", lambda *a: False)
    monkeypatch.setattr(prefs, "get", lambda key, _get=prefs.get: wish if key == "runs_on" else _get(key))
    assert jev.available() is not here and meetings.local_transcriber() is here
    assert meetings._local_only() is here and copilot._local_only() is here


def test_a_long_dictation_has_room_for_all_of_it(monkeypatch):
    room = []
    monkeypatch.setattr(local_brain, "may_think", lambda: True)
    monkeypatch.setattr(local_brain, "ask", lambda system, said, **k: room.append(k["most"]) or "fine")
    for length in (100, 4500, 8900):
        llm.here(["x" * length])
    assert room == [900, 1500, 1800]


def test_a_slow_answer_on_this_mac_is_not_asked_for_again():
    mint = _mint(session=local_live.LocalLive(), _stop_epoch=1, _tools_unspoken=1)
    mint._retry_fresh = lambda _r: pytest.fail("asked again")
    asyncio.run(mint._silence_watch(1, 0.0, 0.0))


def test_plain_requests_go_to_this_mac(monkeypatch):
    asked = []
    monkeypatch.setattr(llm, "runs_here", lambda: True)
    monkeypatch.setattr(local_brain, "may_think", lambda: True)
    monkeypatch.setattr(local_brain, "ask", lambda system, said, **k: asked.append((said, k)) or "fine")
    monkeypatch.setattr(llm, "client", lambda *a, **k: pytest.fail("Gemini was asked"))
    assert llm.gemini("hello") == ("fine", "on this Mac")
    picture = SimpleNamespace(inline_data=SimpleNamespace(data=b"\xff\xd8", mime_type="image/jpeg"), text=None)
    llm.gemini(["what is this", picture])
    assert asked[1][1]["picture"] == b"\xff\xd8"
    sound = SimpleNamespace(inline_data=SimpleNamespace(data=b"RIFF", mime_type="audio/wav"), text=None)
    for too_much in ([sound], ["x" * 20000]):
        with pytest.raises(RuntimeError):
            llm.gemini(too_much)
    monkeypatch.setattr(local_brain, "may_think", lambda: False)
    with pytest.raises(RuntimeError, match="kept for your apps"):
        llm.gemini("a summary nobody waits for")


def test_a_web_answer_needs_no_google_key(monkeypatch):
    monkeypatch.setattr(llm, "runs_here", lambda: True)
    monkeypatch.setattr(web_answer, "_ask", lambda *a: pytest.fail("grounding was asked"))
    monkeypatch.setattr(web_answer, "_search_and_read", lambda q, left: f"about {q} in {left:.0f}")
    assert web_answer.web_answer("the tallest tower").startswith("about the tallest tower in 14")


def test_a_start_without_a_key_is_fine_when_it_runs_here(monkeypatch):
    monkeypatch.delenv(config.API_KEY_ENV, raising=False)
    monkeypatch.setattr(local_live, "chosen", lambda: True)
    assert not any(config.API_KEY_ENV in p for p in config.preflight())
    monkeypatch.setattr(local_live, "chosen", lambda: False)
    assert any(config.API_KEY_ENV in p for p in config.preflight())


# --- Settings and the welcome window ------------------------------------------------------------------------------

def _facts(**more):
    brains = [dict(m, size=local_brain.size(m), installed=False, selected=n == 0, suits=True, job={}) for n, m in enumerate(local_brain.CATALOG)]
    return {"supported": True, "here": True, "ready": True, "memory": 8, "voice": "mac", "brains": brains,
            "setup": {"missing": [], "state": "", "done": 0, "total": 0, "error": ""},
            "natural": {"ready": False, "size": 4e8, "job": {}}, **more}


class _Win:
    def __init__(self):
        self.rows = []

    def _anchor(self, *_a):
        pass

    def _row_popup(self, _page, key, label, options, hint="", w=0):
        self.rows.append((label, hint, [o[0] for o in options]))

    def _row_buttons(self, _page, label, buttons, hint=""):
        self.rows.append((label, hint, [b[0] for b in buttons]))

    def _row_badge(self, _page, label, words, _kind):
        self.rows.append((label, words, []))


def _section(facts, build="rows"):
    """The rows under the This Mac card - or, with "models", those of the sheet that lists every model."""
    from mint.ui import settings_local
    win, page = _Win(), SimpleNamespace(section=lambda *a, **k: None, end=lambda *a: None, text=lambda *a, **k: win.rows.append((a[0], "", [])))
    if build == "rows":
        settings_local.rows(win, page, facts)
    else:
        for row in facts["brains"]:
            settings_local._brain_row(win, page, row, facts)
        settings_local._voice_rows(win, page, facts)
    return {label: (hint, buttons) for label, hint, buttons in win.rows}


def test_settings_says_what_is_missing_and_how_far_it_is():
    missing = _section(_facts(here=False, setup={"missing": ["The brain"], "state": "", "done": 0, "total": 2e9, "error": ""}))
    assert missing == {"One download first": ("The brain, 2.0 GB, once. Mint moves to this Mac when it is done.", ["Download"])}
    going = _section(_facts(setup={"missing": ["The brain"], "state": "downloading", "done": 5e8, "total": 2e9, "error": ""}))
    assert going == {"Getting what it needs": ("25% of 2.0 GB.", ["Cancel"])}
    failed = _section(_facts(setup={"missing": ["The brain"], "state": "", "done": 0, "total": 2e9, "error": "no room"}))
    assert failed["One download first"][0].startswith("The download stopped: no room.")


@pytest.mark.parametrize("memory, title, gets", [(8, "Short jobs on websites", ["molmoweb2-2b"]),
                                                 (24, "Jobs in your apps and on websites", ["qwen3.5-4b", "molmoweb2-4b"])])
def test_one_button_gets_the_models_for_jobs_that_suit_this_mac(monkeypatch, memory, title, gets):
    from mint.ui import settings_local
    facts = _facts(memory=memory)
    for brain in facts["brains"]:
        brain["suits"] = memory >= brain["mac"]
    assert [b["id"] for b in settings_local._hands(facts)] == gets
    hint, buttons = _section(facts)[title]
    assert buttons == ["Add"] and settings_local.gb(sum(b["size"] for b in facts["brains"] if b["id"] in gets)) in hint
    for brain in facts["brains"]:
        brain["job"] = {"state": "downloading", "done": 1, "total": 4} if brain["id"] in gets else {}
    assert _section(facts)[title][1] == ["Cancel"] and "25%" in _section(facts)[title][0]
    for brain in facts["brains"]:
        brain.update(job={}, installed=brain["id"] in gets or brain["selected"])
    rows = _section(dict(facts, web=gets[-1]))
    assert title not in rows                                    # all here: nothing left to ask
    assert "Qwen 3.5 (2B) thinks" in rows["Models"][0] and "works on websites" in rows["Models"][0]


def test_settings_offers_several_brains_and_voices():
    facts = _facts()
    facts["brains"][0]["installed"] = facts["brains"][1]["installed"] = True
    facts["brains"][1]["suits"] = False
    facts["natural"]["ready"] = True
    rows = _section(facts, "models")
    assert "Qwen 3.5 (2B)  ✓ in use" in rows and rows["Qwen 3.5 (4B)  ✓ for work in apps"][1] == ["Talk with it", "Remove"]
    assert "Made for Macs with 16 GB or more; this one has 8." in rows["Qwen 3.5 (4B)  ✓ for work in apps"][0]
    assert ".." not in "".join(hint for hint, _ in rows.values())
    assert rows["Voice"][1][:2] == ["", "mac"] and len(rows["Voice"][1]) == 12


def test_settings_offers_website_models_that_are_not_for_talking():
    facts = _facts(web="molmoweb2-2b")
    next(b for b in facts["brains"] if b["id"] == "molmoweb2-2b")["installed"] = True
    rows = _section(facts, "models")
    assert rows["MolmoWeb 2 (2B)  ✓ in use"][1] == ["Remove"]
    assert rows["MolmoWeb 2 (4B)"][1] == ["Download"]


WIN = SimpleNamespace(window=None, page_key="models", refresh=lambda **_k: None)


@pytest.fixture
def moving(monkeypatch, kept):
    """A download for this Mac: `state` is what local_live says of it. moving["watch"]() is the look-out that waits for its
    end, with `state["then"]`, a list of what happens in each second."""
    from mint.ui import settings_local
    state = {"ready": False, "state": "downloading", "error": "", "then": []}
    monkeypatch.setattr(local_live, "ready", lambda: state["ready"])
    monkeypatch.setattr(local_live, "setup", lambda: {"missing": [], "done": 0, "total": 1, **state})
    monkeypatch.setattr(local_live, "get", lambda told: None)
    monkeypatch.setattr(local_live, "cancel", lambda: state.update(state=""))
    monkeypatch.setattr(settings_local.AppHelper, "callAfter", lambda *_a: None)
    monkeypatch.setattr(settings_local, "_move_here", [None])
    monkeypatch.setattr(settings_local, "time", SimpleNamespace(sleep=lambda _s: state["then"].pop(0)(), monotonic=lambda: 0.0))
    monkeypatch.setattr(settings_local.threading, "Thread", lambda target, args=(), **_k: SimpleNamespace(
        start=lambda: state.update(watch=lambda: target(*args))))
    settings_local._get(WIN)()
    return state


def test_mint_moves_here_when_the_download_is_done_and_not_before(moving, kept):
    moving["then"] = [lambda: kept.update(early="runs_on" in kept), lambda: moving.update(state=""),      # (between two parts)
                      lambda: moving.update(state="downloading"), lambda: moving.update(ready=True, state="")]
    moving["watch"]()
    assert kept["early"] is False and kept["runs_on"] == "mac" and not moving["then"]


def test_picking_this_mac_again_while_it_downloads_counts(moving, kept):
    """Whoever started the download: this page, its sheet, the welcome window, Dictation."""
    from mint.ui import settings_local, settings_models
    facts = {"local": {"ready": False, "here": False, "setup": {"state": "downloading"}}}
    first = moving["watch"]
    settings_models._pick(WIN, facts, "gemini")
    assert settings_local._move_here == [None]
    settings_models._pick(WIN, facts, "mac")
    moving.update(ready=True, state="")
    first()
    assert "runs_on" not in kept                                 # that one no longer counts
    moving["watch"]()
    assert kept["runs_on"] == "mac" and settings_local._move_here == [None]


@pytest.mark.parametrize("what", ["cancelled", "cancelled in the sheet", "picked Gemini", "failed"])
def test_a_download_that_no_longer_counts_does_not_move_mint(moving, kept, what):
    from mint.ui import settings_local
    if what == "failed":
        moving.update(state="", error="no room")
    elif what == "cancelled in the sheet":
        moving.update(state="")
    else:
        settings_local._cancel() if what == "cancelled" else settings_local.stay()
    moving["then"] = [lambda: None] * 3
    moving["watch"]()
    moving.update(ready=True, state="", error="")                # the models come later, another way
    moving["watch"]()
    assert "runs_on" not in kept and settings_local._move_here == [None]


@pytest.mark.parametrize("setup,chosen,words,button", [
    ({"missing": ["The brain"], "total": 2e9}, "", "One download, 2.0 GB.", "Run on this Mac"),
    ({"missing": ["The brain"], "total": 2e9, "state": "downloading", "done": 1e9}, "mac", "Downloading… 50%", "Cancel"),
    ({"missing": ["The brain"], "total": 2e9, "error": "no room"}, "mac", "The download stopped: no room", "Try again"),
    ({}, "mac", "✓  Ready. No key needed.", "Using this Mac"), ({}, "", "Everything it needs is here.", "Run on this Mac")])
def test_the_welcome_card(monkeypatch, setup, chosen, words, button):
    from mint.ui import onboarding
    monkeypatch.setattr(local_live, "setup", lambda: {"missing": [], "state": "", "done": 0, "total": 0, "error": "", **setup})
    monkeypatch.setattr(prefs, "get", lambda k, *a: chosen if k == "runs_on" else "")
    window = onboarding.Onboarding()
    label = lambda: SimpleNamespace(text="", setStringValue_=lambda t, s=None: got.append(t), setTextColor_=lambda _c: None)
    got: list[str] = []
    window.local_words, window.local_button = label(), SimpleNamespace(label=label())
    window._center = lambda _b: None
    window._local_paint()
    assert got[0].startswith(words) and got[1] == button


def test_the_welcome_button_chooses_this_mac_and_cancel_takes_it_back(monkeypatch):
    from mint.ui import onboarding
    chosen, did = [], []
    monkeypatch.setattr(prefs, "set", lambda k, v: chosen.append((k, v)))
    monkeypatch.setattr(local_live, "get", lambda cb: did.append("get"))
    monkeypatch.setattr(local_live, "cancel", lambda: did.append("cancel"))
    monkeypatch.setattr(onboarding.AppHelper, "callAfter", lambda *_a: None)
    monkeypatch.setattr(onboarding.threading, "Thread", lambda target, args=(), **_k: SimpleNamespace(start=lambda: target(*args)))
    window, state = onboarding.Onboarding(), {"state": ""}
    monkeypatch.setattr(local_live, "setup", lambda: state)
    monkeypatch.setattr(local_live, "ready", lambda: False)
    window._run_here()
    state["state"] = "downloading"
    window._run_here()
    assert did == ["get", "cancel"] and chosen == [("runs_on", "mac"), ("runs_on", "")]


def test_the_speaking_page_offers_the_voices_that_are_used():
    from mint.ui.settings import SettingsWindow

    class Win(_Win):
        def __getattr__(self, name):                         # (the other rows of the page)
            return lambda *a, **k: self.rows.append((name, "", []))
    page = SimpleNamespace(section=lambda *a, **k: None, end=lambda *a: None)
    here, gemini = Win(), Win()
    SettingsWindow._page_speaking(here, page, {"local": _facts()})
    assert "Natural voices" in [r[0] for r in here.rows] and "_gemini_voice" not in [r[0] for r in here.rows]
    SettingsWindow._page_speaking(gemini, page, {"local": None})
    assert "_gemini_voice" in [r[0] for r in gemini.rows] and "Natural voices" not in [r[0] for r in gemini.rows]


@pytest.fixture
def kept(monkeypatch):
    """The settings, in a dict of their own."""
    stored = {}
    monkeypatch.setattr(prefs, "get", lambda key, _get=prefs.get: stored.get(key, _get(key)))
    monkeypatch.setattr(prefs, "set", stored.__setitem__)
    return stored


def test_a_key_connected_later_is_used(monkeypatch, kept):
    from mint.agents import catalog
    from mint.ui import onboarding
    kept["runs_on"] = "mac"
    monkeypatch.setattr(catalog, "write_key", lambda *_a: None)
    monkeypatch.setattr(onboarding, "_verify_key", lambda _k: ("ok", ""))
    monkeypatch.setattr(onboarding.threading, "Thread", lambda target, **_k: SimpleNamespace(start=target))
    monkeypatch.setattr(onboarding.AppHelper, "callAfter", lambda *_a: None)
    welcome = onboarding.Onboarding()
    welcome._check_key("a-key-for-a-test-0000000")
    assert kept["runs_on"] == ""


@pytest.mark.parametrize("ready, state, expected", [(False, "", False), (False, "downloading", True), (True, "", True)])
def test_a_download_that_failed_is_no_brain(monkeypatch, kept, ready, state, expected):
    from mint.ui import onboarding
    kept["runs_on"] = "mac"
    monkeypatch.delenv(config.API_KEY_ENV, raising=False)
    monkeypatch.setattr(local_brain, "supported", lambda: True)
    monkeypatch.setattr(local_live, "ready", lambda: ready)
    monkeypatch.setattr(local_live, "setup", lambda: {"state": state})
    assert onboarding.Onboarding()._has_brain() is expected


@pytest.mark.parametrize("ready, thinks_with", [(False, "qwen3.5-4b"), (True, None)])
def test_the_first_brain_that_is_fetched_is_the_one_used(monkeypatch, kept, ready, thinks_with):
    from mint.ui import settings_local
    got = []
    monkeypatch.setattr(local_brain, "ready", lambda *_a, **_k: ready)
    monkeypatch.setattr(local_brain, "download", lambda ident, _told: got.append(ident))
    settings_local._fetch(None, "qwen3.5-4b")
    assert got == ["qwen3.5-4b"] and kept.get("local_brain") == thinks_with


def test_a_website_model_fetched_first_is_not_the_one_it_thinks_with(monkeypatch, kept):
    from mint.ui import settings_local
    monkeypatch.setattr(local_brain, "ready", lambda *_a, **_k: False)
    monkeypatch.setattr(local_brain, "download", lambda *_a: None)
    settings_local._fetch(None, "molmoweb2-2b")
    assert "local_brain" not in kept


@pytest.mark.parametrize("page, drawn", [("models", 1), ("speaking", 1), ("general", 0)])
def test_a_download_shows_on_both_pages(page, drawn):
    from mint.ui import settings_local
    times = []
    settings_local._redraw(SimpleNamespace(window=object(), page_key=page, refresh=lambda **_k: times.append(1)))
    assert len(times) == drawn


def test_a_key_added_while_it_runs_here_moves_it_to_gemini(monkeypatch):
    """The welcome window said "Connected", and the models on this Mac went on answering until a restart."""
    here, naps, moved = [True, True, False], [], []
    monkeypatch.setattr(local_live, "chosen", lambda: here.pop(0))
    mint = _mint(session=local_live.LocalLive())

    async def nap(seconds):
        naps.append(seconds)

    calm = [False, True]                          # (a call is going on: the first look finds no quiet moment)

    async def quiet(*_a):
        return calm.pop(0)

    async def fresh():
        moved.append(len(naps))
        raise asyncio.CancelledError
    here.append(False)
    monkeypatch.setattr(session.asyncio, "sleep", nap)
    mint._quiet_for, mint._reconnect_fresh = quiet, fresh
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(mint._prefer_watch())
    assert moved == [3] and not calm


def test_a_session_closed_while_a_message_is_handled_ends_with_an_error():
    """receive() just ended: _receive asked the closed session again at once, for ever, and the app stood still."""
    async def go():
        live = local_live.LocalLive()
        live._out.put_nowait("one")
        live._out.put_nowait("two")
        got = []
        with pytest.raises(ConnectionError):
            async for message in live.receive():
                got.append(message)
                await live.close()
        with pytest.raises(ConnectionError):
            async for message in live.receive():
                got.append(message)
        return got
    assert asyncio.run(go()) == ["one"]


def test_no_quiet_moment_while_this_mac_is_answering():
    from mint.app import compaction

    async def go():
        live = local_live.LocalLive()
        mint = _mint(session=live, _last_voice=0.0)
        before = compaction.busy_reason(mint)
        live._turn = asyncio.create_task(asyncio.sleep(30))
        during = compaction.busy_reason(mint)
        await live.close()
        await asyncio.sleep(0)
        return before, during, compaction.busy_reason(mint)
    before, during, after = asyncio.run(go())
    assert "this Mac" in during and "this Mac" not in before + after


def test_a_voice_note_is_heard_on_this_mac(monkeypatch):
    from mint.app import telegram
    from mint.voice import dictation, local_speech
    monkeypatch.setattr(telegram, "to_pcm", lambda audio, suffix: b"\0\1" * 100)
    monkeypatch.setattr(dictation, "_spoken", lambda pcm: True)
    monkeypatch.setattr(llm, "runs_here", lambda: True)
    monkeypatch.setattr(llm, "generate", lambda *a, **k: pytest.fail("Gemini was asked"))
    monkeypatch.setattr(local_speech, "transcribe", lambda pcm, **k: {"text": " call Alex "})
    monkeypatch.setattr(local_speech, "ready", lambda *a: True)
    assert telegram.transcribe(b"x") == "call Alex"
    monkeypatch.setattr(local_speech, "ready", lambda *a: False)
    with pytest.raises(RuntimeError, match="isn't downloaded"):
        telegram.transcribe(b"x")


@pytest.mark.parametrize("kind, answered", [("meeting_ask", True), ("rewrite", True), ("briefing", False), ("", False)])
def test_what_they_wait_for_loads_the_model_on_a_small_mac(monkeypatch, kind, answered):
    monkeypatch.setattr(llm, "runs_here", lambda: True)
    monkeypatch.setattr(llm, "has_plan", lambda *_a: False)
    for thinks in ("claude_thinks", "chatgpt_thinks", "google_thinks"):
        monkeypatch.setattr(llm, thinks, lambda *_a: False)
    monkeypatch.setattr(local_brain, "may_think", lambda: False)
    monkeypatch.setattr(local_brain, "ask", lambda system, said, **k: "fine")
    for ask in (lambda: llm.generate("hello", kind=kind)[0], lambda: llm.think("hello", kind=kind)):
        if answered:
            assert ask() == "fine"
        else:
            with pytest.raises(RuntimeError, match="kept for your apps"):
                ask()


def test_a_meeting_question_fits_the_model_on_this_mac(monkeypatch):
    from mint.tools import meeting_ask
    piece = dict(folder="f", title="Weekly", date="2026-12-01", kind="notes", line=1, start=0, speaker="", text="word " * 700)
    monkeypatch.setattr(meeting_ask, "retrieve", lambda *a, **k: [dict(piece) for _ in range(6)])
    monkeypatch.setattr(llm, "runs_here", lambda: True)
    for thinks in ("claude_thinks", "chatgpt_thinks", "google_thinks"):
        monkeypatch.setattr(llm, thinks, lambda *_a: False)
    sent = []
    monkeypatch.setattr(local_brain, "ask", lambda system, said, **k: sent.append(said) or "It moved [1].")
    assert meeting_ask.ask("what moved?")["ok"] and 3000 < len(sent[0]) <= llm.HERE_LONGEST


@pytest.mark.parametrize("works", [True, False])
def test_a_meeting_question_goes_to_the_plan_they_picked(monkeypatch, works):
    """With a ChatGPT plan nothing was cut, the plan was never asked, and the model on this Mac refused: too long."""
    from mint.agents import codex_plan
    from mint.tools import meeting_ask
    piece = dict(folder="f", title="Weekly", date="2026-12-01", kind="notes", line=1, start=0, speaker="", text="word " * 700)
    monkeypatch.setattr(meeting_ask, "retrieve", lambda *a, **k: [dict(piece) for _ in range(6)])
    monkeypatch.setattr(llm, "runs_here", lambda: True)
    monkeypatch.setattr(llm, "claude_thinks", lambda *_a: False)
    monkeypatch.setattr(llm, "google_thinks", lambda *_a: False)
    monkeypatch.setattr(llm, "chatgpt_thinks", lambda *_a: True)
    plan, here = [], []

    def think(prompt, *_a):
        plan.append(prompt)
        if not works:
            raise RuntimeError("plan limit")
        return "It moved [6]."
    monkeypatch.setattr(codex_plan, "think", think)
    monkeypatch.setattr(local_brain, "ask", lambda system, said, **k: here.append(said) or "It moved [1].")
    result = meeting_ask.ask("what moved?")
    assert result["ok"] and len(plan) == 1 and len(plan[0]) > llm.HERE_LONGEST
    assert len(here) == (0 if works else 1) and all(len(p) <= llm.HERE_LONGEST for p in here)


def test_a_short_meeting_question_is_not_asked_twice_here(monkeypatch):
    from mint.agents import codex_plan
    from mint.tools import meeting_ask
    piece = dict(folder="f", title="Weekly", date="2026-12-01", kind="notes", line=1, start=0, speaker="", text="It moved to May.")
    monkeypatch.setattr(meeting_ask, "retrieve", lambda *a, **k: [piece])
    monkeypatch.setattr(llm, "runs_here", lambda: True)
    monkeypatch.setattr(llm, "claude_thinks", lambda *_a: False)
    monkeypatch.setattr(llm, "google_thinks", lambda *_a: False)
    monkeypatch.setattr(llm, "chatgpt_thinks", lambda *_a: True)
    monkeypatch.setattr(codex_plan, "think", lambda *_a: "")
    asked = []

    def short_of_memory(system, said, **_k):
        asked.append(said)
        raise local_brain.BrainError("the Mac is short of memory")
    monkeypatch.setattr(local_brain, "ask", short_of_memory)
    with pytest.raises(RuntimeError, match="short of memory"):
        meeting_ask.ask("what moved?")
    assert len(asked) == 1


def test_a_stopped_download_can_be_deleted(monkeypatch, tmp_path):
    monkeypatch.setattr(local_brain, "FOLDER", tmp_path)
    model = local_brain.entry("qwen3.5-2b")
    home = local_brain._home(model)
    home.mkdir(parents=True)
    (home / "model.gguf.part").write_bytes(b"x" * 1000)
    assert {row["id"]: row["partial"] for row in local_brain.status()} == {m["id"]: 1000 if m is model else 0 for m in local_brain.CATALOG}
    facts = _facts()
    facts["brains"][0].update(installed=False, partial=1.2e9)
    facts["natural"].update(ready=False, partial=1000)
    rows = _section(facts, "models")
    label = next(name for name in rows if name.startswith("Qwen 3.5 (2B)"))
    assert rows[label][1] == ["Resume", "Delete"] and "1.2 GB of it is here" in rows[label][0]
    assert rows["Natural voices"][1] == ["Resume", "Delete"]
    local_brain._archive().write_bytes(b"engine")        # (stopped after the engine had come, before it was unpacked)
    local_brain.remove("qwen3.5-2b")
    assert not home.exists() and not local_brain._archive().exists()
    home.mkdir(parents=True)                               # ... but not while another brain is fetching the engine
    part = local_brain._archive().with_name(local_brain._archive().name + ".part")
    part.write_bytes(b"eng")
    monkeypatch.setattr(local_brain._jobs, "busy", lambda name: name == "qwen3.5-4b")
    local_brain.remove("qwen3.5-2b")
    assert not home.exists() and part.exists()


def test_the_page_says_what_else_goes_out(monkeypatch):
    from mint.ui import settings_models
    from mint.agents import agy_plan, claude_plan, codex_plan
    for plan in (agy_plan, claude_plan, codex_plan):
        monkeypatch.setattr(plan, "enabled", lambda: False)
    monkeypatch.setattr(settings_models.screen_model, "chosen", lambda: "")
    assert settings_models._besides() == "."
    monkeypatch.setattr(claude_plan, "enabled", lambda: True)      # (picked; whether it rests at its limit doesn't matter)
    monkeypatch.setattr(llm, "has_plan", lambda *_a: False)
    assert "your plan" in settings_models._besides()
    monkeypatch.setattr(settings_models.screen_model, "chosen", lambda: "acme/eyes")
    monkeypatch.setattr(settings_models.screen_model, "is_local", lambda ref: False)
    assert "your own screen model" in settings_models._besides()
