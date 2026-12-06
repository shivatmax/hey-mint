# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Action items of a meeting: the items.json store, and finding the items in the notes.

items.json sits in the meeting's folder (see plans/meetings-v2.md):

    {"version": 1, "meeting": "<folder name>", "items": [{"id": "i1", "n": 1, "text": ..., "owner": "You" | name |
     null, "due": "2026-12-12" | null, "target": "reminders" | ..., "detail": ..., "quote": ..., "at": 754.0 | null,
     "source": "notes" | "live" | "user", "status": "suggested" | "approved" | "running" | "done" | "skipped" |
     "failed" | "expired", "receipt": ..., "error": ..., "updated": "<iso>"}]}

Safe from several threads and processes (a lock file plus an atomic replace). Ids ("i1", "i2"...) and numbers
(`n`, what the user says: "do 1 and 3") never change and are never reused.

extract(folder) asks a small model for the items in notes.md (+ a short transcript); when no model answers it
reads the "## Action items" lines itself - `- [ ] **owner** - task (due Friday) [12:34]` - INCLUDING the due day.
An owner or a due date is never invented: null when the notes do not say.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import json
import logging
import os
import re
import threading
from pathlib import Path

log = logging.getLogger("mint.tools.meeting_items")

VERSION = 1
MAX_ITEMS = 12
TRANSCRIPT_EXCERPT = 6000          # the transcript goes to the model only when it is this short
BASE_TARGETS = ("reminders", "calendar", "agent", "note", "none")
APP_TARGETS = ("linear", "notion", "todoist", "jira", "slack", "email")
TARGETS = BASE_TARGETS + APP_TARGETS
STATUSES = ("suggested", "approved", "running", "done", "skipped", "failed", "expired")
OPEN_STATUSES = ("suggested", "approved", "running")
# hub service id -> the targets it offers
SERVICE_TARGETS = {"linear": ("linear",), "notion": ("notion",), "todoist": ("todoist",), "atlassian": ("jira",),
                   "slack": ("slack",), "google": ("email",)}
_FIELDS = ("text", "owner", "due", "target", "detail", "quote", "at", "source", "status", "receipt", "error")
# kept on the item as they are, outside the cleaned fields: a waiting draft, "hold": "call_end" (approved during the
# call, done when it ends), "orig": the wording the item was first found with (so extracting again after the user
# reworded it does not add it a second time)
_EXTRAS = ("draft", "hold", "orig")

_tlocks: dict[str, threading.RLock] = {}
_tlocks_guard = threading.Lock()
_held = threading.local()


# --- the store -------------------------------------------------------------------------------------------------

def _path(folder) -> Path:
    return Path(folder) / "items.json"


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


@contextlib.contextmanager
def _locked(folder):
    """One writer at a time: a thread lock (flock does not exclude threads of one process) and a flock on a file in
    the folder (other processes: the notes worker, Mint Lite). Re-entrant in a thread."""
    key = str(Path(folder))
    with _tlocks_guard:
        tlock = _tlocks.setdefault(key, threading.RLock())
    with tlock:
        depth = getattr(_held, "depth", None)
        if depth is None:
            depth = _held.depth = {}
        if depth.get(key):
            depth[key] += 1
            try:
                yield
            finally:
                depth[key] -= 1
            return
        fd = None
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
            fd = os.open(Path(folder) / ".items.lock", os.O_RDWR | os.O_CREAT, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError:
            log.info("items lock unavailable for %s", key, exc_info=True)
        depth[key] = 1
        try:
            yield
        finally:
            depth[key] = 0
            if fd is not None:
                with contextlib.suppress(OSError):
                    fcntl.flock(fd, fcntl.LOCK_UN)
                    os.close(fd)


def _empty(folder) -> dict:
    return {"version": VERSION, "meeting": Path(folder).name, "items": []}


def load(folder) -> dict:
    """The meeting's items.json (an empty one when there is none or it is unreadable)."""
    try:
        data = json.loads(_path(folder).read_text())
    except (OSError, ValueError):
        return _empty(folder)
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return _empty(folder)
    data["items"] = [i for i in data["items"] if isinstance(i, dict) and i.get("id")]
    data.setdefault("version", VERSION)
    data.setdefault("meeting", Path(folder).name)
    return data


def save(folder, data: dict) -> None:
    """Write the whole file: temp file, then an atomic replace."""
    with _locked(folder):
        data = dict(data, version=VERSION, meeting=data.get("meeting") or Path(folder).name)
        tmp = Path(folder) / f".items.{os.getpid()}.{threading.get_ident()}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=1, ensure_ascii=False)
        tmp.replace(_path(folder))


def _next(data: dict) -> tuple[int, int]:
    """(the next id number, the next n): above everything ever used in this file (kept in "next")."""
    top_id = top_n = 0
    for i in data["items"]:
        m = re.fullmatch(r"i(\d+)", str(i.get("id")))
        top_id = max(top_id, int(m.group(1)) if m else 0)
        top_n = max(top_n, int(i.get("n") or 0))
    nxt = data.get("next") if isinstance(data.get("next"), dict) else {}
    return max(top_id, int(nxt.get("id") or 0)) + 1, max(top_n, int(nxt.get("n") or 0)) + 1


def _clean(raw: dict) -> dict:
    """An item with every field present and valid (an unknown target -> reminders, an unreadable due -> null)."""
    out = {k: raw.get(k) for k in _FIELDS}
    out["text"] = " ".join(str(out["text"] or "").split())[:300]
    owner = " ".join(str(out["owner"] or "").split())
    out["owner"] = None if owner.lower() in ("", "unassigned", "unknown", "none", "n/a", "?", "null") else owner[:60]
    out["due"] = _iso_date(out["due"])
    out["target"] = str(out["target"] or "reminders").lower().strip()
    if out["target"] not in TARGETS:
        out["target"] = "reminders"
    out["detail"] = " ".join(str(out["detail"] or "").split())[:300]
    out["quote"] = " ".join(str(out["quote"] or "").split())[:500]
    try:
        out["at"] = None if out["at"] is None else round(float(out["at"]), 1)
    except (TypeError, ValueError):
        out["at"] = None
    out["source"] = out["source"] if out["source"] in ("notes", "live", "user") else "notes"
    out["status"] = out["status"] if out["status"] in STATUSES else "suggested"
    out["receipt"] = out["receipt"] or None
    out["error"] = out["error"] or None
    return out


def _key(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", str(text or "").lower()).split())


def add(folder, item: dict) -> dict:
    """Add an item (id, n and updated are set here). The same task already in the file is not added twice: that
    item is returned instead."""
    with _locked(folder):
        data = load(folder)
        new = _clean(item)
        if not new["text"]:
            raise ValueError("an action item needs text")
        same = [i for i in data["items"] if _key(new["text"]) in (_key(i.get("text")), _key(i.get("orig")))]
        if same:
            return same[0]
        nid, nn = _next(data)
        new.update(id=f"i{nid}", n=nn, updated=_now(), orig=new["text"])
        if item.get("hold") == "call_end":
            new["hold"] = "call_end"
        data["items"].append(new)
        data["next"] = {"id": nid, "n": nn}
        save(folder, data)
        return new


def update(folder, item_id: str, _touch: bool = True, **fields) -> dict | None:
    """Change fields of one item (by id, or its number n); -> the item, or None when there is no such item. Any
    change sets `updated` - unless `_touch=False` (a change that must not restart an approval's 10 minutes)."""
    with _locked(folder):
        data = load(folder)
        item = find(data, item_id)
        if item is None:
            return None
        for k, v in fields.items():
            if k in _FIELDS:
                item[k] = v
        clean = _clean(item)
        item.update({k: clean[k] for k in _FIELDS})
        if "receipt" in fields and not fields["receipt"]:
            item["receipt"] = None
        for extra in _EXTRAS:
            if extra in fields:
                if fields[extra] is None:
                    item.pop(extra, None)
                else:
                    item[extra] = fields[extra]
        if _touch:
            item["updated"] = _now()
        save(folder, data)
        return item


def find(data: dict, ref) -> dict | None:
    """An item by id ("i3") or number (3 / "3")."""
    ref = str(ref).strip().lower()
    for i in data.get("items") or []:
        if str(i.get("id")).lower() == ref:
            return i
    if ref.isdigit():
        for i in data.get("items") or []:
            if str(i.get("n")) == ref:
                return i
    return None


def items(folder) -> list[dict]:
    return load(folder)["items"]


# --- dates -----------------------------------------------------------------------------------------------------

_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_DAY_ABBR = {d[:3]: i for i, d in enumerate(_DAYS)} | {"tues": 1, "weds": 2, "thur": 3, "thurs": 3}
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december"]
_MONTH_ABBR = {m[:3]: i + 1 for i, m in enumerate(_MONTHS)} | {"sept": 9}


def _iso_date(value) -> str | None:
    if not value:
        return None
    m = re.match(r"\d{4}-\d{2}-\d{2}", str(value).strip())
    if not m:
        return None
    try:
        return dt.date.fromisoformat(m.group()).isoformat()
    except ValueError:
        return None


def resolve_due(phrase, base: dt.date) -> str | None:
    """"Friday", "next Friday", "tomorrow", "in 3 days", "Dec 12", "end of the week", "2026-12-12" -> an ISO date
    counted from `base` (the meeting's day); None when the words give no day. A bare weekday is the next one
    after `base` ("by Friday" said on a Friday is the next Friday)."""
    text = " ".join(str(phrase or "").lower().replace(",", " ").split())
    text = re.sub(r"^(?:due|by|before|until|on|for|at|this)\s+", "", text)
    text = re.sub(r"^(?:due|by|before|until|on|for)\s+", "", text)
    if not text:
        return None
    iso = _iso_date(text)
    if iso:
        return iso
    if text in ("today", "tonight", "eod", "end of day", "end of the day", "asap"):
        return base.isoformat() if text != "asap" else None
    if text == "tomorrow":
        return (base + dt.timedelta(days=1)).isoformat()
    m = re.fullmatch(r"in (\d+|a|one|two|three|four|five|six|seven) (day|week)s?", text)
    if m:
        n = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}.get(m.group(1)) \
            or int(m.group(1))
        return (base + dt.timedelta(days=n * (7 if m.group(2) == "week" else 1))).isoformat()
    if text in ("next week", "end of next week"):
        monday = base + dt.timedelta(days=7 - base.weekday())
        return (monday + dt.timedelta(days=4 if text.startswith("end") else 0)).isoformat()
    if text in ("end of week", "end of the week", "eow", "this week", "later this week"):
        friday = base + dt.timedelta(days=(4 - base.weekday()) % 7)
        return friday.isoformat()
    if text in ("end of month", "end of the month", "eom"):
        first = base.replace(day=28) + dt.timedelta(days=4)
        return (first - dt.timedelta(days=first.day)).isoformat()
    m = re.fullmatch(r"(next )?(mon|tues?|wed(?:s|nesday)?|thu(?:rs?)?|fri|sat|sun)[a-z]*", text)
    if m:
        index = _DAY_ABBR.get(m.group(2)[:4]) if m.group(2)[:4] in _DAY_ABBR else _DAY_ABBR.get(m.group(2)[:3])
        if index is not None:
            ahead = (index - base.weekday()) % 7 or 7
            day = base + dt.timedelta(days=ahead)
            if m.group(1):
                monday = base + dt.timedelta(days=7 - base.weekday())
                day = monday + dt.timedelta(days=index)
            return day.isoformat()
    m = (re.fullmatch(r"(?:the )?(\d{1,2})(?:st|nd|rd|th)?(?: of)? ([a-z]{3,9})(?: (\d{4}))?", text)
         or re.fullmatch(r"([a-z]{3,9}) (\d{1,2})(?:st|nd|rd|th)?(?: (\d{4}))?", text))
    if m:
        a, b, year = m.groups()
        day_s, month_s = (a, b) if a.isdigit() else (b, a)
        month = _MONTH_ABBR.get(month_s[:4]) if month_s[:4] in _MONTH_ABBR else _MONTH_ABBR.get(month_s[:3])
        if month and month_s in _MONTHS + list(_MONTH_ABBR):
            try:
                day = dt.date(int(year) if year else base.year, month, int(day_s))
                if not year and day < base - dt.timedelta(days=30):
                    day = day.replace(year=base.year + 1)
                return day.isoformat()
            except ValueError:
                return None
    return None


# --- the meeting's own facts -----------------------------------------------------------------------------------

def meeting_meta(folder) -> dict:
    try:
        return json.loads((Path(folder) / "meta.json").read_text())
    except (OSError, ValueError):
        return {}


def meeting_date(folder) -> dt.date:
    meta = meeting_meta(folder)
    try:
        return dt.datetime.fromisoformat(str(meta["started"])).date()
    except (KeyError, ValueError, TypeError):
        pass
    try:
        return dt.date.fromisoformat(Path(folder).name[:10])
    except ValueError:
        return dt.date.today()


def meeting_title(folder) -> str:
    return str(meeting_meta(folder).get("title") or Path(folder).name[17:] or Path(folder).name)


def connected_targets() -> list[str]:
    """Targets of the apps Mint is connected to now ("linear", "slack"...). Offline or with no hub: none."""
    try:
        from mint.tools import hub
        ids = {s.id for s in hub.connected()}
    except Exception:
        log.info("connected apps unknown", exc_info=True)
        return []
    out: list[str] = []
    for sid, targets in SERVICE_TARGETS.items():
        if sid in ids:
            out += [t for t in targets if t not in out]
    return out


def allowed_targets() -> list[str]:
    return list(BASE_TARGETS[:2]) + connected_targets() + list(BASE_TARGETS[2:])


# --- reading the notes -----------------------------------------------------------------------------------------

_LINE = re.compile(r"^\s*[-*]\s*\[(?P<box>[ xX])\]\s*(?:\*\*(?P<owner>.+?)\*\*\s*[-–—:]?\s*)?(?P<rest>.+?)\s*$")
_STAMP = re.compile(r"\s*\[(?:(\d+):)?(\d{1,2}):(\d{2})\]\s*$")
_DUE_TAIL = re.compile(r"\s*[(\[]\s*(?:due|by|before|until|deadline)[:\s]+([^)\]]+?)\s*[)\]]\s*$", re.I)
_DUE_BARE = re.compile(r"\s+[-–—,]?\s*(?:due|by|before|until)\s+((?:next |this )?[a-z]+(?: \d{1,2}(?:st|nd|rd|th)?)?"
                       r"|\d{1,2}(?:st|nd|rd|th)? [a-z]+|\d{4}-\d{2}-\d{2})\.?\s*$", re.I)


def _section(notes: str) -> str:
    m = re.search(r"^##\s+Action items\s*\n(.*?)(?=^##\s|\Z)", notes, re.S | re.M | re.I)
    return m.group(1) if m else ""


def parse_notes(notes: str, base: dt.date) -> list[dict]:
    """The `## Action items` lines of notes.md as items (no model). Checked boxes are done work: not listed."""
    out = []
    for line in _section(notes).splitlines():
        m = _LINE.match(line)
        if not m or m.group("box") in "xX":
            continue
        owner = (m.group("owner") or "").strip()
        if owner.lower() in ("unassigned", "unknown", "nobody", "?", "tbd", "none"):
            owner = ""
        rest = m.group("rest").strip()
        at = None
        s = _STAMP.search(rest)
        if s:
            at = int(s.group(1) or 0) * 3600 + int(s.group(2)) * 60 + int(s.group(3))
            rest = rest[:s.start()].rstrip()
        due = None
        for pattern in (_DUE_TAIL, _DUE_BARE):
            d = pattern.search(rest)
            if d:
                got = resolve_due(d.group(1), base)
                if got or pattern is _DUE_TAIL:
                    due = got
                    rest = rest[:d.start()].rstrip(" -–—,")
                    break
        rest = re.sub(r"^[-–—:]\s*", "", rest).strip()
        if not rest or rest.lower().startswith("none recorded"):
            continue
        if not owner and ":" in rest[:40]:                # "Sam: send the deck"
            head, _, tail = rest.partition(":")
            if re.fullmatch(r"[A-Z][\w'-]*(?: [A-Z][\w'-]*)?", head.strip()):
                owner, rest = head.strip(), tail.strip()
        mine = owner.lower() in ("you", "me", "i")
        out.append({"text": rest, "owner": "You" if mine else (owner or None), "due": due,
                    "target": "reminders" if mine or not owner else "note",
                    "detail": "", "quote": "", "at": at, "source": "notes"})
    return out


def _dedupe(rows: list[dict]) -> list[dict]:
    seen, out = set(), []
    for r in rows:
        k = _key(r.get("text"))
        if k and k not in seen:
            seen.add(k)
            out.append(r)
    return out


_PROMPT = """You list the action items of a meeting for its owner ("You" is the person who recorded it).
Use ONLY what the notes (and transcript excerpt) say. Rules:
- one item per concrete task somebody agreed to do; no decisions, no discussion points, no vague wishes.
- "owner": "You" when the user took it on, the person's name when the notes name who does it, otherwise null.
  NEVER guess an owner.
- "due": an ISO date (YYYY-MM-DD) only when a day or date was said, worked out from the meeting date {date}
  ({weekday}) - "by Friday" is the next Friday after the meeting day. null when no day was said. NEVER guess.
- "target": where it should go, one of {targets}. Use "reminders" for the user's own to-dos, "calendar" for
  something that needs a time slot (a meeting, a call, a review session), an app from the list only when the notes
  say so (a ticket / issue -> linear or jira, a doc or page -> notion, a task -> todoist), "slack" or "email" for
  "tell / send X a message / email", "agent" for work a coding or research agent can do on the computer, "note" for
  other people's tasks that are only to be remembered.
- "detail": team / project / channel / recipient if said, else "".
- "quote": the short words from the notes that this comes from, "at": seconds from the start when a [m:ss] stamp
  is given, else null. At most {most} items.
Reply as JSON: {{"items": [{{"text", "owner", "due", "target", "detail", "quote", "at"}}]}}

Meeting: {title}
Notes:
{notes}
{transcript}"""


def _ask_model(folder, notes: str, base: dt.date) -> list[dict] | None:
    """The model's items, or None when no model answered or the answer is unusable."""
    from mint.core import llm
    try:
        from mint.tools import meetings
        models = list(getattr(meetings, "NOTES_MODELS", None) or [])
    except Exception:
        models = []
    transcript = ""
    try:
        text = (Path(folder) / "transcript.md").read_text()
        if len(text) <= TRANSCRIPT_EXCERPT:
            transcript = "\nTranscript:\n" + text
    except OSError:
        pass
    prompt = _PROMPT.format(date=base.isoformat(), weekday=_DAYS[base.weekday()].title(),
                            targets=", ".join(allowed_targets()), most=MAX_ITEMS, title=meeting_title(folder),
                            notes=notes[:20000], transcript=transcript)
    try:
        data = llm.think(prompt, models or None, json=True, kind="meeting action items")
    except Exception as error:
        log.info("action items: model failed: %s", str(error)[:160])
        return None
    rows = data.get("items") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        return None
    out = []
    ok = set(allowed_targets())
    for r in rows:
        if not isinstance(r, dict) or not str(r.get("text") or "").strip():
            continue
        row = {k: r.get(k) for k in ("text", "owner", "due", "target", "detail", "quote", "at")}
        due = _iso_date(row["due"]) or (resolve_due(row["due"], base) if row["due"] else None)
        row["due"] = due
        target = str(row["target"] or "").lower().strip()
        row["target"] = target if target in ok else "reminders"
        row["source"] = "notes"
        out.append(row)
    return out


def _have(folder) -> set[str]:
    """The wordings already in items.json: what each item says now and what it was first found as."""
    out = set()
    for i in load(folder)["items"]:
        out |= {_key(i.get("text")), _key(i.get("orig"))}
    return out - {""}


def _merge(folder, rows: list[dict]) -> list[dict]:
    """Add the extracted rows to items.json: a task already there keeps its id, number, status and the user's edits;
    a new one gets the next id. Items the user or the live suggestions added stay."""
    with _locked(folder):
        have = _have(folder)
        for row in rows:
            if _key(row["text"]) in have:
                continue
            add(folder, row)
        return load(folder)["items"]


def notes_fingerprint(folder) -> str:
    """A short hash of the notes as the model read them (without the "Done after the meeting" receipts, which Mint
    itself keeps rewriting). '' when there are no notes."""
    import hashlib
    try:
        text = (Path(folder) / "notes.md").read_text()
    except OSError:
        return ""
    text = re.sub(r"^## Done after the meeting\s*\n.*?(?=^## |\Z)", "", text, flags=re.S | re.M)
    return hashlib.sha1(text.strip().encode()).hexdigest()[:16]


def extracted_current(folder) -> bool:
    """items.json already holds what extract() finds in the notes as they are now."""
    fp = notes_fingerprint(folder)
    return bool(fp) and load(folder).get("extracted") == fp


def extract(folder) -> list[dict]:
    """The meeting's action items: found in notes.md by the model (regex fallback), saved in items.json, returned.
    Run again, nothing is duplicated and nothing the user did is lost. [] when the meeting has no notes."""
    folder = Path(folder)
    try:
        notes = (folder / "notes.md").read_text()
    except OSError:
        return load(folder)["items"]
    base = meeting_date(folder)
    rows = _ask_model(folder, notes, base) if _section(notes) or len(notes) > 200 else None
    plain = parse_notes(notes, base)
    if rows is None:
        rows = plain
    else:                                    # the model is better at targets; the notes' own words win on facts
        by_text = {_key(p["text"]): p for p in plain}
        for r in rows:
            p = by_text.get(_key(r["text"]))
            if p:
                r["due"] = r["due"] or p["due"]
                r["at"] = r["at"] if r["at"] is not None else p["at"]
                r["owner"] = r["owner"] or p["owner"]
    rows = _dedupe(rows)[:MAX_ITEMS]
    existing = len(load(folder)["items"])
    room = max(0, MAX_ITEMS - existing)
    have = _have(folder)
    fresh = [r for r in rows if _key(r["text"]) not in have][:room if existing else MAX_ITEMS]
    with _locked(folder):
        merged = _merge(folder, fresh)
        data = load(folder)
        data["extracted"] = notes_fingerprint(folder)
        save(folder, data)
    return merged


# --- across meetings -------------------------------------------------------------------------------------------

def pending(days: int | None = None) -> list[dict]:
    """Open items (suggested / approved / running) of the recorded meetings of the last `days` days (None: all),
    newest meeting first; each also has "folder", "meeting" (the title) and "meeting_date"."""
    from mint.tools import meetings
    out = []
    today = dt.date.today()
    try:
        rows = meetings.list_meetings(500)
    except Exception:
        log.info("pending: no meetings", exc_info=True)
        return out
    for m in rows:
        folder = Path(m["folder"])
        if not _path(folder).exists():
            continue
        day = meeting_date(folder)
        if days is not None and (today - day).days > int(days):
            continue
        for i in load(folder)["items"]:
            if i.get("status") in OPEN_STATUSES:
                out.append(dict(i, folder=str(folder), meeting=m.get("title") or meeting_title(folder),
                                meeting_date=day.isoformat()))
    return out
