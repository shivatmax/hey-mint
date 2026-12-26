# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings on its own, for a Mint whose "Notch and chat" is off (settings "assistant_on").

The voice, the chat, the notch and the jobs are one big process (`python -m mint`), and the Settings window used to live only
there. With Notch and chat off the launcher (launcher/ear) never starts that one; asked for Settings, it starts this:
`python -m mint.app.desk`. It opens the window and is gone soon after the window is closed, so nothing of it stays in memory.
Everything that goes on without the voice (dictation, the clipboard, meetings, files, windows, the Mint apps) is Mint Lite's.

How it ends tells the launcher what to do: ear.UNLOADED (closed: rest), power.SWITCHED_CODE (Notch and chat was switched on: start
Mint, onto Settings), 0 (Quit). It never says that it is "the full Mint" (lite_client.write_mint_pid): Lite keeps all its jobs.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import sys
import threading
import time

log = logging.getLogger("mint.app.desk")

LOOK = 2.0                  # s between two looks at whether it is still needed, once its window is closed
LINGER = 20.0               # s it stays after that (Settings opened again)
MOST = 1800.0               # s it stays at most once closed, whatever is under way: a sign-in nobody finishes, say
HAND_OVER = 180.0           # s that switching Notch and chat on waits for what is under way here ...
DOWNLOAD = 1800.0           # ... and for a download or an install. The page says so meanwhile, with "Start now"
FINISHING = "Settings is finishing something"


def pid_path():
    from mint.app import lite_client
    return lite_client.lite_dir() / "desk.pid"


def running() -> bool:
    """Settings is open in a process of its own (upkeep.py leaves the updates to it)."""
    from mint.app import lite_client
    row = lite_client.read_owner(pid_path())
    return row is not None and row.get("pid") != os.getpid()


def at_work() -> str:
    """What must not be cut off by the window closing ("" = nothing). Only looks at what is loaded already."""
    updater = sys.modules.get("mint.app.updater")
    if updater is not None and updater.at_it():
        return "an update"
    speech = sys.modules.get("mint.voice.local_speech")
    if speech is not None and any(speech.downloading(key) for key in list(speech._jobs)):
        return "a speech model is downloading"
    apps = sys.modules.get("mint.tools.mint_apps")
    if apps is not None and apps.working:
        return "a Mint app is being installed"
    extras = sys.modules.get("mint.core.extras")
    if extras is not None and extras._pending:
        return "a part of Mint is downloading"
    if any(t.name.startswith("settings-") and not t.name.startswith("settings-read-") or t.name.endswith("-sign-in")
           for t in threading.enumerate()):              # (settings-read-: a page only reading what it shows)
        return FINISHING
    return ""


class Desk:
    def __init__(self) -> None:
        self.window = None                   # ui.settings.SettingsWindow
        self.shut_since = 0.0                # when its last window was found closed (0: one is open)
        self.quiet_since = 0.0               # ... and since when nothing is under way either
        self.wanted_since = 0.0              # when Notch and chat was switched on, while something was still under way
        self.observers: list = []

    # --- the window ---------------------------------------------------------------------------------------------------

    def open(self, page=None, anchor: str = "") -> None:
        """Main thread."""
        from mint.ui.settings import SettingsWindow
        if self.window is None:
            self.window = SettingsWindow({"forget_voice": self.forget_voice, "starts_after": self.starts_after,
                                           "start_now": self.start_now})
        self.shut_since = 0.0
        self.window.show(page)
        if anchor:
            self.window.select(page or self.window.page_key, anchor=anchor)

    @staticmethod
    def forget_voice() -> None:
        from mint.voice import voicelock
        voicelock.forget_all()

    @staticmethod
    def any_window() -> bool:
        import AppKit
        return any(w.isVisible() or w.isMiniaturized() for w in AppKit.NSApplication.sharedApplication().windows())

    def look(self, now: float | None = None) -> bool:
        """Every LOOK s: what others changed in the settings, and is it still needed? Ends the process when no window is left
        and nothing is under way. -> whether it goes."""
        from mint.app import power
        from mint.core import prefs
        prefs.check_file()                       # (the menu bar's "Turn on the notch and chat" is Mint Lite's: self.changed hears it)
        now = time.monotonic() if now is None else now
        if power.putting_in():                   # (it ends by itself, and the new Mint opens)
            return False
        if self.wanted_since:
            self.hand_over(now)
        if self.any_window():
            self.shut_since = self.quiet_since = 0.0
            return False
        self.shut_since = self.shut_since or now
        self.quiet_since = 0.0 if at_work() else self.quiet_since or now
        if now - self.shut_since < MOST and (not self.quiet_since or now - self.quiet_since < LINGER):
            return False
        from mint.app import ear
        self.leave(power.SWITCHED_CODE if self.wanted_since else ear.UNLOADED)
        return True

    # --- the end ------------------------------------------------------------------------------------------------------

    def leave(self, code: int) -> None:
        self.pass_on()
        self.tidy()
        logging.shutdown()
        sys.stdout.flush()
        os._exit(code)

    @staticmethod
    def pass_on() -> None:
        """An update that was asked for here and isn't in yet: upkeep.py gets it at the next quiet moment, not in hours."""
        updater = sys.modules.get("mint.app.updater")
        try:
            if updater is not None and updater.asked_for():
                from mint.app import upkeep
                upkeep.soon()
        except Exception:
            log.warning("passing the update on", exc_info=True)

    @staticmethod
    def tidy() -> None:
        try:
            pid_path().unlink(missing_ok=True)
        except OSError:
            pass
        speech = sys.modules.get("mint.voice.local_speech")
        if speech is not None:                   # (a loaded model is freed before the process ends: see main._will_terminate)
            try:
                speech.shutdown()
            except Exception:
                log.debug("speech shutdown", exc_info=True)

    def changed(self, key: str, value) -> None:
        """Any thread: Notch and chat was switched on, here or from anywhere else."""
        if key == "assistant_on" and value:
            from PyObjCTools import AppHelper
            AppHelper.callAfter(AppHelper.callLater, 0.4, self.hand_over)          # (the switch is seen to move)

    def hand_over(self, now: float | None = None) -> None:
        """End, so that the launcher starts Mint - after a download that is under way here, if it doesn't take long."""
        from mint.app import power
        from mint.core import prefs
        now = time.monotonic() if now is None else now
        prefs.check_file()
        if not prefs.assistant():                # (switched back at once)
            self.wanted_since = 0.0
            return
        first, self.wanted_since = not self.wanted_since, self.wanted_since or now
        work = at_work()
        if power.putting_in() or work and now - self.wanted_since < (HAND_OVER if work == FINISHING else DOWNLOAD):
            if first and self.window is not None:
                self.window.refresh(keep_scroll=True)        # (it says what Mint waits for)
            return                               # (look() asks again)
        self.leave(power.SWITCHED_CODE)

    def starts_after(self) -> str:
        """For the page: what Mint waits for before it starts ("" = it isn't waiting)."""
        from mint.core import prefs
        return at_work() if self.wanted_since and prefs.assistant() else ""

    def start_now(self) -> None:
        """The page's button: whatever is under way is left - but not a new Mint that is just going in."""
        from mint.app import power
        if not power.putting_in():
            self.leave(power.SWITCHED_CODE)

    def tick(self, _timer=None) -> None:
        """The timer's block: it has to return nothing, or macOS's side raises and the timer never fires again."""
        self.look()

    # --- the start ----------------------------------------------------------------------------------------------------

    def observe(self, name: str, what, call) -> None:
        from Foundation import NSDistributedNotificationCenter, NSOperationQueue
        self.observers.append(NSDistributedNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
            name, what, NSOperationQueue.mainQueue(), lambda _note: call()))

    @staticmethod
    def post(name: str) -> None:
        from Foundation import NSDistributedNotificationCenter
        NSDistributedNotificationCenter.defaultCenter().postNotificationName_object_userInfo_deliverImmediately_(name, None, None, True)

    def build(self) -> None:
        import AppKit

        from mint.app import ear, lite_client
        from mint.app.main import take_pending_opens
        from mint.core import prefs
        from mint.tools import setup_guide
        prefs.on_change(self.changed)
        setup_guide.set_opener(lambda page, anchor="": self.open(page, anchor))
        for what in ("settings", "console", "talk"):
            self.observe("local.mint.open", what, self.open)
        self.observe("local.mint.reopen", None, self.open)
        self.observers.append(AppKit.NSNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
            AppKit.NSApplicationWillTerminateNotification, None, None, lambda _note: self.tidy()))
        self.post("local.mint.ready")
        self.open()
        self.post("local.mint.opens-ready")
        take_pending_opens(lite_client.lite_dir())       # (Settings, asked for again while this started: it is open)
        self.observers.append(AppKit.NSTimer.scheduledTimerWithTimeInterval_repeats_block_(LOOK, True, self.tick))
        ear.start_heartbeat()


def main() -> int:
    from mint.app import main as app
    if not (sys.stdout is not None and sys.stdout.isatty()):
        app.LOG_DIR.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = app._open_log(app.LOG_DIR / "mint.log")
    import faulthandler
    faulthandler.register(signal.SIGUSR1, file=sys.stderr, all_threads=True)       # (the launcher's watchdog asks for the stacks)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stderr)
    print(f"[Settings on its own {time.strftime('%Y-%m-%d %H:%M:%S')} - Notch and chat is off]", flush=True)
    from mint.app import lite_client
    path = pid_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"pid": os.getpid(), "pstart": lite_client.process_start(os.getpid())}))
    from mint.app import power
    from mint.core import prefs
    from mint.ui import presence as ui
    signal.signal(signal.SIGTERM, lambda *_: ui.quit_app())
    desk = Desk()
    if prefs.assistant():                    # switched on in the moment this started
        desk.leave(power.SWITCHED_CODE)
    ui.run_cocoa(desk.build)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
