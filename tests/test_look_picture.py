# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The `look` picture goes inside the call's own tool response. As a video frame it travelled on the realtime stream,
and the model answered before it had seen it (bench/live_image_probe.py). A model that refuses pictures there gets
the video frame for the rest of the run."""
import asyncio
import base64
from types import SimpleNamespace as NS

import pytest
from google.genai import types

from mint.app import session

JPEG = b"\xff\xd8 a drawn picture \xff\xd9"


class _Live:
    def __init__(self):
        self.sent = []                  # ("video", bytes) / ("responses", [(id, result, picture or None)])
        self.refuse_parts = False       # the library will not send a picture inside a response

    async def send_realtime_input(self, video=None, **_):
        if video is not None:
            self.sent.append(("video", video.data))

    async def send_tool_response(self, function_responses):
        if self.refuse_parts and any(r.parts for r in function_responses):
            raise ValueError("parts are not supported")
        self.sent.append(("responses", [(r.id, r.response["result"],
                                         r.parts[0].inline_data.data if r.parts else None)
                                        for r in function_responses]))


class _Audio:
    full_duplex, playing, status, on_reconfigure = True, False, "fake", None

    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.fixture
def mint(monkeypatch):
    import mint.voice.engine as engine
    from mint.app import autopilot, telegram
    from mint.core import gemini_keys, permit
    from mint.knowledge.conversation import memory
    from mint.voice import live_models
    monkeypatch.setattr(engine, "VoiceAudio", lambda *a, **k: _Audio())
    monkeypatch.setattr(session, "_trace", lambda *a: None)
    monkeypatch.setattr(memory, "add", lambda *a, **k: None)
    monkeypatch.setattr(telegram, "on_event", lambda *a: None)
    monkeypatch.setattr(autopilot, "note", lambda *a: None)
    monkeypatch.setattr(permit, "system_box_open", lambda: False)
    monkeypatch.setattr(gemini_keys, "failed", lambda *a, **k: False)
    m = session.Mint(text_mode=True)
    m.session = _Live()
    m._print = lambda *a: None
    m.retired = []
    for name in ("retire", "strike", "record"):
        monkeypatch.setattr(live_models, name, lambda *a, **k: m.retired.append(a))

    async def run_tool(name, args):
        picture = {"mime_type": "image/jpeg", "data": base64.b64encode(JPEG).decode()}
        return (f"{name} done", picture if name == "look" else None)
    monkeypatch.setattr(m, "_run_detachable", run_tool)
    return m


def _call(*names):
    return NS(function_calls=[types.FunctionCall(id=f"c{i}", name=name, args={}) for i, name in enumerate(names)])


def _look(mint, *names):
    mint.session.sent.clear()
    asyncio.run(mint._run_batch(_call(*(names or ("look",)))))
    return mint.session.sent


AS_FRAME = [("video", JPEG), ("responses", [("c0", "look done", None)])]
IN_RESPONSE = [("responses", [("c0", "look done", JPEG)])]


def test_the_picture_goes_inside_the_response(mint):
    assert _look(mint) == IN_RESPONSE


def test_each_picture_goes_with_its_own_call(mint):
    assert _look(mint, "get_status", "look") == [
        ("responses", [("c0", "get_status done", None), ("c1", "look done", JPEG)])]


def test_the_library_refusing_falls_back_at_once_and_stays_there(mint):
    mint.session.refuse_parts = True
    assert _look(mint) == AS_FRAME
    mint.session.refuse_parts = False
    assert _look(mint) == AS_FRAME


def test_a_model_that_drops_the_connection_over_it_gets_frames(mint):
    _look(mint)
    mint._resume_handle = "handle"
    live = mint.session
    asyncio.run(mint._backoff(RuntimeError("received 1007 (invalid frame payload data) "
                                           "Request contains an invalid argument."), 1))
    assert not mint.retired                 # the model is fine: it is not set aside
    assert mint._resume_handle is None      # that history holds the refused picture
    mint.session = live
    assert _look(mint) == AS_FRAME


def test_another_models_refusal_does_not_change_this_one(mint, monkeypatch):
    from mint.core import config
    mint.session.refuse_parts = True
    _look(mint)
    mint.session.refuse_parts = False
    monkeypatch.setattr(config, "MODEL", "models/another-live")
    assert _look(mint) == IN_RESPONSE


@pytest.mark.parametrize("message", ["1011 Internal error", "1008 session not found"])
def test_other_drops_keep_the_picture_in_the_response(mint, monkeypatch, message):
    _look(mint)
    live = mint.session

    async def no_wait(*a):
        pass
    monkeypatch.setattr(session.asyncio, "sleep", no_wait)
    asyncio.run(mint._backoff(RuntimeError(message), 1))
    mint.session = live
    assert _look(mint) == IN_RESPONSE
