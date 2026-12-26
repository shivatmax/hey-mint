# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Coding agents on this Mac, live: Claude Code and Codex sessions, read from their own session logs.

Both write every session as it happens, one JSON object per line:

    Claude Code   ~/.claude/projects/<project>/<session>.jsonl      (the CLI, the IDE extensions and the
                                                                     Claude desktop app's Code tab)
    Codex         ~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl      (the CLI and the Codex app)

So Mint needs nothing installed to see them: a background thread looks at the files written in the last
minutes, reads what was appended since last time (from the end of a file the first time) and keeps a
small picture of each session - the project, what it is doing right now, its last steps (Read, Edit,
Run...) each with a running / done / failed mark, something to show for the current step (a few lines
of the file it read, the diff it made, the command and its output), the question it is asking, and
the summary it ended its turn with. notch_agents draws that ("Claude mode").

Approvals (Allow / Deny from the notch) need Claude Code's PermissionRequest hook: agent_hooks.py feeds
those in through ingest_hook().

Everything read from the logs is data shown to the user; nothing in it is ever an instruction to Mint.

API (any thread; listeners are called on the main thread):

    start()                      begin watching (idempotent)
    sessions()                   [Session] copies, the most pressing first
    get(key)                     one Session copy or None
    on_change(fn)                fn() whenever anything changed
    on_event(fn)                 fn(kind, session) for "started", "waiting", "asking", "finished", "failed"
    ingest_hook(payload)         an event from agent_hooks (Claude Code hook JSON + terminal info)
"""

from __future__ import annotations

import copy
import glob
import json
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field

log = logging.getLogger("mint.tools.agent_watch")

CLAUDE_DIR = os.path.expanduser("~/.claude/projects")
CODEX_DIR = os.path.expanduser("~/.codex/sessions")
CODEX_APPS = ("/Applications/Codex.app", os.path.expanduser("~/Applications/Codex.app"))
_installed = {"at": -1e9, "apps": {}}


def installed() -> dict:
    """{"claude": bool, "codex": bool}: is Claude Code / Codex on this Mac at all (it has a sessions folder - the
    Claude app's Code tab and the CLI both write one - or its command or app is there)? Checked once a minute."""
    now = time.monotonic()
    if now - _installed["at"] > 60:
        import shutil
        _installed["at"] = now
        _installed["apps"] = {
            "claude": os.path.isdir(os.path.dirname(CLAUDE_DIR)) and os.path.isdir(CLAUDE_DIR)
            or bool(shutil.which("claude")),
            "codex": os.path.isdir(os.path.dirname(CODEX_DIR)) or bool(shutil.which("codex"))
            or any(os.path.isdir(p) for p in CODEX_APPS)}
    return dict(_installed["apps"])
ALIVE_EVERY = 10.0       # with no Claude Code / Codex process: how often to look for one (nothing else is read)
POLL = 0.6               # seconds between looks at the files already followed
AWAY_SLOWER = 5.0        # nobody there (the display asleep, the screen locked): every look this many times less often
LOW_POWER_SLOWER = 2.0   # ... in Low Power Mode (a hook's news still pokes it at once; the display waking too)
SCAN = 4.0               # seconds between looks for new session files
FRESH = 20 * 60          # a file written within this long is followed
KEEP = 45 * 60           # a quiet session that just finished stays near the top this long
KEEP_IDLE = 8 * 3600     # ... and stays listed (idle) this long: the app you're in can still show it
RECENT_READ = 600_000    # bytes read from the end of an older (not fresh) file seen at launch
STALE = 12 * 60          # "working" with no new line for this long reads as idle (the process went away)
FIRST_READ = 3_000_000   # bytes read from the end of a file the first time it is seen
MAX_LINE = 8_000_000     # a longer line (a huge tool result) is skipped
MAX_GAP = 200_000_000    # nobody looked for this much new log (a sleeping Mac, an idle MCP server): only its end is read
CHUNK = 262_144          # a log is read this much at a time (never one 3 MB read + its split copy + the parsed lines)
MAX_STEPS = 24

CLAUDE_TOOLS = {
    "Read": "Read", "Edit": "Edit", "MultiEdit": "Edit", "Write": "Write", "NotebookEdit": "Edit",
    "Bash": "Run", "BashOutput": "Run", "KillShell": "Stop", "Grep": "Search", "Glob": "Find", "LS": "List",
    "WebFetch": "Fetch", "WebSearch": "Web", "Task": "Agent", "Agent": "Agent", "TodoWrite": "Plan",
    "AskUserQuestion": "Ask", "ExitPlanMode": "Plan", "Skill": "Skill", "ToolSearch": "Tools",
}


_EDITS = re.compile(rb'"name"\s*:\s*"(?:Write|Edit|MultiEdit|NotebookEdit)"')
_TOOL_ID = re.compile(rb'"tool_use_id"\s*:\s*"([^"]{1,100})"')


@dataclass
class Step:
    id: str
    verb: str                   # Read / Edit / Run / Search ... (shown)
    target: str                 # invoice.ts, npm test, "TODO" ...
    status: str = "run"         # run / ok / fail
    started: float = 0.0
    detail: dict | None = None  # what the detail card shows for this step (see _detail_* below)


@dataclass
class Session:
    key: str                    # "claude:<id>" / "codex:<id>"
    app: str                    # claude / codex
    id: str
    path: str = ""
    cwd: str = ""
    title: str = ""             # the session's own name when it has one
    where: str = ""             # cli / claude-desktop / vscode ... (which app or terminal runs it)
    state: str = "idle"         # thinking / working / waiting / asking / done / failed / idle
    since: float = 0.0          # when the state began
    updated: float = 0.0        # the last line's time (wall clock)
    prompt: str = ""            # what the user asked this turn
    summary: str = ""           # the agent's last words (its answer when done)
    steps: list = field(default_factory=list)
    turn_steps: int = 0         # steps taken this turn (steps keeps only the last MAX_STEPS)
    question: dict | None = None    # {"text", "options": [..]} while it asks the user something
    approval: dict | None = None    # {"id", "tool", "verb", "target", "detail", "always"} from the hook
    term: dict = field(default_factory=dict)     # term_program, bundle_id, tty ... (from the hook)
    edits: int = 0
    runs: int = 0
    turn_started: float = 0.0
    # Checks on its work (agent_tests.py; the "agent_checks" pref):
    tests: dict | None = None   # the last test run: agent_tests.verdict() + at, cmd, since (files changed after), tail
    tests_before: str = ""      # this turn's first test verdict before it changed anything (old failures aren't its)
    flags: list = field(default_factory=list)       # this turn's risky steps ("changed .env", "force-push" ...)
    files: dict = field(default_factory=dict)       # path -> time it changed it (this session, newest 80)
    turn_files: list = field(default_factory=list)  # paths it changed this turn
    fails: dict = field(default_factory=dict)       # command -> failed tries in a row this turn
    weakened: str = ""          # a test edited while failing: "removed an assertion in test_x.py" (a faked pass?)
    sent_back: int = 0          # times the fix loop sent it back this turn
    plan: tuple | None = None   # (done, total) of its to-do list
    plan_items: list = field(default_factory=list)  # [(status, text)]
    context: float | None = None    # its context window's fill, 0..1 (Codex's own count; Claude from its status line)
    context_tokens: int = 0     # tokens in its context at the last answer
    gap: bool = False           # part of this request's log was skipped (a gap): its files and tests are incomplete
    partial: bool = False       # the start of this request was not read (a long log): what it changed is unknown
    told_turn: float = -1.0     # turn_started of the turn whose "finished"/"failed" was already announced
    told_at: float = 0.0        # when (monotonic) - for turns with no known start

    @property
    def project(self) -> str:
        if self.app == "mint":
            from mint.ui import labels
            return labels.job_title(self.title, 60) if self.title else "Background job"
        name = os.path.basename(self.cwd.rstrip("/")) if self.cwd else ""
        return name or ("Claude Code" if self.app == "claude" else "Codex")

    @property
    def app_name(self) -> str:
        if self.app == "mint":
            return "Mint"
        return "Claude Code" if self.app == "claude" else "Codex"

    @property
    def busy(self) -> bool:
        return self.state in ("thinking", "working", "waiting", "asking")

    @property
    def current(self):
        return self.steps[-1] if self.steps else None


# --- the watcher ----------------------------------------------------------------------------------------

class _File:
    __slots__ = ("path", "app", "offset", "inode", "carry", "key", "mtime", "drop", "partial")

    def __init__(self, path, app):
        self.path, self.app = path, app
        self.offset, self.inode, self.carry, self.key, self.mtime = -1, 0, b"", "", 0.0
        self.drop = False                          # inside a line that was too long: skipped up to its end
        self.partial = False                       # read from the middle: the start of its request was not seen



def _agent_processes() -> bool:
    """A Claude Code (`claude`) or Codex (`codex`) process is running. True when it can't be told (no pgrep)."""
    import subprocess

    from mint.core import procs
    asked = procs.any_running("claude", "codex")      # the kernel, in this process: no pgrep to start every 10 s
    if asked is not None:
        return asked
    try:
        return subprocess.run(["pgrep", "-xq", "claude|codex"], timeout=3).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return True

class Watcher:
    def __init__(self, record_history: bool = True, max_line: int = MAX_LINE, record_replayed: bool = False) -> None:
        self.record_history = record_history    # finished requests go to agent_history (the MCP server's too)
        self.record_replayed = record_replayed  # ... also those only read from the log, long after (the MCP server
                                                # looks only when asked: a request is always old by then)
        self.max_line = max_line                # a longer line is skipped unread
        self._gen = 0                   # bumped by every change (_dirty = True): sessions() is cached against it
        self._snap: tuple = (None, [])
        self._lock = threading.RLock()
        self._sessions: dict[str, Session] = {}
        self._files: dict[str, _File] = {}
        self._change_fns: list = []
        self._event_fns: list = []
        self._thread = None
        self._dirty = False
        self._events: list = []
        self._last_scan = 0.0
        self._first_scan = True
        self._pruned: dict[str, tuple] = {}     # path -> (offset, inode, key) of a file let go while quiet
        self._seen_until: float | None = None   # step(): when the last look was (files written since are followed)
        self._wake = threading.Event()
        self._passed = threading.Event()            # set after each look (refresh() waits for one)

    # --- public -----------------------------------------------------------------------------------

    def start(self) -> None:
        with self._lock:
            if self._thread is not None:
                return
            self._thread = threading.Thread(target=self._run, name="mint-agent-watch", daemon=True)
            self._thread.start()
        try:
            from mint.core import powerstate
            powerstate.on_wake(self.poke)           # back at the Mac: the sessions looked at now, not in a while
        except Exception:
            pass

    @property
    def _dirty(self) -> bool:
        return self._dirty_flag

    @_dirty.setter
    def _dirty(self, value: bool) -> None:
        self._dirty_flag = value
        if value:
            self._gen += 1

    def on_change(self, fn) -> None:
        self._change_fns.append(fn)

    def on_event(self, fn) -> None:
        self._event_fns.append(fn)

    def sessions(self) -> list[Session]:
        """The sessions to show, best first: copies, made again only when something changed (or a second passed,
        for the time limits). The notch asks several times a frame; deep-copying every time cost ~4 ms a frame -
        14% of a core with Mint idle (6 Oct)."""
        now = time.time()
        key = (self._gen, int(now))
        with self._lock:
            if self._snap[0] == key:
                return [copy.copy(s) for s in self._snap[1]]
            items = [copy.deepcopy(s) for s in self._sessions.values()
                     if s.busy or s.approval or now - s.updated < KEEP_IDLE]
            rank = {"waiting": 0, "asking": 0, "failed": 2, "working": 1, "thinking": 1, "done": 3, "idle": 4}
            # (a session quiet for a while ranks as idle, whatever it said last)
            items.sort(key=lambda s: (0 if s.approval else rank.get(s.state, 5) if s.busy or now - s.updated < KEEP
                                      else 4, -s.updated))
            self._snap = (key, items)
            return [copy.copy(s) for s in items]

    def get(self, key: str) -> Session | None:
        with self._lock:
            s = self._sessions.get(key)
            return copy.deepcopy(s) if s is not None else None

    def poke(self) -> None:
        """Look again now (a hook said something happened) - past the away/Low Power slowdown, which is only for
        the idle loop."""
        self._alive_at, self._last_scan = -1e9, 0.0
        self._wake.set()

    def refresh(self, timeout: float = 3.0) -> None:
        """Look again now and wait for it (an answer about the sessions should be up to date). The watcher's own
        thread does the reading: reading the same files from two threads at once would mix up their places."""
        self.start()
        self._passed.clear()
        self._alive_at, self._last_scan = -1e9, 0.0     # a real look, whatever the slowdown (away, Low Power)
        self._wake.set()
        self._passed.wait(timeout)

    def step(self) -> None:
        """One look at the logs, now, on the calling thread: no watcher thread, no pgrep, no power-state hooks, no
        listeners (so nothing of AppKit is loaded). For the MCP server, which answers from the logs when a tool is
        called and does nothing in between (Dec 2026: its thread woke every 0.6-4 s all day, in every open Claude
        Code session). Only what was written since the last look is read."""
        now = time.time()
        self._last_scan = now
        self._scan(now)
        self._seen_until = now
        for f in list(self._files.values()):
            self._read(f)
        self._codex_titles()
        self._expire(now)
        self.release()

    def release(self) -> None:
        """Forget what only the notch needs (the copies of the sessions to show, the queued events)."""
        with self._lock:
            self._events = []
            self._dirty = False
            self._snap = (None, [])

    def put(self, session: Session, event: str = "") -> None:
        """A session Mint runs itself (a background job, background.py): shown like the others."""
        with self._lock:
            old = self._sessions.get(session.key)
            self._sessions[session.key] = session
            self._dirty = True
            if event and (old is None or old.state != session.state or event == "asking"):
                self._events.append((event, copy.deepcopy(session)))
        self.start()
        self.poke()

    # --- the thread -------------------------------------------------------------------------------

    def _agents_alive(self) -> bool:
        """Is a Claude Code or Codex process running? Asked of the system (pgrep, a few ms) at most every
        ALIVE_EVERY seconds. With none, the watcher reads no files at all (Dec 2026, battery: it scanned the
        session folders every 4 s, and every 0.6 s for a minute after any write, all day)."""
        now = time.monotonic()
        if now - getattr(self, "_alive_at", -1e9) >= ALIVE_EVERY * self._slower():
            self._alive_at = now
            self._alive = _agent_processes()
        return getattr(self, "_alive", True)

    def _run(self) -> None:
        while True:
            try:
                self._pass()
            except Exception:
                log.exception("agent watch pass failed")
            self._passed.set()
            self._wake.wait(self._poll_wait())
            self._wake.clear()

    def _slower(self) -> float:
        """How many times less often to look now: nobody there to see the notch, AWAY_SLOWER (an agent's news still
        reaches Telegram, a little later); Low Power Mode, LOW_POWER_SLOWER; else 1 (Dec 2026, battery)."""
        try:
            from mint.core import powerstate
            if powerstate.away():
                return AWAY_SLOWER
            return LOW_POWER_SLOWER if powerstate.low_power() else 1.0
        except Exception:
            return 1.0

    def _poll_wait(self) -> float:
        """Every POLL while an agent is writing (its words show at once); every SCAN (new files are only looked
        for that often anyway) while nothing is followed or nothing was written for a minute - a Mac left on
        with idle sessions otherwise wakes for this ~100 times a minute (battery, 12 Oct). All of it slower while
        nobody is there or in Low Power Mode (_slower)."""
        newest = max((f.mtime or 0.0 for f in self._files.values()), default=0.0)
        if time.time() - newest < 60:
            return POLL * self._slower()
        return (SCAN if getattr(self, "_alive", True) else ALIVE_EVERY) * self._slower()

    def _pass(self) -> None:
        now = time.time()
        alive = self._agents_alive()
        if not alive and not getattr(self, "_was_alive", True):
            # No agent process: no folder scans for new sessions. The files already followed are still looked at
            # (a stat each, read only if one grew): an agent under another name (a wrapper, a remote mount)
            # still shows, and finished sessions age out.
            for f in list(self._files.values()):
                self._read(f)
            self._expire(now)
            self._flush()
            return
        self._was_alive = alive                  # (the pass after the last one quits still reads its last lines)
        if now - self._last_scan > SCAN * self._slower():
            self._last_scan = now
            self._scan(now)
        for f in list(self._files.values()):
            self._read(f)
        self._codex_titles()
        self._expire(now)
        self._flush()

    def _scan(self, now: float) -> None:
        found = []
        if os.path.isdir(CLAUDE_DIR):
            found += [(p, "claude") for p in glob.glob(os.path.join(CLAUDE_DIR, "*", "*.jsonl"))]
        if os.path.isdir(CODEX_DIR):
            for days_ago in (0, 1):
                day = time.strftime("%Y/%m/%d", time.localtime(now - days_ago * 86400))
                found += [(p, "codex") for p in glob.glob(os.path.join(CODEX_DIR, day, "*.jsonl"))]
        for path, app in found:
            if path in self._files:
                continue
            rec = self._pruned.get(path)
            if rec is not None:                    # let go while quiet: followed again once it has grown
                if self._size(path) != rec[0]:
                    f = _File(path, app)
                    f.offset, f.inode, f.key, f.carry, f.drop = rec
                    self._files[path] = f
                    del self._pruned[path]
                continue
            try:
                mtime = os.path.getmtime(path)
            except OSError:
                continue
            since_look = self._seen_until is not None and mtime >= self._seen_until - 1    # (written, then quiet)
            if now - mtime < FRESH or (self._first_scan and now - mtime < KEEP_IDLE) or since_look:
                f = _File(path, app)
                if now - mtime >= FRESH:
                    f.carry = b"__recent__"                    # read only the end of it (see _read)
                self._files[path] = f
        self._first_scan = False
        for path, f in list(self._files.items()):
            try:
                mtime = os.path.getmtime(path)
            except OSError:
                del self._files[path]
                continue
            if now - mtime > FRESH and f.offset >= 0 and not self._busy_file(f) and self._size(path) <= f.offset:
                del self._files[path]          # (its session stays listed; a new line brings the file back)
                self._pruned[path] = (f.offset, f.inode, f.key, f.carry, f.drop)
                while len(self._pruned) > 2000:
                    del self._pruned[next(iter(self._pruned))]

    @staticmethod
    def _size(path: str) -> int:
        try:
            return os.path.getsize(path)
        except OSError:
            return 0

    def _busy_file(self, f: _File) -> bool:
        s = self._sessions.get(f.key)
        return bool(s is not None and (s.busy or s.approval))

    def _read(self, f: _File) -> None:
        try:
            st = os.stat(f.path)
        except OSError:
            return
        skip_first = False
        if f.offset < 0 or st.st_ino != f.inode or st.st_size < f.offset:
            f.inode = st.st_ino
            f.offset = max(0, st.st_size - (RECENT_READ if f.carry == b"__recent__" else FIRST_READ))
            f.carry, f.drop = b"", False
            skip_first = f.offset > 0
            f.partial = f.partial or skip_first
        elif st.st_size - f.offset > MAX_GAP:              # nobody looked for a very long while: the end is enough
            self._unknown(f)
            f.offset = st.st_size - FIRST_READ
            f.carry, f.drop = b"", False
            skip_first = f.partial = True
        end = st.st_size
        if end == f.offset:
            return
        f.mtime = st.st_mtime
        try:
            with open(f.path, "rb") as fh:
                fh.seek(f.offset)
                while f.offset < end:
                    data = fh.read(min(CHUNK, end - f.offset))     # a piece at a time: memory stays small
                    if not data:
                        break
                    f.offset += len(data)
                    skip_first = self._lines(f, data, skip_first)
        except OSError:
            return

    def _lines(self, f: _File, data: bytes, skip_first: bool) -> bool:
        """Read the whole lines in `data` (after what the last piece left unfinished). `skip_first`: we started
        mid-line, so the first line is dropped; returns whether that is still to come."""
        if f.drop:                                 # still inside a line that was too long
            cut = data.find(b"\n")
            seen = f.carry + (data if cut < 0 else data[:cut])      # (the end of the last piece: an id cut in two)
            self._oversize(f, seen)
            if cut < 0:
                f.carry = seen[-120:]
                return skip_first
            data, f.drop, f.carry = data[cut + 1:], False, b""
        data = f.carry + data
        lines = data.split(b"\n")
        f.carry = lines.pop()                      # an unfinished last line waits for the rest
        if len(f.carry) > self.max_line:
            self._oversize(f, f.carry)
            f.carry, f.drop = b"", True
        if skip_first:
            if not lines:
                f.carry = b""                      # (still the cut-off first line)
                return True
            lines.pop(0)                           # we started mid-line
            if f.app == "codex":
                lines.insert(0, _first_raw_line(f.path))   # its session_meta: the app and folder it runs in
        for raw in lines:
            if not raw.strip():
                continue
            if len(raw) > self.max_line:
                self._oversize(f, raw)
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            try:
                if f.app == "claude":
                    self._claude(f, d)
                else:
                    self._codex(f, d)
            except Exception:
                log.debug("could not read a line of %s", f.path, exc_info=True)
        return False

    def _unknown(self, f: _File) -> None:
        """Part of its log was skipped: what this request ran and changed is not known any more (an older pass must
        not stand in for the tests that came after it)."""
        s = self._sessions.get(f.key)
        if s is not None:
            s.tests, s.turn_files, s.flags, s.weakened, s.partial, s.gap = None, [], [], "", True, True
            self._dirty = True

    def _oversize(self, f: _File, raw: bytes) -> None:
        """A line too long to parse. When it is a test run's output, the run is "unclear" (the output was not read),
        never "running" for ever or an older pass that stands in for it."""
        if f.app != "claude":
            return
        m = _TOOL_ID.search(raw)
        s = self._sessions.get(f.key)
        if s is None:
            return
        t = s.tests
        if m:
            sid = m.group(1).decode("utf-8", "replace")
            if t and t.get("state") == "running" and t.get("step") == sid:
                s.tests = {**t, "state": "unclear", "cut": True, "line": "the test output was too large to read"}
                s.partial = True
                self._dirty = True
                return
            step = self._step(s, sid)
            if step is None or step.verb not in ("Edit", "Write"):
                return                                  # a big file, page or command output: nothing to doubt
        elif not _EDITS.search(raw[:20000] if len(raw) > 20000 else raw):
            s.partial = True                            # (a huge ask, or text: where a request begins may be lost)
            self._dirty = True
            return
        if t and t.get("state") in ("passed", "failed"):       # a change too large to read: the pass may be for
            s.tests = {**t, "state": "unclear", "cut": True,   # older code
                       "line": "part of the log was too large to read"}
        s.partial = True
        self._dirty = True

    def _codex_titles(self) -> None:
        """Codex keeps its threads' names in ~/.codex/session_index.jsonl (the end of it is enough)."""
        path = os.path.join(os.path.dirname(CODEX_DIR), "session_index.jsonl")
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return
        if mtime == getattr(self, "_titles_mtime", 0):
            return
        self._titles_mtime = mtime
        try:
            with open(path, "rb") as fh:
                fh.seek(max(0, os.path.getsize(path) - 200_000))
                rows = fh.read().split(b"\n")[1:]
        except OSError:
            return
        with self._lock:
            for raw in rows:
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                s = self._sessions.get(f"codex:{d.get('id')}")
                if s is not None and d.get("thread_name") and s.title != d["thread_name"]:
                    s.title = _clip(d["thread_name"], 60)
                    self._dirty = True

    def _expire(self, now: float) -> None:
        with self._lock:
            for key, s in list(self._sessions.items()):
                quiet = now - s.updated
                if s.app == "mint":
                    if not s.busy and quiet > KEEP:          # a finished job leaves the list after a while
                        del self._sessions[key]
                        self._dirty = True
                    continue
                if s.state in ("thinking", "working") and quiet > STALE and not s.approval:
                    self._set_state(s, "idle", now)
                if quiet > KEEP_IDLE and not s.busy and not s.approval:
                    del self._sessions[key]
                    self._dirty = True

    def _flush(self) -> None:
        if not self._dirty and not self._events:
            return
        events, self._events = self._events, []
        self._dirty = False
        try:
            from PyObjCTools import AppHelper
        except Exception:
            return

        def deliver():
            for kind, session in events:
                for fn in list(self._event_fns):
                    try:
                        fn(kind, session)
                    except Exception:
                        log.exception("agent event listener failed")
            for fn in list(self._change_fns):
                try:
                    fn()
                except Exception:
                    log.exception("agent change listener failed")
        AppHelper.callAfter(deliver)

    # --- shared bookkeeping -----------------------------------------------------------------------

    def _session(self, f: _File, app: str, sid: str) -> Session:
        key = f"{app}:{sid}"
        s = self._sessions.get(key)
        if s is None:
            s = Session(key=key, app=app, id=sid, path=f.path, partial=f.partial)
            self._sessions[key] = s
        f.key = key
        return s

    @staticmethod
    def _already_told(s: Session) -> bool:
        """Was this turn's end already announced? The log's end_turn, the Stop hook and an idle prompt each say "done",
        and a trailing line of the same turn goes done -> thinking -> done again: one session sent four "is done"
        notices in a row. One per session and turn (a turn with no known start: one per 30 s)."""
        if s.told_turn < 0:
            return False
        if s.turn_started:
            return s.told_turn == s.turn_started
        return time.monotonic() - s.told_at < 30.0

    def _set_state(self, s: Session, state: str, when: float) -> None:
        if s.state == state:
            return
        old = s.state
        s.state, s.since = state, when
        self._dirty = True
        live = time.time() - when < 30          # only fresh changes animate (not the history read at start)
        if not live:
            if self.record_replayed and s.turn_started and not s.gap:          # (a request read from its middle
                self._record(s, state, when)                                   # would be a second, empty record)
            return
        if state in ("thinking", "working") and old in ("idle", "done", "failed"):
            if not (old in ("done", "failed") and self._already_told(s)):    # (a trailing line of a finished turn)
                self._events.append(("started", copy.deepcopy(s)))
        elif state in ("done", "failed"):
            if not self._already_told(s):
                s.told_turn, s.told_at = s.turn_started, time.monotonic()
                self._events.append(({"done": "finished"}.get(state, state), copy.deepcopy(s)))
        elif state in ("waiting", "asking"):
            self._events.append((state, copy.deepcopy(s)))
        self._record(s, state, when)

    def _record(self, s: Session, state: str, when: float) -> None:
        if (state in ("done", "failed") and s.app != "mint" and (s.turn_steps or s.prompt) and self.record_history
                and (s.turn_started or not s.partial) and not s.gap):    # (a request read from its middle would
            #                                                           be an empty record; one skipped line is fine)
            try:
                from mint.tools import agent_history
                agent_history.record(s, when)
            except Exception:
                log.debug("agent history not saved", exc_info=True)

    def _add_step(self, s: Session, step: Step) -> None:
        if not step.target:
            step.target = {"Run": "a command", "Edit": "a file", "Read": "a file", "Write": "a file"}.get(step.verb, "")
        for old in s.steps:
            if old.id == step.id and step.id:
                return
        s.steps.append(step)
        s.turn_steps += 1
        if len(s.steps) > MAX_STEPS:
            del s.steps[0]
        if step.verb in ("Edit", "Write"):
            s.edits += 1
        elif step.verb == "Run":
            s.runs += 1
        self._dirty = True

    def _step(self, s: Session, sid: str):
        for step in reversed(s.steps):
            if step.id == sid:
                return step
        return None

    def _new_turn(self, s: Session, prompt: str, when: float) -> None:
        s.prompt = _clip(_user_words(prompt), 400)
        s.partial = s.gap = False
        s.summary = ""
        s.question = None
        s.turn_steps = 0
        s.turn_started = when
        s.steps = [st for st in s.steps if st.status == "run"]    # (none, normally)
        s.flags, s.turn_files, s.fails, s.tests_before, s.weakened, s.sent_back = [], [], {}, "", "", 0
        if s.tests and s.tests.get("state") == "running":
            s.tests = {**s.tests, "state": s.tests.get("prev") or "unclear",
                       "line": s.tests.get("prev_line") or "the last test run didn't finish"}
        self._set_state(s, "thinking", when)

    # --- Claude Code ------------------------------------------------------------------------------

    def _claude(self, f: _File, d: dict) -> None:
        sid = d.get("sessionId") or os.path.splitext(os.path.basename(f.path))[0]
        kind = d.get("type")
        with self._lock:
            s = self._session(f, "claude", sid)
            if kind in ("custom-title", "agent-name"):
                title = d.get("customTitle") or d.get("agentName") or ""
                if title and title != s.title:
                    s.title = _clip(title, 60)
                    self._dirty = True
                return
            if kind == "last-prompt" and not s.prompt:
                s.prompt = _clip(d.get("lastPrompt") or "", 400)
                return
            if kind not in ("user", "assistant", "system"):
                return
            when = _when(d.get("timestamp"))
            if when:
                s.updated = max(s.updated, when)
            if d.get("cwd"):
                s.cwd = d["cwd"]
            if d.get("entrypoint"):
                s.where = d["entrypoint"]
            if d.get("isSidechain"):
                if s.state not in ("waiting", "asking") and when:
                    self._set_state(s, "working", when)   # a sub-agent working for it
                return
            message = d.get("message") or {}
            if kind == "assistant":
                self._claude_assistant(s, message, when or time.time(), api_error=bool(d.get("isApiErrorMessage")))
            elif kind == "user":
                self._claude_user(s, d, message, when or time.time())
            elif kind == "system" and d.get("subtype") != "api_error" and \
                    "error" in str(d.get("subtype") or d.get("level") or "").lower():    # (api_error: it retries)
                s.summary = _clip(str(d.get("content") or "Something went wrong."), 300)
                self._set_state(s, "failed", when or time.time())

    def _claude_assistant(self, s: Session, message: dict, when: float, api_error: bool = False) -> None:
        content = message.get("content") or []
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        tools = False
        for block in content:
            t = block.get("type")
            if t == "tool_use":
                tools = True
                self._claude_tool(s, block, when)
            elif t == "text" and (block.get("text") or "").strip():
                s.summary = _clip(block["text"].strip(), 600)
                self._dirty = True
        usage = message.get("usage") or {}
        if usage:
            s.context_tokens = sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens",
                                                                    "cache_creation_input_tokens"))
            s.context = _claude_context(s)
        stop = message.get("stop_reason")
        if stop in ("end_turn", "stop_sequence", "max_tokens") and not tools:
            pending = [st for st in s.steps if st.status == "run"]
            for st in pending:
                st.status = "ok"
            s.question = None
            s.approval = None
            self._set_state(s, "failed" if api_error else "done", when)     # (out of retries, or signed out)
        elif tools or stop == "tool_use":
            if s.state not in ("waiting", "asking"):
                self._set_state(s, "working", when)
        elif s.state in ("idle", "done", "failed"):
            self._set_state(s, "thinking", when)

    def _claude_tool(self, s: Session, block: dict, when: float) -> None:
        name = block.get("name") or "Tool"
        args = block.get("input") or {}
        verb, target = _claude_label(name, args)
        step = Step(id=block.get("id") or "", verb=verb, target=target, started=when,
                    detail=_claude_detail_before(name, args))
        self._add_step(s, step)
        if name == "TodoWrite":
            _set_plan(s, [(t.get("status") or "", t.get("content") or "") for t in (args.get("todos") or [])
                          if isinstance(t, dict)])
        elif name == "Bash":
            _run_started(s, str(args.get("command") or ""), when, step.id)
        if name == "AskUserQuestion":
            qs = args.get("questions") or []
            q = qs[0] if qs and isinstance(qs[0], dict) else {}
            s.question = {"text": _clip(q.get("question") or "Claude has a question.", 240),
                          "options": [_clip(o.get("label") or "", 40) for o in (q.get("options") or [])
                                      if isinstance(o, dict)][:4],
                          "step": step.id}
            self._set_state(s, "asking", when)
        elif name == "ExitPlanMode":
            s.question = {"text": "Claude has a plan ready for you to approve.", "options": [], "step": step.id,
                          "plan": _clip(str(args.get("plan") or ""), 1200)}
            self._set_state(s, "asking", when)

    def _claude_user(self, s: Session, d: dict, message: dict, when: float) -> None:
        content = message.get("content")
        if isinstance(content, str):
            self._claude_prompt(s, d, content, when)
            return
        for block in content or []:
            t = block.get("type")
            if t == "tool_result":
                step = self._step(s, block.get("tool_use_id") or "")
                if step is None:
                    continue
                failed = bool(block.get("is_error"))
                step.status = "fail" if failed else "ok"
                result = d.get("toolUseResult")
                before = step.detail or {}
                step.detail = _claude_detail_after(step, result, block, failed) or step.detail
                try:
                    _claude_checks(self, s, step, before, result, block, failed, when)
                except Exception:
                    log.debug("agent checks failed", exc_info=True)
                if s.question and s.question.get("step") == step.id:
                    s.question = None
                if s.approval and s.approval.get("tool_use_id") in (step.id, None):
                    s.approval = None
                self._dirty = True
                if s.state in ("waiting", "asking") and not s.question and not s.approval:
                    self._set_state(s, "working", when)
            elif t == "text":
                self._claude_prompt(s, d, block.get("text") or "", when)

    def _claude_prompt(self, s: Session, d: dict, text: str, when: float) -> None:
        text = text.strip()
        if not text or d.get("isMeta") or d.get("isCompactSummary"):
            return
        if text.startswith("[Request interrupted"):
            for st in s.steps:
                if st.status == "run":
                    st.status = "stop"
            s.question = s.approval = None
            s.summary = "Stopped."
            self._set_state(s, "idle", when)
            return
        if text.startswith("<") and re.match(r"<(command-|local-command|bash-|system-reminder|task-notification)",
                                               text):
            return
        self._new_turn(s, text, when)

    # --- Codex ------------------------------------------------------------------------------------

    def _codex(self, f: _File, d: dict) -> None:
        kind = d.get("type")
        p = d.get("payload") or {}
        when = _when(d.get("timestamp")) or time.time()
        with self._lock:
            sid = f.key.split(":", 1)[1] if f.key else ""
            if kind == "session_meta":
                sid = p.get("id") or p.get("session_id") or sid
            if not sid:
                m = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", f.path)
                sid = m.group(1) if m else os.path.basename(f.path)
            s = self._session(f, "codex", sid)
            s.updated = max(s.updated, when)
            if kind == "session_meta":
                s.cwd = p.get("cwd") or s.cwd
                s.where = p.get("originator") or p.get("source") or s.where
                return
            if kind == "turn_context":
                s.cwd = p.get("cwd") or s.cwd
                return
            t = p.get("type")
            if kind == "event_msg":
                if t == "task_started":
                    if s.state not in ("thinking", "working"):
                        self._new_turn(s, s.prompt, when)
                elif t == "user_message":
                    self._new_turn(s, str(p.get("message") or ""), when)
                elif t == "agent_message":
                    s.summary = _clip(str(p.get("message") or ""), 600)
                    self._dirty = True
                elif t == "task_complete":
                    for st in s.steps:
                        if st.status == "run":
                            st.status = "ok"
                    if p.get("last_agent_message"):
                        s.summary = _clip(str(p["last_agent_message"]), 600)
                    s.approval = s.question = None
                    self._set_state(s, "done", when)
                elif t == "turn_aborted":
                    for st in s.steps:
                        if st.status == "run":
                            st.status = "stop"
                    s.summary = "Stopped."
                    self._set_state(s, "idle", when)
                elif t in ("exec_approval_request", "apply_patch_approval_request", "request_user_input"):
                    cmd = p.get("command")
                    target = _clip(" ".join(cmd) if isinstance(cmd, list) else str(cmd or p.get("reason") or ""), 80)
                    s.question = {"text": "Codex is waiting for your approval" + (f": {target}" if target else "."),
                                  "options": [], "step": p.get("call_id") or ""}
                    self._set_state(s, "asking", when)
                elif t == "error":
                    s.summary = _clip(str(p.get("message") or "Something went wrong."), 300)
                    self._set_state(s, "failed", when)
                elif t == "item_completed":
                    self._codex_item(s, p.get("item") or {}, when)
                elif t == "token_count":
                    _codex_tokens(s, p, when)
                elif t == "patch_apply_end" and p.get("success", True):
                    try:
                        for path, ch in (p.get("changes") or {}).items():
                            lines = _diff_from_unified(path, (ch or {}).get("unified_diff") or "", cap=False)["lines"]
                            _edited(self, s, path, lines, when, deleted=(ch or {}).get("type") == "delete")
                    except Exception:
                        log.debug("agent checks failed", exc_info=True)
            elif kind == "response_item":
                if t in ("function_call", "custom_tool_call", "local_shell_call"):
                    self._codex_call(s, p, when)
                elif t in ("function_call_output", "custom_tool_call_output"):
                    step = self._step(s, p.get("call_id") or "")
                    if step is not None and step.status == "run":
                        text = _codex_text(p.get("output"))
                        code, out = _codex_exit(text)
                        if code is not None:
                            step.status = "ok" if code == 0 else "fail"
                        else:
                            step.status = "fail" if re.search(r"(?i)\b(error|failed|exit code [1-9])", text[:200]) \
                                and "Script completed" not in text[:60] else "ok"
                        if step.detail and step.detail.get("kind") == "bash" and text:
                            step.detail["out"] = _tail_lines(out if code is not None else text, 6)
                        try:
                            _codex_output(self, s, step, text, when)
                        except Exception:
                            log.debug("agent checks failed", exc_info=True)
                        self._dirty = True
                elif t == "message" and p.get("role") == "assistant":
                    text = _codex_text(p.get("content"))
                    if text.strip():
                        s.summary = _clip(text.strip(), 600)
                        self._dirty = True

    def _codex_call(self, s: Session, p: dict, when: float) -> None:
        name = p.get("name") or "tool"
        raw = p.get("arguments") if p.get("arguments") is not None else p.get("input")
        args = raw
        if isinstance(raw, str):
            try:
                args = json.loads(raw)
            except ValueError:
                args = raw
        verb, target, detail = _codex_label(name, args)
        self._add_step(s, Step(id=p.get("call_id") or p.get("id") or "", verb=verb, target=target,
                               started=when, detail=detail))
        if name == "update_plan" and isinstance(args, dict):
            _set_plan(s, [(x.get("status") or "", x.get("step") or "") for x in (args.get("plan") or [])
                          if isinstance(x, dict)])
        elif verb == "Run" and detail and detail.get("cmd"):
            _run_started(s, detail["cmd"], when, p.get("call_id") or p.get("id") or "")
        if s.state not in ("waiting", "asking"):
            self._set_state(s, "working", when)

    def _codex_item(self, s: Session, item: dict, when: float) -> None:
        t = item.get("type")
        if t == "UserMessage":
            text = _codex_text(item.get("content"))
            words = _clip(_user_words(text), 400)
            if words and words != s.prompt:
                s.prompt = words
                self._dirty = True
            return
        if t == "AgentMessage":
            text = _codex_text(item.get("content"))
            if text.strip():
                s.summary = _clip(text.strip(), 600)
                self._dirty = True
            return
        ident = item.get("id") or ""
        if t == "CommandExecution":
            cmd = item.get("command")
            if isinstance(cmd, list):
                cmd = cmd[-1] if len(cmd) >= 3 and cmd[1] in ("-lc", "-c") else " ".join(cmd)
            code = str(item.get("exit_code"))
            ok = code in ("0", "None") and item.get("status") != "failed"
            stopped = code in ("-1", "130", "137", "143", "-9", "-15")     # a server or watcher that was stopped
            detail = {"kind": "bash", "cmd": _clip(str(cmd or ""), 300), "ok": ok, "stopped": stopped,
                      "out": _tail_lines(str(item.get("aggregated_output") or item.get("stdout") or ""), 6)}
            verb, target = "Run", _clip(_first_line(str(cmd or "")), 70)
        elif t == "FileChange":
            changes = item.get("changes") or {}
            path = next(iter(changes), "")
            ch = changes.get(path) or {}
            detail = _diff_from_unified(path, ch.get("unified_diff") or "") if ch.get("unified_diff") else \
                _detail_code(path, ch.get("content") or "", 1, added=True)
            verb = {"add": "Write", "delete": "Delete"}.get(ch.get("type"), "Edit")
            target = os.path.basename(path) + (f" +{len(changes) - 1}" if len(changes) > 1 else "")
            ok = item.get("status") != "failed"
        elif t == "McpToolCall":
            args = item.get("arguments") or {}
            title = args.get("title") if isinstance(args, dict) else ""
            verb, target = _pretty_tool(item.get("tool") or "tool"), _clip(title or item.get("server") or "", 70)
            detail = {"kind": "text", "text": _clip(title or json.dumps(args)[:300], 300)}
            ok = item.get("status") != "failed"
        elif t == "Extension" and item.get("kind") == "web.search":
            verb, target = "Web", _clip(item.get("query") or "", 70)
            detail = {"kind": "search", "query": target, "hits": []}
            ok = True
        else:
            return
        step = self._step(s, ident)
        if step is None:
            step = Step(id=ident, verb=verb, target=target, started=when, detail=detail)
            self._add_step(s, step)
        step.status = "ok" if ok else "stop" if (detail or {}).get("stopped") else "fail"
        step.verb, step.target, step.detail = verb, target or step.target, detail or step.detail
        try:
            if t == "CommandExecution":
                code = item.get("exit_code")
                _run_done(self, s, step, str(cmd or ""), str(item.get("aggregated_output") or item.get("stdout") or ""),
                          int(code) if isinstance(code, int) else None, bool(detail.get("stopped")), when)
            elif t == "FileChange" and ok:
                for path, ch in (item.get("changes") or {}).items():
                    lines = _diff_from_unified(path, (ch or {}).get("unified_diff") or "", cap=False)["lines"]
                    _edited(self, s, path, lines, when, deleted=(ch or {}).get("type") == "delete")
        except Exception:
            log.debug("agent checks failed", exc_info=True)
        self._dirty = True

    # --- hooks (agent_hooks.py) -------------------------------------------------------------------

    def ingest_hook(self, payload: dict) -> None:
        """A Claude Code hook event (agent_hooks): instant state, the terminal it runs in, approvals."""
        event = payload.get("hook_event_name") or ""
        sid = payload.get("session_id") or ""
        if not sid:
            return
        now = time.time()
        with self._lock:
            key = f"claude:{sid}"
            s = self._sessions.get(key)
            if s is None:
                s = Session(key=key, app="claude", id=sid, path=payload.get("transcript_path") or "")
                self._sessions[key] = s
            s.updated = now
            if payload.get("cwd"):
                s.cwd = payload["cwd"]
            term = {k: payload.get(k) for k in ("term_program", "bundle_id", "tty", "iterm_session_id",
                                                "term_session_id", "pid") if payload.get(k)}
            if term:
                s.term.update(term)
            path = payload.get("transcript_path")
            if path and path not in self._files and os.path.exists(path):
                self._files[path] = _File(path, "claude")
            if event == "UserPromptSubmit":
                self._new_turn(s, str(payload.get("prompt") or ""), now)
            elif event == "PermissionRequest":
                tool = payload.get("tool_name") or "Tool"
                args = payload.get("tool_input") or {}
                verb, target = _claude_label(tool, args)
                s.approval = {"id": payload.get("_mint_id") or "", "tool": tool, "verb": verb, "target": target,
                              "detail": _claude_detail_before(tool, args),
                              "always": bool(payload.get("permission_suggestions")),
                              "tool_use_id": payload.get("tool_use_id")}
                self._dirty = True
                if tool == "AskUserQuestion":            # a question: answerable from the notch (agent_hooks.answer)
                    qs = args.get("questions") or []
                    q = qs[0] if qs and isinstance(qs[0], dict) else {}
                    s.question = {"text": _clip(q.get("question") or "Claude has a question.", 240),
                                  "options": [_clip(o.get("label") or "", 40) for o in (q.get("options") or [])
                                              if isinstance(o, dict)][:4], "step": payload.get("tool_use_id") or ""}
                    if s.state != "asking":
                        self._set_state(s, "asking", now)
                elif s.state == "waiting":
                    self._events.append(("waiting", copy.deepcopy(s)))   # a second request while waiting
                else:
                    self._set_state(s, "waiting", now)
            elif event == "Notification":
                text = str(payload.get("message") or "")
                ntype = str(payload.get("notification_type") or "")
                if "permission" in (ntype + text).lower() and not s.approval:
                    s.question = {"text": _clip(text or "Claude needs your permission.", 200), "options": [],
                                  "step": ""}
                    self._set_state(s, "asking", now)
                elif ntype == "idle_prompt" or "waiting for your input" in text.lower():
                    if s.state not in ("done", "idle"):
                        self._set_state(s, "done", now)
            elif event == "Stop":
                s.approval = s.question = None
                last = payload.get("last_assistant_message")
                if isinstance(last, str) and last.strip():
                    s.summary = _clip(last.strip(), 600)
                for st in s.steps:
                    if st.status == "run":
                        st.status = "ok"
                self._set_state(s, "done", now)
            elif event == "SessionEnd":
                s.approval = s.question = None
                if s.busy:
                    self._set_state(s, "idle", now)
            elif event == "SessionStart":
                self._dirty = True
        self._wake.set()

    def approval_closed(self, session_key: str, approval_id: str, decision: str) -> None:
        """agent_hooks answered (or gave up on) an approval."""
        with self._lock:
            s = self._sessions.get(session_key)
            if s is None or not s.approval or s.approval.get("id") != approval_id:
                return
            asked = s.approval.get("tool") == "AskUserQuestion"
            s.approval = None
            if asked and decision:
                s.question = None                    # answered (or turned down) from the notch
            if s.state == "waiting" or asked and decision and s.state == "asking":
                self._set_state(s, "working" if decision in ("allow", "always", "answer") else "thinking", time.time())
            self._dirty = True
        self._wake.set()


# --- checks on the work (agent_tests.py) --------------------------------------------------------------------
# What a test run really said, risky steps, files two agents changed, retries, its plan, context and usage limits.
# Read from the same logs; shown and spoken, never acted on by Mint itself (the fix loop is agent_checks + hooks).

CONFLICT = 10 * 60           # another session changed the same file this recently: worth a flag
DOCS = (".md", ".mdx", ".txt", ".rst", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".pdf", ".csv")
SUPPORT = os.path.expanduser("~/Library/Application Support/Mint")
CLAUDE_LIMITS = (os.path.join(SUPPORT, "claude-limits.json"),           # Mint's status line (agent_hooks)
                 os.path.expanduser("~/.dotpals/claude-limits.json"))   # or dotpals', when that's installed
LIMITS: dict = {}            # "codex" -> {"5h", "5h_resets", "week", "week_resets", "at"} (percent used, epoch s)
_claude_file = {"mtime": 0.0, "data": {}}


def _checks() -> bool:
    try:
        from mint.core import prefs
        value = prefs.get("agent_checks")
        return True if value is None else bool(value)
    except Exception:
        return True


def _flag(s: Session, text: str) -> None:
    if text and text not in s.flags:
        s.flags.append(_clip(text, 120))
        del s.flags[:-8]


def _norm(cmd: str) -> str:
    cmd = re.sub(r"\s+", " ", str(cmd or "")).strip()
    return re.sub(r"\s*(2>&1|\|\s*(tail|head|grep|less|cat|tee)\b.*)$", "", cmd)


def _ago(seconds: float) -> str:
    minutes = int(seconds // 60)
    return "just now" if minutes < 1 else f"{minutes} min ago"


def _set_plan(s: Session, items: list) -> None:
    s.plan_items = [(str(st), _clip(text, 120)) for st, text in items if str(text).strip()][:20]
    done = sum(1 for st, _ in s.plan_items if st == "completed")
    s.plan = (done, len(s.plan_items)) if s.plan_items else None


def _run_started(s: Session, cmd: str, when: float, step_id: str = "") -> None:
    if not cmd or not _checks():
        return
    from mint.tools import agent_tests
    if agent_tests.is_test(cmd):
        prev = s.tests or {}
        s.tests = {**prev, "state": "running", "line": "running the tests", "cmd": _clip(_first_line(cmd), 160),
                   "started": when, "step": step_id,
                   "prev": prev.get("prev", "") if prev.get("state") == "running" else prev.get("state", ""),
                   "prev_line": prev.get("prev_line", "") if prev.get("state") == "running" else prev.get("line", "")}


def _run_unread(s: Session, step: Step, why: str) -> None:
    """A test run whose result never comes to the log (sent to the background, stopped, refused): back to what the
    tests said before, not "running" forever."""
    t = s.tests
    if t and t.get("state") == "running" and t.get("step") == step.id:
        s.tests = {**t, "state": t.get("prev") or "unclear", "line": t.get("prev_line") or why}


def _run_done(w, s: Session, step: Step, cmd: str, out: str, code, interrupted: bool, when: float) -> None:
    if not _checks() or (step.detail or {}).get("checked"):
        return
    if step.detail is not None:
        step.detail["checked"] = True           # (Codex can report one command twice)
    from mint.tools import agent_tests
    flag = agent_tests.risk("Run", step.target, cmd=cmd)
    if flag:
        _flag(s, flag)
    key = _norm(cmd)
    tries = 0
    if code not in (0, None) and not interrupted:
        s.fails[key] = s.fails.get(key, 0) + 1
        if s.fails[key] == 3:
            _flag(s, f"{_clip(_first_line(cmd), 50)} failed 3 times")
    elif code == 0 and s.fails.get(key):
        tries = s.fails.pop(key) + 1
        if step.detail is not None:
            step.detail["note"] = f"fixed on try {tries}"
    started = (s.tests or {}).get("state") == "running" and (s.tests or {}).get("step") == step.id
    if not started and not agent_tests.is_test(cmd):
        return                                  # (a long command's card shows it clipped: the start knew better)
    v = agent_tests.verdict(cmd, out, code, interrupted)
    if tries and v.get("state") == "passed":
        v["line"] = f"{v.get('line') or 'passed'}, after {tries - 1} failed run{'s' if tries > 2 else ''}"
    v.update(at=when, cmd=_clip(_first_line(cmd), 160), since=[], tail=_tail_lines(out, 25),
             cut=agent_tests.piped(cmd))
    if not s.turn_files and not s.tests_before:
        s.tests_before = v.get("state", "")
    s.tests = v
    w._dirty = True


def _edited(w, s: Session, path: str, lines: list, when: float, deleted: bool = False) -> None:
    if not path or not _checks():
        return
    from mint.tools import agent_tests
    if not os.path.isabs(path) and s.cwd:
        path = os.path.normpath(os.path.join(s.cwd, path))
    name = os.path.basename(path)
    s.files[path] = when
    if len(s.files) > 80:
        del s.files[min(s.files, key=s.files.get)]
    if path not in s.turn_files:
        s.turn_files.append(path)
    flag = agent_tests.risk("Delete" if deleted else "Edit", name, path=path)
    if flag:
        _flag(s, flag)
    t = s.tests
    failing = bool(t) and (t.get("state") == "failed" or (t.get("state") == "running" and t.get("prev") == "failed"))
    code = not name.lower().endswith(DOCS)          # notes and images don't make the tests out of date
    if code and t and t.get("state") != "running" and float(t.get("at") or 0) <= when and \
            name not in t.setdefault("since", []):
        t["since"] = (t["since"] + [name])[-6:]
    if agent_tests.is_test_file(path):
        why = agent_tests.weakened(lines, path) if failing else ""
        if why:
            s.weakened = f"{why} in {name}"
            _flag(s, f"{why} in {name} while the tests were failing")
        elif s.weakened.endswith(f" in {name}") and agent_tests.weakened(
                [({"+": "-", "-": "+"}.get(sign, sign), n, text) for sign, n, text in lines], path):
            s.weakened = ""                     # it put the test back (the skip it added is gone again)
            s.flags = [f for f in s.flags if not f.endswith(f" in {name} while the tests were failing")]
    for other in w._sessions.values():
        if other is s or other.app == "mint":
            continue
        at = other.files.get(path)
        if at and 0 <= when - at < CONFLICT and (other.busy or other.approval):   # (a finished one isn't "another agent")
            _flag(s, f"{other.app_name} ({other.project}) also changed {name} {_ago(when - at)}")
            break
    w._dirty = True


def _patch_lines(result) -> list:
    """Every line of a Claude Edit / Write result (not just the 14 the card shows)."""
    if not isinstance(result, dict):
        return []
    lines = []
    for hunk in result.get("structuredPatch") or []:
        n = int(hunk.get("newStart") or 1)
        for raw in hunk.get("lines") or []:
            sign = raw[:1] if raw[:1] in "+- " else " "
            lines.append((sign, n, raw[1:] if raw[:1] in "+- " else raw))
            if sign != "-":
                n += 1
    if not lines and result.get("type") == "create" and result.get("content"):
        lines = [("+", i, x) for i, x in enumerate(str(result["content"]).splitlines()[:400], 1)]
    return lines


def _claude_checks(w, s: Session, step: Step, before: dict, result, block: dict, failed: bool, when: float) -> None:
    if not _checks():
        return
    if step.verb == "Run":
        text = _codex_text(block.get("content"))
        if text.startswith("Command running in background") or (
                isinstance(result, dict) and (result.get("backgroundTaskId") or result.get("backgroundedByUser"))):
            _run_unread(s, step, "the tests run in the background")
            return
        m = re.match(r"(?:Error: )?Exit code (-?\d+)", text)
        if failed and not m:
            _run_unread(s, step, "the test run didn't finish")
            return                              # it never ran (denied, timed out): nothing to judge
        out, interrupted = "", False
        if isinstance(result, dict):
            out = (result.get("stdout") or "") + ("\n" + result["stderr"] if result.get("stderr") else "")
            interrupted = bool(result.get("interrupted"))
        _run_done(w, s, step, str(before.get("cmd") or step.target), out or text,
                  int(m.group(1)) if m else 0, interrupted, when)
    elif step.verb in ("Edit", "Write") and not failed and before.get("path"):
        _edited(w, s, str(before["path"]), _patch_lines(result) or list(before.get("lines") or []), when)


def _codex_exit(text: str):
    """(exit code or None, output) from a Codex tool output: JSON with metadata, or "Exit code: N ... Output:"."""
    text = str(text or "")
    if text[:1] == "{":
        try:
            d = json.loads(text)
            meta = d.get("metadata") or {}
            code = meta.get("exit_code")
            return (int(code) if isinstance(code, int) else None), str(d.get("output") or "")
        except (ValueError, AttributeError):
            pass
    m = re.search(r"(?:Process exited with code|Exit code:?)\s*(-?\d+)", text[:400])
    out = text.split("Output:\n", 1)[1] if "Output:\n" in text else text
    if not m and out.lstrip()[:1] == "{":           # newer Codex: {"exit_code": 1, "output": "..."} after "Output:"
        try:
            d = json.loads(out.strip())
            if isinstance(d, dict) and ("exit_code" in d or "output" in d):
                code = d.get("exit_code")
                return (int(code) if isinstance(code, int) else None), str(d.get("output") or "")
        except ValueError:
            pass
    return (int(m.group(1)) if m else None), out


def _codex_output(w, s: Session, step: Step, text: str, when: float) -> None:
    if step.verb == "Run":
        code, out = _codex_exit(text)
        _run_done(w, s, step, str((step.detail or {}).get("cmd") or step.target), out, code, False, when)
    elif step.verb == "Edit" and step.status == "ok" and (step.detail or {}).get("path"):
        _edited(w, s, step.detail["path"], step.detail.get("lines") or [], when)


def _codex_tokens(s: Session, p: dict, when: float) -> None:
    info = p.get("info") or {}
    last = info.get("last_token_usage") or {}
    window = info.get("model_context_window")
    if last and window:
        s.context_tokens = int(last.get("input_tokens") or 0)
        s.context = max(0.0, min(1.0, s.context_tokens / float(window)))
    rl = p.get("rate_limits") or {}
    if rl and when >= (LIMITS.get("codex") or {}).get("at", 0):
        LIMITS["codex"] = _limit_pair(rl.get("primary"), rl.get("secondary"), "used_percent", when)


def _limit_pair(five, week, used_key: str, when: float) -> dict:
    out = {"at": when}
    for name, w in (("5h", five), ("week", week)):
        if isinstance(w, dict) and isinstance(w.get(used_key), (int, float)):
            resets = w.get("resets_at")
            resets = float(resets) / (1000 if resets and resets > 1e12 else 1) if isinstance(resets, (int, float)) \
                else 0.0
            if resets and resets < time.time():
                continue                 # that window has started over since: how much of the new one is used isn't known
            out[name], out[name + "_resets"] = float(w[used_key]), resets
    return out


def _claude_saved() -> dict:
    """What a Claude Code status line saved (Mint's, or dotpals'): usage limits and context window sizes."""
    best, mtime = None, 0.0
    for path in CLAUDE_LIMITS:
        try:
            m = os.path.getmtime(path)
        except OSError:
            continue
        if m > mtime:
            best, mtime = path, m
    if best is None:
        return {}
    if mtime != _claude_file["mtime"]:
        try:
            with open(best, encoding="utf-8") as fh:
                data = json.load(fh)
            _claude_file.update(mtime=mtime, data=data if isinstance(data, dict) else {})
        except (OSError, ValueError):
            return _claude_file["data"]
    return _claude_file["data"]


def _claude_context(s: Session) -> float | None:
    size = (_claude_saved().get("sizes") or {}).get(s.id)
    return max(0.0, min(1.0, s.context_tokens / float(size))) if size and s.context_tokens else None


# The Claude app (Claude Code in its Code tab, and chat) samples the plan's usage about every 15 minutes while it
# runs: {"samples": [{"t": ms, "org": ..., "u": {"fh": 5-hour %, "sd": 7-day %}}]}. A status line never runs there.
CLAUDE_APP_USAGE = os.path.expanduser("~/Library/Application Support/Claude/plan-usage-history.json")
_app_usage = {"mtime": 0.0, "data": {}}


def _claude_app_usage() -> dict:
    """Claude's limits from the Claude app's own samples ({} when it isn't installed or has none). A 5-hour figure
    older than 5 hours says nothing about now, so it is left out; a sample older than a week is ignored."""
    try:
        mtime = os.path.getmtime(CLAUDE_APP_USAGE)
    except OSError:
        return {}
    if mtime != _app_usage["mtime"]:
        data = {}
        try:
            with open(CLAUDE_APP_USAGE, encoding="utf-8") as fh:
                samples = (json.load(fh) or {}).get("samples") or []
            last = max((x for x in samples if isinstance(x, dict) and isinstance(x.get("u"), dict)),
                       key=lambda x: float(x.get("t") or 0), default=None)
            if last is not None:
                data = {"at": float(last.get("t") or 0) / 1000, "org": str(last.get("org") or ""),
                        **{k: last["u"].get(k) for k in ("fh", "sd")}}
        except (OSError, ValueError, TypeError, AttributeError):
            data = {}
        _app_usage.update(mtime=mtime, data=data)
    data, now = _app_usage["data"], time.time()
    if not data or now - data["at"] > 7 * 86400:
        return {}
    out = {"at": data["at"], "source": "app", "org": data.get("org") or ""}
    if isinstance(data.get("fh"), (int, float)) and now - data["at"] < 5 * 3600:
        out["5h"] = float(data["fh"])
    if isinstance(data.get("sd"), (int, float)):
        out["week"] = float(data["sd"])
    return out if ("5h" in out or "week" in out) else {}


# --- usage limits: only numbers that are true now ----------------------------------------------------------
# Codex: asked live (`codex app-server`, JSON-RPC account/rateLimits/read - the numbers Codex itself shows), at most
# every LIVE_EVERY seconds while someone looks (a Settings page, the notch, a question); its session logs only
# when that can't run. Claude: what Claude Code passed to Mint's status line, or the Claude app's own samples.
# A figure older than LIMITS_FRESH (per window), or from a window that has reset since, is not shown at all.
LIMITS_FRESH = {"5h": 20 * 60, "week": 60 * 60}      # (the Claude app notes them every ~15 min)
# Claude has no live reading: the app notes its numbers only now and then, so under the rule above they were never
# shown (10 Oct: 2% / 18% noted at 11:06, nothing on screen all afternoon). A Claude figure stays until its window
# could have started over, and is shown "As of <time>" (the "at" field) - an old number, said to be old.
CLAUDE_FRESH = {"5h": 5 * 3600, "week": 24 * 3600}
LIVE_EVERY = 120.0
LIVE: dict = {}              # "codex" -> the live reading ({"5h", "5h_resets", "week", "week_resets", "at", "live"})
_live = {"wanted": 0.0, "at": -1e9, "busy": False, "failed": -1e9}


def codex_cli() -> str:
    """The codex command: the CLI, or the one inside the Codex app."""
    try:
        from mint.tools import agent_mcp
        cli = agent_mcp._cli("codex")
    except Exception:
        cli = ""
    if cli:
        return cli
    for app in CODEX_APPS:
        inside = os.path.join(app, "Contents", "Resources", "codex")
        if os.access(inside, os.X_OK):
            return inside
    return ""


def codex_live(timeout: float = 8.0) -> dict | None:
    """Codex's limits right now, from Codex itself (its app server), or None (not installed, signed in with an API
    key, too old, offline). Blocks up to `timeout` seconds: not on the main thread."""
    cli = codex_cli()
    if not cli:
        return None
    import select
    import subprocess
    try:
        proc = subprocess.Popen([cli, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True)
    except Exception:
        log.debug("codex app-server", exc_info=True)
        return None
    try:
        for msg in ({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                     "params": {"clientInfo": {"name": "mint", "title": "Mint", "version": "1"}}},
                    {"jsonrpc": "2.0", "method": "initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "account/rateLimits/read"}):
            proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            ready, _, _ = select.select([proc.stdout], [], [], max(0.05, end - time.monotonic()))
            if not ready:
                break
            line = proc.stdout.readline()
            if not line:
                break
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("id") == 2:
                return _codex_reading((msg.get("result") or {}).get("rateLimits"))
    except Exception:
        log.debug("codex limits", exc_info=True)
    finally:
        try:
            proc.terminate()
            proc.wait(2)
        except Exception:
            proc.kill()
    return None


def _codex_reading(rl) -> dict | None:
    if not isinstance(rl, dict):
        return None
    now = time.time()
    out = {"at": now, "live": True, "plan": rl.get("planType") or ""}
    for name, w in (("5h", rl.get("primary")), ("week", rl.get("secondary"))):
        if isinstance(w, dict) and isinstance(w.get("usedPercent"), (int, float)):
            resets = float(w.get("resetsAt") or 0)
            if resets > 1e12:
                resets /= 1000
            mins = w.get("windowDurationMins")
            key = name if not isinstance(mins, (int, float)) else ("5h" if mins <= 24 * 60 else "week")
            out[key], out[key + "_resets"] = float(w["usedPercent"]), resets
    return out if ("5h" in out or "week" in out) else None


def refresh_live(block: bool = False, force: bool = False) -> None:
    """Ask Codex again if the last reading is older than LIVE_EVERY (on a thread unless `block`); `force`: the next
    read asks whatever the last one said (Settings' Refresh limits)."""
    now = time.monotonic()
    _live["wanted"] = now
    if force:
        _live["at"] = _live["failed"] = -1e9
        return
    if _live["busy"] or now - _live["at"] < LIVE_EVERY or now - _live["failed"] < 10 * 60:
        return
    _live["busy"] = True

    def run():
        try:
            reading = codex_live()
            if reading is not None:
                LIVE["codex"] = reading
                _live["at"] = time.monotonic()
            else:                                      # (an older reading ages out by itself: _fresh)
                _live["failed"] = time.monotonic()     # not again for a while: no CLI, an API key, offline
        finally:
            _live["busy"] = False
    if block:
        run()
    else:
        threading.Thread(target=run, daemon=True, name="codex-limits").start()


# --- Claude's limits, live: one tiny request on the user's own Claude Code login ---------------------------------
# `claude -p` reports the plan's windows in a rate_limit_event line ({"rate_limit_info": {"unifiedWindows":
# {"five_hour": {"utilization", "resetsAt", "status"}, "seven_day": {...}, "seven_day_opus": {...}}}}). A plan may
# list only some of them (a weekly-only plan has just seven_day). Utilization: a 0-1 fraction or 0-100 percent;
# the rule (_percent): a value <= 1.0 WITH a fractional part is a fraction (0.34 -> 34%); 0, 1 and anything above
# 1 are percent already (0 -> 0%, 1 -> 1%, 34 -> 34%, 34.5 -> 34.5%). A whole 1 (1% or a full 100% as a
# fraction) can't be told apart: it is read as 1%. (The one real run so far reported 0 for both windows.)
CLAUDE_LIVE_FILE = os.path.join(SUPPORT, "claude-live-limits.json")
CLAUDE_LIVE_MODEL = "claude-haiku-5-5"
CLAUDE_LIVE_MIN = 60.0           # never two runs closer than this (manual Refresh included)
CLAUDE_LIVE_AUTO = 10 * 60.0     # nothing automatic more often than this (on opening a page)
CLAUDE_LIVE_TIMEOUT = 60.0
_ENV_STRIP = ("AWS_BEARER_TOKEN_BEDROCK", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR")
_ENV_PREFIX = ("ANTHROPIC_", "CLAUDE_CODE_USE_")
_WINDOW_KEYS = {"five_hour": "5h", "seven_day": "week"}
_claude_live = {"reading": None, "loaded": False, "busy": False, "started": -1e9, "auto": -1e9, "failed": False}
_claude_live_lock = threading.Lock()


# --- which Claude account the Claude Code CLI is signed in to ------------------------------------------------
# The Claude app can be signed in to another account (a personal plan) than Claude Code (a team): readings are
# kept per account (orgId) and never merged across them. Claude Code's status-line file has no org: it is the CLI's.
ACCOUNT_TTL = 3600.0
API_ACCOUNT = "api"            # the id of a login that has no org
ACCOUNT_RETRY = 60.0           # a failed read is asked again after this, not after ACCOUNT_TTL ...
ACCOUNT_BACKOFF = (60.0, 120.0, 300.0, 900.0, 3600.0)     # ... then after 2, 5, 15, 60 min while it keeps failing
ACCOUNT_FILE = os.path.join(SUPPORT, "claude-account.json")
# data: the last org read for sure ({"orgId", "orgName", "plan"}; a failed read never clears it) - remembered across
# restarts only as the label / org to compare with. confirmed: a read of `claude auth status` succeeded in THIS
# session: until then no number is shown as Claude Code's. signed_out: the last successful read said nobody is.
_acct = {"data": {}, "at": -1e9, "busy": False, "confirmed": False, "signed_out": False, "loaded": False,
         "fails": 0}
_acct_lock = threading.Lock()
_account_waiters: list = []     # done() hooks of calls that came while a read was running


def _account_load() -> None:
    if _acct.get("loaded") or _acct["data"]:
        _acct["loaded"] = True
        return
    _acct["loaded"] = True
    try:
        with open(ACCOUNT_FILE, encoding="utf-8") as fh:
            d = json.load(fh)
        if isinstance(d, dict) and d.get("orgId"):
            _acct["data"] = {"orgId": str(d["orgId"]), "orgName": str(d.get("orgName") or ""),
                             "plan": str(d.get("plan") or "")}
    except (OSError, ValueError, TypeError):
        pass


def _write_json(path: str, data) -> None:
    """Write `data` as JSON to `path` through a unique temp file in the same folder (two writers can't collide)."""
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _account_save() -> None:
    try:
        _write_json(ACCOUNT_FILE, _acct["data"])
    except OSError:
        log.debug("claude account not saved", exc_info=True)


def parse_account(text: str) -> dict:
    """{"orgId", "orgName", "plan"} from `claude auth status` JSON. {} when unreadable; {"signedOut": True} when it
    says nobody is signed in; a login without an org (an API key, ...) is the synthetic account "api"."""
    try:
        data = json.loads(text or "")
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    if not data.get("loggedIn"):
        return {"signedOut": True}
    return {"orgId": str(data.get("orgId") or "") or API_ACCOUNT, "orgName": str(data.get("orgName") or ""),
            "plan": str(data.get("subscriptionType") or "")}


def claude_account_fetch(timeout: float = 20.0) -> dict:
    """Run `claude auth status` (blocking, never on the main thread; no API key, no CLAUDE_CONFIG_DIR)."""
    exe = ""
    try:
        from mint.agents import claude_plan
        exe = claude_plan.binary()
    except Exception:
        log.debug("claude binary lookup", exc_info=True)
    if not exe:
        import shutil
        exe = shutil.which("claude") or ""
    if not exe:
        return {}
    try:
        with tempfile.TemporaryDirectory(prefix="mint-limits-") as work:
            done = subprocess.run([exe, "auth", "status"], capture_output=True, text=True, timeout=timeout,
                                  env=claude_live_env(), cwd=work, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return {}
    return parse_account(done.stdout or "")


def _set_account(data: dict) -> None:
    """A read of the account. A failed one ({}) never forgets the last known org (and is asked again in a minute);
    a successful one confirms it for this session; another org than before is a switch: older readings are dropped;
    {"signedOut": True}: nobody is signed in (readings dropped, no numbers)."""
    _account_load()
    if data.get("signedOut"):
        _acct.update(data={}, confirmed=True, signed_out=True, fails=0,
                     at=time.monotonic() - ACCOUNT_TTL + ACCOUNT_RETRY)      # (cheap: looked at again in a minute)
        _drop_claude_live()
        return
    if not data.get("orgId"):
        fails = int(_acct.get("fails") or 0)
        _acct["fails"] = fails + 1
        _acct["at"] = time.monotonic() - ACCOUNT_TTL + ACCOUNT_BACKOFF[min(fails, len(ACCOUNT_BACKOFF) - 1)]
        return
    _claude_live_load()
    reading = _claude_live["reading"]
    if reading is not None and reading.get("org") != data["orgId"]:
        _drop_claude_live()                        # (another login's, or from before orgs were stamped)
    _acct["data"] = {k: data.get(k, "") for k in ("orgId", "orgName", "plan")}
    _acct.update(at=time.monotonic(), confirmed=True, signed_out=False, fails=0)
    _account_save()


def claude_account_state() -> str:
    """"ok" (read this session), "signed_out", or "checking" (not read yet this session)."""
    if not _acct.get("confirmed"):
        return "checking"
    return "signed_out" if _acct.get("signed_out") else "ok"


def claude_account_peek() -> dict:
    """The last known account, without starting any read."""
    _account_load()
    return _acct["data"]


def claude_account(block: bool = False, done=None) -> dict:
    """The last known account of the CLI ({} when never read), re-read in the background (or here: `block`) when
    older than ACCOUNT_TTL, or sooner after a failed read (ACCOUNT_BACKOFF) or a signed-out one (a minute).
    `done()` is called when the read ends - also when a read was already running (every waiter is called)."""
    _account_load()
    with _acct_lock:
        if done is not None and _acct["busy"]:
            _account_waiters.append(done)
            done = None
            start = False
        else:
            start = time.monotonic() - _acct["at"] >= ACCOUNT_TTL and not _acct["busy"]
            if start:
                _acct["busy"] = True
    if start:
        def run():
            try:
                _set_account(claude_account_fetch())
            except Exception:
                log.debug("claude account", exc_info=True)
                _set_account({})
            finally:
                with _acct_lock:
                    _acct["busy"] = False
                    waiters = list(_account_waiters) + ([done] if done is not None else [])
                    del _account_waiters[:]
                for fn in waiters:
                    try:
                        fn()
                    except Exception:
                        log.debug("claude account callback", exc_info=True)
        if block:
            run()
        else:
            try:
                threading.Thread(target=run, daemon=True, name="claude-account").start()
            except Exception:
                log.debug("claude account thread did not start", exc_info=True)
                with _acct_lock:                     # else busy stays set for ever and every waiter hangs
                    _acct["busy"] = False
                    waiters = list(_account_waiters) + ([done] if done is not None else [])
                    del _account_waiters[:]
                for fn in waiters:
                    try:
                        fn()
                    except Exception:
                        log.debug("claude account callback", exc_info=True)
    return _acct["data"]


def account_title(acct: dict | None) -> str:
    """'Acme (Team plan)' ('' when unknown)."""
    acct = acct or {}
    if acct.get("orgId") == API_ACCOUNT:
        return "API key login"
    name, plan = acct.get("orgName") or acct.get("org_name") or "", acct.get("plan") or ""
    plan = f"{plan.capitalize()} plan" if plan else ""
    return f"{name} ({plan})" if name and plan else name or plan


def _percent(v) -> float | None:
    """Utilization as percent used (see the rule above)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    v = float(v)
    if v < 0:
        return None
    return v * 100.0 if v <= 1.0 and v != int(v) else v


def _epoch(v) -> float:
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
        return float(v) / (1000 if v > 1e12 else 1)
    return 0.0


def window_label(name: str) -> str:
    """'seven_day_opus' -> 'Week (Opus)', 'five_hour' -> '5 hours'."""
    if name in ("5h", "five_hour"):
        return "5 hours"
    if name in ("week", "seven_day"):
        return "Week"
    base, rest = name, ""
    for suffix in ("_opus", "_sonnet", "_haiku", "_oauth_apps", "_cowork"):
        if name.endswith(suffix):
            base, rest = name[:-len(suffix)], suffix[1:]
            break
    head = {"seven_day": "Week", "five_hour": "5 hours"}.get(base, base.replace("_", " ").capitalize())
    return f"{head} ({rest.replace('_', ' ').capitalize()})" if rest else head


def parse_claude_events(text: str, now: float | None = None) -> dict | None:
    """The rate_limit_event lines of `claude -p --output-format stream-json` as agent_watch.limits() reads them:
    {"5h", "5h_resets", "week", "week_resets", "extra": {name: {"used", "resets"}}, "at", "live", "source"}.
    seven_day -> "week", five_hour -> "5h"; any other window goes under "extra". None when there is none."""
    now = time.time() if now is None else now
    out: dict = {}
    extra: dict = {}

    def take(name, w, fraction, status):
        if not isinstance(w, dict):
            return
        raw = w.get("utilization")
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw < 0:
            return
        used = float(raw) * 100.0 if fraction else float(raw)
        state = w.get("status") or status
        if isinstance(state, str) and not state.startswith("allowed"):
            used = max(used, 100.0)             # at its limit (rejected / exceeded): never shown as a low figure
        resets = _epoch(w.get("resetsAt"))
        key = _WINDOW_KEYS.get(name)
        if key:
            out[key], out[key + "_resets"] = used, resets
        else:
            extra[name] = {"used": used, "resets": resets}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        info = event.get("rate_limit_info") if isinstance(event, dict) and event.get("type") == "rate_limit_event" \
            else None
        if not isinstance(info, dict):
            continue
        windows = info.get("unifiedWindows")
        if isinstance(windows, dict) and windows:
            items = [(str(n), w, None) for n, w in windows.items()]
        elif info.get("rateLimitType"):
            items = [(str(info["rateLimitType"]), {"utilization": info.get("utilization"),
                                                   "resetsAt": info.get("resetsAt")}, info.get("status"))]
        else:
            continue
        raws = [w.get("utilization") for _, w, _ in items if isinstance(w, dict)
                and isinstance(w.get("utilization"), (int, float)) and not isinstance(w.get("utilization"), bool)]
        # One scale per event: any value above 1 means percent for all of them; otherwise a fractional value
        # of 1 or less means fractions (so a whole 1.0 beside a 0.34 is 100%, not 1%).
        fraction = bool(raws) and max(raws) <= 1.0 and any(v != int(v) for v in raws)
        for name, w, status in items:
            take(name, w, fraction, status)
    if not out and not extra:
        return None
    out.update(at=now, live=True, source="cli")
    if extra:
        out["extra"] = extra
    return out


def claude_live_env(base: dict | None = None) -> dict:
    """The environment for the live check: the user's own login (no CLAUDE_CONFIG_DIR) and nothing that would
    bill an API account (ANTHROPIC_*, Bedrock / Vertex / Foundry switches)."""
    env = {k: v for k, v in (os.environ if base is None else base).items()
           if k not in _ENV_STRIP and not k.startswith(_ENV_PREFIX)}
    home = os.path.expanduser("~")
    extra = [os.path.join(home, ".local/bin"), os.path.join(home, ".claude/local"), "/opt/homebrew/bin",
             "/usr/local/bin"]
    env["PATH"] = os.pathsep.join([env.get("PATH", "/usr/bin:/bin")] + extra)
    env.setdefault("DISABLE_AUTOUPDATER", "1")
    return env


def claude_live_args(exe: str) -> list:
    return [exe, "-p", "ok", "--model", CLAUDE_LIVE_MODEL, "--output-format", "stream-json", "--verbose",
            "--tools", "", "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands",
            "--no-session-persistence", "--system-prompt", "Reply with the single word ok."]


def claude_live(timeout: float = CLAUDE_LIVE_TIMEOUT) -> dict | None:
    """Run the tiny request (blocking up to `timeout`; never on the main thread) and parse the limits it reports.
    None when there is no CLI, it isn't signed in, it times out or says nothing about limits."""
    exe = ""
    try:
        from mint.agents import claude_plan
        exe = claude_plan.binary()
    except Exception:
        log.debug("claude binary lookup", exc_info=True)
    if not exe:
        import shutil
        exe = shutil.which("claude") or ""
    if not exe:
        return None
    try:
        with tempfile.TemporaryDirectory(prefix="mint-limits-") as work:
            done = subprocess.run(claude_live_args(exe), capture_output=True, text=True, timeout=timeout,
                                  env=claude_live_env(), cwd=work, stdin=subprocess.DEVNULL)
        return parse_claude_events(done.stdout or "")
    except Exception:                       # anything (not only OSError / SubprocessError): "no reading", never a raise
        log.debug("claude live limits failed", exc_info=True)
        return None


def _claude_live_load() -> None:
    if _claude_live["loaded"]:
        return
    _claude_live["loaded"] = True
    try:
        with open(CLAUDE_LIVE_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and isinstance(data.get("at"), (int, float)):
            _claude_live["reading"] = data
    except (OSError, ValueError):
        pass


def _drop_claude_live() -> None:
    _claude_live["reading"] = None
    try:
        os.remove(CLAUDE_LIVE_FILE)
    except OSError:
        pass


def claude_live_reading() -> dict | None:
    _claude_live_load()
    return _claude_live["reading"]


def claude_live_checked_ago() -> float | None:
    """Seconds since the last live check started (None: never this session)."""
    return None if _claude_live["started"] < -1e8 else time.monotonic() - _claude_live["started"]


def claude_live_failed() -> bool:
    """The last live check found nothing (no CLI, signed out, offline, timed out)."""
    return bool(_claude_live.get("failed"))


def claude_stamp_words(at, ago, now: float | None = None) -> str:
    """The grey words under a Claude limits row. "Checking…" while a check runs; for 90 s after one: "Checked
    just now" only when the reading itself is that recent, "Couldn't check just now" when it failed; otherwise
    "Updated <ago(at)>" (old numbers are never made to look fresh)."""
    now = time.time() if now is None else now
    updated = f"Updated {ago(at, now)}" if at else ""
    if claude_live_busy():
        return "Checking…"
    ran = claude_live_checked_ago()
    if ran is not None and ran < 90:
        if claude_live_failed():
            return "Couldn't check just now" + (f" · {updated.lower()}" if updated else "")
        if at and now - float(at) < 90:
            return f"Checked {int(ran)} s ago" if ran >= 5 else "Checked just now"
    return updated


def claude_live_busy() -> bool:
    return bool(_claude_live["busy"])


def refresh_claude(block: bool = False, auto: bool = False, done=None) -> str:
    """Start the live Claude check on a thread (or here when `block`). At most one run per CLAUDE_LIVE_MIN seconds;
    `auto` (opening a page): only when the newest reading is older than CLAUDE_LIVE_AUTO and no attempt was
    made that recently. `done()` is called (on the worker) when a started run ends. Returns "started", "busy" or
    "skipped"."""
    now = time.monotonic()
    _claude_live_load()
    with _claude_live_lock:
        if _claude_live["busy"]:
            return "busy"
        if now - _claude_live["started"] < CLAUDE_LIVE_MIN:
            return "skipped"
        if auto:
            newest = max(float((limits(live=False).get("claude") or {}).get("at") or 0),
                         float((_claude_live["reading"] or {}).get("at") or 0))
            if time.time() - newest < CLAUDE_LIVE_AUTO or now - _claude_live["auto"] < CLAUDE_LIVE_AUTO:
                return "skipped"
            _claude_live["auto"] = now
        _claude_live["busy"] = True
        _claude_live["started"] = now

    def run():
        try:
            reading = claude_live()
            if reading is not None:
                acct = claude_account_fetch()           # fresh, with the reading: the login may have been switched
                _set_account(acct)
                if not acct.get("orgId"):               # (signed out, or the read failed)
                    reading = None                      # which account it came from isn't known: not kept, not shown
                else:
                    reading.update(org=acct["orgId"], org_name=acct.get("orgName", ""), plan=acct.get("plan", ""))
            _claude_live["failed"] = reading is None
            if reading is not None:
                _claude_live["reading"] = reading
                try:
                    _write_json(CLAUDE_LIVE_FILE, reading)
                except OSError:
                    log.debug("live limits not cached", exc_info=True)
        except Exception:
            log.debug("claude live limits", exc_info=True)
            _claude_live["failed"] = True           # (else the row could stay on the last answer, or "Checking…")
        finally:
            _claude_live["busy"] = False
            if done is not None:
                try:
                    done()
                except Exception:
                    log.debug("claude live limits callback", exc_info=True)
    if block:
        run()
    else:
        threading.Thread(target=run, daemon=True, name="claude-limits").start()
    return "started"


def _fresh(x, now: float | None = None, keep: dict | None = None):
    """Only the windows still true: read recently enough, and not reset since. None when nothing is left."""
    if not isinstance(x, dict):
        return None
    now = time.time() if now is None else now
    age = now - float(x.get("at") or 0)
    keep = keep or LIMITS_FRESH
    out = {k: v for k, v in x.items() if k not in ("5h", "5h_resets", "5h_at", "week", "week_resets", "week_at")}
    for name in ("5h", "week"):
        win_age = now - float(x.get(name + "_at") or x.get("at") or 0)         # (a window merged in has its own time)
        if not isinstance(x.get(name), (int, float)) or win_age > keep[name] or win_age < -60:
            continue
        resets = float(x.get(name + "_resets") or 0)
        if resets and resets < now:
            continue
        out[name], out[name + "_resets"] = float(x[name]), resets
    out["live"] = bool(x.get("live")) and age < LIVE_EVERY + 60
    if isinstance(x.get("extra"), dict) and 0 <= age <= keep["week"]:
        out["extra"] = {k: v for k, v in x["extra"].items()
                        if isinstance(v, dict) and isinstance(v.get("used"), (int, float))
                        and not (v.get("resets") and v["resets"] < now)}
    else:
        out.pop("extra", None)
    return out if ("5h" in out or "week" in out or out.get("extra")) else None


def limits(live: bool = True, fetch_account: bool = True) -> dict:
    """Usage limits that are true now, percent used: {"codex": {...}, "claude": {...}} with "5h", "week",
    "5h_resets", "week_resets" (epoch seconds), "at" and "live"; an app is left out when nothing about it is known
    for sure. Cheap (any thread): a live Codex reading is fetched in the background (`live`). `fetch_account=False`
    reads only what is cached: it never starts `claude auth status` (an idle caller must not start a process)."""
    if live:
        refresh_live()
    out = {}
    codex = LIVE.get("codex") or LIMITS.get("codex")
    if LIVE.get("codex") and LIMITS.get("codex") and LIMITS["codex"].get("at", 0) > LIVE["codex"]["at"] + 5:
        codex = LIMITS["codex"]                          # a Codex turn just logged newer numbers
    # One fail-closed rule: Claude Code's numbers are live readings stamped with the account that `claude auth
    # status` confirmed in this session and that is still the current one. (The status-line file isn't used for
    # limits at all: it has no account on it.) The Claude app's samples join only when their org is that account.
    acct = claude_account() if fetch_account else claude_account_peek()
    confirmed = claude_account_state() == "ok"
    cli_org = (acct.get("orgId") or "") if confirmed else ""
    cli = claude_live_reading()
    if cli and cli_org and cli.get("org") != cli_org:
        if cli.get("org"):
            _drop_claude_live()                   # another login's: gone for good
        cli = None
    claude = cli if (cli and cli_org) else None
    app = _claude_app_usage()
    app_sep = app or None
    if app and app.get("org") and cli_org and app["org"] == cli_org:
        app_sep = None                            # the same account: one block, window by window
        if claude is None:
            claude = app
        elif app["at"] > float(claude.get("at") or 0) or any(k in app for k in ("5h", "week")):
            merged = dict(claude)
            for key in ("5h", "week"):
                if isinstance(app.get(key), (int, float)) and (
                        app["at"] > float(claude.get(key + "_at") or claude.get("at") or 0) or key not in claude):
                    merged[key], merged[key + "_resets"], merged[key + "_at"] = app[key], 0.0, app["at"]
                elif key in claude:
                    merged[key + "_at"] = float(claude.get(key + "_at") or claude.get("at") or 0)
            merged["at"] = max(float(claude.get("at") or 0), app["at"])
            claude = merged
    if claude is not None:
        info = {"orgName": claude.get("org_name") or acct.get("orgName") or "",
                "plan": claude.get("plan") or acct.get("plan") or ""}
        if info["orgName"] or info["plan"]:
            claude = dict(claude, account=info)
    for name, x in (("codex", codex), ("claude", claude), ("claude_app", app_sep)):
        x = _fresh(x, keep=CLAUDE_FRESH if name != "codex" and (
            (x or {}).get("source") == "cli" or not (x or {}).get("live")) else None)
        if x is not None:
            out[name] = x
    return out


# --- labels and details ---------------------------------------------------------------------------------

def _claude_label(name: str, args: dict) -> tuple[str, str]:
    verb = CLAUDE_TOOLS.get(name) or _pretty_tool(name)
    a = args if isinstance(args, dict) else {}
    path = a.get("file_path") or a.get("notebook_path") or a.get("path") or ""
    if name in ("Bash", "BashOutput"):
        target = a.get("description") or _first_line(a.get("command") or "")
    elif name in ("Grep", "Glob"):
        target = a.get("pattern") or ""
    elif name in ("WebFetch",):
        target = re.sub(r"^https?://(www\.)?", "", a.get("url") or "")
    elif name == "WebSearch":
        target = a.get("query") or ""
    elif name in ("Task", "Agent"):
        target = a.get("description") or a.get("subagent_type") or ""
    elif name == "TodoWrite":
        todos = a.get("todos") or []
        doing = [t.get("activeForm") or t.get("content") for t in todos
                 if isinstance(t, dict) and t.get("status") == "in_progress"]
        target = doing[0] if doing else f"{len(todos)} to-dos"
    elif name == "AskUserQuestion":
        qs = a.get("questions") or []
        target = (qs[0].get("header") or qs[0].get("question") or "") if qs and isinstance(qs[0], dict) else ""
    elif name == "Skill":
        target = a.get("skill") or ""
    elif path:
        target = os.path.basename(str(path))
    else:
        target = next((str(v) for v in a.values() if isinstance(v, str) and v.strip()), "")
    return verb, _clip(_first_line(str(target)), 70)


def _claude_detail_before(name: str, args: dict) -> dict | None:
    """Something to show while the tool runs (or waits for approval)."""
    a = args if isinstance(args, dict) else {}
    path = str(a.get("file_path") or a.get("notebook_path") or "")
    if name in ("Edit", "MultiEdit"):
        edits = a.get("edits") if name == "MultiEdit" else [a]
        lines = []
        for e in (edits or [])[:3]:
            if not isinstance(e, dict):
                continue
            lines += [("-", None, x) for x in str(e.get("old_string") or "").splitlines()[:6]]
            lines += [("+", None, x) for x in str(e.get("new_string") or "").splitlines()[:6]]
        return {"kind": "diff", "file": os.path.basename(path), "path": path, "lines": lines[:14]}
    if name == "Write":
        return _detail_code(path, str(a.get("content") or ""), 1, added=True)
    if name in ("Bash",):
        return {"kind": "bash", "cmd": _clip(str(a.get("command") or ""), 400), "out": [], "ok": None}
    if name == "Read":
        return {"kind": "code", "file": os.path.basename(path), "path": path, "lines": []}
    if name in ("Grep", "Glob"):
        return {"kind": "search", "query": str(a.get("pattern") or ""), "hits": []}
    if name in ("WebFetch", "WebSearch"):
        return {"kind": "search", "query": str(a.get("url") or a.get("query") or ""), "hits": []}
    if name in ("Task", "Agent"):
        return {"kind": "text", "text": _clip(str(a.get("prompt") or a.get("description") or ""), 300)}
    if name == "TodoWrite":
        todos = [t for t in (a.get("todos") or []) if isinstance(t, dict)]
        return {"kind": "todos", "items": [(t.get("status") or "", _clip(t.get("content") or "", 70))
                                           for t in todos[:7]]}
    return None


def _claude_detail_after(step: Step, result, block: dict, failed: bool) -> dict | None:
    detail = dict(step.detail or {})
    kind = detail.get("kind")
    text = _codex_text(block.get("content"))
    if kind == "bash" or step.verb == "Run":
        out = ""
        if isinstance(result, dict):
            out = (result.get("stdout") or "") + ("\n" + result["stderr"] if result.get("stderr") else "")
        out = out or text
        detail.update({"kind": "bash", "out": _tail_lines(out, 6), "ok": not failed})
        detail.setdefault("cmd", step.target)
        return detail
    if kind == "code" and isinstance(result, dict) and isinstance(result.get("file"), dict):
        f = result["file"]
        return _detail_code(f.get("filePath") or detail.get("path") or "", f.get("content") or "",
                            int(f.get("startLine") or 1))
    if kind == "diff" and isinstance(result, dict) and result.get("structuredPatch"):
        lines = []
        for hunk in result["structuredPatch"][:3]:
            old_n, new_n = int(hunk.get("oldStart") or 1), int(hunk.get("newStart") or 1)
            for raw in hunk.get("lines") or []:
                sign, body = (raw[:1], raw[1:]) if raw[:1] in "+- " else (" ", raw)
                if sign == "-":
                    lines.append(("-", old_n, body))
                    old_n += 1
                elif sign == "+":
                    lines.append(("+", new_n, body))
                    new_n += 1
                else:
                    lines.append((" ", new_n, body))
                    old_n += 1
                    new_n += 1
        detail["lines"] = _focus_diff(lines)
        return detail
    if kind == "search":
        detail["hits"] = _tail_lines(text, 5, head=True)
        return detail
    if failed and text:
        return {"kind": "text", "text": _clip(text, 300), "error": True}
    return None


def _codex_label(name: str, args) -> tuple[str, str, dict | None]:
    a = args if isinstance(args, dict) else {}
    if name in ("shell", "exec_command", "local_shell", "container.exec") or "cmd" in a or "command" in a:
        cmd = a.get("cmd") or a.get("command") or ""
        if isinstance(cmd, list):
            cmd = cmd[-1] if len(cmd) >= 3 and cmd[1] in ("-lc", "-c") else " ".join(cmd)
        return "Run", _clip(_first_line(str(cmd)), 70), {"kind": "bash", "cmd": _clip(str(cmd), 300), "out": [],
                                                         "ok": None}
    if name == "apply_patch":
        patch = args if isinstance(args, str) else str(a.get("input") or a.get("patch") or "")
        m = re.search(r"\*\*\* (?:Update|Add|Delete) File: (.+)", patch)
        path = m.group(1).strip() if m else ""
        return "Edit", os.path.basename(path), _diff_from_unified(path, patch)
    if name == "exec" and isinstance(args, str):
        return _codex_script(args)
    title = a.get("title") if isinstance(a.get("title"), str) else ""
    return _pretty_tool(name), _clip(title, 70), ({"kind": "text", "text": _clip(title, 300)} if title else None)


def _js_string(literal: str) -> str:
    try:
        return json.loads(literal)
    except ValueError:
        return literal[1:-1].encode().decode("unicode_escape", "ignore")


def _codex_script(script: str) -> tuple[str, str, dict | None]:
    """Newer Codex runs its tools from a small script ("exec"): `tools.exec_command({"cmd": ...})`,
    `tools.apply_patch("*** Begin Patch ...")`, `tools.mcp__server__tool({...})`."""
    m = re.search(r"exec_command\(\s*(\{.*?\})\s*\)", script, re.S)
    cmd = ""
    if m:
        try:
            cmd = str(json.loads(m.group(1)).get("cmd") or "")
        except ValueError:
            q = re.search(r"\bcmd\"?\s*:\s*(\"(?:[^\"\\]|\\.)*\")", m.group(1))
            cmd = _js_string(q.group(1)) if q else ""
    if cmd:
        return "Run", _clip(_first_line(cmd), 70), {"kind": "bash", "cmd": _clip(cmd, 300), "out": [], "ok": None}
    if "apply_patch(" in script:
        q = re.search(r"(\"(?:[^\"\\]|\\.)*\*\*\* Begin Patch(?:[^\"\\]|\\.)*\")", script)
        patch = _js_string(q.group(1)) if q else script
        f = re.search(r"\*\*\* (?:Update|Add|Delete) File: ([^\n\"]+)", patch)
        path = f.group(1).strip() if f else ""
        return "Edit", os.path.basename(path), _diff_from_unified(path, patch)
    t = re.search(r"tools\.(\w+)\(", script)
    if t:
        return _pretty_tool(t.group(1)), "", {"kind": "text", "text": _clip(script, 300)}
    return "Run", _clip(_first_line(script), 70), {"kind": "text", "text": _clip(script, 300)}


def _detail_code(path: str, content: str, start: int, added: bool = False) -> dict:
    lines = []
    for i, line in enumerate(content.splitlines()[:12]):
        m = re.match(r"^\s*(\d+)[\t→](.*)$", line)          # Read results come numbered ("  12→text")
        if m:
            lines.append(("+" if added else " ", int(m.group(1)), m.group(2)))
        else:
            lines.append(("+" if added else " ", start + i, line))
    return {"kind": "code", "file": os.path.basename(path), "path": path, "lines": lines, "added": added}


def _diff_from_unified(path: str, patch: str, cap: bool = True) -> dict:
    lines, old_n, new_n = [], 1, 1
    for raw in patch.splitlines():
        m = re.match(r"^@@ -(\d+)(?:,\d+)? \+(\d+)", raw)
        if m:
            old_n, new_n = int(m.group(1)), int(m.group(2))
            continue
        if raw.startswith(("***", "---", "+++", "diff ", "index ")):
            continue
        sign, body = raw[:1], raw[1:]
        if sign == "-":
            lines.append(("-", old_n, body))
            old_n += 1
        elif sign == "+":
            lines.append(("+", new_n, body))
            new_n += 1
        elif sign == " ":
            lines.append((" ", new_n, body))
            old_n += 1
            new_n += 1
    return {"kind": "diff", "file": os.path.basename(path), "path": path, "lines": _focus_diff(lines) if cap else lines}


def _focus_diff(lines: list) -> list:
    """At most 14 lines, around the first change."""
    if len(lines) <= 14:
        return lines
    first = next((i for i, x in enumerate(lines) if x[0] in "+-"), 0)
    start = max(0, min(first - 2, len(lines) - 14))
    return lines[start:start + 14]


def _pretty_tool(name: str) -> str:
    name = str(name)
    if name.startswith("mcp__"):
        name = name.split("__")[-1]
    name = re.sub(r"[_\-]+", " ", name).strip()
    return _clip(name[:1].upper() + name[1:], 18) if name else "Tool"


def _codex_text(content) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for c in content:
            if isinstance(c, dict):
                parts.append(str(c.get("text") or c.get("content") or "") if c.get("type") != "image" else "")
            else:
                parts.append(str(c))
        return "\n".join(p for p in parts if p)
    if isinstance(content, dict):
        return str(content.get("text") or content.get("content") or "")
    return str(content)


def _tail_lines(text: str, n: int, head: bool = False) -> list:
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", str(text or ""))       # no terminal colour codes
    lines = [ln.rstrip() for ln in text.replace("\r\n", "\n").split("\n")]
    lines = [ln[:160] for ln in lines if ln.strip() and not re.fullmatch(r"[\r\s#=O\-]*\d*\.?\d*%?", ln)]
    return lines[:n] if head else lines[-n:]


def _user_words(text: str) -> str:
    """What the user typed, without the context blocks apps wrap around it (<in-app-browser-context ...>,
    <system-reminder>, "# Files mentioned by the user" ...)."""
    text = str(text or "")
    text = re.sub(r"<([a-zA-Z][\w\-]*)(\s[^>]*)?>.*?</\1>", " ", text, flags=re.S)
    text = re.sub(r"<[a-zA-Z][\w\-]*(\s[^>]*)?/?>", " ", text)
    text = re.sub(r"(?ms)^#+ Files mentioned by the user:.*?(?=^#+ My request|\Z)", "", text)
    text = re.sub(r"(?m)^\s*#+ My request[^\n]*\n", "", text)
    return text.strip()


def _first_raw_line(path: str) -> bytes:
    try:
        with open(path, "rb") as fh:
            line = fh.readline(MAX_LINE)
        return line.rstrip(b"\n") if line.endswith(b"\n") else b""
    except OSError:
        return b""


def _first_line(text: str) -> str:
    for line in str(text).splitlines():
        if line.strip():
            return line.strip()
    return ""


def _clip(text, n: int) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip() if n < 200 else str(text or "").strip()
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _when(stamp) -> float:
    if not stamp:
        return 0.0
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


watcher = Watcher()
start = watcher.start
sessions = watcher.sessions
get = watcher.get
on_change = watcher.on_change
on_event = watcher.on_event
ingest_hook = watcher.ingest_hook
