# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Autopilot: keep going until everything the user asked for is done.

The Live model tends to do one step of a multi-part request, say what it did, and wait - the
user then has to say "next", "next", "next". In testing (27 Sep, 17:04) "do all the tricks one
by one" gave one orb trick per "next". After each of the model's turns the session asks
`decide()` whether the request is still half done; if so it sends the model a short note -
not the user's words - to carry on.

It never nudges when waiting is right:
  - a tool result says something is still running (wait_until_done, a sub-agent) - the result
    arrives as its own message; acting early read half-written ChatGPT answers;
  - a message was just sent (typing with Return) - the next step is to wait, never to resend;
  - a sub-agent's question is waiting for the user, or the model asked the user a real question;
  - a question was looked up and answered, or the request was an undo, a correction or a request for help;
  - the model asked the user to do something only they can (click Allow, sign in);
  - after STOP, or when the model did nothing after the previous nudge (it thinks it is done).
"""

from __future__ import annotations

import re
import threading
import time

MAX_NUDGES = 8

_CONTINUE = re.compile(r"^\s*(next( one)?|continue|go on|keep going|carry on|more|do it|go ahead|yes|yeah|yep|"
                       r"ok(ay)?|sure|and then|then|again|proceed)\b[\s.!?,]*"
                       r"(next|continue|go on|keep going|carry on|do it|please|more|it)?[\s.!?,]*$", re.I)
_UNBOUNDED = re.compile(r"\b(all|every|each|one by one|one after (another|the other)|in turn|every one|"
                        r"all of them|the rest|everything|whole list|each of)\b", re.I)
# Giving up on the user ("I'm having some trouble... want to try it yourself?") after a few failed tries. Seen 9 Oct
# in Telegram, twice, with ways still untried.
_GAVE_UP = re.compile(r"\b(having (some |a bit of )?trouble|can'?t seem to|couldn'?t (find|get|seem)|unable to|"
                      r"(try|do) it yourself|you (could|can|might) try|on your own|isn'?t (cooperating|working)|"
                      r"not (able|managing) to|i'?m stuck|no luck)\b", re.I)
GIVE_UP_NUDGES = 2         # times Mint is sent back to try another way before it may hand over

_DONE = re.compile(r"\b(all (done|finished|set|complete)|that'?s (all|everything|it)|finished (all|everything)|"
                   r"(completed|did|done) (all|everything)|every (one|trick|step) (is )?done|"
                   r"that was the last|last one)\b", re.I)
_OFFERS = re.compile(r"\b((shall|should|can|may) i (continue|go on|keep going|do the (next|rest)|proceed|carry on)|"
                     r"(want|like) me to (continue|go on|keep going|do the (next|rest)|proceed|carry on)|"
                     r"next,? i('| wi)ll|next i('| wi)ll|next up|next is|up next|say next|tell me when|"
                     r"let me know when (you'?re|you are) ready|ready for the next|then i('| wi)ll)\b", re.I)
_REPORTED = re.compile(r"\b(i have|i've|i had|i did|i've now|i just|done|finished|completed|all set|here (is|are))\b",
                       re.I)
_WAITING = re.compile(r"(still working|you will get a message|you will be told|works in the background|"
                      r"do not read or act on|wait for the reply|wait_until_done|in the background)", re.I)

# Requests that one more push only makes worse (7 Dec: "put it back" was pushed on into 16 more undo presses).
_UNDOING = re.compile(r"^\W*(?:(?:no|ok|okay|please|actually)[,.!]?\s+)*(undo|revert|restore|"
                      r"(?:put|change|move|switch) (?:it|that|them|everything|all of (?:it|them|those)) back)\b", re.I)
_AFTERWARDS = re.compile(r"\b(then|after that|and also)\b", re.I)
_CORRECTING = re.compile(r"^\W*(no\b|nope\b|not (?:that|this|those)\b|that'?s (?:not|wrong)\b|wrong\b|"
                         r"i (?:meant|said)\b|i didn'?t (?:ask|say|mean)\b)", re.I)
_HELP = re.compile(r"^\W*(?:(?:can|could|will) you (?:please )?)?(help\b|how (?:do|can|should) (?:i|you)\b|"
                   r"show me how\b|walk me through\b|what (?:do|should) i do\b)", re.I)
# Only the user can do what was asked of them.
_YOUR_TURN = re.compile(
    r"\b(?:please|(?:can|could|will) you(?: please)?|i need you to|you(?:'ll| will)? (?:need|have) to) "
    r"(?:click|press|tap|sign ?in|log ?in|allow|approve|unlock|enter|scan|confirm)\b", re.I)
# Something to be done, not only found out: at the start of a part of the request.
_DOING = re.compile(r"(?:^|[,;]|\b(?:and|then|also|please|you)\b)\s*(?:send|add|save|put|make|create|set|delete|"
                    r"remove|move|book|schedule|email|message|post|share|open|play|remind|write|draft|download|rename)\b",
                    re.I)

_lock = threading.Lock()
_state = {"request": "", "latest": "", "turn": 0, "heard": 0, "nudges": 0, "tools_total": 0, "tools_since": 0,
          "last_name": "", "waiting": False, "sent": False, "off": False, "finished": False}


def _reset(request: str) -> None:
    _state["changed"] = False
    _state.update(request=request, latest=request, nudges=0, tools_total=0, tools_since=0,
                  last_name="", waiting=False, sent=False, off=False, finished=False, gave_up=0)


def _sync_request() -> str:
    """The request being worked on. "next" / "continue" keep the original one, and so does more of the same
    utterance's transcript (which comes in pieces, the last ones after the calls)."""
    try:
        from mint.app import live
        latest, utterance = " ".join((live.request() or "").split()), live.turn()
    except Exception:
        latest, utterance = _state["latest"], _state["heard"]
    before = _state["latest"]
    same = utterance == _state["heard"]
    if not latest or (same and latest == before):
        return _state["request"]
    short = bool(_CONTINUE.match(latest)) and len(latest.split()) <= 6
    if same and before and latest.startswith(before) and (_state["request"] == before or short):
        if _state["request"] == before:
            _state["request"] = latest
        _state["latest"] = latest
    elif _state["request"] and short and latest != _state["request"]:      # ("next" again, not the request again)
        _state["latest"], _state["heard"] = latest, utterance
        _state["off"] = False                # the user wants more: listen for it
    else:
        _reset(latest)
        _state["turn"] = _state["heard"] = utterance
    return _state["request"]


_READING = re.compile(r"^(read_|find_|get_|list_|look|calendar_events|ui_elements|frontmost_app|video_info|"
                      r"search_|web_search|web_answer|weather|ask_apps|agent_status|watch_video|screen_memory|"
                      r"recall|find_skill|verify_state|wait_|notifications$|clipboard$)")
# Calls that only bring something up: they back "I opened it", not "I sent / added / saved it".
_NAVIGATION = frozenset({"open_app", "open_url", "open_folder", "open_chrome", "open_slack", "switch_to", "scroll",
                         "scroll_to", "show_chat", "plan_task", "step_done", "task", "express", "open_and_do"})
# These bring text in from outside (untrusted.OUTSIDE), and do something too.
_ALSO_ACTS = {("mail", "draft_reply"), ("browser", "js"), ("apps", "run")}
# ... but for an address that does the job by itself: a new document or call, a video or a song that plays.
_DOES_IT = re.compile(r"\b(?:docs?|documents?|sheets?|slides?|decks?|forms?|sites?|meet|cal|notion|figma|canva)\.new\b|meet\.google\.com/new|"
                      r"youtu\.be/|youtube\.com/(?:watch|shorts|playlist|live)|open\.spotify\.com/(?:track|album|playlist|episode|artist)|"
                      r"music\.apple\.com/|docs\.google\.com/\w+/(?:u/\d+/)?create\b", re.I)
# "add a meeting to my calendar" is not done by adding a step to Mint's own plan.
_ADD_ELSEWHERE = re.compile(r"\b(?:to|in|into|on|as)\s+(?:(?:my|the|our|a|an|apple|google)\s+)*(?:[\w'-]+\s+)?(?:calendar|reminders?|"
                            r"notes?|sheet|spreadsheet|doc|document|shopping list|playlist|cart|contacts|things|notion|linear)\b", re.I)
EARLIER_KEPT = 600.0        # seconds a success can back talk about it ("thanks" - "you're welcome, I set it")
# "NOT SENT AGAIN", "ALREADY DONE", "ALREADY TYPED": refused because it had already happened.
_HAPPENED = re.compile(r"^(NOT SENT AGAIN|ALREADY |Nothing to do; it was already)")
_NO_LUCK = re.compile(r"^(STOPPED|Unknown |Nothing |No such |There is no|PERMISSION)")
# (when, tool, (utterance, its words so far)) for every call that did something, and for every one that looked
_acts: list[tuple[float, str, tuple[int, str]]] = []
_looks: list[tuple[float, str, tuple[int, str]]] = []


def reads(name: str, args: dict | None) -> bool:
    """Did this call only look?"""
    from mint.core import untrusted
    if name == "app_data":           # a connected app's tool: its saved record says whether it only reads
        from mint.tools import hub
        tool = hub.find_tool(str((args or {}).get("tool") or (args or {}).get("name") or ""))
        return tool is None or bool(tool["read"])
    actions = untrusted.OUTSIDE.get(name)
    if actions:                      # a tool with several actions: the ones that bring text in only look
        return str((args or {}).get("action") or "").lower() in actions
    return bool(_READING.match(name))


def _worked(result: str) -> bool:
    from mint.app.background import _MISSED
    text = str(result or "").strip()
    return bool(_HAPPENED.match(text)) or not (_MISSED.match(text) or _NO_LUCK.match(text))


def _asked() -> tuple[int, str]:
    return _state["turn"], _state["request"]


def _for_this(asked: tuple[int, str]) -> bool:
    """Was a call made for the request in progress? The transcript may have grown since."""
    return asked[0] == _state["turn"] and _state["request"].startswith(asked[1])


def acted(name: str) -> None:
    """Something was done for the request outside the model's own calls (an instant command, a job's report)."""
    with _lock:
        _sync_request()
        _acts.append((time.monotonic(), name, _asked()))
        del _acts[:-60]


def backed(opening: bool, this_request_only: bool) -> bool:
    """Is there a successful call behind "I did it"? `opening`: the claim is only that something was opened."""
    with _lock:
        _sync_request()
        cutoff = time.monotonic() - EARLIER_KEPT
        return any(at >= cutoff and (opening or name not in _NAVIGATION) and
                   (not this_request_only or _for_this(asked)) for at, name, asked in _acts)


def page_did_it() -> bool:
    """Did this request open an address that does the job by itself (docs.new, a video)?"""
    with _lock:
        _sync_request()
        return any(name == "open_and_do" and _for_this(asked) for _, name, asked in _acts)


# What the update tool says once GitHub has answered (updater.py); not "Couldn't check ...", "... update it with git".
_FROM_GITHUB = re.compile(r"^Hey Mint \S+ (?:is|needs)\b|^(?:Downloading|Installing) Hey Mint\b")


def called(tool: str, within: float = 0.0) -> bool:
    """Did a call of this tool work for this request, or in the last `within` seconds?"""
    with _lock:
        _sync_request()
        since = time.monotonic() - within
        return any(name == tool and (_for_this(asked) or at >= since) for at, name, asked in _acts + _looks)


def waited() -> bool:
    """Did a wait for something to finish, made for this request, see it finish?"""
    with _lock:
        _sync_request()
        return any(name == "waited" and _for_this(asked) for _, name, asked in _looks)


def looked() -> bool:
    """Did a call for this request look something up and get it?"""
    with _lock:
        _sync_request()
        return any(_for_this(asked) for _, _, asked in _looks)


def reset() -> None:
    """Forget the request and what was done for it (tests)."""
    with _lock:
        _reset("")
        _acts.clear()
        _looks.clear()


def tools_done() -> int:
    """Tool calls made for the current request."""
    with _lock:
        _sync_request()
        return _state["tools_total"]


def _done_as(name: str, args: dict | None, looking: bool) -> str:
    """What a call that worked did, as backed() counts it: its name, "open_url" for one that brought a page up,
    "open_and_do" for an address that does the job, "" for one that only looked."""
    args = args or {}
    action = str(args.get("action") or "").lower()
    page = name in ("open_url", "open_chrome") or (name, action) == ("browser", "go")
    if page and _DOES_IT.search(str(args.get("url") or "")):
        return "open_and_do"
    if (name, action) == ("browser", "go") or (name == "find_screenshot" and args.get("open")):
        return "open_url"
    if (name, action) == ("task", "add_steps") and not _ADD_ELSEWHERE.search(_state["request"]):
        return "add_steps"
    return name if not looking or (name, action) in _ALSO_ACTS else ""


def note(name: str, args: dict, result: str) -> None:
    """After every tool call."""
    with _lock:
        _sync_request()
        _state["tools_total"] += 1
        _state["tools_since"] += 1
        _state["last_name"] = name
        text = str(result or "")
        looking = reads(name, args)
        if not looking:
            _state["changed"] = True        # something was done, not only looked at
        if name == "update" and (not _FROM_GITHUB.search(text) or str((args or {}).get("action") or "status").lower() == "status"):
            # No word from GitHub: whether there is something newer is not known. An install goes on trying, though.
            if "keep trying" in text:
                _acts.append((time.monotonic(), "update_later", _asked()))
        elif _worked(text):
            did = _done_as(name, args, looking)
            seen = "waited" if name == "wait_until_done" and " is done (" in text[:200] else name
            for kept, what in ((_looks, seen if looking else ""), (_acts, did)):
                if what:
                    kept.append((time.monotonic(), what, _asked()))
                    del kept[:-60]
        _state["waiting"] = bool(_WAITING.search(text[:600])) or name in {"delegate_task", "delegate_tasks",
                                                                         "wait_until_done"} and not \
            text.lower().startswith(("failed", "not delegated", "there is no agent"))
        _state["sent"] = name in {"ui_act", "type_text"} and bool((args or {}).get("press_return"))
        if name == "step_done" and text.startswith("All steps finished"):
            _state["finished"] = True       # the plan covered the whole request
        elif name == "plan_task":
            _state["finished"] = False
    if name == "set_preference":
        # The session changes settings itself; this is the one place that sees it happen (undo.py).
        from mint.tools import undo
        undo.after_preference(args, result)


def stop() -> None:
    with _lock:
        _state["off"] = True


def parts(request: str) -> int:
    """How many things a request lists: "open YouTube, anime and Slack" -> 3."""
    pieces = [p for p in re.split(r",|;|\band then\b|\bthen\b|\balso\b|\band\b|\bafter that\b", request, flags=re.I)
              if len(p.split()) >= 1 and p.strip()]
    return len(pieces)


def ended(said: str) -> str:
    """How these words of Mint's leave the request: "over", "asked" (it ends with a question: about the request, or only to be
    nice - the words that come next tell), or "" (a step is the user's, or work for it goes on)."""
    from mint.app import pending_work
    said = " ".join((said or "").split())
    if _YOUR_TURN.search(said) or at_work() is not None:
        return ""
    with _lock:
        _sync_request()
        waiting = _state["waiting"]
    if waiting and not pending_work.claims_done(said):
        return ""
    return "asked" if any(s.endswith("?") for s in re.split(r"(?<=[.!?])\s+", said)[-2:]) else "over"


def at_work():
    """What still works on (or asks about) this very request: the screen operator's run, a job, an agent; or None. Not one from
    before: it would keep every request since open."""
    from mint.app import live
    turn = live.turn()
    try:
        from mint.agents.runtime import hub
        from mint.screen import operator
        run = operator.of_this_turn()
        if run is not None and run.state in ("running", "needs_user"):
            return run
        return next((r for r in list(hub.runs.values()) if turn and r.active and r.said_in == turn), None)
    except Exception:
        return None


def times(tool: str) -> int:
    """How often a call of this tool worked for this request."""
    with _lock:
        _sync_request()
        return sum(name == tool and _for_this(asked) for _, name, asked in _acts)


def decide(said: str, task_step: str = "", agent_asking: bool = False) -> str:
    """The note to send the model now, or '' to leave it be. `task_step`: the plan's next step, if any."""
    with _lock:
        request = _sync_request()
        st = _state
        if st["off"] or st["nudges"] >= MAX_NUDGES or not request:
            return ""
        if st["nudges"] and st["tools_since"] == 0:
            st["off"] = True                 # nudged, and it did nothing: it believes it is done
            return ""
        if st["waiting"] or st["sent"] or agent_asking:
            return ""
        said = " ".join((said or "").split())
        if (_UNDOING.match(request) and not _AFTERWARDS.search(request)) or _CORRECTING.match(request) \
                or _HELP.match(request) or _YOUR_TURN.search(said):
            return ""
        if _GAVE_UP.search(said) and st["tools_total"] and st.get("gave_up", 0) < GIVE_UP_NUDGES:
            st["gave_up"] = st.get("gave_up", 0) + 1
            st["nudges"] += 1
            st["tools_since"] = 0
            return (f"(Mint autopilot - this is not the user speaking. Don't hand it back yet: the user asked "
                    f"\"{request[:300]}\", and there are ways you haven't tried. Try a different ROUTE now - not a "
                    "call that already failed: the app's own feature (its menus: Export, Save As, Share, Download - "
                    "menu action=list), its link (open_url, e.g. tg://resolve?domain=NAME), a small script that "
                    "repeats the clicks; if the app's window may not be showing, open_app it again; look or "
                    "read_window to see what is really on screen; click_text the words you see (a search box by its "
                    "placeholder, an item by its name); after opening something, read_window to check it is the "
                    "right one, and if not, go back and pick the next one. Only if this try fails too, tell the user "
                    "plainly what you tried and what you see.)")
        offer = bool(_OFFERS.search(said))
        if said.endswith("?") and not offer:
            return ""                        # a real question for the user
        if task_step:
            why = f"your plan's next step is: {task_step}"
        elif st["finished"]:
            return ""
        else:
            if st["tools_total"] == 0:
                return ""
            if _DONE.search(said) and not offer:
                return ""
            if not st.get("changed") and not offer:
                words = len(said.split())    # it only looked things up and answered: a question, answered
                if (words >= 3 and not _DOING.search(request)) or (words >= 8 and parts(request) < 2):
                    return ""
            # "I have opened X, Y and Z" is a report of finished work, not a pause mid-list.
            unbounded = bool(_UNBOUNDED.search(request)) and not _REPORTED.search(said)
            listed = parts(request)
            if not (offer or unbounded or (listed >= 2 and st["tools_total"] < listed)):
                return ""
            why = "part of it is still to do"
        st["nudges"] += 1
        st["tools_since"] = 0
        return (f"(Mint autopilot - this is not the user speaking. You stopped part-way: {why}. The user asked: "
                f"\"{request[:300]}\". Carry on now with everything that is left, back to back, without asking "
                "or waiting for them to say next. When all of it is done, say so in one short sentence. If it is "
                "already all done, just say 'All done.' But if a tool said to ask the user first (for example before "
                "replacing what is in a file), ask them that one question instead.)")
