# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint Lite runs the Mint apps that were added (tools/mint_apps.py): one program each, started as Lite's child, so that macOS
counts it as part of Mint and it needs no permissions of its own. An app that is off or not installed costs nothing.

They talk in lines of JSON, Mint to the app on its standard input and back on its standard output (mint-apps/README.md):
    to the app:  hello (settings, folder for its data), settings, do (a command, with the keys that asked for it, or the words it takes),
                 files (dragged to the notch and let go on the app's tile), quit
    from it:     ready, status (words for its page, permissions it misses), settings (open its page), log, answer (to a do with words)
The app ends when its input closes, so none outlives Lite. One that crashes is started again, a little later each time; after
RESTARTS crashes in a short time it stays off until it is switched on again. Everything here runs on the main thread, except the
thread per app that waits for its next line (it sleeps in the kernel: nothing here runs on a timer).
"""

from __future__ import annotations

import itertools
import json
import logging
import os
import select
import subprocess
import threading
import time

from mint.core import prefs

# (tools/mint_apps.py is loaded with the first app that was added: Lite stays as light as it was for everyone else)

log = logging.getLogger("mint.app.lite_apps")

GROUP = "mint_apps"
RESTARTS = (1.0, 5.0, 20.0)                  # s before each new start
CALM = 600.0                                 # s without a crash: the count starts anew
QUIT_WAIT = 1.5                              # s an app has to end by itself
OPEN_WAIT = 10.0                             # s an app that is opened from its icon has to start (less than MintOpener waits)
WAIT = "it is starting"
STOPS = "it keeps stopping"
ANSWER_WAIT = 2.0                            # s for the answer to a command with words
READ_WAIT = 1.0                              # s an app may take to read a line longer than its pipe holds (many files)
LINE_MAX, LOG_MAX = 20_000, 200              # characters a line, lines of its log kept in ours per run


class Running:
    def __init__(self, app, process) -> None:
        self.app, self.process = app, process
        self.ready = False
        self.words, self.needs = "", ()
        self.logged = 0
        self.told: dict | None = None        # the settings it was last given
        self.voice: dict | None = None       # how loud Mint speaks, as it was last told (loudness.shown)
        self.leaving = False                 # we asked it to go
        self.asked: dict[int, tuple] = {}    # {number: (event, its answer)}: commands with words that wait for one

    def send(self, message: dict) -> bool:
        """The whole line, or the app is stopped: one that doesn't read for 64 KB of lines is hung. Waits only for the rest of a line
        that is longer than that."""
        try:
            line, out, until = memoryview((json.dumps(message) + "\n").encode()), self.process.stdin.fileno(), None
            while line:
                try:
                    line = line[os.write(out, line):]
                    until = until or time.monotonic() + READ_WAIT
                except BlockingIOError:
                    if until is None or not select.select([], [out], [], max(0.0, until - time.monotonic()))[1]:
                        log.warning("%s doesn't read what Mint says; stopping it", self.app.id)
                        self.process.kill()
                        return False
            return True
        except (OSError, ValueError):
            return False


class Service:
    def __init__(self, hot=None, say=lambda text: None, main=None, later=None) -> None:
        self.hot, self.say = hot, say
        self.running: dict[str, Running] = {}
        self.crashes: dict[str, list] = {}   # when each one crashed lately
        self.given_up: set = set()
        self.broke: dict[str, str] = {}      # {app: the version that crashed}
        self.ending: dict[int, str] = {}     # {pid: app}: asked to go, not gone yet
        self.waiting: set = set()            # a new start is due
        self.taken: dict[str, list] = {}     # {app: options whose keys something else has}
        self.paused = False
        self.stopped = False
        self.started = False
        self._main, self._later = main, later
        self._numbers = itertools.count(1)

    def main(self, job) -> None:
        if self._main is not None:
            self._main(job)
            return
        from PyObjCTools import AppHelper
        AppHelper.callAfter(self._safely, job)

    def later(self, seconds: float, job) -> None:
        if self._later is not None:
            self._later(seconds, job)
            return
        from PyObjCTools import AppHelper
        AppHelper.callLater(seconds, self._safely, job)

    @staticmethod
    def _safely(job) -> None:
        try:
            job()
        except Exception:
            log.warning("Mint apps", exc_info=True)

    # --- which ones run (main thread) -----------------------------------------------------------------------------------------

    def start(self) -> None:
        self.started = True
        self.sync()

    def sync(self) -> None:
        """Start what is on, stop what isn't, tell the others what changed."""
        if self.stopped or not self.started:
            return
        wanted = {}
        if prefs.get("mint_apps"):
            from mint.tools import mint_apps
            wanted = {ident: app for ident, app in mint_apps.installed().items()
                      if mint_apps.is_on(ident) and not mint_apps.why_not(app)}
        for ident in list(self.running):
            now = self.running[ident]
            if ident not in wanted or wanted[ident].version != now.app.version:
                self._end(ident)
        for ident in [i for i in {*self.given_up, *self.crashes} if i not in wanted or wanted[i].version != self.broke.get(i)]:
            self.given_up.discard(ident)     # switched off, or another version: it starts afresh
            self.crashes.pop(ident, None)
        for ident, app in wanted.items():
            if ident in self.running:
                self._tell(self.running[ident])
            elif ident not in self.given_up and ident not in self.waiting:
                self._begin(app)
        self.register()

    def prefs_changed(self) -> None:
        self.sync()

    def voice_changed(self) -> None:
        """How loud Mint speaks. A slider says it many times a second, so nothing else is looked at."""
        for now in list(self.running.values()):
            self._tell_voice(now)

    def again(self, ident: str) -> None:
        """Settings ▸ Start again."""
        self.given_up.discard(ident)
        self.crashes.pop(ident, None)
        self.sync()

    def _begin(self, app) -> None:
        from mint.tools import mint_apps
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "MINT_", "GEMINI_", "GOOGLE_"))
               and not k.endswith(("_KEY", "_TOKEN", "_SECRET"))}
        try:
            process = subprocess.Popen([str(app.program)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, env=env, cwd="/", bufsize=0)
        except OSError as error:
            log.warning("%s didn't start: %s", app.id, error)
            self._crashed(app)
            return
        os.set_blocking(process.stdin.fileno(), False)
        now = self.running[app.id] = Running(app, process)
        now.told = mint_apps.values(app)
        hello = {"type": "hello", "api": mint_apps.API, "name": prefs.name(), "settings": now.told,
                 "data": str(mint_apps.data_folder(app.id))}
        if app.voice:
            now.voice = hello["voice"] = self._voice()
        now.send(hello)
        threading.Thread(target=self._listen, args=(now,), daemon=True, name=f"mint-app-{app.id}").start()
        self.say(f"{app.name} started")

    @staticmethod
    def _tell(now: Running) -> None:
        from mint.tools import mint_apps
        fresh = mint_apps.values(now.app)
        if fresh != now.told:
            now.told = fresh
            now.send({"type": "settings", "settings": fresh})
        Service._tell_voice(now)

    @staticmethod
    def _tell_voice(now: Running) -> None:
        if now.app.voice and (voice := Service._voice()) != now.voice:
            now.voice = voice
            now.send({"type": "voice", "voice": voice})

    @staticmethod
    def _voice() -> dict | None:
        from mint.voice import loudness
        return loudness.shown()

    def _end(self, ident: str) -> None:
        now = self.running.pop(ident, None)
        if now is None:
            return
        now.leaving = True
        now.send({"type": "quit"})
        self._hang_up(now)
        self.ending[now.process.pid] = ident
        threading.Thread(target=self._see_off, args=(now.process,), daemon=True, name="mint-app-end").start()

    @staticmethod
    def _hang_up(now: Running) -> None:
        try:
            now.process.stdin.close()
        except OSError:
            pass

    def _see_off(self, process) -> None:
        for ask in (None, process.terminate, process.kill):
            if ask is not None:
                ask()
            try:
                process.wait(QUIT_WAIT)
                break
            except subprocess.TimeoutExpired:
                continue
        self.ending.pop(process.pid, None)

    # --- what an app says (its thread, then the main one) ---------------------------------------------------------------------

    def _listen(self, now: Running) -> None:
        out = now.process.stdout
        rest = b""
        while True:
            try:
                piece = os.read(out.fileno(), 65536)
            except OSError:
                piece = b""
            if not piece:
                break
            *lines, rest = (rest + piece).split(b"\n")
            if len(rest) > LINE_MAX:
                rest = b""
            for line in lines:
                self._line(now, line[:LINE_MAX])
        out.close()
        code = now.process.wait()
        self.main(lambda: self._ended(now, code))

    def _line(self, now: Running, line: bytes) -> None:
        try:
            said = json.loads(line)
            kind = said.get("type")
        except (ValueError, AttributeError):
            said, kind = {"text": line.decode(errors="replace")}, "log"
        if kind == "log":
            now.logged += 1
            if now.logged <= LOG_MAX and str(said.get("text") or "").strip():
                log.info("%s: %s", now.app.id, str(said.get("text"))[:500])
        elif kind == "answer":
            done, answer = now.asked.get(said.get("ask"), (None, None)) if isinstance(said.get("ask"), int) else (None, None)
            if done is not None:
                answer["text"] = str(said.get("text") or "")[:500]
                done.set()
        elif kind in ("ready", "status", "settings") or kind == "voice" and now.app.voice:
            self.main(lambda: self._heard(now, kind, said))

    def _heard(self, now: Running, kind: str, said: dict) -> None:
        if kind == "settings":
            from mint.tools import file_ops
            file_ops.open_settings(f"app:{now.app.id}")
            return
        if kind == "voice":
            from mint.voice import loudness
            voice = loudness.wanted(said.get("voice"))
            if now.voice is None:            # (switched off a moment ago)
                return
            now.voice = voice                # (it is told of changes by others only)
            prefs.set("voice_loudness", voice["level"])
            prefs.set("voice", not voice["silent"])
            return
        now.ready = True
        if kind == "status":
            now.words = str(said.get("text") or "")[:120]
            needs = said.get("needs")
            now.needs = tuple(n for n in needs if n in now.app.needs) if isinstance(needs, list) else ()

    def at_work(self) -> bool:
        """Any thread. Does one of them have a program of its own running (a video being made, a big file being packed)? Mint's
        own update would cut it off."""
        pids = [str(now.process.pid) for now in list(self.running.values())]
        if not pids:
            return False
        try:
            return subprocess.run(["pgrep", "-P", ",".join(pids)], capture_output=True, timeout=1.5,
                                  stdin=subprocess.DEVNULL).returncode != 1
        except (OSError, subprocess.SubprocessError):
            return True

    def _ended(self, now: Running, code: int) -> None:
        self._hang_up(now)
        ident = now.app.id
        if now.leaving or self.running.get(ident) is not now:
            return
        self.running.pop(ident)
        log.warning("%s ended by itself (%s)", ident, code)
        self._crashed(now.app)
        self.register()

    def _crashed(self, app) -> None:
        ident, now = app.id, time.monotonic()
        self.broke[ident] = app.version
        lately = [at for at in self.crashes.get(ident, []) if now - at < CALM] + [now]
        self.crashes[ident] = lately
        if len(lately) > len(RESTARTS):
            self.given_up.add(ident)
            self.say(f"the Mint app {ident} keeps stopping: left off")
            return
        self.waiting.add(ident)

        def due() -> None:
            self.waiting.discard(ident)
            self.sync()
        self.later(RESTARTS[len(lately) - 1], due)

    # --- shortcuts and commands (main thread) -------------------------------------------------------------------------------------

    def register(self) -> None:
        """The apps' shortcuts, after Mint's own (those win: lite_windows calls this after it took its keys)."""
        if self.hot is None:
            return
        self.hot.clear(GROUP)
        self.taken = {}
        if self.paused:
            return
        if not self.running:
            return
        from mint.tools import mint_apps, windows
        for ident, now in self.running.items():
            for key, (command, keys) in mint_apps.shortcuts(now.app).items():
                if windows.clashes(keys) or not self.hot.register(
                        keys, lambda i=ident, c=command, k=keys: self.do(i, c, k), group=GROUP):
                    self.taken.setdefault(ident, []).append(key)

    def drop(self) -> None:
        """Let go of the keys, for a moment: Mint's own come first."""
        if self.hot is not None:
            self.hot.clear(GROUP)

    def do(self, ident: str, command: str, keys: str = "") -> str:
        """-> why it couldn't ("" = it was told)."""
        now = self.running.get(ident)
        if now is None:
            return "it isn't running"
        if command not in dict(now.app.commands):
            return "it can't do that"
        return "" if now.send({"type": "do", "command": command, "keys": keys}) else "it doesn't answer"

    def open(self, ident: str) -> str:
        """Its icon in Applications was clicked (tools/mac_apps.py; main thread). One that is off, keeps stopping or is no longer
        here shows its page in Settings. -> "" it opens, WAIT: its program is just starting, else why it couldn't."""
        from mint.core import own_apps, parts
        from mint.tools import file_ops, mint_apps
        if ident in own_apps.APPS:
            what = own_apps.APPS[ident].mac_app if parts.on(ident) else ""
            if what == "notes":
                from mint.ui import meeting_notes_window
                meeting_notes_window.open_notes()
            elif what == "files":
                file_ops.hotkey_all()
            else:
                file_ops.open_settings(ident)
            return ""
        app = mint_apps.get(ident)
        command = mint_apps.mac_app(app) if app is not None else ""
        if command not in dict(app.commands if app is not None else ()) or not mint_apps.is_on(ident) or mint_apps.why_not(app) \
                or ident in self.given_up:           # (its page says that it keeps stopping, and has "Start again")
            file_ops.open_settings(f"app:{ident}")
            return ""
        return self.do(ident, command) if ident in self.running else WAIT

    def give(self, ident: str, key: str, files: list) -> str:
        """Files that were let go on the app's tile in the notch (main thread). -> "" it has them, WAIT, else why it couldn't."""
        from mint.tools import mint_apps
        app = mint_apps.get(ident)
        if app is None or not mint_apps.is_on(ident) or mint_apps.why_not(app):
            return "it is switched off" if app is not None else "it isn't installed"
        if ident in self.given_up:
            return STOPS
        now = self.running.get(ident)
        if now is None or not now.ready:     # (one that is only starting may not read yet, and a long line can't wait)
            return WAIT
        if key not in [one.key for one in now.app.files]:
            return "it can't do that"
        return "" if now.send({"type": "files", "do": key, "files": files}) else "it doesn't answer"

    def ask(self, ident: str, command: str, words: str) -> dict:
        """A command that takes words; waits for what the app says it did. Never on the main thread."""
        number, done, answer = next(self._numbers), threading.Event(), {}

        def job() -> None:
            if answer.get("late"):           # (the main thread was busy; the user was told that it failed)
                return
            now = self.running.get(ident)
            if now is None or command not in dict(now.app.takes):
                answer["error"] = "it isn't running" if now is None else "it can't do that"
                done.set()
                return
            now.asked[number] = (done, answer)
            if not now.send({"type": "do", "command": command, "keys": "", "words": words, "ask": number}):
                answer["error"] = "it doesn't answer"
                done.set()
        self.main(job)
        if not done.wait(ANSWER_WAIT):
            answer["late"] = True
        now = self.running.get(ident)
        if now is not None:
            now.asked.pop(number, None)
        text = answer.get("text")
        return {"ok": True, "text": text} if text else {"ok": False, "error": answer.get("error") or "no answer"}

    # --- requests (a socket thread) ---------------------------------------------------------------------------------------------------

    def handlers(self) -> dict:
        return {"mint_apps": self._status, "mint_app": self._do, "mint_app_again": self._again, "open_app": self._open,
                "mint_app_files": self._files}

    def _status(self, request: dict) -> dict:
        apps = {ident: {"pid": now.process.pid, "ready": now.ready, "text": now.words, "needs": list(now.needs),
                        "version": now.app.version, "taken": list(self.taken.get(ident, ()))}
                for ident, now in list(self.running.items())}
        for ident in list(self.given_up):
            apps.setdefault(ident, {"stopped": True})
        for ident in list(self.waiting):
            apps.setdefault(ident, {"ready": False})
        for pid, ident in list(self.ending.items()):
            apps.setdefault(ident, {})["ending"] = pid
        return {"ok": True, "apps": apps, "paused": self.paused}

    def _do(self, request: dict) -> dict:
        if request.get("words"):
            return self.ask(str(request.get("id") or ""), str(request.get("do") or ""), str(request["words"])[:200])
        done, answer = threading.Event(), {}

        def job() -> None:
            answer["error"] = self.do(str(request.get("id") or ""), str(request.get("do") or ""))
            done.set()
        self.main(job)
        if not done.wait(2.0):
            return {"ok": False, "error": "no answer"}
        return {"ok": not answer["error"], "error": answer["error"]}

    def _open(self, request: dict) -> dict:
        """Asked by MintOpener (launcher/opener), which waits 15 s: also while Mint is still starting."""
        ident = str(request.get("id") or "")
        answer = self._once_started(lambda: self.open(ident))
        if answer["error"] == WAIT:
            from mint.tools import file_ops
            self.main(lambda: file_ops.open_settings(f"app:{ident}"))          # (it says there why it doesn't start)
            return {"ok": True}
        return answer

    def _files(self, request: dict) -> dict:
        from mint.tools import mint_apps
        ident, key, files = str(request.get("id") or ""), str(request.get("do") or ""), request.get("files")
        if not isinstance(files, list) or not 0 < len(files) <= mint_apps.FILES_MOST or \
                not all(isinstance(path, str) and path.startswith("/") for path in files):
            return {"ok": False, "error": "no files"}
        return self._once_started(lambda: self.give(ident, key, files))

    def _once_started(self, ask) -> dict:
        """What `ask` says on the main thread; again while the app's program is only starting, OPEN_WAIT at most."""
        until = time.monotonic() + OPEN_WAIT
        while True:
            done, answer = threading.Event(), {}

            def job(done=done, answer=answer) -> None:
                if answer.get("late"):       # (it was told that nothing opened)
                    return
                try:
                    answer["error"] = ask()
                finally:
                    done.set()
            self.main(job)
            if not done.wait(max(0.1, until - time.monotonic())):
                answer["late"] = True
                return {"ok": False, "error": "no answer"}
            error = answer.get("error", "it didn't open")
            if error != WAIT or time.monotonic() > until:
                return {"ok": not error, "error": error}
            time.sleep(0.2)

    def _again(self, request: dict) -> dict:
        self.main(lambda: self.again(str(request.get("id") or "")))
        return {"ok": True}

    # --- life ------------------------------------------------------------------------------------------------------------------------------

    def stop(self) -> None:
        """Lite ends: so do they. Waits for them a moment (their input closes either way)."""
        self.stopped = True
        ending = list(self.running.values())
        self.running.clear()
        for now in ending:
            now.leaving = True
            now.send({"type": "quit"})
            self._hang_up(now)
        until = time.monotonic() + QUIT_WAIT
        for now in ending:
            try:
                now.process.wait(max(0.05, until - time.monotonic()))
            except subprocess.TimeoutExpired:
                now.process.kill()
