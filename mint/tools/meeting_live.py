# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Live action suggestions during a call (Meetings v2, phase 4).

While a meeting records, every ~45 s the NEW audio of you.wav / others.wav (the recorder appends 16 kHz mono int16
continuously and patches the header only every 5 s, so sizes in the header are ignored: everything is computed from
the file size) is transcribed, kept in a rolling 3-minute "You:" / "Them:" window, and checked for action language
("create a ticket", "remind me", "send them the deck", "I'll do it by Friday"). Only when a cheap regex prefilter
fires does one small LLM call turn the window into a JSON suggestion; accepted ones are stored in the meeting's
items.json (source "live", status "suggested") and shown through `suggest_hook(text, item)` - "Create a Linear
ticket: login bug? Say 'OK, do it'". A voice "OK, do it" -> `approve_last()`; meeting_review.run executes it at the
end of the call (or at once with run_now).

    start(folder) / stop(folder) / active()      one daemon thread per recording
    last_suggestion() / approve_last() / dismiss_last() / pause() / resume() / status()
    suggest_hook                                 replaceable: fn(text, item)

Each tick's text is also appended to the meeting folder's live.jsonl (meeting_live_log.py) for the Notes window's
live transcript; the after-call transcript never reads it.

Everything is failure tolerant: nothing here can stop a recording; errors are logged and the loop backs off.
Prefs: meeting_live (True), meeting_live_every (45 s), meeting_live_budget (Gemini calls per minute, 4).
"""

from __future__ import annotations

import difflib
import json
import logging
import os
import re
import threading
import time
from array import array
from collections import deque
from pathlib import Path

log = logging.getLogger("mint.tools.meeting_live")

RATE = 16000
FRAME = 2                       # bytes per sample (int16 mono)
HEADER = 44
EVERY = 45.0
MIN_EVERY = 10.0
WINDOW_SECONDS = 180.0          # the rolling text window
MAX_SLICE = 120.0               # seconds of audio taken per track per tick (older audio is skipped after a stall)
MIN_CONFIDENCE = 0.6
MIN_GAP = 120.0                 # at most one suggestion per this many seconds
MAX_PER_MEETING = 8
APPROVAL_TTL = 600.0            # "OK, do it" works on a suggestion at most this old
GEMINI_PER_MINUTE = 4
LOUD = 120                      # mean absolute level of a 30 ms frame below which the frame counts as silence
FRAME_SECONDS = 0.03
MIN_VOICED = 0.3                # seconds of non-silent frames a slice needs before it is worth transcribing
TARGETS = ("reminders", "calendar", "linear", "notion", "todoist", "jira", "slack", "email", "agent", "note", "none")

_clock = time.monotonic         # replaceable in tests
_lock = threading.RLock()
_sessions: dict[str, Session] = {}
_last: dict = {"folder": None, "item": None, "at": 0.0, "text": ""}


# --- reading the tail of a growing WAV ---------------------------------------------------------------------------

class Tail:
    """New samples of a WAV that another process is still appending to. Header sizes are ignored (they lag by up
    to 5 s and are bogus after a crash): the data chunk's start is found in the first bytes, the end is the file
    size. A half frame stays for the next read; a missing file gives nothing; a different file in its place (new
    inode) or a shorter one starts again from its beginning; a non-WAV (the .m4a that replaces it) is ignored."""

    def __init__(self, path: Path):
        self.first = self.path = Path(path)       # (a restarted recorder writes later parts: see _follow)
        self.offset = 0                 # data bytes consumed
        self._ident: tuple | None = None
        self._start = HEADER
        self.last_start = 0.0           # seconds into the track where the last read_new() chunk began
        self.last_seconds = 0.0         # and how long it was

    def resume_at(self, seconds: float) -> None:
        """Start after this many seconds of the track (a restarted worker: what live.jsonl holds is not read again)."""
        self.offset = max(0, int(float(seconds) * RATE)) * FRAME

    def _follow(self) -> None:
        """The recorder died and was started again: read the newest part's file of this track from its beginning."""
        from mint.tools import meeting_parts
        newest = meeting_parts.current_track(self.first)
        if newest != self.path:
            self.path, self.offset, self._ident = newest, 0, None

    def _stat(self):
        try:
            return os.stat(self.path)
        except OSError:
            return None

    def _data_start(self, f) -> int | None:
        f.seek(0)
        head = f.read(256)
        if len(head) < HEADER or head[:4] != b"RIFF" or head[8:12] != b"WAVE":
            return None
        at = head.find(b"data", 12)
        return at + 8 if at >= 0 else HEADER

    def read_new(self, limit_seconds: float = MAX_SLICE) -> bytes:
        """The new whole frames since the last call (at most `limit_seconds` of the newest; the rest is skipped).
        When a newer part of the recording has begun, the rest of the old part comes first, then the new one."""
        from mint.tools import meeting_parts
        later = meeting_parts.next_track(self.first, self.path)
        if later is not None:
            data = self._read_path(limit_seconds)
            if data:
                return data
            self.path, self.offset, self._ident = later, 0, None       # one part at a time, none skipped
        return self._read_path(limit_seconds)

    def _read_path(self, limit_seconds: float) -> bytes:
        st = self._stat()
        if st is None:
            return b""
        ident = (st.st_ino, getattr(st, "st_dev", 0))
        try:
            with open(self.path, "rb") as f:
                if self._ident is not None and ident != self._ident:
                    self.offset = 0                      # swapped for another file
                self._ident = ident
                start = self._data_start(f)
                if start is None:
                    return b""
                self._start = start
                size = os.fstat(f.fileno()).st_size
                available = max(0, size - start)
                if available < self.offset:
                    self.offset = 0                      # truncated / rewritten shorter
                new = ((available - self.offset) // FRAME) * FRAME
                if new <= 0:
                    return b""
                take = min(new, int(limit_seconds * RATE) * FRAME)
                begin = self.offset + new - take
                f.seek(start + begin)
                data = f.read(take)
                self.last_start = begin / (RATE * FRAME)
                self.last_seconds = len(data) / (RATE * FRAME)
                self.offset += new if len(data) == take else begin + len(data) - (len(data) % FRAME)
                return data[:len(data) - (len(data) % FRAME)]
        except OSError as error:
            log.info("live tail %s: %s", self.path.name, error)
            return b""

    def skip_to_end(self) -> None:
        """Forget what is there now (paused / Low Power Mode: no catch-up burst afterwards)."""
        self._follow()
        st = self._stat()
        if st is not None and st.st_size > self._start:
            self.offset = ((st.st_size - self._start) // FRAME) * FRAME
            self._ident = (st.st_ino, getattr(st, "st_dev", 0))


def level(pcm: bytes) -> float:
    """Mean absolute level of int16 mono bytes, sampled (cheap, no numpy)."""
    if len(pcm) < FRAME:
        return 0.0
    samples = array("h")
    samples.frombytes(pcm[:len(pcm) - (len(pcm) % FRAME)])
    if os.sys.byteorder == "big":
        samples.byteswap()
    sample = samples[::16] or samples
    return sum(abs(s) for s in sample) / max(1, len(sample))


def has_speech(pcm: bytes) -> bool:
    """True when the slice holds at least MIN_VOICED seconds of frames louder than LOUD (30 ms frames, sampled).
    A few seconds of normal speech inside 45 s of silence passes; silence, room noise and a single click do not."""
    n = len(pcm) - (len(pcm) % FRAME)
    if n < FRAME:
        return False
    samples = array("h")
    samples.frombytes(pcm[:n])
    if os.sys.byteorder == "big":
        samples.byteswap()
    size = max(1, int(RATE * FRAME_SECONDS))
    need = max(1, round(MIN_VOICED / FRAME_SECONDS))
    voiced = 0
    for at in range(0, len(samples), size):
        frame = samples[at:at + size:8] or samples[at:at + size]
        if frame and sum(abs(s) for s in frame) / len(frame) >= LOUD:
            voiced += 1
            if voiced >= need:
                return True
    return False


def wav_bytes(pcm: bytes) -> bytes:
    n = len(pcm)
    return (b"RIFF" + (36 + n).to_bytes(4, "little") + b"WAVEfmt " + (16).to_bytes(4, "little") +
            (1).to_bytes(2, "little") + (1).to_bytes(2, "little") + RATE.to_bytes(4, "little") +
            (RATE * 2).to_bytes(4, "little") + (2).to_bytes(2, "little") + (16).to_bytes(2, "little") +
            b"data" + n.to_bytes(4, "little") + pcm)


# --- transcribing a slice ----------------------------------------------------------------------------------------

_gemini_calls: deque = deque()
_gemini_lock = threading.Lock()         # sessions share the budget: every touch of _gemini_calls is under this


def _gemini_allowed(now: float) -> bool:
    from mint.core import prefs
    per_minute = int(prefs.get("meeting_live_budget") or GEMINI_PER_MINUTE)
    with _gemini_lock:
        while _gemini_calls and now - _gemini_calls[0] > 60:
            _gemini_calls.popleft()
        if len(_gemini_calls) >= per_minute:
            return False
        _gemini_calls.append(now)
        return True


_refused = threading.local()    # set when transcribe_pcm skipped speech because the Gemini budget was used up


def transcribe_pcm(pcm: bytes, who: str) -> str:
    """Text of 16 kHz int16 mono bytes: local model when one is ready (nothing leaves the Mac), else Gemini within
    a per-minute budget ("" when over it). Silence costs nothing. Replaceable."""
    if not has_speech(pcm):
        return ""
    from mint.core import prefs
    try:
        prefs.check_file()          # Mint Lite runs this in a process of its own: "On this Mac" chosen during the call counts
    except Exception:
        log.debug("live: the settings file", exc_info=True)
    choice = str(prefs.get("meeting_transcriber") or "auto")
    try:
        from mint.voice import local_speech
        local = choice == "local" or (choice == "auto" and local_speech.ready() and
                                      local_speech.speaks(prefs.get("speech_language")))
    except Exception:
        local = False
    if local:
        from mint.voice import local_speech
        heard = local_speech.transcribe(pcm, language=str(prefs.get("speech_language") or "auto"))
        return " ".join(str(heard.get("text") or "").split())
    if not _gemini_allowed(_clock()):
        log.info("live: Gemini budget used up this minute; slice skipped")
        _refused.flag = True
        return ""
    from google.genai import types

    from mint.core.llm import generate
    from mint.tools.video import TRANSCRIBE_MODELS
    text, _model = generate([types.Part.from_bytes(data=wav_bytes(pcm), mime_type="audio/wav"),
                             ("Transcribe this speech verbatim as plain text on one line. If there is no clear "
                              "speech, reply with nothing.")], TRANSCRIBE_MODELS)
    return " ".join(text.split())


# --- action language ---------------------------------------------------------------------------------------------

_TOOLS = r"(?:linear|jira|notion|todoist|asana|trello|clickup|github|reminders?|calendar|slack|ticket|issue|task)"
_DAY = (r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|tonight|next week|next month|"
        r"end of (?:the )?(?:day|week|month)|eod|eow|today|the weekend)")
_PATTERNS = [
    re.compile(r"\b(?:create|creating|file|filing|open|opening|raise|raising|log|logging|make|making|cut|write|"
               r"put in|set up)\b[^.?!]{0,30}\b(?:ticket|issue|bug|task|story|card)\b", re.IGNORECASE),
    re.compile(r"\b(?:add|adding|put|track|log)\b[^.?!]{0,40}\b(?:to|in|into|on)\s+(?:the\s+|our\s+|my\s+)?" +
               _TOOLS + r"\b", re.IGNORECASE),
    re.compile(r"\bremind (?:me|us|them|him|her)\b|\bset (?:a |an )?reminder\b", re.IGNORECASE),
    re.compile(r"\b(?:send|sending|email|forward|share|shoot|drop)\b(?:\s+\w+){0,2}?\s+(?:the |a |an |my |our |that )?"
               r"(?:deck|slides?|notes|recap|summary|email|e-?mail|doc|document|proposal|invoice|contract|link|"
               r"report|follow-?up|invite|message)\b", re.IGNORECASE),
    re.compile(r"\bsend (?:them|him|her|you|me|us)\b", re.IGNORECASE),
    re.compile(r"\b(?:schedule|scheduling|book|booking|set up|setup|arrange|put)\b[^.?!]{0,25}\b(?:follow-?up|"
               r"meeting|call|catch-?up|sync|demo|check-?in|time)\b", re.IGNORECASE),
    re.compile(r"\bfollow(?:ing)? up with\b|\bcircle back with\b|\bping (?:him|her|them|\w+) (?:about|on)\b", re.IGNORECASE),
]
_COMMIT = re.compile(r"\b(?:i'?ll|i will|you'?ll|you will|can you|could you|will you|would you|we'?ll|we will|"
                     r"let'?s|i can|i'?m going to|you need to|i need to|we need to)\b", re.IGNORECASE)
_DEADLINE = re.compile(r"\b(?:by|before|until|on|this|next)\s+(?:the\s+)?" + _DAY + r"|\b" + _DAY + r"\b", re.IGNORECASE)


def needs_action(text: str) -> bool:
    """Cheap prefilter: does this text sound like someone asking for / promising something Mint could do?"""
    text = " ".join(str(text or "").split())
    if len(text) < 8:
        return False
    if any(p.search(text) for p in _PATTERNS):
        return True
    for sentence in re.split(r"(?<=[.?!])\s+", text):
        if _COMMIT.search(sentence) and _DEADLINE.search(sentence) and re.search(
                r"\b(?:send|get|have|finish|review|share|do|write|prepare|draft|fix|ship|update|check|call|email|"
                r"look|deliver|submit|sort|circulate|schedule|book|follow)\b", sentence, re.IGNORECASE):
            return True
    return False


# --- the model's answer ------------------------------------------------------------------------------------------

PROMPT_LLM = """You watch a live call for things the user's assistant could do right now. Today is {today}.
Lines starting "You:" are the user, "Them:" the other people. The latest lines are at the bottom.

{window}

Is there ONE clear, concrete action somebody just asked for or promised that the assistant can do - create a ticket
or task, set a reminder, send a document or email, schedule a follow-up, add something to a tool? Ignore small talk,
vague ideas and things already finished. Never invent an owner, due date, tool or name that wasn't said (use null).
Reply with the JSON only: {{"text": "<short action, 3-10 words>", "owner": "You"|"<name said>"|null,
"due": "YYYY-MM-DD"|null, "target": one of {targets}, "detail": "<team, project, recipient, channel or empty>",
"quote": "<the words said>", "confidence": 0.0-1.0}}
When there is no such action reply {{"text": "", "confidence": 0}}."""


def ask(prompt: str):
    """One small model call -> parsed JSON (or None). Replaceable."""
    from mint.core.llm import think
    return think(prompt, json=True, kind="meeting_live")


def parse_suggestion(answer) -> dict | None:
    """The model's answer (dict / list / JSON text / garbage) -> a clean suggestion dict, or None."""
    if isinstance(answer, (str, bytes)):
        text = answer.decode() if isinstance(answer, bytes) else answer
        try:
            from mint.core.llm import parse_json
            answer = parse_json(text)
        except Exception:
            return None
    if isinstance(answer, list):
        answer = next((a for a in answer if isinstance(a, dict)), None)
    if not isinstance(answer, dict):
        return None
    text = " ".join(str(answer.get("text") or "").split())[:200]
    if not text:
        return None
    try:
        confidence = float(answer.get("confidence"))
    except (TypeError, ValueError):
        return None
    if not 0 <= confidence <= 1.0 or confidence < MIN_CONFIDENCE:
        return None
    target = str(answer.get("target") or "none").strip().lower()
    if target not in TARGETS:
        target = "none"
    due = str(answer.get("due") or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
        due = ""
    owner = " ".join(str(answer.get("owner") or "").split())[:60]
    return {"text": text, "owner": owner or None, "due": due or None, "target": target,
            "detail": " ".join(str(answer.get("detail") or "").split())[:200],
            "quote": " ".join(str(answer.get("quote") or "").split())[:300], "confidence": confidence}


def _norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def similar(a: str, b: str) -> bool:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    if a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.72:
        return True
    sa, sb = set(a.split()), set(b.split())
    return len(sa & sb) / max(1, min(len(sa), len(sb))) >= 0.75 and len(sa & sb) >= 2


# --- items store (meeting_items is built in parallel: lazy, with a tiny fallback) --------------------------------

def _items_module():
    try:
        from mint.tools import meeting_items
        return meeting_items
    except Exception:
        try:
            from mint.tools.registry import items as meeting_items  # restructured package
            return meeting_items
        except Exception:
            return None


def _fallback_load(folder: Path) -> dict:
    try:
        data = json.loads((Path(folder) / "items.json").read_text())
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data
    except (OSError, ValueError):
        pass
    return {"version": 1, "meeting": Path(folder).name, "items": []}


def _fallback_save(folder: Path, data: dict) -> None:
    path = Path(folder) / "items.json"
    tmp = path.with_name(f"items.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    tmp.replace(path)


def items_add(folder: Path, item: dict) -> dict:
    mod = _items_module()
    if mod is not None and hasattr(mod, "add"):
        return mod.add(folder, item) or item
    with _lock:
        data = _fallback_load(folder)
        number = max([int(i.get("n") or 0) for i in data["items"]] + [0]) + 1
        item = {"id": f"i{number}", "n": number, **item}
        data["items"].append(item)
        _fallback_save(folder, data)
        return item


def items_update(folder: Path, item_id: str, **fields) -> None:
    mod = _items_module()
    if mod is not None and hasattr(mod, "update"):
        mod.update(folder, item_id, **fields)
        return
    with _lock:
        data = _fallback_load(folder)
        for i in data["items"]:
            if i.get("id") == item_id:
                i.update(fields)
        _fallback_save(folder, data)


def items_transition(folder: Path, item_id: str, allowed: tuple, **fields) -> tuple[bool, str | None]:
    """Under the items lock: re-read the item and, only when its CURRENT status is in `allowed`, apply `fields`
    (any key, e.g. "hold"). -> (changed, current status or None when the item is gone)."""
    mod = _items_module()
    if mod is not None and hasattr(mod, "load") and hasattr(mod, "save"):
        lock, load, save = getattr(mod, "_locked", None) or (lambda f: _lock), mod.load, mod.save
    else:
        lock, load, save = (lambda f: _lock), _fallback_load, _fallback_save
    import datetime as dt
    with lock(folder), _lock:
        data = load(folder)
        item = next((i for i in data.get("items") or [] if i.get("id") == item_id), None)
        if item is None:
            return False, None
        current = item.get("status") or "suggested"
        if current not in allowed:
            return False, current
        item.update(fields)
        item["updated"] = dt.datetime.now().isoformat(timespec="seconds")
        save(folder, data)
        return True, current


def items_texts(folder: Path) -> list[str]:
    try:
        mod = _items_module()
        data = mod.load(folder) if mod is not None and hasattr(mod, "load") else _fallback_load(folder)
        return [str(i.get("text") or "") for i in (data.get("items") or [])]
    except Exception:
        return []


# --- telling the user --------------------------------------------------------------------------------------------

_LABEL = {"linear": "Create a Linear ticket", "jira": "Create a Jira ticket", "notion": "Add to Notion",
          "todoist": "Add to Todoist", "reminders": "Set a reminder", "calendar": "Schedule", "slack": "Send on Slack",
          "email": "Send an email", "agent": "Do", "note": "Note", "none": "Do"}


def prompt_text(item: dict) -> str:
    label = _LABEL.get(str(item.get("target")), "Do")
    due = f" (by {item['due']})" if item.get("due") else ""
    from mint.core import prefs
    if not prefs.assistant():                       # nobody to say it to: the review after the call has the tasks
        return f"For after the call - {label}: {item.get('text', '')}{due}"
    how = "Say 'OK, do it'" if prefs.voice() else "Type 'OK, do it' in the chat"
    return f"{label}: {item.get('text', '')}{due}? {how}"


def _default_hook(text: str, item: dict) -> None:
    """A macOS notification through the helper Mint already has (skills.notify). The lead can swap this for the
    pill / island chip: `meeting_live.suggest_hook = fn(text, item)`."""
    from mint.tools import everyday as skills
    skills.notify("Mint", text)


suggest_hook = _default_hook


def _show(text: str, item: dict) -> None:
    try:
        suggest_hook(text, item)
    except Exception:
        log.info("suggest hook failed", exc_info=True)


# --- one recording -----------------------------------------------------------------------------------------------

class Session:
    def __init__(self, folder: Path, clock=None):
        self.folder = Path(folder)
        self.clock = clock or (lambda: _clock())
        self.started = self.clock()
        self.you = Tail(self.folder / "you.wav")
        self.them = Tail(self.folder / "others.wav")
        self.window: deque = deque()            # (time, who, text)
        self.suggested: list[str] = []          # texts shown this meeting (dedupe)
        self.count = 0
        self.last_at = -1e9
        self.paused = False
        self.failures = 0
        self.thread: threading.Thread | None = None
        self.stop_event = threading.Event()
        self.stopped = False
        self.gate = threading.Lock()            # stop() and the add-and-announce step exclude each other
        self.ticks = 0
        self.model_error = False                # the last tick's model call raised (offline): back off
        self.over_ticks = 0                     # consecutive ticks the recording looked finished
        self.gaps: set[str] = set()             # sides whose last slice had speech but gave no text
        self._resume()
        self.seen_wav = any((self.folder / n).exists() for n in ("you.wav", "others.wav"))

    def _resume(self) -> None:
        """A worker restarted mid-call: continue after what live.jsonl already holds."""
        try:
            from mint.tools import meeting_live_log
            for who, tail in (("You", self.you), ("Them", self.them)):
                end = meeting_live_log.last_ends(self.folder).get(who)
                if end:
                    tail.resume_at(end)
        except Exception:
            log.info("live: could not read the live text kept so far", exc_info=True)

    # -- the loop
    def every(self) -> float:
        from mint.core import prefs
        try:
            return max(MIN_EVERY, float(prefs.get("meeting_live_every") or EVERY))
        except (TypeError, ValueError):
            return EVERY

    def run(self) -> None:
        delay = self.every()
        while not self.stop_event.wait(delay):
            try:
                self.model_error = False
                self.tick()
                if self.model_error:            # a failed model call is a failure, unlike "no action found"
                    self.failures += 1
                    delay = self.every() * (2 ** min(self.failures, 4))
                else:
                    self.failures = 0
                    delay = self.every()
            except Exception:
                self.failures += 1
                log.info("live tick failed (%d)", self.failures, exc_info=True)
                delay = self.every() * (2 ** min(self.failures, 4))     # back off, never crash the recording
            if self._recording_over():
                log.info("live: the recording in %s ended; stopping", self.folder.name)
                self._end()
                return

    def _recording_over(self) -> bool:
        """True after more than 2 ticks in a row of: meta.json status no longer recording / recorded, or the WAVs
        that existed are both gone (replaced by the m4a)."""
        wavs = [(self.folder / n).exists() for n in ("you.wav", "others.wav")]
        if any(wavs):
            self.seen_wav = True
        status = str(_meta(self.folder).get("status") or "").lower()
        over = (bool(status) and status not in ("recording", "recorded")) or (self.seen_wav and not any(wavs))
        self.over_ticks = self.over_ticks + 1 if over else 0
        return self.over_ticks > 2

    def _end(self) -> None:
        with self.gate:
            self.stopped = True
        self.stop_event.set()
        with _lock:
            if _sessions.get(str(self.folder)) is self:
                del _sessions[str(self.folder)]

    def tick(self) -> dict | None:
        """One round: new audio -> text -> window -> (prefilter -> model) -> a suggestion or None."""
        self.ticks += 1
        if self.stopped:
            return None
        if not live_enabled() or self.paused or _low_power():
            self.you.skip_to_end()
            self.them.skip_to_end()
            return None
        now = self.clock()
        mine = self._text(self.you, "You")
        theirs = self._text(self.them, "Them")
        spans = {"You": (self.you.last_start, self.you.last_seconds),
                 "Them": (self.them.last_start, self.them.last_seconds)}
        if self.stopped:
            return None
        if mine and theirs and _echo(mine, theirs):
            mine = ""                          # the call playing through the speakers into the microphone
        from mint.tools.meeting_live_log import GAP
        chunks = []
        for who, text in (("Them", theirs), ("You", mine)):
            chunks.append((who, text or (GAP if who in self.gaps else "")))
        self._log(spans, chunks)
        for who, text in (("Them", theirs), ("You", mine)):
            if text:
                self.window.append((now, who, text))
        while self.window and now - self.window[0][0] > WINDOW_SECONDS:
            self.window.popleft()
        fresh = " ".join(t for t in (mine, theirs) if t)
        if not fresh or not needs_action(fresh):
            return None
        return self.suggest(now)

    def _log(self, spans: dict, chunks) -> None:
        """Keep this tick's text for the live view (live.jsonl; see meeting_live_log). Never raises."""
        try:
            from mint.tools import meeting_live_log
            for who, text in chunks:
                if text:
                    with self.gate:
                        if self.stopped:
                            return
                        start, seconds = spans.get(who, (0.0, 0.0))
                        meeting_live_log.append(self.folder, who, start, text, seconds)
        except Exception:
            log.info("live: could not keep the live text", exc_info=True)

    def _text(self, tail: Tail, who: str) -> str:
        self.gaps.discard(who)
        pcm = tail.read_new()
        if not pcm:
            return ""
        _refused.flag = False
        try:
            text = transcribe_pcm(pcm, who).strip()
            failed = False
        except Exception:
            log.info("live transcribe %s failed", who, exc_info=True)
            text, failed = "", True
        if not text and (failed or getattr(_refused, "flag", False)) and has_speech(pcm):
            self.gaps.add(who)                  # a marker in the live view, not a silent hole
        return text

    # -- suggesting
    def window_text(self) -> str:
        return "\n".join(f"{who}: {text}" for _t, who, text in self.window)

    def suggest(self, now: float) -> dict | None:
        if self.count >= MAX_PER_MEETING or now - self.last_at < MIN_GAP:
            return None
        import datetime as dt
        today = dt.datetime.now().astimezone().date()
        prompt = PROMPT_LLM.format(today=f"{today.isoformat()} ({today:%A})", window=self.window_text(),
                                   targets="|".join(TARGETS))
        try:
            found = parse_suggestion(ask(prompt))
        except Exception:
            log.info("live model call failed", exc_info=True)
            self.model_error = True
            return None
        if not found or self.stopped:
            return None
        known = self.suggested + items_texts(self.folder)
        if any(similar(found["text"], k) for k in known):
            return None
        item = {**found, "at": round(now - self.started, 1), "source": "live", "status": "suggested"}
        item.pop("confidence", None)
        with self.gate:
            if self.stopped:
                return None
            try:
                item = items_add(self.folder, item)
            except Exception:
                log.info("live: could not store the suggestion", exc_info=True)
                return None
            self.suggested.append(found["text"])
            self.count += 1
            self.last_at = now
            with _lock:
                _last.update(folder=self.folder, item=item, at=now, text=found["text"])
        _show(prompt_text(item), item)
        return item


def _meta(folder) -> dict:
    try:
        data = json.loads((Path(folder) / "meta.json").read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _echo(mine: str, theirs: str) -> bool:
    a, b = set(_norm(mine).split()), set(_norm(theirs).split())
    return bool(a) and len(a & b) / len(a) >= 0.75 and len(a) <= len(b)


def live_enabled() -> bool:
    from mint.core import prefs
    return prefs.get("meeting_live") is not False


def _low_power() -> bool:
    try:
        from mint.core import powerstate
        return bool(powerstate.low_power())
    except Exception:
        return False


# --- public API --------------------------------------------------------------------------------------------------

def start(folder) -> bool:
    """Begin watching this recording. False when off (pref, Low Power Mode) or already running."""
    try:
        if not live_enabled():
            return False                    # Low Power Mode is handled by tick (skips), so charging later works
        key = str(folder)
        with _lock:
            if key in _sessions:
                return False
            session = Session(Path(folder))
            session.thread = threading.Thread(target=session.run, name="mint-meeting-live", daemon=True)
            _sessions[key] = session
        session.thread.start()
        return True
    except Exception:
        log.info("live start failed", exc_info=True)
        return False


def stop(folder=None, wait: bool | None = None) -> None:
    """Stop watching (one folder, or all): signal and return (threads are daemons; `stopped` blocks late writes).
    A bounded join happens only off the main thread by default (wait=True forces it, wait=False never joins)."""
    with _lock:
        keys = [str(folder)] if folder is not None else list(_sessions)
        sessions = [_sessions.pop(k) for k in keys if k in _sessions]
    for s in sessions:
        with s.gate:
            s.stopped = True
        s.stop_event.set()
    if wait is None:
        wait = threading.current_thread() is not threading.main_thread()
    if wait:
        for s in sessions:
            if s.thread is not None and s.thread is not threading.current_thread():
                s.thread.join(timeout=2.0)


def run_worker(folder) -> int:
    """The live worker process: watch this recording until it ends (the session stops itself when the recording is
    over) or SIGTERM arrives, then return 0."""
    import signal
    term = threading.Event()
    previous = {}
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            previous[sig] = signal.signal(sig, lambda *_: term.set())
        except (ValueError, OSError):       # not the main thread
            pass
    try:
        start(folder)
        with _lock:
            session = _sessions.get(str(folder))
        while session is not None and session.thread is not None and session.thread.is_alive() and not term.is_set():
            session.thread.join(0.2)
    finally:
        stop(folder, wait=False)
        for sig, handler in previous.items():
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError):
                pass
    return 0


def active() -> list[str]:
    with _lock:
        return list(_sessions)


def pause() -> int:
    with _lock:
        for s in _sessions.values():
            s.paused = True
        return len(_sessions)


def resume() -> int:
    with _lock:
        for s in _sessions.values():
            s.paused = False
        return len(_sessions)


def _meetings_root() -> Path | None:
    """Where the meeting folders live (lazy import; replaceable in tests)."""
    try:
        from mint.tools import meetings
        return Path(meetings.meetings_root())
    except Exception:
        return None


def current_folder() -> Path | None:
    """The folder being recorded now (meta status "recording", the newest such), else the newest folder."""
    root = _meetings_root()
    try:
        folders = [d for d in root.iterdir() if d.is_dir()] if root is not None else []
    except OSError:
        return None
    newest, recording = None, None
    for d in folders:
        try:
            mtime = d.stat().st_mtime
        except OSError:
            continue
        if newest is None or mtime > newest[0]:
            newest = (mtime, d)
        if str(_meta(d).get("status") or "").lower() == "recording" and (recording is None or mtime > recording[0]):
            recording = (mtime, d)
    found = recording or newest
    return found[1] if found else None


def _age_of(folder: Path, item: dict) -> float | None:
    import datetime as dt
    try:
        return max(0.0, (dt.datetime.now() - dt.datetime.fromisoformat(str(item["updated"]))).total_seconds())
    except (KeyError, TypeError, ValueError):
        try:
            return max(0.0, time.time() - (Path(folder) / "items.json").stat().st_mtime)
        except OSError:
            return None


def _persisted_last() -> dict | None:
    """The suggestion another process (the live worker) stored: the newest "live" item still "suggested", updated
    within APPROVAL_TTL, in the folder being recorded."""
    folder = current_folder()
    if folder is None:
        return None
    try:
        mod = _items_module()
        data = mod.load(folder) if mod is not None and hasattr(mod, "load") else _fallback_load(folder)
    except Exception:
        return None
    best = None
    for i in data.get("items") or []:
        if i.get("source") != "live" or (i.get("status") or "suggested") != "suggested":
            continue
        age = _age_of(folder, i)
        if age is None or age > APPROVAL_TTL:
            continue
        if best is None or age < best[0]:
            best = (age, i)
    if best is None:
        return None
    return {"folder": folder, "item": dict(best[1]), "at": _clock() - best[0], "text": str(best[1].get("text") or "")}


def last_suggestion() -> dict | None:
    """{"folder", "item", "at", "text"} of the newest suggestion: this process's, kept after the call ends, else
    the one the live worker process stored in the folder being recorded. None when there is none."""
    with _lock:
        if _last.get("item"):
            mine = dict(_last)
            if _clock() - float(mine["at"]) <= APPROVAL_TTL:
                return mine
        else:
            mine = None
    return _persisted_last() or mine


def _fresh_last() -> tuple[dict | None, str]:
    last = last_suggestion()
    if not last:
        return None, "NOT DONE: Mint has not suggested anything in this call."
    if _clock() - float(last["at"]) > APPROVAL_TTL:
        return None, f"NOT DONE: the suggestion \"{last['text']}\" is more than 10 minutes old; say what to do instead."
    return last, ""


def _call_ended(folder) -> bool:
    """No live session is watching this folder, or its meta.json says the recording is over."""
    with _lock:
        session = _sessions.get(str(folder))
    status = str(_meta(folder).get("status") or "").lower()
    if session is None:                     # the watcher may be another process: meta.json says
        return status not in ("recording", "recorded")
    return session.stopped or status in ("done", "partial", "failed")


def _stored_item(folder, item_id: str) -> dict | None:
    try:
        mod = _items_module()
        data = mod.load(folder) if mod is not None and hasattr(mod, "load") else _fallback_load(folder)
        return next((i for i in data.get("items") or [] if i.get("id") == item_id), None)
    except Exception:
        return None


def _refresh_cached(last: dict) -> dict:
    """Replace the cached suggestion with what the store says now (never a guess)."""
    fresh = _stored_item(last["folder"], last["item"]["id"])
    if fresh is not None:
        last["item"].clear()
        last["item"].update(fresh)
        with _lock:
            if _last.get("item") is not None and _last["item"].get("id") == fresh.get("id"):
                _last["item"] = {**fresh}
    return last["item"]


def approve_last(run_now: bool = False) -> str:
    """Mark the newest suggestion approved. meeting_review.run executes it at the end of the call - or now with
    run_now, or when the call is already over (nothing would run it later). Text starting DONE / DRAFT / NOT DONE /
    FAILED."""
    last, why = _fresh_last()
    if last is None:
        return why
    item, folder = last["item"], last["folder"]
    ended = not run_now and _call_ended(folder)
    run_now = run_now or ended
    fields = {"status": "approved"}
    if not run_now:
        fields["hold"] = "call_end"         # meeting_review.expire() leaves it alone; run_held(folder) runs it
    try:
        changed, current = items_transition(folder, item["id"], ("suggested",), **fields)
    except Exception as error:
        return f"FAILED: could not mark \"{last['text']}\" approved ({error})."
    if not changed:
        item["status"] = current or item.get("status")
        return f"NOT DONE: that one is already {current or 'gone'}."
    item["status"] = "approved"
    if not run_now:
        return f"DONE: approved \"{last['text']}\"; Mint will do it when the call ends."
    lead = "The call has ended, so I ran it now. " if ended else ""
    try:
        try:
            from mint.tools import meeting_review
        except ImportError:
            from mint.tools.registry import review as meeting_review
        if not callable(getattr(meeting_review, "run", None)):
            raise ImportError("no run")  # noqa: TRY004
    except Exception:
        return f"DONE: approved \"{last['text']}\"; the review module is not available, so it will run after the call."
    try:
        receipts = meeting_review.run(folder, [item["id"]])
    except Exception as error:
        log.info("live run_now failed", exc_info=True)
        return f"FAILED: approved \"{last['text']}\" but running it failed ({error}); it will be offered after the call."
    shown = _refresh_cached(last)
    lines = [str(r) for r in receipts or []]
    said = "; ".join(lines) if lines else f"ran \"{last['text']}\"."
    if any(r.lstrip().upper().startswith(("FAILED", "NOT DONE")) for r in lines):
        return f"FAILED: {lead}approved \"{last['text']}\" but it did not go through - {said}"    # never "DONE: FAILED"
    if any(r.lstrip().upper().startswith("DRAFT") for r in lines):
        return (f"DRAFT: {lead}Draft ready - NOT sent; say 'send {shown.get('n') or ''}'".replace("' ", "'")
                + f". {said}")
    return "DONE: " + lead + said


def dismiss_last() -> str:
    last = last_suggestion()
    if not last:
        return "NOT DONE: there is no suggestion to dismiss."
    try:
        changed, current = items_transition(last["folder"], last["item"]["id"], ("suggested",), status="skipped")
    except Exception as error:
        return f"FAILED: could not dismiss it ({error})."
    if not changed:
        return f"NOT DONE: that one is already {current or 'gone'}."
    last["item"]["status"] = "skipped"
    with _lock:
        if _last.get("item") is not None and _last["item"].get("id") == last["item"].get("id"):
            _last["item"] = {**last["item"]}
    return f"DONE: dismissed \"{last['text']}\"."


def status() -> str:
    with _lock:
        sessions = list(_sessions.values())
    if not sessions:
        return "Live suggestions are not running (no call is being recorded, or they are off)."
    parts = []
    for s in sessions:
        state = "paused" if s.paused else "listening"
        parts.append(f"{state}; {s.count} suggestion(s) so far in {s.folder.name}")
    last = last_suggestion()
    tail = f" Newest: \"{last['text']}\" ({last['item'].get('status')})." if last else ""
    return "Live suggestions: " + "; ".join(parts) + "." + tail


# --- the tool ----------------------------------------------------------------------------------------------------

def declarations():
    from google.genai import types
    return [types.FunctionDeclaration(
        name="meeting_live",
        description=("Live action suggestions during a recorded call. approve_last: the user said \"OK, do it\" / "
                     "\"yes, do that\" to what Mint just suggested (now=true to run it at once instead of after the "
                     "call); dismiss_last: \"no / skip that\"; pause / resume the suggestions; status."),
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "action": types.Schema(type=types.Type.STRING,
                                   enum=["status", "approve_last", "dismiss_last", "pause", "resume"]),
            "now": types.Schema(type=types.Type.BOOLEAN, description="approve_last: run it now, not at the end")},
            required=["action"]))]


def tool(args: dict) -> str:
    action = str(args.get("action") or "status").lower()
    if action == "approve_last":
        return approve_last(run_now=bool(args.get("now")))
    if action == "dismiss_last":
        return dismiss_last()
    if action == "pause":
        n = pause()
        return "DONE: live suggestions paused." if n else "NOT DONE: no call is being watched."
    if action == "resume":
        n = resume()
        return "DONE: live suggestions resumed." if n else "NOT DONE: no call is being watched."
    return status()


PROMPT = """Live suggestions during a call: Mint may announce "Create a Linear ticket: ...? Say 'OK, do it'". When the \
user answers "OK, do it" / "yes do that" / "go ahead" -> meeting_live action=approve_last (now=true only when they \
want it done immediately, otherwise it runs after the call); "no" / "skip that" / "not that" -> dismiss_last; "stop \
suggesting things" -> pause (resume to turn it back on); "what did you suggest" -> status. Report the result as it \
is: only say it was done when the result starts with DONE (a result starting DRAFT is NOT sent yet)."""

HANDLERS = {"meeting_live": tool}
