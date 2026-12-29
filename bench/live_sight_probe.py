# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""How sharply does a Live model see the second and third picture of a screen job?

The screen operator (screen/live_brain.py) sends its first picture as a user turn and every later one inside the answer
to the model's own function call. live_image_probe.py asks for one BIG word, which a thumbnail passes too. Here each
picture is drawn (never a screenshot): small print (a random code in 12, 14 and 18 px letters) and a small button without a
name in the element list, to be read and pointed at. Three ways of sending the later pictures:

    parts   inside the function response (what Mint does)
    turn    the function response without a picture, then the picture as a user turn
    before  the picture as an open user turn, then the function response

    .venv/bin/python bench/live_sight_probe.py --env-file ~/path/.env --model gemini-4-live --way parts --trials 4
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import random
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from live_image_probe import load_env, scrub  # noqa: E402

W, H = 1280, 832
SIZES = (12, 14, 18)
COLOURS = {"green": (40, 160, 80), "purple": (130, 60, 190), "orange": (235, 130, 30)}
SYSTEM = ("You read screenshots exactly. You never speak: you only call the function. For every screenshot call report "
          "with the three codes written on it, from top to bottom, and the middle of the small button of the colour asked "
          "for, 0-1000 across (x) and down (y) the screenshot. Unsure of a letter: your best guess.")


def font(size: int):
    from PIL import ImageFont
    for path in ("/System/Library/Fonts/Helvetica.ttc", "/System/Library/Fonts/Supplemental/Arial.ttf"):
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def screen(rng: random.Random) -> tuple[bytes, list[str], dict]:
    from PIL import Image, ImageDraw
    image = Image.new("RGB", (W, H), (250, 250, 251))
    draw = ImageDraw.Draw(image)
    for row in range(30, H - 20, 24):
        x = 30
        while x < W - 90:
            wide = rng.randint(20, 80)
            draw.rectangle([x, row, x + wide, row + 7], fill=(rng.randint(185, 215),) * 3)
            x += wide + rng.randint(8, 18)
    codes, at = [], {}
    for n, size in enumerate(SIZES):
        code = "".join(rng.choice("ABCDEFHJKLMNPRTUVWXY347") for _ in range(6))
        x, y = rng.randint(60, W - 260), 90 + n * 240 + rng.randint(0, 90)
        draw.rectangle([x - 10, y - 8, x + 170, y + size + 10], fill=(255, 255, 255))
        draw.text((x, y), f"Code: {code}", font=font(size), fill=(25, 25, 30))
        codes.append(code)
    for name, colour in COLOURS.items():
        x, y = rng.randint(40, W - 60), rng.randint(30, H - 40)
        draw.rounded_rectangle([x, y, x + 22, y + 16], radius=4, fill=colour)
        at[name] = ((x + 11) / W * 1000, (y + 8) / H * 1000)
    out = io.BytesIO()
    image.save(out, format="jpeg", quality=80)
    return out.getvalue(), codes, at


async def answer(session, seconds: float = 20.0) -> tuple:
    """(the function calls, input tokens of the turn, seconds)."""
    began, tokens = time.monotonic(), 0

    async def read():
        nonlocal tokens
        while True:
            async for message in session.receive():
                usage = getattr(message, "usage_metadata", None)
                if usage and usage.prompt_token_count:
                    tokens = int(usage.prompt_token_count)
                if message.tool_call and message.tool_call.function_calls:
                    return list(message.tool_call.function_calls)
    calls = await asyncio.wait_for(read(), seconds)
    return calls, tokens, time.monotonic() - began


async def job(client, args, seed: int) -> list[dict]:
    from google.genai import types
    number = {"type": "NUMBER"}
    settings = types.LiveConnectConfig(
        response_modalities=["AUDIO"], system_instruction=SYSTEM, media_resolution=getattr(types.MediaResolution, args.picture),
        tools=[types.Tool(function_declarations=[types.FunctionDeclaration(
            name="report", description="What the newest screenshot shows",
            parameters={"type": "OBJECT", "properties": {"codes": {"type": "ARRAY", "items": {"type": "STRING"}},
                                                         "x": number, "y": number}, "required": ["codes", "x", "y"]})])])
    rng, rows, calls = random.Random(seed), [], []
    async with client.aio.live.connect(model=args.model, config=settings) as session:
        for n in range(1, args.pictures + 1):
            jpeg, codes, places = screen(rng)
            colour = rng.choice(list(COLOURS))
            ask = f"Screenshot {n}. The small {colour} button. Call report."
            picture = types.Part.from_bytes(data=jpeg, mime_type="image/jpeg")
            if calls and args.way == "parts":
                await session.send_tool_response(function_responses=[types.FunctionResponse(
                    id=calls[0].id, name=calls[0].name, response={"result": "noted", "next": ask},
                    parts=[types.FunctionResponsePart(inline_data=types.FunctionResponseBlob(
                        mime_type="image/jpeg", data=jpeg))])])
            elif calls and args.way == "before":
                await session.send_client_content(turns=types.Content(role="user", parts=[picture]), turn_complete=False)
                await session.send_tool_response(function_responses=[types.FunctionResponse(
                    id=calls[0].id, name=calls[0].name, response={"result": "noted", "next": ask})])
            else:
                if calls:
                    await session.send_tool_response(function_responses=[types.FunctionResponse(
                        id=calls[0].id, name=calls[0].name, response={"result": "noted; the next screenshot follows"},
                        **({"scheduling": types.FunctionResponseScheduling.SILENT} if args.silent else {}))])
                await session.send_client_content(turns=types.Content(role="user", parts=[picture, types.Part(text=ask)]),
                                                  turn_complete=True)
            calls, tokens, took = await answer(session)
            said = calls[0].args or {}
            got = [str(c).upper().replace("CODE:", "").strip() for c in said.get("codes") or []]
            letters = [sum(a == b for a, b in zip(want, have, strict=False)) / 6
                       for want, have in zip(codes, got + [""] * 3, strict=False)]
            off = ((float(said.get("x") or 0) - places[colour][0]) * W / 1000,
                   (float(said.get("y") or 0) - places[colour][1]) * H / 1000)
            rows.append({"n": n, "letters": letters, "miss": (off[0] ** 2 + off[1] ** 2) ** 0.5, "tokens": tokens,
                         "s": round(took, 2)})
    return rows


async def main(args) -> int:
    from google import genai

    from mint.core import gemini_keys
    key = gemini_keys.keys()[args.key][1]
    client = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
    done = await asyncio.gather(*(job(client, args, args.seed + i) for i in range(args.trials)), return_exceptions=True)
    rows = [r for d in done if isinstance(d, list) for r in d]
    for d in done:
        if isinstance(d, BaseException):
            print("failed:", scrub(d))
    print(f"{args.model} {args.way}{' silent' if args.silent else ''} {args.picture}")
    for n in sorted({r["n"] for r in rows}):
        these = [r for r in rows if r["n"] == n]
        print(json.dumps({
            "picture": n, "runs": len(these),
            **{f"{px}px letters": f"{100 * statistics.mean(r['letters'][i] for r in these):.0f}%" for i, px in enumerate(SIZES)},
            "button hit (12 px)": f"{sum(r['miss'] <= 12 for r in these)}/{len(these)}",
            "miss px (median)": round(statistics.median(r["miss"] for r in these)),
            "input tokens": round(statistics.median(r["tokens"] for r in these)),
            "seconds": round(statistics.median(r["s"] for r in these), 1)}))
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--env-file", default="")
    p.add_argument("--model", default="gemini-4-live")
    p.add_argument("--way", choices=("parts", "turn", "before"), default="parts")
    p.add_argument("--silent", action="store_true", help="turn: the function response asks for no answer of its own")
    p.add_argument("--picture", default="MEDIA_RESOLUTION_MEDIUM")
    p.add_argument("--pictures", type=int, default=3)
    p.add_argument("--trials", type=int, default=4)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--key", type=int, default=0)
    a = p.parse_args()
    if a.env_file:
        load_env(a.env_file)
    sys.exit(asyncio.run(main(a)))
