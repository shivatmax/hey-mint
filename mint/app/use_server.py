# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint's side of "let other AI apps use Mint" (tools/use_mcp.py is theirs): a Unix socket where another app
hands a screen job to the operator, follows it, changes it or stops it.

The rules, all enforced here or in screen/operator.py (Run.source), never by the caller:
* Off until the user turns on Settings ▸ "Let other AI apps use Mint" (prefs "agents_use_mint"); turning it off
  stops what runs.
* Owner only: the socket is 0600 and every connection's user id is checked (getpeereid).
* The caller's words are not the user's: they never approve a step or answer a question, and there is no command
  that does. A job that needs the user shows the "Needs you" card with the app's name; only a click (or what the
  user types there) answers it. A spoken "yes" doesn't: Mint's voice is never told another app's words.
* A job lives as long as the connection the app holds: it closes, the job stops.
* A caller sees only its own jobs, and gets back the state, the current step, the outcome and the question: never
  Mint's memory, history, settings or step log.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import socket
import threading
import time
import unicodedata

from mint.app import pending_work
from mint.core import nudge, prefs
from mint.tools import use_mcp

log = logging.getLogger("mint.app.use_server")

MAX_REQUEST = 64 * 1024         # bytes in one request line
MAX_TASK = 4000                 # characters of a task
MAX_CHANGE = 600
MAX_CHANGES = 10                # per job
MAX_LEASES = 16                 # apps connected at once
MAX_HANDLERS = 24               # requests being answered at once
MAX_JOBS = 3                    # unfinished jobs from other apps together: the user's own always have room
KEEP_JOBS = 30                  # finished jobs remembered
AFTER_STOP = 60.0               # seconds after the user's "stop" in which no app may start a job
APPS = (("claude-code", "Claude Code"), ("codex", "Codex"), ("cursor", "Cursor"), ("claude", "Claude Desktop"))
OFF = ("Mint doesn't let other apps use it yet. Ask the user to turn it on: Mint ▸ Settings ▸ AI models & agents ▸ "
       "Your coding apps ▸ \"Let other AI apps use Mint\". You cannot turn it on for them.")
FINAL = ("done", "failed", "stopped")

_lock = threading.RLock()
_changed = threading.Condition(_lock)        # a job ended or needs the user
_jobs: dict[str, "Job"] = {}                 # oldest first
_leases: dict[str, str] = {}                 # token -> the app's name


class Job:
    def __init__(self, token: str, source: str) -> None:
        self.id = "job-" + secrets.token_hex(4)
        self.token, self.source = token, source
        self.run = None
        self.final = ""                      # done | failed | stopped
        self.outcome = ""
        self.asked_at = 0.0                  # > 0: waiting for the user's answer on the card
        self.changes = 0

    def on_end(self, run) -> None:
        """The operator's thread: the run ended, or needs the user."""
        with _lock:
            if self.final:
                return
            self.run = run
            if run.state == "needs_user":
                self.asked_at = time.time()
            elif run.state == "stopped":         # (the operator's words are for Mint's voice and quote the last step)
                said = run.answer.startswith(pending_work.STOPPED_SAY)
                self._end("stopped", "The user stopped it in Mint." if said else run.answer)
            else:
                self._end("done" if run.state == "done" else "failed", run.answer)
            _changed.notify_all()
        nudge.poke()

    def _end(self, state: str, words: str) -> None:
        """Holding _lock."""
        self.final, self.outcome, self.asked_at = state, words, 0.0
        _changed.notify_all()

    def state(self) -> str:
        from mint.screen import operator
        if self.final:
            return self.final
        if self.asked_at:
            return "waiting_for_user"
        if self.run is None or operator.waits(self.run):
            return "queued"
        return "working"


def enabled() -> bool:
    return prefs.get("agents_use_mint") is True


def app_name(client: str) -> str:
    """The name on the card: one of the apps Mint knows, never the caller's own text."""
    low = str(client or "").lower()
    return next((name for part, name in APPS if part in low), "Another app")


def _clean(text) -> str:
    """Another program's text as it may be shown and used: no control, hidden or direction-changing characters."""
    if not isinstance(text, str):
        return ""
    return " ".join("".join(c if not c.isspace() else " " for c in text
                            if c.isspace() or unicodedata.category(c)[0] != "C").split())


def _expire() -> None:
    """A question nobody answered in the operator's own waiting time ends its job."""
    from mint.screen import operator
    now = time.time()
    with _lock:
        for job in _jobs.values():
            if not job.final and job.asked_at and now - job.asked_at >= operator.PAUSE_KEEPS:
                job._end("failed", "It needed the user and nobody answered in time.")


def _unfinished() -> list[Job]:
    return [j for j in _jobs.values() if not j.final]


def _stop(job: Job, why: str) -> None:
    from mint.screen import operator
    with _lock:
        if job.final:
            return
        run = job.run
        job._end("stopped", why)
    if run is not None:
        operator.stop_run(run)               # (never while holding _lock: the operator has its own)
    nudge.poke()


def stop_all(why: str = "Stopped.") -> None:
    with _lock:
        jobs = _unfinished()
    for job in jobs:
        _stop(job, why)


def dropped() -> int:
    """The user said stop: questions waiting on a card are off too (what runs or queues ends through the operator)."""
    with _lock:
        waiting = [j for j in _unfinished() if j.asked_at]
        for job in waiting:
            job._end("stopped", "The user told Mint to stop.")
    return len(waiting)


def setting_changed(key: str, value) -> None:
    if key == "agents_use_mint" and value is not True:
        stop_all("The user turned off letting other apps use Mint.")


def waiting() -> bool:
    _expire()
    with _lock:
        return any(j.asked_at for j in _unfinished())


def asks() -> list[dict]:
    """The questions for the "Needs you" card (operator.asking())."""
    from mint.screen import operator
    _expire()
    with _lock:
        return [{"run": j.run, "at": j.asked_at, "why": j.run.parked, "source": j.source,
                 "question": operator.question(j.run)}
                for j in _unfinished() if j.asked_at]


def clicked(run, asked_at: float, answer: str) -> None:
    """The user's own click (or typed answer) on the card for this run's question."""
    from mint.app import control
    from mint.screen import operator
    _expire()
    with _lock:
        job = next((j for j in _unfinished() if j.run is run and j.asked_at == asked_at), None)
        if job is None:
            return
        job.asked_at = 0.0
    control.resume()                         # a click is a new request: an earlier "stop" doesn't count
    if not operator.answer_for(run, answer, job.on_end):
        with _lock:
            if not job.final:                # (stopped, or its app left, as the user clicked)
                job._end("failed", "It couldn't go on after the answer.")
    nudge.poke()


def reset() -> None:
    """Tests."""
    with _lock:
        _jobs.clear()
        _leases.clear()


# --- the requests ----------------------------------------------------------------------------------------------

def _no(words: str, **extra) -> dict:
    return {"ok": False, "error": words, **extra}


def _view(job: Job) -> dict:
    from mint.screen import operator
    with _lock:
        state = job.state()
        out = {"ok": True, "job_id": job.id, "state": state}
        if state == "working":
            out["step"] = operator.doing(job.run)
        elif state == "waiting_for_user":
            out["waiting_for"] = operator.question(job.run)
            out["note"] = "Only the user can answer, on the card Mint is showing. Tell them."
        elif job.final:
            out["outcome"] = job.outcome
    return out


def _start(token: str, source: str, task) -> dict:
    from mint.app import control
    from mint.screen import operator
    from mint.tools import automations
    if not isinstance(task, str) or not _clean(task):
        return _no("Say what the job is, in words.")
    if len(task) > MAX_TASK:
        return _no(f"That request is too long ({MAX_TASK} characters at most).")
    if not operator.enabled():
        return _no("Mint's \"Use apps by itself\" is off. Ask the user to turn it on in Mint ▸ Settings ▸ General.")
    if automations.refused():
        return _no("Mint is paused: the user said \"pause everything\". It starts again when they say resume.")
    if control.stopped():
        if time.monotonic() - control.stopped_at() < AFTER_STOP:
            return _no("The user just told Mint to stop. Don't start anything now; ask them first.")
        control.resume()
    _expire()
    with _lock:
        if any(j.token == token for j in _unfinished()):
            return _no("You already have a job that isn't finished: follow it, change it or stop it first.")
        if len(_unfinished()) >= MAX_JOBS:
            return _no("Mint has enough jobs from other apps for now. Try again when one has ended.")
        job = Job(token, source)
        _jobs[job.id] = job
        for old in [k for k, j in _jobs.items() if j.final][:-KEEP_JOBS]:
            del _jobs[old]
    try:
        run, said = operator.start_for(_clean(task), job.on_end, source)
    except Exception:
        log.exception("another app's job didn't start")
        run, said = None, "Something went wrong starting it."
    if run is None:
        with _lock:
            _jobs.pop(job.id, None)
        return _no("Mint didn't start it: " + said.removeprefix("NOT STARTED").lstrip(" :.")[:300])
    with _lock:
        job.run = job.run or run
        gone = job.final or token not in _leases
    if gone:                                 # the app left (or stopped it) while it was starting
        operator.stop_run(run)
    from mint.core import logsafe
    log.info("job %s for %s: %s", job.id, source, logsafe.text(run.goal, 200))
    return _view(job)


def _follow(job: Job, wait) -> dict:
    try:
        wait = max(0.0, min(float(use_mcp.MAX_WAIT), float(wait or 0)))
    except (TypeError, ValueError):
        wait = 0.0
    until = time.monotonic() + wait
    while True:
        _expire()
        with _lock:
            left = until - time.monotonic()
            if job.final or job.asked_at or left <= 0:
                break
            _changed.wait(min(left, 5.0))
    return _view(job)


def _change(job: Job, text) -> dict:
    from mint.screen import operator
    words = _clean(text)
    if not words:
        return _no("Say what is different.")
    if len(words) > MAX_CHANGE:
        return _no(f"Keep a change under {MAX_CHANGE} characters.")
    _expire()
    with _lock:
        if job.final:
            return _no("That job has ended. Start a new one.")
        if job.asked_at:
            return _no("It is waiting for the user's answer: only they can give it, on Mint's card.")
        if job.changes >= MAX_CHANGES:
            return _no("Too many changes to one job. Stop it and start again with the whole request.")
        job.changes += 1
        run = job.run
    if run is None or not operator.change_from_app(run, words):
        return _no("That job can't take a change now.")
    return _view(job)


def handle(request: dict) -> dict:
    """One request (after "hello") -> the reply."""
    if not enabled():
        return _no(OFF)
    token = request.get("token")
    with _lock:
        source = _leases.get(token) if isinstance(token, str) else None
    if source is None:
        return _no("That session is over.", code="session")
    cmd = request.get("cmd")
    if cmd == "start":
        return _start(token, source, request.get("task"))
    if cmd not in ("follow", "change", "stop"):
        return _no("Mint has no such command. Other apps can start, follow, change and stop their own jobs.")
    ident = request.get("job_id")
    with _lock:
        job = _jobs.get(ident) if isinstance(ident, str) else None
    if job is None or job.token != token:
        return _no("There is no such job of yours.")
    if cmd == "follow":
        return _follow(job, request.get("wait"))
    if cmd == "change":
        return _change(job, request.get("change"))
    _stop(job, "Stopped by the app that asked.")
    return _view(job)


# --- the socket -----------------------------------------------------------------------------------------------

def _same_user(conn) -> bool:
    from mint.tools import agent_hooks
    return agent_hooks._same_user(conn)


class Server:
    def __init__(self, path: str = "") -> None:
        self.path = path or use_mcp.sock_path()
        self.sock: socket.socket | None = None
        self.held: set = set()
        self.busy = threading.BoundedSemaphore(MAX_HANDLERS)

    def start(self) -> bool:
        """Listen. False when it can't, or another Mint already answers there."""
        try:
            os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
            if os.path.exists(self.path):
                probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                try:
                    probe.settimeout(1)
                    probe.connect(self.path)
                    return False
                except OSError:
                    os.unlink(self.path)         # left by a Mint that ended
                finally:
                    probe.close()
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.bind(self.path)
            os.chmod(self.path, 0o600)           # (before listen: nothing connects in between)
            sock.listen(8)
        except OSError:
            log.exception("the socket for other apps failed")
            return False
        self.sock = sock
        threading.Thread(target=self._accept, daemon=True, name="use-socket").start()
        return True

    def _accept(self) -> None:
        sock = self.sock
        while self.sock is not None:
            try:
                conn, _ = sock.accept()
            except OSError:
                if self.sock is None:
                    return
                time.sleep(1)
                continue
            if not _same_user(conn) or not self.busy.acquire(blocking=False):
                conn.close()
                continue
            threading.Thread(target=self._client, args=(conn,), daemon=True, name="use-request").start()

    def _client(self, conn) -> None:
        held = [True]                            # holds one of the MAX_HANDLERS places

        def free() -> None:
            if held[0]:
                held[0] = False
                self.busy.release()
        try:
            conn.settimeout(10)
            request = self._read(conn)
            if request is None:
                self._send(conn, _no("Mint couldn't read that request."))
                return
            if request.get("cmd") == "hello":
                self._lease(conn, request, free)
            else:
                self._send(conn, handle(request))
        except OSError:
            pass
        except Exception:                        # bad input never takes Mint down
            log.exception("another app's request")
            try:
                self._send(conn, _no("Mint couldn't do that."))
            except OSError:
                pass
        finally:
            free()
            conn.close()

    @staticmethod
    def _read(conn) -> dict | None:
        data, until = b"", time.monotonic() + 10
        while b"\n" not in data:
            if len(data) > MAX_REQUEST or time.monotonic() > until:
                return None
            chunk = conn.recv(4096)
            if not chunk:
                break
            data += chunk
        line = data.split(b"\n", 1)[0]
        if len(line) > MAX_REQUEST:
            return None
        try:
            request = json.loads(line.decode())
        except (ValueError, RecursionError):
            return None
        return request if isinstance(request, dict) else None

    @staticmethod
    def _send(conn, reply: dict) -> None:
        conn.sendall((json.dumps(reply) + "\n").encode())

    def _lease(self, conn, request: dict, free) -> None:
        """The app's held connection: its jobs live as long as it does. Nothing more is read from it."""
        if not enabled():
            self._send(conn, _no(OFF))
            return
        with _lock:
            if len(_leases) >= MAX_LEASES:
                token = ""
            else:
                token = secrets.token_hex(16)
                _leases[token] = app_name(request.get("app") if isinstance(request.get("app"), str) else "")
        if not token:
            self._send(conn, _no("Too many apps are connected to Mint already."))
            return
        free()                                   # (counted by MAX_LEASES, not as a request)
        self.held.add(conn)
        try:
            self._send(conn, {"ok": True, "token": token})
            conn.settimeout(None)
            while conn.recv(4096):
                pass
        finally:
            self.held.discard(conn)
            with _lock:
                _leases.pop(token, None)
                mine = [j for j in _unfinished() if j.token == token]
            for job in mine:
                log.info("%s disconnected: stopping %s", job.source, job.id)
                _stop(job, "The app that asked disconnected.")

    def close(self) -> None:
        sock, self.sock = self.sock, None
        if sock is None:
            return
        for conn in [sock, *list(self.held)]:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        sock.close()
        try:
            os.unlink(self.path)
        except OSError:
            pass


_server: Server | None = None


def start() -> None:
    """With the app (idempotent). One thread asleep in accept(): nothing runs while no app asks."""
    global _server
    if _server is not None:
        return
    server = Server()
    if server.start():
        _server = server
        prefs.on_change(setting_changed)
