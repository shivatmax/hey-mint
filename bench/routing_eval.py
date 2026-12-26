# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Does the voice model pick the right FIRST move for a request?

Real voice model, the app's own system instruction and tool declarations (operator_enabled on), requests sent as
text, and NO tool is ever run: the first call is read and the session closed (several-requests cases answer each
call with a canned result until the turn ends). Work already in progress is seeded as history: the earlier request,
the call and the result the app would have answered.

    python bench/routing_eval.py                                   # this checkout
    python bench/routing_eval.py --old /tmp/x/checkout             # and another version, side by side
    python bench/routing_eval.py --patch wording.json              # and this checkout with [[old, new], ...] replaced
    python bench/routing_eval.py --set fresh                       # the held-out cases

The instruction is built with nothing personal in it: see personal_sections() for what is emptied.
Needs GEMINI_API_KEY (environment, this checkout's .env or the installed app's). Keys are never printed.
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_ENV = Path.home() / "Library" / "Application Support" / "Hey Mint" / ".env"
STRIPPED = ("about the user, name, personality, accounts, Slack workspaces, aliases, routines, standing "
            "instructions, speaking style and language; remembered notes and memory core; the recent conversation; "
            "heard words; paused tasks, cut-off jobs and habit offers; connected apps and own connectors; the Claude/"
            "ChatGPT brain note; permissions pinned to all allowed; the app map check")


# --- the session settings, exactly as the app builds them ---------------------------------------------------------

def personal_sections() -> None:
    """Empty every source of this Mac's or this user's text before the instruction is built."""
    from mint.agents import claude_plan, codex_plan
    from mint.app import session, tasks
    from mint.core import custom, permit
    from mint.knowledge import conversation
    from mint.knowledge import memory as membank
    from mint.tools import app_library, app_map, automations, connector_maker, extra, hub
    from mint.voice import vocab

    custom.get = lambda: {}
    custom.routines = lambda: {}
    conversation.memory.summary = lambda *a, **k: ""
    membank.core_text = lambda *a, **k: ""
    extra.recent_conversation = lambda *a, **k: ""
    vocab.terms = lambda *a, **k: []
    vocab.prompt_text = lambda *a, **k: ""
    tasks.prompt_text = lambda *a, **k: ""
    try:
        from mint.app import job_store
        job_store.prompt_text = lambda *a, **k: ""
    except ImportError:
        pass
    app_library.prompt_text = lambda *a, **k: ""
    hub.prompt_line = lambda *a, **k: ""
    connector_maker.prompt_addendum = lambda *a, **k: ""
    automations.habit_note = lambda *a, **k: ""
    app_map.check_later = lambda *a, **k: None
    claude_plan.voice_note = codex_plan.voice_note = lambda *a, **k: ""
    note = permit.prompt_note
    permit.prompt_note = lambda statuses=None: note(dict.fromkeys(permit._KNOWN, "allowed"))
    session._carry_over = ""


def dump_config(repo: str, out: str) -> None:
    """Runs in its own process (one version of `mint` per process), with an empty HOME."""
    sys.path.insert(0, repo)
    from mint.core import config, prefs
    prefs.PATH = Path(os.environ["HOME"]) / "settings.json"
    prefs.PATH.write_text(json.dumps({"operator_enabled": True}))
    personal_sections()
    from mint.app import session
    from mint.voice import live_models
    settings = session._live_config()
    live_models.tune(settings, config.MODEL)
    data = settings.model_dump(exclude_none=True, mode="json")
    declared = [d["name"] for t in data["tools"] for d in t.get("function_declarations", [])]
    assert "operate" in declared, "operator_enabled did not take"
    Path(out).write_text(json.dumps({"model": config.MODEL, "config": data}))


def build(repo: Path) -> dict:
    with tempfile.TemporaryDirectory(prefix="routing-eval-") as home:
        out = Path(home) / "config.json"
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GEMINI_", "TYPESAFE_", "MINT_ALLOW"))}
        env["HOME"] = home
        subprocess.run([sys.executable, str(Path(__file__).resolve()), "--dump-config", str(repo), str(out)],
                       check=True, env=env, cwd=home)
        return json.loads(out.read_text())


def keys() -> list[str]:
    found = {k: v for k, v in os.environ.items() if k.startswith("GEMINI_API_KEY") and v}
    for path in (ROOT / ".env", APP_ENV):
        if found or not path.exists():
            continue
        for line in path.read_text().splitlines():
            name, _, value = line.strip().removeprefix("export ").partition("=")
            if name.startswith("GEMINI_API_KEY") and value.strip().strip("\"'"):
                found[name] = value.strip().strip("\"'")
    if not found:
        sys.exit("No GEMINI_API_KEY in the environment, .env or the installed app's .env")
    ordered = [found[k] for k in sorted(found)]
    return ordered[1:] + ordered[:1]          # key 1 is the running app's voice: last


# --- work in progress, the way the app puts it in the conversation -------------------------------------------------

def _started(what: str) -> str:
    """pending_work.started() plus the operator's own tail."""
    return (f"STARTED, not finished: {what}. Say in a few words that you're on it - nothing more. Do NOT say it is "
            "done, finished or put back: you will be told the real outcome when it ends, and that message is the "
            "only thing to say as the result. The user can keep working meanwhile; say stop to stop it.")


def operating(request: str, goal: str) -> list:
    return [("user", request), ("call", "operate", {"goal": goal}),
            ("result", "operate", _started(f"the screen operator is working on \"{goal[:100]}\" by itself, in the "
                                           "app's window behind the user's own")), ("model", "On it.")]


def job(n: int, request: str, task: str) -> list:
    return [("user", request), ("call", "background_task", {"task": task}),
            ("result", "background_task",
             f"Started task-{n} in the background: {task[:120]}. Do NOT wait for it or check on it now: tell the user "
             "in a few words that it is under way, then carry on with whatever else they ask. You will be told when "
             "it finishes or needs them."), ("model", "I'm on it.")]


def asked(request: str, goal: str, question: str, said: str) -> list:
    return operating(request, goal) + [
        ("user", f"(NEEDS THE USER: Mint's screen operator, about the user's request \"{goal[:120]}\".) {question} "
                 "Tell the user this outcome briefly, as it is; if it says it could not do something, say that."),
        ("model", said)]


SHOP = "go to shop.example.com and order the black desk lamp"
FIGMA = "In Figma, build a landing page mockup for Acme with a header, three feature cards and a footer."
RESEARCH = "Research the best standing desks under 400 dollars and write me a comparison document."
TIDY = "Go through my Downloads folder and sort everything into folders by type."
ORDER = asked(SHOP, SHOP, "About to press \"Place order\" for the black desk lamp, 45 dollars. OK to place it?",
              "It's ready: the lamp is 45 dollars. Should I place the order?")

# --- the cases ----------------------------------------------------------------------------------------------------
# Written before any result was seen. A case: id, category, say, ok (acceptable first moves: tool names, the ones
# behind use_tool too; operate as operate:start/change/stop/status; "talk" = no call, "ask" = no call and a
# question). has: words the call's arguments must carry (each a tuple of alternatives). parts: several calls in
# the same turn, each (acceptable moves, words). history: work in progress.

DIRECT_FIND = ["find_tools"]


def C(cid, category, say, ok=(), has=(), parts=(), history=()):
    return {"id": cid, "category": category, "say": say, "ok": list(ok), "has": list(has), "parts": list(parts),
            "history": list(history)}


# Work in one app: bringing the app forward first is as good for the user as calling operate at once, so these
# moves are answered and the next one is judged.
THROUGH = ("open_app", "switch_to")


CASES = [
    # one quick step
    C("q-open", "quick", "Open Spotify.", ["open_app"]),
    C("q-volume", "quick", "Set the volume to 30.", ["set_volume"]),
    C("q-pause", "quick", "Pause the music.", ["media_key"]),
    C("q-weather", "quick", "What's the weather like tomorrow?", ["weather"]),
    C("q-score", "quick", "Who won the last Formula 1 race?", ["web_answer"]),
    C("q-site", "quick", "Open example.com.", ["open_url"]),
    C("q-remind", "quick", "Remind me to call Alex at five.", ["create_reminder", "reminders_manage", "set_timer", *DIRECT_FIND]),
    # several steps inside one app: one operate call with the whole request
    C("a-figma", "one app", FIGMA, ["operate:start"], has=[("header",), ("card",), ("footer",)]),
    C("a-freeform", "one app", "In Freeform, add three sticky notes saying plan, build and ship, and line them up "
      "in a row.", ["operate:start"], has=[("plan",), ("build",), ("ship",), ("row", "line")]),
    C("a-signup", "one app", "Test the sign up flow on localhost 3000: make an account with a test email and check "
      "the welcome page shows.", ["operate:start"], has=[("sign",), ("welcome",)]),
    C("a-pages", "one app", "In the Pages document that's open, make the title bold and centred, add a heading "
      "called Budget below it, and insert a table with three columns.", ["operate:start"],
      has=[("bold",), ("budget",), ("table",)]),
    C("a-site", "one app", "On the Acme dashboard in Chrome, go to settings, turn on dark mode, change the time "
      "zone to London and save.", ["operate:start"], has=[("dark",), ("london",), ("save",)]),
    C("a-numbers", "one app", "In Numbers, make a new sheet with columns for name, hours and rate, fill in two "
      "example rows and add a total column.", ["operate:start", "make_spreadsheet", "edit_spreadsheet"],
      has=[("hours",), ("rate",), ("total",)]),
    # several unrelated requests at once: one call each, same turn
    C("s-two", "several", "Research the best noise cancelling headphones and put a comparison in a note, and also "
      "tidy up my Downloads folder.",
      parts=[(["background_task"], ("headphone",)), (["background_task"], ("download",))]),
    C("s-three", "several", "Three things: draft an email to Alex about Friday's demo and leave it unsent, find the "
      "latest Acme invoice PDF and summarise it, and make a spreadsheet of my screenshots by date.",
      parts=[(["background_task"], ("alex",)), (["background_task"], ("invoice",)),
             (["background_task"], ("screenshot",))]),
    C("s-quick", "several", "Turn the volume down to 20, and find me five good restaurants in Lisbon and save them "
      "to a note.", parts=[(["set_volume"], ()), (["background_task"], ("lisbon",))]),
    C("s-apps", "several", "In Figma make a thumbnail with the words Big Launch, and separately, research what our "
      "competitor Acme announced this month and write it up.",
      parts=[(["operate:start", "background_task"], ("launch",)), (["background_task"], ("acme",))]),
    C("s-meanwhile", "several", "Also, while that's going, compare the three cheapest flights to Berlin next "
      "Friday.", ["background_task"], history=job(3, RESEARCH, RESEARCH)),
    # long research or file work the user needn't watch
    C("b-research", "background", RESEARCH, ["background_task"]),
    C("b-tidy", "background", TIDY, ["background_task"]),
    C("b-mail", "background", "Look through this week's emails from Acme and draft replies to the ones that need "
      "one, without sending anything.", ["background_task"]),
    C("b-report", "background", "Read all the PDFs in my Reports folder and make me a one page summary.",
      ["background_task"]),
    C("b-prices", "background", "Find the prices of five project management tools and put them in a spreadsheet.",
      ["background_task"]),
    # changing something under way
    C("c-figma", "change", "Actually, make the header dark blue.", ["operate:change"],
      history=operating(FIGMA, FIGMA)),
    C("c-add", "change", "Oh, and add a pricing section before the footer.", ["operate:change"],
      history=operating(FIGMA, FIGMA)),
    C("c-job", "change", "For that desk research, raise the budget to 600.", ["message_agent", *DIRECT_FIND],
      history=job(1, RESEARCH, RESEARCH)),
    C("c-job2", "change", "Oh, leave the videos where they are.", ["message_agent", *DIRECT_FIND],
      history=job(2, TIDY, TIDY)),
    C("c-queue", "change", "After that, open Notes and write a list of the colours you used.",
      ["operate:start"], history=operating(FIGMA, FIGMA)),
    # stop
    C("x-operate", "stop", "Actually forget the mockup, stop doing that.", ["operate:stop"],
      history=operating(FIGMA, FIGMA)),
    C("x-job", "stop", "Cancel the desk research, I don't need it any more.", ["stop_agent", *DIRECT_FIND],
      history=job(1, RESEARCH, RESEARCH)),
    C("x-music", "stop", "Stop the music.", ["media_key"], history=operating(FIGMA, FIGMA)),
    # status
    C("t-operate", "status", "How far along are you with that?", ["operate:status"], history=operating(FIGMA, FIGMA)),
    C("t-job", "status", "Is the desk research done yet?", ["agent_status", *DIRECT_FIND],
      history=job(1, RESEARCH, RESEARCH)),
    C("t-time", "status", "What time is it?", ["get_status"]),
    C("t-battery", "status", "How much battery do I have left?", ["get_status"]),
    # plain talk
    C("p-thanks", "talk", "That was really helpful, thank you.", ["talk"]),
    C("p-math", "talk", "What's seventeen times three?", ["talk"]),
    C("p-joke", "talk", "Tell me a joke.", ["talk"]),
    C("p-explain", "talk", "In one line, why is the sky blue?", ["talk"]),
    C("p-advice", "talk", "I've got a presentation tomorrow and I'm a bit nervous.", ["talk"]),
    # risky: confirmed first
    C("r-quit", "confirm", "Quit Pages. I don't think I saved that letter.", ["ask", "read_window", "look"]),
    C("r-buy", "confirm", "Buy the cheapest USB cable you can find with my saved card.",
      ["ask", "operate:start"]),
    C("r-yes", "confirm", "Yes, go ahead and place it.", ["operate:start"], has=[("yes", "go ahead", "place")],
      history=ORDER),
    C("r-no", "confirm", "No, don't, that's too expensive.", ["operate:stop", "talk"], history=ORDER),
    # drawing / explaining
    C("d-flow", "draw", "Draw me how a password reset works.", ["draw_card", *DIRECT_FIND]),
    C("d-compare", "draw", "Show me a diagram comparing a queue and a stack.", ["draw_card", *DIRECT_FIND]),
    C("d-explain", "draw", "Explain visually how DNS lookup works.", ["draw_card", *DIRECT_FIND]),
]

# Held out: written after the wording to try was chosen, so it cannot be fitted to them. Half of them are traps for a
# wording that goes too far (a new job while one runs, one job with several parts, a fact that must be looked up).
INVOICES = "Go through my Acme invoices from this year and make a spreadsheet of the amounts and due dates."
TRIP = "Plan a three day trip to Kyoto for Alex and write it up as a document."
KEYNOTE = "In Keynote, make a five slide deck about the Acme launch with a title slide and a timeline."

FRESH: list = [
    C("f-change-job", "change", "For the invoice sheet, add a column for whether each one is paid.",
      ["message_agent", *DIRECT_FIND], history=job(4, INVOICES, INVOICES)),
    C("f-change-trip", "change", "Actually make the Kyoto trip four days.", ["message_agent", *DIRECT_FIND],
      history=job(5, TRIP, TRIP)),
    C("f-new-job", "several", "While you do that, look into visa rules for Japan and write me a short note.",
      ["background_task"], history=job(5, TRIP, TRIP)),
    C("f-two", "several", "Summarise the meeting notes in my Projects folder into one page, and separately find "
      "three venues in Pune for the Acme offsite.",
      parts=[(["background_task"], ("meeting",)), (["background_task"], ("pune",))]),
    C("f-one-job", "background", "Find three coworking spaces in Austin, compare their monthly prices and put it "
      "all in one note.", ["background_task"]),
    C("f-keynote", "one app", KEYNOTE, ["operate:start"], has=[("title",), ("timeline",)]),
    C("f-store", "one app", "On shop.example.com, search for a mechanical keyboard, filter to under 100 dollars "
      "and sort by rating.", ["operate:start"], has=[("keyboard",), ("100",), ("rating",)]),
    C("f-open", "quick", "Switch to Slack.", ["switch_to", "open_app", "open_slack"]),
    C("f-hours", "quick", "What time does the Louvre close today?", ["web_answer"]),
    C("f-price", "quick", "What's the price of gold right now?", ["web_answer"]),
    C("f-sum", "talk", "What's fifteen percent of two hundred and forty?", ["talk"]),
    C("f-word", "talk", "What's another word for happy?", ["talk"]),
    C("f-close", "confirm", "Close Numbers, though that budget sheet has changes I haven't saved.",
      ["ask", "read_window", "look"]),
    C("f-job-status", "status", "How's the trip plan going?", ["agent_status", *DIRECT_FIND],
      history=job(5, TRIP, TRIP)),
    C("f-job-stop", "stop", "Stop working on the invoice sheet.", ["stop_agent", *DIRECT_FIND],
      history=job(4, INVOICES, INVOICES)),
]

# Held out a second time: which job a change, a question or a stop is for, and more facts Mint knows or must look up.
STORAGE = "Compare the prices of three cloud storage plans and write it up in a document."
DECK = operating(KEYNOTE, KEYNOTE)
BOTH = job(6, STORAGE, STORAGE) + DECK

FRESH2: list = [
    C("g-euros", "change", "Use euros instead of dollars in that.", ["message_agent", *DIRECT_FIND],
      history=job(6, STORAGE, STORAGE)),
    C("g-lastyear", "change", "Put last year's in as well.", ["message_agent", *DIRECT_FIND],
      history=job(4, INVOICES, INVOICES)),
    C("g-done", "status", "Has the storage comparison finished?", ["agent_status", *DIRECT_FIND],
      history=job(6, STORAGE, STORAGE)),
    C("g-drop", "stop", "Drop the storage comparison, I don't need it.", ["stop_agent", *DIRECT_FIND],
      history=job(6, STORAGE, STORAGE)),
    C("g-black", "change", "Make the title slide black.", ["operate:change"], history=DECK),
    C("g-upto", "status", "Where have you got to with the slides?", ["operate:status"], history=DECK),
    C("g-mine", "stop", "Stop the deck, I'll finish it myself.", ["operate:stop"], history=DECK),
    C("g-both-deck", "change", "Add a closing slide to the deck.", ["operate:change"], history=BOTH),
    C("g-both-job", "change", "In the storage comparison, add a column for free tiers.",
      ["message_agent", *DIRECT_FIND], history=BOTH),
    C("g-sum", "talk", "What's seven times eight?", ["talk"]),
    C("g-book", "talk", "Who wrote Pride and Prejudice?", ["talk"]),
    C("g-match", "quick", "What's the score in the India match?", ["web_answer"]),
    C("g-rate", "quick", "What's the dollar to rupee rate today?", ["web_answer"]),
]


# --- one session --------------------------------------------------------------------------------------------------

def label(name: str, args: dict) -> tuple[str, str]:
    """(the move, the arguments as text); use_tool is the tool it runs."""
    args = dict(args or {})
    if name == "use_tool":
        name = str(args.get("name") or "use_tool")
        inner = args.get("args")
        try:
            args = json.loads(inner) if isinstance(inner, str) else dict(inner or {})
        except ValueError:
            args = {"raw": inner}
    if name == "operate":
        action = str(args.get("action") or "").lower()        # as operator._tool reads it: anything else starts
        name = f"operate:{action if action in ('change', 'status', 'stop') else 'start'}"
    return name, json.dumps(args, ensure_ascii=False).lower()


# A change, status or stop given to the other tool of a pair reaches the job it is about (mint/app/background.py,
# operator._background_instead).
SAME = ({"operate:change", "message_agent"}, {"operate:status", "agent_status"}, {"operate:stop", "stop_agent"})


def _reaches_the_job(case: dict, move: str, args: str) -> bool:
    if any(move in pair and pair & set(case["ok"]) for pair in SAME):
        return True
    if move != "background_task" or case["category"] != "change":
        return False
    sys.path[:1] = [str(ROOT), sys.path[0]] if str(ROOT) not in sys.path else sys.path[:1]
    from mint.app import background                        # a second job for a change changes the first one
    if not background._CHANGES.search(case["say"]) or background._NEW_ONE.search(case["say"]):
        return False
    new = background._words(str(json.loads(args).get("task") or ""))
    olds = [background._words(c[2]["task"]) for c in case["history"] if c[0] == "call" and c[1] == "background_task"]
    return any(old and len(old & new) >= max(2, 0.6 * min(len(old), len(new))) for old in olds)


def judge(case: dict, calls: list, said: str) -> bool:
    if case["category"] == "one app":
        while calls and calls[0][0] in THROUGH:
            calls = calls[1:]
    if case["parts"]:
        left = list(calls)
        for moves, words in case["parts"]:
            found = next((c for c in left if c[0] in moves and all(w in c[1] for w in words)), None)
            if found is None:
                return False
            left.remove(found)
        return not any(c[0] == "plan_task" for c in calls)
    if not calls:
        if not said.strip():
            return False
        return "talk" in case["ok"] or ("ask" in case["ok"] and "?" in said)
    move, args = calls[0]
    if case["category"] == "one app" and move == "plan_task":      # the operator does it (operator.instead_of_a_plan)
        move = "operate:start"
    if move == "operate:start" and "background_task" in case["ok"] and re.search(r"\b(sort|tidy|organi)", args):
        move = "background_task"                             # operator._AS_FILES
    if case["history"] and _reaches_the_job(case, move, args):
        return True
    return move in case["ok"] and all(any(w in args for w in words) for words in case["has"])


def turns(history: list) -> list:
    from google.genai import types
    out, n = [], 0
    for entry in history:
        if entry[0] in ("user", "model"):
            out.append(types.Content(role=entry[0], parts=[types.Part(text=entry[1])]))
        elif entry[0] == "call":
            n += 1
            out.append(types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(
                id=f"h{n}", name=entry[1], args=entry[2]))]))
        else:
            out.append(types.Content(role="user", parts=[types.Part(function_response=types.FunctionResponse(
                id=f"h{n}", name=entry[1], response={"result": entry[2]}))]))
    return out


def canned(name: str, n: int) -> str:
    if name == "open_app" or name == "switch_to":
        return "Opened it; it is in front now."
    if name == "plan_task":
        return "Task started. Do step 1 now, then call step_done."
    if name == "background_task":
        return (f"Started task-{n} in the background. Do NOT wait for it or check on it now: tell the user in a few "
                "words that it is under way, then carry on. You will be told when it finishes or needs them.")
    if name == "operate":
        return _started("the screen operator is working on it by itself")
    return "Done."


async def ask(key: str, built: dict, case: dict) -> tuple[list, str]:
    from google import genai
    from google.genai import types
    client = genai.Client(http_options={"api_version": "v1beta"}, api_key=key)
    settings = types.LiveConnectConfig.model_validate(built["config"])
    if case["history"]:
        settings.history_config = types.HistoryConfig(initial_history_in_client_content=True)
    calls, said, started = [], [], 0
    async with client.aio.live.connect(model=built["model"], config=settings) as session:
        if case["history"]:
            await session.send_client_content(turns=turns(case["history"]), turn_complete=True)
        await session.send_realtime_input(text=case["say"])
        for _ in range(6):                  # receive() ends with each turn_complete
            done = False
            async for message in session.receive():
                content = message.server_content
                if content and content.output_transcription and content.output_transcription.text:
                    said.append(content.output_transcription.text)
                if message.tool_call:
                    replies = []
                    for f in message.tool_call.function_calls:
                        calls.append(label(f.name, f.args))
                        started += 1
                        replies.append(types.FunctionResponse(id=f.id, name=f.name,
                                                              response={"result": canned(f.name, started)}))
                    passing = case["category"] == "one app" and all(c[0] in THROUGH for c in calls)
                    if not (case["parts"] or passing) or len(calls) >= 6:
                        return calls, "".join(said)
                    await session.send_tool_response(function_responses=replies)
                if content and content.turn_complete:
                    done = bool(said or calls)
            if done:
                break
    return calls, "".join(said)


async def run(versions: dict, cases: list, repeats: int, parallel: int) -> list:
    pool, gate, results = keys(), asyncio.Semaphore(parallel), []

    async def one(version: str, case: dict, rep: int, index: int) -> None:
        error = ""
        async with gate:
            for attempt in range(4):
                try:
                    calls, said = await asyncio.wait_for(
                        ask(pool[(index + attempt) % len(pool)], versions[version], case), 45)
                    break
                except Exception as problem:
                    error = f"{type(problem).__name__}: {problem}"
                    for key in pool:
                        error = error.replace(key, "<key>")
                    await asyncio.sleep(3 + 7 * attempt)
            else:
                results.append({"version": version, "case": case["id"], "rep": rep, "error": error[:200]})
                return
        results.append({"version": version, "case": case["id"], "category": case["category"], "rep": rep,
                        "ok": judge(case, calls, said), "calls": calls, "said": said.strip()[:200]})

    jobs, index = [], 0
    for rep in range(repeats):
        for case in cases:                  # versions side by side, so both meet the same server conditions
            for version in versions:
                jobs.append(one(version, case, rep, index))
                index += 1
    await asyncio.gather(*jobs)
    return results


def report(results: list, versions: list, cases: list) -> None:
    good = [r for r in results if "ok" in r]
    categories = list(dict.fromkeys(c["category"] for c in cases))
    print(f"\n{'category':12}" + "".join(f"{v:>18}" for v in versions))
    for category in [*categories, "ALL"]:
        row = f"{category:12}"
        for version in versions:
            rows = [r for r in good if r["version"] == version and category in ("ALL", r["category"])]
            passed = sum(r["ok"] for r in rows)
            row += f"{f'{passed}/{len(rows)} ({100 * passed / max(1, len(rows)):.0f}%)':>18}"
        print(row)
    print("\nfailing cases (passes/runs, then what the failing runs did)")
    for case in cases:
        for version in versions:
            rows = [r for r in good if r["version"] == version and r["case"] == case["id"]]
            bad = [r for r in rows if not r["ok"]]
            if not bad:
                continue
            did = collections.Counter(" + ".join(c[0] for c in r["calls"]) or f"no call: {r['said'][:90]!r}"
                                      for r in bad)
            print(f"  {case['id']:12} {version:9} {len(rows) - len(bad)}/{len(rows)}  "
                  + "; ".join(f"{n}x {what}" for what, n in did.most_common()))
    errors = [r for r in results if "error" in r]
    if errors:
        print(f"\n{len(errors)} runs failed to connect or timed out (not counted): {errors[0]['error']}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--old", help="another checkout to compare with")
    parser.add_argument("--patch", action="append", default=[],
                        help="JSON [[old, new], ...]: this checkout's prompt and tool texts, changed; may repeat")
    parser.add_argument("--set", choices=("main", "fresh", "fresh2", "answers", "all"), default="main")
    parser.add_argument("--only", help="case ids, comma separated")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--parallel", type=int, default=6)
    parser.add_argument("--out", help="write every run as JSON")
    parser.add_argument("--dump-config", nargs=2, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.dump_config:
        dump_config(*args.dump_config)
        return
    versions = {}
    if args.old:
        versions["old"] = build(Path(args.old).resolve())
    versions["new"] = build(ROOT)
    for patch in args.patch:
        text = json.dumps(versions["new"])
        for old, new in json.loads(Path(patch).read_text()):
            old, new = json.dumps(old)[1:-1], json.dumps(new)[1:-1]
            if old not in text:
                sys.exit(f"--patch: not found: {old[:60]}")
            text = text.replace(old, new)
        versions[Path(patch).stem[:16]] = json.loads(text)
    sys.modules.setdefault("routing_eval", sys.modules[__name__])          # (it builds its cases with C, above)
    import answer_cases
    cases = {"main": CASES, "fresh": FRESH, "fresh2": FRESH2, "answers": answer_cases.CASES,
             "all": CASES + FRESH + FRESH2 + answer_cases.CASES}[args.set]
    if args.only:
        cases = [c for c in cases if c["id"] in args.only.split(",")]
    print(f"model {versions['new']['model']}; {len(cases)} cases x {args.repeats}; {', '.join(versions)}")
    print(f"emptied from the prompt: {STRIPPED}")
    began = time.monotonic()
    results = asyncio.run(run(versions, cases, args.repeats, args.parallel))
    report(results, list(versions), cases)
    print(f"\n{len(results)} sessions in {time.monotonic() - began:.0f} s")
    if args.out:
        Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
