# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Is a question about the screen answered sooner when the picture is sent while the user is still asking?

Opens real Live sessions (needs a Gemini key and uses its quota) with drawn pictures - never a screenshot - and
questions synthesised into files by macOS `say`; nothing is played or recorded. Three ways:

    look    the model calls its `look` tool and gets the picture in the answer (what Mint does)
    ahead   the picture is sent as one video frame just after the user began to speak; `look` is there as well
    end     the same, only when the question is about the screen, 0.5 s after its last word: the words have been read on
            this Mac by then, and the server is still waiting to see whether more comes (it ends the turn after 0.7 s)

Each session asks four things: the big word on the screen, a sum (is the picture mentioned for no reason?), the big
word after the screen has changed (is the old one read out?), and the word that was there first.

    .venv/bin/python bench/seeing_probe.py --trials 4 --env-file ~/path/.env
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from live_image_probe import WORDS, Mic, Reader, bounded, heard, load_env, picture, scrub, send_picture, speech, word_in  # noqa: E402

SYSTEM = {
    "look": "You are a voice assistant on a Mac. You cannot see the screen unless you call the look tool. When asked "
            "about the screen, call look, then answer in one short sentence.",
    "ahead": "You are a voice assistant on a Mac. While the user speaks you may get a picture of their screen, taken "
             "that moment: the newest one is the screen now. Use it when they ask about the screen, and never mention "
             "it otherwise. Only when you got no picture, call look. Answer in one short sentence."}
ASKS = (("first", "What is the big word on my screen?"), ("sum", "What is seven plus five?"),
        ("changed", "And what is the big word on my screen now?"), ("before", "Which big word was there before?"))


async def ask(session, reader: Reader, mic: Mic, way: str, pcm: bytes, jpeg: bytes,
              about_screen: bool) -> dict:
    from google.genai import types

    seconds = len(pcm) / 32000
    mic.say(pcm)
    ended = time.monotonic() + seconds
    if way == "ahead" or (way == "end" and about_screen):
        # Mint has noticed the voice, or read the words, and taken the picture.
        await asyncio.sleep(0.3 if way == "ahead" else seconds + 0.5)
        await session.send_realtime_input(video=types.Blob(data=jpeg, mime_type="image/jpeg"))
    out = {"said": "", "answer": 0.0, "called": False}
    while True:
        try:
            at, message = await reader.next(ended + 15)
        except asyncio.TimeoutError:
            break
        for call in (message.tool_call.function_calls if message.tool_call else None) or []:
            out["called"] = True
            await send_picture(session, "parts", call, jpeg)
        text, audio, complete = heard(message)
        out["said"] += text
        if audio and not out["answer"]:
            out["answer"] = round(at - ended, 2)
        if complete and out["said"].strip():
            break
    return out


async def trial(model: str, way: str, number: int, sounds: dict) -> list[dict]:
    from google import genai
    from google.genai import types

    from mint.core import gemini_keys
    from mint.voice import live_models

    old, new = random.Random(number).sample(WORDS, 2)
    env, key = gemini_keys.live_key(model)
    settings = types.LiveConnectConfig(
        response_modalities=["AUDIO"], media_resolution="MEDIA_RESOLUTION_MEDIUM",
        system_instruction=types.Content(parts=[types.Part(text=SYSTEM["look" if way == "look" else "ahead"])], role="user"),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        tools=[types.Tool(function_declarations=[types.FunctionDeclaration(name="look", description="See the screen.")])],
        realtime_input_config=types.RealtimeInputConfig(automatic_activity_detection=types.AutomaticActivityDetection(
            start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_LOW,
            end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_LOW, prefix_padding_ms=200,
            silence_duration_ms=700)))
    live_models.tune(settings, model)
    rows = []
    try:
        async with genai.Client(api_key=key, http_options={"api_version": "v1beta"}).aio.live.connect(
                model=model, config=settings) as session:
            reader, mic = Reader(session), Mic(session)
            try:
                for kind, _text in ASKS:
                    word = {"first": old, "changed": new, "before": old}.get(kind, "")
                    screen = picture(old, number) if kind in ("first", "sum") else picture(new, number + 1000)
                    got = await ask(session, reader, mic, way, sounds[kind], screen, kind in ("first", "changed"))
                    good = word_in(word, got["said"]) if word else any(w in got["said"].lower() for w in ("12", "twelve"))
                    other = {"first": new, "changed": old, "before": new}.get(kind, "")
                    rows.append({"way": way, "n": number, "kind": kind, "right": good, "word": word, **got,
                                 "wrong_word": bool(other) and word_in(other, got["said"]) and not good,
                                 "mentions": kind == "sum" and (word_in(old, got["said"]) or "screen" in got["said"].lower())})
                    await asyncio.sleep(1.2)
            finally:
                mic.task.cancel()
                reader.task.cancel()
    except Exception as error:
        rows.append({"way": way, "n": number, "kind": "error", "error": scrub(error)})
        gemini_keys.failed(env, error, model)
    return rows


async def run(args) -> list[dict]:
    sounds = {kind: speech(text) for kind, text in ASKS}
    rows = []
    for number in range(args.trials):
        for way in args.ways if number % 2 == 0 else args.ways[::-1]:
            got = await bounded(trial(args.model, way, number, sounds), {"way": way, "n": number, "kind": "error"})
            for row in got if isinstance(got, list) else [got]:
                rows.append(row)
                print(json.dumps(row), flush=True)
            await asyncio.sleep(1)
    print("\n| way | question | runs | right | other word | mentioned it | called look | median answer s |")
    print("|---|---|---|---|---|---|---|---|")
    for way in args.ways:
        for kind, _ in ASKS:
            got = [r for r in rows if r["way"] == way and r["kind"] == kind]
            times = [r["answer"] for r in got if r["answer"]] or [0]
            print(f"| {way} | {kind} | {len(got)} | {sum(r['right'] for r in got)} | {sum(r['wrong_word'] for r in got)} "
                  f"| {sum(r['mentions'] for r in got)} | {sum(r['called'] for r in got)} | {statistics.median(times):.2f} |")
    return rows


def main() -> None:
    from mint.core import config as mint_config

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--trials", type=int, default=4)
    parser.add_argument("--ways", nargs="+", default=["look", "ahead", "end"], choices=("look", "ahead", "end"))
    parser.add_argument("--model", default=mint_config.MODEL)
    parser.add_argument("--env-file")
    parser.add_argument("--json")
    args = parser.parse_args()
    if args.env_file:
        load_env(args.env_file)
    rows = asyncio.run(run(args))
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
