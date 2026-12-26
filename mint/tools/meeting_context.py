# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
# ruff: noqa: DTZ006, DTZ011, BLE001
"""Common context for meetings: the calendar event behind a call, who was in it, one searchable index of every
recorded meeting, a short brief before the next one, and names on "Others" in the transcript.

* event_now / upcoming     - the Calendar event happening now (EventKit, never asks for access), with attendees.
* attach_event(folder, e)  - writes meta.json["event"] (atomic; other fields stay).
* index / reindex_all      - SQLite FTS5 at <support>/meetings.db: one row per meeting + a people table.
* search / people / answer - "what did Rahul promise last week", "what is still open with the design team".
* remember(folder)         - decisions and commitments, with date and meeting, into Mint's memory (small, deduped).
* name_speakers(folder)    - "Others (2)" -> an attendee's name, only when the talk makes it clear.
* brief_for / start_watch  - what to remember before a meeting, one minute before it starts (hook `on_brief`).
* today()                  - lines for the daily briefing.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib
import json
import logging
import math
import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

from mint.core import pools

log = logging.getLogger("mint.tools.meeting_context")

CACHE_SECONDS = 60
RECHECK_SECONDS = 600           # the watch looks at the calendar again at least this often
TRANSCRIPT_CLIP = 60_000        # characters of transcript kept in the index
_cache: dict = {}
_cache_lock = threading.Lock()
_db_lock = threading.RLock()

CALL_LINK = re.compile(
    r"https?://[^\s<>\"')\]]*(?:meet\.google\.com|zoom\.us|zoomgov\.com|teams\.microsoft\.com|teams\.live\.com|"
    r"whereby\.com|webex\.com|app\.slack\.com/huddle|slack\.com/huddle|meet\.jit\.si|around\.co|discord\.(?:com|gg)|"
    r"gotomeet(?:ing)?\.com|ringcentral\.com|facetime\.apple\.com|tuple\.app|bluejeans\.com|"
    r"chime\.aws)[^\s<>\"')\]]*", re.IGNORECASE)


# --- small helpers ---------------------------------------------------------------------------------------

def _pref(key: str, default):
    try:
        from mint.core import prefs
        value = prefs.get(key)
    except Exception:
        return default
    return default if value is None or value == "" else value


def _int_pref(key: str, default: int, lo: int, hi: int) -> int:
    """A numeric pref, whatever was stored in it: bad values fall back to the default, good ones are clamped."""
    try:
        value = float(_pref(key, default))
        if not math.isfinite(value):
            raise ValueError(value)
    except (TypeError, ValueError):
        value = default
    return int(min(hi, max(lo, value)))


def _now() -> float:
    return time.time()


def support_dir() -> Path:
    """~/Library/Application Support/Mint (tests point this somewhere else)."""
    path = Path.home() / "Library" / "Application Support" / "Mint"
    path.mkdir(parents=True, exist_ok=True)
    return path


def meetings_root() -> Path:
    from mint.core import config
    return config.storage("Meetings")


def _sibling(name: str):
    """Another meetings-v2 module (meeting_items, meeting_rules), or None when it does not exist (yet)."""
    for pkg in (__package__, "mint.tools.registry", "mint"):
        if not pkg:
            continue
        try:
            return importlib.import_module(f"{pkg}.{name}")
        except ImportError:
            continue
        except Exception:
            log.info("%s failed to load", name, exc_info=True)
            return None
    return None


def _v(obj, name: str, default=None):
    """obj.name() for PyObjC objects (and test fakes); default when missing or failing."""
    try:
        member = getattr(obj, name)
        return member() if callable(member) else member
    except Exception:
        return default


def _iso(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).isoformat(timespec="seconds")


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json_atomic(path: Path, data: dict) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    tmp.replace(path)


def _read_text(path: Path) -> str:
    try:
        return path.read_text()
    except (OSError, UnicodeDecodeError):
        return ""


# --- the calendar event ----------------------------------------------------------------------------------

def _email_of(participant) -> str:
    url = _v(participant, "URL")
    text = ""
    if url is not None:
        text = str(_v(url, "absoluteString") or url)
    text = re.sub(r"^mailto:", "", text.strip(), flags=re.IGNORECASE)
    return text.lower() if "@" in text else ""


def _name_of(participant, email: str) -> str:
    name = str(_v(participant, "name") or "").strip()
    if name and name.lower() != email:
        return name
    return email.split("@")[0].replace(".", " ").replace("_", " ").title() if email else name


def _call_link(*texts: str) -> str:
    for text in texts:
        found = CALL_LINK.search((text or "").replace("&amp;", "&"))
        if found:
            return found.group().rstrip(".,;:>")
    return ""


def parse_event(ev) -> dict:
    """An EKEvent (or anything shaped like one) -> the contract's event dict."""
    people, own = [], set()
    for a in _v(ev, "attendees") or []:
        if _v(a, "participantType", 1) in (2, 3):          # a room or a resource, not a person
            continue
        email = _email_of(a)
        me = bool(_v(a, "isCurrentUser", False))
        if me and email:
            own.add(email.split("@")[1])
        people.append({"name": _name_of(a, email), "email": email, "self": me})
    org = _v(ev, "organizer")
    organizer = ""
    if org is not None:
        org_email = _email_of(org)
        organizer = _name_of(org, org_email) or org_email
        if _v(org, "isCurrentUser", False) and org_email:
            own.add(org_email.split("@")[1])
    own |= {d.strip().lower() for d in re.split(r"[,\s]+", str(_pref("meeting_own_domains", ""))) if d.strip()}
    others = [p for p in people if p["email"] and not p["self"]]
    # own domains unknown: consent-safe, assume the others are outside (Mint asks) rather than recording silently
    external = bool(others) and (not own or any(p["email"].split("@")[1] not in own for p in others))
    url_field = _v(ev, "URL")
    url_text = str(_v(url_field, "absoluteString") or url_field) if url_field is not None else ""
    link = _call_link(url_text, str(_v(ev, "location") or ""), str(_v(ev, "notes") or ""))
    return {"id": str(_v(ev, "eventIdentifier") or ""), "title": str(_v(ev, "title") or "").strip(),
            "start": _iso(float(_v(_v(ev, "startDate"), "timeIntervalSince1970"))),
            "end": _iso(float(_v(_v(ev, "endDate"), "timeIntervalSince1970"))),
            "attendees": people, "organizer": organizer, "url": link, "external": external}


def _fetch_raw(t0: float, t1: float) -> list:
    """The EKEvents between two times. Only when Calendar access was already given: never asks."""
    import EventKit
    from Foundation import NSDate
    if EventKit.EKEventStore.authorizationStatusForEntityType_(EventKit.EKEntityTypeEvent) not in (3, 4):
        return []
    from mint.tools import everyday as skills
    store, problem = skills._event_store(EventKit.EKEntityTypeEvent)
    if problem or store is None:
        return []
    predicate = store.predicateForEventsWithStartDate_endDate_calendars_(
        NSDate.dateWithTimeIntervalSince1970_(t0), NSDate.dateWithTimeIntervalSince1970_(t1), None)
    return list(store.eventsMatchingPredicate_(predicate) or [])


def _declined(ev) -> bool:
    for a in _v(ev, "attendees") or []:
        if _v(a, "isCurrentUser", False) and _v(a, "participantStatus", 0) == 3:
            return True
    return False


def _events(t0: float, t1: float) -> list[tuple[float, float, object]]:
    out = []
    try:
        for ev in _fetch_raw(t0, t1):
            if _v(ev, "isAllDay", False) or _declined(ev):
                continue
            b = float(_v(_v(ev, "startDate"), "timeIntervalSince1970"))
            e = float(_v(_v(ev, "endDate"), "timeIntervalSince1970"))
            out.append((b, e, ev))
    except Exception as error:
        log.info("calendar: %s", error)
        return []
    return sorted(out, key=lambda x: x[0])


def _cached(key, make):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_SECONDS:
            return hit[1]
    value = make()
    with _cache_lock:
        _cache[key] = (now, value)
    return value


def event_now(window_min: float = 5) -> dict | None:
    """The calendar event happening now, or starting within `window_min` minutes. None when there is none, when
    Calendar access was not given, or on any error. Cached for 60 s."""
    def make():
        try:
            now = time.time()
            best, best_score = None, -1.0
            for b, e, ev in _events(now - 4 * 3600, now + window_min * 60 + 60):
                if not (b - window_min * 60 <= now <= e):
                    continue
                info = parse_event(ev)
                # a call link beats a plain block of time; the most recently started wins ties
                score = (2 if info["url"] else 0) + (1 if len(info["attendees"]) > 1 else 0) + b / 1e10
                if score > best_score:
                    best, best_score = info, score
            return best
        except Exception as error:
            log.info("event_now: %s", error)
            return None
    return _cached(("now", window_min), make)


def upcoming(hours: float = 12, since: float | None = None) -> list[dict]:
    """Events starting from `since` (default now) within `hours`, soonest first."""
    t0 = since if since is not None else time.time()
    return [parse_event(ev) for b, _e, ev in _events(t0, t0 + hours * 3600) if b >= t0 - 1]


def attach_event(folder, event: dict | None) -> bool:
    """Write meta.json["event"] for the meeting folder, atomically; every other field stays."""
    if not event:
        return False
    folder = Path(folder)
    path = folder / "meta.json"
    try:
        meta = _read_json(path)
        meta["event"] = {k: event.get(k) for k in ("id", "title", "start", "end", "attendees", "organizer",
                                                    "url", "external")}
        _write_json_atomic(path, meta)
        return True
    except OSError as error:
        log.info("attach_event: %s", error)
        return False


# --- notes parsing ---------------------------------------------------------------------------------------

def _section(notes: str, name: str) -> str:
    found = re.search(rf"^##\s+{name}[^\n]*\n(.*?)(?=^##\s|\Z)", notes, re.MULTILINE | re.DOTALL | re.IGNORECASE)
    return found.group(1).strip() if found else ""


def _bullets(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        line = re.sub(r"^\s*[-*]\s*(\[[ xX]\]\s*)?", "", line).strip()
        line = re.sub(r"\s*\[\d+:\d{2}(?::\d{2})?\]\s*$", "", line).strip()
        if line and not re.match(r"none recorded", line, re.IGNORECASE):
            out.append(line)
    return out


def _notes_actions(notes: str) -> list[dict]:
    """Unchecked "- [ ] **owner** - task (due x) [m:ss]" lines of the notes."""
    out = []
    for line in _section(notes, "Action items").splitlines():
        m = re.match(r"\s*[-*]\s*\[( |x|X)\]\s*(.*)", line)
        if not m:
            continue
        body = re.sub(r"\s*\[\d+:\d{2}(?::\d{2})?\]\s*$", "", m.group(2)).strip()
        who = re.match(r"\*\*(.+?)\*\*\s*[-:–—]*\s*(.*)", body)
        owner, text = (who.group(1).strip(), who.group(2).strip()) if who else ("", body)
        if text:
            out.append({"owner": owner, "text": text, "done": m.group(1) != " "})
    return out


def open_items(folder) -> list[dict]:
    """[{owner, text, due}] still to do for one meeting: items.json (meeting_items) when it exists, else the
    unchecked boxes of notes.md."""
    folder = Path(folder)
    items_mod = _sibling("meeting_items")
    if items_mod is not None and (folder / "items.json").exists():
        try:
            data = items_mod.load(folder)
            return [{"owner": i.get("owner") or "", "text": i.get("text") or "", "due": i.get("due") or ""}
                    for i in data.get("items", []) if i.get("status") in ("suggested", "approved", "running", "failed")]
        except Exception:
            log.info("items load failed", exc_info=True)
    return [{"owner": a["owner"], "text": a["text"], "due": ""} for a in _notes_actions(_read_text(folder / "notes.md"))
            if not a["done"]]


# --- the index -------------------------------------------------------------------------------------------

def db_path() -> Path:
    return support_dir() / "meetings.db"


_schema_ready: set[str] = set()     # db files whose schema was already created by this process
_reindex_at: dict[str, float] = {}  # meetings root -> monotonic time of its last reindex_all
REINDEX_MIN_GAP = 5.0               # seconds: search/people/today skip a reindex done more recently than this


def _mono() -> float:
    return time.monotonic()


def _connect() -> sqlite3.Connection:
    path = db_path()
    key = str(path)
    if key in _schema_ready and not path.exists():
        _schema_ready.discard(key)                          # the file was deleted: build it again
    con = sqlite3.connect(key, timeout=10)
    con.row_factory = sqlite3.Row
    if key not in _schema_ready:
        _create_schema(con)
        _schema_ready.add(key)
    return con


def _create_schema(con: sqlite3.Connection) -> None:
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript("""
        CREATE TABLE IF NOT EXISTS meetings(folder TEXT PRIMARY KEY, date TEXT, title TEXT, app TEXT, attendees TEXT,
            event_id TEXT, sig TEXT);
        CREATE VIRTUAL TABLE IF NOT EXISTS mfts USING fts5(folder UNINDEXED, title, attendees, summary, decisions,
            actions, notes, transcript, tokenize='unicode61 remove_diacritics 2');
        CREATE TABLE IF NOT EXISTS people(name TEXT, email TEXT, folder TEXT);
        CREATE INDEX IF NOT EXISTS people_folder ON people(folder);
        CREATE TABLE IF NOT EXISTS facts(key TEXT PRIMARY KEY, at REAL);
    """)


def _signature(folder: Path) -> str:
    parts = []
    for name in ("meta.json", "notes.md", "transcript.md", "items.json"):
        try:
            parts.append(f"{(folder / name).stat().st_mtime_ns}")
        except OSError:
            parts.append("-")
    return "|".join(parts)


def _folder_date(folder: Path, meta: dict) -> str:
    m = re.match(r"\d{4}-\d{2}-\d{2}", folder.name)
    if m:
        return m.group()
    return str(meta.get("started") or "")[:10]


def _meeting_people(meta: dict, notes: str) -> list[tuple[str, str]]:
    seen, out = set(), []
    for p in (meta.get("event") or {}).get("attendees") or []:
        if p.get("self"):
            continue
        key = (p.get("name") or "", (p.get("email") or "").lower())
        if (key[0] or key[1]) and key not in seen:
            seen.add(key)
            out.append(key)
    line = re.search(r"\*\*Attendees:\*\*\s*(.+)", notes)
    if line:
        for name in re.split(r"[,;]|\band\b", line.group(1)):
            name = re.sub(r"\(.*?\)", "", name).strip(" .*")
            if name and name.lower() not in ("you", "me", "none") and not any(name == k[0] for k in seen):
                seen.add((name, ""))
                out.append((name, ""))
    return out


def _write_meeting(con: sqlite3.Connection, folder: Path, sig: str) -> None:
    meta = _read_json(folder / "meta.json")
    notes = _read_text(folder / "notes.md")
    transcript = _read_text(folder / "transcript.md")[:TRANSCRIPT_CLIP]
    title = str(meta.get("title") or (meta.get("event") or {}).get("title") or folder.name[17:] or folder.name)
    people = _meeting_people(meta, notes)
    names = ", ".join(n or e for n, e in people)
    ev = meta.get("event") or {}
    con.execute("DELETE FROM mfts WHERE folder=?", (str(folder),))
    con.execute("DELETE FROM people WHERE folder=?", (str(folder),))
    con.execute("INSERT OR REPLACE INTO meetings VALUES(?,?,?,?,?,?,?)",
                (str(folder), _folder_date(folder, meta), title, str(meta.get("app") or ""), names,
                 str(ev.get("id") or ""), sig))
    con.execute("INSERT INTO mfts VALUES(?,?,?,?,?,?,?,?)",
                (str(folder), title, names + " " + " ".join(e for _n, e in people), _section(notes, "Summary"),
                 "\n".join(_bullets(_section(notes, "Decisions"))),
                 "\n".join(a["owner"] + " " + a["text"] for a in _notes_actions(notes)), notes, transcript))
    con.executemany("INSERT INTO people VALUES(?,?,?)", [(n, e, str(folder)) for n, e in people])


def index(folder) -> bool:
    """Add (or refresh) one meeting in the index. Idempotent: nothing is redone when no file changed. True when it
    was (re)written."""
    folder = Path(folder)
    if not folder.is_dir():
        return False
    try:
        sig = _signature(folder)
        with _db_lock, closing(_connect()) as con, con:
            row = con.execute("SELECT sig FROM meetings WHERE folder=?", (str(folder),)).fetchone()
            if row and row["sig"] == sig:
                return False
            _write_meeting(con, folder, sig)
        _reindex_at.clear()                                   # the index moved: the next search may look again
        return True
    except sqlite3.Error as error:
        log.info("index %s: %s", folder.name, error)
        return False


def reindex_all(force: bool = False) -> int:
    """Bring the index up to date with the meetings folder (cheap when nothing changed). Returns how many were
    (re)written. Skipped (0) when it ran less than REINDEX_MIN_GAP seconds ago, unless `force`. One connection reads
    every stored signature; a write connection is opened only when something changed. Safe on a background thread."""
    try:
        root = meetings_root()
        key = str(root)
        last = _reindex_at.get(key)
        if not force and last is not None and 0 <= _mono() - last < REINDEX_MIN_GAP:
            return 0
        folders = [p for p in root.iterdir() if p.is_dir()]
    except OSError:
        return 0
    n = 0
    try:
        with _db_lock:
            with closing(_connect()) as con:
                stored = {r["folder"]: r["sig"] for r in con.execute("SELECT folder, sig FROM meetings")}
            current = {str(p): p for p in folders}
            changed = []
            for name, p in current.items():
                try:
                    sig = _signature(p)
                except OSError:
                    continue
                if stored.get(name) != sig:
                    changed.append((p, sig))
            gone = [g for g in stored if g not in current]
            if changed or gone:
                with closing(_connect()) as con, con:
                    for p, sig in changed:
                        try:
                            _write_meeting(con, p, sig)
                            n += 1
                        except sqlite3.Error as error:
                            log.info("index %s: %s", p.name, error)
                    for g in gone:
                        con.execute("DELETE FROM meetings WHERE folder=?", (g,))
                        con.execute("DELETE FROM mfts WHERE folder=?", (g,))
                        con.execute("DELETE FROM people WHERE folder=?", (g,))
    except sqlite3.Error as error:
        log.info("reindex_all: %s", error)
    _reindex_at[key] = _mono()
    return n


# --- searching -------------------------------------------------------------------------------------------

_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_STOP = {"the", "a", "an", "in", "on", "of", "to", "for", "and", "or", "is", "are", "was", "were", "did", "do", "does",
         "we", "i", "my", "our", "me", "you", "what", "whats", "who", "when", "where", "which", "how", "about", "with",
         "from", "that", "this", "it", "s", "call", "meeting", "meetings", "said", "say", "tell", "show", "find",
         "last", "week", "month", "today", "yesterday", "ago", "still", "open", "has", "have", "had", "any", "all", "happened", "discussed", "talked", "went", "up"}


def date_ranges(query: str, today: dt.date | None = None) -> tuple[list[tuple[dt.date, dt.date]], str]:
    """Date words in a query -> ([(first day, last day)], the query without them)."""
    today = today or dt.date.today()
    q = " " + (query or "").lower() + " "
    out: list[tuple[dt.date, dt.date]] = []

    def take(pattern: str, lo: dt.date, hi: dt.date):
        nonlocal q
        if re.search(pattern, q):
            out.append((lo, hi))
            q = re.sub(pattern, " ", q)

    monday = today - dt.timedelta(days=today.weekday())
    for iso in re.findall(r"\d{4}-\d{2}-\d{2}", q):
        try:
            d = dt.date.fromisoformat(iso)
            out.append((d, d))
        except ValueError:
            pass
        q = q.replace(iso, " ")
    take(r"\blast week\b", monday - dt.timedelta(days=7), monday - dt.timedelta(days=1))
    take(r"\bthis week\b", monday, today)
    take(r"\blast month\b", today - dt.timedelta(days=30), today)
    take(r"\bthis month\b", today.replace(day=1), today)
    take(r"\byesterday\b", today - dt.timedelta(days=1), today - dt.timedelta(days=1))
    take(r"\btoday\b", today, today)
    for i, name in enumerate(_WEEKDAYS):
        m = re.search(rf"\b(last\s+)?{name}\b", q)
        if m:
            back = (today.weekday() - i) % 7 or (7 if m.group(1) else 0)
            d = today - dt.timedelta(days=back)
            out.append((d, d))
            q = q.replace(m.group(), " ", 1)
    return out, q.strip()


def _match_query(words: str) -> str:
    tokens = [t for t in re.findall(r"\w+", words.lower()) if t not in _STOP and len(t) > 1]
    return " OR ".join(f'"{t}"*' for t in dict.fromkeys(tokens))


def _in_ranges(date: str, ranges: list[tuple[dt.date, dt.date]]) -> bool:
    try:
        d = dt.date.fromisoformat(date)
    except ValueError:
        return False
    return any(lo <= d <= hi for lo, hi in ranges)


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"\w+", (text or "").casefold()))


def _person_matches(name, email, query) -> bool:
    """Whole name words (all of the query's words) or the email: "al" is not "Malik", "%" is nobody."""
    q = str(query or "").strip().casefold()
    if not q:
        return False
    email = str(email or "").casefold()
    if "@" in q:
        return q == email
    wanted = _tokens(q)
    if not wanted:
        return False
    return wanted <= _tokens(name) or (bool(email) and wanted <= _tokens(email.split("@")[0]))


def _connect_search() -> sqlite3.Connection:
    con = _connect()
    con.create_function("person_match", 3, _person_matches, deterministic=True)
    return con


def search(query: str, days: int | None = None, person: str | None = None, limit: int = 8) -> list[dict]:
    """Meetings matching the words (bm25, newer ranks higher). Date words in the query ("last week", "Tuesday",
    "2026-12-01") limit the days; `days` limits to the last N days; `person` to meetings with that name or email.
    -> [{folder, title, date, snippet, score, attendees}]."""
    reindex_all()
    ranges, rest = date_ranges(query)
    match = _match_query(rest)
    today = dt.date.today()
    cutoff = (today - dt.timedelta(days=int(days))).isoformat() if days else ""
    if not match and not ranges and not (person and person.strip()) and not days:
        return []                           # nothing to look for
    # every filter goes into the SQL, so the LIMIT only ever cuts matching meetings
    where, args = [], []
    if ranges:
        where.append("(" + " OR ".join("m.date BETWEEN ? AND ?" for _ in ranges) + ")")
        for lo, hi in ranges:
            args += [lo.isoformat(), hi.isoformat()]
    if cutoff:
        where.append("m.date >= ?")
        args.append(cutoff)
    if person and person.strip():
        where.append("m.folder IN (SELECT folder FROM people WHERE person_match(name, email, ?))")
        args.append(person)
    extra = "".join(" AND " + w for w in where)
    try:
        with _db_lock, _connect_search() as con:
            if match:
                rows = con.execute(
                    "SELECT m.folder, m.title, m.date, m.attendees, bm25(mfts, 0, 6, 4, 3, 3, 3, 1, 0.4) AS rank, "
                    "snippet(mfts, -1, '[', ']', '...', 14) AS snip FROM mfts JOIN meetings m ON m.folder = mfts.folder "
                    "WHERE mfts MATCH ?" + extra + " ORDER BY rank LIMIT 200", (match, *args)).fetchall()
            else:
                rows = [dict(r, rank=-1.0, snip="") for r in con.execute(
                    "SELECT m.folder, m.title, m.date, m.attendees FROM meetings m WHERE 1=1" + extra +
                    " ORDER BY m.date DESC LIMIT 200", args)]
    except sqlite3.Error as error:
        log.info("search: %s", error)
        return []
    hits = []
    for r in rows:
        date = r["date"] or ""
        if ranges and not _in_ranges(date, ranges):
            continue
        if cutoff and date < cutoff:
            continue
        try:
            age = max(0, (today - dt.date.fromisoformat(date)).days)
        except ValueError:
            age = 365
        score = -float(r["rank"]) * (1 + 0.5 * math.exp(-age / 30))
        hits.append({"folder": r["folder"], "title": r["title"], "date": date, "attendees": r["attendees"],
                     "snippet": " ".join(str(r["snip"] or "").split()), "score": round(score, 4)})
    hits.sort(key=lambda h: h["date"], reverse=True)
    if match:
        hits.sort(key=lambda h: -h["score"])             # stable: newer first among equal scores
    return hits[:limit]


def people(name: str) -> dict:
    """{"name", "meetings": [{folder, title, date}], "open_items": [{meeting, owner, text, due}]} for a person."""
    reindex_all()
    if not (name or "").strip():
        return {"name": "", "meetings": [], "open_items": []}
    try:
        with _db_lock, _connect_search() as con:
            rows = con.execute(
                "SELECT DISTINCT m.folder, m.title, m.date FROM people p JOIN meetings m ON m.folder = p.folder "
                "WHERE person_match(p.name, p.email, ?) ORDER BY m.date DESC", (name,)).fetchall()
    except sqlite3.Error:
        rows = []
    meetings = [{"folder": r["folder"], "title": r["title"], "date": r["date"]} for r in rows]
    first = (re.findall(r"\w+", name.casefold()) or [""])[0]
    items = []
    for m in meetings[:15]:
        for it in open_items(m["folder"]):
            if first and first in _tokens(it["owner"] + " " + it["text"]):
                items.append({"meeting": m["title"], "date": m["date"], **it})
    return {"name": name.strip(), "meetings": meetings, "open_items": items}


def answer(question: str, limit: int = 4, chars: int = 3500) -> str:
    """A compact block for the model: the best meetings for the question, with the lines that matter."""
    hits = search(question, limit=limit)
    if not hits:
        return ""
    _ranges, rest = date_ranges(question)
    words = [t for t in re.findall(r"\w+", rest.lower()) if t not in _STOP and len(t) > 1]
    blocks = []
    for h in hits:
        notes = _read_text(Path(h["folder"]) / "notes.md")
        lines = [ln.strip() for ln in notes.splitlines() if ln.strip() and not ln.startswith("#")]
        picked = [ln for ln in lines if any(w in ln.lower() for w in words)][:6]
        if not picked:
            picked = _bullets(_section(notes, "Summary"))[:3] or ([h["snippet"]] if h["snippet"] else [])
        head = f"- {h['title']} ({h['date']})" + (f" with {h['attendees']}" if h["attendees"] else "")
        blocks.append(head + "\n" + "\n".join("    " + ln[:300] for ln in picked))
    return "\n".join(blocks)[:chars]


# --- durable facts ---------------------------------------------------------------------------------------

def facts(folder, limit: int = 6) -> list[str]:
    """Decisions and named commitments of a meeting as one-line facts with the date and meeting title."""
    folder = Path(folder)
    meta = _read_json(folder / "meta.json")
    notes = _read_text(folder / "notes.md")
    title = str(meta.get("title") or folder.name[17:] or folder.name)
    date = _folder_date(folder, meta)
    out = [f"Decision in '{title}' ({date}): {d}" for d in _bullets(_section(notes, "Decisions"))]
    for a in _notes_actions(notes):
        owner = a["owner"]
        if a["done"] or not owner or owner.lower() in ("unassigned", "unknown"):
            continue
        who = "The user" if owner.lower() == "you" else owner
        out.append(f"{who} committed to: {a['text']} (from '{title}', {date})")
    return [f[:300] for f in out[:limit]]


_NOT_SAVED = re.compile(r"^\s*(refused|nothing|no memory|failed|error|could not|couldn't|not )", re.IGNORECASE)


def _saved_ok(result) -> bool:
    return isinstance(result, str) and bool(result.strip()) and not _NOT_SAVED.match(result)


def remember(folder) -> int:
    """Save the meeting's facts to Mint's memory (episodes, dated). Each fact only once. Off with the pref
    meeting_facts_to_memory=False. Returns how many were saved."""
    if not _pref("meeting_facts_to_memory", True):
        return 0
    try:
        from mint.knowledge import memory as membank
    except ImportError:
        return 0
    date = _folder_date(Path(folder), _read_json(Path(folder) / "meta.json"))
    saved = 0
    for fact in facts(folder, limit=_int_pref("meeting_facts_max", 6, 1, 50)):
        key = hashlib.sha1(f"{Path(folder).name}|{fact}".encode()).hexdigest()
        try:
            with _db_lock, _connect() as con:
                if con.execute("SELECT 1 FROM facts WHERE key=?", (key,)).fetchone():
                    continue
            result = membank.add(fact, group="work", source="auto", origin="auto", kind="episode", day=date or None)
            if not _saved_ok(result):
                log.info("remember: not saved (%s)", str(result)[:100])
                continue                                   # no key: it is tried again next time
            with _db_lock, _connect() as con:
                con.execute("INSERT OR IGNORE INTO facts VALUES(?,?)", (key, time.time()))
            saved += 1
        except Exception as error:
            log.info("remember: %s", error)
    return saved


# --- who spoke -------------------------------------------------------------------------------------------

_UNNAMED = re.compile(r"^(Others(?: \(\d+\))?|Speaker\s*\d+)$", re.IGNORECASE)
_UNNAMED_ROOM = re.compile(r"^(Others(?: \(\d+\))?|Person(?: \(\d+\))?|Speaker\s*\d+)$", re.IGNORECASE)


def _unnamed(folder):
    """The labels that stand for nobody yet: "Person (n)" only in an in-person meeting, where Mint made it."""
    try:
        from mint.tools import meeting_speakers
        return _UNNAMED_ROOM if meeting_speakers.is_room(folder) else _UNNAMED
    except Exception:
        return _UNNAMED
_TURN = re.compile(r"^\[(\d+:\d{2}(?::\d{2})?)\] \*\*(.+?):\*\* (.*)$")

_NAME_PROMPT = """A meeting transcript. The people invited: {people}.
Lines are numbered. Lines from "Others" or "Speaker N" are unnamed voices (the numbers restart in every 2-minute
piece, so the same label can be different people in different places).
For each numbered unnamed line, give the speaker's name ONLY when the conversation makes it certain: they say who they
are, or are addressed by name and answer. The name must be one of the invited people. Do not guess; leave it out when
unclear. Return JSON {{"<line number>": "<invited person's name>"}}; {{}} if nothing is certain.

{lines}"""


def _attendee_names(meta: dict) -> list[str]:
    return [p["name"] for p in (meta.get("event") or {}).get("attendees") or []
            if p.get("name") and not p.get("self")]


def _canonical(name: str, attendees: list[str]) -> str:
    low = name.strip().lower()
    for a in attendees:
        if a.lower() == low:
            return a
    firsts = [a for a in attendees if a.lower().split()[0] == low.split()[0]] if low else []
    return firsts[0] if len(firsts) == 1 else ""


def name_speakers(folder) -> int:
    """Rename "Others (2)" / "Speaker 3" turns in transcript.md to an invited person's name where the talk makes
    it certain (one small model call). Anything unclear stays as it was. Returns how many turns were renamed."""
    folder = Path(folder)
    attendees = _attendee_names(_read_json(folder / "meta.json"))
    path = folder / "transcript.md"
    text = _read_text(path)
    if not attendees or not text:
        return 0
    lines = text.split("\n")
    turns = {i: _TURN.match(ln) for i, ln in enumerate(lines)}
    turns = {i: m for i, m in turns.items() if m}
    unnamed = _unnamed(folder)
    if not any(unnamed.match(m.group(2)) for m in turns.values()):
        return 0
    shown = "\n".join(f"{i}. [{m.group(1)}] {m.group(2)}: {m.group(3)[:400]}" for i, m in turns.items())[:150_000]
    try:
        from mint.core import llm
        models = getattr(_sibling("meetings"), "NOTES_MODELS", None)
        result = llm.think(_NAME_PROMPT.format(people=", ".join(attendees), lines=shown), models, json=True,
                           kind="meeting speakers")
    except Exception as error:
        log.info("name_speakers: %s", error)
        return 0
    if not isinstance(result, dict):
        return 0
    changed = 0
    for key, name in result.items():
        try:
            i = int(str(key).strip().rstrip("."))
        except ValueError:
            continue
        m = turns.get(i)
        if not m or not unnamed.match(m.group(2)) or not isinstance(name, str):
            continue
        who = _canonical(name, attendees)
        if who:
            lines[i] = f"[{m.group(1)}] **{who}:** {m.group(3)}"
            changed += 1
    if not changed:
        return 0
    if _read_text(path) != text:                        # the recording went on while the model was thinking
        log.info("name_speakers: transcript changed, not renaming")
        return 0
    tmp = path.with_name(f"transcript.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write("\n".join(lines))
        tmp.replace(path)
    except OSError as error:
        log.info("name_speakers: %s", error)
        tmp.unlink(missing_ok=True)
        return 0
    return changed


def voice_profiles_possible() -> bool:
    """True when the meeting_voices module exists and its feature is switched on."""
    try:
        mod = _sibling("meeting_voices")
        return bool(mod is not None and mod.enabled())
    except Exception:
        return False


def __getattr__(name: str):                                   # PEP 562: VOICE_PROFILES_POSSIBLE is read lazily
    if name == "VOICE_PROFILES_POSSIBLE":
        return voice_profiles_possible()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# --- the brief -------------------------------------------------------------------------------------------

def _norm_title(title: str) -> str:
    t = re.sub(r"\b\d{1,4}[-/.]\d{1,2}([-/.]\d{1,4})?\b|\b\d+\b", " ", (title or "").casefold())
    return " ".join(re.findall(r"[^\W\d_]+", t))          # letters of any script


def _past_related(event: dict, limit: int = 2) -> list[dict]:
    reindex_all()
    guests = [((p.get("email") or "").lower(), (p.get("name") or "").lower())
              for p in event.get("attendees") or [] if (p.get("email") or p.get("name")) and not p.get("self")]
    title = _norm_title(event.get("title") or "")
    before = str(event.get("start") or "")[:10] or dt.date.today().isoformat()
    try:
        with _db_lock, _connect() as con:
            rows = con.execute("SELECT folder, title, date, event_id FROM meetings WHERE date <= ? "
                               "ORDER BY date DESC, folder DESC LIMIT 400", (before,)).fetchall()
            ppl: dict[str, set] = {}              # folder -> every email and name seen there
            for r in con.execute("SELECT name, email, folder FROM people"):
                ppl.setdefault(r["folder"], set()).update({(r["email"] or "").lower(), (r["name"] or "").lower()})
    except sqlite3.Error:
        return []
    scored = []
    for r in rows:
        if r["event_id"] and r["event_id"] == event.get("id") and r["date"] == before:
            continue                                         # this very occurrence
        same_title = bool(title) and _norm_title(r["title"]) == title
        seen = ppl.get(r["folder"], set())
        shared = sum(1 for email, name in guests if (email and email in seen) or (name and name in seen))   # people
        if same_title or shared >= max(1, min(2, len(guests))):
            scored.append((same_title, shared, r))
    scored.sort(key=lambda x: (x[2]["date"], x[0], x[1]), reverse=True)
    return [dict(r) for _t, _s, r in scored[:limit]]


def brief_for(event: dict | None) -> str:
    """Short text before a meeting: the last meeting(s) with the same people or the same recurring title, what
    was decided, and what is still open. "" when there is nothing to say."""
    if not event:
        return ""
    parts = []
    for past in _past_related(event):
        folder = Path(past["folder"])
        notes = _read_text(folder / "notes.md")
        lines = [f"Last time ({past['date']}, {past['title']}):"]
        summary = " ".join(_bullets(_section(notes, "Summary"))[:2])
        if summary:
            lines.append(summary[:240])
        decisions = _bullets(_section(notes, "Decisions"))[:3]
        if decisions:
            lines.append("Decided: " + "; ".join(d[:120] for d in decisions))
        opened = open_items(folder)[:4]
        if opened:
            lines.append("Still open: " + "; ".join(
                (f"{i['owner']}: " if i["owner"] else "") + i["text"][:100] + (f" (due {i['due']})" if i["due"] else "")
                for i in opened))
        if len(lines) > 1:
            parts.append(" ".join(lines))
    return "\n".join(parts)


def _when_text(event: dict) -> str:
    try:
        return dt.datetime.fromisoformat(event["start"]).strftime("%-I:%M %p")
    except (KeyError, ValueError):
        return ""


def _mode_for(event: dict) -> str:
    rules = _sibling("meeting_rules")
    if rules is None:
        return "ask"
    try:
        return str(rules.decide(rules.key_for(None, event.get("url") or None), event))
    except Exception:
        log.info("rules decide failed", exc_info=True)
        return "ask"


def _default_brief(event: dict, text: str, join_url: str, mode: str) -> None:
    """Default hook: a macOS notification (the lead replaces it with the island card)."""
    from mint.tools import everyday as skills
    title = f"{event.get('title') or 'Meeting'} starts in a minute"
    body = (text or "").strip() or (f"Starting at {_when_text(event)}." + (" Mint will record it." if mode == "auto" else ""))
    skills.notify(title, body[:220])


on_brief = _default_brief      # on_brief(event, text, join_url, mode): replaced by the lead's island card


# --- the watch -------------------------------------------------------------------------------------------

def _brief_key(ev: dict) -> tuple:
    """One calendar occurrence. The event id is shared by every occurrence of a recurring event (and may be empty),
    so the start time (and the title, when there is no id) is part of the key."""
    ident = ev.get("id") or ("title:" + str(ev.get("title") or ""))
    return (str(ident), str(ev.get("start") or ""))


def _prune_briefed(briefed: set, now: float) -> None:
    """Forget occurrences that started more than a day ago."""
    for key in list(briefed):
        try:
            started = dt.datetime.fromisoformat(key[1]).timestamp()
        except (TypeError, ValueError, IndexError):
            briefed.discard(key)
            continue
        if started < now - 86400:
            briefed.discard(key)


def next_fire(events: list[dict], now: float, briefed: set, lead: float = 60) -> tuple[float, dict] | None:
    """When to brief next: (time, event) for the soonest event not briefed yet whose start - lead is still ahead
    (or already within the lead and not started: fire at once). `briefed` holds _brief_key()s. Pure: no clocks,
    no threads."""
    best = None
    for ev in events:
        if _brief_key(ev) in briefed:
            continue
        try:
            start = dt.datetime.fromisoformat(ev["start"]).timestamp()
        except (KeyError, ValueError):
            continue
        if start <= now:
            continue
        if len(ev.get("attendees") or []) < 2 and not ev.get("url"):
            continue                                          # a block of time alone, not a meeting
        at = max(start - lead, now)
        if best is None or at < best[0]:
            best = (at, ev)
    return best


_watch: dict = {"thread": None, "stop": threading.Event(), "briefed": set(), "gen": 0}
_watch_lock = threading.Lock()
STOP_JOIN_SECONDS = 2.0         # off the main thread, stop_watch waits this long at most for the thread to leave
WAKE_SLICE = 30                 # Event.wait does not count time the Mac slept: wait in short slices, re-read the clock
LATE_SECONDS = 120              # a brief that would come more than this after the start is skipped


def _fire(event: dict) -> None:
    try:
        text = brief_for(event)
        on_brief(event, text, event.get("url") or "", _mode_for(event))
    except Exception:
        log.info("brief failed", exc_info=True)


def _watch_step(stop, briefed: set) -> bool:
    """One round of the watch. False when asked to stop."""
    from mint.core import parts
    if not _pref("meeting_brief", True) or not parts.on("meetings"):
        return not stop.wait(RECHECK_SECONDS)
    lead = _int_pref("meeting_brief_lead_sec", 60, 0, 3600)
    now = _now()
    _prune_briefed(briefed, now)
    plan = next_fire(upcoming(hours=24), now, briefed, lead)
    deadline = now + RECHECK_SECONDS if plan is None else min(now + RECHECK_SECONDS, plan[0])
    while True:
        remaining = deadline - _now()
        if remaining <= 0:
            break
        if stop.wait(min(remaining, WAKE_SLICE)):
            return False
    if plan is None or _now() < plan[0] - 0.5:
        return True                                           # nothing due: look at the calendar again
    if stop.is_set():
        return False                                          # stopped (or replaced) while waiting: never fire
    event = plan[1]
    briefed.add(_brief_key(event))
    try:
        started = dt.datetime.fromisoformat(event["start"]).timestamp()
    except (KeyError, ValueError):
        return True
    if _now() - started > LATE_SECONDS:
        log.info("brief skipped, meeting began long ago (the Mac was asleep?)")
        return True
    _fire(event)
    return True


def _watch_loop(stop: threading.Event, briefed: set) -> None:
    while not stop.is_set():
        try:
            with pools.pool():
                more = _watch_step(stop, briefed)
            if not more:
                return
        except Exception:
            log.info("meeting watch step failed", exc_info=True)
            if stop.wait(WAKE_SLICE):
                return


def start_watch() -> bool:
    """One light background thread: sleeps until a minute before the next meeting (looks at the calendar again at
    least every 10 min), then calls on_brief(event, text, join_url, mode). Safe to call twice. Never blocks: an old
    thread that was stopped but is still finishing (say inside brief_for) is left to exit by itself; it holds its
    own stopped event, so it cannot fire again, and the new thread (a new generation) takes over."""
    with _watch_lock:
        old = _watch["thread"]
        if old is not None and old.is_alive() and not _watch["stop"].is_set():
            return False
        _watch["gen"] += 1
        _watch["stop"] = threading.Event()
        t = threading.Thread(target=_watch_loop, args=(_watch["stop"], _watch["briefed"]), daemon=True,
                             name=f"meeting-brief-{_watch['gen']}")
        _watch["thread"] = t
        t.start()
    return True


def stop_watch() -> None:
    """Signal the watch to stop. On the main thread this returns at once; elsewhere it waits a bounded moment."""
    with _watch_lock:
        _watch["stop"].set()
        t = _watch["thread"]
    if t is None or t is threading.current_thread() or threading.current_thread() is threading.main_thread():
        return
    t.join(STOP_JOIN_SECONDS)
    if not t.is_alive():
        with _watch_lock:
            if _watch["thread"] is t:
                _watch["thread"] = None


# --- the daily briefing ----------------------------------------------------------------------------------

def today() -> list[str]:
    """One line per meeting today (calendar), saying whether it was recorded and what is still open."""
    reindex_all()
    start = dt.datetime.combine(dt.date.today(), dt.time.min).timestamp()
    events = [parse_event(ev) for _b, _e, ev in _events(start, start + 86400)]
    day = dt.date.today().isoformat()
    try:
        with _db_lock, _connect() as con:
            recorded = [dict(r) for r in con.execute("SELECT folder, title, event_id FROM meetings WHERE date=?", (day,))]
    except sqlite3.Error:
        recorded = []
    used, lines = set(), []
    for ev in events:
        free = [r for r in recorded if r["folder"] not in used]
        match = next((r for r in free if r["event_id"] and r["event_id"] == ev["id"]), None)
        if match is None and _norm_title(ev["title"]):
            match = next((r for r in free if _norm_title(r["title"]) == _norm_title(ev["title"])), None)
        others = [p for p in ev["attendees"] if not p["self"]]
        line = f"{_when_text(ev)} {ev['title'] or 'Meeting'}" + (f" with {len(others)} others" if len(others) > 1 else "")
        if match:
            used.add(match["folder"])
            n = len(open_items(match["folder"]))
            line += " - recorded" + (f", {n} open item{'s' if n != 1 else ''}" if n else "")
        lines.append(line)
    for r in recorded:
        if r["folder"] not in used:
            n = len(open_items(r["folder"]))
            lines.append(f"{r['title']} - recorded" + (f", {n} open item{'s' if n != 1 else ''}" if n else ""))
    return lines


# --- the tool --------------------------------------------------------------------------------------------

def _fmt_hits(hits: list[dict]) -> str:
    return "\n".join(f"- {h['title']} ({h['date']})" + (f": {h['snippet']}" if h["snippet"] else "") for h in hits)


def tool(args: dict) -> str:
    action = str(args.get("action") or "search").lower()
    try:
        if action == "today":
            lines = today()
            return ("DONE: today's meetings:\n" + "\n".join("- " + ln for ln in lines)) if lines else \
                "NOT DONE: nothing on the calendar today and no recorded meetings (or Calendar access was not given)."
        if action == "person":
            name = str(args.get("name") or args.get("person") or args.get("query") or "").strip()
            if not name:
                return "NOT DONE: which person?"
            info = people(name)
            if not info["meetings"]:
                return f"NOT DONE: no recorded meeting lists {name} as a participant."
            out = [f"DONE: {len(info['meetings'])} recorded meeting(s) with {name}, newest first:"]
            out += [f"- {m['title']} ({m['date']})" for m in info["meetings"][:8]]
            if info["open_items"]:
                out.append("Still open:")
                out += [f"- {i['text']}" + (f" ({i['owner']})" if i["owner"] else "") + f" - from {i['meeting']}, {i['date']}"
                        for i in info["open_items"][:10]]
            else:
                out.append("Nothing open that mentions them.")
            return "\n".join(out)
        if action in ("ask", "open_source"):
            from mint.tools import meeting_ask
            if action == "open_source":
                return meeting_ask.open_source(args.get("n") or 1)
            question = str(args.get("query") or "").strip()
            if not question:
                return "NOT DONE: what should I ask your meetings?"
            days = args.get("days")
            return meeting_ask.tool_text(meeting_ask.ask(
                question, person=str(args.get("person") or "").strip() or None,
                days=int(days) if str(days or "").isdigit() else None))
        if action == "brief":
            which = str(args.get("which") or "next").lower()
            event = event_now(5) if which in ("current", "now") else (event_now(5) or next(iter(upcoming(24)), None))
            if not event:
                return "NOT DONE: no meeting on the calendar now or in the next 24 hours (or Calendar access was not given)."
            text = brief_for(event)
            head = f"{event['title'] or 'Meeting'} at {_when_text(event)}"
            who = ", ".join(p["name"] for p in event["attendees"] if not p["self"])[:200]
            return f"DONE: {head}" + (f" with {who}" if who else "") + ".\n" + (text or "No earlier meeting with these people or this title was recorded.")
        query = str(args.get("query") or "").strip()
        person = str(args.get("person") or "").strip() or None
        days = args.get("days")
        days = int(days) if str(days or "").isdigit() else None
        if not query and not person and not days:
            return "NOT DONE: what should I look for?"
        hits = search(query, days=days, person=person)
        if not hits:
            return "NOT DONE: no recorded meeting matches that."
        block = answer(query, limit=4) if query else ""
        return f"DONE: {len(hits)} meeting(s) match:\n{_fmt_hits(hits)}" + (f"\n\nRelevant lines:\n{block}" if block else "")
    except Exception as error:
        log.info("meeting_search failed", exc_info=True)
        return f"FAILED: {str(error)[:150]}"


def declarations():
    from google.genai import types
    S = types.Type.STRING
    return [types.FunctionDeclaration(
        name="meeting_search",
        description=("Search everything said in the user's recorded meetings and their calendar: search (words, with "
                     "date words like 'last week' or 'Tuesday'), person (everything with / owed by one person), brief "
                     "(what to remember before the next or current calendar meeting), today (today's meetings and "
                     "what is open), ask (a question answered from what was said in past meetings, with sources), open_source \
(open source n of the last ask in the Notes window). For one specific meeting's notes use `meetings` instead."),
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "action": types.Schema(type=S, enum=["search", "person", "brief", "today", "ask", "open_source"]),
            "query": types.Schema(type=S, description="search: what to look for, e.g. 'pricing decision last week'"),
            "days": types.Schema(type=types.Type.INTEGER, description="search: only the last N days"),
            "person": types.Schema(type=S, description="search: only meetings with this person"),
            "name": types.Schema(type=S, description="person: the name"),
            "n": types.Schema(type=types.Type.INTEGER, description="open_source: which source of the last answer (1, 2...)"),
            "which": types.Schema(type=S, description="brief: next (default) or current")},
            required=["action"]))]


PROMPT = """Meeting memory: "what did Rahul promise last week" -> meeting_search action=person name=Rahul (and/or \
action=search query=... person=Rahul); "what's still open with the design team", "what did we decide about pricing" -> \
action=search query=...; a question about what someone said or why something was decided ("what did Sam say about the \
launch date last week?", "why did we drop the Acme offer?") -> action=ask query=<the question> (answer it in your own \
words, never read source numbers; "open the first one" -> action=open_source n=1); "brief me for my next meeting", "what do I need to know before the 3 o'clock call" -> \
action=brief; "what meetings do I have today / which were recorded" -> action=today. Answer only from what it returns; \
if it finds nothing, say that no recorded meeting covers it. For the full notes of one meeting use the meetings tool."""

HANDLERS = {"meeting_search": tool}
