# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""How should the `look` picture reach a Live voice model, and does the model take non-blocking tools?

Opens real Live sessions (needs a Gemini key; nothing is played or recorded) with a fake `look` tool and drawn
pictures - never a screenshot. Three ways of sending the picture:

    frame   send_realtime_input(video=...) and then the tool response (what Mint did before)
    parts   the JPEG inside FunctionResponse.parts (read as a thumbnail: small print is lost, bench/live_sight_probe.py)
    turn    the response first, asking for no answer, then the JPEG as a user turn

"fresh" asks once; "stale" first shows a picture with another word, then asks again about a new one - the case
where a late frame makes the model answer from the old picture. Silence is streamed as the microphone would be.

--spoken asks by voice, as Mint is mostly asked: macOS `say` writes the question to a file (nothing is played) and
it is streamed in place of the silence.

    .venv/bin/python bench/live_image_probe.py pictures --trials 12 --env-file ~/path/.env
    .venv/bin/python bench/live_image_probe.py nonblocking --trials 3 --env-file ~/path/.env
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
import random
import re
import statistics
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

WORDS = ("LANTERN", "PEBBLE", "WALRUS", "COMPASS", "ORCHARD", "VIOLIN", "GLACIER", "PUMPKIN", "FALCON",
         "HARBOR", "CACTUS", "MARBLE", "TUNNEL", "BLANKET", "ROCKET", "SADDLE", "MEADOW", "ANCHOR",
         "BISCUIT", "CANYON", "DOLPHIN", "EMERALD", "FOUNTAIN", "GIRAFFE", "HAMMOCK", "ICEBERG", "JIGSAW",
         "KETTLE", "LOBSTER", "MAGNET", "NOODLE", "OYSTER", "PARROT", "QUARRY", "RAINBOW", "SPINACH",
         "TRACTOR", "UMBRELLA", "VOLCANO", "WINDMILL")
SYSTEM = ("You are a voice assistant on a Mac. You cannot see the screen unless you call the look tool. When asked "
          "about the screen, call look, then answer in one short sentence with the word written in the white box on the screen.")
TOOL_RESULT = "Screenshot of the front window attached."
TURN_NOTE = "(The screenshot you asked for with look. Answer what the user asked.)"
TURN_WAIT = 30.0
SIZE = 120                                    # px of the word's letters (--size)


def picture(word: str, seed: int, size: int = 120) -> bytes:
    """A window-sized picture: filler shapes and grey "text" lines, one big readable word (`size`: letters in px)."""
    from PIL import Image, ImageDraw, ImageFont

    rng = random.Random(seed)
    image = Image.new("RGB", (1440, 900), (244, 244, 246))
    draw = ImageDraw.Draw(image)
    for row in range(40, 880, 22):
        x = 30
        while x < 1380:
            width = rng.randint(20, 90)
            draw.rectangle([x, row, x + width, row + 8], fill=(rng.randint(150, 200),) * 3)
            x += width + rng.randint(8, 18)
    draw.rounded_rectangle([320, 290, 1120, 610], radius=28, fill=(255, 255, 255), outline=(60, 60, 70), width=4)
    draw.ellipse([350, 320, 430, 400], fill=(220, 70, 60))
    draw.rectangle([1010, 500, 1090, 580], fill=(50, 110, 220))
    draw.polygon([(1050, 315), (1095, 395), (1005, 395)], fill=(60, 170, 90))
    font = ImageFont.load_default(size=size)
    box = draw.textbbox((0, 0), word, font=font)
    draw.text((720 - (box[2] - box[0]) / 2, 450 - (box[3] + box[1]) / 2), word, font=font, fill=(20, 20, 30))
    buffer = io.BytesIO()
    image.save(buffer, format="jpeg", quality=80)
    return buffer.getvalue()


def load_env(path: str) -> None:
    """Only the Gemini keys, and only into this process; never printed."""
    for raw in Path(path).expanduser().read_text().splitlines():
        line = raw.strip().removeprefix("export ")
        key, _, value = line.partition("=")
        if key.strip().startswith("GEMINI_API_KEY") and value.strip():
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def scrub(error: BaseException) -> str:
    from mint.core import gemini_keys

    text = f"{type(error).__name__}: {error}"
    for _, key in gemini_keys.keys():
        text = text.replace(key, "<key>")
    return re.sub(r"AIza[\w-]+", "<key>", text)[:220]


def config(declaration):
    from google.genai import types

    return types.LiveConnectConfig(
        response_modalities=["AUDIO"], media_resolution="MEDIA_RESOLUTION_MEDIUM",
        system_instruction=types.Content(parts=[types.Part(text=SYSTEM)], role="user"),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        tools=[types.Tool(function_declarations=[declaration])])


def speech(text: str) -> bytes:
    """`text` as 16 kHz mono PCM, synthesised into a temporary file - nothing is played."""
    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder) / "ask.wav")
        subprocess.run(["say", "-o", path, "--data-format=LEI16@16000", text], check=True, timeout=30)
        with wave.open(path) as audio:
            return audio.readframes(audio.getnframes())


class Mic:
    """The open microphone of a quiet room (100 ms of zeros every 100 ms), with `say()` for a spoken question."""

    def __init__(self, session) -> None:
        self.pending = bytearray()
        self.task = asyncio.ensure_future(self._stream(session))

    def say(self, pcm: bytes) -> None:
        self.pending += pcm

    async def _stream(self, session) -> None:
        from google.genai import types

        try:
            while True:
                chunk = bytes(self.pending[:3200]).ljust(3200, b"\0")
                del self.pending[:3200]
                await session.send_realtime_input(audio=types.Blob(data=chunk, mime_type="audio/pcm;rate=16000"))
                await asyncio.sleep(0.1)
        except Exception:
            pass                              # the session ended: the reader reports why


class Reader:
    """Every server message of one session, time-stamped, on a queue."""

    def __init__(self, session) -> None:
        self.queue: asyncio.Queue = asyncio.Queue()
        self.task = asyncio.ensure_future(self._read(session))

    async def _read(self, session) -> None:
        try:
            while True:
                got = False
                async for message in session.receive():
                    got = True
                    self.queue.put_nowait((time.monotonic(), message))
                if not got:
                    raise ConnectionError("the server closed the session")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            self.queue.put_nowait((time.monotonic(), error))

    async def next(self, deadline: float):
        at, message = await asyncio.wait_for(self.queue.get(), max(0.05, deadline - time.monotonic()))
        if isinstance(message, BaseException):
            raise message
        return at, message


def heard(message) -> tuple[str, bool, bool]:
    """(transcript piece, has audio, turn complete)."""
    content = message.server_content
    if not content:
        return "", False, False
    said = content.output_transcription.text if content.output_transcription else ""
    audio = bool(content.model_turn and any(p.inline_data for p in content.model_turn.parts or []))
    return said or "", audio, bool(content.turn_complete)


async def send_picture(session, way: str, call, jpeg: bytes) -> None:
    from google.genai import types

    reply = types.FunctionResponse(id=call.id, name=call.name, response={"result": TOOL_RESULT})
    if way == "turn":                         # the result, which asks for no answer, and then the picture as a turn
        reply.scheduling = types.FunctionResponseScheduling.SILENT
        await session.send_tool_response(function_responses=[reply])
        await session.send_client_content(turns=types.Content(role="user", parts=[
            types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"), types.Part(text=TURN_NOTE)]), turn_complete=True)
        return
    if way == "parts":
        reply.parts = [types.FunctionResponsePart(
            inline_data=types.FunctionResponseBlob(mime_type="image/jpeg", data=jpeg))]
    else:
        await session.send_realtime_input(video=types.Blob(data=jpeg, mime_type="image/jpeg"))
    await session.send_tool_response(function_responses=[reply])


async def turn(session, reader: Reader, mic: Mic, way: str, ask: str, jpeg: bytes, spoken: bool) -> dict:
    if spoken:
        mic.say(speech(ask))
    else:
        await session.send_realtime_input(text=ask)
    deadline = time.monotonic() + TURN_WAIT
    sent_at, first, said, called = 0.0, 0.0, "", False
    while True:
        try:
            at, message = await reader.next(deadline)
        except asyncio.TimeoutError:
            break
        if message.tool_call and message.tool_call.function_calls:
            for call in message.tool_call.function_calls:
                called, sent_at, said, first = True, time.monotonic(), "", 0.0
                await send_picture(session, way, call, jpeg)
        text, audio, complete = heard(message)
        if sent_at:
            said += text
            if (text or audio) and not first:
                first = at - sent_at
        if complete and (said.strip() or not called):
            break                             # (an empty turn_complete after the tool call is not the answer)
    return {"called": called, "said": said.strip(), "first": first}


def word_in(word: str, said: str) -> bool:
    return word.lower() in re.sub(r"[^a-z]", "", said.lower())


async def trial(model: str, way: str, case: str, number: int, spoken: bool) -> dict:
    from google import genai
    from google.genai import types

    from mint.core import gemini_keys
    from mint.voice import live_models

    declaration = types.FunctionDeclaration(name="look", description="See the screen.")
    rng = random.Random(f"{model}:{case}:{number}")           # the same words for both ways
    old, new = rng.sample(WORDS, 2)
    out = {"model": model, "way": way, "case": case, "n": number, "spoken": spoken, "right": False, "stale": False,
           "first": 0.0, "called": False, "error": "", "said": "", "word": new}
    env, key = gemini_keys.live_key(model)
    settings = config(declaration)
    if spoken:                                                # Mint's own voice-activity settings
        settings.realtime_input_config = types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_LOW,
                end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_LOW,
                prefix_padding_ms=200, silence_duration_ms=700))
    live_models.tune(settings, model)
    stage = "connect"
    try:
        async with genai.Client(api_key=key, http_options={"api_version": "v1beta"}).aio.live.connect(model=model, config=settings) as session:
            reader, mic = Reader(session), Mic(session)
            try:
                if case == "stale":
                    stage = "first look"
                    before = await turn(session, reader, mic, way, "What is the word in the white box on my screen?",
                                        picture(old, number, SIZE), spoken)
                    out["old_right"] = word_in(old, before["said"])
                    await asyncio.sleep(1.5)
                    ask = "The screen has changed. Look again: what is the word in the box now?"
                else:
                    ask = "What is the word in the white box on my screen?"
                stage = "look"
                result = await turn(session, reader, mic, way, ask, picture(new, number + 1000, SIZE), spoken)
                out.update(result, right=word_in(new, result["said"]),
                           stale=case == "stale" and word_in(old, result["said"]))
            finally:
                mic.task.cancel()
                reader.task.cancel()
    except Exception as error:
        out["error"] = f"{stage}: {scrub(error)}"
        gemini_keys.failed(env, error, model)
    return out


async def bounded(running, about: dict) -> dict:
    """A session that hangs (seen at a quota limit) is an error row, not a stuck run."""
    try:
        return await asyncio.wait_for(running, 120)
    except asyncio.TimeoutError:
        return {**about, "right": False, "stale": False, "first": 0.0, "called": False, "error": "timed out"}


async def pictures(args) -> list[dict]:
    rows = []
    for model in args.models:
        for case in args.cases:
            for number in range(args.trials):
                for way in args.ways if number % 2 == 0 else args.ways[::-1]:
                    row = await bounded(trial(model, way, case, number, args.spoken),
                                        {"model": model, "way": way, "case": case})
                    rows.append(row)
                    print(json.dumps(row), flush=True)
                    await asyncio.sleep(args.pause)
    print("\n| model | way | case | trials | right | old word | no call | errors | median s | worst s |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for model in args.models:
        for way in args.ways:
            for case in args.cases:
                got = [r for r in rows if (r["model"], r["way"], r["case"]) == (model, way, case)]
                times = [r["first"] for r in got if r["first"]]
                print(f"| {model.removeprefix('models/')} | {way} | {case} | {len(got)} "
                      f"| {sum(r['right'] for r in got)} | {sum(r['stale'] for r in got)} "
                      f"| {sum(not r['called'] and not r['error'] for r in got)} | {sum(bool(r['error']) for r in got)} "
                      f"| {statistics.median(times) if times else 0:.2f} | {max(times) if times else 0:.2f} |")
    return rows


# --- non-blocking tools ------------------------------------------------------------------------------------------

async def nonblocking_trial(model: str, scheduling: str, number: int) -> dict:
    """A slow tool declared NON_BLOCKING: does it talk meanwhile, and what does `scheduling` do with the result?"""
    from google import genai
    from google.genai import types

    from mint.core import gemini_keys
    from mint.voice import live_models

    declaration = types.FunctionDeclaration(
        name="slow_report", description="Builds the sales report. Takes a while; the result comes later.",
        behavior=types.Behavior.NON_BLOCKING)
    out = {"model": model, "scheduling": scheduling, "n": number, "called": False, "before": "", "during": "",
           "after": "", "error": ""}
    env, key = gemini_keys.live_key(model)
    settings = config(declaration)
    settings.system_instruction = types.Content(role="user", parts=[types.Part(text=(
        "You are a voice assistant. Use slow_report for the sales report. Keep every answer to one short "
        "sentence."))])
    live_models.tune(settings, model)
    stage = "connect"

    async def listen(reader, seconds: float, bucket: str, call_box: list) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                _, message = await reader.next(deadline)
            except asyncio.TimeoutError:
                return
            if message.tool_call:
                call_box.extend(message.tool_call.function_calls or [])
                if bucket == "before":
                    return
            out[bucket] += heard(message)[0]

    try:
        async with genai.Client(api_key=key, http_options={"api_version": "v1beta"}).aio.live.connect(model=model, config=settings) as session:
            reader, mic, calls = Reader(session), Mic(session), []
            try:
                stage = "ask"
                await session.send_realtime_input(text="Build the sales report, please.")
                await listen(reader, 15, "before", calls)
                out["called"] = bool(calls)
                if calls:
                    stage = "talk while it runs"
                    await listen(reader, 4, "before", [])
                    await session.send_realtime_input(text="While that runs, what is seven plus five?")
                    await listen(reader, 8, "during", calls)
                    stage = "respond"
                    reply = types.FunctionResponse(id=calls[0].id, name=calls[0].name,
                                                   response={"result": "Report done: sales were 40 units."})
                    if scheduling != "none":
                        reply.scheduling = types.FunctionResponseScheduling(scheduling)
                    await session.send_tool_response(function_responses=[reply])
                    await listen(reader, 8, "after", calls)
                out["calls"] = len(calls)
            finally:
                mic.task.cancel()
                reader.task.cancel()
    except Exception as error:
        out["error"] = f"{stage}: {scrub(error)}"
        gemini_keys.failed(env, error, model)
    return out


async def nonblocking(args) -> list[dict]:
    rows = []
    for model in args.models:
        for scheduling in ("none", "SILENT", "WHEN_IDLE", "INTERRUPT"):
            for number in range(args.trials):
                row = await bounded(nonblocking_trial(model, scheduling, number),
                                    {"model": model, "scheduling": scheduling})
                rows.append(row)
                print(json.dumps(row), flush=True)
                await asyncio.sleep(args.pause)
    return rows


def main() -> None:
    from mint.core import config as mint_config

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("pictures", "nonblocking"))
    parser.add_argument("--trials", type=int, default=12)
    parser.add_argument("--models", nargs="+", default=[mint_config.MODEL, mint_config.FALLBACK_MODEL])
    parser.add_argument("--cases", nargs="+", default=["fresh", "stale"], choices=("fresh", "stale"))
    parser.add_argument("--ways", nargs="+", default=["frame", "parts", "turn"], choices=("frame", "parts", "turn"))
    parser.add_argument("--size", type=int, default=SIZE, help="px of the word's letters: 14 is a window's small print")
    parser.add_argument("--pause", type=float, default=2.0, help="seconds between sessions (per-minute limits)")
    parser.add_argument("--spoken", action="store_true", help="ask by voice (synthesised, not played)")
    parser.add_argument("--env-file", help="read GEMINI_API_KEY* from this file")
    parser.add_argument("--json", help="write every trial to this file")
    args = parser.parse_args()
    globals()["SIZE"] = args.size
    if args.env_file:
        load_env(args.env_file)
    from mint.core import gemini_keys
    if not gemini_keys.keys():
        raise SystemExit("No Gemini key: set GEMINI_API_KEY or pass --env-file")
    rows = asyncio.run(pictures(args) if args.what == "pictures" else nonblocking(args))
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
