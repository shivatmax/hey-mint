# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Lookups asked for in one batch run together; anything that changes something still runs in order."""
import asyncio
import sys
import time
import types as pytypes

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's tools import macOS frameworks")

from google.genai import types  # noqa: E402

from mint.app import session  # noqa: E402


def _run(names):
    log, sent = [], []

    class Session:
        async def send_tool_response(self, function_responses):
            sent.extend(function_responses)

    class Fake:
        _IDEMPOTENT = session.Mint._IDEMPOTENT
        _TOGETHER, _start_reads = session.Mint._TOGETHER, session.Mint._start_reads
        _send_results = session.Mint._send_results
        _suppress_turn = _hush = False
        session = Session()
        _recent_calls: dict = {}
        _print = staticmethod(lambda *a: None)
        _verdict_pending = staticmethod(lambda: False)

        def _duplicate_call(self, name, args):
            return ""

        async def _run_detachable(self, name, args):
            log.append(("start", name))
            await asyncio.sleep(0.4 if name == names[0] else 0.3)
            log.append(("end", name))
            return f"result of {name}", None

    calls = [types.FunctionCall(id=f"c{i}", name=name, args={"query": str(i), "question": str(i)})
             for i, name in enumerate(names)]
    started = time.monotonic()
    asyncio.run(session.Mint._run_batch(Fake(), pytypes.SimpleNamespace(function_calls=calls)))
    return time.monotonic() - started, log, sent


def test_two_lookups_run_together_and_answer_in_order():
    took, log, sent = _run(["web_answer", "weather"])
    assert [kind for kind, _ in log[:2]] == ["start", "start"] and took < 0.65
    assert [r.id for r in sent] == ["c0", "c1"]
    assert "result of web_answer" in sent[0].response["result"]


def test_a_batch_that_changes_something_stays_in_order():
    _, log, _ = _run(["web_answer", "open_app"])
    assert [kind for kind, _ in log] == ["start", "end", "start", "end"]
