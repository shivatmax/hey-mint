# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Four things learned from others: secrets kept out of the logs, a stuck speech helper, "location not supported",
and "stop" in more languages."""
from __future__ import annotations

import asyncio
import json
import os
import threading
import time
import types

import numpy as np
import pytest

from mint.app import background, control, session
from mint.core import llm, logsafe, prefs
from mint.tools import registry
from mint.voice import local_speech

# Made of pieces, so that secret scanners don't take the test for a leak.
KEY = "sk-" + "proj-" + "Ab3dE5gH9kLm" * 3
TOKEN = "gh" + "p_" + "Zq7wX2cV4bN8" * 3
WORD = "not-a-real-one"
NOPE = "swordfish"                      # no digit, no symbol: only the field's name says it is secret


def traced(tmp_path, monkeypatch, name, args, result) -> str:
    monkeypatch.setattr(session, "TRACE", str(tmp_path / "tools.log"))
    session._trace(name, args, result)
    return (tmp_path / "tools.log").read_text()


# --- 1. secrets in the logs ------------------------------------------------------------------------------------

def test_keys_and_password_lines_do_not_reach_tools_log(tmp_path, monkeypatch):
    text = traced(tmp_path, monkeypatch, "type_text", {"text": f"use {KEY} for Acme"},
                  f"Window of Acme\ntoken {TOKEN}\npassword: {WORD}\nWi-Fi Password: {NOPE}\nSave")
    for secret in (KEY, TOKEN, WORD, NOPE):
        assert secret not in text
    assert "for Acme" in text and "Window of Acme" in text and "Save" in text


@pytest.mark.parametrize("args,result", [
    ({"text": f"note\npassword: {WORD}\nbye"}, "ok"),
    ({"body": json.dumps({"password": WORD})}, "ok"),
    ({"body": json.dumps({"note": json.dumps({"api_key": KEY})})}, "ok"),
    ({}, json.dumps({"page": f"Sign in\npassword: {WORD}\nOK"})),
    ({}, json.dumps(json.dumps({"password": WORD}))),
    ({"password": WORD}, "ok"),
    ({"settings": [{"client_secret": WORD}]}, "ok"),
])
def test_json_escaped_secrets_are_masked(tmp_path, monkeypatch, args, result):
    text = traced(tmp_path, monkeypatch, "save", args, result)
    assert WORD not in text and KEY not in text


@pytest.mark.parametrize("args", [
    {"action": "type", "target": "Password field", "text": NOPE},
    {"action": "type", "target": "the API key box", "text": NOPE},
    {"action": "type", "target": "Verification code", "text": NOPE},
    {"field": "token", "value": NOPE},
    {"steps": [{"action": "click", "label": "Password"}, {"action": "type", "text": NOPE}]},
])
def test_typing_into_a_secret_field_keeps_only_the_length(tmp_path, monkeypatch, args):
    text = traced(tmp_path, monkeypatch, "ui_act", args, f"Typed '{NOPE}' into the field. CONFIRMED")
    assert NOPE not in text and f"{len(NOPE)} characters" in text and "CONFIRMED" in text


def test_ordinary_text_is_written_as_it_was(tmp_path, monkeypatch):
    args = {"action": "type", "target": "Search field", "text": "flights to Pune", "press_return": True}
    result = 'Found 14 results on 2026-12-30.\nC:\\new folder and a "quoted\\nbreak"\nTokens used: 1203\nKey: Cmd+K'
    text = traced(tmp_path, monkeypatch, "ui_act", args, result)
    assert json.dumps(args) in text and result in text
    text = traced(tmp_path, monkeypatch, "ui_act", {"action": "type", "target": "VS Code search", "text": "main"}, "ok")
    assert '"text": "main"' in text


@pytest.mark.parametrize("pad", [7960, 7990, 8000, 600 - 20])
def test_half_a_key_cannot_survive_the_cut(tmp_path, monkeypatch, pad):
    long = "a " * (pad // 2) + KEY + " tail" * 3000
    text = traced(tmp_path, monkeypatch, "read_window", {"text": "b " * 290 + KEY}, long)
    assert KEY[:12] not in text


def test_the_work_on_a_huge_result_is_bounded(tmp_path, monkeypatch):
    from mint.knowledge import screen_memory
    seen = []
    real = screen_memory.scrubbed
    monkeypatch.setattr(screen_memory, "scrubbed", lambda t: seen.append(len(t)) or real(t))
    traced(tmp_path, monkeypatch, "read_window", {"text": "y" * 3_000_000}, "word " * 1_000_000)
    assert seen and max(seen) < 20_000 and sum(seen) < 60_000


def test_a_secret_after_many_labels_on_one_line_is_still_masked(tmp_path, monkeypatch):
    line = "code: a " * 80 + f"password={WORD}"
    assert WORD not in traced(tmp_path, monkeypatch, "read_url", {}, line)


def test_when_the_check_fails_the_part_is_left_out(tmp_path, monkeypatch):
    from mint.knowledge import screen_memory

    def broken(text):
        raise RuntimeError("no")
    monkeypatch.setattr(screen_memory, "scrubbed", broken)
    text = traced(tmp_path, monkeypatch, "type_text", {"text": KEY}, f"token {TOKEN}")
    assert KEY not in text and TOKEN not in text and "type_text" in text and "left out" in text


def test_mint_log_lines_are_masked_too(monkeypatch, capsys, caplog):
    session.Mint._print(None, f"[typed: my key is {KEY}]")
    session.Mint._print(None, "[awake: Hey Mint]")
    background._log_step(types.SimpleNamespace(id="task-x", kind="x"), "read_window", {}, f"token: {TOKEN}")
    with caplog.at_level("INFO"):
        asyncio.run(registry.dispatch("no_such_tool", {"target": "Password", "text": NOPE, "note": KEY}))
    out = capsys.readouterr().out + caplog.text
    assert KEY not in out and TOKEN not in out and NOPE not in out
    assert "[awake: Hey Mint]" in out and "no_such_tool" in out


# --- 2. a stuck speech helper ----------------------------------------------------------------------------------

def test_the_limit_grows_with_the_clip():
    limit = local_speech.request_limit
    assert 60 <= limit("transcribe", 5, True) < 150
    assert limit("transcribe", 5, False) >= 180 and limit("load", 0, False) >= 180
    assert limit("transcribe", 45, True) >= 45 * 4
    assert limit("transcribe", 1800, False) >= 1800 * 4 and limit("diarize", 300, False) >= 600


class Helper:
    """A fake helper process: says `reply` once it has been sent something ("" = nothing, ever)."""

    def __init__(self, reply: bytes, blocks: bool = False) -> None:
        out_r, self.out = os.pipe()
        self.stdout = os.fdopen(out_r, "rb", buffering=0)
        self.reply, self.blocks, self.killed, self.pid = reply, blocks, threading.Event(), 1
        self.stdin = self

    def write(self, data):
        if self.blocks and len(data) > 1000:          # a helper that stopped reading: the pipe is full
            self.killed.wait(10)
            raise BrokenPipeError

    def flush(self):
        if self.reply:
            os.write(self.out, self.reply)
            self.reply = b""

    def close(self):
        pass

    def poll(self):
        return 1 if self.killed.is_set() else None

    def wait(self, timeout=None):
        return 0

    def kill(self):
        if not self.killed.is_set():
            self.killed.set()
            os.close(self.out)


GOOD = b'{"result": {"text": "hello"}}\n'


def worker_with(monkeypatch, *helpers):
    worker, waiting, started = local_speech._Worker(), list(helpers), []

    def start():
        worker.proc = waiting.pop(0)
        worker.model_id, worker.stale = "", 0
        started.append(worker.proc)
    monkeypatch.setattr(worker, "_start", start)
    monkeypatch.setattr(worker, "_arm", lambda: None)
    monkeypatch.setattr(local_speech, "request_limit", lambda *a: 0.3)
    return worker, started


def ask(worker):
    return worker.call("transcribe", np.zeros(16000, np.float32).tobytes(), model_id="m")


@pytest.mark.parametrize("bad", [Helper(b""), Helper(b"Metal says hi\n"), Helper(b"[1, 2]\n"), Helper(b'{"resu'),
                                 Helper(b"", blocks=True)], ids=["silent", "garbage", "list", "half", "not-reading"])
def test_a_stuck_or_garbled_helper_is_replaced_once(monkeypatch, bad):
    worker, started = worker_with(monkeypatch, bad, Helper(GOOD))
    before = time.monotonic()
    assert ask(worker) == {"text": "hello"}
    assert len(started) == 2 and bad.killed.is_set() and time.monotonic() - before < 3


def test_two_bad_helpers_end_the_request_and_no_loop_follows(monkeypatch):
    worker, started = worker_with(monkeypatch, *[Helper(b"") for _ in range(6)])
    with pytest.raises(RuntimeError, match="too long"):
        ask(worker)
    assert len(started) == 2
    with pytest.raises(RuntimeError):
        ask(worker)
    assert len(started) == 3                      # soon after: one try, no second restart


def test_an_engine_error_is_not_a_reason_to_restart(monkeypatch):
    worker, started = worker_with(monkeypatch, Helper(b'{"error": "bad audio", "kind": "ValueError"}\n'))
    with pytest.raises(ValueError):
        ask(worker)
    assert len(started) == 1 and not started[0].killed.is_set()


def test_quitting_during_a_call_starts_no_new_helper(monkeypatch):
    stuck = Helper(b"")
    worker, started = worker_with(monkeypatch, stuck, Helper(GOOD))
    monkeypatch.setattr(local_speech, "request_limit", lambda *a: 5)
    monkeypatch.setattr(local_speech, "_engine", worker)
    monkeypatch.setattr(local_speech, "_local", types.SimpleNamespace(unload=lambda: None))
    errors = []

    def run():
        try:
            ask(worker)
        except RuntimeError as error:
            errors.append(error)
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    time.sleep(0.2)
    local_speech.shutdown()
    thread.join(5)
    assert errors and len(started) == 1 and stuck.killed.is_set()


def test_warming_never_piles_up(monkeypatch):
    calls, hold = [], threading.Event()
    monkeypatch.setattr(local_speech, "ready", lambda m=None: True)
    monkeypatch.setattr(local_speech, "selected", lambda: "m")
    engine = types.SimpleNamespace(failed_at=0.0, call=lambda *a, **k: calls.append(1) or hold.wait(5))
    monkeypatch.setattr(local_speech, "_engine", engine)
    for _ in range(5):
        local_speech.warm()
    time.sleep(0.2)
    assert len(calls) == 1
    hold.set()
    time.sleep(0.2)
    engine.failed_at = time.monotonic()           # it just failed twice: no warming for a while
    local_speech.warm()
    time.sleep(0.1)
    assert len(calls) == 1


# --- 3. Gemini not offered here --------------------------------------------------------------------------------

HERE = "1007 None. User location is not supported for the API use."
REST = "400 FAILED_PRECONDITION. {'error': {'message': 'User location is not supported for the API use.'}}"


@pytest.mark.parametrize("message", [HERE, REST])
def test_the_caption_says_where_you_are(message):
    caption = session._outage_caption(message)
    assert "isn't offered where you are" in caption and "this Mac" in caption and "refused" not in caption
    assert not session._routine_drop(message) and not session._network_fault(message)


def test_other_refusals_keep_their_words():
    assert session._outage_caption("1007 Invalid argument") == "The voice service refused Mint's settings"
    assert session._outage_caption("1007 audio/pcm is not supported") == "The voice service refused Mint's settings"


def test_no_model_is_set_aside_and_retries_are_slow(monkeypatch):
    from mint.voice import live_models
    hit = []
    for name in ("retire", "strike", "record"):
        monkeypatch.setattr(live_models, name, lambda *a, _n=name, **k: hit.append(_n))
    waits, told = [], []

    async def count_down(delay, why, until=None):
        waits.append(delay)
    mint = types.SimpleNamespace(session=None, _resting_link=False, _restarting=False, _resume_handle="h",
                                 _picture_refused=lambda m: False, _state=lambda *a: None,
                                 _tell_outage=told.append, _count_down=count_down)
    for attempt in (1, 1, 1, 9, 9):               # (a connection may open before the refusal: attempt starts over)
        asyncio.run(session.Mint._backoff(mint, RuntimeError(HERE), attempt))
    assert not hit and mint._resume_handle is None and len(told) == 5
    assert waits == sorted(waits) and 20 <= waits[0] <= 60 and 120 <= waits[-1] <= 600


def test_the_wait_ends_when_the_user_moves_mint_to_this_mac():
    lines = []
    mint = types.SimpleNamespace(ui=types.SimpleNamespace(action=lines.append))
    before = time.monotonic()
    asyncio.run(session.Mint._count_down(mint, 30, "why", until=lambda: True))
    assert time.monotonic() - before < 2


def test_plain_requests_stop_at_once_and_say_it_plainly(monkeypatch):
    asked = []

    def generate_content(model, **kwargs):
        asked.append(model)
        raise RuntimeError(REST)
    monkeypatch.setattr(llm, "runs_here", lambda: False)
    monkeypatch.setattr(llm, "_busy", {})
    monkeypatch.setattr(llm, "client", lambda: types.SimpleNamespace(
        models=types.SimpleNamespace(generate_content=generate_content)))
    with pytest.raises(RuntimeError, match="isn't offered where you are"):
        llm.gemini("hi", ["a", "b", "c"])
    assert asked == ["a"] and not llm._busy


# --- 4. stop in more languages ---------------------------------------------------------------------------------

@pytest.mark.parametrize("said", [
    "Para", "¡Para!", "para, para", "Detente.", "Basta", "Mint, para", "para por favor",              # Spanish
    "Pare", "Chega!", "Arrête", "arrete", "ARRÊTE !", "Arrêtez, s'il vous plaît", "Arrête-toi",       # pt, fr
    "Stopp", "Stopp!", "Halt", "Hör auf", "Ferma", "Fermati!", "Stoppen", "Hou op",                   # de, it, nl
    "Стоп", "стой!", "Хватит", "Зупинись", "Stój", "Przestań", "Dur", "Yeter!", "İptal",              # ru uk pl tr
    "توقف", "قف", "停", "停下来。", "停止！", "停停", "止めて", "やめて", "ストップ", "멈춰", "그만해", "Dừng lại", "Ngừng lại",
])
def test_stop_in_other_languages(said):
    assert control.is_stop(said)
    assert control.is_stop(said, prefs.DEFAULTS["stop_words"])


@pytest.mark.parametrize("said", [
    "para mí un café", "Para mañana", "no para nada", "ferma il treno", "la ferma", "Halt die Tür auf",
    "arrête la musique", "c'est pour l'arrêt", "stopp die Musik nicht", "basta così poco per me", "dur à dire",
    "停车场在哪里", "그만큼 좋아", "no pare de llover", "dung", "alto", "Mint", "por favor", "para que",
])
def test_the_same_words_inside_a_sentence_do_not_stop(said):
    assert not control.is_stop(said)
    assert not control.is_stop(said, prefs.DEFAULTS["stop_words"])


def test_own_stop_words_alone_are_used():
    assert not control.is_stop("para", ["freeze"]) and control.is_stop("freeze", ["freeze"])
    assert not control.is_stop("Para", more=False) and control.is_stop("stop", more=False)


def heard(local: bool, chunks, gap=0.01, monkeypatch=None):
    """The stop check as the words come in from the voice, piece by piece -> the stops it made."""
    stops = []

    async def stop_everything(source, read=False):
        stops.append(source)

    async def run():
        mint = types.SimpleNamespace(_on_this_mac=lambda: local, stop_everything=stop_everything, _stop_armed=True,
                                     _stop_epoch=0, _last_chunk_at=0.0)
        mint._spawn = lambda c: asyncio.get_running_loop().create_task(c)
        for name in ("_hear_stop", "_stop_unless_more", "_stop_heard"):
            setattr(mint, name, getattr(session.Mint, name).__get__(mint))
        said = ""
        for chunk in chunks:
            said += chunk
            mint._last_chunk_at = time.monotonic()
            await mint._hear_stop(said, chunk)
            await asyncio.sleep(gap)
        await asyncio.sleep(0.3)
    asyncio.run(run())
    return stops


def test_a_first_word_of_a_sentence_does_not_stop(monkeypatch):
    monkeypatch.setattr(session, "STOP_SETTLE", 0.1)
    assert heard(False, ["Para", " mañana", " necesito el informe"]) == []
    assert heard(False, ["¡Para", "!"]) == ["voice"]
    assert heard(False, ["Stop"], gap=0) == ["voice"]
    assert heard(True, ["Para."]) == ["voice"]


@pytest.mark.parametrize("name", ["clientSecret", "accessToken", "refreshToken", "userPassword", "passwords"])
def test_a_secret_named_in_one_word_is_masked(name):
    assert NOPE not in logsafe.call({name: NOPE})[0]
    assert "4096" in logsafe.call({"maxTokens": 4096})[0]


@pytest.mark.parametrize("line, stays", [
    (f"you:    my Wi-Fi password is {NOPE}", "Wi-Fi"), (f"I opened the page on Acme. Password: {NOPE} was there", "Acme"),
    ("my password is Tr0ub4dor&3 ok", "ok"), (f"sshpass -p {NOPE} ssh alex@example.com", "ssh"), (f"mysql -p{NOPE} -h db", "-h db"),
    (f"the Wi-Fi password is: {NOPE}", "Wi-Fi"), (f"password is a-{NOPE}", "password"), (f"my passwords are {NOPE}", "my"),
    (f"curl -u alex:{NOPE} https://example.com", "https://example.com"), (f"tool --password={NOPE} --fast", "--fast")])
def test_secrets_said_or_typed_in_a_line_are_masked(line, stays):
    said = logsafe.text(line)
    assert NOPE not in said and "Tr0u" not in said and "&3" not in said and stays in said


@pytest.mark.parametrize("line", ["the key is under the mat", "the password is wrong", "mkdir -p build/out", "the password is not saved", "the password is wrong.",
                                  "https://example.com/?a=1&b=2"])
def test_ordinary_lines_stay_readable(line):
    assert logsafe.text(line) == line


def test_a_word_to_stop_heard_on_this_mac_waits_for_the_rest(monkeypatch):
    monkeypatch.setattr(session, "STOP_SETTLE", 0.01)
    monkeypatch.setattr(local_speech, "transcribe_preview", lambda pcm: "para")
    stopped = []

    def quick(next_one):
        mint = session.Mint.__new__(session.Mint)
        ears = types.SimpleNamespace(utterance=1)
        mint.__dict__.update(_ears=ears, _stop_epoch=0, asleep=False, paused=False, _batch=None, session=None)

        async def stop(*a, **k):
            stopped.append(a)

        async def go():
            task = asyncio.ensure_future(mint._quick_check(b"\0" * 64, 1))
            await asyncio.sleep(0)
            ears.utterance = next_one
            await task
        mint.stop_everything, mint._print = stop, lambda text: None
        asyncio.run(go())
        return len(stopped)
    assert quick(2) == 0 and quick(1) == 1
