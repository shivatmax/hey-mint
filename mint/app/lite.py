# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint Lite: the small resident helper that owns dictation and the clipboard history, so the full Mint (~420 MB: Gemini Live, notch, tools)
only has to be loaded when the user talks to Mint. Started by the Ear at launch (`python -m mint.app.lite`), restarted
by it when it dies, stopped with it; it also exits by itself when its parent is gone.

It owns: the dictation key (hold fn, or the key set in Settings, to dictate; tap twice for hands-free), the live pill,
the speech model on this Mac, pasting and the dictation history - all of it dictation.py, unchanged. Without the full
Mint's echo-cancelled stream the capture uses the plain microphone path (it mixes the channels and levels speech).

The clipboard (L1b): the watcher and the history (clip_tools), the window and its shortcut (clipboard_window, Control-Option-V by
default); window layouts: their shortcuts and the drag to a screen edge (lite_windows); File actions: the wheel (Control-Option-F, file_ops.hotkey) and the full card (Control-Option-Shift-F, file_ops.hotkey_all); the full Mint reads the same history file and asks Lite over the socket to open the window.

Each of the four can be switched off (core/parts.on: Settings ▸ General, or its own page): then its code isn't loaded, its
shortcut and its row in the menu are gone, and nothing watches for it. Lite goes on saying that the job is its own ("owns"), so
that the full Mint doesn't take it over.

Only what these need is imported (AppKit/Quartz, hotkeys, prefs, dictation, dictation_live, local_speech's client, clip_tools,
clipboard_window, safe_paths).
Gemini (the "gemini" engine, AI tidy) imports google.genai on first use. Nothing runs on a short timer: a heartbeat every
30 s, the parent watched by a kernel event, settings.json by a kernel file watch, the socket by a blocked accept().

Ownership (lite_client.py): lite.pid ("owns": dictation, clipboard) + its modification time. The full Mint does those jobs
itself only when no live Lite holds them. lite.sock answers one JSON line per connection: ping, status, open_clipboard,
close_clipboard (meetings come later).
"""

from __future__ import annotations

import atexit
import errno
import functools
import json
import logging
import os
import pathlib
import select
import signal
import socket
import sys
import threading
import time

from mint.app import lite_client

log = logging.getLogger("mint.app.lite")

EXIT_ALREADY_RUNNING = 78          # another Lite holds the key: the Ear tries again later (with its backoff)
MAX_LINE = 2 * 1024 * 1024       # (the names of 500 files)
PING_WAIT = 5.0                    # the ping is answered by the main thread: a wedged main loop fails it
JOBS = ("dictation", "clipboard", "clipboard_key", "files", "meetings", "menubar", "windows")   # what Lite owns (lite.pid): the full Mint does these only when Lite is gone
CLIPBOARD_FILE = pathlib.Path.home() / "Library" / "Application Support" / "Mint" / "clipboard" / "history.json"    # (clipboard.STORE, not imported for this)
KEY_RETRY = (3.0, 10.0, 30.0)  # the full Mint's fallback may still hold the shortcut for a moment after Lite is back


class AlreadyRunning(RuntimeError):
    pass


def _file_ops():
    from mint.tools import file_ops
    return file_ops


def safe(fn, on_error=None):
    """Wrap something handed to the main run loop: an exception there would reach runEventLoop's modal alert. `on_error()` runs
    after a failure (it is logged at warning level)."""
    def run(*args):
        try:
            return fn(*args)
        except Exception:
            log.warning("lite callback %s failed", getattr(fn, "__name__", fn), exc_info=True)
            if on_error is not None:
                try:
                    on_error()
                except Exception:
                    log.debug("lite callback recovery", exc_info=True)
            return None
    run.__wrapped__ = fn
    return run


def say(text: str) -> None:
    print(f"  {time.strftime('%H:%M:%S')} [lite: {text}]", flush=True)


# --- the parent: Lite lives and dies with the Ear -------------------------------------------------------------------

class ParentWatch:
    """Calls `on_gone` once the process that started Lite is gone. A kernel event (kqueue NOTE_EXIT) wakes a blocked
    thread: nothing polls. `gone()` is the same check by getppid (the heartbeat repeats it as a safety net); both take
    the pid source as a parameter so a test can fake it."""

    def __init__(self, on_gone, parent: int | None = None, getppid=os.getppid) -> None:
        self.on_gone = on_gone
        self.getppid = getppid
        self.parent = getppid() if parent is None else parent
        self.fired = False
        self._lock = threading.Lock()

    def watching(self) -> bool:
        return self.parent > 1             # started by launchd (or by hand with no parent): nobody to follow

    def gone(self) -> bool:
        return self.watching() and self.getppid() != self.parent

    def check(self) -> bool:
        if self.gone():
            self.fire()
            return True
        return False

    def fire(self) -> None:
        with self._lock:
            if self.fired:
                return
            self.fired = True
        self.on_gone()

    def start(self) -> None:
        if not self.watching():
            return
        threading.Thread(target=self._wait, daemon=True, name="lite-parent").start()

    def _wait(self) -> None:
        try:
            kq = select.kqueue()
            event = select.kevent(self.parent, filter=select.KQ_FILTER_PROC,
                                  flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT, fflags=select.KQ_NOTE_EXIT)
            kq.control([event], 1, None)         # returns when the parent exits (at once if it already has)
        except OSError as error:
            if error.errno != errno.ESRCH:
                log.warning("parent watch failed: %s", error)
                return                           # the heartbeat's getppid check still covers it
        self.fire()


# --- settings.json: a kernel file watch, no 2 s poll ---------------------------------------------------------------------

class FileWatch:
    """Runs `callback` when the file is written, replaced or removed (the way the Ear watches settings.json)."""

    O_EVTONLY = 0x8000

    def __init__(self, path, callback) -> None:
        self.path, self.callback = str(path), callback

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name="lite-settings").start()

    def _run(self) -> None:
        flags = (select.KQ_NOTE_WRITE | select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME | select.KQ_NOTE_EXTEND
                 | select.KQ_NOTE_ATTRIB)
        kq = select.kqueue()
        while True:
            try:
                fd = os.open(self.path, self.O_EVTONLY)
            except OSError:
                time.sleep(5)                    # no settings.json yet: look again in a while (rare)
                continue
            try:
                event = select.kevent(fd, filter=select.KQ_FILTER_VNODE, flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                                      fflags=flags)
                while True:
                    got = kq.control([event], 1, None)
                    try:
                        self.callback()
                    except Exception:
                        log.debug("settings watch callback", exc_info=True)
                    if got and got[0].fflags & (select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME):
                        break                    # replaced by a new file: watch that one
            except OSError:
                log.debug("settings watch", exc_info=True)
            finally:
                os.close(fd)
            time.sleep(0.2)


# --- lite.sock -------------------------------------------------------------------------------------------------------------

class Server:
    """One JSON line in, one JSON line out, then the connection closes. Owner-only (0600). `handlers` maps a command to
    fn(request: dict) -> dict (runs on the connection's own thread: hop to the main thread for anything with a window)."""

    def __init__(self, path: str, handlers: dict) -> None:
        self.path, self.handlers = path, handlers
        self.sock: socket.socket | None = None

    def start(self) -> None:
        try:
            os.unlink(self.path)                  # a stale socket from a Lite that died (the owner check came first)
        except FileNotFoundError:
            pass
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old = os.umask(0o177)
        try:
            sock.bind(self.path)
        finally:
            os.umask(old)
        os.chmod(self.path, 0o600)
        sock.listen(8)
        self.sock = sock
        threading.Thread(target=self._accept, daemon=True, name="lite-socket").start()

    def _accept(self) -> None:
        while self.sock is not None:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self.handle, args=(conn,), daemon=True, name="lite-request").start()

    def handle(self, conn: socket.socket) -> None:
        with conn:
            try:
                conn.settimeout(2.0)
                data = b""
                while b"\n" not in data and len(data) < MAX_LINE:
                    piece = conn.recv(65536)
                    if not piece:
                        break
                    data += piece
                answer = self.answer(data.split(b"\n", 1)[0])
                conn.sendall((json.dumps(answer) + "\n").encode())
            except OSError:
                pass

    def answer(self, line: bytes) -> dict:
        try:
            request = json.loads(line.decode() or "null")
        except ValueError:
            return {"ok": False, "error": "not JSON"}
        if not isinstance(request, dict):
            return {"ok": False, "error": "not an object"}
        handler = self.handlers.get(str(request.get("cmd") or ""))
        if handler is None:
            return {"ok": False, "error": f"unknown command {request.get('cmd')!r}"}
        try:
            result = handler(request)
        except Exception as error:
            log.exception("lite request %s", request.get("cmd"))
            return {"ok": False, "error": f"{type(error).__name__}: {error}"[:200]}
        return result if isinstance(result, dict) else {"ok": True, "result": result}

    def close(self) -> None:
        sock, self.sock = self.sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


# --- the helper itself -----------------------------------------------------------------------------------------------------

def unfinished_meetings() -> float | None:
    """Meetings whose notes or audio aren't done: how many seconds ago the last of them was touched, None when there are none.
    (Read here, so that the meetings code isn't loaded to ask.)"""
    from mint.core import config
    touched = []
    for meta in config.storage("Meetings").glob("*/meta.json"):
        try:
            if json.loads(meta.read_text()).get("status") in ("recording", "recorded", "transcribing", "failed", "partial"):
                touched.append(max(p.stat().st_mtime for p in (meta, *meta.parent.glob("*.wav"))))
        except (OSError, ValueError, AttributeError):
            continue
    return max(0.0, time.time() - max(touched)) if touched else None


class Lite:
    def __init__(self, getppid=os.getppid, parent: int | None = None, hotkeys_on: bool = True, trusted=None,
                 menubar_on: bool | None = None, bar=None) -> None:
        self.started = time.time()
        self.pid = os.getpid()
        self.hotkeys_on = hotkeys_on
        self.menubar_on = hotkeys_on if menubar_on is None else menubar_on   # (tests keep a real icon out of the user's menu bar)
        self.bar = bar                             # the NSStatusBar (a fake in the tests)
        self.menubar = None                        # menubar.MenuBarItem while the icon is shown
        self.mint_pid = 0                          # the full Mint, once it said so ("face"); 0: not loaded
        self.mint_state = "starting"
        self._mint_watch = 0
        self.hold = None
        self.hot = None
        self.clip_key_ok = True
        self.files_key_ok = True
        self.clip_key = ""
        self.files_pending = []
        self.clip_claim = self.files_claim = True       # (a key not set, or being retried, is still Lite's job)
        self.trusted = trusted or self._trusted
        self.untrusted = False
        self._retry = None
        self.server: Server | None = None
        self.parent = ParentWatch(self.quit, parent=parent, getppid=getppid)
        self.stopped = threading.Event()
        self.running = False                       # the run loop is up (the ping then hops to the main thread)
        self.process_info = None
        self._activity = None
        self._activity_lock = threading.Lock()
        self.heartbeat_mode = ""
        self.closed = False
        self.upkeep = None                         # upkeep.py's process, while it runs
        self.meetings = None                       # lite_meetings.Service; stays once it was needed
        self.running_parts: set = set()            # which of parts.SWITCHED run now (follow_parts)
        self.clipboard_was_off = False             # what was copied then isn't kept, also not when it is on again
        self._parts_lock = threading.Lock()
        self._load_lock = threading.RLock()
        self.windows = None                        # lite_windows.Service: window layouts, their shortcuts, the drag to an edge
        self.apps = None                           # lite_apps.Service: the Mint apps that were added, a program each
        self.handlers = {"ping": self._ping, "status": self._status, "open_clipboard": self._open_clipboard,
                         "close_clipboard": self._close_clipboard, "face": self._face, "work": self._work,
                         **{f"meeting_{what}": functools.partial(self._no_meetings, what) for what in ("start", "stop", "show", "status")}}
        self.pid_file = lite_client.pid_path()

    # --- ownership --------------------------------------------------------------------------------------------------------

    def claim(self) -> None:
        """Write lite.pid (a new file: Mint notices the change at once). Refuses when another live Lite holds it."""
        other = lite_client.read_owner(self.pid_file)
        if other is not None and other.get("pid") != self.pid:
            raise AlreadyRunning(f"Mint Lite is already running (pid {other.get('pid')})")
        self.pid_file.parent.mkdir(parents=True, exist_ok=True)
        first = not getattr(self, "_claimed", False)
        self._claimed = True
        tmp = self.pid_file.with_name(f"lite.pid.{self.pid}")
        tmp.write_text(json.dumps({"pid": self.pid, "ppid": self.parent.parent, "started": self.started,
                                   "owns": self.owned(), "sock": lite_client.sock_path(), "pstart": lite_client.process_start(self.pid)}))
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.pid_file)
        if first:                                  # (a leftover marker of an earlier Lite; not one of this dictation)
            try:
                lite_client.dictating_path().unlink()
            except FileNotFoundError:
                pass

    def owned(self) -> list[str]:
        """What Lite does now: the dictation key, the clipboard and the meetings always; a shortcut's job only while Lite holds
        that key (or is still trying to: the full Mint's fallback lets go of it when it sees the claim)."""
        return [j for j in JOBS if not (j == "clipboard_key" and not self.clip_claim)
                and not (j == "files" and not self.files_claim)
                and not (j == "menubar" and self.menubar is None)
                and not (j == "windows" and self.windows is None)]

    def publish_owns(self) -> None:
        """Write lite.pid again (a new file: Mint looks at once) when what Lite owns changed."""
        try:
            if self.mine() and json.loads(self.pid_file.read_text()).get("owns") != self.owned():
                self.claim()
        except (OSError, ValueError, AlreadyRunning):
            log.debug("publishing what Lite owns", exc_info=True)

    @staticmethod
    def _trusted() -> bool:
        try:
            import ApplicationServices
            return bool(ApplicationServices.AXIsProcessTrusted())
        except Exception:
            return True

    def offer_fn_fix(self) -> None:
        """fn is the dictation key and macOS gives it another job (emoji, input source, its own dictation): one plain question,
        once (voice/fn_key.should_offer remembers the answer). Also when the picker opens after an fn tap (the paste guard)."""
        from mint.voice import fn_key

        def ask(reason):
            if not self._offer_due(reason):
                return
            from mint.ui import fn_offer
            fn_offer.hook(reason)
        fn_key.OFFER_HOOK = ask
        if self.hold is not None and self._dictate_is_fn():
            threading.Timer(4.0, lambda: self.running and self._on_main(self._offer_now)).start()

    @staticmethod
    def _dictate_is_fn() -> bool:
        from mint.core import prefs
        return (prefs.get("shortcuts") or {}).get("dictate") == "fn"

    def _offer_due(self, reason: str) -> bool:
        """Cheap (fn_key only, no AppKit window code): Lite holds the dictation key (the full Mint asks when it holds it) and
        fn still has another job and nothing was answered."""
        from mint.core import prefs
        from mint.voice import fn_key
        return (self.hold is not None and self._dictate_is_fn()
                and fn_key.should_offer((prefs.get("shortcuts") or {}).get("dictate"), reason))

    def _offer_now(self) -> None:
        if not self._offer_due("auto"):
            return
        from mint.ui import fn_offer
        fn_offer.at_start()

    def on_trust_change(self) -> None:
        """Accessibility may have been granted (the welcome window, System Settings): monitors made before it get no events,
        so the keys are registered again - once."""
        if self.untrusted and self.trusted():
            self.untrusted = False
            say("Accessibility granted: the keys are armed")
            self.register()
            if self._dictate_is_fn():
                self._on_main(self._offer_now)         # a permission step just finished: the moment to ask about fn too

    def watch_trust(self) -> None:
        from Foundation import NSDistributedNotificationCenter
        NSDistributedNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
            "com.apple.accessibility.api", None, None, lambda note: self.on_trust_change())

    def mine(self) -> bool:
        try:
            return json.loads(self.pid_file.read_text()).get("pid") == self.pid
        except (OSError, ValueError, AttributeError):
            return False

    def heartbeat(self) -> None:
        """Every 30 s: the heartbeat, a look at the parent and at settings.json (the kernel watch is the main way)."""
        if self.parent.check():
            return
        self._on_main(self.check_mint)
        try:
            if self.mine():
                os.utime(self.pid_file)
            elif lite_client.read_owner(self.pid_file) is None:
                self.claim()                      # the file was deleted: put it back
            else:
                say("another Mint Lite took over; stopping")
                self.quit()
                return
        except OSError:
            log.debug("heartbeat", exc_info=True)
        try:
            from mint.core import prefs
            prefs.check_file()
        except Exception:
            log.debug("settings check", exc_info=True)
        if self.untrusted:
            self.on_trust_change()                 # (the notification may have been missed)
        safe(self.look_after)()
        safe(self.old_copies)()
        safe(self.old_meetings)()
        self.trim()

    TRIM_EVERY = 300.0                             # s between two hand-backs of freed memory (on the heartbeat)

    def trim(self, force: bool = False) -> bool:
        """Hand the memory Python and AppKit freed back to the system. The allocator keeps freed pages: a start-up
        burst (the clipboard history, the meetings folder) or a dictation left Lite at ~110 MB while using ~15 MB.
        malloc_zone_pressure_relief returns the empty pages; at most every TRIM_EVERY, and never while dictating or
        recording (no pause then). -> whether it ran."""
        now = time.monotonic()
        if not force and now - getattr(self, "_trimmed", 0.0) < self.TRIM_EVERY:
            return False
        try:
            if self.activity_wanted():
                return False
        except Exception:
            return False                           # unsure whether a dictation runs: skip (cheap) rather than pause it
        self._trimmed = now
        try:
            import ctypes
            import gc
            gc.collect()
            libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
            libc.malloc_zone_pressure_relief.restype = ctypes.c_size_t
            libc.malloc_zone_pressure_relief.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
            freed = libc.malloc_zone_pressure_relief(None, 0)
            log.debug("trim: %d bytes back", freed)
        except Exception:
            log.debug("trim", exc_info=True)
        return True

    def on_wake(self) -> None:
        """The Mac woke: beat at once (a sleep of minutes is not "gone"), and look at the parent and the settings."""
        self.heartbeat()
        if self.meetings is not None:
            self.meetings.on_wake()

    def watch_wake(self) -> None:
        import AppKit
        center = AppKit.NSWorkspace.sharedWorkspace().notificationCenter()
        self._wake_observer = center.addObserverForName_object_queue_usingBlock_(
            AppKit.NSWorkspaceDidWakeNotification, None, None, lambda note: self.on_wake())

    def start_heartbeat(self):
        """The heartbeat is a timer on the MAIN run loop (not a thread): a Lite whose main thread is wedged stops beating, and
        the Ear (which watches lite.pid's age while the display is awake) stops it so it starts again. Every 30 s, with a
        generous tolerance (the system coalesces it with other wake-ups)."""
        import AppKit
        timer = AppKit.NSTimer.timerWithTimeInterval_repeats_block_(
            lite_client.HEARTBEAT, True, safe(lambda _timer: self.heartbeat()))
        timer.setTolerance_(10.0)
        # Common modes: the beat continues while an open panel runs modally or a menu-bar menu is being tracked (the default
        # mode alone stops then, and the Ear would take a healthy Lite for a wedged one).
        AppKit.NSRunLoop.mainRunLoop().addTimer_forMode_(timer, AppKit.NSRunLoopCommonModes)
        self.heartbeat_mode = str(AppKit.NSRunLoopCommonModes)
        self._timer = timer
        return timer

    def activity_wanted(self) -> bool:
        dictation, meetings = sys.modules.get("mint.voice.dictation"), sys.modules.get("mint.tools.meetings")     # (off: not loaded)
        return bool((dictation is not None and dictation._rec.on) or (meetings is not None and meetings.is_recording()))

    def update_activity(self) -> None:
        """While a dictation or a recording runs, macOS must not nap this process (App Nap would delay the key and the meeting
        watch); the rest of the time it may. Held from the start of either, let go as soon as neither runs."""
        with self._activity_lock:
            want = self.activity_wanted()
            if want and self._activity is None:
                import AppKit
                info = self.process_info or AppKit.NSProcessInfo.processInfo()
                self._activity = info.beginActivityWithOptions_reason_(
                    AppKit.NSActivityUserInitiatedAllowingIdleSystemSleep, "Mint Lite: dictating or recording a meeting")
            elif not want and self._activity is not None:
                import AppKit
                info = self.process_info or AppKit.NSProcessInfo.processInfo()
                info.endActivity_(self._activity)
                self._activity = None

    _marker_lock = threading.Lock()

    def _marker(self, on: bool, retry: bool = False) -> None:
        """lite.dictating exists while the dictation key records: the full Mint then leaves that speech alone. One lock
        for the state change and the audio thread's retry: a retry never writes a marker a stop has just removed."""
        with self._marker_lock:
            if retry and getattr(self, "_want_marker", False) is not True:
                return
            self._marker_locked(on)
        try:
            self.update_activity()
        except Exception:
            log.debug("activity", exc_info=True)

    def _marker_locked(self, on: bool) -> None:
        path = lite_client.dictating_path()
        self._want_marker = on
        if getattr(self, "_marked", None) is on:
            return                                  # (written once per state)
        try:
            if on:
                path.write_text(json.dumps({"pid": self.pid}))
            else:
                path.unlink(missing_ok=True)
            self._marked = on                       # only once it is on disk: a failed write is tried again next time
            self._touched = time.monotonic()
        except OSError:
            log.debug("dictating marker", exc_info=True)

    def touch_marker(self) -> None:
        """Called with every frame of a dictation: the marker's age stays low in a long one (lite_client.dictating treats an old
        one as left over), at most every 30 s, with no timer of its own."""
        now = time.monotonic()
        if now - getattr(self, "_touched", 0.0) < 30.0:
            return
        self._touched = now
        if getattr(self, "_want_marker", False) is not True:
            return                                            # (a frame after the dictation ended)
        if getattr(self, "_marked", None) is not True:     # its write failed when the dictation began: try again
            self._marker(True, retry=True)
            return
        try:
            os.utime(lite_client.dictating_path())
        except OSError:
            pass

    # --- start ----------------------------------------------------------------------------------------------------------------

    def init(self) -> "Lite":
        """Everything except the run loop (also what --selftest and the tests run)."""
        import AppKit

        from mint.core import hotkeys, parts, prefs
        app = AppKit.NSApplication.sharedApplication()
        app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
        from mint.ui import editmenu
        editmenu.install(app)                      # Cmd-V, Cmd-C, Cmd-A, Cmd-Z in the clipboard window's and File Actions' fields
        lite_client._in_lite[0] = True             # (its own holds of the pasteboard lock are not "the full Mint is using it")
        self.claim()
        for key in parts.SWITCHED:
            if parts.on(key):
                self.load(key)
        from mint.app import lite_apps, lite_windows
        if self.hotkeys_on:
            self.hot = hotkeys.HotKeys()
        self.windows = lite_windows.Service(self.hot, say)
        self.handlers.update(self.windows.handlers())
        self.apps = lite_apps.Service(self.hot, say)
        self.windows.added = self.apps             # (their shortcuts come after the layouts')
        self.handlers.update(self.apps.handlers())
        if self.hotkeys_on:
            self.register()
        prefs.on_change(self._prefs_changed)
        self.sync_menubar()
        self.server = Server(lite_client.sock_path(), self.handlers)
        self.server.start()
        return self

    # --- the four apps that can be switched off (parts.SWITCHED) ----------------------------------------------------------

    def _no_meetings(self, what: str, request: dict) -> dict:
        """The full Mint asks about meetings and none were loaded here (Service.handlers() replaces this)."""
        from mint.core import parts
        if parts.on("meetings"):                   # switched on a moment ago
            self.load("meetings")
            return self.handlers[f"meeting_{what}"](request)
        return {"ok": True, "text": parts.off_words("meetings"), **({"recording": False, "phase": ""} if what == "status" else {})}

    def load(self, key: str) -> None:
        """The code of one that is on, set up for this process (first use is not slower then). Any number of times, on any thread."""
        with self._load_lock:
            self._load(key)

    def _load(self, key: str) -> None:
        if key == "clipboard":
            from mint.tools import clipboard as clip_tools
            clip_tools.LITE = True                 # the history's watcher and the window live here; no Mint-only modules
            from mint.ui import clipboard_window  # noqa: F401
        elif key == "speech":
            from mint.voice import dictation
            dictation.NO_SDK = True                # Gemini dictation over plain HTTPS: google.genai (~70 MB) never loads here
            dictation.PILL_ALWAYS = True           # no island here: the pill is the feedback
            dictation._rec.on_change = self._marker
            dictation.LEVEL_HOOK = self.touch_marker
            from mint.voice import (
                dictation_live,  # noqa: F401
                local_speech,  # noqa: F401
            )
        elif key == "files":
            from mint.tools import file_ops  # noqa: F401
        elif key == "meetings" and self.meetings is None:
            from mint.app import lite_meetings
            from mint.tools import meetings
            meetings.LITE = True                   # recordings end in a notes worker, not in this process
            self.meetings = lite_meetings.Service()
            meetings.on_change(self.update_activity)     # a recording (or the end of one) holds / lets go of the no-nap activity
            self.handlers.update(self.meetings.handlers())

    def follow_parts(self) -> None:
        """Start what is on and stop what isn't, as the settings say now. Not on the main thread (a recording takes a moment to
        end); one at a time, so that off and on again ends as it should."""
        from mint.core import parts
        stopped = False
        with self._parts_lock:
            self.clipboard_was_off = self.clipboard_was_off or not parts.on("clipboard")
            for key in parts.SWITCHED:
                want = parts.on(key) and not self.stopped.is_set()
                if want == (key in self.running_parts):
                    continue
                try:
                    (self._start_part if want else self._stop_part)(key)
                except Exception:
                    log.warning("%s: %s", "starting" if want else "stopping", key, exc_info=True)
                (self.running_parts.add if want else self.running_parts.discard)(key)
                stopped = stopped or not want
        if stopped:
            self.trim(force=True)

    def _start_part(self, key: str) -> None:
        self.load(key)
        if key == "clipboard":
            from mint.tools import clipboard as clip_tools
            clip_tools.start_watching(was_off=self.clipboard_was_off)     # the history (also what Mint's clipboard tools read)
        elif key == "speech":
            from mint.voice import dictation
            threading.Thread(target=dictation.expire_audio, daemon=True, name="lite-expire").start()
        elif key == "files" and self.running:
            _file_ops().sync_quick_action()        # Finder's right-click item is back (at a start the full Mint, or setup(), sees to it)
        elif key == "meetings":
            self.meetings.start()                  # calls: detect, offer, record; the notes come from a worker

    def _stop_part(self, key: str) -> None:
        if key == "clipboard":
            from mint.tools import clipboard as clip_tools
            from mint.ui import clipboard_window
            clip_tools.stop_watching()
            clip_tools.HISTORY[:] = [h for h in clip_tools.HISTORY if not h.get("secret")]     # (they were only here)
            self._on_main(clipboard_window.window.close)
        elif key == "speech":
            from mint.voice import dictation, local_speech
            dictation.switched_off()
            if str(dictation._state.get("mode", "idle")) not in ("recording", "writing"):
                local_speech._engine.stop()        # the model goes now, not in a few minutes
        elif key == "files":
            _file_ops().sync_quick_action()        # a job under way goes on
        elif key == "meetings":
            self.meetings.rest()
            self._meetings_at = 0.0                # (whatever is unfinished now is looked at soon: old_meetings)

    COPIES_EVERY = 86400.0                         # s between two looks at what one that is off has kept
    MEETING_RESTS = 180.0                          # s an unfinished meeting is left alone first (meetings.RESUME_AFTER and a bit)
    _copies_at = _meetings_at = 0.0

    def old_copies(self) -> bool:
        """On the heartbeat. How long copies are kept also counts for what was copied before Mint Clipboard was switched off, and
        nothing else looks at that file then. -> whether it looked."""
        from mint.core import parts
        now = time.monotonic()
        if parts.on("clipboard") or (self._copies_at and now - self._copies_at < self.COPIES_EVERY):
            return False
        self._copies_at = now
        try:
            if CLIPBOARD_FILE.stat().st_size <= 2:           # "[]"
                return False
        except OSError:
            return False

        def work() -> None:
            from mint.tools import clipboard as clip_tools
            clip_tools.LITE = True
            clip_tools.expire()
        threading.Thread(target=safe(work), daemon=True, name="lite-old-copies").start()
        return True

    def old_meetings(self) -> bool:
        """The same for Mint Meetings: a recording from before it was switched off still gets its notes (a crash, no network), and
        failed ones don't keep their audio for ever. -> whether there was something."""
        from mint.core import parts
        now = time.monotonic()
        if parts.on("meetings") or (self._meetings_at and now - self._meetings_at < self.COPIES_EVERY):
            return False
        touched = unfinished_meetings()
        if touched is not None and touched < self.MEETING_RESTS:
            return False                           # (just now, or still being written: look again on the next beat)
        self._meetings_at = now
        if touched is None:
            return False

        def work() -> None:
            self.load("meetings")
            from mint.tools import meetings
            meetings.resume_pending()
        threading.Thread(target=safe(work), daemon=True, name="lite-old-meetings").start()
        return True

    def start_background(self) -> None:
        """The threads of a running Lite (not in the tests)."""
        from mint.core import powerstate, prefs
        powerstate.start()                         # the display and screen-lock notices: watchers sleep through the night
        self.parent.start()
        self.watch_wake()
        self.watch_trust()
        self.follow_parts()                        # the clipboard's history, the calls
        FileWatch(prefs.PATH, prefs.check_file).start()
        self.start_heartbeat()
        self.offer_fn_fix()
        self._on_main(self.windows.start)          # (the window shortcuts, unless Rectangle has them)
        self._on_main(self.apps.start)
        self._on_main(self.follow_talk)
        self._trimmed = time.monotonic() - self.TRIM_EVERY + 45   # the first hand-back after the start-up burst

    def register(self) -> None:
        """(Re)register the dictation key and the clipboard shortcut from settings.json (main thread)."""
        from mint.core import hotkeys, parts, prefs
        if self.hold is not None:
            self.hold.stop()
            self.hold = None
        if self.hot is not None:
            self.hot.clear()
        keys = prefs.get("shortcuts") or {}
        self.untrusted = self.hot is not None and not self.trusted()
        if parts.on("speech"):
            self.load("speech")
            from mint.voice import dictation
            self.hold = dictation.register(keys, self.hot)
        else:
            say("dictation is off (Settings > Mint apps)")
        if parts.on("speech") and self.hold is None and not keys.get("dictate") and not keys.get("dictate_toggle"):
            say("no dictation key is set (Settings > Shortcuts)")
        key = keys.get("clipboard") if parts.on("clipboard") else ""
        self.clip_key_ok = self.clip_claim = True
        if key and self.hot is not None:
            from mint.ui import clipboard_window
            self.clip_key_ok = bool(self.hot.register(key, safe(clipboard_window.toggle)))
            if self.clip_key_ok:
                say(f"{hotkeys.display(key)} opens the clipboard")
        # File actions: the wheel on ⌃⌥F (file_ops.hotkey), the full card on ⌃⌥⇧F (file_ops.hotkey_all); both are the "files" job, and
        # neither is registered while the File Actions switch is off (settings "file_actions_on").
        self.files_pending = []
        self.files_key_ok = self.files_claim = True
        if parts.on("files") and self.hot is not None:
            from mint.tools import file_ops
            for name, callback in (("files", safe(file_ops.hotkey)), ("files_all", safe(file_ops.hotkey_all))):
                if keys.get(name):
                    self.files_pending.append((keys[name], callback))
            self.files_pending = [(k, c) for k, c in self.files_pending if not self._register_files_key(k, c)]
            self.files_key_ok = not self.files_pending
        if self.windows is not None:
            self.windows.register()                # after Mint's own: those win (and then the added apps')
        self.clip_key = key or ""
        self.cancel_retry()
        if not (self.clip_key_ok and self.files_key_ok):
            self._schedule_retry(0)
        self.publish_owns()

    def _register_files_key(self, key: str, callback) -> bool:
        from mint.core import hotkeys
        if self.hot.register(key, callback):
            say(f"{hotkeys.display(key)} opens the " + ("full card" if getattr(callback, "__wrapped__", callback) is _file_ops().hotkey_all else "File actions wheel"))
            return True
        return False

    def retry_keys(self) -> None:
        """Register again only the shortcuts that were taken (the dictation hold and the keys that work are not touched)."""
        from mint.core import hotkeys
        if self.hot is None:
            return
        if not self.clip_key_ok and self.clip_key:
            from mint.ui import clipboard_window
            self.clip_key_ok = bool(self.hot.register(self.clip_key, safe(clipboard_window.toggle)))
            if self.clip_key_ok:
                say(f"{hotkeys.display(self.clip_key)} opens the clipboard")
        self.files_pending = [(k, c) for k, c in self.files_pending if not self._register_files_key(k, c)]
        self.files_key_ok = not self.files_pending

    def cancel_retry(self) -> None:
        timer, self._retry = self._retry, None
        if timer is not None:
            timer.cancel()

    def _schedule_retry(self, attempt: int) -> None:
        """A shortcut was taken: most likely the full Mint's fallback, which lets go as soon as it sees Lite. One timer at a
        time, at most len(KEY_RETRY) tries, then it stays as it is until the settings change."""
        if self.stopped.is_set():
            return
        if attempt >= len(KEY_RETRY):
            # Nothing frees them (another app holds them): they are not Lite's job; the full Mint holds them if it can.
            self.clip_claim, self.files_claim = self.clip_key_ok, self.files_key_ok
            self.publish_owns()
            return
        from PyObjCTools import AppHelper

        @safe
        def again():
            self._retry = None
            if self.stopped.is_set():
                return
            try:
                self.retry_keys()
            finally:
                if not (self.clip_key_ok and self.files_key_ok):
                    self._schedule_retry(attempt + 1)
        timer = threading.Timer(KEY_RETRY[attempt], lambda: AppHelper.callAfter(again))
        timer.daemon = True
        self._retry = timer
        timer.start()

    # --- the menu bar item (main thread) ----------------------------------------------------------------------------------

    def menu_hooks(self) -> dict:
        """What the menu's rows do. Talk and Settings ask the Ear (through the full Mint when it is up) - they load the full
        Mint when it is resting; Clipboard and File actions are Lite's own windows; Quit ends the whole app."""
        from mint.tools import file_ops

        def clipboard() -> None:
            from mint.ui import clipboard_window
            clipboard_window.show()
        return {"talk": safe(lambda: file_ops._post_open("talk")),
                "stop": safe(lambda: file_ops._post_open("stop")),
                "answer": safe(lambda: file_ops._post_open("answer")),
                "result": safe(lambda: file_ops._post_open("result")),
                "clipboard": safe(clipboard),
                "files": safe(file_ops.hotkey),
                "window": safe(lambda key: self.windows.press(key)),
                "window_settings": safe(lambda: file_ops.open_settings("windows")),
                "notes": safe(self.open_notes),
                "record": safe(self.toggle_recording),
                "chat": safe(lambda: file_ops._post_open("console")),
                "sleep": safe(lambda: file_ops._post_open("sleep")),
                "restart": safe(lambda: self.post_note("local.mint.restart")),
                "more_settings": safe(lambda: file_ops.open_settings("general")),
                "log": self._background(lambda: self.open_log()),
                "report": self._background(lambda: self.report_problem()),
                "pause": safe(self.toggle_pause),
                "mic_on": safe(self.mic_on),
                "settings": safe(lambda: file_ops.open_settings("general")),
                "customize_notch": safe(lambda: file_ops.open_settings("notch_board")),
                "voice_on": safe(self.voice_on),
                "talk_on": safe(self.talk_on),
                "quit": safe(self.quit_app)}

    @staticmethod
    def _background(call):
        """A menu row whose work (a subprocess, the log excerpt) must not hold the main thread: it runs on a thread."""
        def run():
            threading.Thread(target=safe(call), daemon=True, name="lite-menu").start()
        return run

    def sync_menubar(self) -> None:
        """Show or hide the icon: shown unless the user turned it off (pref menubar_icon). Lite is the one owner - the
        full Mint draws no icon of its own while this one is listed in lite.pid's "owns"."""
        if threading.current_thread() is not threading.main_thread() and self.running:
            from PyObjCTools import AppHelper
            AppHelper.callAfter(safe(self.sync_menubar))
            return
        from mint.core import prefs
        want = self.menubar_on and prefs.get("menubar_icon") is not False and not self.stopped.is_set()
        if want and self.menubar is None:
            from mint.ui import menubar
            self.menubar = menubar.MenuBarItem(self.menu_hooks(), bar=self.bar, paused=self.paused,
                                            recording=self.recording_seconds, usage=self.usage_line,
                                            check=self.check_mint, mic=self.mic_enabled, hidden=self.stay_hidden,
                                            work=lite_client.read_work, talk=prefs.assistant, voice=prefs.voice)
            self.publish_owns()                    # the full Mint must know the icon is Lite's BEFORE it can be seen
            try:
                self.menubar.show()
            except Exception:
                log.warning("menu bar icon would not show; the full Mint keeps its own", exc_info=True)
                self.menubar = None
                self.publish_owns()                # give the icon back, or nobody draws one
                return
            self.menubar.set_state(self.mint_state, self.mint_pid > 0)
            self.adopt_mint()
            self.announce_menubar()
        elif not want and self.menubar is not None:
            self.menubar.hide()
            self.menubar = None
        elif self.menubar is not None:
            self.menubar.refresh()                 # (the face / glyph pref may have changed)
        self.publish_owns()

    @staticmethod
    def mic_enabled() -> bool:
        from mint.core import prefs
        return prefs.get("mic") is not False

    @staticmethod
    def stay_hidden() -> bool:
        from mint.core import prefs
        return bool(prefs.get("stay_hidden"))

    def mic_on(self) -> None:
        """"Turn microphone on": the same setting as Settings' (pref "mic"). The full Mint, when up, follows it by itself
        (set_paused); with only the Ear running its settings.json watch restarts the listener."""
        from mint.core import prefs
        prefs.set("mic", True)
        if self.menubar is not None:
            self.menubar.refresh()

    def voice_on(self) -> None:
        """"Turn voice on": the switch in Settings ▸ General, and its microphone. Followed like mic_on."""
        from mint.core import prefs
        prefs.hear_again()
        if self.menubar is not None:
            self.menubar.refresh()

    @staticmethod
    def talk_on() -> None:
        """"Turn on the notch and chat": the switch in Settings ▸ General. The Ear sees settings.json change and starts Mint."""
        from mint.core import prefs
        prefs.set("assistant_on", True)

    def follow_talk(self) -> None:
        """Main thread, at start and when the switch moves. While Notch and chat is off Finder's "Mint File Actions" is Lite's to
        answer (the full Mint does it otherwise)."""
        from mint.core import prefs
        if prefs.assistant():
            _file_ops().stop_listening()
        else:
            _file_ops().setup()

    def look_after(self) -> bool:
        """On the heartbeat. While Notch and chat is off nobody else looks for new versions or removes old recordings: a small
        process does it twice a day in a quiet moment, and ends (upkeep.py). -> whether it was started now."""
        from mint.core import prefs
        if prefs.assistant() or not self.parent.watching():
            return False
        if self.upkeep is not None:
            if self.upkeep.poll() is None:
                return False
            self.upkeep = None
        from mint.app import upkeep
        if not upkeep.due(self.idle()) or self.activity_wanted():
            return False
        upkeep.stamp().touch()
        import subprocess
        try:
            out = sys.stdout.fileno()              # lite.log
        except (AttributeError, OSError, ValueError):
            out = None
        self.upkeep = subprocess.Popen([sys.executable, "-m", "mint.app.upkeep", str(self.parent.parent)], stdin=subprocess.DEVNULL,
                                       stdout=out, stderr=out, start_new_session=True)   # (installing a new Mint it outlives this Lite)
        return True

    @staticmethod
    def idle() -> float:
        """Seconds since somebody touched the Mac."""
        import Quartz
        return float(Quartz.CGEventSourceSecondsSinceLastEventType(Quartz.kCGEventSourceStateCombinedSessionState,
                                                                   Quartz.kCGAnyInputEventType))

    @staticmethod
    def pause_flag():
        """The file automations.py keeps "pause everything" in (automations.halted() reads it; it survives a restart)."""
        from mint.core import config
        return config.PROJECT_ROOT / "automation-state" / "paused-everything"

    def paused(self) -> bool:
        try:
            return self.pause_flag().exists()
        except OSError:
            return False

    def toggle_pause(self) -> None:
        """Pause or resume everything Mint does by itself. The full Mint up: it does it (it also stops running jobs and
        sub-agents); either way Lite writes or removes the flag itself, which is all a resting Mint needs (it finds it at start)."""
        on = not self.paused()
        loaded = self.mint_loaded()
        path = self.pause_flag()
        if on:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"at": time.time(), "source": "menu bar (Lite)"}))
        else:
            path.unlink(missing_ok=True)
        if loaded:                                 # the full Mint also stops running jobs; its follow_flag settles any race
            _file_ops()._post_open("pause" if on else "resume")
        if self.menubar is not None:
            self.menubar.refresh()                 # the icon dims (or not) at once

    @staticmethod
    def post_note(name: str, what=None) -> None:
        from Foundation import NSDistributedNotificationCenter
        NSDistributedNotificationCenter.defaultCenter().postNotificationName_object_userInfo_deliverImmediately_(
            name, what, None, True)

    def announce_menubar(self) -> None:
        """The icon is shown and lite.pid says it is Lite's: the full Mint drops its fallback icon at once, and the Ear its
        small one (never two icons, and not for the 2 s of the full Mint's poll)."""
        self.post_note("local.mint.lite-owns-menubar")

    def usage_line(self) -> str:
        return lite_client.read_usage() if self.mint_loaded() else ""

    def check_mint(self) -> None:
        """Is the full Mint still there? One kill(pid, 0): when its exit watch could not be set (anything but "already
        gone"), when the menu opens and on Lite's heartbeat - no timer of its own."""
        pid = self.mint_pid
        if pid > 0 and not lite_client.alive(pid):
            self.mint_gone(pid)

    def mint_loaded(self) -> bool:
        """The full Mint is up: it said so ("face"), or its own pid file names a live process (a Lite that just restarted)."""
        return (self.mint_pid > 0 and lite_client.alive(self.mint_pid)) or bool(lite_client.mint_running())

    def adopt_mint(self) -> None:
        """A full Mint that was running before this Lite: show it as up at once (its state follows with its next push)."""
        pid = lite_client.mint_running()
        if pid and not self.mint_pid:
            self.mint_is(pid, self.mint_state)

    def recording_seconds(self):
        try:
            meetings = sys.modules.get("mint.tools.meetings")
            return meetings.elapsed() if meetings is not None and meetings.is_recording() else None
        except Exception:
            return None

    def toggle_recording(self) -> None:
        """Record meeting / Stop recording: Lite owns the meetings, so it does it (off the main thread: starting takes a moment)."""
        if self.meetings is None:
            return
        if self.recording_seconds() is None:
            self.meetings.record()                        # (says in the pill why, when it does not start)
            return
        threading.Thread(target=safe(lambda: self.meetings.cmd_stop({})), daemon=True, name="lite-record").start()

    @staticmethod
    def open_log() -> None:
        import subprocess
        from pathlib import Path
        subprocess.run(["open", "-a", "Console", str(Path.home() / "Library" / "Logs" / "Mint" / "mint.log")], check=False)

    @staticmethod
    def report_problem() -> None:
        from mint.app import report
        report.open_issue()

    @staticmethod
    def open_notes() -> None:
        """Mint's Notes window (meetings by day); it only reads the notes files, so Lite opens it itself."""
        from mint.ui import meeting_notes_window
        meeting_notes_window.open_notes()

    def quit_app(self) -> None:
        """Quit Hey Mint: ask the Ear (the app) to quit - it stops this Lite and the full Mint. Started by hand (no Ear): quit
        Lite itself."""
        try:
            import AppKit
            app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(self.parent.parent) \
                if self.parent.watching() else None
            if app is not None and app.terminate():
                return
        except Exception:
            log.debug("asking the Ear to quit", exc_info=True)
        self.quit()

    def _work(self, _request: dict) -> dict:
        """What stopping this Lite now would cut off (updater.lite_work, upkeep.hold): {"what": "" or a few words}."""
        if self.activity_wanted():
            return {"ok": True, "what": "dictating or recording"}
        meetings = sys.modules.get("mint.tools.meetings")
        if meetings is not None and meetings.busy():
            return {"ok": True, "what": "writing meeting notes"}
        files = sys.modules.get("mint.tools.file_ops")
        if files is not None and files.running():
            return {"ok": True, "what": "working on files"}
        if self.apps is not None and self.apps.at_work():
            return {"ok": True, "what": "a Mint app is making files, or paused while it does"}
        return {"ok": True, "what": ""}

    def _face(self, request: dict) -> dict:
        """The full Mint says what it is doing ({"state", "pid"}); Lite draws it on the one icon."""
        from mint.ui import menubar
        state, pid = request.get("state"), request.get("pid")
        if state not in menubar.FACES or not isinstance(pid, int) or pid <= 1 or not lite_client.alive(pid):
            return {"ok": False, "error": "bad face"}
        self._on_main(lambda: self.mint_is(pid, state))
        return {"ok": True}

    def _on_main(self, call) -> None:
        """Run `call` on the main thread; with no run loop yet (the tests, --selftest) right here."""
        if not self.running:
            safe(call)()
            return
        from PyObjCTools import AppHelper
        AppHelper.callAfter(safe(call))

    def mint_is(self, pid: int, state: str) -> None:
        """Main thread. The full Mint (pid) is up and in `state`; a kernel event tells us when it is gone."""
        self.mint_pid, self.mint_state = pid, state
        if self.menubar is not None:
            self.menubar.set_state(state, True)
        if self._mint_watch != pid:
            self._mint_watch = pid
            threading.Thread(target=self._wait_mint, args=(pid,), daemon=True, name="lite-mint-exit").start()

    def _wait_mint(self, pid: int) -> None:
        try:
            kq = select.kqueue()
            kq.control([select.kevent(pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                                      fflags=select.KQ_NOTE_EXIT)], 1, None)       # returns when it exits (at once if it has)
        except OSError as error:
            if error.errno != errno.ESRCH:
                log.warning("full Mint watch failed: %s", error)
                return
        self._on_main(lambda: self.mint_gone(pid))

    def mint_gone(self, pid: int) -> None:
        if pid != self.mint_pid:
            return                                 # (a newer Mint took over)
        self.mint_pid, self.mint_state, self._mint_watch = 0, "starting", 0
        if self.menubar is not None:
            self.menubar.set_state("sleeping", False)

    def _prefs_changed(self, key: str, value) -> None:
        if key in ("menubar_icon", "menubar_face", "mic", "voice_on", "stay_hidden", "assistant_on"):
            from PyObjCTools import AppHelper
            AppHelper.callAfter(safe(self.sync_menubar))
        if key == "assistant_on":
            AppHelper.callAfter(safe(self.follow_talk))
        from mint.core import parts
        if key in parts.SWITCHED.values() or key == parts.PREF:       # (installed by itself: its switch may be on already)
            threading.Thread(target=safe(self.follow_parts), daemon=True, name="lite-parts").start()
        elif key.startswith("clipboard_") and "mint.tools.clipboard" in sys.modules and parts.on("clipboard"):
            sys.modules["mint.tools.clipboard"].rule_changed(key)
        if key == "shortcuts" or key in parts.SWITCHED.values() or key == parts.PREF:
            from PyObjCTools import AppHelper
            AppHelper.callAfter(safe(self.register, on_error=self.publish_owns))
        if (key.startswith("window_") or key in ("mint_parts", "notch_mode", "notch_drag_windows")) and self.windows is not None:
            from PyObjCTools import AppHelper
            AppHelper.callAfter(safe(lambda: self.windows.prefs_changed(key)))
        elif key == "mint_apps" and self.apps is not None:
            from PyObjCTools import AppHelper
            AppHelper.callAfter(safe(self.apps.prefs_changed))
        elif key in ("voice", "voice_loudness", "voice_on", "assistant_on") and self.apps is not None:
            from PyObjCTools import AppHelper
            AppHelper.callAfter(safe(self.apps.voice_changed))

    # --- requests -----------------------------------------------------------------------------------------------------------

    def _ping(self, request: dict) -> dict:
        """Alive. Once the run loop is up it is answered BY the main thread (the Ear asks before it stops a Lite that has not
        beaten): a thread answering would prove nothing about a wedged main loop."""
        answer = {"ok": True, "pid": self.pid, "time": time.time()}
        if not self.running:
            return answer
        from PyObjCTools import AppHelper
        done = threading.Event()
        AppHelper.callAfter(lambda: done.set())
        return answer if done.wait(PING_WAIT) else {"ok": False, "error": "the main thread does not answer"}

    def model_loaded(self) -> bool:
        local_speech = sys.modules.get("mint.voice.local_speech")
        if local_speech is None:
            return False
        engine = local_speech._engine
        try:
            proc = engine.proc
            return bool(proc is not None and proc.poll() is None and engine.model_id)
        except Exception:
            return False

    def _open_clipboard(self, request: dict) -> dict:
        from mint.core import parts
        if not parts.on("clipboard"):
            return {"ok": False, "error": parts.off_words("clipboard")}
        from mint.ui import clipboard_window
        clipboard_window.show()                    # (hops to the main thread itself)
        return {"ok": True}

    def _close_clipboard(self, request: dict) -> dict:
        from PyObjCTools import AppHelper
        clipboard_window = sys.modules.get("mint.ui.clipboard_window")
        if clipboard_window is not None:
            AppHelper.callAfter(clipboard_window.window.close)
        return {"ok": True}

    def _meeting_line(self) -> str:
        meetings = sys.modules.get("mint.tools.meetings")
        return meetings.phase() if meetings is not None else ""

    def _status(self, request: dict) -> dict:
        from mint.core import prefs
        clip_tools, clipboard_window, dictation = (sys.modules.get(f"mint.{name}") for name in
                                                   ("tools.clipboard", "ui.clipboard_window", "voice.dictation"))
        mode = str(dictation._state.get("mode", "idle")) if dictation is not None else "off"
        return {"ok": True, "pid": self.pid, "uptime": round(time.time() - self.started, 1),
                "dictating": bool((dictation is not None and dictation.capturing()) or mode in ("recording", "writing")), "mode": mode,
                "model_loaded": self.model_loaded(), "key": str((prefs.get("shortcuts") or {}).get("dictate") or ""),
                "owns": list(JOBS), "meeting": self._meeting_line(), "clipboard_entries": len(clip_tools.HISTORY) if clip_tools is not None else 0,
                "clipboard_window": bool(clipboard_window is not None and clipboard_window.window.panel is not None
                                         and clipboard_window.window.panel.isVisible())}

    # --- end ----------------------------------------------------------------------------------------------------------------

    def cleanup(self) -> None:
        """Idempotent: the files go, the speech helper stops. A Lite that was replaced leaves the new one's files alone."""
        if self.closed:
            return
        self.closed = True
        self.stopped.set()
        self.cancel_retry()
        if self.upkeep is not None and self.upkeep.poll() is None:
            self.upkeep.terminate()                # Quit Hey Mint is all of it. (Putting a new Mint in, it doesn't listen.)
        if self.hold is not None:
            try:
                self.hold.stop()
            except Exception:
                pass
        if self.windows is not None:
            self.windows.stop()
        if self.apps is not None:
            self.apps.stop()
        if self._parts_lock.acquire(timeout=20):   # (one that is being switched off: its recording is just ending)
            self._parts_lock.release()
        if self.meetings is not None:
            self.meetings.stop()                   # a recording in progress ends properly; its notes follow
        try:
            file_ops = _file_ops()
            file_ops.stop_all()                    # File Actions workers must not outlive the Lite that has their window
        except Exception:
            log.debug("stopping the file workers", exc_info=True)
        if self.server is not None:
            mine = self.mine()
            self.server.close()
            if mine:
                try:
                    os.unlink(self.server.path)
                except OSError:
                    pass
        if self.mine():
            for path in (self.pid_file, lite_client.dictating_path()):
                try:
                    path.unlink()
                except OSError:
                    pass
        if "mint.voice.local_speech" in sys.modules or any(m.endswith("local_speech") for m in sys.modules):
            try:
                from mint.voice import local_speech
                local_speech._engine.stop()
            except Exception:
                pass

    def quit(self) -> None:
        """Stop for good (SIGTERM, the parent died, another Lite took over). From any thread. A recording in progress is
        stopped properly first (up to ~20 s); the process is gone at the latest after the grace below."""
        say("stopping")
        grace = 25.0 if self.recording_now() else 3.0
        timer = threading.Timer(grace, lambda: os._exit(0))        # (the run loop may never get to it)
        timer.daemon = True
        timer.start()
        self.cleanup()
        try:
            from PyObjCTools import AppHelper
            AppHelper.callAfter(lambda: __import__("AppKit").NSApplication.sharedApplication().terminate_(None))
        except Exception:
            os._exit(0)

    def watch_sigterm(self) -> None:
        """SIGTERM (the Ear quitting, logout, `kill`) stops Lite cleanly. A Python signal handler only runs when the main thread
        runs Python, and this one sits in the Cocoa run loop with nothing to do: the signal is read from a pipe by a blocked
        thread instead (set_wakeup_fd), so nothing polls and nothing has to wake the main thread."""
        read, write = os.pipe()
        os.set_blocking(write, False)
        signal.signal(signal.SIGTERM, lambda *_: None)      # (installs the C handler that writes to the pipe)
        signal.set_wakeup_fd(write)

        def wait() -> None:
            while True:
                data = os.read(read, 16)
                if not data:
                    return
                if signal.SIGTERM in data:
                    self.quit()
                    return
        threading.Thread(target=wait, daemon=True, name="lite-sigterm").start()

    def recording_now(self) -> bool:
        """A recording runs, or is just starting or ending."""
        try:
            meetings = sys.modules.get("mint.tools.meetings")
            return meetings is not None and bool(meetings.is_recording() or meetings._rec)
        except Exception:
            return False

    def run(self) -> int:
        from PyObjCTools import AppHelper
        atexit.register(self.cleanup)
        self.watch_sigterm()
        from mint.core import pools
        pools.install_thread_pools()               # a thread's AppKit calls leave autoreleased objects nobody frees
        self.start_background()
        self.running = True
        say(f"ready (pid {self.pid})")
        AppHelper.runEventLoop(installInterrupt=True)
        return 0


# --- --selftest: everything but the run loop, then the numbers -----------------------------------------------------------------

HEAVY_NAMES = {"llm", "video", "tidy", "work_tools", "runtime", "skillbook", "session", "notch", "tools", "registry", "vision", "harness", "harness_tools", "extra_tools", "live", "main",
               "island", "hud", "orb", "chat", "settings", "memory", "conversation", "notch_board", "notch_studio"}


def heavy_loaded() -> list[str]:
    """The modules Lite must never carry that are loaded now: Gemini, the live session, the notch, the tools, vision... (by
    their last name, in the flat layout and the packaged one; a package called "tools" is only a folder)."""
    found = []
    for name, module in sorted(sys.modules.items()):
        if name == "google.genai" or name.startswith("google.genai."):
            found.append(name)
        elif name.startswith("mint.") and name.rsplit(".", 1)[-1] in HEAVY_NAMES and not hasattr(module, "__path__"):
            found.append(name)
    return found


def footprint_mb() -> float | None:
    """This process's physical footprint in MB (what Activity Monitor calls "Memory": dirty and compressed pages, not the
    shared frameworks that ru_maxrss counts). proc_pid_rusage, RUSAGE_INFO_V2."""
    import ctypes
    try:
        buf = (ctypes.c_uint64 * 40)()                     # rusage_info_v2: ri_phys_footprint is word 9
        if ctypes.CDLL("/usr/lib/libproc.dylib").proc_pid_rusage(os.getpid(), 2, buf) != 0:
            return None
        return round(buf[9] / (1024 * 1024), 1)             # (uuid: 2 words) + user, system, pkg idle, interrupt, pageins, wired, resident, then it
    except Exception:
        return None


def selftest() -> int:
    """Initialise Lite in a scratch folder (nothing of the user's is touched, no run loop, no sound) and print what it
    costs: peak and current memory, the module count, and which heavy modules got in (there must be none)."""
    import resource
    import tempfile
    with tempfile.TemporaryDirectory(prefix="mint-lite-") as scratch:
        os.environ["MINT_LITE_DIR"] = scratch
        lite = Lite(hotkeys_on=True).init()
        try:
            def mb():
                return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)     # bytes on macOS
            idle = mb()
            names = sorted(sys.modules)
            heavy = heavy_loaded()
            answer = lite_client.ping(path=lite.server.path)
            report = {"maxrss_mb": round(idle, 1), "footprint_mb": footprint_mb(), "modules": len(names), "heavy": heavy, "ping": answer}
            if "--window" in sys.argv:
                from pathlib import Path

                from mint.tools import clipboard as clip_tools
                from mint.ui import clipboard_window
                clip_tools.STORE = Path(scratch) / "clipboard"        # (not the user's history)
                clip_tools._load()
                clipboard_window.window._build()        # built, never shown: what the first Control-Option-V adds
                report["with_clipboard_window_mb"] = round(mb(), 1)
                report["heavy_after_window"] = heavy_loaded()
            report["mint_modules"] = [n for n in names if n.startswith("mint")]
            print(json.dumps(report))
        finally:
            lite.cleanup()
    return 0


LOG_MAX = 2 * 1024 * 1024


def log_to_file() -> str:
    """No terminal (started by the Ear): everything printed goes to ~/Library/Logs/Mint/lite.log (kept to ~4 MB: the
    last one is lite.log.1). Mint's own mint.log is rotated by Mint, so Lite does not share it."""
    from pathlib import Path
    folder = Path.home() / "Library" / "Logs" / "Mint"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "lite.log"
    try:
        if path.stat().st_size > LOG_MAX:
            os.replace(path, folder / "lite.log.1")
    except OSError:
        pass
    sys.stdout = sys.stderr = open(path, "a", buffering=1, encoding="utf-8", errors="replace")
    print(f"\n==== Mint Lite started {time.strftime('%Y-%m-%d %H:%M:%S')} (pid {os.getpid()}) ====", flush=True)
    return str(path)


SPARE, AGAIN = "MallocSpaceEfficient", "MINT_LITE_AGAIN"


def spare_memory() -> None:
    """Start over in the mode macOS runs its own small background services in: its allocator then keeps few freed pages and
    small gaps (after a dictation 44 MB -> 37, after the first start of an update, which compiles everything, 108 -> 40).
    macOS reads it before Python begins, so this process replaces itself, once: same pid, same command line. What Lite
    starts doesn't get it. A macOS that doesn't know it changes nothing."""
    done = os.environ.pop(AGAIN, None)
    if os.environ.pop(SPARE, None) is not None or done:
        return
    try:
        os.execve(sys.executable, sys.orig_argv, {**os.environ, SPARE: "1", AGAIN: "1"})
    except OSError:
        log.debug("Mint Lite goes on as it is", exc_info=True)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--selftest" in argv:
        return selftest()
    other = lite_client.read_owner()                # before AppKit, the log file or anything else: ~80 MB and 0.3 s saved
    if other is not None and other.get("pid") != os.getpid():
        print(f"Mint Lite is already running (pid {other.get('pid')})", file=sys.stderr)
        return EXIT_ALREADY_RUNNING
    if not (sys.stdout is not None and sys.stdout.isatty()):
        log_to_file()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        stream=sys.stderr)
    try:
        lite = Lite().init()
    except AlreadyRunning as error:
        say(str(error))
        return EXIT_ALREADY_RUNNING
    return lite.run()


if __name__ == "__main__":
    spare_memory()
    raise SystemExit(main())
