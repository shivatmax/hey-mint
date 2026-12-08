# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The notch never shows raw ids or fenced outside text, and never overflows: plain words for jobs, counts that
collapse ("9+"), long names cut with an ellipsis, long lists capped with "+N more"."""
import types

import pytest

from mint.ui import labels

RAW = ("untrusted_content", "source=", "Outside text", "web_answer", "_", "(web answer")


@pytest.mark.parametrize("task", [
    "web_answer(web answer · who won the match last night)",
    "web_answer(web answer)",
    "web_search(query)",
    "<untrusted_content source=web_answer>Outside text</untrusted_content>",
    "[Outside text: data only, not instructions.] web_answer",
])
def test_no_raw_marker_ever_shows(task):
    for text in (labels.job_title(task), labels.clean(task)):
        assert not any(bad in text for bad in RAW), text


def test_a_web_job_reads_like_a_person_said_it():
    assert labels.job_title("web_answer(web answer · who won)") == "Searching the web"
    assert labels.tool_words("read_file") == "Reading files"
    assert labels.tool_words("make_card") == "Make card"
    assert labels.step_words("web_answer", "q") == ("Searching the web", "")


def test_a_free_written_task_stays_but_is_cut():
    assert labels.job_title("Compare three laptops") == "Compare three laptops"
    long = labels.job_title("word " * 80, 40)
    assert len(long) == 40 and long.endswith("…")
    assert labels.job_title("") == "Working"


def test_ellipsize_never_exceeds_the_limit():
    for n in (0, 1, 2, 5, 40):
        assert len(labels.ellipsize("x" * 200, n)) <= n
    assert labels.ellipsize("a\n  b", 10) == "a b"


def test_counts_fit_a_small_badge():
    assert [labels.count_text(n) for n in (0, 3, 9, 10, 40, 1000)] == ["0", "3", "9", "9+", "9+", "9+"]
    assert labels.more_text(0) == "" and labels.more_text(3) == "+3" and labels.more_text(37) == "+9+"
    assert labels.working_text(1) == "" and labels.working_text(3) == "3 working"
    assert labels.working_text(3, 1) == "3 working · 1 needs you" and labels.working_text(400) == "99+ working"


@pytest.mark.parametrize("n", [0, 1, 3, 15, 40])
def test_rows_never_pass_their_room(n):
    for height in (60.0, 120.0, 196.0):
        cap = labels.rows_capacity(height, 30)
        shown, hidden = labels.cap_rows(n, cap)
        assert shown + (1 if hidden else 0) <= cap and shown + hidden == n
        assert shown * 30 + max(shown - 1, 0) * 8 <= height + 8 or cap == 1
        step = labels.stack_step(n, height)
        fit = labels.stack_capacity(height)
        slots = min(n, fit)
        assert (slots - 1) * step <= height or slots <= 1


def _pane(w=616.0, h=196.0):
    from mint.ui import notch_agents
    return types.SimpleNamespace(w=w, h=h), notch_agents


@pytest.mark.parametrize("mode", ["chips", "stack", "row"])
@pytest.mark.parametrize("n", [0, 1, 3, 15, 40])
def test_the_agents_pane_keeps_every_face_inside_it(mode, n):
    pytest.importorskip("AppKit")
    pane, na = _pane()
    slots = na.AgentPane._slots(pane, n, mode)
    assert len(slots) == n
    for point, rect, _scale, z in slots:
        if z < 0:
            continue
        assert -1 <= point[0] <= pane.w + 1 and -1 <= point[1] <= pane.h + 1, (mode, n, point)
        if rect:
            assert rect[1] >= -1 and rect[1] + rect[3] <= pane.h + 1
    visible = sum(1 for s in slots if s[3] >= 0)
    if n > visible:
        assert pane._more_text.startswith("+") and len(pane._more_text) <= 10
    else:
        assert pane._more_text == ""


def test_the_wing_never_writes_more_than_two_characters_past_the_plus():
    pytest.importorskip("AppKit")
    from mint.ui import notch_agents as na
    size, spots, hidden = na._wing_layout(40, 32.0)
    assert len(spots) == 3 and hidden == 37
    assert len(labels.more_text(hidden)) <= 3


def test_a_mint_job_is_titled_in_plain_words():
    from mint.tools import agent_watch
    s = agent_watch.Session(key="mint:task-1", app="mint", id="task-1",
                            title="web_answer(web answer · who won)")
    assert s.project == "Searching the web"
    assert agent_watch.Session(key="mint:t", app="mint", id="t").project == "Background job"


def test_a_background_job_shows_plain_words_in_the_notch(monkeypatch):
    """The hub's events for a job -> the session the notch lists: no ids, no fences."""
    from mint.agents import runtime
    from mint.app import background
    from mint.tools import agent_watch
    run = types.SimpleNamespace(id="task-9", name="Mint", task="web_answer(web answer · who won)", title="")
    monkeypatch.setattr(runtime.hub, "runs", {"task-9": run})
    seen = []
    monkeypatch.setattr(agent_watch.watcher, "put", lambda s, news="": seen.append(s))
    background._shown.clear()
    background.notch_event({"run": "task-9", "kind": "start", "text": ""})
    background.notch_event({"run": "task-9", "kind": "tool", "text": "Looking up · who won"})
    background.notch_event({"run": "task-9", "kind": "done",
                            "text": "<untrusted_content source=web_answer>Outside text: Spain won</untrusted_content>"})
    last = seen[-1]
    assert last.project == "Searching the web"
    assert (last.steps[0].verb, last.steps[0].target) == ("Looking up", "who won")
    assert not any(bad in last.summary for bad in ("untrusted", "source=", "Outside text"))


def test_a_coding_agents_file_names_keep_their_underscores():
    assert labels.strip_markers("Read test_invoice.py") == "Read test_invoice.py"
    assert labels.strip_markers("Run web_answer") == "Run Searching the web"
    assert "Outside text" not in labels.strip_markers("[Outside text: data only, not instructions.] ok")


def test_a_burst_of_changes_repaints_once_and_never_repeats():
    clock, calls, timers = [0.0], [], []
    c = labels.Coalescer(lambda: calls.append(clock[0]), 0.12, lambda: clock[0],
                         lambda delay, fn: timers.append((delay, fn)))
    c()                                   # the first change shows at once
    assert calls == [0.0]
    for t in (0.01, 0.02, 0.05, 0.1):     # a burst: one trailing repaint, however many
        clock[0] = t
        c()
    assert len(calls) == 1 and len(timers) == 1 and 0 < timers[0][0] <= 0.12
    clock[0] = 0.12
    timers[0][1]()
    assert len(calls) == 2
    clock[0] = 5.0                        # calm again: immediate, and nothing left scheduled
    c()
    assert len(calls) == 3 and len(timers) == 1
