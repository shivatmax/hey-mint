# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint's meetings for other AI apps: a small read-only MCP server (Claude Desktop, Claude Code, Codex, Cursor...).

An AI app can list the meetings Mint recorded, read one meeting's notes, attendees and action items, read its
transcript a page at a time, and search all of them by keyword. It never writes or deletes anything, never opens the
recordings (no tool returns audio or video) and never touches Mint's settings or keys: it reads `meta.json`,
`notes.md`, `transcript.md` and `items.json` in the Meetings folder, nothing else.

Nothing runs until an AI app starts it (`python -m mint.tools.meetings_mcp`, MCP over stdio, one JSON-RPC message per
line); Mint doesn't have to be open. It imports only the standard library (no Mint modules, so no AppKit, no models),
and between two calls it does nothing. `--config` prints the entry to add to Claude Code or Codex,
`--desktop-config` the one for Claude Desktop. Settings can add or remove it for Claude Code and Codex in one click
(connect / disconnect below).

Tools (all read-only): list_meetings, get_meeting, get_transcript, search_meetings. A meeting's `id` is the name of
its folder, as list_meetings gives it.

The tool names and the idea follow yogurt's MCP server (MIT); the code is Mint's own.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import stat
import sys
import time
from pathlib import Path

PROTOCOL = "2025-06-18"
SUPPORTED = ("2025-06-18", "2025-03-26", "2024-11-05")
NAME = "mint-meetings"

MAX_FILE = 8 * 1024 * 1024       # a notes / transcript file is read at most this far (bytes)
MAX_REPLY = 60_000               # characters in one tool answer; the rest is paged
SCAN_LIMIT = 2000                # folders looked at per call; a longer scan stops and gives a cursor (resume_after)
TURNS_DEFAULT, TURNS_MOST = 150, 500
LIST_DEFAULT, LIST_MOST = 20, 100
SEARCH_DEFAULT, SEARCH_MOST = 10, 50
SNIPPETS = 3
MAX_PEOPLE = 100                 # attendees returned per meeting
MAX_TURN = 4000                  # characters of one transcript turn
MAX_ITEMS = 2000                 # action items returned per meeting
PEOPLE_ROOM = 12000               # characters (as written out) of attendees in a get_meeting reply
SUMMARY_PEOPLE_ROOM = 3000       # ... and in each meeting of a list / search
BUDGET = 5.0                     # seconds a list / search may spend reading folders; then it stops and says so


# --- where the meetings are (read-only: nothing is created) ------------------------------------------------------

def _settings_file() -> Path:
    return Path(__file__).resolve().parents[2] / "settings.json"


def _creatable(folder: Path) -> bool:
    """Could Mint make this folder (as config.storage does with mkdir -p)? Looked at without making it."""
    here = folder
    while True:
        if here.is_dir():
            return os.access(here, os.W_OK | os.X_OK)
        if here.exists() or here.parent == here:
            return False                            # a file is in the way
        here = here.parent


def meetings_root() -> Path:
    """The Meetings folder Mint writes to (config.storage): Settings > Storage (settings.json), else
    ~/Documents/Mint; where the chosen folder can't be used, Mint falls back to ~/Documents/Mint and so do we.
    $MINT_MEETINGS_DIR overrides all that for this server only (tests, trying it on a copy): Mint itself never reads
    it. Nothing is created here."""
    explicit = os.environ.get("MINT_MEETINGS_DIR", "").strip()
    if explicit:
        return Path(os.path.expanduser(explicit))
    default = Path.home() / "Documents" / "Mint" / "Meetings"
    chosen = ""
    try:
        chosen = str(json.loads(_settings_file().read_text()).get("storage_folder") or "").strip()
    except (OSError, ValueError, RecursionError, AttributeError):
        pass
    if not chosen:
        return default
    folder = Path(os.path.expanduser(chosen)) / "Meetings"
    return folder if folder.is_dir() or _creatable(folder) else default


def _now() -> float:
    return time.monotonic()


class OutOfTime(Exception):
    """The scan's time budget ran out inside a folder (never in the first folder of a call: that one is finished, so
    every call moves on)."""


_clock = {"deadline": None}      # set by _walk once a call has finished its first folder; read by iter_turns
LINES_PER_CHECK = 4096           # iter_turns looks at the clock this often (lines)

_cut = {"files": False}           # set when a file was longer than MAX_FILE and only its start was read (for this call)


def _read(path: Path) -> str:
    """A plain file inside a meeting folder, or "" (a link, a pipe or anything else is never opened, so a link can't
    lead outside the folder and a pipe can't block)."""
    fd = -1
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return ""
        with os.fdopen(fd, "rb") as f:
            fd = -1
            data = f.read(MAX_FILE + 1)
            if len(data) > MAX_FILE:
                _cut["files"] = True
            return data[:MAX_FILE].decode("utf-8", "replace")
    except OSError:
        return ""
    finally:
        if fd >= 0:
            os.close(fd)


def _lines(text: str):
    """The lines of `text` one at a time (split at newlines), without building the list of them all."""
    at, end = 0, len(text)
    while at < end:
        stop = text.find("\n", at)
        stop = end if stop < 0 else stop
        yield text[at:stop]
        at = stop + 1


def _is_file(path: Path) -> bool:
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def _json(path: Path) -> dict:
    try:
        data = json.loads(_read(path))
    except (ValueError, RecursionError):            # (too deeply nested to read: as good as not JSON)
        return {}
    return data if isinstance(data, dict) else {}


def _folders() -> list[Path]:
    """Meeting folders, newest first (their names start with the date and time)."""
    root = meetings_root()
    try:
        names = [p for p in root.iterdir() if p.is_dir() and not p.is_symlink() and not p.name.startswith(".")]
    except OSError:
        return []
    return sorted(names, key=lambda p: p.name, reverse=True)


def _walk(after: str, state: dict):
    """The folders to look at, newest first, past the cursor `after` (a folder name; "" = from the start). Stops, with
    state["early"] set, once SCAN_LIMIT folders or BUDGET seconds are used (always after at least one folder, so every
    call moves on); state["last"] is then the last folder looked at: the next call's cursor. The names sort the same
    way every time, so a cursor stays valid when meetings come or go. The budget is also kept inside a folder's
    transcript (iter_turns raises OutOfTime): the caller then calls `ran_out(state)`, and the cursor is the folder
    before it, which comes again in the next call."""
    began, count = _now(), 0
    state["skipped"] = 0
    _clock["deadline"] = None
    try:
        for folder in _folders():
            if after and folder.name >= after:
                continue
            if count and (count >= SCAN_LIMIT or _now() - began >= BUDGET):
                state["early"] = True
                return
            state["before"] = state.get("last", "")
            count += 1
            state["last"] = folder.name
            if count > 1:
                _clock["deadline"] = began + BUDGET
            yield folder
    finally:
        _clock["deadline"] = None


def _ran_out(state: dict) -> None:
    """The folder being read ran out of the time: it is left for the next call (the cursor is the one before it)."""
    state["early"] = True
    state["last"] = state.get("before", "")


def _skipped(state: dict) -> None:
    state["skipped"] = state.get("skipped", 0) + 1


def _cursor(value) -> str:
    if value is None or value == "":
        return ""
    if not isinstance(value, str):
        raise Problem("resume_after must be a meeting id, as an earlier answer gave it.")
    return value


class Problem(Exception):
    """A tool call that can't be answered: its text goes back to the AI app as the tool's error."""


def _folder(meeting_id) -> Path:
    """The folder of an id from list_meetings. Only a direct sub-folder of the Meetings folder: no path tricks."""
    name = meeting_id if isinstance(meeting_id, str) else ""
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name or name.startswith("."):
        raise Problem("Unknown meeting id. Use an id from list_meetings.")
    folder = meetings_root() / name
    if folder.is_symlink() or not folder.is_dir():
        raise Problem("Unknown meeting id. Use an id from list_meetings.")
    return folder


# --- reading one meeting -----------------------------------------------------------------------------------------

def _local(when: dt.datetime) -> dt.datetime:
    """A time with a zone -> the same moment on this Mac's clock (naive); one without is already local."""
    return when.astimezone().replace(tzinfo=None) if when.tzinfo is not None else when


def _started(folder: Path, meta: dict) -> dt.datetime | None:
    try:
        return _local(dt.datetime.fromisoformat(str(meta["started"])))
    except (KeyError, ValueError, OverflowError, OSError):
        pass
    try:
        return dt.datetime.strptime(folder.name[:16], "%Y-%m-%d %H.%M")
    except ValueError:
        return None


def _finite(value) -> bool:
    """A real number that is safe to use: a finite float, or an int small enough to turn into one."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return abs(value) < 10 ** 15
    return isinstance(value, float) and math.isfinite(value)


def _clip(value, most: int = 300) -> str:
    text = value if isinstance(value, str) else (str(value) if _finite(value) else "")
    return text if len(text) <= most else text[:most] + "…"


def _event(meta: dict) -> dict:
    event = meta.get("event")
    return event if isinstance(event, dict) else {}


def _people(meta: dict, room: int = PEOPLE_ROOM) -> list[dict]:
    """The attendees, whatever shape meta.json has: at most MAX_PEOPLE, and at most `room` characters once written
    out (escapes count), so a list of odd names can't fill a reply."""
    people = _event(meta).get("attendees")
    out, used = [], 0
    for p in people if isinstance(people, list) else []:
        if len(out) >= MAX_PEOPLE:
            break
        if isinstance(p, dict) and (p.get("name") or p.get("email")):
            one = {"name": _clip(p.get("name"), 100), "email": _clip(p.get("email"), 100), "you": bool(p.get("self"))}
            used += len(json.dumps(one, ensure_ascii=False)) + 4
            if out and used > room:
                break
            out.append(one)
    return out


def _title(folder: Path, meta: dict) -> str:
    return _clip(meta.get("title") or folder.name[17:] or folder.name)


def _summary(folder: Path, meta: dict) -> dict:
    started = _started(folder, meta)
    raw = meta.get("seconds") or 0
    try:
        seconds = float(raw) if isinstance(raw, str) and len(raw) < 40 or _finite(raw) else 0.0
    except (TypeError, ValueError, OverflowError):
        seconds = 0.0
    seconds = seconds if math.isfinite(seconds) and abs(seconds) < 1e9 else 0.0
    return {"id": folder.name, "title": _title(folder, meta), "started": started.isoformat() if started else "",
            "minutes": round(seconds / 60, 1), "status": _clip(meta.get("status"), 40),
            "attendees": [p["name"] or p["email"] for p in _people(meta, SUMMARY_PEOPLE_ROOM) if not p["you"]],
            "has_notes": _is_file(folder / "notes.md"), "has_transcript": _is_file(folder / "transcript.md")}


def _day(text, end: bool = False) -> dt.datetime | None:
    """"2026-12-01" or an ISO time -> a naive time (a bare date means the start, or with `end` the end, of that day)."""
    if not isinstance(text, str) or not text.strip():
        return None
    text = text.strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            day = dt.datetime.fromisoformat(text)
            return day + dt.timedelta(days=1) - dt.timedelta(microseconds=1) if end else day
        return _local(dt.datetime.fromisoformat(text.replace("Z", "+00:00")))
    except (ValueError, OverflowError, OSError):
        raise Problem(f"Not a date: {text!r}. Use YYYY-MM-DD or an ISO time.") from None


def _words(query) -> list[str]:
    if not isinstance(query, str):
        return []
    return [w for w in re.findall(r"\w+", query.lower()) if len(w) > 1 or not (w.isascii() and w.isalpha() or w == "_")]


def _need_words(query, optional: bool) -> list[str]:
    """The words of a query. No query at all is fine for a list (`optional`); a query with nothing to look for in it
    (only punctuation, one letter...) is an error, never "match everything"."""
    if optional and (query is None or (isinstance(query, str) and not query.strip())):
        return []
    words = _words(query)
    if not words:
        raise Problem("The query has no usable words. Give a word or a few words to look for.")
    return words


def _count(text: str, words: list[str]) -> int:
    low = text.lower()
    return sum(low.count(w) for w in words)


def _int(value, name: str, default: int, low: int, high: int) -> int:
    if value is None or value == "":
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise Problem(f"{name} must be a number.")
    try:
        number = int(float(value))
    except (ValueError, OverflowError):
        raise Problem(f"{name} must be a number.") from None
    return max(low, min(high, number))


# --- the transcript ----------------------------------------------------------------------------------------------

_TURN = re.compile(r"^\[(?:(\d+):)?(\d{1,2}):(\d{2})\]\s*(?:\*\*(.+?):\*\*\s*)?(.*)$")


def stamp_seconds(value, name: str = "time") -> float | None:
    """A number of seconds, or "m:ss" / "h:mm:ss" -> seconds (None when empty)."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise Problem(f"{name} must be seconds or m:ss.")
    if isinstance(value, (int, float)):
        return max(0.0, float(value))
    if isinstance(value, str):
        text = value.strip()
        try:
            return max(0.0, float(text))
        except ValueError:
            pass
        parts = text.split(":")
        if len(parts) in (2, 3) and all(re.fullmatch(r"[0-9]{1,9}", p) for p in parts):
            total = 0
            for p in parts:
                total = total * 60 + int(p)
            return float(total)
    raise Problem(f"{name} must be seconds or m:ss, e.g. 90 or 1:30.")


def _mmss(seconds: float) -> str:
    seconds = int(max(0, seconds))
    h, rest = divmod(seconds, 3600)
    return f"{h}:{rest // 60:02d}:{rest % 60:02d}" if h else f"{rest // 60}:{rest % 60:02d}"


def iter_turns(text: str, clip: int = 0):
    """transcript.md -> the turns one at a time, {"start": seconds, "time": "m:ss", "speaker": ..., "text": ...}: the
    lines `[m:ss] **Speaker:** words`; a line without a time continues the turn before it (lines before the first
    turn, such as the title, are skipped; lines end at a newline, \\r\\n too). With `clip`, a turn's text is cut after that many characters. Linear in
    the size of the text (a turn's lines are collected and joined once), and no more than one turn is held at a time,
    so a transcript of hundreds of thousands of tiny turns costs no more memory than the text itself."""
    turn: dict | None = None
    parts: list[str] = []
    size = 0

    def closed() -> dict:
        joined = " ".join(parts).strip()
        turn["text"] = joined[:clip] + " … [cut]" if clip and len(joined) > clip else joined
        return turn

    at, end, seen = 0, len(text), 0
    while at < end:                                  # (line by line, so the lines are never all in memory at once)
        stop = text.find("\n", at)
        stop = end if stop < 0 else stop
        line = text[at:stop].strip()
        at = stop + 1
        seen += 1
        if seen % LINES_PER_CHECK == 0 and _clock["deadline"] is not None and _now() > _clock["deadline"]:
            raise OutOfTime
        if not line:
            continue
        if line[0] == "[":
            found = _TURN.match(line)
            if found:
                if turn is not None:
                    yield closed()
                h, m, s, speaker, words = found.groups()
                start = int(h or 0) * 3600 + int(m) * 60 + int(s)
                turn = {"start": start, "time": _mmss(start), "speaker": _clip(speaker, 100), "text": ""}
                parts, size = [words.strip()], len(words)
                continue
        if turn is not None and not (clip and size > clip):
            parts.append(line)
            size += len(line) + 1
    if turn is not None:
        yield closed()


def parse_transcript(text: str, clip: int = 0) -> list[dict]:
    """iter_turns as a list (for small texts and tests)."""
    return list(iter_turns(text, clip))


def _transcript(folder: Path):
    return iter_turns(_read(folder / "transcript.md"))


# --- action items ------------------------------------------------------------------------------------------------

_ITEM = re.compile(r"^\s*[-*]\s*(?:\[[ xX]\]\s*)?(.+)$")


def _items(folder: Path, notes: str) -> list[dict]:
    """items.json (read as it is, never rewritten); without it, the lines under "## Action items" in the notes."""
    data = _json(folder / "items.json")
    raw = data.get("items")
    items = [i for i in (raw if isinstance(raw, list) else []) if isinstance(i, dict) and isinstance(i.get("text"), str)
             and i["text"].strip()]
    if items:
        return [{"text": _clip(i["text"], 1000), "owner": _clip(i.get("owner"), 100) or None,
                 "due": _clip(i.get("due"), 40) or None, "status": _clip(i.get("status"), 40),
                 "at": i.get("at") if _finite(i.get("at")) else None} for i in items[:MAX_ITEMS]]
    found = re.search(r"^##\s+action items[^\n]*\n(.*?)(?=^##\s|\Z)", notes, re.MULTILINE | re.DOTALL | re.IGNORECASE)
    out = []
    for line in _lines(found.group(1) if found else ""):
        bullet = _ITEM.match(line)
        if bullet and bullet.group(1).strip() and len(out) < MAX_ITEMS:
            out.append({"text": _clip(bullet.group(1).strip(), 1000), "owner": None, "due": None, "status": "", "at": None})
    return out


# --- the tools ---------------------------------------------------------------------------------------------------

def _fit(items: list, build) -> dict:
    """`build(page)` with as many of `items` as fit in one reply (always at least one). The page is sized here, before
    anything is cut, so the caller's next_offset (offset + len(page)) is always the truth."""
    sizes = [len(json.dumps(i, ensure_ascii=False, indent=1)) + 8 for i in items]
    count, used = 0, 1500
    for size in sizes:
        if count and used + size > MAX_REPLY:
            break
        count, used = count + 1, used + size
    page = items[:count]
    while len(page) > 1 and len(json.dumps(build(page), ensure_ascii=False, indent=1)) > MAX_REPLY:
        page = page[:max(1, len(page) * 9 // 10 if len(page) > 10 else len(page) - 1)]
    return build(page)


def list_meetings(query=None, since=None, until=None, limit=None, offset=None, resume_after=None) -> dict:
    start, end = _day(since), _day(until, end=True)
    words = _need_words(query, optional=True)
    limit = _int(limit, "limit", LIST_DEFAULT, 1, LIST_MOST)
    offset = _int(offset, "offset", 0, 0, 10 ** 6)
    state: dict = {}
    found = []                                          # (folder name, summary)
    for folder in _walk(_cursor(resume_after), state):
        try:                                            # one meeting that can't be read never fails the others
            meta = _json(folder / "meta.json")
            when = _started(folder, meta)
            if (start or end) and when is None:
                continue
            if (start and when < start) or (end and when > end):
                continue
            summary = _summary(folder, meta)
            if words:
                text = " ".join([summary["title"], " ".join(summary["attendees"]), _read(folder / "notes.md")])
                low = text.lower()
                if not all(w in low for w in words):
                    continue
            found.append(summary)
        except OutOfTime:
            _ran_out(state)
            break
        except Exception:
            _skipped(state)
    return _page(found, offset, limit, state, lambda: {"offset": offset})


def _page(found: list, offset: int, limit: int, state: dict, extra) -> dict:
    """One reply from the meetings found. Whole scan done: total and next_offset (offset paging). Scan stopped early:
    the total is unknown, and `resume_after` is where the next call carries on (a meeting is never returned twice or
    skipped: the cursor is the last meeting handed out, or the last folder looked at when all of them were)."""
    early = bool(state.get("early"))
    chosen = found[offset:offset + limit]

    skipped = state.get("skipped", 0)
    sk = {"skipped": skipped, "skipped_note": f"{skipped} meeting(s) skipped: their files couldn't be read."} \
        if skipped else {}

    def build(page):
        if not early:
            end = offset + len(page)
            return dict(extra(), total=len(found), meetings=page, next_offset=end if end < len(found) else None, **sk)
        more = offset + len(page) < len(found)
        after = page[-1]["id"] if more and page else state.get("last")
        return dict(extra(), total=None, meetings=page, next_offset=None, stopped_early=True, resume_after=after,
                    note=_EARLY, **sk)
    return _fit(chosen, build)


def _slice_fitting(text: str, start: int, room: int) -> str:
    """The longest piece of `text` from `start` whose JSON form is at most `room` characters (at least one character)."""
    low, high = 1, min(len(text) - start, room)
    best = 0
    while low <= high:
        mid = (low + high) // 2
        if len(json.dumps(text[start:start + mid], ensure_ascii=False)) <= room:
            best, low = mid, mid + 1
        else:
            high = mid - 1
    return text[start:start + max(best, 1)] if start < len(text) else ""


def get_meeting(id=None, notes_offset=None, items_offset=None) -> dict:
    """The meeting. A long one is read in pages: notes by characters (notes_offset), action items by item
    (items_offset); next_notes_offset / next_items_offset say where the next page starts (null: that part is done)."""
    folder = _folder(id)
    n_off = _int(notes_offset, "notes_offset", 0, 0, 10 ** 9)
    i_off = _int(items_offset, "items_offset", 0, 0, 10 ** 6)
    meta = _json(folder / "meta.json")
    notes = _read(folder / "notes.md")
    count, last = 0, 0
    for turn in _transcript(folder):
        count, last = count + 1, turn["start"]
    event = _event(meta)
    everything = _items(folder, notes)
    out = _summary(folder, meta)
    out.update({"attendees": _people(meta),
                "calendar_event": {k: _clip(event.get(k), 100) or None for k in ("title", "start", "end", "organizer")}
                if event else None,
                "transcript": {"turns": count, "minutes": round(last / 60, 1) if count else 0},
                "notes_chars": len(notes), "notes_offset": n_off, "items_total": len(everything),
                "items_offset": i_off})
    base = len(json.dumps(dict(out, notes="", action_items=[], next_notes_offset=None, next_items_offset=None),
                          ensure_ascii=False, indent=1))
    # the action items get at most a third of the reply (and always leave room for the notes); the notes the rest
    spare = max(0, min(MAX_REPLY // 3, MAX_REPLY - base - 15000))
    pending = everything[i_off:]
    count, used = 0, 0
    for item in pending:
        size = len(json.dumps(item, ensure_ascii=False, indent=1)) + 8
        if count and used + size > spare:
            break
        count, used = count + 1, used + size
    page = pending[:count]
    out["action_items"] = page
    out["next_items_offset"] = i_off + len(page) if i_off + len(page) < len(everything) else None
    out["notes"], out["next_notes_offset"] = "", None
    room = MAX_REPLY - len(json.dumps(out, ensure_ascii=False, indent=1)) - 400
    piece = _slice_fitting(notes, n_off, max(room, 400))       # (always some text: a cursor never stands still)
    out["notes"] = piece
    out["next_notes_offset"] = n_off + len(piece) if n_off + len(piece) < len(notes) else None
    return out


def get_transcript(id=None, start=None, end=None, offset=None, limit=None) -> dict:
    folder = _folder(id)
    begin, stop = stamp_seconds(start, "start"), stamp_seconds(end, "end")
    limit = _int(limit, "limit", TURNS_DEFAULT, 1, TURNS_MOST)
    offset = _int(offset, "offset", 0, 0, 10 ** 6)
    if not _is_file(folder / "transcript.md"):
        raise Problem("This meeting has no transcript (yet).")
    inside, window = 0, []                                  # the turns in range (counted) and the page asked for
    for turn in iter_turns(_read(folder / "transcript.md"), clip=MAX_TURN):
        if (begin is None or turn["start"] >= begin) and (stop is None or turn["start"] <= stop):
            if offset <= inside < offset + limit:
                window.append(turn)
            inside += 1

    def build(page):
        end = offset + len(page)
        return {"id": folder.name, "total_turns": inside, "offset": offset, "turns": page,
                "next_offset": end if end < inside else None}
    return _fit(window, build)


def _snippet(text: str, words: list[str], width: int = 160) -> str:
    low = text.lower()
    hits = [i for i in (low.find(w) for w in words) if i >= 0]
    at = min(hits) if hits else 0
    first = max(0, at - width // 3)
    piece = text[first:first + width].strip()
    return ("…" if first else "") + piece + ("…" if first + width < len(text) else "")


def search_meetings(query=None, scope=None, since=None, until=None, limit=None, offset=None, resume_after=None) -> dict:
    words = _need_words(query, optional=False)
    scope = (scope or "all") if isinstance(scope, str) else "all"
    if scope not in ("all", "notes", "transcript"):
        raise Problem("scope must be all, notes or transcript.")
    start, end = _day(since), _day(until, end=True)
    limit = _int(limit, "limit", SEARCH_DEFAULT, 1, SEARCH_MOST)
    offset = _int(offset, "offset", 0, 0, 10 ** 6)
    hits = []
    state: dict = {}
    def one(folder):
        meta = _json(folder / "meta.json")
        when = _started(folder, meta)
        if (start or end) and when is None:
            return None
        if (start and when < start) or (end and when > end):
            return None
        summary = _summary(folder, meta)
        head = " ".join([summary["title"], " ".join(summary["attendees"])])
        notes = _read(folder / "notes.md") if scope in ("all", "notes") else ""
        found_in_head = (head + "\n" + notes).lower()
        score = 5 * _count(head, words) + 2 * _count(notes, words)
        shots = []
        for line in _lines(notes):
            if len(shots) < SNIPPETS and any(w in line.lower() for w in words):
                shots.append({"in": "notes", "text": _snippet(line.strip(), words)})
        seen = {w for w in words if w in found_in_head}
        if scope in ("all", "transcript"):                 # (one turn at a time: the words are whole tokens, so a
            for turn in _transcript(folder):               # match never spans two turns)
                low = turn["text"].lower()
                for w in words:
                    n = low.count(w)
                    if n:
                        seen.add(w)
                        score += n
                if len(shots) < SNIPPETS and any(w in low for w in words):
                    shots.append({"in": "transcript", "time": turn["time"], "speaker": turn["speaker"],
                                  "text": _snippet(turn["text"], words)})
        if len(seen) < len(set(words)):
            return None
        return score, folder.name, dict(summary, score=score, matches=shots)

    for folder in _walk(_cursor(resume_after), state):
        try:                                            # one meeting that can't be read never fails the others
            hit = one(folder)
        except OutOfTime:
            _ran_out(state)
            break
        except Exception:
            _skipped(state)
            continue
        if hit:
            hits.append(hit)
    if not state.get("early"):
        hits.sort(key=lambda h: -h[0])      # best first (stable: newest first among equals); a cut-short scan stays newest first
    return _page([h[2] for h in hits], offset, limit, state, lambda: {"query": _clip(query, 200), "offset": offset})


_EARLY = ("Stopped early: looking through all the meetings took too long, so the total is unknown. Call again with "
          "resume_after to carry on from there (newest first, each meeting once); or narrow it with since/until or "
          "more words.")
_ID = {"type": "string", "description": "The meeting id, from list_meetings or search_meetings."}
_DATE = "YYYY-MM-DD, or an ISO time."
TOOLS = [
    ("list_meetings",
     "The meetings Mint recorded, newest first: id, title, start time, length in minutes, attendees, and whether "
     "notes and a transcript exist. Optional query keeps meetings with those words in the title, attendees or notes; "
     "since/until keep a date range. Page with offset (next_offset says where the next page starts).",
     {"query": {"type": "string", "description": "Words in the title, attendees or notes."},
      "since": {"type": "string", "description": "Only meetings from this day on. " + _DATE},
      "until": {"type": "string", "description": "Only meetings up to the end of this day. " + _DATE},
      "limit": {"type": "integer", "description": f"Most to return (default {LIST_DEFAULT}, at most {LIST_MOST})."},
      "offset": {"type": "integer", "description": "How many to skip, to page."},
      "resume_after": {"type": "string", "description": "Carry on a scan that stopped early: the resume_after it gave."}},
     [], list_meetings),
    ("get_meeting",
     "One meeting: its title and time, attendees (name, email), the calendar event it came from, Mint's notes "
     "(Markdown) and the action items. Not the transcript: use get_transcript for that.",
     {"id": _ID,
      "notes_offset": {"type": "integer", "description": "Long notes come in pages: the character to start at "
                                                         "(next_notes_offset says where the next page starts)."},
      "items_offset": {"type": "integer", "description": "Many action items come in pages: the item to start at "
                                                         "(next_items_offset says where the next page starts)."}},
     ["id"], get_meeting),
    ("get_transcript",
     "A meeting's transcript as turns (time, speaker, text), a page at a time. start/end (seconds or m:ss) keep a "
     "stretch of the call; offset/limit page through the turns (next_offset says where the next page starts). "
     "\"You\" is the person who recorded the meeting.",
     {"id": _ID,
      "start": {"type": ["number", "string"], "description": "From this time into the meeting: seconds or m:ss."},
      "end": {"type": ["number", "string"], "description": "Up to this time: seconds or m:ss."},
      "offset": {"type": "integer", "description": "How many turns to skip, to page."},
      "limit": {"type": "integer", "description": f"Most turns (default {TURNS_DEFAULT}, at most {TURNS_MOST})."}},
     ["id"], get_transcript),
    ("search_meetings",
     "Find what was said: meetings whose title, attendees, notes or transcript contain all of the words, best first, "
     "each with up to three matching lines (and the time in the transcript). scope narrows it to notes or transcript.",
     {"query": {"type": "string", "description": "The words to look for."},
      "scope": {"type": "string", "enum": ["all", "notes", "transcript"], "description": "Where to look (default all)."},
      "since": {"type": "string", "description": "Only meetings from this day on. " + _DATE},
      "until": {"type": "string", "description": "Only meetings up to the end of this day. " + _DATE},
      "limit": {"type": "integer", "description": f"Most meetings (default {SEARCH_DEFAULT}, at most {SEARCH_MOST})."},
      "offset": {"type": "integer", "description": "How many to skip, to page (next_offset says where the next page starts)."},
      "resume_after": {"type": "string", "description": "Carry on a scan that stopped early: the resume_after it gave."}},
     ["query"], search_meetings),
]
HANDLERS = {n: fn for n, _d, _p, _r, fn in TOOLS}


def _shrink(value, cap: int, items: int):
    if isinstance(value, str):
        return value if len(value) <= cap else value[:cap] + "\n[cut: too long]"
    if isinstance(value, list):
        return [_shrink(v, cap, items) for v in value[:items]]
    if isinstance(value, dict):
        return {k: _shrink(v, cap, items) for k, v in value.items()}
    return value


def _text(result: dict) -> str:
    """The answer as JSON text, never more than MAX_REPLY characters: long strings, then long lists, are cut."""
    text = json.dumps(result, ensure_ascii=False, indent=1, allow_nan=False)
    for cap, items in ((MAX_REPLY // 2, 10 ** 6), (8000, 100), (2000, 50), (500, 20), (200, 5)):
        if len(text) <= MAX_REPLY:
            return text
        small = _shrink(result, cap, items)
        if isinstance(small, dict):
            small["trimmed"] = True
        text = json.dumps(small, ensure_ascii=False, indent=1)
    return text if len(text) <= MAX_REPLY else json.dumps({"error": "The answer was too long to return."})


# --- MCP over stdio ----------------------------------------------------------------------------------------------

def _error(ident, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}


def handle(msg) -> dict | None:
    """One JSON-RPC message in, the reply out (None for a notification, or a response from the client)."""
    if isinstance(msg, dict) and "method" not in msg and ("result" in msg or "error" in msg):
        return None                                 # the client answering a request of ours (we make none)
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid Request")
    method, ident = msg["method"], msg.get("id")
    if "id" not in msg:
        return None                                 # notifications/initialized, notifications/cancelled...
    if isinstance(ident, bool) or not isinstance(ident, (int, str)):
        return _error(None, -32600, "Invalid Request")
    params = msg.get("params")
    if params is not None and not isinstance(params, dict):
        return _error(ident, -32602, "params must be an object")
    params = params or {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        result = {"protocolVersion": asked if asked in SUPPORTED else PROTOCOL,
                  "capabilities": {"tools": {"listChanged": False}},
                  "serverInfo": {"name": NAME, "version": _version()},
                  "instructions": "The user's meetings recorded by Mint, read-only. list_meetings or search_meetings "
                                  "finds a meeting, get_meeting gives its notes, attendees and action items, "
                                  "get_transcript its words a page at a time."}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [{"name": n, "description": d,
                             "inputSchema": {"type": "object", "properties": props, "required": req,
                                             "additionalProperties": False},
                             "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True,
                                             "openWorldHint": False}}
                            for n, d, props, req, _fn in TOOLS]}
    elif method == "tools/call":
        name = params.get("name")
        args = params.get("arguments")
        fn = HANDLERS.get(name) if isinstance(name, str) else None
        if fn is None:
            return _error(ident, -32602, f"Unknown tool: {name}")
        if args is not None and not isinstance(args, dict):
            return _error(ident, -32602, "arguments must be an object")
        allowed = next(props for n, _d, props, _r, _f in TOOLS if n == name)
        extra = sorted(set(args or {}) - set(allowed))
        if extra:
            return _error(ident, -32602, f"Unknown argument: {', '.join(extra)}")
        _cut["files"] = False
        _clock["deadline"] = None
        try:
            answer = fn(**(args or {}))
            if _cut["files"] and isinstance(answer, dict):
                answer = dict(answer, files_truncated=True,
                              files_note="Some text was too long to read in full, so the end of it is missing.")
            text, failed = _text(answer), False
        except Problem as problem:
            text, failed = str(problem), True
        except Exception as error:                   # an answer, never a crash
            text, failed = "Mint couldn't read that.", True
            del error
        result = {"content": [{"type": "text", "text": text}], "isError": failed}
    else:
        return _error(ident, -32601, f"Method not found: {method}")
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def _version() -> str:
    try:
        from importlib.metadata import version
        return version("hey-mint")
    except Exception:
        return "dev"


def serve(stdin=None, stdout=None) -> None:
    """One JSON message per line in, one reply per line out. A line that can't be read or answered gets an error
    reply (or none) and the next line is read: nothing a client sends ends the server."""
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    try:                                            # a byte that isn't UTF-8 becomes "?", not an exception that ends us
        stdin.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError, OSError):
        pass
    for raw in stdin:
        raw = raw.strip()
        if not raw:
            continue
        ident = None
        try:
            try:
                msg = json.loads(raw)
            except (ValueError, RecursionError):
                reply = _error(None, -32700, "Parse error")
            else:
                if isinstance(msg, dict) and isinstance(msg.get("id"), (int, str)) and not isinstance(msg.get("id"), bool):
                    ident = msg["id"]
                reply = handle(msg)
            if reply is not None:
                stdout.write(json.dumps(reply, ensure_ascii=True) + "\n")      # (plain ASCII: always writable)
                stdout.flush()
        except Exception:                                                        # (a bug or a closed pipe: not fatal)
            try:
                if ident is not None:
                    stdout.write(json.dumps(_error(ident, -32603, "Internal error")) + "\n")
                    stdout.flush()
            except Exception:
                pass


# --- adding it to an AI app ----------------------------------------------------------------------------------------

APPS = {"claude": "Claude Code", "codex": "Codex"}


def config() -> dict:
    """The MCP client entry for this install: Mint's own Python, this copy of Mint's code."""
    root = str(Path(__file__).resolve().parents[2])
    venv = os.path.join(sys.prefix, "bin", "python3")
    python = venv if os.path.exists(venv) else sys.executable
    return {"type": "stdio", "command": python, "args": ["-m", "mint.tools.meetings_mcp"], "env": {"PYTHONPATH": root}}


def desktop_config() -> dict:
    """The block for Claude Desktop's claude_desktop_config.json (it takes no "type")."""
    entry = {k: v for k, v in config().items() if k != "type"}
    return {"mcpServers": {NAME: entry}}


def _helpers():
    from mint.tools import agent_mcp          # (only the Settings window and the doctor use these; the server never does)
    return agent_mcp


def available(app: str) -> bool:
    return _helpers().available(app)


def connected(app: str) -> bool:
    h = _helpers()
    cli = h._cli(app)
    if not cli:
        return False
    ok, text = h._run([cli, "mcp", "get", NAME], timeout=20)
    return ok and bool(re.search(r"(?<![\w.])mint\.tools\.meetings_mcp(?![\w.])", text))


def preview(app: str, add: bool = True) -> str:
    name = APPS.get(app, app)
    cli = name.split()[0].lower()
    if add:
        entry = config()
        return (f"{name} will be able to read your meetings from Mint: the list, each meeting's notes, attendees and "
                f"action items, its transcript, and a search. Read-only: it can't change or delete anything, and it "
                f"can't open the recordings. Mint runs `{cli} mcp add` to add one MCP server named “{NAME}” for "
                f"your user:\n\n    {entry['command']} {' '.join(entry['args'])}\n\nMeeting text goes to {name} "
                f"only when you ask it about a meeting.")
    return f"Mint will run `{cli} mcp remove {NAME}`; nothing else changes."


def connect(app: str) -> str:
    h = _helpers()
    cli = h._cli(app)
    if not cli:
        return f"{APPS.get(app, app)} isn't installed (its command-line tool wasn't found)."
    entry = config()
    if app == "claude":
        ok, text = h._run([cli, "mcp", "add-json", "--scope", "user", NAME, json.dumps(entry)])
    else:
        ok, text = h._run([cli, "mcp", "add", NAME, "--env", f"PYTHONPATH={entry['env']['PYTHONPATH']}", "--",
                           entry["command"], *entry["args"]])
    if not ok and "already exists" in text:
        return f"Already connected to {APPS[app]}."
    return (f"Connected: {APPS[app]} can now read your Mint meetings (new sessions)." if ok
            else f"Couldn't add it to {APPS[app]}: {text[-200:]}")


def disconnect(app: str) -> str:
    h = _helpers()
    cli = h._cli(app)
    if not cli:
        return f"{APPS.get(app, app)} isn't installed."
    args = [cli, "mcp", "remove", NAME] + (["--scope", "user"] if app == "claude" else [])
    ok, text = h._run(args)
    return f"Disconnected from {APPS[app]}." if ok else f"Couldn't remove it: {text[-200:]}"


def main(argv: list | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--config" in argv:
        entry = config()
        print(json.dumps(entry))
        print(f"\n# Add it to Claude Code:\nclaude mcp add-json {NAME} '{json.dumps(entry)}'", file=sys.stderr)
        return 0
    if "--desktop-config" in argv:
        print(json.dumps(desktop_config(), indent=2))
        return 0
    try:
        serve()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
