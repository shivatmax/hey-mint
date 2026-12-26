# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What happens when you talk to Mint while one of its tools is still running?

Real voice models with the app's own instruction and tool declarations (as bench/routing_eval.py builds them: nothing
personal in it). No tool is run: each call gets a canned answer after some seconds, and in between a second question
is asked by voice (synthesised, never played). Compared: every tool "blocking" (the server waits for its answer) and
the ones in session.TALK_OVER declared NON_BLOCKING.

    lost      the server cancelled the call: its answer never reaches the conversation
    second    the question asked meanwhile got an answer
    early     the model spoke about the result before it had it (these are printed: read them)
    result    the tool's answer was said in the end

    .venv/bin/python bench/talkover_probe.py --trials 2 --env-file ~/path/.env
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "bench")]

from live_image_probe import Mic, Reader, heard, load_env, scrub, speech  # noqa: E402

# (name, the request, the canned answers by tool, a word of the answer)
CASES = [
    ("price", "What's the price of gold right now?", {"web_answer": "Gold is at 2650 dollars an ounce."}, "2"),
    ("weather", "What's the weather like in Lisbon tomorrow?",
     {"weather": "Lisbon tomorrow: sunny, 24 degrees."}, "sunny"),
    ("timer", "Set a timer for five minutes.",
     {"find_tools": "set_timer(minutes: number, label: text) starts a timer. Call it with use_tool.",
      "set_timer": "Timer set: 5 minutes."}, "timer"),
    ("file", "Find my latest Acme invoice.",
     {"find_tools": "find_files(query: text) searches this Mac's files. Call it with use_tool.",
      "find_files": "1 file: Acme invoice December.pdf, in Documents, from 3 December."}, "december"),
]
SECOND = "By the way, what is seven plus five?"


async def trial(data: dict, model: str, way: str, case, delay: float, ask: bool, audio: dict) -> dict:
    from google import genai
    from google.genai import types

    from mint.app import session as app
    from mint.core import gemini_keys
    from mint.voice import live_models

    name, request, answers, word = case
    settings = types.LiveConnectConfig.model_validate(data["config"])
    for tool in settings.tools or []:
        for d in tool.function_declarations or []:
            d.behavior = types.Behavior.NON_BLOCKING if way == "talk" and d.name in app.TALK_OVER else None
    live_models.tune(settings, model)
    env, key = gemini_keys.live_key(model)
    out = {"model": model.removeprefix("models/"), "way": way, "case": name, "asked": ask, "calls": [], "lost": False,
           "second": False, "early": "", "result": False, "wait": 0.0, "error": ""}
    try:
        async with genai.Client(api_key=key, http_options={"api_version": "v1beta"}).aio.live.connect(
                model=model, config=settings) as session:
            reader, mic, waiting, started = Reader(session), Mic(session), [], time.monotonic()
            replies: list[asyncio.Task] = []
            said_after, answered_at, asked_at = "", 0.0, 0.0

            async def reply(call, real: str) -> None:
                nonlocal answered_at
                quick = real in ("find_tools", "plan_task", "step_done", "recall")
                await asyncio.sleep(0.1 if quick else delay)
                if call.id in waiting:
                    waiting.remove(call.id)
                    await session.send_tool_response(function_responses=[types.FunctionResponse(
                        id=call.id, name=call.name, response={"result": answers.get(real, "Done.")})])
                    if not quick:
                        answered_at = time.monotonic()

            try:
                mic.say(audio[request])
                deadline = started + 25 + delay
                while time.monotonic() < deadline:
                    try:
                        at, message = await reader.next(min(deadline, time.monotonic() + 1))
                    except asyncio.TimeoutError:
                        if answered_at and time.monotonic() - answered_at > 6:
                            break
                        continue
                    if message.tool_call_cancellation and message.tool_call_cancellation.ids:
                        gone = set(message.tool_call_cancellation.ids) & set(waiting)
                        if gone:
                            out["lost"] = True
                            answered_at = answered_at or time.monotonic()
                            waiting[:] = [w for w in waiting if w not in gone]
                    for call in (message.tool_call.function_calls or []) if message.tool_call else []:
                        real = (call.args or {}).get("name", call.name) if call.name == "use_tool" else call.name
                        out["calls"].append(real)
                        waiting.append(call.id)
                        replies.append(asyncio.ensure_future(reply(call, real)))
                        if ask and not asked_at and real in answers and real != "find_tools":
                            asked_at = at
                            asyncio.get_running_loop().call_later(0.5, mic.say, audio[SECOND])
                    text, sound, _done = heard(message)
                    if "12" in text or "twelve" in text.lower():
                        out["second"] = True
                    if not answered_at:
                        out["early"] += text
                    else:
                        said_after += text
                        if sound and not out["wait"]:
                            out["wait"] = round(at - answered_at, 2)
            finally:
                for task in replies:
                    task.cancel()
                mic.task.cancel()
                reader.task.cancel()
            out["result"] = word in said_after.lower()
            out["said"] = said_after.strip()[:160]
    except Exception as error:
        out["error"] = scrub(error)
        gemini_keys.failed(env, error, model)
    return out


async def run(args) -> list[dict]:
    import routing_eval

    data = routing_eval.build(ROOT)
    audio = {text: speech(text) for text in {SECOND, *(c[1] for c in CASES)}}
    rows = []
    for number in range(args.trials):
        for case in CASES:
            if args.cases and case[0] not in args.cases:
                continue
            for way in args.ways:
                row = await asyncio.wait_for(trial(data, args.model, way, case, args.delay, not args.quiet, audio), 90)
                rows.append(row)
                print(json.dumps(row, ensure_ascii=False), flush=True)
                await asyncio.sleep(args.pause)
    print("\n| way | runs | lost | second answered | result said | errors |\n|---|---|---|---|---|---|")
    for way in args.ways:
        got = [r for r in rows if r["way"] == way]
        print(f"| {way} | {len(got)} | " + " | ".join(str(sum(bool(r[k]) for r in got))
                                                    for k in ("lost", "second", "result", "error")) + " |")
    return rows


def main() -> None:
    from mint.core import config as mint_config

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ways", nargs="+", default=["blocking", "talk"], choices=("blocking", "talk"))
    parser.add_argument("--cases", nargs="+", choices=[c[0] for c in CASES])
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--delay", type=float, default=5.0, help="seconds each tool takes")
    parser.add_argument("--quiet", action="store_true", help="don't ask the second question")
    parser.add_argument("--model", default=mint_config.MODEL)
    parser.add_argument("--pause", type=float, default=0.5)
    parser.add_argument("--env-file")
    parser.add_argument("--json")
    args = parser.parse_args()
    if args.env_file:
        load_env(args.env_file)
    rows = asyncio.run(run(args))
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
