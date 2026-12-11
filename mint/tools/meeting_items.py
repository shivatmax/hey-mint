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
_FIELDS = ("text", "owner", "due", "target", "detail", "quote", "at", "source", "status", "receipt", "error", "voice")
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
    voice = " ".join(str(out["voice"] or "").split())
    out["voice"] = voice[:30] if re.fullmatch(r"(?:Others|Person) \(\d+\)", voice) and not out["owner"] else None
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


def parse_notes(notes: str, base: dt.date, people: "People | None" = None) -> list[dict]:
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
        if not owner and ":" in rest[:40]:                # "Sam: send the deck": only when Sam is a known person
            head, _, tail = rest.partition(":")
            if re.fullmatch(r"[A-Z][\w'-]*(?: [A-Z][\w'-]*)?", head.strip()) \
                    and (people is None or people.owner(head.strip())):
                owner, rest = head.strip(), tail.strip()
        if people is not None:
            owner = people.owner(owner, trusted=True) or ""
        mine = owner.lower() in ("you", "me", "i")
        out.append({"text": rest, "owner": "You" if mine else (owner or None), "due": due,
                    "target": "reminders" if mine or not owner else "note",
                    "detail": "", "quote": "", "at": at, "source": "notes"})
    return out


# --- who is who ------------------------------------------------------------------------------------------------
# An owner is "You" (the user), a name that really is in this meeting, or nobody (None, shown as "Someone").
# A wrong name is worse than no name, so a name the model made up is dropped.

_TURN = re.compile(r"^\[(?:(\d+):)?(\d{1,2}):(\d{2})\]\s*\*\*(.+?):\*\*\s*(.*)$")
_NOBODY = {"", "unassigned", "unknown", "nobody", "none", "n/a", "?", "tbd", "null", "someone", "others", "other",
           "everyone", "everybody", "team", "all", "speaker", "voice", "them", "they", "the team"}
_NOT_NAMES = {"marketing", "sales", "design", "engineering", "finance", "legal", "support", "product", "ops",
              "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "today", "tomorrow",
              "okay", "ok", "sure", "thanks", "so", "also", "yes", "no", "maybe", "customer", "client", "team",
              "reminder", "note", "notes", "priority", "update", "action", "actions", "follow-up", "followup", "follow",
              "deadline", "next", "steps", "step", "budget", "todo", "to-do", "decision", "decisions", "blocker",
              "owner", "both", "anyone", "everyone", "everybody", "else", "review", "send", "call", "pricing",
              "planning", "launch", "meeting", "item", "task", "open", "question", "questions", "risk", "idea",
              "january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
              "november", "december", "tbd", "unassigned", "someone", "somebody", "nobody", "all", "group",
              "department", "dept", "other", "others", "key", "summary", "agenda", "goal", "goals", "status"}
_ME = {"you", "me", "i", "myself", "user", "the user", "yourself"}
def _folded(s: str) -> str:
    return " ".join(re.sub(r"[^\w\s'-]", " ", str(s or "").lower()).split())


def user_name() -> str:
    """The name from Settings > You ('' when not set)."""
    try:
        from mint.core import prefs
        return " ".join(str(prefs.get("user_name") or "").split())
    except Exception:
        return ""


def read_turns(folder) -> list[dict]:
    """transcript.md as [{"t": seconds, "who": "You" | name | "Others", "text": ...}]."""
    try:
        text = (Path(folder) / "transcript.md").read_text()
    except OSError:
        return []
    try:
        from mint.tools import meeting_speakers
        room = meeting_speakers.is_room(folder)             # ("Person (n)" is a label only in an in-person meeting)
    except Exception:
        room = False
    out = []
    for line in text.splitlines():
        m = _TURN.match(line.strip())
        if m:
            who = m.group(4).strip()
            voice = ""
            if re.fullmatch(r"(?:Others|Other|Speaker|Voice" + ("|Person" if room else "") + r")(?:\s*\(?\d+\)?)?", who, re.I):
                number = re.search(r"(\d+)", who)
                kind = "Person" if who.lower().startswith("person") else "Others"   # (a voice of the room, or of the call)
                voice = f"{kind} ({number.group(1)})" if number else ""     # which voice said it
                who = "Others"
            elif who.lower() in _ME:
                who = "You"
            out.append({"t": int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3)), "who": who,
                        "text": m.group(5).strip(), "voice": voice})
    return out


class People:
    """Who was in a meeting: the user, the invited people, the names that spoke."""

    def __init__(self, me: str = "", attendees=(), speakers=(), corpus: str = ""):
        self.me = me.strip()
        self.attendees = [a for a in dict.fromkeys(" ".join(str(a).split()) for a in attendees) if a]
        self.speakers = [s for s in dict.fromkeys(speakers) if s and s not in ("You", "Others")]
        self.corpus = _folded(corpus)

    @property
    def names(self) -> list[str]:
        return list(dict.fromkeys(self.attendees + self.speakers))

    def _is_me(self, name: str) -> bool:
        low = _folded(name)
        if low in _ME:
            return True
        mine = _folded(self.me)
        if not mine:
            return False
        if low == mine:
            return not (" " not in mine and self._others_named(low))      # "Sam" and an invited "Sam Rivera"
        # a bare first name is the user only when nobody else in the meeting has it
        return low == mine.split()[0] and not self._others_named(low)

    def _others_named(self, first: str) -> list[str]:
        """People other than the user whose first name is `first`."""
        mine = _folded(self.me)
        return [n for n in self.names if _folded(n) != mine and _folded(n).split()[:1] == [first]]

    def _match(self, name: str) -> str:
        """A known full name for a first name or a full name, '' when nobody (or two people) fit."""
        low = _folded(name)
        for n in self.names:
            if _folded(n) == low:
                return n
        if not low or " " in low:
            return ""
        hits = [n for n in self.names if _folded(n).split()[:1] == [low]]
        mine = _folded(self.me).split()[:1]
        if mine == [low] and hits:                       # the user has this first name too: two people fit
            return ""
        return hits[0] if len(hits) == 1 else ""

    def owner(self, raw, trusted: bool = False) -> str | None:
        """What the notes or the model call the owner -> "You", a real name, or None (never a guess).
        `trusted`: the notes' own `**Name**` when there is no invite and no named speaker to check it against."""
        name = " ".join(str(raw or "").split())
        name = re.sub(r"\s*\((?:you|me)\)$", "", name, flags=re.I)
        low = _folded(name)
        if low in _NOBODY or re.fullmatch(r"(?:others|speaker|voice)\s*\(?\d+\)?", low):
            return None
        if self._is_me(name):
            return "You"
        if self.me and _folded(self.me).split()[:1] == [low]:
            return None                                  # a first name the user shares with someone else
        found = self._match(name)
        if found:
            return "You" if self._is_me(found) else found
        # an invited person or a speaker label only: a word from the talk ("Marketing", "Friday") is not a person
        if trusted and not self.names and re.fullmatch(r"[A-Z][a-z'’-]*(?: [A-Z][a-z'’-]*)?", name) \
                and not any(w in _NOT_NAMES for w in low.split()):
            return name
        return None

    def block(self) -> str:
        """The 'who is who' lines for a prompt."""
        lines = []
        if self.me:
            lines.append(f'The user is {self.me} (their microphone: speaker "You").')
        else:
            lines.append('The user is the speaker "You" (their microphone); their name is not known.')
        if self.attendees:
            lines.append("Invited (calendar): " + ", ".join(self.attendees) + ".")
        spoke = [s for s in self.speakers if s not in self.attendees]
        if spoke:
            lines.append("Named in the transcript: " + ", ".join(spoke) + ".")
        return "\n".join(lines)


def people_for(folder_or_meta, corpus: str = "") -> People:
    """People for a meeting folder (reads meta.json, transcript.md, notes.md) or a meta dict."""
    if isinstance(folder_or_meta, dict):
        meta, turns, notes = folder_or_meta, [], ""
    else:
        meta, turns = meeting_meta(folder_or_meta), read_turns(folder_or_meta)
        try:
            notes = (Path(folder_or_meta) / "notes.md").read_text()
        except OSError:
            notes = ""
    event = meta.get("event") or {}
    me = user_name()
    attendees = []
    for p in event.get("attendees") or []:
        name = " ".join(str(p.get("name") or "").split())
        if not name or "@" in name:
            continue
        if p.get("self"):
            me = me or name
            continue
        attendees.append(name)
    text = (" ".join(t["text"] for t in turns) if turns else notes) + " " + corpus
    return People(me, attendees, [t["who"] for t in turns], text)


_STOP = {"the", "and", "for", "with", "that", "this", "from", "have", "will", "your", "about", "into", "some",
         "then", "them", "they"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", str(text or "").lower()) if len(w) >= 3 and w not in _STOP}


def _overlap(a: str, b: str) -> bool:
    return bool(_words(a) & _words(b))


_VERB_SYNONYMS = {"send": {"send", "email", "mail", "forward", "share"}, "email": {"send", "email", "mail"},
                  "share": {"send", "share", "forward"}, "book": {"book", "reserve", "schedule"},
                  "schedule": {"book", "schedule"}, "fix": {"fix", "solve", "resolve"},
                  "review": {"review", "check"}, "check": {"check", "review", "verify"},
                  "write": {"write", "draft"}, "draft": {"draft", "write"}, "call": {"call", "phone"},
                  "update": {"update", "revise"}}
_PREPS = {"to", "for", "by", "with", "before", "on", "in", "at", "from", "about", "into", "after", "of", "as"}
_DET = {"the", "a", "an", "our", "my", "your", "this", "that", "those", "these", "some", "all", "any", "and"}
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_LEAD = r"(?:(?:okay|ok|yes|yeah|yep|sure|alright|so|right|well)[,.]?\s+)?"
_COMMITS = re.compile(r"^" + _LEAD + r"(?:i['’]ll|i will|i can|i['’]m going to|let me)\s+(?P<rest>.+)$", re.I)
_BLOCK = re.compile(r"\b(?:not|never|if|maybe|might|should|unless|perhaps|probably|know|sorry|but|though|however|"
                    r"except)\b|n['’]t\b|;|\b(?:ask|tell|get|have)\s+\w+(?: \w+)?\s+to\b", re.I)
_CLAUSES = re.compile(r"['’]ll\b|\bwill\b|\bcan\b|\bgoing to\b|\blet me\b", re.I)
_YESW = r"(?:yes|yeah|yep|yup|sure|ok|okay|alright|absolutely|of course)"
_AFFIRM = (r"(?:will do|i['’]ll do it|i will do it|i['’]ll handle it|i will handle it|on it|i['’]m on it|"
           r"no problem|sure thing|i can do that|consider it done|can do|got it|i['’]ll take it|i will take it)")
_PLAIN_YES = re.compile(r"^(?:\s*(?:" + _YESW + "|" + _AFFIRM + r")\b[\s,.!]*)+$", re.I)
_BLOCK_A = re.compile(r"\b(?:could|or|whenever|once|after|when)\b|as long as", re.I)
_RIVAL_LEAD = re.compile(r"^\s*(?:(?:no|nope|actually|wait|well|hmm|ok|okay|yes|yeah|so)\b[,.]?\s*)+", re.I)
_WHOLE_GROUP = re.compile(r"^(?:all|everyone|everybody|guys|folks|both|team|y['’]all)\b", re.I)
_FILLER = {"please", "just", "then", "now", "also", "really", "definitely", "happy", "ahead", "straight", "away",
           "right", "back", "soon", "myself", "immediately", "again", "first", "asap", "today", "tomorrow", "tonight",
           "later", "morning", "afternoon", "evening", "week", "weekend", "next", "end", "day", "monday", "tuesday",
           "wednesday", "thursday", "friday", "saturday", "sunday", "january", "february", "march", "april", "may",
           "june", "july", "august", "september", "october", "november", "december", "this", "have", "get", "okay"}
_VOCATIVE = re.compile(r"^\s*([A-Z][\w'’-]*(?: [A-Z][\w'’-]*)?)\s*([,:])\s+(?P<rest>.+)$")
_POLITE = re.compile(r"^(?:(?:can|could|would|will) you(?: please)?|please)\s+", re.I)
_HEDGE = re.compile(r"\b(?:actually|never ?mind|sorry|no|nope|instead|meant|already|kidding|not|cannot)\b|n['’]t\b",
                    re.I)
_TAKES = re.compile(r"\b(?:i['’]ll|i will|let me|i can|i['’]ll take|i['’]ll handle|i['’]ll do it)\b", re.I)
_CLAUSE_MARK = re.compile(r"\b(?:and|but|or|then|because|unless|if|too|also)\b|;", re.I)
_OBJ_PRONOUNS = {"me", "us", "it", "him", "her", "them", "you", "'em"}
_RETRACT = re.compile(r"\b(?:actually|hold off|forget|wait|stop|instead|never ?mind|scratch that)\b", re.I)
_UNNAMED_ASK = re.compile(r"^" + _LEAD + r"(?:(?:can|could|would|will) you(?: please)?|please)\s+", re.I)


def _item_parts(item: str) -> tuple[str, list[str]]:
    """(the verb, the content nouns before any 'to / for / by ...') of an item text."""
    words = re.findall(r"[a-z0-9']+", str(item or "").lower())
    words = [w for w in words if w not in ("please", "need", "needs")]
    if words and words[0] == "to":
        words = words[1:]
    if not words:
        return "", []
    nouns = []
    for w in words[1:]:
        if w in _PREPS:
            break
        if len(w) >= 3 and w not in _DET and w not in _STOP:
            nouns.append(w)
    return words[0], nouns


def _same(a: str, b: str) -> bool:
    return a == b or a.rstrip("s") == b.rstrip("s")


def _matches(item: str, sentence: str) -> bool:
    """The item's verb (or a close synonym) AND all its content nouns are in the sentence."""
    verb, nouns = _item_parts(item)
    if not verb or not nouns:
        return False
    got = re.findall(r"[a-z0-9']+", sentence.lower())
    verbs = {verb} | _VERB_SYNONYMS.get(verb, set())
    return any(w in verbs for w in got) and all(any(_same(n, w) for w in got) for n in nouns)


def _names_in(sentence: str, people: "People", skip: str = "") -> bool:
    """Another person's first name is said in the sentence."""
    low = sentence.lower()
    skipped = (_folded(skip).split() or [""])[0]
    for n in people.names + ([people.me] if people.me else []):
        first = (_folded(n).split() or [""])[0]
        if first and first != skipped and re.search(rf"(?<!\w){re.escape(first)}(?!\w)", low):
            return True
    return False


def _starts_with_verb(item: str, core: str) -> bool:
    """The ask goes straight to the item's verb ("send the deck", "please send ...")."""
    verb, _nouns = _item_parts(item)
    words = re.findall(r"[a-z0-9']+", core.lower())
    return bool(words) and words[0] in ({verb} | _VERB_SYNONYMS.get(verb, set()))


def _plain_yes(reply: str, people: "People") -> bool:
    """The whole reply is a yes-word and/or a known affirmation ("will do", "on it") - nothing else."""
    return bool(reply.strip(" .,!")) and bool(_PLAIN_YES.match(reply.strip()))


def _item_tail(item: str) -> list[str]:
    """Content words after the first 'to / for / by ...' of an item ("Send the deck to the board" -> board)."""
    words = re.findall(r"[a-z0-9']+", str(item or "").lower())
    for n, w in enumerate(words):
        if w in _PREPS and n:
            return [x for x in words[n + 1:] if (len(x) >= 3 or x in _OBJ_PRONOUNS) and x not in _DET
                    and (x not in _STOP or x in _OBJ_PRONOUNS) and x not in _PREPS and x not in _FILLER]
    return []


def _clean_commit(item: str, sent: str, rest: str, people: "People", ask: bool = False) -> bool:
    """Rule A's extra checks: the whole item (its tail too), nothing it lacks, no unknown capitalised name.
    `ask`: the sentence is what a person was asked to do (a question mark is fine there)."""
    if (sent.rstrip().endswith("?") and not ask) or _BLOCK_A.search(sent):
        return False
    got = re.findall(r"[a-z0-9']+", sent.lower())
    if not all(any(_same(t, w) for w in got) for t in _item_tail(item)):
        return False
    verb, _nouns = _item_parts(item)
    known = {w for w in re.findall(r"[a-z0-9']+", str(item or "").lower())} | {verb} | _VERB_SYNONYMS.get(verb, set())
    for w in re.findall(r"[a-z0-9']+", rest.lower()):
        if w in _OBJ_PRONOUNS and not any(_same(w, k) for k in known):
            return False                                    # "me", "us", "it", "him", "them": a recipient it lacks
        if len(w) >= 3 and w not in _DET and w not in _PREPS and w not in _STOP and w not in _FILLER \
                and not any(_same(w, k) for k in known) and not w.isdigit():
            return False                                    # it adds an object or a recipient the item lacks
    for tok in sent.split()[1:]:
        w = tok.strip(".,!?;:\"'()")
        if w[:1].isupper() and w not in ("I", "I'll", "I'm", "I'd", "I've") and w.lower() not in _FILLER:
            return False                                    # a capitalised name nobody here has
    return True


def _rival(item: str, sent: str) -> bool:
    """Somebody else-style commitment to the same thing: "No, I'll send the deck" (verb and a noun of the item)."""
    stripped = _RIVAL_LEAD.sub("", sent, count=1)
    if not _COMMITS.match(stripped):
        return False
    verb, nouns = _item_parts(item)
    got = re.findall(r"[a-z0-9']+", stripped.lower())
    verbs = {verb} | _VERB_SYNONYMS.get(verb, set())
    return any(w in verbs for w in got) and (not nouns or any(any(_same(n, w) for w in got) for n in nouns))


def infer_owner(at, turns: list[dict], people: People, text: str = "", claims: dict | None = None) \
        -> tuple[str | None, str]:
    """Fallback owner from the speaker turns, only for what is plain; everything else is None ("Someone").
    A. one clean clause "I'll <verb> <the item's nouns>" -> the speaker.
    B. "Name, can you <verb> ..." (or an imperative "Name: <verb> ...") with a plain yes from that person within two
       turns -> that person; an imperative from You with no reply at all -> Name.
    C. "Can you <verb> ..." with no name, in a call of two voices, answered with a plain yes -> who answered.
    Several different owners found, or none -> (None, the line that fits the item best).
    `claims` (optional) is filled with {"Others (2)": line} for rule A said by a numbered voice that has no name: the
    task is that voice's, so naming the voice later (meeting_speakers.rename_voice) gives the task its owner."""
    if at is None or not turns or not text:
        return None, ""
    idx = [k for k, t in enumerate(turns) if at - 60 <= t["t"] <= at + 5]
    if not idx:
        return None, ""

    def line(t):
        return f"{t['who']}: {t['text']}"[:200]

    def who_of(label):
        return "You" if label == "You" else people.owner(label)

    fits = [turns[k] for k in idx if _overlap(text, turns[k]["text"])]
    best = line(fits[-1]) if fits else ""
    voices = {t["who"] for t in turns}
    def stands(d, label, owner, rest_of_turn=()):
        """Nothing after the deciding turn cancels it: within the next 4 turns / 60 s nobody hedges or retracts
        (actually, never mind, sorry, no, instead, meant, already, not, can't), names another known person, or - a
        different speaker - commits; and the rest of the deciding turn does none of that either."""
        skip = people.me if owner == "You" else owner
        for text_ in rest_of_turn:
            if _HEDGE.search(text_) or _names_in(text_, people, skip or ""):
                return False
        for x in turns[d + 1:d + 5]:
            if x["t"] - turns[d]["t"] > 60:
                break
            if _HEDGE.search(x["text"]) or _names_in(x["text"], people, skip or ""):
                return False
            if x["who"] != label and _TAKES.search(x["text"]):
                return False
        return True

    found: dict[str, str] = {}
    rivals: set[str] = set()
    for k in idx:
        t = turns[k]
        for sent in _SENTENCE.split(t["text"].strip()):
            sent = sent.strip()
            if sent and _rival(text, sent):
                rivals.add(who_of(t["who"]) or "?" + t["who"])
            if not sent or not _matches(text, sent):
                continue
            vocative = _VOCATIVE.match(sent)
            said = sent
            if vocative and _COMMITS.match(vocative.group("rest")) and people.owner(vocative.group(1)):
                # "Alex, I'll send it": the speaker's, never Alex's
                said = vocative.group("rest")
                vocative = None
            commit = _COMMITS.match(said)
            if commit:                                                       # A
                if _BLOCK.search(said) or len(_CLAUSES.findall(said)) != 1 or _names_in(said, people) \
                        or not _clean_commit(text, said, commit.group("rest"), people):
                    continue
                if t["who"] != "Others" and who_of(t["who"]):
                    tail = _SENTENCE.split(t["text"].strip())
                    tail = tail[tail.index(sent) + 1:] if sent in tail else []
                    if stands(k, t["who"], who_of(t["who"]), tail):
                        found[who_of(t["who"])] = line(t)
                elif t["who"] == "Others" and t.get("voice") and claims is not None:
                    tail = _SENTENCE.split(t["text"].strip())
                    tail = tail[tail.index(sent) + 1:] if sent in tail else []
                    if stands(k, t["who"], None, tail):          # the same checks as for a named speaker
                        claims[t["voice"]] = line(t)
                continue
            if vocative:                                                     # B: "Name, can you <verb> ..."
                asked = people.owner(vocative.group(1))
                body = vocative.group("rest")
                opener = _POLITE.match(body)
                core = body[opener.end():] if opener else ""
                if not asked or not opener or not _starts_with_verb(text, core) or _BLOCK.search(core) \
                        or _names_in(body, people, vocative.group(1)) or _WHOLE_GROUP.match(core) \
                        or not _clean_commit(text, core, core, people, ask=True):
                    continue
                answerer = None
                asked_by = t["who"]
            elif _UNNAMED_ASK.match(sent) and len(voices) <= 2:              # C: "Can you <verb> ..."
                core = _UNNAMED_ASK.sub("", sent, count=1)
                if not _starts_with_verb(text, core) or _BLOCK.search(core) or _WHOLE_GROUP.match(core) \
                        or _names_in(core, people) or not _clean_commit(text, core, core, people, ask=True):
                    continue
                asked = None
            else:
                continue
            # the yes is the VERY NEXT turn, nobody asks or questions anything after this ask, nobody takes it back
            later = _SENTENCE.split(t["text"].strip())
            later = later[later.index(sent) + 1:] if sent in later else []
            if any("?" in x or _UNNAMED_ASK.match(x) or _VOCATIVE.match(x) or _RETRACT.search(x)
                   or _CLAUSE_MARK.search(x) or _names_in(x, people) for x in later):
                continue
            if _RETRACT.search(sent) or k + 1 >= len(turns):
                continue
            reply = turns[k + 1]
            who = who_of(reply["who"])
            if asked is not None and who != asked:
                continue
            if asked is None and (reply["who"] == t["who"] or not who):
                continue
            if not _plain_yes(reply["text"], people):
                continue
            if any(_RETRACT.search(x["text"]) for x in turns[k + 2:k + 4] if x["who"] == t["who"]):
                continue
            if stands(k + 1, reply["who"], who):
                found[who] = line(t)
    if len(found) == 1 and not (rivals - set(found)):          # a rival commitment makes it unclear
        who, quote = next(iter(found.items()))
        return who, quote
    return None, best


def _dedupe(rows: list[dict]) -> list[dict]:
    seen, out = set(), []
    for r in rows:
        k = _key(r.get("text"))
        if k and k not in seen:
            seen.add(k)
            out.append(r)
    return out


_PROMPT = """You list the action items of a meeting for its owner ("You" is the person who recorded it).
Who is who:
{people}
Use ONLY what the notes (and transcript excerpt) say. Rules:
- one item per concrete task somebody agreed to do; no decisions, no discussion points, no vague wishes.
- "owner": "You" when the user took it on (they said "I'll ...", or were asked and agreed), the person's full name
  (as written in the Who-is-who lines) when the notes or the speakers' turns say who does it, otherwise null.
  A first name ("Sam") means the invited person with that first name. NEVER guess an owner and never use a name
  that is not in the meeting; null is better than a wrong name. "Others" is not a person: null.
- "due": an ISO date (YYYY-MM-DD) only when a day or date was said, worked out from the meeting date {date}
  ({weekday}) - "by Friday" is the next Friday after the meeting day. null when no day was said. NEVER guess.
- "target": where it should go, one of {targets}. Use "reminders" for the user's own to-dos, "calendar" for
  something that needs a time slot (a meeting, a call, a review session), an app from the list only when the notes
  say so (a ticket / issue -> linear or jira, a doc or page -> notion, a task -> todoist), "slack" or "email" for
  "tell / send X a message / email", "agent" for work a coding or research agent can do on the computer, "note" for
  other people's tasks that are only to be remembered.
- "detail": team / project / channel / recipient if said, else "".
- "quote": one short line of what was said, with who said it ("Sam: I'll send the deck by Friday"), "at": seconds from the start when a [m:ss] stamp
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
                            people=people_for(folder).block(),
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
    people = people_for(folder)
    plain = parse_notes(notes, base, people)
    if rows is None:
        rows = plain
    else:                                    # the model is better at targets; the notes' own words win on facts
        by_text = {_key(p["text"]): p for p in plain}
        for r in rows:
            p = by_text.get(_key(r["text"]))
            if p:
                r["due"] = r["due"] or p["due"]
                r["at"] = r["at"] if r["at"] is not None else p["at"]
                r["_notes_owner"] = p["owner"]
    turns = read_turns(folder)
    own_lines = {id(p) for p in plain}       # rows read straight from the notes' own `**Name**` lines
    for r in rows:                           # names are checked against the meeting; gaps are filled from the talk
        r["owner"] = people.owner(r.get("owner"), trusted=id(r) in own_lines) or r.pop("_notes_owner", None)
        r.pop("_notes_owner", None)
        claims: dict = {}
        who, line = infer_owner(r.get("at"), turns, people, r.get("text") or "", claims)
        r["owner"] = r["owner"] or who
        if not r["owner"] and len(claims) == 1:
            r["voice"] = next(iter(claims))                   # the numbered voice that took it on (named later)
        if not r.get("quote") and line:
            r["quote"] = line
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
