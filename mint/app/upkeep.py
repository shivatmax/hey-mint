# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What the full Mint looks after by itself, for a Mint whose "Notch and chat" is off: new versions of Mint and of the Mint apps, and
old recordings that have to go. Mint Lite starts it (lite.look_after) twice a day while nobody is at the Mac:
`python -m mint.app.upkeep <the launcher's pid>`. It does it once and ends, so none of it stays in memory."""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import time

log = logging.getLogger("mint.app.upkeep")

IDLE = 10 * 60.0                # s without anybody at the Mac: a quiet moment (updater.IDLE; that module is not for Mint Lite)
EVERY = 12 * 3600.0             # s between two runs ...
AGAIN = 3600.0                  # ... but a new Mint that couldn't go in just then is tried again after this
AT_LAST = 36 * 3600.0           # ... and after this long it doesn't wait for a quiet moment (an update still does)


def stamp():
    from mint.app import lite_client
    return lite_client.lite_dir() / "upkeep.last"


def due(idle: float, now: float | None = None) -> bool:
    """Is it time? `idle`: s since somebody touched the Mac."""
    now = time.time() if now is None else now
    try:
        ago = now - stamp().stat().st_mtime
    except OSError:
        ago = EVERY           # never ran: the first quiet moment
    if ago < 0:                                                  # (the clock was put back)
        ago = EVERY
    return ago >= AT_LAST or (ago >= EVERY and idle >= IDLE)


def soon(wait: float = 0.0) -> None:
    """Due at the first quiet moment after `wait` s, not in hours."""
    when = time.time() - EVERY + wait
    try:
        stamp().touch()
        os.utime(stamp(), (when, when))
    except OSError:
        log.debug("upkeep stamp", exc_info=True)


def steps() -> list:
    """(what, call), each on its own: one that fails doesn't stop the others."""
    def old_dictations() -> None:
        from mint.voice import dictation
        dictation.expire_audio()

    def old_meetings() -> None:
        from mint.tools import meeting_window
        meeting_window.sweep()

    def minutes() -> None:
        from mint.tools import meeting_context, minutes
        minutes.update_recent()
        meeting_context.reindex_all()

    def screen_memory() -> None:
        from mint.knowledge import screen_memory
        if (screen_memory.DIR / "memory.db").exists():
            screen_memory._prune_once()

    def timeline() -> None:
        from mint.knowledge import timeline
        timeline.prune()

    def old_files() -> None:
        from mint.core import housekeeping
        housekeeping.run()

    def apps() -> None:
        from mint.app import updater
        from mint.tools import mint_apps
        mint_apps.keep_up(updater.away)
    return [("old dictations", old_dictations), ("old meetings", old_meetings), ("the day's minutes", minutes),
            ("the screen memory", screen_memory), ("the timeline", timeline), ("old files", old_files), ("the Mint apps", apps)]


def launcher(pid: int, app) -> int:
    """`pid` if that process is this app's launcher, else 0: it is told to quit for an update."""
    if pid <= 1 or app is None:
        return 0
    command = subprocess.run(["/bin/ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return pid if command.startswith(str(app) + "/Contents/MacOS/") else 0


def hold() -> str:
    """Why a new Mint can't go in right now ("" = it can). Asked when it is downloaded: that takes minutes, and somebody may
    have come back, opened Settings, or switched things meanwhile. Installing it stops everything of Mint that runs."""
    from mint.app import desk, lite_client, updater
    from mint.core import prefs
    prefs.check_file()
    if prefs.assistant() or lite_client.mint_running():
        return "Notch and chat is on: the full Mint updates itself"
    if not (updater.auto() or updater.asked_for()):
        return "automatic updates were switched off"
    if desk.running():
        return "Settings is open"
    if not updater.idle_enough():
        return "somebody is at the Mac"
    if lite_client.read_owner() is not None:
        work = lite_client.request("work", 3.0)
        if not work.get("ok"):
            return "Mint Lite doesn't answer"               # (it may be recording)
        return str(work.get("what") or "")
    return ""


def update(pid: int) -> str:
    """A new Mint: found, downloaded and checked now, put in when nobody is at the Mac (else at the next run). With automatic
    updates off, only one that was asked for (Settings ▸ Updates, closed before it was in)."""
    from mint.app import updater
    app = updater.running_app()
    asked = updater.asked_for()
    if not (updater.packaged(app)[0] and (updater.auto() or asked)):
        return "off"
    updater.sweep_stale(keep=str(updater._load().get("latest") or ""))
    updater.check(now=True, background=False)
    offer = updater._offer
    if offer is None:
        if asked and updater.progress()["status"] == "error":
            return "later"                       # offline, say
        if asked:
            updater._save(requested=None)        # it is the newest already, or not for this macOS
        return "none"
    updater.prepare(offer, app)
    ear = launcher(pid, app)
    why = hold() if ear else "its launcher is gone"
    if why:
        print(f"[upkeep: {offer['version']} is ready; {why}]", flush=True)
        return "later"
    signal.signal(signal.SIGTERM, signal.SIG_IGN)            # from here on it is finished, whoever quits
    updater.install_now(relaunch=False)
    updater._relaunch(app, [ear])
    os.kill(ear, signal.SIGTERM)                 # it stops Mint Lite and quits; the script then opens the new one
    return "installed"


def run(pid: int) -> None:
    from mint.app import desk
    for what, call in steps():
        try:
            call()
        except Exception:
            log.warning("upkeep: %s", what, exc_info=True)
    if desk.running():
        said = "later"                           # Settings is open: its Updates page has the say
    else:
        try:
            said = update(pid)
        except Exception:
            log.warning("upkeep: updating Mint", exc_info=True)
            from mint.app import updater
            said = "later" if updater.asked_for() else "failed"
    print(f"[upkeep: update {said}]", flush=True)
    if said == "later":
        soon(AGAIN)


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stderr)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))      # (quitting Mint: what is half done is cleared away on the way out)
    print(f"[upkeep {time.strftime('%Y-%m-%d %H:%M:%S')}]", flush=True)
    run(int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
