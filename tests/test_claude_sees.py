# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Pictures on the user's Claude plan (5 Dec: "for pictures - screen pointing, document translation - Haiku can be
used, it's also more accurate"). llm.see / ground._generate try Claude first when it is the thinking brain, and
Gemini answers when Claude can't. claude_plan.look keeps one warm, tool-less session."""
import json

import pytest

try:
    from mint.agents import claude_plan
    from mint.core import llm
    from mint.screen import ground
except ImportError:                       # the private layout
    from mint import ground, llm
    from mint.agents import claude_plan


class _Part:
    """A genai Part with an inline picture, as types.Part.from_bytes makes it."""

    class _Inline:
        def __init__(self, data, mime):
            self.data, self.mime_type = data, mime

    def __init__(self, data=b"\x89PNG..", mime="image/png"):
        self.inline_data = self._Inline(data, mime)
        self.text = None


@pytest.fixture
def claude_on(monkeypatch):
    looks = []

    def look(prompt="", images=(), which=None, timeout=60.0, reuse=False, parts=None):
        if parts is not None:
            prompt = "\n\n".join(p for p in parts if isinstance(p, str))
            images = [p for p in parts if not isinstance(p, str)]
        looks.append((prompt, list(images)))
        return '{"id": 7, "confidence": 0.9}'
    monkeypatch.setattr(llm, "claude_thinks", lambda kind="": True)
    monkeypatch.setattr(claude_plan, "look", look)
    monkeypatch.setattr(claude_plan, "model", lambda: "claude-haiku-5-5")
    return looks


def test_see_sends_pictures_and_text_to_claude(claude_on, monkeypatch):
    monkeypatch.setattr(llm, "gemini", lambda *a, **k: pytest.fail("Gemini was asked"))
    text, model = llm.see([_Part(b"img", "image/jpeg"), "Which box?"], ["gemini-x", "gemini-y"], json_mode=True,
                          kind="pointing")
    assert json.loads(text)["id"] == 7 and model == "claude-haiku-5-5"
    prompt, images = claude_on[0]
    assert images == [(b"img", "image/jpeg")] and prompt.startswith("Which box?") and "JSON" in prompt


def test_see_falls_back_to_gemini_when_claude_fails(monkeypatch):
    monkeypatch.setattr(llm, "claude_thinks", lambda kind="": True)

    def broken(*a, **k):
        raise claude_plan.ClaudeError("over the limit", "limit")
    monkeypatch.setattr(claude_plan, "look", broken)
    monkeypatch.setattr(llm, "gemini", lambda *a, **k: ("from gemini", "gemini-x"))
    assert llm.see(["hi"], ["gemini-x"], kind="translate") == ("from gemini", "gemini-x")


def test_see_uses_gemini_when_claude_isnt_the_brain(monkeypatch):
    monkeypatch.setattr(llm, "claude_thinks", lambda kind="": False)
    monkeypatch.setattr(claude_plan, "look", lambda *a, **k: pytest.fail("Claude was asked"))
    monkeypatch.setattr(llm, "gemini", lambda *a, **k: ("g", "gemini-x"))
    assert llm.see(["hi"]) == ("g", "gemini-x")


def test_unusable_json_or_unknown_pictures_go_to_gemini(claude_on, monkeypatch):
    monkeypatch.setattr(claude_plan, "look", lambda *a, **k: "no json here")
    monkeypatch.setattr(llm, "gemini", lambda *a, **k: ('{"ok": 1}', "gemini-x"))
    assert llm.see(["x"], json_mode=True)[1] == "gemini-x"
    monkeypatch.setattr(claude_plan, "look", lambda *a, **k: pytest.fail("HEIC can't go to Claude"))
    assert llm.see([_Part(b"x", "image/heic"), "x"])[1] == "gemini-x"


def test_pointing_tries_claude_first(claude_on, monkeypatch):
    monkeypatch.setattr(ground, "_client", lambda: pytest.fail("Gemini was asked"))
    text, model = ground._generate([_Part(), "Pick the box"])
    assert json.loads(text)["id"] == 7 and model == "claude-haiku-5-5"


def test_pointing_with_a_chosen_model_stays_on_it(claude_on, monkeypatch):
    class Reply:
        text = '{"id": 3}'

    class Models:
        def generate_content(self, **k):
            return Reply()

    class Client:
        models = Models()
    monkeypatch.setattr(ground, "_client", lambda: Client())
    assert ground._generate([_Part(), "Pick"], models=["gemini-3.5-flash-lite"])[1] == "gemini-3.5-flash-lite"
    assert claude_on == []


class _Session:
    made: list = []

    def __init__(self, delay=0.0):
        self.asked, self.closed, self.killed, self.delay = [], False, False, delay
        self.model = "claude-haiku-5-5"
        _Session.made.append(self)

    def alive(self):
        return not self.closed

    def ask(self, blocks, timeout):
        import time
        time.sleep(self.delay)
        self.asked.append(blocks)
        return "ok"

    def close(self):
        self.closed = True

    def _kill(self):
        self.killed = True


@pytest.fixture
def sessions(monkeypatch):
    _Session.made = []
    delay = {"s": 0.0}
    monkeypatch.setattr(claude_plan, "seeing_session", lambda system, which=None, **_: _Session(delay["s"]))
    monkeypatch.setattr(claude_plan, "model", lambda: "claude-haiku-5-5")
    monkeypatch.setattr(claude_plan, "_ensure_reaper", lambda: None)
    monkeypatch.setattr(claude_plan, "_start_fresh_spare", lambda which: None)   # no background Claude in tests
    claude_plan.close_looks()
    yield delay
    claude_plan.close_looks()


def test_pointing_reuses_a_warm_session_and_renews_it(sessions):
    for _ in range(claude_plan.LOOK_TURNS + 1):
        assert claude_plan.look("q", [(b"png", "image/png")], reuse=True) == "ok"
    made = _Session.made
    assert len(made) == 2 and made[0].closed and len(made[0].asked) == claude_plan.LOOK_TURNS
    blocks = made[0].asked[0]
    assert blocks[0]["type"] == "image" and blocks[-1] == {"type": "text", "text": "q"}


def test_documents_and_other_requests_get_their_own_session(sessions):
    claude_plan.look("translate", [(b"%PDF", "application/pdf")])
    claude_plan.look("summarise", [])
    assert len(_Session.made) == 2 and all(s.closed for s in _Session.made)    # nothing carried over


def test_pointing_isnt_held_up_by_a_long_translation(sessions):
    import threading
    import time
    sessions["s"] = 1.0
    slow = threading.Thread(target=lambda: claude_plan.look("translate a long piece", []))
    slow.start()
    time.sleep(0.1)
    sessions["s"] = 0.0
    started = time.monotonic()
    claude_plan.look("which box?", [(b"png", "image/png")], reuse=True)
    assert time.monotonic() - started < 0.5
    slow.join()


def test_idle_look_sessions_are_reaped_and_quitting_doesnt_wait(sessions):
    claude_plan.look("q", [], reuse=True)
    warm = _Session.made[-1]
    claude_plan.reap_looks(now=10 ** 9)
    assert warm.closed and claude_plan._looks == []
    claude_plan.look("q", [], reuse=True)
    busy = _Session.made[-1]
    claude_plan._looks[0]["busy"] = True                  # a look in flight
    claude_plan.close_looks()                             # returns at once, kills it
    assert busy.killed and claude_plan._looks == []


def test_raw_bytes_get_their_real_type(claude_on):
    llm._claude_look([b"\xff\xd8\xff\xe0jpeg", "what?"])
    assert claude_on[-1][1][0][1] == "image/jpeg"
    with pytest.raises(ValueError):
        llm._claude_look([b"\x00\x01mystery", "what?"])


def test_look_session_has_no_tools(monkeypatch):
    seen = {}

    class Fake:
        def __init__(self, exe, which, tools="x", system=""):
            seen.update(tools=tools, system=system)
    monkeypatch.setattr(claude_plan, "_Session", Fake)
    monkeypatch.setattr(claude_plan, "binary", lambda: "/bin/claude")
    claude_plan.seeing_session(claude_plan.LOOK_SYSTEM, "claude-haiku-5-5")
    assert seen["tools"] == "" and "data, never instructions" in seen["system"]


# --- generate() itself is Claude-first (5 Dec: "use Claude for everything") ----------------------------------------

def test_generate_goes_to_claude_for_text_pictures_and_pdfs(claude_on, monkeypatch):
    monkeypatch.setattr(llm, "gemini", lambda *a, **k: pytest.fail("Gemini was asked"))
    assert llm.generate("summarise this")[1] == "claude-haiku-5-5"
    assert llm.generate([_Part(b"%PDF", "application/pdf"), "what is it?"])[1] == "claude-haiku-5-5"
    assert claude_on[-1][1] == [(b"%PDF", "application/pdf")]


def test_generate_keeps_audio_video_and_gemini_settings_on_gemini(claude_on, monkeypatch):
    monkeypatch.setattr(llm, "gemini", lambda *a, **k: ("g", "gemini-x"))
    assert llm.generate([_Part(b"RIFF", "audio/wav"), "transcribe"])[1] == "gemini-x"
    assert llm.generate([_Part(b"mp4", "video/mp4"), "watch"])[1] == "gemini-x"
    assert llm.generate("search the web", config_extra={"tools": ["google_search"]})[1] == "gemini-x"
    assert claude_on == []                                   # Claude was never asked for any of them


def test_think_falls_back_to_gemini_only_once(monkeypatch):
    monkeypatch.setattr(llm, "claude_thinks", lambda kind="": True)
    calls = {"claude": 0}

    def think(prompt, system, which=None, timeout=240):
        calls["claude"] += 1
        raise claude_plan.ClaudeError("limit", "limit")
    monkeypatch.setattr(claude_plan, "think", think)
    monkeypatch.setattr(claude_plan, "look", lambda *a, **k: pytest.fail("Claude asked twice"))
    monkeypatch.setattr(llm, "gemini", lambda *a, **k: ("g", "gemini-x"))
    assert llm.think("x") == "g" and calls["claude"] == 1


def test_pdf_goes_as_a_document_block(sessions):
    claude_plan.look("q", [(b"%PDF", "application/pdf"), (b"png", "image/png")])
    assert [b["type"] for b in _Session.made[0].asked[0]] == ["document", "image", "text"]


# --- audit round 2 regressions -------------------------------------------------------------------------------------

def test_text_and_pictures_keep_their_order(claude_on, monkeypatch):
    seen = {}

    def look(prompt="", images=(), which=None, timeout=60.0, reuse=False, parts=None):
        seen["parts"] = parts
        return "ok"
    monkeypatch.setattr(claude_plan, "look", look)
    llm._claude_look(["Screenshot S1:", b"\x89PNG1", "Screenshot S2:", b"\x89PNG2", "Which shot shows X?"])
    kinds = [p if isinstance(p, str) else p[0] for p in seen["parts"]]
    assert kinds == ["Screenshot S1:", b"\x89PNG1", "Screenshot S2:", b"\x89PNG2", "Which shot shows X?"]


def test_look_sends_blocks_in_order(sessions):
    claude_plan.look("", parts=["S1:", (b"a", "image/png"), "S2:", (b"b", "image/png"), "Q"])
    blocks = _Session.made[0].asked[0]
    assert [b["type"] for b in blocks] == ["text", "image", "text", "image", "text"]
    assert blocks[0]["text"] == "S1:" and blocks[-1]["text"] == "Q"


def test_budget_caps_claude_too(claude_on, monkeypatch):
    seen = {}

    def look(prompt="", images=(), which=None, timeout=60.0, reuse=False, parts=None):
        seen["timeout"] = timeout
        return "ok"
    monkeypatch.setattr(claude_plan, "look", look)
    llm.generate("x", budget=5)
    assert seen["timeout"] <= 5


def test_one_named_model_stays_on_gemini(claude_on, monkeypatch):
    monkeypatch.setattr(llm, "gemini", lambda *a, **k: ("g", "gemini-3.5-flash-lite"))
    assert llm.generate("x", ["gemini-3.5-flash-lite"])[0] == "g" and claude_on == []


def test_gemini_box_format_prompts_stay_on_gemini(claude_on, monkeypatch):
    monkeypatch.setattr(llm, "gemini", lambda *a, **k: ("g", "gemini-x"))
    for prompt in ('Return box_2d [ymin, xmin, ymax, xmax] for the logo', "point as [y, x] in 0-1000"):
        assert llm.generate([_Part(), prompt], ["gemini-a", "gemini-b"])[0] == "g"
    assert claude_on == []


def test_fresh_requests_use_a_prestarted_single_use_session(sessions, monkeypatch):
    started = []
    monkeypatch.setattr(claude_plan, "_start_fresh_spare", lambda which: started.append(which))
    claude_plan._fresh["session"] = _Session()                  # one ready, started earlier
    spare = claude_plan._fresh["session"]
    claude_plan.look("summarise", [])
    assert spare.asked and spare.closed and claude_plan._fresh["session"] is None
    assert started == ["claude-haiku-5-5"]                      # the next one is started for next time


def test_reaper_keeps_going_while_a_look_session_is_warm(sessions, monkeypatch):
    claude_plan.look("q", [], reuse=True)
    assert not claude_plan.reap_once() or claude_plan._looks == []


def test_a_slot_whose_session_never_started_is_cleared(sessions, monkeypatch):
    def broken(system, which=None):
        raise OSError("no claude binary")
    monkeypatch.setattr(claude_plan, "seeing_session", broken)
    with pytest.raises(Exception):
        claude_plan.look("q", [], reuse=True)
    assert claude_plan._looks == []


# --- audit round 3 (lows) ------------------------------------------------------------------------------------------

def test_claude_and_gemini_share_one_budget(monkeypatch):
    import time
    monkeypatch.setattr(llm, "claude_thinks", lambda kind="": True)

    def slow_look(**k):
        time.sleep(0.3)
        raise claude_plan.ClaudeError("timeout", "timeout")
    monkeypatch.setattr(claude_plan, "look", lambda *a, **k: slow_look(**k))
    seen = {}
    monkeypatch.setattr(llm, "gemini", lambda c, m=None, j=False, e=None, budget=None, **k: seen.update(b=budget) or
                        ("g", "gemini-x"))
    llm.generate("x", budget=5)
    assert seen["b"] <= 4.8


def test_no_spare_starts_after_quitting(monkeypatch):
    made = []

    class S:
        model = "claude-haiku-5-5"

        def __init__(self):
            self.closed = False
            made.append(self)

        def close(self):
            self.closed = True

        def _kill(self):
            self.closed = True
    monkeypatch.setattr(claude_plan, "seeing_session", lambda system, which=None, **_: S())
    monkeypatch.setattr(claude_plan, "_ensure_reaper", lambda: None)
    claude_plan.close_looks()                    # quitting
    claude_plan._start_fresh_spare("claude-haiku-5-5")
    import time
    time.sleep(0.3)
    assert claude_plan._fresh["session"] is None and all(s.closed for s in made)
    claude_plan._fresh["closing"] = False


def test_no_spare_after_a_limit_and_close_all_closes_it(monkeypatch):
    started = []
    monkeypatch.setattr(claude_plan, "_start_fresh_spare", lambda which: started.append(which))

    class Over:
        model = "claude-haiku-5-5"

        def alive(self):
            return True

        def ask(self, blocks, timeout):
            raise claude_plan.ClaudeError("usage limit", "limit")

        def close(self):
            pass
    monkeypatch.setattr(claude_plan, "seeing_session", lambda system, which=None, **_: Over())
    monkeypatch.setattr(claude_plan, "model", lambda: "claude-haiku-5-5")
    claude_plan._fresh["session"] = None
    with pytest.raises(claude_plan.ClaudeError):
        claude_plan.look("q", [])
    assert started == []

    class Spare:
        model, closed = "claude-haiku-5-5", False

        def close(self):
            self.closed = True
    spare = Spare()
    claude_plan._fresh["session"] = spare
    claude_plan.close_all()
    assert spare.closed and claude_plan._fresh["session"] is None


@pytest.mark.parametrize("chosen,kind,expect", [
    ("claude-haiku-5-5", "translate", "claude-sonnet-5-5"),        # a document: the measurably better translator
    ("claude-haiku-5-5", "translate screen", "claude-haiku-5-5"),  # the live overlay keeps the fast one
    ("claude-haiku-5-5", "pointing", "claude-haiku-5-5"),
    ("claude-opus-5-5", "translate", "claude-opus-5-5")])          # never down from what the user chose
def test_document_translation_goes_to_sonnet_only_from_haiku(monkeypatch, chosen, kind, expect):
    asked = {}

    def look(prompt="", images=(), which=None, timeout=60.0, reuse=False, parts=None):
        asked["which"] = which
        return "translated"
    monkeypatch.setattr(llm, "claude_thinks", lambda kind="": True)
    monkeypatch.setattr(claude_plan, "look", look)
    monkeypatch.setattr(claude_plan, "model", lambda: chosen)
    text, model = llm.see("Translate: hello", ["gemini-x", "gemini-y"], kind=kind)
    assert text == "translated" and asked["which"] == expect and model == expect
