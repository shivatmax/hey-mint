# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The live transcript of a recording: `live.jsonl` in the meeting folder.

meeting_live.py already turns the new audio of you.wav / others.wav into text every ~45 s. Each chunk's text is
cut into short lines and appended here, one JSON object per line: {"t": seconds from the start, "who": "You" |
"Them", "text": "..."}. The Notes window reads it while the call goes on. It is rough on purpose (a small model
on 45-second pieces): the transcript written after the call stays the source of truth and never reads this file.

    append(folder, who, start, text) -> lines written     (the one writer: the live session of that recording)
    read(folder) -> [{"t", "who", "text"}]                 oldest first; partial / broken lines are skipped
    split_lines(text, start, seconds) -> [(t, text)]       a chunk's text as short lines with spread-out times
    last_ends(folder) -> {who: seconds}                    how far each track is already covered
    markdown(lines, recording) -> str                      what the Notes window draws (text as said: the page escapes it)

Crash safe: a line is one `write` on an O_APPEND descriptor, so a crash leaves at most one cut-off last line; the
next append first ends it with a newline, and readers skip lines that do not parse. Bounded: above MAX_BYTES the
file is rewritten (atomically) with only its newest half. Stdlib only; nothing here runs unless a live session writes.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
from pathlib import Path

log = logging.getLogger("mint.tools.meeting_live_log")

NAME = "live.jsonl"
MAX_BYTES = 400_000          # about 3 hours of talking; above it only the newest half is kept
MAX_LINES = 2500             # the most a reader returns (the newest)
MAX_LINE_CHARS = 280         # one line of the view
MAX_CHUNK_CHARS = 6000       # one chunk's text (a runaway model answer is cut)
WHO = ("You", "Them")
ROUGH = "Live, rough - the full transcript comes after the call."
GAP = "(not transcribed)"    # speech was heard but no text came back (budget used up, model error)
ROUGH_AFTER = "Live text, rough - the full transcript is being written."
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def path(folder) -> Path:
    return Path(folder) / NAME


def split_lines(text: str, start: float, seconds: float = 0.0) -> list[tuple[float, str]]:
    """A chunk's text as lines of at most MAX_LINE_CHARS, cut at sentence ends (else at spaces). Times are spread over
    `seconds` from `start` by how far into the text each line begins."""
    text = " ".join(str(text or "").split())[:MAX_CHUNK_CHARS]
    if not text:
        return []
    parts: list[str] = []
    for sentence in _SENTENCE.split(text):
        while len(sentence) > MAX_LINE_CHARS:
            cut = sentence.rfind(" ", 0, MAX_LINE_CHARS)
            cut = cut if cut > MAX_LINE_CHARS // 2 else MAX_LINE_CHARS
            parts.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if sentence:
            parts.append(sentence)
    lines: list[str] = []
    for part in parts:                           # join short neighbours: "Yes." "Okay." is not two lines
        if lines and len(lines[-1]) + 1 + len(part) <= MAX_LINE_CHARS // 2:
            lines[-1] += " " + part
        else:
            lines.append(part)
    out, at = [], 0
    for line in lines:
        out.append((round(float(start) + float(seconds) * at / len(text), 1), line))
        at += len(line) + 1
    return out


def _clean(record) -> dict | None:
    if not isinstance(record, dict):
        return None
    who, text = record.get("who"), record.get("text")
    try:
        t = float(record.get("t"))
    except (TypeError, ValueError):
        return None
    if who not in WHO or not isinstance(text, str) or not text.strip() or not (t == t) or t < 0 or t > 10 ** 7:
        return None
    out = {"t": round(t, 1), "who": who, "text": text.strip()[:MAX_LINE_CHARS]}
    try:
        end = float(record.get("e"))
        if end == end and t <= end <= 10 ** 7:
            out["e"] = math.floor(end * 1000) / 1000                     # where the audio chunk this line came from ended
    except (TypeError, ValueError):
        pass
    return out


def _ends_with_newline(p: Path) -> bool:
    try:
        size = p.stat().st_size
        if size == 0:
            return True
        with open(p, "rb") as f:
            f.seek(size - 1)
            return f.read(1) == b"\n"
    except OSError:
        return True


def _trim(p: Path) -> None:
    """Keep the newest half of the lines (atomic replace). Only the single writer calls this."""
    try:
        data = p.read_bytes()
        keep = data[len(data) // 2:]
        cut = keep.find(b"\n")
        keep = keep[cut + 1:] if cut >= 0 else b""
        tmp = p.with_name(f".{NAME}.{os.getpid()}.tmp")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(keep)
            tmp.replace(p)
        except OSError:
            tmp.unlink(missing_ok=True)                   # never leave the half-made copy behind
            raise
    except OSError:
        log.info("live log: could not trim", exc_info=True)


def append(folder, who: str, start: float, text: str, seconds: float = 0.0) -> int:
    """Add a chunk's lines. -> the number written (0 on any problem: the recording never depends on this)."""
    if who not in WHO:
        return 0
    end = float(start) + max(0.0, float(seconds))
    records = [_clean({"t": t, "who": who, "text": line, "e": max(end, t)})
               for t, line in split_lines(text, start, seconds)]
    body = "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in records if r)
    if not body:
        return 0
    p = path(folder)
    try:
        lead = "" if _ends_with_newline(p) else "\n"            # a crash left a cut-off line: end it first
        fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (lead + body).encode("utf-8"))
        finally:
            os.close(fd)
        if p.stat().st_size > MAX_BYTES:
            _trim(p)
    except OSError:
        log.info("live log: could not write", exc_info=True)
        return 0
    return body.count("\n")


def read(folder, limit: int = MAX_LINES) -> list[dict]:
    """The lines, oldest first (by time; equal times keep file order). Broken lines are skipped; never raises."""
    try:
        with open(path(folder), "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - MAX_BYTES * 2))
            raw = f.read()
    except OSError:
        return []
    out = []
    for chunk in raw.split(b"\n"):
        if not chunk.strip():
            continue
        try:
            record = _clean(json.loads(chunk.decode("utf-8")))
        except (ValueError, UnicodeDecodeError):
            continue
        if record:
            out.append(record)
    out.sort(key=lambda r: r["t"])
    return out[-limit:] if limit and len(out) > limit else out


def last_ends(folder) -> dict:
    """{"You": seconds, "Them": seconds}: how far into each track the file already covers (a restarted live worker
    starts after it instead of writing the same minute again). Sides with nothing are left out."""
    ends: dict = {}
    for r in read(folder):
        ends[r["who"]] = max(ends.get(r["who"], 0.0), r.get("e", r["t"]))
    return ends


def exists(folder) -> bool:
    try:
        return path(folder).stat().st_size > 0
    except OSError:
        return False


def stamp(seconds: float) -> str:
    seconds = int(max(0, seconds))
    h, rest = divmod(seconds, 3600)
    return f"{h}:{rest // 60:02d}:{rest % 60:02d}" if h else f"{rest // 60}:{rest % 60:02d}"


def markdown(lines: list[dict], recording: bool = True) -> str:
    """The page text: the "rough" notice, then one paragraph per line ("**Them** 1:05  text")."""
    note = ROUGH if recording else ROUGH_AFTER
    if not lines:
        wait = "Words appear here every half minute or so." if recording else "No live text was kept."
        return f"> {note}\n\n_{wait}_"
    body = "\n\n".join(f"**{r['who']}** `{stamp(r['t'])}`  {r['text']}" for r in lines)
    return f"> {note}\n\n{body}"
