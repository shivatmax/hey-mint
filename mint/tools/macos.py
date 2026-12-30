# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Tier 0: launching, window and clipboard queries. No permission needed for most."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import AppKit
import Quartz

from mint.core import config


def _osascript(script: str, timeout: float = 8) -> tuple[bool, str]:
    done = subprocess.run(
        ["osascript", "-e", script], capture_output=True, text=True,
        timeout=timeout, check=False,
    )
    output = (done.stdout or done.stderr or "").strip()
    return done.returncode == 0, output


def open_app(name: str, background: bool = False) -> str:
    """Launch or switch to an application by name. background=True: launch it without bringing it forward
    (`open -g`): the screen operator works in it behind the user's own apps."""
    g = ["-g"] if background else []
    done = subprocess.run(["open", *g, "-a", name], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        # What macOS shows ("Code") or a spoken name ("VS Code") rather than the app's file name.
        try:
            from mint.tools import appfinder
            real, _ = appfinder.resolve(name)
        except Exception:
            real = None
        if real and real != name:
            name = real
            done = subprocess.run(["open", *g, "-a", name], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        from mint.knowledge import skills as skillbook
        from mint.screen import ground
        running = ground.running_app(name)
        if running is not None and running.bundleIdentifier():
            done = subprocess.run(["open", *g, "-b", running.bundleIdentifier()], capture_output=True, text=True,
                                  check=False)
            name = running.localizedName() or name
        elif skillbook.app_key(name) != name.lower():
            done = subprocess.run(["open", *g, "-a", skillbook.app_key(name)], capture_output=True, text=True,
                                  check=False)
    if done.returncode != 0 and _remap_once(name):
        return open_app(name, background)
    if done.returncode != 0:
        detail = (done.stderr or "").strip()
        return f"Could not open '{name}'. {detail or 'No application by that name.'}"
    if background:
        return f"Opened {name} in the background"
    # `open -a` launches the app, but macOS may leave the previous app in front
    # (in testing ChatGPT opened behind Claude, and typing then went to Claude).
    from mint.screen import ground
    if not ground.bring_forward(name, wait=4.0):
        return (f"FAILED: {name} opened but macOS kept another app in front, so anything typed now "
                f"would go to the wrong app. Try ui_act with app='{name}', or ask the user to click it.")
    return f"Opened {name} and it is in front"


_remapped: set[str] = set()


def _remap_once(name: str) -> bool:
    """An app Mint can't find: maybe it was just installed. Scan the app folders again (once per name) and say
    whether the name now resolves."""
    key = name.strip().lower()
    if key in _remapped:
        return False
    _remapped.add(key)
    try:
        from mint.tools import app_map, appfinder
        if not app_map.changed():
            return False
        app_map.rebuild(f"couldn't find {name}")
        real, _ = appfinder.resolve(name)
        return bool(real)
    except Exception:
        return False


APP_LINKS = {"tg": "Telegram", "slack": "Slack", "whatsapp": "WhatsApp", "discord": "Discord", "spotify": "Spotify",
             "x-apple.systempreferences": "System Settings", "zoommtg": "Zoom", "msteams": "Microsoft Teams",
             "notion": "Notion", "obsidian": "Obsidian", "things": "Things", "music": "Music", "facetime": "FaceTime",
             "sms": "Messages", "imessage": "Messages", "mailto": "Mail", "maps": "Maps", "shortcuts": "Shortcuts"}


def open_url(url: str, browser: str = "") -> str:
    """Open a web address in the right browser (see browser_choice): a tab already showing it, else a new tab. An app's
    own link (tg://resolve?domain=BotFather, slack://, x-apple.systempreferences:) goes straight to that app - the
    surest way into an app that shows Accessibility nothing (Telegram)."""
    scheme = url.split(":", 1)[0].lower() if ":" in url else ""
    if scheme and scheme not in ("http", "https", "file", "about", "chrome"):
        target = AppKit.NSURL.URLWithString_(url)
        if target is None or not AppKit.NSWorkspace.sharedWorkspace().openURL_(target):
            return f"FAILED: no app on this Mac opens {scheme}: links."
        app = APP_LINKS.get(scheme, "the app")
        return f"Opened {url} in {app}. Check what it shows (read_window or look) before going on."
    from mint.tools import browser_choice, harness
    if refused := harness.page_refusal(url):
        return refused
    return browser_choice.open_url(url, browser)


def open_folder(name: str) -> str:
    """Open a folder in Finder. Accepts a path or a common folder name."""
    candidate = Path(name).expanduser()
    if not candidate.exists():
        candidate = Path.home() / name
    if not candidate.exists():
        return f"No folder called '{name}'."
    from mint.core import safe_paths
    if not candidate.is_dir() or safe_paths.runs(candidate):         # a file or an app: opening it could run it
        subprocess.run(["open", "-R", str(candidate)], capture_output=True, check=False)
        return f"{candidate} is not a folder: showing it in Finder."
    subprocess.run(["open", str(candidate)], capture_output=True, check=False)
    return f"Opened {candidate}"


def frontmost_app() -> str:
    """Which application is in front right now."""
    app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
    if app is None:
        return "Nothing is in front."
    return f"{app.localizedName()} is in front."


def list_windows() -> str:
    """Visible windows, as app name and window title."""
    options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    info = Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or []
    seen = []
    for window in info:
        owner = window.get("kCGWindowOwnerName") or ""
        title = window.get("kCGWindowName") or ""
        layer = window.get("kCGWindowLayer", 0)
        # Layer 0 is ordinary app windows; higher layers are menus and overlays.
        if layer != 0 or not owner or window.get("kCGWindowOwnerPID") == os.getpid():
            continue
        seen.append(f"{owner}: {title}" if title else owner)
    if not seen:
        return "No ordinary windows are open."
    return "; ".join(list(dict.fromkeys(seen))[:25])


def read_clipboard() -> str:
    from mint.tools.everyday import BOARD_LOCK
    with BOARD_LOCK:
        text = AppKit.NSPasteboard.generalPasteboard().stringForType_(AppKit.NSPasteboardTypeString)
    if not text:
        return "The clipboard holds no text."
    text = str(text)
    return text if len(text) <= 4000 else text[:4000] + " … (truncated)"


def write_clipboard(text: str) -> str:
    from mint.tools.everyday import BOARD_LOCK
    with BOARD_LOCK:
        board = AppKit.NSPasteboard.generalPasteboard()
        board.clearContents()
        board.setString_forType_(text, AppKit.NSPasteboardTypeString)
    return f"Copied {len(text)} characters to the clipboard."


def quit_app(name: str) -> str:
    """Ask an application to quit. Unsaved work may prompt the user."""
    from mint.tools.everyday import _as_string
    try:
        ok, output = _osascript(f"tell application {_as_string(name)} to quit")
    except subprocess.TimeoutExpired:
        return f"{name} has not quit yet: it may be asking whether to save something. Ask the user to look."
    if not ok:
        return f"Could not quit '{name}'. {output}"
    return f"Asked {name} to quit."


def run_shell(command: str) -> str:
    """Run a shell command. Disabled unless MINT_ALLOW_SHELL is set."""
    if not config.ALLOW_SHELL:
        return (
            "Shell access is turned off. The user can enable it by setting "
            "MINT_ALLOW_SHELL=1 before starting Mint."
        )
    try:
        done = subprocess.run(
            ["/bin/bash", "-lc", command], capture_output=True, text=True,
            timeout=config.SHELL_TIMEOUT, check=False,
        )
    except subprocess.TimeoutExpired:
        return f"Command timed out after {config.SHELL_TIMEOUT}s."
    output = (done.stdout or "") + (done.stderr or "")
    output = output.strip() or "(no output)"
    if len(output) > 4000:
        output = output[:4000] + " … (truncated)"
    return f"Exit {done.returncode}. {output}"
