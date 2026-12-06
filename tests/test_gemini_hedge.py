# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A free-tier Gemini call can hang 20-100 s and still answer "200 OK" (bench 6 Dec). llm.gemini's first pass gives
each model first_try_limit seconds, then tries the next; the second pass gives the full CALL_TIMEOUT, so a long job
still finishes. ground's pointing skips a model that hung for a minute."""
import pytest

try:
    from mint.core import llm
    from mint.screen import ground
except ImportError:                       # the private layout
    from mint import ground, llm


class _Timeout(Exception):
    pass


_Timeout.__name__ = "ReadTimeout"


class _Client:
    def __init__(self, behaviour):
        self.calls = []
        self.models = self
        self.behaviour = behaviour

    def generate_content(self, model, contents, config):
        timeout = config.http_options.timeout / 1000 if config.http_options else None
        self.calls.append((model, timeout))
        answer = self.behaviour(model, len(self.calls))
        if isinstance(answer, Exception):
            raise answer

        class _Reply:
            text = answer
        return _Reply()


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(llm, "_busy", {})
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(ground, "_dead", {})


class _Inline:
    def __init__(self, mime):
        self.data, self.mime_type = b"x", mime


class _Part:
    def __init__(self, mime):
        self.inline_data, self.text = _Inline(mime), None


class _File:                                  # what client.files.upload returns
    mime_type, uri = "video/mp4", "files/abc"


def test_the_first_try_limit_grows_with_the_request():
    assert llm.first_try_limit("short question") == pytest.approx(llm.SLOW_FIRST, abs=0.1)
    assert llm.first_try_limit("x" * 30000) == pytest.approx(llm.SLOW_FIRST + 30, abs=0.1)
    assert llm.first_try_limit([_Part("image/png"), _Part("application/pdf"), "q"]) == pytest.approx(
        llm.SLOW_FIRST + 10, abs=0.1)


@pytest.mark.parametrize("contents", [[_Part("audio/wav"), "transcribe"], [_File(), "what happens?"],
                                      [_Part("video/mp4")], [object()]])
def test_audio_video_and_unknown_parts_get_the_whole_timeout(contents):
    assert llm.first_try_limit(contents) == llm.CALL_TIMEOUT


def test_a_model_that_hangs_gives_way_to_the_next(monkeypatch):
    fake = _Client(lambda model, n: _Timeout("The read operation timed out") if model == "slow" else "fast answer")
    monkeypatch.setattr(llm, "client", lambda: fake)
    assert llm.gemini("hi", ["slow", "quick"], hurry=True) == ("fast answer", "quick")
    assert fake.calls[0] == ("slow", pytest.approx(llm.SLOW_FIRST, abs=0.5))
    assert "slow" not in llm._busy                  # only this request moved on (audit 6 Dec)


def test_only_the_first_model_is_hurried(monkeypatch):
    """A long job that is just slow loses one short wait at most: the next model gets the whole time."""
    fake = _Client(lambda model, n: _Timeout("timed out") if n == 1 else "a long answer")
    monkeypatch.setattr(llm, "client", lambda: fake)
    assert llm.gemini("summarise this", ["a", "b", "c"], hurry=True) == ("a long answer", "b")
    assert fake.calls == [("a", pytest.approx(llm.SLOW_FIRST, abs=0.5)), ("b", pytest.approx(llm.CALL_TIMEOUT, abs=1))]


def test_a_model_that_hung_is_asked_again_with_the_whole_time_when_nothing_else_answers(monkeypatch):
    fake = _Client(lambda model, n: _Timeout("timed out") if n == 1 else
                   RuntimeError("503 UNAVAILABLE") if model == "b" else "finally")
    monkeypatch.setattr(llm, "client", lambda: fake)
    assert llm.gemini("summarise this", ["a", "b"], hurry=True) == ("finally", "a")
    assert fake.calls[-1] == ("a", pytest.approx(llm.CALL_TIMEOUT, abs=1))


def test_a_callers_own_timeout_is_kept(monkeypatch):
    from google.genai import types
    fake = _Client(lambda model, n: "ok")
    monkeypatch.setattr(llm, "client", lambda: fake)
    llm.gemini("hi", ["m"], config_extra={"http_options": types.HttpOptions(timeout=7000)}, hurry=True)
    assert fake.calls == [("m", 7.0)]


def test_a_refusal_is_not_taken_for_a_hang(monkeypatch):
    fake = _Client(lambda model, n: RuntimeError("400 INVALID_ARGUMENT") if model == "bad" else "ok")
    monkeypatch.setattr(llm, "client", lambda: fake)
    assert llm.gemini("hi", ["bad", "good"], hurry=True) == ("ok", "good")
    assert "bad" not in llm._busy


def test_pointing_skips_a_model_that_hung_for_a_minute(monkeypatch):
    fake = _Client(lambda model, n: _Timeout("timed out") if model == "slow" else '{"x": 1}')
    monkeypatch.setattr(ground, "_client", lambda: fake)
    text, model = ground._generate(["where?"], models=["slow", "fine"])
    assert model == "fine"
    left = ground._dead["slow"] - ground.time.monotonic()
    assert 50 < left <= 60


# --- audit 6 Dec ----------------------------------------------------------------------------------------------------

def test_nothing_is_hurried_unless_the_user_is_waiting(monkeypatch):
    """Long outputs (notes, document translation) get the whole time on every model, as before."""
    fake = _Client(lambda model, n: "ok")
    monkeypatch.setattr(llm, "client", lambda: fake)
    monkeypatch.setattr(llm, "claude_thinks", lambda kind="": False)
    for kind in ("meeting notes", "translate", "tables", "summary", ""):
        llm.generate("x", ["m", "n"], kind=kind)
    assert all(t == pytest.approx(llm.CALL_TIMEOUT, abs=1) for _, t in fake.calls)


@pytest.mark.parametrize("kind", ["pointing", "translate screen", "rewrite", "dictation tidy"])
def test_what_the_user_waits_on_is_hurried(monkeypatch, kind):
    fake = _Client(lambda model, n: "ok")
    monkeypatch.setattr(llm, "client", lambda: fake)
    monkeypatch.setattr(llm, "claude_thinks", lambda kind="": False)
    llm.generate("x", ["m", "n"], kind=kind)
    assert fake.calls[0][1] == pytest.approx(llm.SLOW_FIRST, abs=0.5)


def test_another_request_naming_only_the_slow_model_still_asks_it(monkeypatch):
    fake = _Client(lambda model, n: _Timeout("timed out") if n == 1 else "here")
    monkeypatch.setattr(llm, "client", lambda: fake)
    llm.gemini("hi", ["slow", "other"], hurry=True)
    assert llm.gemini("hi", ["slow"]) == ("here", "slow")


@pytest.mark.parametrize("error", [RuntimeError("400 INVALID_ARGUMENT token count 150432 exceeds"),
                                   RuntimeError("429 RESOURCE_EXHAUSTED quota 504 requests"),
                                   RuntimeError("deadline for the form is tomorrow")])
def test_numbers_and_words_in_an_error_are_not_a_timeout(error):
    assert not llm._timed_out(error)


@pytest.mark.parametrize("error", [_Timeout("x"), RuntimeError("The read operation timed out"),
                                   RuntimeError("504 DEADLINE_EXCEEDED. {'error': ...}")])
def test_real_timeouts_are_timeouts(error):
    assert llm._timed_out(error)


def test_pointing_still_asks_a_benched_model_when_it_is_the_only_one(monkeypatch):
    fake = _Client(lambda model, n: '{"x": 1}')
    monkeypatch.setattr(ground, "_client", lambda: fake)
    ground._dead["only"] = ground.time.monotonic() + 60
    assert ground._generate(["where?"], models=["only"]) == ('{"x": 1}', "only")


# --- final audit 6 Dec --------------------------------------------------------------------------------------------

def test_when_every_pointing_model_is_benched_only_one_is_asked(monkeypatch):
    fake = _Client(lambda model, n: RuntimeError("503 UNAVAILABLE"))
    monkeypatch.setattr(ground, "_client", lambda: fake)
    now = ground.time.monotonic()
    for i, model in enumerate(("a", "b", "c")):
        ground._dead[model] = now + 30 + i
    with pytest.raises(RuntimeError):
        ground._generate(["where?"], models=["a", "b", "c"])
    assert [m for m, _ in fake.calls] == ["a"]                 # the one back soonest, once


def test_one_named_model_is_never_hurried(monkeypatch):
    fake = _Client(lambda model, n: "ok")
    monkeypatch.setattr(llm, "client", lambda: fake)
    llm.gemini("hi", ["only"], hurry=True)
    assert fake.calls == [("only", pytest.approx(llm.CALL_TIMEOUT, abs=1))]


def test_the_only_model_that_can_be_asked_now_is_not_hurried(monkeypatch):
    fake = _Client(lambda model, n: "ok")
    monkeypatch.setattr(llm, "client", lambda: fake)
    llm._busy["b"] = llm.time.monotonic() + 60
    llm.gemini("hi", ["a", "b"], hurry=True)
    llm.gemini("hi", ["a", "a"], hurry=True)
    assert [t for _, t in fake.calls] == [pytest.approx(llm.CALL_TIMEOUT, abs=1)] * 2
