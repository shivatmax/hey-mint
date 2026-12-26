# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Daily minutes: one Markdown note per day, <storage>/Minutes/<YYYY-MM-DD>.md.

    # Minutes - Saturday 5 December 2026
    ## Meetings            each recorded meeting that day: time, title, one line, open items, link to its notes
    ## Minutes sessions    "take minutes" recordings made in the room (no call)
    ## Asked of Mint       the important things the user asked Mint that day, and how each ended
    ## My notes            yours: update_day() never touches it

update_day(date) rewrites everything above "My notes" from what is on disk, so running it again (every meeting end,
once a day) gives the same file. "Important" requests are tasks, things to remember and decisions - not chit-chat
(see important_request). take_minutes("start"|"stop") records the room through meetings.start / meetings.stop.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import shutil
import urllib.parse
from pathlib import Path

log = logging.getLogger("mint.tools.minutes")

MY_NOTES = "## My notes"
MY_NOTES_HINT = "_Write anything here - Mint keeps it when it updates the day._"
MAX_REQUESTS = 25
OPEN_STATUSES = ("suggested", "approved", "running", "failed")

# A request is worth keeping when it asks Mint to DO or REMEMBER something.
_ACTION = re.compile(
    r"\b(remind|remember|don'?t forget|note (?:that|down)|write down|jot|save|add|create|make (?:a|an|me)|schedule|"
    r"book|set (?:up|a|an)|send|email|e-mail|draft|reply|message|text|call|invite|cancel|reschedule|move|order|buy|"
    r"pay|track|follow up|ticket|linear|todo|to-do|task|decide|decided|decision|let'?s go with|we(?:'ll| will) go|"
    r"archive|delete|rename|organi[sz]e|clean up|summari[sz]e|research|find me|look up and|translate|"
    r"record|take (?:notes|minutes))\b", re.I)
_CHAT = re.compile(
    r"^(?:hi|hey|hello|yo|thanks?|thank you|ok(?:ay)?|yes|no|yeah|yep|nope|sure|cool|nice|great|stop|cancel that|"
    r"never ?mind|good (?:morning|night|evening)|how are you|what'?s up|are you there|can you hear me|"
    r"what(?:'s| is) (?:the )?(?:time|date|weather|day)|what time is it|tell me a joke|who are you)\b", re.I)
_OUTCOME = re.compile(r"\b(DONE|FAILED|NOT DONE|NEEDS PERMISSION)\b[:\s-]*(.*)", re.S)


# --- where things are --------------------------------------------------------------------------------------------

def minutes_root() -> Path:
    from mint.core import config
    return config.storage("Minutes")


def meetings_dir() -> Path:
    from mint.tools import meetings
    return meetings.meetings_root()


def _history_paths(day: dt.date) -> list[Path]:
    """history.jsonl and the rotated parts that may hold lines of `day`."""
    from mint.knowledge import journal
    return list(journal._history_files(dt.datetime.combine(day, dt.time.min)))


def day_file(day: dt.date) -> Path:
    return minutes_root() / f"{day.isoformat()}.md"


def _as_date(value) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if value in (None, "", "today"):
        return dt.date.today()
    text = str(value).strip().lower()
    if text == "yesterday":
        return dt.date.today() - dt.timedelta(days=1)
    return dt.date.fromisoformat(text[:10])


# --- the day's meetings ------------------------------------------------------------------------------------------

def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _folder_day(folder: Path, meta: dict) -> dt.date | None:
    try:
        return dt.datetime.fromisoformat(str(meta["started"])).date()
    except (KeyError, ValueError, TypeError):
        pass
    try:
        return dt.date.fromisoformat(folder.name[:10])
    except ValueError:
        return None


def _folder_time(folder: Path, meta: dict) -> str:
    try:
        return dt.datetime.fromisoformat(str(meta["started"])).strftime("%H:%M")
    except (KeyError, ValueError, TypeError):
        m = re.match(r"\d{4}-\d{2}-\d{2} (\d{2})\.(\d{2})", folder.name)
        return f"{m.group(1)}:{m.group(2)}" if m else ""


def summary_line(notes: str) -> str:
    """The first line of the notes' Summary (else of the notes), at most 140 characters."""
    section = re.search(r"## Summary\s*\n(.*?)(?:\n## |\Z)", notes, re.S)
    for line in (section.group(1) if section else notes).splitlines():
        line = line.strip().lstrip("-*> ").strip()
        if line and not line.startswith("#") and not line.startswith("**Date"):
            return line[:140]
    return ""


def open_items(folder: Path) -> list[str]:
    """Texts of what is still open from a meeting: items.json (the contract's status) else unticked notes lines."""
    folder = Path(folder)
    rows = None
    try:
        from mint.tools import meeting_items
        rows = meeting_items.items(folder)
    except Exception:
        rows = None
    if not rows:
        rows = _read_json(folder / "items.json").get("items")
    if rows:
        out = []
        for row in rows:
            if row.get("status") in OPEN_STATUSES:
                who = f"**{row['owner']}** - " if row.get("owner") else ""
                due = f" (due {row['due']})" if row.get("due") else ""
                out.append(f"{who}{row.get('text', '')}{due}")
        return out
    try:
        notes = (folder / "notes.md").read_text()
    except OSError:
        return []
    section = re.search(r"## Action items\s*\n(.*?)(?:\n## |\Z)", notes, re.S)
    found = re.findall(r"^\s*- \[ \] (.+?)\s*(?:\[\d+:\d\d\])?\s*$", section.group(1) if section else "", re.M)
    return [f.strip() for f in found]


def meetings_of(day: dt.date) -> list[dict]:
    """The day's meeting folders, oldest first: {"folder", "title", "time", "seconds", "summary", "open", "minutes"}."""
    try:
        folders = [p for p in meetings_dir().iterdir() if p.is_dir()]
    except OSError:
        return []
    out = []
    for folder in sorted(folders, key=lambda p: p.name):
        meta = _read_json(folder / "meta.json")
        if not meta and not (folder / "notes.md").exists():
            continue
        if _folder_day(folder, meta) != day:
            continue
        try:
            notes = (folder / "notes.md").read_text()
        except OSError:
            notes = ""
        title = str(meta.get("title") or folder.name[17:] or "Meeting")
        out.append({"folder": folder, "title": title, "time": _folder_time(folder, meta),
                    "seconds": float(meta.get("seconds") or 0), "status": meta.get("status") or "",
                    "summary": summary_line(notes), "open": open_items(folder),
                    "minutes": meta.get("kind") == "minutes" or title.lower().startswith("minutes"),
                    "has_notes": bool(notes)})
    return out


# --- the day's requests to Mint ----------------------------------------------------------------------------------

def important_request(text: str) -> bool:
    """A request worth keeping: asks Mint to do or remember something; not a greeting, thanks or a quick question."""
    text = " ".join(str(text or "").split())
    if len(text) < 12 or len(text.split()) < 3 or _CHAT.match(text):
        return False
    return bool(_ACTION.search(text))


OUTCOME_MAX = 170            # characters of how a request ended (it used to be cut at 110, mid-word)
REQUEST_MAX = 300            # characters of the request itself (200 before)
_STOPPED = re.compile(r"^\s*stopp?ed\b[.!\s]*$", re.I)


def cut(text: str, limit: int) -> str:
    """`text` on one line, at most `limit` characters, cut at a word boundary with "…" (never mid-word)."""
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    head = text[:limit - 1]
    if text[limit - 1] != " ":                       # the cut falls inside a word: back to the last space
        space = head.rfind(" ")
        head = head[:space] if space > limit // 2 else head
    return head.rstrip(" ,;:-.") + "…"


def _outcome(replies: list[dict]) -> str:
    """How a request ended: the first DONE / FAILED / NOT DONE line among Mint's answers and tool results; a bare
    "Stopped." is "stopped by you" (the user said stop) and a reply that is a question is "asked a question" (a
    clarifying question is not an outcome); else the last reply's start; "" when nothing came back."""
    for row in replies:
        found = _OUTCOME.search(str(row.get("text") or ""))
        if found:
            rest = cut(found.group(2), OUTCOME_MAX)
            return f"{found.group(1).lower()}{': ' + rest if rest else ''}"
    texts = [str(r.get("text") or "") for r in replies if r.get("role") in ("mint", "jarvis")]
    if not texts:
        return ""
    last = " ".join(texts[-1].split())
    if _STOPPED.match(last):
        return "stopped by you"
    if last.endswith("?"):
        return "asked a question"
    return cut(last, OUTCOME_MAX)


def requests_of(day: dt.date) -> list[dict]:
    """The day's important requests: [{"time", "text", "outcome"}], oldest first, at most MAX_REQUESTS."""
    prefix = day.isoformat()
    rows: list[dict] = []
    for path in _history_paths(day):
        try:
            with path.open() as f:
                for raw in f:
                    try:
                        row = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(row, dict) and str(row.get("t", "")).startswith(prefix):
                        rows.append(row)
        except OSError:
            continue
    rows.sort(key=lambda r: str(r.get("t", "")))          # stable: a tie keeps the file order
    out = []
    for i, row in enumerate(rows):
        if row.get("role") != "user" or not important_request(row.get("text", "")):
            continue
        after = []
        for nxt in rows[i + 1:i + 12]:
            if nxt.get("role") == "user":
                break
            after.append(nxt)
        out.append({"time": str(row.get("t", ""))[11:16], "text": cut(row["text"], REQUEST_MAX),
                    "outcome": _outcome(after)})
    seen, unique = set(), []
    for item in out:                                       # said twice in a row (a retry): once
        key = item["text"].lower()
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique[:MAX_REQUESTS]


# --- the file ----------------------------------------------------------------------------------------------------

def _link(path: Path, base: Path) -> str:
    try:
        rel = os.path.relpath(path, base)
    except ValueError:
        rel = str(path)
    return urllib.parse.quote(rel)


def _length(seconds: float) -> str:
    minutes = int(round(seconds / 60))
    if seconds < 60:
        return f"{int(seconds)} s" if seconds else ""
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"


def _meeting_block(m: dict, base: Path) -> list[str]:
    length = _length(m["seconds"])
    head = f"- **{m['time']}** {m['title']}" if m["time"] else f"- {m['title']}"
    head += f" ({length})" if length else ""
    if m["summary"]:
        head += f" - {m['summary']}"
    if m["has_notes"]:
        head += f" [notes]({_link(m['folder'] / 'notes.md', base)})"
    elif m["status"] and m["status"] != "done":
        head += f" (no notes yet: {m['status']})"
    lines = [head]
    lines += [f"  - open: {text}" for text in m["open"][:8]]
    if len(m["open"]) > 8:
        lines.append(f"  - open: and {len(m['open']) - 8} more")
    return lines


def render(day: dt.date, meetings: list[dict], requests: list[dict], base: Path, mine: str = "") -> str:
    """The day's file text from its parts (pure)."""
    calls = [m for m in meetings if not m["minutes"]]
    rooms = [m for m in meetings if m["minutes"]]
    out = [f"# Minutes - {day.strftime('%A %-d %B %Y')}", "",
           "_Mint keeps this page up to date. Write under My notes; that part is never changed._", ""]
    out += ["## Meetings"]
    out += [line for m in calls for line in _meeting_block(m, base)] or ["_No recorded meetings._"]
    out += ["", "## Minutes sessions"]
    out += [line for m in rooms for line in _meeting_block(m, base)] or ["_None._"]
    out += ["", "## Asked of Mint"]
    out += [f"- {r['time']} {r['text']}" + (f" -> {r['outcome']}" if r["outcome"] else "") for r in requests] \
        or ["_Nothing important._"]
    out += ["", MY_NOTES, mine.strip("\n") or MY_NOTES_HINT, ""]
    return "\n".join(out)


_MY_HEADING = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]*my[ \t]+notes[ \t]*#*[ \t]*$", re.I | re.M)
_GENERATED = re.compile(r"^(?:- .*|  - .*|_.*_|## (?:Meetings|Minutes sessions|Asked of Mint)\s*|# Minutes - .*|\s*)$")


def _mine(path: Path) -> tuple[str, bool]:
    """What the user wrote under My notes (kept as it is) and whether the file lacked the heading (then the text
    below the generated sections, if any, is kept instead and the caller backs the old file up)."""
    try:
        text = path.read_text()
    except OSError:
        return "", False
    found = _MY_HEADING.search(text)
    if found:
        body = text[found.end():].strip("\n")
        return ("" if body.strip() == MY_NOTES_HINT else body), False
    if not text.strip():
        return "", False
    lines = text.splitlines()
    for i, line in enumerate(lines):             # the first line Mint did not write (a bullet / placeholder / heading)
        if not _GENERATED.match(line):
            return "\n".join(lines[i:]).strip("\n"), True
    return "", True


def update_day(day=None) -> Path | None:
    """(Re)write the day's minutes from the meetings and requests on disk; idempotent. -> the file, or None when
    the day had nothing and no file exists (an empty day makes no file)."""
    day = _as_date(day)
    meetings, requests = meetings_of(day), requests_of(day)
    path = day_file(day)
    if not meetings and not requests and not path.exists():
        return None
    mine, headless = _mine(path)
    text = render(day, meetings, requests, path.parent, mine)
    try:
        if path.exists() and path.read_text() == text:
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        if headless:                      # no "My notes" heading found: keep the old file whole before rewriting
            shutil.copy2(path, path.with_suffix(".md.bak"))
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(text)
        tmp.replace(path)
    except OSError as error:
        log.warning("minutes %s: %s", day, error)
        return None
    return path


def update_recent(days: int = 2) -> list[Path]:
    """Today and the last days: what the daily job calls."""
    today = dt.date.today()
    done = [update_day(today - dt.timedelta(days=i)) for i in range(max(1, days))]
    return [p for p in done if p]


def list_days() -> list[dt.date]:
    """The days that have a minutes file, newest first."""
    found = []
    try:
        for p in minutes_root().glob("*.md"):
            try:
                found.append(dt.date.fromisoformat(p.stem))
            except ValueError:
                pass
    except OSError:
        pass
    return sorted(found, reverse=True)


def read_day(day=None) -> str:
    """The day's minutes as text (updated first); "" when the day had nothing."""
    path = update_day(day)
    try:
        return path.read_text() if path else ""
    except OSError:
        return ""


# --- "take minutes": the room, not a call ------------------------------------------------------------------------

def take_minutes(action: str = "start", title: str = "") -> str:
    """start: record the room through meetings.start (title "Minutes", or the user's words); stop: meetings.stop."""
    from mint.tools import meetings
    action = str(action or "start").lower()
    if action == "stop":
        text = str(meetings.stop() or "")
        return text or "DONE: stopped; the minutes will be written."
    words = " ".join(str(title or "").split())[:60]
    name = "Minutes" if not words else (words if words.lower().startswith("minutes") else f"Minutes - {words}")
    text = str(meetings.start(name) or "")
    _tag_session()
    return text or f"DONE: taking minutes ('{name}')."


def _tag_session() -> None:
    """Mark the recording that just started as a minutes session (meta kind), best effort."""
    try:
        from mint.tools import meetings
        folder = meetings._rec.get("folder")
        if folder:
            meta = meetings._read_meta(Path(folder))
            meta["kind"] = "minutes"
            meetings._write_meta(Path(folder), meta)
    except Exception:
        log.debug("tagging the minutes session", exc_info=True)
