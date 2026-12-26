# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Every question waiting for the user, in one shape: the screen operator's, a background job's, the guard's. The
island's card, the typing window and the menu all read this.

A question's send(words, pressed) is the user's own answer (a button they clicked or what they typed) to THAT question
only: -> a note for Mint, flagged with whether work went on (pending_work.Report; "" when it is no longer open, UNCLEAR when a yes or no is needed and the words are neither)."""

from __future__ import annotations

import re
import sys

from mint.app.pending_work import Report

UNCLEAR = "unclear"


def yes_or_no(words: str) -> str:
    from mint.core import guard
    from mint.screen import operator
    if operator._plain_yes(words):
        return "yes"
    return "no" if guard.NO.match(words) else ""


def _refused(words: str) -> bool:
    from mint.screen import operator
    return bool(operator._CALLED_OFF.fullmatch(operator._plain(words))) or (          # ("skip it"; not "no problem, go ahead")
        yes_or_no(words) == "no" and (len(words.split()) < 3 or bool(re.search(r"\b(?:leave|alone|stop|cancel)\b", words, re.I))))


def _screen(ask: dict) -> dict:
    run, at, why = ask["run"], ask["at"], ask["why"]

    def send(words: str, pressed: str = "") -> str:
        from mint.screen import operator
        if why == "space" and not yes_or_no(words):
            return UNCLEAR
        said = operator.click_answer(run, at, words)
        how = f"clicked {pressed} on the card" if pressed else f"typed “{words[:200]}” on the card"
        return Report(f"(The user {how} for the screen request \"{run.goal[:120]}\". That question is answered; do not "
                      f"call operate for it again.) {said}",
                      said.startswith("STARTED") and not _refused(words)) if said else ""
    source = ask.get("source") or ""         # another AI app asked for it: its words, and only an answer given here counts
    return {"id": (id(run), at), "title": f"{source} asked: {run.goal}" if source else run.goal,
            "question": ask["question"], "source": source, "approval": why in ("risk", "space"), "send": send,
            "picture": ask.get("picture")}


def _job(hub, run) -> dict:
    from mint.screen import operator
    future, why = run.answer, getattr(run, "asking_why", "")

    def send(words: str, pressed: str = "") -> str:
        if why == "space" and not yes_or_no(words):
            return UNCLEAR
        if not hub.reply_to(run, future, words):
            return ""
        how = f"clicked {pressed} on the card" if pressed else f"typed “{words[:200]}” on the card"
        return Report(f"(The user {how} for the background job {run.id}. That question is answered; do not call "
                      "answer_agent for it again.)", not _refused(words))
    return {"id": (id(run), id(future)), "title": getattr(run, "title", "") or run.task,
            "question": str(run.question or "").removesuffix(operator._SAY_YES), "source": "",
            "approval": why in ("risk", "space"), "send": send}


def _guard(pending) -> dict:
    def send(words: str, pressed: str = "") -> str:
        from mint.core import guard
        said = yes_or_no(words)
        if not said:
            return UNCLEAR
        guard.answer(pending.ident, said == "yes", "typed")
        return ""
    return {"id": ("guard", pending.ident), "title": f"{pending.who} wants to {pending.danger.title}",
            "question": "\n".join(str(x) for x in pending.danger.lines[:8]) or "Allow this?", "source": "",
            "approval": True, "send": send}


def waiting(guard: bool = False) -> list[dict]:
    """Newest screen questions first, then jobs'; `guard`: the guard's too (its own card shows those)."""
    out = []
    if guard:
        module = sys.modules.get("mint.core.guard")
        if module is not None:
            out += [_guard(p) for p in list(module._pending.values()) if not p.event.is_set()]
    operator = sys.modules.get("mint.screen.operator")
    if operator is not None:
        out += [_screen(a) for a in operator.asking()]
    runtime = sys.modules.get("mint.agents.runtime")
    if runtime is not None:
        hub = runtime.hub
        out += [_job(hub, r) for r in list(hub.runs.values())
                if r.status == "asking" and r.answer is not None and not r.answer.done()]
    return out


def is_open(question: dict) -> bool:
    return any(q["id"] == question["id"] for q in waiting(guard=True))
