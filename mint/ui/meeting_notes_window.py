# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The Notes window: every recorded meeting inside the 15/30-day window, and the daily Minutes, in one place.

    ┌───────────────────┬──────────────────────────────────────────┐
    │ [ Search notes ]  │ Weekly sync                              │
    │ Today             │ (Notes) (Transcript) (Action items)      │
    │   14:00 Weekly…   │  the notes, drawn like Mint's other pages │
    │ Yesterday         │                                          │
    │ This week         │ [Open in editor] [Play audio] [Review    │
    │ Earlier this month│  items] [Delete meeting]                 │
    │ [ Older ]        │                                          │
    └───────────────────┴──────────────────────────────────────────┘

The view-model (NotesModel and the functions above it) is plain Python: rows, grouping by day, search, tabs, action
item status. The AppKit window below is a thin shell over it and is built lazily, on the main thread only.
Not in screenshots (sharingType none, as Mint's other windows).

open_notes(query=None, date=None, key=None, folder=None, line=None, kind="transcript") opens it from any thread -> the
title shown, "" (just opened) or False (the query / date matched nothing; the window still opens). `key` opens that
meeting (a live one on its live tab). With `folder` it opens that meeting, on the transcript (or the notes) with `line`
marked and scrolled to: a source of an answer from "Ask". "Ask" (left, under the list) answers the question typed in
the search field from every recorded meeting (meeting_ask) and shows the answer with a menu of its sources.

While a call is being recorded, the Transcript tab of that meeting is the LIVE transcript (live.jsonl, written by
meeting_live.py; see meeting_live_log.py): "Live, rough - the full transcript comes after the call." It refreshes
every few seconds, only while the window is visible and that page is showing, and follows the newest line unless
the user scrolled up. The transcript written after the call replaces it and stays the source of truth. An answer from
"Ask" replaces the page until a meeting or a tab is picked; a marked source line applies to the real transcript only.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("mint.ui.meeting_notes_window")

GROUPS = ("Today", "Yesterday", "This week", "Earlier this month", "Earlier")
OLDER = "Older"
TABS = ("notes", "transcript", "items")
TAB_TITLES = {"notes": "Notes", "transcript": "Transcript", "items": "Action items"}
MAX_TEXT = 300_000
MARK = "▶ "                          # in front of the line a source points at
STATUS_WORDS = {"suggested": "to do", "approved": "approved", "running": "running", "done": "done",
                "skipped": "skipped", "failed": "failed", "expired": "expired"}
AUDIO_NAMES = ("audio.m4a", "others.m4a", "you.m4a", "audio.wav", "others.wav", "you.wav", "video.mp4")


# --- rows --------------------------------------------------------------------------------------------------------

LIVE_GRACE = 30.0                    # seconds a live page survives the recorder not naming its folder (stop window)
LIVE_EVERY = 2.0                     # seconds between live-transcript refreshes (only while it is on screen)
SEARCH_DELAY = 0.25                  # seconds of quiet after a keystroke before the search runs


class Debouncer:
    """Runs fn(text) once, `delay` seconds after the last submit(); an earlier pending call is cancelled, and a call
    that already started is told it is stale (is_current(token) is False) so it can drop its result."""

    def __init__(self, fn, delay: float = SEARCH_DELAY) -> None:
        self.fn, self.delay = fn, delay
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None
        self._token = 0

    def submit(self, text: str) -> int:
        with self._lock:
            self._token += 1
            token = self._token
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(self.delay, self._fire, (text, token))
            self._timer.daemon = True
            self._timer.start()
            return token

    def is_current(self, token: int) -> bool:
        with self._lock:
            return token == self._token

    def cancel(self) -> None:
        with self._lock:
            self._token += 1
            if self._timer is not None:
                self._timer.cancel()

    def _fire(self, text: str, token: int) -> None:
        try:
            self.fn(text, token)
        except Exception:
            log.exception("notes search")


def load_in_background(load, deliver, reset) -> threading.Thread:
    """Run load() on a thread and hand its result (rows; [] when it fails) to deliver(rows). If delivering fails
    too, reset() runs, so the caller's `loading` flag can never stay set."""
    def work():
        rows: list = []
        try:
            rows = load()
        except Exception:
            log.exception("reading the meetings")
        finally:
            try:
                deliver(rows)
            except Exception:
                log.exception("showing the meetings")
                reset()
    thread = threading.Thread(target=work, daemon=True, name="notes-load")
    thread.start()
    return thread


class ReloadGate:
    """The window's load bookkeeping. A reload asked for while one is running is queued (`dirty`) instead of
    dropped, and meetings deleted while a load runs are filtered out of that load's rows, so an earlier in-flight
    read can never bring a deleted meeting back."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.loading = False
        self.dirty = False
        self._deleted: set[str] = set()

    def request(self) -> bool:
        """True when the caller should start a load now; False when one runs (another is queued)."""
        with self._lock:
            if self.loading:
                self.dirty = True
                return False
            self.loading = True
            self.dirty = False
            self._deleted = set()
            return True

    def deleted(self, path) -> None:
        with self._lock:
            self._deleted.add(str(path))

    def finish(self, rows) -> tuple[list, bool]:
        """A load ended -> (rows without anything deleted since it started, whether to load again)."""
        with self._lock:
            gone = self._deleted
            again = self.dirty
            self.loading = False
            self.dirty = False
            self._deleted = set()
        return [r for r in rows if str(getattr(r, "path", "")) not in gone], again

    def reset(self) -> None:
        with self._lock:
            self.loading = False


@dataclass
class Row:
    key: str                           # folder name, or "minutes-YYYY-MM-DD"
    title: str
    day: dt.date | None
    time: str = ""                     # "14:00"
    path: Path = field(default_factory=Path)
    kind: str = "meeting"              # "meeting" | "minutes"
    seconds: float = 0
    status: str = ""

    @property
    def label(self) -> str:
        return f"{self.time}  {self.title}".strip() if self.time else self.title


def meeting_rows(listing: list[dict]) -> list[Row]:
    """Rows from meetings.list_meetings() dicts."""
    from mint.tools.meeting_window import meeting_day
    rows = []
    for m in listing:
        folder = Path(str(m.get("folder") or ""))
        started = str(m.get("started") or "")
        time = ""
        try:
            time = dt.datetime.fromisoformat(started).strftime("%H:%M")
        except ValueError:
            found = re.match(r"\d{4}-\d{2}-\d{2} (\d{2})\.(\d{2})", str(m.get("name") or folder.name))
            if found:
                time = f"{found.group(1)}:{found.group(2)}"
        rows.append(Row(key=str(m.get("name") or folder.name), title=str(m.get("title") or folder.name),
                        day=meeting_day(m), time=time, path=folder, seconds=float(m.get("seconds") or 0),
                        status=str(m.get("status") or "")))
    return rows


def minutes_rows(days: list[dt.date], base: Path) -> list[Row]:
    return [Row(key=f"minutes-{d.isoformat()}", title=f"Minutes - {d.strftime('%a %-d %b')}", day=d,
                path=base / f"{d.isoformat()}.md", kind="minutes") for d in days]


def group_of(day: dt.date | None, today: dt.date) -> str:
    """Today / Yesterday / This week (same Monday-to-Sunday week) / Earlier this month / Earlier."""
    if day is None:
        return "Earlier"
    if day >= today:
        return "Today"
    if day == today - dt.timedelta(days=1):
        return "Yesterday"
    if day >= today - dt.timedelta(days=today.weekday()):
        return "This week"
    if (day.year, day.month) == (today.year, today.month):
        return "Earlier this month"
    return "Earlier"


def sections(rows: list[Row], now: dt.datetime, days: int, show_older: bool = False) -> tuple[list, int]:
    """Rows grouped for the list, newest first: ([(label, [Row])], number of rows older than the window).
    Rows older than the window are listed (under "Older") only when show_older."""
    today = now.date()
    first = today - dt.timedelta(days=days - 1)
    inside = [r for r in rows if r.day is None or r.day >= first]
    older = [r for r in rows if r.day is not None and r.day < first]
    order = sorted(inside, key=lambda r: (r.day or dt.date.min, r.time, r.kind == "minutes"), reverse=True)
    out = []
    for label in GROUPS:
        bucket = [r for r in order if group_of(r.day, today) == label]
        if bucket:
            out.append((label, bucket))
    if show_older and older:
        out.append((OLDER, sorted(older, key=lambda r: (r.day, r.time), reverse=True)))
    return out, len(older)


# --- reading a row -----------------------------------------------------------------------------------------------

def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace")[:MAX_TEXT]
    except OSError:
        return ""


def read_items(folder: Path) -> list[dict]:
    """The meeting's action items with their status and receipts (meeting_items; else items.json)."""
    try:
        from mint.tools import meeting_items
        rows = meeting_items.items(folder)
        if rows:
            return list(rows)
    except Exception:
        log.debug("meeting_items", exc_info=True)
    try:
        data = json.loads((Path(folder) / "items.json").read_text())
        return [r for r in data.get("items", []) if isinstance(r, dict)]
    except (OSError, ValueError, AttributeError):
        return []


def items_markdown(items: list[dict]) -> str:
    if not items:
        return "No action items were found for this meeting."
    lines = []
    for row in items:
        status = str(row.get("status") or "suggested")
        box = "[x]" if status == "done" else "[ ]"
        who = f"**{row['owner']}** - " if row.get("owner") else ""
        due = f" (due {row['due']})" if row.get("due") else ""
        tail = [STATUS_WORDS.get(status, status)]
        if row.get("target") and row["target"] not in ("none", None):
            tail.append(f"to {row['target']}")
        if row.get("receipt"):
            tail.append(str(row["receipt"]))
        if status == "failed" and row.get("error"):
            tail.append(str(row["error"])[:100])
        number = f"{row['n']}. " if row.get("n") else ""
        lines.append(f"- {box} {number}{who}{row.get('text', '')}{due} - _{'; '.join(tail)}_")
    return "\n".join(lines)


def strip_title(markdown: str) -> tuple[str, str]:
    """(first "# heading", the rest): the window shows the title itself."""
    found = re.match(r"\s*#\s+(.+?)\s*\n", markdown)
    return (found.group(1), markdown[found.end():]) if found else ("", markdown)


def audio_file(folder: Path) -> Path | None:
    for name in AUDIO_NAMES:
        p = Path(folder) / name
        if p.is_file():
            return p
    return None


def meeting_status(folder: Path) -> str:
    try:
        data = json.loads((Path(folder) / "meta.json").read_text())
        return str(data.get("status") or "") if isinstance(data, dict) else ""
    except (OSError, ValueError):
        return ""


def live_on() -> bool:
    """Live text is switched on (the same switch as the live suggestions)."""
    try:
        from mint.core import prefs
        return prefs.get("meeting_live") is not False
    except Exception:
        return False


def _recorder() -> tuple[str, set[str]]:
    """(the folder name being recorded - or stopped, until its notes start - "" if none, names whose notes are being
    written), from the recorder itself (here or in Mint Lite), never from meta.json."""
    recording, writing = "", set()
    try:
        from mint.tools import meetings
        if meetings.lite_owns():
            state = meetings.remote_state()
            if state.get("folder") and (state.get("recording") or state.get("phase") == "stopping"):
                recording = Path(str(state["folder"])).name
            writing = {Path(str(k)).name for k in (state.get("processing") or {})}
        else:
            with meetings._lock:
                folder = meetings._rec.get("folder")
                if folder and (meetings.is_recording() or meetings._rec.get("stopping")):
                    recording = Path(str(folder)).name              # stopping: not yet in _processing
                writing = {Path(k).name for k in meetings._processing}
    except Exception:
        log.debug("active meetings", exc_info=True)
    return recording, writing


def active_names() -> set[str]:
    """Names of the meeting folders the recorder is working on right now: the one recording (or being stopped) and
    those whose notes are being written. Meetings whose meta.json only says so (a crash) are not in it."""
    recording, writing = _recorder()
    return writing | ({recording} if recording else set())


def recording_name() -> str:
    """The folder name of the call being recorded now ("" when none)."""
    return _recorder()[0]


def live_available(folder: Path) -> bool:
    """live.jsonl has text."""
    from mint.tools import meeting_live_log
    return meeting_live_log.exists(folder)


def live_signature(folder: Path) -> tuple:
    from mint.tools import meeting_live_log
    try:
        st = meeting_live_log.path(folder).stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, 0)


def live_markdown(row: Row, recording: bool = True) -> str:
    from mint.tools import meeting_live_log
    return meeting_live_log.markdown(meeting_live_log.read(row.path), recording=recording)


def live_script(markdown: str, force: bool = False) -> str:
    """JavaScript for the open live page: swap everything under the title for the new text, then scroll to the end -
    unless the reader scrolled up (within ~48 px of the end counts as at the end). `force` always scrolls (first
    paint). The text is escaped by data_view (no markup survives) and passed as a JSON string."""
    from mint.ui import data_view
    body = data_view.markdown_html(markdown or "", ())
    return ("(function(h,force){var m=document.querySelector('main');if(!m)return false;"
            "var s=document.scrollingElement||document.documentElement;"
            "var end=s.scrollHeight-s.scrollTop-s.clientHeight<48;"
            "var t=m.querySelector('h1');"
            "if(t){while(t.nextSibling)m.removeChild(t.nextSibling);t.insertAdjacentHTML('afterend',h);}"
            "else{m.innerHTML=h;}"
            "if(force||end)window.scrollTo(0,s.scrollHeight);return true;})("
            + json.dumps(body) + "," + ("true" if force else "false") + ")")


_MD_PREFIX = re.compile(r"[ \t]*(?:>[ \t]*)*(?:(?:[-*+]|\d+[.)]|#{1,6})[ \t]+)?(?:\[[ xX]\][ \t]+)?")


def search_is_stale(typed: str, text: str) -> bool:
    """A finished search is dropped when the box holds other words now (typed on, or the window set them itself)."""
    return text != typed


def mark_line(text: str, line: int) -> str:
    """`text` with line number `line` (1-based) marked, so a source's line is easy to find."""
    rows = text.split("\n")                       # the same line numbers meeting_ask counts
    if 1 <= line <= len(rows) and rows[line - 1].strip():
        row = rows[line - 1]
        prefix = _MD_PREFIX.match(row).end()          # after "- ", "1. ", "> ", "## ": a list stays a list
        rows[line - 1] = row[:prefix] + MARK + row[prefix:].lstrip()
    return "\n".join(rows)


def answer_markdown(result: dict) -> str:
    """The answer and its sources as the page text."""
    from mint.tools import meeting_ask
    if not result.get("ok"):
        return f"_{(result.get('why') or 'No recorded meeting covers that.').capitalize()}._"
    out = [result["answer"], ""]
    if result["citations"]:
        out += ["**Sources** (pick one in the menu to open it)", ""]
        for c in result["citations"]:
            try:
                out.append(f"- {meeting_ask.describe(c)}: _{c['quote'][:140]}_")
            except Exception:
                log.debug("a source line", exc_info=True)             # an odd citation: leave its line out
    return "\n".join(out)


def page_html(title: str, markdown: str) -> str:
    """The page for the right pane (Mint's answer-page look; no script, nothing may load)."""
    from mint.ui import data_view
    return data_view.render({"title": title or "Notes", "app": "", "markdown": markdown or "_Nothing here._",
                             "domains": ()})


# --- the view-model ----------------------------------------------------------------------------------------------

def load_rows(lister=None, minutes_days=None, minutes_base: Path | None = None) -> list[Row]:
    """Every meeting and minutes day on disk (meetings.list_meetings / minutes.list_days). Reads files: not for the
    main thread."""
    if lister is None:
        from mint.tools import meetings
        lister = meetings.list_meetings
    rows = meeting_rows(lister(1000))
    try:
        from mint.tools import minutes
        days = minutes.list_days() if minutes_days is None else minutes_days
        rows += minutes_rows(days, minutes_base or minutes.minutes_root())
    except Exception:
        log.debug("minutes rows", exc_info=True)
    return rows


class NotesModel:
    """What the window shows. `finder(query) -> list[dict|str]` is the search (default: meeting_context.search when
    importable, else meetings.find)."""

    def __init__(self, rows: list[Row] | None = None, now: dt.datetime | None = None, days: int | None = None,
                 finder=None) -> None:
        self.rows = rows or []
        self._now = now
        self._days = days
        self.finder = finder
        self.query = ""
        self.show_older = False
        self.selected: str | None = None
        self.tab = "notes"
        self.focus: tuple[int, str] | None = None    # (line, "transcript" | "notes") of the source being shown
        self._ask_seq = 0                            # bumped by every question and every pick: older answers are stale
        self.answer: dict | None = None              # the last answer from "Ask": shown instead of a meeting
        self._hits: set[str] | None = None
        self._live_sig: tuple | None = None
        self.live_first = True
        self.live_gen = 0                              # which page the pending first paint belongs to
        self.clock = time.monotonic
        self._seen: dict[str, float] = {}              # folder name -> when the recorder was last seen on it

    # time and window
    def now(self) -> dt.datetime:
        return self._now or dt.datetime.now()

    def days(self) -> int:
        if self._days:
            return self._days
        from mint.tools.meeting_window import window_days
        return window_days()

    # list
    def set_rows(self, rows: list[Row]) -> None:
        self.rows = rows
        if self.selected and not self.row(self.selected):
            self.selected = None

    def search(self, query: str) -> None:
        self.apply_hits(query, self.compute_hits(query))

    def apply_hits(self, query: str, keys: set[str] | None) -> None:
        self.query = " ".join(str(query or "").split())
        self._hits = keys if self.query else None

    def compute_hits(self, query: str) -> set[str] | None:
        """The row keys matching the words (reads files / the index: for a worker thread in the window)."""
        query = " ".join(str(query or "").split())
        return self._search(query) if query else None

    def _search(self, query: str) -> set[str]:
        keys: set[str] = set()
        for hit in (self.finder or default_finder)(query) or []:
            if isinstance(hit, dict):
                name = hit.get("name") or hit.get("meeting") or Path(str(hit.get("folder") or hit.get("path")
                                                                         or "")).name
                if name and Path(str(name)).name == "notes.md":
                    name = Path(str(hit.get("folder") or hit.get("path"))).parent.name
            else:
                name = Path(str(hit)).name
            if name:
                keys.add(Path(str(name)).name)
        words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 1]
        for r in self.rows:                                  # minutes days are matched on their text
            if r.kind == "minutes" and words and all(w in _read(r.path).lower() for w in words):
                keys.add(r.key)
        return keys

    def visible(self) -> list[Row]:
        if self._hits is None:
            return self.rows
        return [r for r in self.rows if r.key in self._hits]

    def sections(self) -> tuple[list, int]:
        return sections(self.visible(), self.now(), self.days(), self.show_older)

    def flat(self) -> list[Row]:
        return [r for _label, rows in self.sections()[0] for r in rows]

    def row(self, key: str | None) -> Row | None:
        return next((r for r in self.rows if r.key == key), None)

    # selection
    def select(self, key: str | None) -> None:
        self.selected = key
        self.live_reset()
        self.focus = None
        self.answer = None
        self._ask_seq += 1
        if self.current() is not None and self.current().kind == "minutes":
            self.tab = "notes"
        elif self.live_recording():
            self.tab = "transcript"                        # a call in progress: the live words are what there is

    def search_landed(self, query: str, keys: set[str] | None) -> None:
        """A (debounced) search result arrived. While an answer is on screen or being asked for, the selection is not
        re-picked from it (that would drop the answer): the list changes, the page stays."""
        self.apply_hits(query, keys)
        if self.answer is None and self.selected not in {r.key for r in self.flat()}:
            self.select_first()

    def highlighted(self) -> str | None:
        """The row the list highlights: none while an answer is on the page (the selected meeting is hidden)."""
        return None if self.answer is not None else self.selected

    def marked(self) -> bool:
        """The page really has a marked source line (not the live view, not an answer)."""
        return bool(self.focus and self.answer is None and MARK in self.markdown())

    def show_source(self, folder, line: int = 0, kind: str = "transcript") -> bool:
        """Open the meeting in `folder` on its transcript (or notes) with `line` marked. False when it is not listed."""
        name = Path(str(folder)).name
        row = next((r for r in self.rows if r.kind == "meeting" and (r.key == name or str(r.path) == str(folder))), None)
        if row is None:
            return False
        if self.group_hidden(row):
            self.show_older = True
        self.query, self._hits = "", None
        self.select(row.key)
        self.tab = "notes" if kind == "notes" else "transcript"
        try:
            line = int(line or 0)
        except (TypeError, ValueError, OverflowError):
            line = 0                                 # not a line number: just open the meeting
        self.focus = (line, self.tab) if line > 0 else None
        return True

    def pick_source(self, n: int) -> bool:
        """Open source number `n` of the answer on screen (by its number, not by a menu position). The answer stays
        when that meeting cannot be shown."""
        answer = self.answer
        cite = next((c for c in (answer or {}).get("citations") or [] if c["n"] == int(n)), None)
        if cite is None or not self.show_source(cite["folder"], cite["line"], cite["kind"]):
            self.answer = answer
            return False
        return True

    def show_answer(self, result: dict) -> None:
        self.answer = result

    def begin_ask(self) -> int:
        """A question was asked: show "looking..." and -> the token its answer must bring back."""
        self._ask_seq += 1
        self.answer = {"ok": False, "why": "looking through your meetings..."}
        return self._ask_seq

    def finish_ask(self, token: int, result: dict) -> bool:
        """Show the answer unless a newer question or a picked meeting has come since. -> shown."""
        if token != self._ask_seq:
            return False
        self.answer = result
        return True

    def current(self) -> Row | None:
        return self.row(self.selected)

    def select_first(self) -> Row | None:
        rows = self.flat()
        self.select(rows[0].key if rows else None)
        return rows[0] if rows else None

    def select_day(self, day: dt.date) -> Row | None:
        """The day's first meeting (else its minutes); shows older days too."""
        found = [r for r in self.rows if r.day == day]
        found.sort(key=lambda r: (r.kind == "minutes", r.time))
        if not found:
            return None
        if self.group_hidden(found[0]):
            self.show_older = True
        self.select(found[0].key)                    # (a pick like any other: focus, answer and live state reset)
        return found[0]

    def group_hidden(self, row: Row) -> bool:
        return row.day is not None and row.day < self.now().date() - dt.timedelta(days=self.days() - 1)

    def set_tab(self, tab: str) -> None:
        if tab in TABS:
            if self.answer is not None:
                self.live_reset()                    # the live page was replaced: its next paint starts over
            had = self.answer is not None
            self.answer = None                       # the tab belongs to a meeting: leave the answer
            self._ask_seq += 1
            if had and self.selected not in {r.key for r in self.flat()}:
                self.select_first()                  # a search dropped it from the list: do not bring it back
            self.tab = tab if not (self.current() and self.current().kind == "minutes") else "notes"

    # content
    def heading(self) -> str:
        if self.answer is not None:
            return "Answer"
        row = self.current()
        if row is None:
            return ""
        if row.kind == "minutes":
            return row.title
        found = strip_title(_read(row.path / "notes.md"))[0]
        return found or row.title

    def markdown(self) -> str:
        if self.answer is not None:
            return answer_markdown(self.answer)
        row = self.current()
        if row is None:
            return "Pick a meeting on the left."
        if row.kind == "minutes":
            return _read(row.path) or "No minutes for this day."
        if self.tab == "transcript":
            raw = _read(row.path / "transcript.md")
            if not strip_title(raw)[1] and self.live_mode(row):
                return live_markdown(row, self.live_mode(row) == "recording")     # no transcript yet: the live view
            if self.focus and self.focus[1] == "transcript":
                raw = mark_line(raw, self.focus[0])                               # a source's line, in the real one
            text = strip_title(raw)[1]
            return text or "There is no transcript for this meeting."
        if self.tab == "items":
            return items_markdown(read_items(row.path))
        text = _read(row.path / "notes.md")
        if text and self.focus and self.focus[1] == "notes":
            text = mark_line(text, self.focus[0])
        if not text:
            return f"No notes yet ({row.status or 'unknown state'})."
        return strip_title(text)[1]

    # live transcript
    def live_mode(self, row: Row | None = None) -> str:
        """"recording": this meeting is being recorded right now and live text is on; "after": its notes are being
        written and live text was kept; "": no live view (a finished, failed or interrupted meeting - whatever
        meta.json still says - and live text switched off). The recorder's real state decides, not the file."""
        row = row or self.current()
        if not (row and row.kind == "meeting") or not live_on():
            return ""
        now = self.clock()
        if row.key in active_names():
            self._seen[row.key] = now
        elif now - self._seen.get(row.key, -1e9) > LIVE_GRACE:
            return ""                                  # (a short gap - the stop window - is not the end of the call)
        if strip_title(_read(row.path / "transcript.md"))[1]:
            return ""
        if row.status == "recording":
            return "recording"
        if row.status in ("recorded", "transcribing") and live_available(row.path):
            return "after"
        return ""

    def live_recording(self) -> bool:
        """The selected meeting is recording now with live text on: open it on the live Transcript tab."""
        return self.live_mode() == "recording"

    def live_showing(self) -> bool:
        """True while the Transcript tab shows live text, i.e. the page that needs refreshing."""
        row = self.current()
        return bool(row and self.answer is None and self.tab == "transcript" and self.live_mode(row))

    def live_reset(self) -> None:
        """The next page is a new one: its next poll sends everything and scrolls to the end."""
        self._live_sig = None
        self.live_first = True
        self.live_gen += 1

    def live_ack(self, ok: bool, gen: int | None = None) -> None:
        """The page said whether the update landed (False: it had not loaded yet): until it did, send it again. An
        answer from an older page (`gen` is not the current one) is ignored."""
        if gen is not None and gen != self.live_gen:
            return
        if ok:
            self.live_first = False
        else:
            self._live_sig = None

    def live_poll(self) -> str | None:
        """The live page's new markdown when something changed since the last call (or None). Reads two small files:
        for the refresh timer, which runs only while the window is visible and live text is on screen."""
        row = self.current()
        if row is None or self.answer is not None:
            return None                                # an answer is on the page: nothing live to refresh
        status = meeting_status(row.path)
        if status and status != row.status:
            row.status = status
        mode = self.live_mode(row) if self.tab == "transcript" else ""
        if not mode:
            return None
        sig = (mode, row.status, live_signature(row.path))
        if sig == self._live_sig:
            return None
        self._live_sig = sig
        return live_markdown(row, mode == "recording")

    def tabs_visible(self) -> bool:
        """A day's "Minutes" row has no transcript or action items of its own: the tabs are hidden there (a meeting shows
        them) instead of three tabs with two of them dead."""
        row = self.current()
        return not (row is not None and row.kind == "minutes")

    def tabs(self) -> list[tuple[str, str, bool]]:
        """(id, title, enabled)."""
        minutes = bool(self.current() and self.current().kind == "minutes")
        return [(t, TAB_TITLES[t], t == "notes" or not minutes) for t in TABS]

    def actionable(self) -> Row | None:
        """The meeting Delete / Open in editor / Play audio / Review act on: none while an answer is on screen (the
        selected meeting is hidden then)."""
        return None if self.answer is not None else self.current()

    def buttons(self) -> dict[str, bool]:
        row = self.actionable()
        if row is None:
            return {"editor": False, "audio": False, "review": False, "delete": False}
        meeting = row.kind == "meeting"
        return {"editor": True, "audio": meeting and audio_file(row.path) is not None,
                "review": meeting and bool(read_items(row.path)), "delete": meeting}

    def summary(self) -> str:
        found, older = self.sections()
        total = sum(len(rows) for _l, rows in found)
        word = f"{total} in the last {self.days()} days"
        return word + (f" · {older} older" if older and not self.show_older else "")


def default_finder(query: str) -> list:
    """meeting_context.search when it is there, else meetings.find. Hits: dicts / folder names."""
    try:
        from mint.tools import meeting_context
        hits = meeting_context.search(query, days=None, limit=200)
        if hits is not None:
            return list(hits)
    except Exception:
        log.debug("meeting_context.search unavailable", exc_info=True)
    from mint.tools import meetings
    return meetings.find(query)


# --- deleting ----------------------------------------------------------------------------------------------------

def deletable(row: Row | None, root: Path | None = None) -> str:
    """"" when the meeting folder may be moved to the Trash, else why not."""
    if row is None or row.kind != "meeting":
        return "Pick a meeting first."
    try:
        base = (root or _meetings_root()).resolve()
        folder = row.path.resolve()
    except OSError:
        return "That folder is not readable."
    if folder.parent != base or not folder.is_dir():
        return "That folder is not one of Mint's meetings."
    if row.status in ("recording", "recorded", "transcribing"):
        return "Mint is still recording or writing this meeting."
    try:
        from mint.tools import meeting_window
        if row.path.name in meeting_window._busy_folders():
            return "Mint is still recording or writing this meeting."
    except Exception:
        log.debug("busy check", exc_info=True)
    return ""


def _meetings_root() -> Path:
    from mint.tools import meetings
    return meetings.meetings_root()


def trash(path: Path) -> bool:
    """To the Trash (it can be put back). False when macOS refused; nothing else is ever deleted."""
    try:
        import AppKit
        ok = AppKit.NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
            AppKit.NSURL.fileURLWithPath_(str(path)), None, None)[0]
        return bool(ok)
    except Exception:
        log.exception("trash")
        return False


def delete_meeting(row: Row | None, trasher=trash, root: Path | None = None) -> str:
    """Move a meeting's folder to the Trash -> a sentence. The caller has already asked the user."""
    why = deletable(row, root)
    if why:
        return f"NOT DONE: {why}"
    if not trasher(row.path):
        return "FAILED: macOS would not move the folder to the Trash; nothing was deleted."
    try:
        from mint.tools import meeting_ask
        meeting_ask.forget_in_background(row.path)   # its text leaves the "ask my meetings" index (never blocks the delete)
    except Exception:
        log.debug("forgetting the deleted meeting", exc_info=True)
    return f"DONE: moved '{row.title}' to the Trash. Put it back from the Trash if you change your mind."


# --- opening from anywhere ---------------------------------------------------------------------------------------

def _parse_date(value) -> dt.date | None:
    if not value:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    text = str(value).strip().lower()
    if text == "today":
        return dt.date.today()
    if text == "yesterday":
        return dt.date.today() - dt.timedelta(days=1)
    try:
        return dt.date.fromisoformat(text[:10])
    except ValueError:
        return None


def resolve_open(model: NotesModel, query=None, date=None, key=None) -> str | bool:
    """Point the model at a query and / or day. -> the heading shown, "" when nothing was asked, False when the
    query / day matched nothing (the model then shows its list)."""
    if not query and not date and not key:
        model.search("")
        model.select_first()
        return ""
    if key and not query and not date:
        model.search("")
        if model.row(key) is None:
            model.select_first()
            return False
        model.show_older = model.show_older or model.group_hidden(model.row(key))
        model.select(key)
        return model.heading()
    day = _parse_date(date)
    if date and day is None and not query:
        query = str(date)
    if query:
        model.search(str(query))
        if day is not None:
            rows = [r for r in model.visible() if r.day == day] or model.visible()
            if rows:
                model.select(rows[0].key)
            else:
                model.selected = None
        else:
            model.select_first()
        if model.selected is None and model.visible() == []:
            model.search("")
            model.select_first()
            return False
        return model.heading()
    model.search("")
    row = model.select_day(day)
    if row is None:
        model.select_first()
        return False
    return model.heading()


# ==================================================================================================================
# The window (AppKit). Main thread only; built on first use.
# ==================================================================================================================

_state: dict = {"window": None}


def open_notes(query=None, date=None, key=None, folder=None, line=None, kind="transcript"):
    """Open the Notes window from any thread. -> see the module doc."""
    try:
        line = int(line) if line not in (None, "") else None
    except (TypeError, ValueError, OverflowError):
        line = None
    model = NotesModel()
    try:
        model.set_rows(load_rows())
    except Exception:
        log.exception("reading the meetings")
    if folder:
        result = model.heading() if model.show_source(folder, line or 0, kind) else False
    else:
        result = resolve_open(model, query, date, key)
    try:
        from PyObjCTools import AppHelper
        AppHelper.callAfter(_show, query, date, key, (folder, line, kind) if folder else None)
    except Exception:
        log.exception("Notes window")
        raise
    return result


def _show(query, date, key=None, source=None) -> None:
    try:
        window = _state["window"]
        if window is None:
            window = _state["window"] = _make_window()
        window.show(query, date, key, source)
    except Exception:
        log.exception("Notes window")


def _target_class():
    """The window's delegate and target, defined once: Objective-C class names are global, and a second definition (the
    window closed and opened again) is an error."""
    if "target" in _state:
        return _state["target"]
    import objc
    from Foundation import NSObject

    class MintNotesTarget(NSObject):
        def initWithOwner_(self, owner):
            self = objc.super(MintNotesTarget, self).init()
            if self is None:
                return None
            self.owner = owner
            return self

        def numberOfRowsInTableView_(self, table):
            return len(self.owner.lines)

        def tableView_objectValueForTableColumn_row_(self, table, column, row):
            return self.owner.lines[row][1]

        def tableView_isGroupRow_(self, table, row):
            return self.owner.lines[row][0] == "group"

        def tableView_shouldSelectRow_(self, table, row):
            return self.owner.lines[row][0] != "group"

        def tableViewSelectionDidChange_(self, note):
            self.owner.picked(int(self.owner.table.selectedRow()))

        def controlTextDidChange_(self, note):
            self.owner.searched(str(note.object().stringValue()))

        def tab_(self, sender):
            self.owner.tab_chosen(int(sender.selectedSegment()))

        def act_(self, sender):
            self.owner.button(str(sender.identifier() or ""))

        def live_(self, timer):
            self.owner.live_tick()

        def scrollMark_(self, sender):
            self.owner.scroll_to_mark()

        def sourceItem_(self, sender):
            self.owner.source_picked(int(sender.tag()))

        def windowWillClose_(self, note):
            _state["window"] = None
            owner, self.owner = self.owner, None
            if owner is not None:
                owner.let_go()
    _state["target"] = MintNotesTarget
    return MintNotesTarget


def _make_window():
    import AppKit
    import Foundation
    import objc
    try:                                     # tell PyObjC the shape of WebKit's completion block (as data_view does)
        objc.registerMetaDataForSelector(
            b"WKWebView", b"evaluateJavaScript:completionHandler:",
            {"arguments": {3: {"callable": {"retval": {"type": b"v"},
                                            "arguments": {0: {"type": b"^v"}, 1: {"type": b"@"}, 2: {"type": b"@"}}}}}})
    except Exception:
        log.debug("javascript block metadata", exc_info=True)
    W, H = 1020, 700
    LIST_W = 300

    class NotesWindow:
        def __init__(self) -> None:
            self.model = NotesModel()
            self.lines: list[tuple[str, str, str | None]] = []     # (kind, text, row key)
            self.gate = ReloadGate()
            self._pending: tuple | None = None
            self._search_later = Debouncer(self._search_work)
            self._live_timer = None
            self.closed = False
            self._build()

        # --- building
        def _build(self) -> None:
            style = (AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable
                     | AppKit.NSWindowStyleMaskMiniaturizable | AppKit.NSWindowStyleMaskResizable)
            win = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
                AppKit.NSMakeRect(0, 0, W, H), style, AppKit.NSBackingStoreBuffered, False)
            win.setTitle_("Notes")
            win.setReleasedWhenClosed_(False)
            win.setMinSize_(AppKit.NSMakeSize(720, 440))
            win.setFrameAutosaveName_("MintNotes")
            import os
            win.setSharingType_(AppKit.NSWindowSharingReadOnly if os.environ.get("MINT_CAPTURE")
                                else AppKit.NSWindowSharingNone)
            self.target = _target_class().alloc().initWithOwner_(self)
            win.setDelegate_(self.target)
            self.win = win
            root = win.contentView()
            h = root.bounds().size.height
            # left: search, table, older button
            self.search_field = AppKit.NSSearchField.alloc().initWithFrame_(
                AppKit.NSMakeRect(12, h - 38, LIST_W - 24, 26))
            self.search_field.setPlaceholderString_("Search notes")
            self.search_field.setDelegate_(self.target)
            self.search_field.setAutoresizingMask_(AppKit.NSViewMinYMargin)
            root.addSubview_(self.search_field)
            scroll = AppKit.NSScrollView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 44, LIST_W, h - 90))
            scroll.setHasVerticalScroller_(True)
            scroll.setAutoresizingMask_(AppKit.NSViewHeightSizable)
            table = AppKit.NSTableView.alloc().initWithFrame_(scroll.bounds())
            column = AppKit.NSTableColumn.alloc().initWithIdentifier_("t")
            column.setWidth_(LIST_W - 20)
            table.addTableColumn_(column)
            table.setHeaderView_(None)
            table.setDataSource_(self.target)
            table.setDelegate_(self.target)
            table.setRowHeight_(24)
            table.setAllowsEmptySelection_(True)
            scroll.setDocumentView_(table)
            root.addSubview_(scroll)
            self.table = table
            self.count = AppKit.NSTextField.labelWithString_("")
            self.count.setFont_(AppKit.NSFont.systemFontOfSize_(11))
            self.count.setTextColor_(AppKit.NSColor.secondaryLabelColor())
            self.count.setFrame_(AppKit.NSMakeRect(12, 14, 100, 18))
            root.addSubview_(self.count)
            self.ask_button = self._button("Ask", "ask", AppKit.NSMakeRect(116, 10, 70, 26))
            self.ask_button.setToolTip_("Answer the question typed above from all your recorded meetings")
            root.addSubview_(self.ask_button)
            self.older = self._button("Older", "older", AppKit.NSMakeRect(LIST_W - 96, 10, 84, 26))
            root.addSubview_(self.older)
            divider = AppKit.NSBox.alloc().initWithFrame_(AppKit.NSMakeRect(LIST_W, 0, 1, h))
            divider.setBoxType_(AppKit.NSBoxSeparator)
            divider.setAutoresizingMask_(AppKit.NSViewHeightSizable)
            root.addSubview_(divider)
            # right: tabs, page, buttons
            rw = W - LIST_W - 1
            self.tabs = AppKit.NSSegmentedControl.alloc().initWithFrame_(
                AppKit.NSMakeRect(LIST_W + 16, h - 40, 330, 26))
            self.tabs.setSegmentCount_(3)
            for i, name in enumerate(TABS):
                self.tabs.setLabel_forSegment_(TAB_TITLES[name], i)
            self.tabs.setTrackingMode_(AppKit.NSSegmentSwitchTrackingSelectOne)
            self.tabs.setSelectedSegment_(0)
            self.tabs.setTarget_(self.target)
            self.tabs.setAction_(b"tab:")
            self.tabs.setAutoresizingMask_(AppKit.NSViewMinYMargin)
            root.addSubview_(self.tabs)
            from mint.ui import data_view
            web_class, web_config = data_view._webkit()
            config = web_config.alloc().init()
            try:
                config.defaultWebpagePreferences().setAllowsContentJavaScript_(False)
            except Exception:
                log.debug("javascript switch", exc_info=True)
            self.web = web_class.alloc().initWithFrame_configuration_(
                AppKit.NSMakeRect(LIST_W + 1, 50, rw, h - 96), config)
            self.web.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
            self.web.setNavigationDelegate_(data_view._delegate())
            root.addSubview_(self.web)
            self.buttons: dict[str, object] = {}
            x = LIST_W + 16
            for ident, title, width in (("editor", "Open in editor", 120), ("audio", "Play audio", 100),
                                        ("review", "Review items", 110), ("delete", "Delete meeting", 120)):
                b = self._button(title, ident, AppKit.NSMakeRect(x, 12, width, 26))
                root.addSubview_(b)
                self.buttons[ident] = b
                x += width + 8
            self.buttons["delete"].setAutoresizingMask_(AppKit.NSViewMinXMargin)
            self.sources = AppKit.NSPopUpButton.alloc().initWithFrame_pullsDown_(
                AppKit.NSMakeRect(LIST_W + 16, 12, 330, 26), True)
            self.sources.setHidden_(True)
            root.addSubview_(self.sources)
            win.center()

        def _button(self, title, ident, frame):
            b = AppKit.NSButton.alloc().initWithFrame_(frame)
            b.setTitle_(title)
            b.setBezelStyle_(AppKit.NSBezelStyleRounded)
            b.setIdentifier_(ident)
            b.setTarget_(self.target)
            b.setAction_(b"act:")
            return b

        # --- showing
        def show(self, query, date, key=None, source=None) -> None:
            self._pending = (query, date, key, source)
            self.search_field.setStringValue_(str(query or ""))
            self._typed = str(query or "")           # a search typed before this open is stale now ...
            self._search_later.cancel()              # ... and one still waiting is dropped
            AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            self.win.makeKeyAndOrderFront_(None)
            self.reload()

        def let_go(self) -> None:
            """Closed: the web view (a process of its own, ~29 MB) and all that points back here go too; opening Notes
            again builds a new window. What still runs (a load, a search, a question) finds `closed` and does nothing."""
            self.closed = True
            self.live_stop()
            self._search_later.cancel()
            self._search_later.fn = lambda *_: None      # (it pointed back here: all of it goes now, not at some later clean-up)
            AppKit.NSObject.cancelPreviousPerformRequestsWithTarget_(self.target)
            self.web.stopLoading()
            self.web.setNavigationDelegate_(None)
            self.search_field.setDelegate_(None)
            self.table.setDataSource_(None)
            self.table.setDelegate_(None)
            self.win.setDelegate_(None)
            self.win.setContentView_(None)

        def reload(self) -> None:
            if self.closed or not self.gate.request():
                return                                  # one is running: it reloads again when it ends

            def deliver(rows):
                from PyObjCTools import AppHelper
                AppHelper.callAfter(self._loaded, rows)

            load_in_background(load_rows, deliver, self.gate.reset)

        def _loaded(self, rows) -> None:
            if self.closed:
                return
            rows, again = self.gate.finish(rows)
            if again:
                self.reload()                           # something changed meanwhile (a delete): read it fresh
            self.model.set_rows(rows)
            query, date, key, source = self._pending or (None, None, None, None)
            self._pending = None
            if source:
                self.model.show_source(*source)
            elif query or date or key:
                resolve_open(self.model, query, date, key)
            elif self.model.selected is None:
                self.model.select_first()
            self.render()

        def render(self) -> None:
            found, older = self.model.sections()
            self.lines = []
            for label, rows in found:
                self.lines.append(("group", label, None))
                self.lines += [("row", r.label, r.key) for r in rows]
            self.table.reloadData()
            for i, line in enumerate(self.lines):
                if line[2] == self.model.highlighted():
                    self.table.selectRowIndexes_byExtendingSelection_(AppKit.NSIndexSet.indexSetWithIndex_(i),
                                                                      False)
                    self.table.scrollRowToVisible_(i)
                    break
            else:
                self.table.deselectAll_(None)
            self.count.setStringValue_(self.model.summary())
            self.older.setTitle_("Hide older" if self.model.show_older else "Older")
            self.older.setHidden_(not older and not self.model.show_older)
            self.render_page()

        def render_page(self) -> None:
            if self.closed:
                return
            model = self.model
            for i, (_t, _title, enabled) in enumerate(model.tabs()):
                self.tabs.setEnabled_forSegment_(enabled, i)
            self.tabs.setSelectedSegment_(TABS.index(model.tab))
            self.tabs.setHidden_(not model.tabs_visible())
            for ident, on in model.buttons().items():
                self.buttons[ident].setEnabled_(on)
            self.web.loadHTMLString_baseURL_(page_html(model.heading(), model.markdown()), None)
            model.live_reset()
            self.live_sync()
            self.sources.setHidden_(not (model.answer and model.answer.get("citations")))
            if model.marked():                           # the page loads, then the marked line scrolls into view
                AppKit.NSObject.cancelPreviousPerformRequestsWithTarget_(self.target)
                self.target.performSelector_withObject_afterDelay_(b"scrollMark:", None, 0.4)

        # --- the live transcript: a refresh timer that exists only while live text is on screen
        def live_sync(self) -> None:
            if self.model.live_showing():
                if self._live_timer is None:
                    self._live_timer = Foundation.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                        LIVE_EVERY, self.target, b"live:", None, True)
            else:
                self.live_stop()

        def live_stop(self) -> None:
            if self._live_timer is not None:
                self._live_timer.invalidate()
                self._live_timer = None

        def _on_screen(self) -> bool:
            try:
                return bool(self.win.isVisible() and not self.win.isMiniaturized()
                            and int(self.win.occlusionState()) & int(AppKit.NSWindowOcclusionStateVisible))
            except Exception:
                return bool(self.win.isVisible())

        def live_tick(self) -> None:
            if not self._on_screen():
                return                                  # hidden / minimised / covered: nothing to draw
            try:
                markdown = self.model.live_poll()
                if markdown is None:
                    if not self.model.live_showing():   # the real transcript has arrived (or another page is up)
                        self.render_page()
                        self.reload()
                    return
                gen = self.model.live_gen
                self.web.evaluateJavaScript_completionHandler_(
                    live_script(markdown, force=self.model.live_first),
                    lambda result, error: self.model.live_ack(error is None and bool(result), gen))
            except Exception:
                log.debug("live refresh", exc_info=True)

        # --- actions
        def picked(self, index: int) -> None:
            if 0 <= index < len(self.lines) and self.lines[index][2]:
                self.model.select(self.lines[index][2])
                self.render_page()

        def searched(self, text: str) -> None:
            self._typed = text
            self._search_later.submit(text)            # runs 250 ms after the last keystroke; older ones are dropped

        def _search_work(self, text: str, token: int) -> None:
            keys = self.model.compute_hits(text)
            if not self._search_later.is_current(token):
                return                                  # typed on while this ran
            from PyObjCTools import AppHelper
            AppHelper.callAfter(self._searched, text, keys)

        def _searched(self, text: str, keys) -> None:
            if self.closed or search_is_stale(getattr(self, "_typed", text), text):
                return                                  # typed on since: a newer search is coming
            self.model.search_landed(text, keys)
            self.render()

        def tab_chosen(self, index: int) -> None:
            self.model.set_tab(TABS[index])
            self.render_page()

        def button(self, ident: str) -> None:
            row = self.model.actionable()
            if ident == "ask":
                self.ask()
            elif ident == "older":
                self.model.show_older = not self.model.show_older
                self.render()
            elif ident == "editor" and row is not None:
                target = row.path if row.kind == "minutes" else row.path / "notes.md"
                AppKit.NSWorkspace.sharedWorkspace().openURL_(AppKit.NSURL.fileURLWithPath_(str(target)))
            elif ident == "audio" and row is not None:
                found = audio_file(row.path)
                if found:
                    AppKit.NSWorkspace.sharedWorkspace().openURL_(AppKit.NSURL.fileURLWithPath_(str(found)))
            elif ident == "review" and row is not None:
                def review(path=row.path):           # it may ask a model for the items: never on the main thread
                    try:
                        from mint.tools import meeting_review
                        meeting_review.open_review(path)
                    except Exception:
                        log.exception("review items")
                threading.Thread(target=review, name="notes-review", daemon=True).start()
            elif ident == "delete" and row is not None:
                self.confirm_delete(row)

        def scroll_to_mark(self) -> None:
            try:
                self.web.evaluateJavaScript_completionHandler_(
                    "var w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);var n;"
                    f"while(n=w.nextNode()){{if(n.nodeValue.indexOf('{MARK.strip()}')>=0)"
                    "{n.parentElement.scrollIntoView({block:'center'});break;}}", None)
            except Exception:
                log.debug("scroll to the marked line", exc_info=True)

        def ask(self) -> None:
            question = str(self.search_field.stringValue() or "").strip()
            if not question:
                self.model.show_answer({"ok": False, "why": "type a question in the search box, then press Ask"})
                self.render_page()
                return
            token = self.model.begin_ask()
            self.render_page()

            def work():
                from PyObjCTools import AppHelper
                try:
                    from mint.tools import meeting_ask
                    result = meeting_ask.ask(question)
                except Exception:
                    log.exception("ask your meetings")
                    result = {"ok": False, "why": "something went wrong, try again"}
                AppHelper.callAfter(self._answered, token, result)
            threading.Thread(target=work, name="notes-ask", daemon=True).start()

        def _answered(self, token: int, result: dict) -> None:
            if self.closed or not self.model.finish_ask(token, result):
                return                                   # (closed), a newer question, or another meeting was picked meanwhile
            self.sources.removeAllItems()
            if result.get("citations"):
                from mint.tools import meeting_ask
                self.sources.addItemWithTitle_("Open a source")
                for c in result["citations"]:
                    try:
                        # each item carries its own source number and action: a pull-down's index is not reliable
                        item = self.sources.menu().addItemWithTitle_action_keyEquivalent_(
                            meeting_ask.describe(c)[:70], b"sourceItem:", "")
                        item.setTag_(int(c["n"]))
                        item.setTarget_(self.target)
                    except Exception:
                        log.debug("a source menu item", exc_info=True)     # skip it: the answer still shows
            self.render_page()

        def source_picked(self, n: int) -> None:
            if self.model.pick_source(n):
                self.search_field.setStringValue_("")       # the question is answered: the box and model.query agree
                self._typed = ""
                self.sources.setHidden_(True)
                self.render()

        def confirm_delete(self, row: Row) -> None:
            why = deletable(row)
            alert = AppKit.NSAlert.alloc().init()
            if why:
                alert.setMessageText_("This meeting cannot be deleted now")
                alert.setInformativeText_(why)
                alert.addButtonWithTitle_("OK")
                alert.beginSheetModalForWindow_completionHandler_(self.win, None)
                return
            alert.setMessageText_(f"Move “{row.title}” to the Trash?")
            alert.setInformativeText_("The notes, transcript, action items and recording of this meeting go to the "
                                      "Trash. You can put them back from there.")
            alert.addButtonWithTitle_("Move to Trash")
            alert.addButtonWithTitle_("Cancel")

            def done(code) -> None:
                if int(code) == AppKit.NSAlertFirstButtonReturn:
                    self.gate.deleted(row.path)
                    log.info(delete_meeting(row))
                    self.model.selected = None
                    self.reload()
            alert.beginSheetModalForWindow_completionHandler_(self.win, done)

    return NotesWindow()
