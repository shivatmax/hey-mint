# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The offline half of bench/answer_cases.py: every expected move exists and is within reach of the model, and the
words never hand a request another job's instructions. No model is called."""
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's tools import macOS frameworks")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))

import answer_cases  # noqa: E402
import routing_eval  # noqa: E402

from mint.tools import diet, registry, router  # noqa: E402

CASES = {c["id"]: c for c in answer_cases.CASES}
# The everyday tools the audit found two steps away: now one.
ONE_STEP = {"r12": "get_selected_text", "r13": "calendar_events", "r14": "create_reminder", "r15": "find_files",
            "w01": "web_goal", "w02": "browser", "w03": "browser", "w04": "web_goal"}
WRONG_HOW_TO = {"videos", "documents and PDFs", "screen recording", "odds and ends"}


def test_twenty_five_requests_and_the_web_ones_merge_with_the_routing_set():
    assert sum(i.startswith("r") for i in CASES) == 25 and sum(i.startswith("w") for i in CASES) == 4
    others = {c["id"] for c in routing_eval.CASES + routing_eval.FRESH + routing_eval.FRESH2}
    assert not others & set(CASES)


def test_every_expected_move_is_a_real_tool():
    known = {d.name for t in registry.tools() for d in t.function_declarations or []}
    known |= {"talk", "ask", "find_tools", "operate", "operate:start", "operate:change", "operate:status"}
    for case in CASES.values():
        assert case["ok"] and set(case["ok"]) <= known, (case["id"], set(case["ok"]) - known)


@pytest.mark.parametrize("cid,tool", sorted(ONE_STEP.items()))
def test_the_everyday_hidden_tool_is_named_in_the_prompt(cid, tool):
    assert tool in CASES[cid]["ok"] and f"{tool}(" in diet.prompt_line()


@pytest.mark.parametrize("cid", ["r01", "r02", "r09", "r10", "r12", "r18", "r19", "r22", "r23"])
def test_the_words_hand_over_no_other_jobs_instructions(cid):
    diet.live_tools(registry.tools())
    picked = {diet.FAMILIES[g].get("label") for g in router.by_words(CASES[cid]["say"])}
    assert not picked & WRONG_HOW_TO, (cid, picked)


@pytest.mark.parametrize("cid", ["w01", "w02", "w03", "w04"])
def test_web_requests_get_the_web_group_first(cid):
    diet.live_tools(registry.tools())
    assert diet.FAMILIES[router.by_words(CASES[cid]["say"])[0]]["label"] == "web, browser and websites"
