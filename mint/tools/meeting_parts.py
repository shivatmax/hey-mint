# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A recording that went on in parts: MintRecorder died mid-call and was started again (meetings._restart_recorder).

Part 1 is the folder's own others.wav / you.wav. Part N (N >= 2) is folder/parts/N/{others,you}.wav with
folder/parts/N/part.json {"offset": seconds from the start of the recording to the start of that part}. join() puts
the parts together in order into others.wav / you.wav - silence over the gaps, so every sound is at its true time -
and is run by the after-call pipeline (meetings.process), also for a recording left over after Mint quit. It can be
interrupted at any point and run again.

The design (parts joined at the end, the restart policy) follows yogurt's crashPolicy.ts and capture.ts (MIT, see
THIRD_PARTY.md). Recorder WAVs are 16 kHz mono 16-bit, with a header patched about every 5 s: after a crash the header
is stale, so the data length is the file's size, never the header's.
"""

from __future__ import annotations

import json
import logging
import math
import os
import shutil
import struct
from pathlib import Path

log = logging.getLogger("mint.meeting_parts")

RATE = 16000
BYTES_PER_SECOND = RATE * 2
TRACKS = ("others", "you")
HEADER = 44
CHUNK = 1 << 20


def parts_root(folder: Path | str) -> Path:
    return Path(folder) / "parts"


def part_folder(folder: Path | str, number: int) -> Path:
    path = parts_root(folder) / str(number)
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_offset(part: Path, offset: float) -> None:
    """Atomic (temp file + rename): a crash never leaves a half-written part.json."""
    tmp = part / "part.json.tmp"
    tmp.write_text(json.dumps({"offset": round(float(offset), 3)}))
    os.replace(tmp, part / "part.json")


def has_parts(folder: Path | str) -> bool:
    return parts_root(folder).is_dir()


def current_track(path: Path | str) -> Path:
    """`path` is folder/<track>.wav (part 1). -> the same track's wav in the newest part that has one (a recording the
    recorder was restarted in), else `path`."""
    path = Path(path)
    root = parts_root(path.parent)
    try:
        numbers = sorted((int(p.name) for p in root.iterdir() if p.name.isdigit()), reverse=True)
    except OSError:
        return path
    for number in numbers:
        wav = root / str(number) / path.name
        if wav.is_file():
            return wav
    return path


def next_track(first: Path | str, current: Path | str) -> Path | None:
    """The track's wav of the part right after `current` (part 1 is `first`, folder/<track>.wav), None when there is
    none yet. Parts are stepped through in order, none skipped."""
    first, current = Path(first), Path(current)
    here = 1 if current == first else int(current.parent.name)
    root = parts_root(first.parent)
    try:
        later = sorted(int(p.name) for p in root.iterdir() if p.name.isdigit() and int(p.name) > here)
    except OSError:
        return None
    for number in later:
        wav = root / str(number) / first.name
        if wav.is_file():
            return wav
    return None


def _header(data_bytes: int) -> bytes:
    return (b"RIFF" + struct.pack("<I", 36 + data_bytes) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, RATE,
            BYTES_PER_SECOND, 2, 16) + b"data" + struct.pack("<I", data_bytes))


def _offset(part: Path) -> float | None:
    """Seconds from the recording's start to the part's, None when part.json is missing or unusable."""
    try:
        value = float(json.loads((part / "part.json").read_text()).get("offset"))
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return value if math.isfinite(value) and value > 0 else None


def _sources(folder: Path, name: str) -> list[tuple[float | None, Path]]:
    """[(offset seconds or None, wav)] in time (part number) order: part 1, then the parts that have this track. A
    part with no usable offset is still here (None): it is put right after the part before it, never dropped."""
    found: list[tuple[float | None, Path]] = []
    first = folder / f"{name}.wav"
    if first.is_file():
        found.append((0.0, first))
    numbers = sorted(int(p.name) for p in parts_root(folder).iterdir() if p.name.isdigit()) \
        if has_parts(folder) else []
    for number in numbers:
        part = parts_root(folder) / str(number)
        wav = part / f"{name}.wav"
        if wav.is_file():
            found.append((_offset(part), wav))
    return found


def _silence(out, count: int) -> None:
    block = bytes(CHUNK)
    while count > 0:
        step = min(count, CHUNK)
        out.write(block[:step])
        count -= step


def _build(folder: Path, name: str, tmp: Path | None = None) -> tuple[Path, int] | None:
    """Join one track into `tmp` (default folder/<name>.joined.wav) -> (path, data bytes), None when the track has no
    audio."""
    sources = _sources(folder, name)
    if not sources:
        return None
    tmp = tmp or folder / f"{name}.joined.wav"
    written = 0
    with open(tmp, "wb") as out:
        out.write(_header(0))
        for offset, wav in sources:
            gap = int(round(offset * RATE)) * 2 - written if offset is not None else 0
            if gap > 0:
                _silence(out, gap)
                written += gap
            length = max(0, (wav.stat().st_size - HEADER) // 2 * 2)
            with open(wav, "rb") as src:
                src.seek(HEADER)
                left = length
                while left > 0:
                    block = src.read(min(CHUNK, left))
                    if not block:
                        break
                    out.write(block)
                    written += len(block)
                    left -= len(block)
    return tmp, written


def _assemble(folder: Path, target) -> dict[str, tuple[Path, int]]:
    """Build every track into target(name) with equal lengths and a right header. -> {name: (path, bytes)}."""
    built = {name: _build(folder, name, target(name)) for name in TRACKS}
    built = {name: item for name, item in built.items() if item}
    longest = max([item[1] for item in built.values()] or [0])
    for name, (path, length) in list(built.items()):
        if length < longest:
            with open(path, "ab") as out:               # (like the recorder: both tracks end together)
                _silence(out, longest - length)
        with open(path, "r+b") as out:
            out.write(_header(longest))
        built[name] = (path, longest)
    return built


def snapshot(folder: Path | str, scratch: Path | str) -> float:
    """The parts so far (the recording goes on) joined into scratch/<track>.wav, the originals untouched.
    -> seconds."""
    scratch = Path(scratch)
    built = _assemble(Path(folder), lambda name: scratch / f"{name}.wav")
    return max([length for _p, length in built.values()] or [0]) / BYTES_PER_SECOND


def join(folder: Path | str) -> float:
    """Put the parts of the recording in `folder` together (see the module doc); nothing to do without parts.
    -> seconds of the joined recording (0.0 when there were no parts)."""
    folder = Path(folder)
    root = parts_root(folder)
    if not root.is_dir():
        return 0.0
    ready = root / "READY"
    leftovers = {name: folder / f"{name}.joined.wav" for name in TRACKS}
    if not ready.exists():
        for tmp in leftovers.values():
            tmp.unlink(missing_ok=True)
        _assemble(folder, lambda name: leftovers[name])
        ready.write_text("1")
    for name, tmp in leftovers.items():
        if tmp.exists():
            os.replace(tmp, folder / f"{name}.wav")
    seconds = 0.0
    for name in TRACKS:
        wav = folder / f"{name}.wav"
        if wav.exists():
            seconds = max(seconds, max(0, wav.stat().st_size - HEADER) / BYTES_PER_SECOND)
    for child in list(root.iterdir()):
        if child.name != "READY":
            shutil.rmtree(child, ignore_errors=True) if child.is_dir() else child.unlink(missing_ok=True)
    shutil.rmtree(root, ignore_errors=True)
    return round(seconds, 1)
