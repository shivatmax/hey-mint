# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The 15- or 30-day window of recorded meetings, and the `notes` tool.

Every recorded meeting inside the window is listed in the Notes window and found by search; audio older than the
window is deleted (the notes, transcript, action items and meta stay for good). The user picks the window in
Settings or says "keep meetings for 15 days": pref meeting_window_days, 15 or 30, default 30.

sweep() only ever touches audio / video files with Mint's own names inside folders that have a meta.json, never a
meeting being recorded or processed, and never anything else the user put there.

Tool `notes`: open (query / date), minutes (today or a date), take_minutes (start / stop), window (15 or 30). "Notes"
means Mint's meeting notes and minutes; Apple Notes only when the user names Apple Notes.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import os
import re
import threading
import time
from pathlib import Path

log = logging.getLogger("mint.tools.meeting_window")

PREF = "meeting_window_days"
CHOICES = (15, 30)
DEFAULT_DAYS = 30
AUDIO_EXT = (".wav", ".m4a", ".aac", ".caf", ".mp3", ".mp4", ".mov", ".mkv", ".webm")
AUDIO_STEMS = ("you", "others", "audio", "video", "call", "mix", "screen", "you so far", "others so far")
BUSY = ("recording", "recorded", "transcribing", "starting", "stopping")
FRESH = 6 * 3600                  # a file written this recently may still be recorded to


# --- the window --------------------------------------------------------------------------------------------------

def clamp_days(value) -> int:
    """15 or 30: the nearer one (up to 22 days is 15); anything unreadable is the default."""
    try:
        days = int(float(str(value).strip().split()[0]))
    except (ValueError, TypeError, IndexError, OverflowError):
        return DEFAULT_DAYS
    return CHOICES[0] if days <= 22 else CHOICES[1]


def window_days() -> int:
    try:
        from mint.core import prefs
        return clamp_days(prefs.get(PREF) or DEFAULT_DAYS)
    except Exception:
        return DEFAULT_DAYS


def set_window(days) -> int:
    from mint.core import prefs
    value = clamp_days(days)
    prefs.set(PREF, value)
    return value


def meeting_day(item) -> dt.date | None:
    """The day of a meeting: a meta dict ("started" / "name" / "folder"), a folder Path or a folder name; None if
    it carries no date."""
    meta: dict = {}
    name = ""
    if isinstance(item, dict):
        meta = item
        name = str(item.get("name") or Path(str(item.get("folder") or "")).name)
    else:
        path = Path(str(item))
        name = path.name
        try:
            meta = json.loads((path / "meta.json").read_text())
        except (OSError, ValueError):
            meta = {}
    for text in (meta.get("started"), name):
        if not text:
            continue
        try:
            return dt.datetime.fromisoformat(str(text)).date()
        except ValueError:
            pass
        try:
            return dt.date.fromisoformat(str(text)[:10])
        except ValueError:
            pass
    return None


def in_window(item, now: dt.datetime | None = None, days: int | None = None) -> bool:
    """True when the meeting is inside the window (a meeting with no date counts as inside - never hidden by guess)."""
    day = meeting_day(item)
    if day is None:
        return True
    today = (now or dt.datetime.now()).date()
    return day >= today - dt.timedelta(days=days or window_days())      # "at least N days": today-N is still in


# --- retention ---------------------------------------------------------------------------------------------------

def _busy_folders() -> set[str]:
    """Folders Mint is recording or processing right now (names), best effort."""
    busy: set[str] = set()
    try:
        from mint.tools import meetings
        with meetings._lock:
            busy.update(Path(k).name for k in meetings._processing)
            folder = meetings._rec.get("folder")
            if folder:
                busy.add(Path(str(folder)).name)
    except Exception:
        log.debug("busy folders", exc_info=True)
    return busy


def audio_files(folder: Path) -> list[Path]:
    """Mint's recordings in a meeting folder: top-level files with Mint's names, not links, not folders."""
    found = []
    try:
        entries = list(Path(folder).iterdir())
    except OSError:
        return []
    for p in entries:
        if p.suffix.lower() in AUDIO_EXT and p.stem.lower() in AUDIO_STEMS and p.is_file() and not p.is_symlink():
            found.append(p)
    return found


def _write_meta(folder: Path, meta: dict) -> None:
    """Atomic, private (0600) write - the same way meetings.py writes meta.json."""
    tmp = folder / f"meta.{os.getpid()}.{threading.get_ident()}.sweep.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(meta, f, indent=1, ensure_ascii=False)
    tmp.replace(folder / "meta.json")


def _folder_lock(folder: Path):
    """meetings.notes_lock(folder) (`as got` is False when a notes worker holds it); a no-op that grants if unavailable."""
    try:
        from mint.tools import meetings
        return meetings.notes_lock(folder)
    except Exception:
        return contextlib.nullcontext(True)


def _mark_expired(folder: Path) -> None:
    """Re-read meta right before writing so fields other writers added meanwhile are kept."""
    with _folder_lock(folder) as got:
        if got is False:
            log.info("sweep: %s is being written by another process; meta not updated", folder.name)
            return
        try:
            meta = json.loads((folder / "meta.json").read_text())
        except (OSError, ValueError):
            return
        if not isinstance(meta, dict):
            return
        meta["audio_expired"] = True
        meta["no_audio"] = True
        _write_meta(folder, meta)


def sweep(now: dt.datetime | None = None, root: Path | None = None, days: int | None = None,
          busy: set[str] | None = None) -> dict:
    """Delete the audio / video of meetings older than the window. Keeps notes, transcript, items and meta, and
    marks meta "audio_expired": true. Skips folders without a meta.json, meetings in progress (status, a recorder or
    notes worker running, files written in the last hours) and every meeting whose status is not "done" (failed /
    partial ones keep their audio: it may be the only copy) and anything that is not Mint's own recording file.
    -> {"days", "meetings", "files", "bytes", "names", "skipped"}."""
    days = days or window_days()
    now = now or dt.datetime.now()
    summary = {"days": days, "meetings": 0, "files": 0, "bytes": 0, "names": [], "skipped": []}
    try:
        base = Path(root) if root else _meetings_root()
        folders = sorted(p for p in base.iterdir() if p.is_dir() and not p.is_symlink())
    except OSError:
        return summary
    working = _busy_folders() if busy is None else busy
    cutoff = now.timestamp() - FRESH
    for folder in folders:
        try:
            meta = json.loads((folder / "meta.json").read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(meta, dict) or in_window(folder, now, days):
            continue
        files = audio_files(folder)
        if not files:
            continue
        if str(meta.get("status") or "") != "done":
            summary["skipped"].append(folder.name)
            continue                       # failed / partial / unknown: the audio may be the only copy - leave it
        if folder.name in working or any(_mtime(p) > cutoff for p in files):
            summary["skipped"].append(folder.name)
            continue
        freed = 0
        for p in files:
            try:
                size = p.stat().st_size
                p.unlink()
                freed += size
                summary["files"] += 1
            except OSError as error:
                log.info("sweep %s: %s", p, error)
        try:
            _mark_expired(folder)
        except OSError:
            log.info("sweep: could not update meta of %s", folder.name)
        summary["meetings"] += 1
        summary["bytes"] += freed
        summary["names"].append(folder.name)
    return summary


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return time.time()


def _meetings_root() -> Path:
    from mint.tools import meetings
    return meetings.meetings_root()


def sweep_text(summary: dict) -> str:
    if not summary["meetings"]:
        return f"Nothing to clear: no meeting audio is older than {summary['days']} days."
    mb = summary["bytes"] / 1_000_000
    return (f"Deleted the audio of {summary['meetings']} meeting(s) older than {summary['days']} days "
            f"({mb:.0f} MB); their notes, transcripts and action items are kept.")


# --- the tool ----------------------------------------------------------------------------------------------------

def _window_tool(days) -> str:
    chosen = clamp_days(days)
    wanted = str(days or "").strip()
    if not re.search(r"\d", wanted):
        return f"The Notes window shows the last {window_days()} days; say 15 or 30 to change it."
    try:
        set_window(chosen)
    except Exception as error:
        return f"FAILED: could not save the setting: {error}"
    return (f"DONE: meetings are kept {chosen} days in Notes. Audio older than that is deleted (notes, transcripts "
            "and action items stay); nothing is deleted until the next daily clean-up.")


def _open_tool(query: str, date: str) -> str:
    try:
        from mint.ui import meeting_notes_window as win
    except Exception as error:
        return f"FAILED: the Notes window could not load: {error}"
    try:
        found = win.open_notes(query or None, date or None)
    except Exception as error:
        log.exception("notes window")
        return f"FAILED: could not open Notes: {error}"
    what = " ".join(x for x in (f"matching '{query}'" if query else "", f"for {date}" if date else "") if x)
    if found is False:
        return f"NOT DONE: no notes {what}; Notes is open on the last {window_days()} days instead."
    shown = f" (showing {found})" if found and isinstance(found, str) else ""
    return f"DONE: opened Notes{(' ' + what) if what else ''}{shown}."


def _minutes_tool(date: str) -> str:
    from mint.tools import minutes
    try:
        day = minutes._as_date(date or "today")
    except ValueError:
        return f"NOT DONE: '{date}' is not a date; say today, yesterday or YYYY-MM-DD."
    text = minutes.read_day(day)
    if not text:
        return f"NOT DONE: nothing was recorded or asked on {day.isoformat()}, so there are no minutes."
    try:
        from mint.ui import meeting_notes_window as win
        win.open_notes(None, day.isoformat())
    except Exception:
        log.debug("open minutes", exc_info=True)
    return f"DONE: minutes for {day.isoformat()} (saved in {minutes.day_file(day)}):\n\n{text[:6000]}"


def _live_tool() -> str:
    """Open Notes on the call being recorded - that meeting selected, whatever Notes showed before - on its
    Transcript tab, which is the live (rough) transcript."""
    try:
        from mint.core import prefs
        from mint.ui import meeting_notes_window as win
        name = win.recording_name()
        if not name:
            return "NOT DONE: no call is being recorded right now."
        if prefs.get("meeting_live") is False:
            return ("NOT DONE: live text is switched off (Settings > Mint apps > Meetings > live suggestions); "
                    "the transcript comes after the call.")
        shown = win.open_notes(None, None, key=name)
    except Exception as error:
        log.exception("live transcript")
        return f"FAILED: could not open the live transcript: {error}"
    if shown is False:
        return "NOT DONE: the call being recorded is not in Notes yet; try again in a moment."
    return ("DONE: opened Notes on the live transcript of this call (rough; the full transcript comes after "
            "the call).")


def tool(args: dict) -> str:
    action = str(args.get("action") or "open").lower()
    if action == "live":
        return _live_tool()
    if action == "window":
        return _window_tool(args.get("days"))
    if action == "minutes":
        return _minutes_tool(str(args.get("date") or ""))
    if action == "take_minutes":
        from mint.tools import minutes
        return minutes.take_minutes(str(args.get("mode") or "start"), str(args.get("title") or ""))
    return _open_tool(str(args.get("query") or ""), str(args.get("date") or ""))


PROMPT = """Notes (Mint's own meeting notes and minutes - NOT Apple Notes unless the user says Apple Notes / the Notes \
app): "show the live transcript" / "what are they saying" during a call -> action=live (opens Notes on the call's rough \
live text); "open notes", "show my notes", "open my notes from Tuesday's standup", "notes about pricing" -> meeting_notes \
action=open (query= the words, date= YYYY-MM-DD when they gave a day); it opens the Notes window, newest meetings \
first, with Minutes of each day. "Show today's minutes", "minutes for yesterday" -> action=minutes (date=). "Take \
minutes", "record this room / this conversation" (no call) -> action=take_minutes mode=start; "stop taking \
minutes" -> mode=stop (the minutes arrive by themselves). "Keep meetings for 15 days" / "30 days" -> action=window \
days=15|30: meeting audio older than that is deleted, the notes stay. To ANSWER a question about past meetings use \
meeting_search; this tool is for showing the window. Apple Notes is the notes tool."""


def declarations():
    from google.genai import types
    S = types.Type.STRING
    return [types.FunctionDeclaration(
        name="meeting_notes",
        description=("Mint's meeting Notes window and daily Minutes (not Apple Notes). open: show the Notes window, "
                     "optionally on a search (query) or a day (date YYYY-MM-DD); minutes: the day's minutes "
                     "(meetings, important requests to Mint, open items); take_minutes: start / stop recording the "
                     "room for minutes; window: keep meetings 15 or 30 days (older audio is deleted, notes stay); live: during a "
                     "recorded call, show its rough live transcript."),
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "action": types.Schema(type=S, enum=["open", "minutes", "take_minutes", "window", "live"]),
            "query": types.Schema(type=S, description="open: words to search the notes for ('pricing', 'standup')"),
            "date": types.Schema(type=S, description="open / minutes: YYYY-MM-DD, today or yesterday"),
            "mode": types.Schema(type=S, enum=["start", "stop"], description="take_minutes: start or stop"),
            "title": types.Schema(type=S, description="take_minutes start: a name if the user gave one"),
            "days": types.Schema(type=S, description="window: 15 or 30")},
            required=["action"]))]


HANDLERS = {"meeting_notes": tool}
