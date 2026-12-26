#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The guide's clip of Mint Video: the real app with the real engine, making three real videos. No window is ever shown: the checks'
program (mint-apps/video/Tests) draws the window into pictures while it works. The videos are little landscapes drawn here.

Run: <runtime python> guide/make_video_clip.py ENGINE.dmg       (HandBrakeCLI as Engine.swift names it; needs ffmpeg; about a minute)"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
FPS, WIDE = 12, 1440
LANDS = {"Holiday.mkv": (((250, 190, 120), (226, 104, 110)), (120, 60, 92), (255, 236, 190), 12),
         "Boat trip.mov": (((150, 214, 230), (238, 244, 226)), (28, 108, 130), (255, 255, 240), 7),
         "Night walk.avi": (((22, 28, 66), (92, 74, 130)), (16, 20, 44), (240, 240, 255), 9)}


def land(out: Path, sky, hill, sun, seconds: int) -> None:
    """Hills one behind the other, and a sun that goes over them."""
    w, h, rate = 1280, 720, 24
    pipe = subprocess.Popen(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(rate), "-i", "-",
                             "-f", "lavfi", "-i", "anoisesrc=a=0.02", "-t", str(seconds), "-vf", "scale=1920:1080", "-c:v",
                             "mpeg4" if out.suffix == ".avi" else "libx264", *(["-q:v", "3"] if out.suffix == ".avi" else ["-preset", "ultrafast", "-crf", "17"]), "-pix_fmt", "yuv420p", str(out)], stdin=subprocess.PIPE)
    x, y = np.arange(w), np.arange(h)[:, None]
    top, low = (np.array(c, float) for c in sky)
    ground = (top + (low - top) * (y / h)[..., None]) * np.ones((1, w, 1))
    for n in range(seconds * rate):
        t = n / rate / seconds
        frame = ground.copy()
        far = np.hypot(x - w * (0.2 + 0.55 * t), y - h * (0.42 - 0.18 * np.sin(np.pi * t)))
        frame += np.clip(1 - far / 420, 0, 1)[..., None] ** 2 * 70
        frame[far < 56] = sun
        for k in range(4):
            line = h * (0.52 + 0.12 * k) + 46 * np.sin(x / (210 - 30 * k) + 2 * k + t * (0.5 + 0.5 * k)) + 18 * np.sin(x / 71 + 5 * k + t * k)
            shade = np.array(low) * (0.62 - 0.2 * k) + np.array(hill, float) * (0.38 + 0.2 * k)
            frame = np.where((y > line)[..., None], shade, frame)
        pipe.stdin.write(np.clip(frame, 0, 255).astype(np.uint8).tobytes())
    pipe.stdin.close()
    assert pipe.wait() == 0


def main() -> None:
    engine = Path(sys.argv[1]).resolve()
    room = Path(tempfile.mkdtemp(prefix="convert-clip-"))
    try:
        videos, shots = room / "videos", room / "shots"
        videos.mkdir()
        shots.mkdir()
        for name, (sky, hill, sun, seconds) in LANDS.items():
            land(videos / name, sky, hill, sun, seconds)
        subprocess.run([sys.executable, str(ROOT / "scripts/mint_apps.py"), "test", "video"], check=True, stdout=subprocess.DEVNULL)
        subprocess.run([str(ROOT / "build/mint-apps/MintVideoTests")], check=True, env={**os.environ, "VIDEO_CHECK_ENGINE": str(engine),
                       "VIDEO_CHECK_VIDEOS": str(videos), "VIDEO_CHECK_PICTURES": str(shots), "VIDEO_CHECK_EVERY": "film"})
        files = sorted(shots.glob("*.png"))
        first = Image.open(files[0])
        w = 1240
        size = (w, round(first.height * w / first.width))
        tall = size[1] + 160
        tall += tall % 2
        # the soft wash of the guide's other clips, and the window's shadow and corners
        y = np.linspace(0, 1, tall)[:, None, None]
        wash = Image.fromarray((np.array((208, 240, 226)) * (1 - y) + np.array((196, 222, 246)) * y + np.zeros((1, WIDE, 1))).astype(np.uint8))
        spot = ((WIDE - size[0]) // 2, 74)
        shade = Image.new("L", wash.size, 0)
        ImageDraw.Draw(shade).rounded_rectangle((spot[0], spot[1] + 18, spot[0] + size[0], spot[1] + 18 + size[1]), 24, fill=90)
        wash.paste((20, 50, 50), mask=shade.filter(ImageFilter.GaussianBlur(26)))
        corners = Image.new("L", (size[0] * 2, size[1] * 2), 0)
        ImageDraw.Draw(corners).rounded_rectangle((0, 0, size[0] * 2 - 1, size[1] * 2 - 1), 40, fill=255)
        corners = corners.resize(size, Image.LANCZOS)
        out = ROOT / "guide/media/mint-video.mp4"
        pipe = subprocess.Popen(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDE}x{tall}", "-r", str(FPS), "-i", "-",
                                 "-c:v", "libx264", "-preset", "veryslow", "-crf", "25", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE)
        for n, file in enumerate(files):
            picture = Image.open(file).convert("RGB").resize(size, Image.LANCZOS)
            pen = ImageDraw.Draw(picture)
            for k, colour in enumerate(((255, 95, 87), (254, 188, 46), (40, 200, 64))):      # (the window's own buttons aren't part of what it draws)
                pen.ellipse((18 + 26 * k, 17, 34 + 26 * k, 33), fill=colour)
            whole = wash.copy()
            whole.paste(picture, spot, corners)
            pipe.stdin.write(whole.tobytes())
            if n == 0:
                whole.save(out.with_suffix(".jpg"), quality=84)
        pipe.stdin.close()
        assert pipe.wait() == 0
        print(f"{len(files)} pictures, {len(files) / FPS:.1f} s, {out.stat().st_size // 1024} KB")
    finally:
        shutil.rmtree(room, ignore_errors=True)


main()
