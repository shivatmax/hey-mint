# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Quitting Mint completely, and starting it at login.

`quit_fully` is what every Quit does (menu bar, the orb's menu, Settings, "quit
Mint" said or typed): stop anything in progress, stop sub-agents, end every
process Mint started (Codex runs, preview servers, scripts), quit the hidden
screen-control engine (Desktop Voice) if it is running, then quit the app the
normal way so the conversation is still folded into memory. If anything hangs,
the process exits anyway after a few seconds - Mint once ignored SIGTERM.
`restart` does the same clean-up, then exits with code 76: Mint.app starts it again.

Nothing restarts it afterwards unless "Start at login" is on, and then only at
the next login.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger("mint.app.power")

AGENT = Path.home() / "Library" / "LaunchAgents" / "local.mint.plist"
# The app that is running (a downloaded release can live anywhere); install.sh puts it here.
APP = Path(os.environ.get("MINT_APP_PATH") or Path.home() / "Applications" / "Mint.app")
ENGINE = "local.jev-use"              # Desktop Voice, the hidden screen-control engine
HARD_STOP = 15.0            # seconds before the process exits no matter what
_quitting = threading.Event()


def _children(pid: int) -> list[int]:
    """Every process under `pid`, deepest first."""
    try:
        out = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True, timeout=3).stdout
    except Exception:
        return []
    found = []
    for line in out.split():
        if line.isdigit():
            child = int(line)
            found += _children(child) + [child]
    return found


def _end_children() -> int:
    """SIGTERM every process under Mint, then SIGKILL what is left. A child that leads its own
    process group (Codex runs do: start_new_session) gets the whole group, so the shells and
    tools it started go too."""
    total = len(_children(os.getpid()))
    mine = os.getpgid(0)
    groups = set()
    for pid in _direct(os.getpid()):
        try:
            group = os.getpgid(pid)
        except OSError:
            continue
        if group != mine:
            groups.add(group)
    for group in groups:
        try:
            os.killpg(group, signal.SIGTERM)
        except OSError:
            pass
    kids = _children(os.getpid())
    for pid in kids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and any(_alive(p) for p in kids):
        time.sleep(0.1)
    for pid in kids:
        if _alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    for group in groups:
        try:
            os.killpg(group, signal.SIGKILL)
        except OSError:
            pass
    return max(total, len(kids))


def _direct(pid: int) -> list[int]:
    try:
        out = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True, timeout=3).stdout
    except Exception:
        return []
    return [int(x) for x in out.split() if x.isdigit()]


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _quit_engine() -> bool:
    try:
        import AppKit
        for app in AppKit.NSWorkspace.sharedWorkspace().runningApplications():
            if (app.bundleIdentifier() or "") == ENGINE:
                app.terminate()
                return True
    except Exception as error:
        log.info("engine quit: %s", error)
    return False


def _stop_everything() -> list[str]:
    """Stop anything in flight, sub-agents, processes Mint started and the engine. -> what was done."""
    steps = []
    try:
        from mint.app import control
        control.stop()                         # no more clicks or keys from anything in flight
    except Exception:
        pass
    try:
        from mint.agents.runtime import hub
        stopping = hub.cancel("all")
        steps.append(stopping)
        if stopping.startswith("Stopping"):
            time.sleep(1.0)                    # agents notice run.stop within 0.5 s while the loop runs
    except Exception as error:
        log.info("agents: %s", error)
    try:
        from mint.tools import desktop
        desktop.cancel_running()
    except Exception:
        pass
    ended = _end_children()
    if ended:
        steps.append(f"ended {ended} helper process(es)")
    if _quit_engine():
        steps.append("quit the screen-control engine")
    return steps


def _grace(seconds: float) -> None:
    """Quitting keeps the main thread busy (memory is folded in): tell Mint.app's watchdog to wait."""
    try:
        from mint.app import ear
        ear.grace(seconds)
    except Exception:
        pass


def _shutdown(reason: str) -> None:
    log.info("quitting fully (%s)", reason or "asked")
    print(f"  [quit: {reason or 'asked'} - stopping everything]", flush=True)
    _grace(HARD_STOP + 30)
    steps = _stop_everything()
    log.info("quit: %s", "; ".join(steps) or "nothing else was running")
    # The normal way out: the app's will-terminate hook folds the conversation into memory.
    from mint.ui import presence as ui
    ui.quit_app()
    time.sleep(HARD_STOP)
    log.warning("quit: still running after %.0fs - exiting now", HARD_STOP)
    os._exit(0)


def quit_fully(*_args, reason: str = "") -> None:
    """Quit Mint and everything it started. Safe from any thread; runs once."""
    if _quitting.is_set():
        return
    _quitting.set()
    if not putting_in():                       # (an update quits Mint too, and the new one keeps the Mac awake on)
        from mint.tools import mac
        mac.forget_awake()
    threading.Thread(target=_shutdown, args=(reason,), name="mint-quit", daemon=True).start()


SWITCHED_CODE = 79     # "Notch and chat" was switched on or off: Mint.app starts what is wanted now, onto Settings (main.swift)
RESTART_CODE = 76      # Mint.app (the Ear) starts Mint again at once (the same code as notch.RESTART_CODE)


def putting_in() -> bool:
    """An update is being put in: nothing else may end this process (updater.putting_in)."""
    updater = sys.modules.get("mint.app.updater")
    return updater is not None and updater.putting_in()


def can_restart() -> bool:
    """Only Mint.app can bring Mint back; run from a terminal, there is nothing to restart it."""
    from mint.app import ear
    return ear.managed()


def restart(reason: str = "", code: int = RESTART_CODE) -> str:
    """Start Mint again (Settings, the menu): the same clean-up as quitting - the conversation is
    still folded into memory - then exit with `code` (RESTART_CODE), and Mint.app starts it again. Any
    thread. If Mint is too stuck to get here, Mint.app's own "Restart Mint" (its menu-bar item
    while Mint doesn't respond, or ⌃⌥⌘M) does it from outside."""
    if not can_restart():
        return "Mint isn't running from Mint.app, so nothing would start it again: quit it and start it yourself."
    if _quitting.is_set():
        return "Already quitting."
    if putting_in():                           # it quits by itself, and the new Mint opens; if that fails, now
        def later() -> None:
            while putting_in():
                time.sleep(0.5)
            restart(reason, code)
        threading.Thread(target=later, name="mint-restart-later", daemon=True).start()
        return "Installing the update - Mint restarts with it."
    _quitting.set()

    def run() -> None:
        log.warning("restarting (%s)", reason or "asked")
        print(f"  [restart: {reason or 'asked'} - stopping everything, back in a few seconds]", flush=True)
        _grace(60)
        steps = _stop_everything()
        log.info("restart: %s", "; ".join(steps) or "nothing else was running")
        done = threading.Event()

        def save() -> None:
            try:
                import AppKit
                AppKit.NSNotificationCenter.defaultCenter().postNotificationName_object_(
                    AppKit.NSApplicationWillTerminateNotification, AppKit.NSApplication.sharedApplication())
            finally:
                done.set()
        from PyObjCTools import AppHelper
        AppHelper.callAfter(save)
        done.wait(10.0)                        # a stuck main thread can't save: go anyway
        logging.shutdown()
        os._exit(code)
    threading.Thread(target=run, name="mint-restart", daemon=True).start()
    return "Restarting Mint - back in a few seconds."


def quit_later(seconds: float, reason: str = "") -> None:
    """Quit after `seconds`, so a goodbye can be heard first."""
    threading.Timer(seconds, lambda: quit_fully(reason=reason)).start()


# --- start at login ---------------------------------------------------------------------------

def starts_at_login() -> bool:
    return AGENT.exists()


def set_start_at_login(on: bool) -> str:
    uid = os.getuid()
    if on:
        AGENT.parent.mkdir(parents=True, exist_ok=True)
        AGENT.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>             <string>local.mint</string>
  <!-- Through LaunchServices, so macOS treats it as Mint.app for permissions. -->
  <key>ProgramArguments</key>  <array><string>/usr/bin/open</string><string>-g</string><string>{APP}</string></array>
  <key>RunAtLoad</key>         <true/>
</dict>
</plist>
""")
        # Registered for the next login only: bootstrapping now would start a second Mint.
        return "Mint will start when you log in."
    subprocess.run(["launchctl", "bootout", f"gui/{uid}", str(AGENT)], capture_output=True, check=False)
    AGENT.unlink(missing_ok=True)
    return "Mint will not start at login."
