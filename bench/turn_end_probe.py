# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""How soon after the last word does a Live voice model answer, and does a thinking pause cut a request in two?

Opens real Live sessions (needs a Gemini key and uses its quota). The requests are synthesised into files by macOS
`say` with pauses inside them and streamed at the speed of speech, silence in between: nothing is played or recorded.

    vad700      the server ends the turn after 700 ms of quiet (vad500, vad350 ... the same with that many)
    early350    the server waits 700 ms, but the client ends the audio itself 350 ms after the last word

    .venv/bin/python bench/turn_end_probe.py --ways vad700 vad350 early350 --trials 2 --env-file ~/path/.env
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from live_image_probe import Reader, heard, load_env, scrub  # noqa: E402

RATE = 16000
FRAME = 1600                     # samples: 100 ms
# (name, voice, [(words, quiet after them in ms), ...])
CASES = [
    ("short", "", [("What is the capital of Japan?", 0)]),
    ("command", "", [("Set a timer for five minutes.", 0)]),
    ("long", "", [("Tell me in one sentence why the sky looks blue during the day.", 0)]),
    ("pause500", "", [("Remind me to call", 500), ("the dentist tomorrow at ten.", 0)]),
    ("pause600", "", [("Send a message to Alex and say that", 600), ("I will be ten minutes late.", 0)]),
    ("pause600b", "", [("What is the weather like in", 600), ("Lisbon this weekend?", 0)]),
    ("pause600c", "", [("Open the calendar", 600), ("and add lunch on Friday.", 0)]),
    ("pause800", "", [("I want you to write an email to", 800), ("the team about the new office.", 0)]),
    ("hinglish", "hi", [("Mint, mujhe batao ki Japan ki capital kya hai?", 0)]),
    ("hinglish600", "hi", [("Kal subah das baje", 600), ("dentist ko call karne ka reminder laga do.", 0)]),
]
SYSTEM = ("You are a voice assistant on a Mac. Answer every request in one short sentence. If a request sounds "
          "unfinished, ask for the rest in one short sentence.")


def spoken(text: str, voice: str) -> np.ndarray:
    """`text` as 16 kHz samples without the quiet `say` leaves around it."""
    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder) / "ask.wav")
        subprocess.run(["say", *(["-v", voice] if voice else []), "-o", path, "--data-format=LEI16@16000", text],
                       check=True, timeout=30)
        with wave.open(path) as audio:
            pcm = np.frombuffer(audio.readframes(audio.getnframes()), dtype=np.int16)
    loud = np.flatnonzero(np.abs(pcm.astype(np.int32)) > 300)
    return pcm[loud[0]:loud[-1] + 1] if loud.size else pcm


def request(parts, voice: str) -> tuple[np.ndarray, list[tuple[float, float]]]:
    """The whole request, and when each part starts and ends (seconds)."""
    pieces, spans, at = [], [], 0
    for text, quiet in parts:
        pcm = spoken(text, voice)
        spans.append((at / RATE, (at + pcm.size) / RATE))
        gap = np.zeros(int(quiet * RATE / 1000), dtype=np.int16)
        pieces += [pcm, gap]
        at += pcm.size + gap.size
    return np.concatenate(pieces), spans


async def trial(model: str, way: str, case, audio, hindi_voice: str) -> dict:
    from google import genai
    from google.genai import types

    from mint.core import gemini_keys
    from mint.voice import live_models

    name, _, _parts = case
    pcm, spans = audio
    ends = spans[-1][1]
    out = {"model": model.removeprefix("models/"), "way": way, "case": name, "answer": 0.0, "split": False,
           "transcript_lag": 0.0, "closed": 0.0, "heard": "", "said": "", "error": ""}
    early = int(way.removeprefix("early")) / 1000 if way.startswith("early") else 0.0
    quiet = 700 if early else int(way.removeprefix("vad"))
    env, key = gemini_keys.live_key(model)
    settings = types.LiveConnectConfig(
        response_modalities=["AUDIO"], system_instruction=types.Content(role="user", parts=[types.Part(text=SYSTEM)]),
        input_audio_transcription=types.AudioTranscriptionConfig(language_codes=["en-IN"]),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_LOW,
                end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_LOW,
                prefix_padding_ms=200, silence_duration_ms=quiet)))
    live_models.tune(settings, model)
    try:
        async with genai.Client(api_key=key, http_options={"api_version": "v1beta"}).aio.live.connect(
                model=model, config=settings) as session:
            reader = Reader(session)
            began, words, closed_at = 0.0, [], 0.0

            async def microphone() -> None:
                nonlocal began, closed_at
                for _ in range(5):
                    await session.send_realtime_input(audio=types.Blob(data=bytes(FRAME * 2), mime_type="audio/pcm;rate=16000"))
                    await asyncio.sleep(0.1)
                began = time.monotonic()
                n = 0
                while True:
                    chunk = pcm[n * FRAME:(n + 1) * FRAME]
                    chunk = np.pad(chunk, (0, FRAME - chunk.size)) if chunk.size < FRAME else chunk
                    await session.send_realtime_input(audio=types.Blob(data=chunk.tobytes(), mime_type="audio/pcm;rate=16000"))
                    n += 1
                    await asyncio.sleep(max(0.0, began + n * 0.1 - time.monotonic()))
                    t = time.monotonic() - began
                    if early and not closed_at:
                        last = max((e for _s, e in spans if e <= t), default=None)
                        speaking = any(s <= t < e for s, e in spans)
                        if last is not None and not speaking and t - last >= early:
                            closed_at = t
                            await session.send_realtime_input(audio_stream_end=True)

            mic = asyncio.ensure_future(microphone())
            deadline = time.monotonic() + ends + 14
            try:
                while True:
                    try:
                        at, message = await reader.next(deadline)
                    except asyncio.TimeoutError:
                        break
                    now = at - began
                    content = message.server_content
                    if content and content.input_transcription and content.input_transcription.text:
                        words.append(content.input_transcription.text)
                        out["transcript_lag"] = round(now - ends, 2)
                    text, sound, complete = heard(message)
                    out["said"] += text
                    if sound and now < ends:
                        out["split"] = True
                    if sound and now >= ends and not out["answer"]:
                        out["answer"] = round(now - ends, 2)
                    if complete and now > ends and out["answer"]:
                        break
            finally:
                mic.cancel()
                reader.task.cancel()
            out["heard"], out["closed"] = "".join(words).strip(), round(closed_at - ends, 2) if closed_at else 0.0
    except Exception as error:
        out["error"] = scrub(error)
        gemini_keys.failed(env, error, model)
    return out


async def run(args) -> list[dict]:
    audio = {c[0]: request(c[2], args.hindi_voice if c[1] == "hi" else args.voice) for c in CASES if not args.cases or c[0] in args.cases}
    rows = []
    for number in range(args.trials):
        for case in CASES:
            if case[0] not in audio:
                continue
            ways = args.ways if number % 2 == 0 else args.ways[::-1]
            for way in ways:
                try:
                    row = await asyncio.wait_for(trial(args.model, way, case, audio[case[0]], args.hindi_voice), 60)
                except asyncio.TimeoutError:
                    row = {"way": way, "case": case[0], "error": "timed out", "answer": 0.0, "split": False}
                rows.append(row)
                print(json.dumps(row, ensure_ascii=False), flush=True)
                await asyncio.sleep(args.pause)
    print("\n| way | runs | median answer s | worst | cut in two | errors |\n|---|---|---|---|---|---|")
    for way in args.ways:
        got = [r for r in rows if r["way"] == way]
        times = [r["answer"] for r in got if r["answer"] and not r["split"]] or [0]
        print(f"| {way} | {len(got)} | {statistics.median(times):.2f} | {max(times):.2f} "
              f"| {sum(r['split'] for r in got)} | {sum(bool(r['error']) for r in got)} |")
    return rows


def main() -> None:
    from mint.core import config as mint_config

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ways", nargs="+", default=["vad700", "vad350", "early350"])
    parser.add_argument("--cases", nargs="+")
    parser.add_argument("--trials", type=int, default=2)
    parser.add_argument("--model", default=mint_config.MODEL)
    parser.add_argument("--voice", default="", help="a `say` voice for the English requests")
    parser.add_argument("--hindi-voice", default="Lekha")
    parser.add_argument("--pause", type=float, default=1.0)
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
