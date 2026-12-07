# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Honest "done": nothing is called finished while it is still running.

7 Dec, 02:26-02:30: the voice model said "Done, Boss! Everything back" and later "All done." right after starting
the screen operator, 40 s before the operator's real answer ("Finder keeps snapping the icons back..."). Both
claims were false. Three layers now:

1. a tool that only STARTS work says so (`started()`: "STARTED, not finished"), and carries no word of completion;
2. the spoken outcome comes only from the finish message the operator / job pushes to the model (`finish_message`);
3. if the model claims completion while work is still running anyway (`correction()`), Mint tells it at once, so it
   corrects itself out loud instead of leaving the false "done" standing.
"""

from __future__ import annotations

import re

STOPPED_SAY = "Stopped by you."

# A claim that something is finished/undone/put back. Questions and plans ("shall I...", "I'll tell you when it's
# done") are not claims.
_CLAIM = re.compile(
    r"\b(all done|done|it'?s done|that'?s done|finished|completed|all set|all sorted|sorted|"
    r"everything(?:'s| is)? (?:back|restored|done|in place|where it was)|(?:put|placed|moved|set) (?:it|them|everything) "
    r"back|back (?:where|as) (?:it|they) (?:was|were)|restored|i(?:'ve| have) (?:moved|put|arranged|organi[sz]ed|"
    r"tidied|cleaned|done))\b", re.I)
_FUTURE = re.compile(r"\b(when|once|as soon as|after|until|will be|i'?ll|i will|let you know|not done|not finished|"
                     r"isn'?t done|still|working on|on it|in progress|shall i|should i|want me)\b", re.I)


def claims_done(said: str) -> bool:
    """Does what Mint said claim that something is finished?"""
    text = " ".join(str(said or "").split())
    if not text:
        return False
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if _CLAIM.search(sentence) and not _FUTURE.search(sentence) and "?" not in sentence:
            return True
    return False


def started(what: str, how: str = "") -> str:
    """The tool result for work that has begun and is NOT finished. It carries no word of completion."""
    return (f"STARTED, not finished: {what}. Say in a few words that you're on it - nothing more. Do NOT say it is "
            "done, finished or put back: you will be told the real outcome when it ends, and that message is the "
            "only thing to say as the result." + (f" {how}" if how else ""))


def finish_message(goal: str, outcome: str, state: str, extra: str = "") -> str:
    """What the operator / a job pushes to the model when it ends: the one place the outcome is worded."""
    label = {"done": "FINISHED", "failed": "FAILED", "needs_user": "NEEDS THE USER", "stopped": "STOPPED"}.get(
        state, "ENDED")
    return (f"({label}: Mint's screen operator, about the user's request \"{goal[:120]}\".) {outcome}{extra} "
            "Tell the user this outcome briefly, as it is; if it says it could not do something, say that.")


def running(jobs: bool = True) -> list[str]:
    """What is running right now and has not reported: the screen operator, and (jobs=True) background jobs and
    detached calls."""
    out: list[str] = []
    try:
        from mint.screen import operator
        snap = operator.snapshot()
        run = getattr(operator, "_run", None)
        stopping = run is not None and run.stop_flag.is_set()          # the user said stop: not "still running"
        if snap and not stopping:
            out.append(f"the screen operator (\"{snap.get('title', '')}\")")
    except Exception:
        pass
    try:
        if not jobs:
            return out
        from mint.agents.runtime import hub
        for run in list(hub.runs.values()):
            if run.active and run.agent.get("runner") in ("mint", "detached"):
                out.append(f"{run.id} ({str(run.title or run.task)[:50]})")
    except Exception:
        pass
    return out


def correction(said: str, work: list[str] | None = None, jobs: bool = False) -> str:
    """A note for the model when it claimed completion while `work` is not finished, else "". The screen operator
    always counts; other jobs only when this turn started one (jobs=True): a true "done" for a quick file move must
    not be retracted just because an unrelated research job runs."""
    work = running(jobs) if work is None else work
    if not work or not claims_done(said):
        return ""
    return ("(Mint note - not the user: you just said it was done, but " + ", ".join(work[:3]) + " is still "
            "running and has NOT finished, so that was not true. Say right away, in one short sentence, that you "
            "got ahead of yourself and it is still in progress. Say the real result only when you are told it.)")


# A read that takes a while: the model is told at once to say one line, instead of sitting silent for 20 s.
SLOW = {"ask_apps": 20, "web_answer": 15}


def slow_line(name: str, args: dict) -> str:
    """The short line to say while a long read runs ("Reading Slack, about 20 seconds"), or ""."""
    seconds = SLOW.get(name)
    if not seconds or str(args.get("action") or "ask").lower() in ("show_again", "relearn"):
        return ""
    apps = " and ".join(a.strip() for a in str(args.get("apps") or "").split(",") if a.strip()) or "your apps"
    what = "the web" if name == "web_answer" else apps
    return f"Reading {what}, about {seconds} seconds"


def slow_note(line: str) -> str:
    return (f"(Mint note - not the user: a read has started. Say exactly one short line now, like \"{line}.\" It "
            "is NOT finished: do not say what it found, or that it is done, until its result arrives.)")
