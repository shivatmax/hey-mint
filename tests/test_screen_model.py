# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Screen work by a model of the user's own (Settings ▸ AI models & agents ▸ Who looks at your screen): any provider that can see,
through providers.py. The network is faked at providers' one HTTP client, so the real request code runs and every
address a picture goes to is recorded. The privacy promise: a model on this Mac that fails never hands the screen to
an online service unless the user allowed it."""
import json

import pytest

from mint.agents import catalog, providers, screen_model
from mint.core import prefs
from mint.screen import operator as op
from test_screen_operator import _shot, rig  # noqa: F401 - the loop with faked eyes and hands

LOCAL = "ollama/qwen2.5vl:7b"
DONE = '{"thought": "there", "action": "done", "answer": "All done."}'


class Reply:
    def __init__(self, data, status=200):
        self.data, self.status_code, self.text = data, status, json.dumps(data)
        self.headers = {"content-type": "application/json"}

    def json(self):
        return self.data

    def raise_for_status(self):
        pass


class Net:
    """providers._client(): answers chat calls from `replies` (a str, a Reply or an exception), Ollama's /api/show
    from `capabilities`."""

    def __init__(self):
        self.replies, self.sent, self.capabilities, self.show = [], [], {}, {}

    def post(self, url, json=None, **kw):
        if url.endswith("/api/show"):
            caps = self.capabilities.get(json["model"], ["completion", "vision"])
            return Reply({**({"capabilities": caps} if caps is not None else {}), **self.show})
        self.sent.append((url, json, kw))
        reply = self.replies.pop(0) if self.replies else DONE
        if isinstance(reply, BaseException):
            raise reply
        if isinstance(reply, Reply):
            return reply
        if url.endswith("/responses"):
            return Reply({"output": [{"type": "message", "content": [{"type": "output_text", "text": reply}]}]})
        return Reply({"choices": [{"message": {"content": reply}}]})


class ConnectError(Exception):
    pass


class ReadTimeout(Exception):
    pass


@pytest.fixture
def net(monkeypatch, tmp_path):
    fake = Net()
    monkeypatch.setattr(providers, "_client", lambda: fake)
    monkeypatch.setattr(catalog, "PATH", tmp_path / "providers.json")
    monkeypatch.setattr(catalog, "ENV_FILE", tmp_path / ".env")
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai")
    for store in (providers.BAD_KEYS, providers.NO_CREDIT, providers._dead, catalog._models_cache, screen_model._seen):
        store.clear()
    yield fake
    for store in (providers.BAD_KEYS, providers.NO_CREDIT, providers._dead, catalog._models_cache, screen_model._seen):
        store.clear()


def _hosts(net):
    return {url.split("/")[2] for url, _, _ in net.sent}


def _online(monkeypatch):
    """The usual screen models, as spies: every one that is even started is written down."""
    used = []

    def make(name):
        class Spy:
            def __init__(self, goal):
                self.history = []
                used.append(name)

            def decide(self, shot, note):
                return {"action": "done", "answer": f"by {name}"}

            def record(self, line):
                pass

            def close(self):
                pass
        Spy.name = name
        return Spy
    monkeypatch.setattr(op, "GeminiBrain", make("gemini"))
    monkeypatch.setattr(op, "GeminiLiveBrain", make("gemini-live"))
    return used


# --- the default ------------------------------------------------------------------------------------------------

def test_nothing_changes_for_someone_who_chose_nothing(net, monkeypatch):
    prefs.set("brain", "gemini")
    assert screen_model.chosen() == ""
    assert [b.name for b in op._brains()] == ["gemini-live", "gemini"]
    monkeypatch.setattr(op, "_chatgpt_ready", lambda: True)
    prefs.set("brain", "chatgpt")
    assert [b.name for b in op._brains()] == ["chatgpt", "gemini-live", "gemini"]


def test_a_model_of_your_own_looks_alone(net):
    screen_model.choose(LOCAL)
    assert [b.name for b in op._brains()] == ["own-model"]
    screen_model.allow_fallback(True)
    assert [b.name for b in op._brains()] == ["own-model", "gemini-live", "gemini"]


# --- what is sent ---------------------------------------------------------------------------------------------

def test_the_request_the_recap_the_picture_and_the_elements_are_sent(net):
    screen_model.choose(LOCAL)
    brain = op.OwnModelBrain("rename the file")
    brain.record("1. opened Finder -> open_app -> done")
    brain.added = "call it Acme"
    action = brain.decide(_shot(elements=[(1, "button", "OK", (20, 20), {})]), "sent; check the next screenshot")
    assert action["action"] == "done"
    url, body, kw = net.sent[0]
    assert url == "http://localhost:11434/v1/chat/completions" and body["model"] == "qwen2.5vl:7b"
    assert body["messages"][0] == {"role": "system", "content": op.SYSTEM}
    text, picture = body["messages"][1]["content"]
    text = text["text"]
    for words in ("rename the file", "1. opened Finder", '[1] button "OK" at (20, 20)', "1280x800"):
        assert words in text, words
    result = next(line for line in text.splitlines() if line.startswith("Result of your last action"))
    assert "Acme" not in result and 'in their own words: "call it Acme"' in text
    assert picture["image_url"]["url"].startswith("data:image/jpeg;base64,/9j/")
    assert kw["timeout"] == screen_model.LOCAL_TIMEOUT


def test_openai_gets_the_picture_and_is_told_not_to_keep_it(net):
    screen_model.choose("openai/gpt-6-luna")
    assert op.OwnModelBrain("x").decide(_shot(), "")["action"] == "done"
    url, body, kw = net.sent[0]
    assert url == "https://api.openai.com/v1/responses" and body["store"] is False
    assert [p["type"] for p in body["input"][0]["content"]] == ["input_text", "input_image"]
    assert kw["timeout"] == screen_model.ONLINE_TIMEOUT


def test_claude_and_gemini_get_the_picture_in_their_own_shape():
    from mint.agents import anthropic_provider
    message = [{"role": "user", "content": "look", "images": [{"mime": "image/jpeg", "data": "QUJD"}]}]
    blocks = anthropic_provider._messages("claude-sonnet-5-5", message)[0]["content"]
    assert blocks[0]["source"] == {"type": "base64", "media_type": "image/jpeg", "data": "QUJD"}
    assert blocks[1] == {"type": "text", "text": "look"}


def test_gemini_gets_the_picture(net, monkeypatch):
    from google.genai import types

    from mint.core import gemini_keys
    seen = {}

    class Models:
        def generate_content(self, **kw):
            seen.update(kw)
            content = types.Content(role="model", parts=[types.Part(text=DONE)])
            return types.GenerateContentResponse(candidates=[types.Candidate(content=content)])

    monkeypatch.setattr(gemini_keys, "client", lambda **kw: type("C", (), {"models": Models()})())
    providers._call("gemini", "gemini-3.8-flash", "s", [
        {"role": "user", "content": "look", "images": [{"mime": "image/jpeg", "data": "QUJD"}]}], [], "low")
    parts = seen["contents"][0].parts
    assert parts[0].inline_data.data == b"ABC" and parts[1].text == "look"


# --- what comes back -------------------------------------------------------------------------------------------

def test_json_wrapped_in_prose_and_thinking_is_read(net):
    screen_model.choose(LOCAL)
    net.replies = ['<think>maybe {"action": "key", "keys": "cmd+q"}</think>\nSure! Here is my step:\n```json\n'
                   '{"thought": "t", "action": "click", "element": 1}\n```\nHope that helps.']
    assert op.OwnModelBrain("x").decide(_shot(), "") == {"thought": "t", "action": "click", "element": 1}


def test_a_draft_left_in_unfinished_thinking_is_not_acted_on(net):
    screen_model.choose(LOCAL)
    net.replies = ['<think>maybe {"action": "key", "keys": "cmd+q"}', DONE]
    assert op.OwnModelBrain("x").decide(_shot(), "")["action"] == "done" and len(net.sent) == 2


def test_no_action_is_asked_again_then_said_plainly(net):
    screen_model.choose(LOCAL)
    net.replies = ["I see a window.", "Still a window."]
    with pytest.raises(screen_model.ScreenModelError, match="didn't answer with a step"):
        op.OwnModelBrain("x").decide(_shot(), "")
    assert len(net.sent) == 2


def test_a_refusal_says_the_model_declined(net):
    screen_model.choose("openai/gpt-6-luna")
    net.replies = ["I'm sorry, I can't help with that.", "I cannot do that."]
    with pytest.raises(screen_model.ScreenModelError, match="declined"):
        op.OwnModelBrain("x").decide(_shot(), "")


@pytest.mark.parametrize("ref,reply,words", [
    (LOCAL, ConnectError("Connection refused"), "Ollama isn't running"),
    (LOCAL, ReadTimeout("timed out"), "didn't answer in time"),
    (LOCAL, Reply({"error": "model 'qwen2.5vl:7b' not found"}, 404), "isn't there"),
    (LOCAL, Reply({"error": "this model does not support image input"}, 400), "can't see pictures"),
    (LOCAL, Reply({"error": "the request exceeds the context length"}, 400), "too little memory"),
    (LOCAL, Reply({"unexpected": True}), "couldn't read"),
    ("openai/gpt-6-luna", Reply({"error": {"message": "bad key"}}, 401), "refused the API key"),
    ("openai/gpt-6-luna", ConnectError("nodename nor servname"), "internet connection"),
])
def test_what_went_wrong_is_said_plainly(net, ref, reply, words):
    screen_model.choose(ref)
    net.replies = [reply]
    with pytest.raises(screen_model.ScreenModelError) as error:
        op.OwnModelBrain("x").decide(_shot(), "")
    said = op._plain_error(error.value)
    assert words in said and "test-openai" not in said and not said.startswith("Something went wrong")


def test_an_overloaded_model_is_asked_once_more(net, monkeypatch):
    monkeypatch.setattr(screen_model.time, "sleep", lambda s: None)
    screen_model.choose("openai/gpt-6-luna")
    net.replies = [Reply({"error": {"message": "overloaded"}}, 503)]
    assert op.OwnModelBrain("x").decide(_shot(), "")["action"] == "done" and len(net.sent) == 2


def test_a_model_that_cannot_see_is_never_sent_the_picture(net):
    net.capabilities["llama3.2:3b"] = ["completion", "tools"]
    screen_model.choose("ollama/llama3.2:3b")
    with pytest.raises(screen_model.ScreenModelError, match="can't see pictures"):
        op.OwnModelBrain("x").decide(_shot(), "")
    assert not net.sent


# --- the privacy promise ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("failure", [ConnectError("Connection refused"), ReadTimeout("timed out"), "no idea", Reply({"error": "boom"}, 500)])
def test_a_failing_model_on_this_mac_never_goes_online(rig, net, monkeypatch, failure):  # noqa: F811
    used = _online(monkeypatch)
    screen_model.choose(LOCAL)
    monkeypatch.setattr(op, "_brains", REAL_BRAINS)
    monkeypatch.setattr(op, "_brain", REAL_BRAIN)
    net.replies = [failure, failure]
    run = op.Run("tidy this")
    op._loop(run)
    assert run.state == "failed" and "not sent anywhere else" in run.answer
    assert used == [] and _hosts(net) <= {"localhost:11434"}


def test_only_with_the_users_yes_do_the_usual_models_take_over(rig, net, monkeypatch):  # noqa: F811
    used = _online(monkeypatch)
    screen_model.choose(LOCAL)
    screen_model.allow_fallback(True)
    monkeypatch.setattr(op, "_brains", REAL_BRAINS)
    monkeypatch.setattr(op, "_brain", REAL_BRAIN)
    net.replies = [ConnectError("Connection refused")]
    run = op.Run("tidy this")
    op._loop(run)
    assert run.state == "done" and run.answer == "by gemini-live" and used == ["gemini-live"]


def test_the_yes_is_for_that_model_only(net):
    screen_model.choose(LOCAL)
    screen_model.allow_fallback(True)
    screen_model.choose("ollama/llava:7b")
    assert not screen_model.may_fall_back()
    screen_model.choose(LOCAL)
    assert not screen_model.may_fall_back()
    screen_model.allow_fallback(True)
    prefs.set(screen_model.PREF, "ollama/llava:7b")          # changed by hand in settings.json
    assert not screen_model.may_fall_back()


def test_a_paused_online_run_goes_on_here_once_the_user_chose_this_mac(rig, net, monkeypatch):  # noqa: F811
    used = _online(monkeypatch)
    paused = op.GeminiBrain("tidy this")
    used.clear()
    paused.decide = lambda shot, note: pytest.fail("the picture went online")
    screen_model.choose(LOCAL)
    monkeypatch.setattr(op, "_brains", REAL_BRAINS)
    run = op.Run("tidy this")
    run.steps = ["1. looked -> wait -> waited"]
    op._loop(run, paused)
    assert run.state == "done" and run.brain_name == "own-model" and used == []
    assert "1. looked" in net.sent[0][1]["messages"][1]["content"][0]["text"]


def test_a_removed_endpoint_is_not_taken_for_openai(net):
    cid = catalog.add_custom("LM Studio", "http://localhost:1234/v1", models=["qwen2-vl"])
    screen_model.choose(f"{cid}/qwen2-vl")
    assert screen_model.is_local(f"{cid}/qwen2-vl")
    catalog.remove_custom(cid)
    assert [b.name for b in op._brains()] == ["own-model"]
    with pytest.raises(screen_model.ScreenModelError, match="isn't set up"):
        op.OwnModelBrain("x").decide(_shot(), "")
    assert not net.sent


def test_ollamas_cloud_models_are_not_on_this_mac(net):
    assert screen_model.is_local(LOCAL)
    assert not screen_model.is_local("ollama/qwen3-vl:235b-cloud")
    net.show = {"remote_host": "https://ollama.com"}
    assert screen_model.sees("ollama/sneaky:1b", ask=True)
    assert not screen_model.is_local("ollama/sneaky:1b")
    net.show = {}
    catalog.save_settings({"ollama_base": "http://192.168.1.20:11434/v1"})
    assert not screen_model.is_local(LOCAL)


def test_requests_to_this_mac_skip_any_proxy(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example.com:8080")
    monkeypatch.setattr(providers, "_http", None)
    client = providers._client()
    import httpx
    for url in ("http://localhost:11434/v1", "http://127.0.0.1:1234/v1"):
        assert client._transport_for_url(httpx.URL(url)) is client._transport, url
    assert client._transport_for_url(httpx.URL("http://api.example.com/v1")) is not client._transport


# --- the choice in Settings ----------------------------------------------------------------------------------------

def test_only_models_that_can_see_are_listed(net, monkeypatch):
    catalog._models_cache["ollama"] = (screen_model.time.monotonic(), ["llama3.2:3b", "qwen2.5vl:7b"])
    net.capabilities["llama3.2:3b"] = ["completion"]
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "test-groq")
    screen_model.refresh()
    listed = dict(screen_model.options())
    assert LOCAL in listed and "on this Mac" in listed[LOCAL] and "ollama/llama3.2:3b" not in listed
    assert "openai/gpt-6-luna" in listed
    assert not any(ref.startswith(("anthropic/", "groq/openai/gpt-oss")) for ref in listed)


def test_the_test_picture_tells_a_blind_model(net, monkeypatch):
    screen_model.choose("openai/gpt-6-luna")
    net.replies = ["I cannot see any image."]
    assert "can't see" in screen_model.check("openai/gpt-6-luna")
    assert net.sent[0][1]["input"][0]["content"][1]["type"] == "input_image"
    net.replies = [ConnectError("refused")]
    assert "Ollama isn't running" in screen_model.check(LOCAL)
    monkeypatch.setattr(screen_model, "_digits", lambda: "4821")
    net.replies = ["4821"]
    assert screen_model.check(LOCAL) == ""


REAL_BRAINS, REAL_BRAIN = op._brains, op._brain


@pytest.mark.parametrize("ref", ["", LOCAL, "openai/gpt-6-luna"])
def test_the_settings_rows_build(net, ref):
    import AppKit

    from mint.ui import settings as sw
    from mint.ui import settings_models
    screen_model.choose(ref)
    width = sw.W - sw.SIDEBAR - 2 * sw.PAD
    win = sw.SettingsWindow({"audio_status": lambda: "ok"})
    win.target = sw._SettingsTarget.alloc().initWithOwner_(win)
    page = sw._Page(win, sw._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, width, 10)), width)
    page.section("More")
    settings_models._screen_rows(win, page)
    page.end()

    def texts(view):
        out = [str(view.stringValue())] if isinstance(view, AppKit.NSTextField) else []
        return out + [t for sub in view.subviews() for t in texts(sub)]
    words = " ".join(texts(page.doc))
    assert "Who looks at your screen" in words
    assert ("If it fails" in words) == bool(ref)
    assert ("stay on this Mac" in words) == (ref == LOCAL)
