# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The Mac's quick switches: one list, used by the notch's Switches tab (mint.ui.notch_switches), Settings ▸
Mac switches (which ones the tab shows) and the voice (mac control=<key>, mint.tools.mac).

    dark_mode, night_shift, true_tone            how the screen looks
    keep_awake, screen_off, screen_saver, lock   sleep and locking
    hidden_files, desktop_icons, widgets, file_extensions, dock, menu_bar, stage_manager   Finder, desktop and Dock
    mute, do_not_disturb, wifi, natural_scroll   sound, focus, network, trackpad

state(key) reads the Mac itself (True / False, or None when macOS doesn't tell); turn(key, on) changes it, reads it
back, records the undo and returns a sentence ("FAILED: …" when it did not take). Both take up to a few seconds and
belong on a background thread. run(key) does the ones that only happen (lock, screen off, screen saver).

What each one goes through, so that nothing asks for a permission it doesn't need:
    SkyLight (dark mode), CoreBrightness (True Tone, Night Shift), WindowManager's own preferences (desktop icons,
    widgets, Stage Manager: it follows them live), System Events (Dock, menu bar), Finder (hidden files, extensions).
Bluetooth is not here: macOS ends a process that asks for its power state without a Bluetooth usage text.
"""

from __future__ import annotations

import ctypes
import logging
import subprocess
import threading
import time
from dataclasses import dataclass

from mint.core import prefs

log = logging.getLogger("mint.tools.switches")

PREF = "switches"              # {key: bool}: what the user chose to show or hide; the rest follow Switch.shown
FINDER = "com.apple.finder"
WINDOWS = "com.apple.WindowManager"
GLOBAL = "NSGlobalDomain"
QUIT = 6.0                     # s: how long Finder gets to quit
SETTLE = 2.0                   # s: how long a change may take to read back


@dataclass(frozen=True)
class Switch:
    key: str
    title: str                 # on the tile
    symbol: str
    symbol_off: str
    rgb: tuple
    hint: str                  # in Settings, and the tile's tooltip
    shown: bool = True         # on the tab until the user chooses otherwise
    action: bool = False       # it happens once (lock), it isn't on or off


BLUE, INDIGO, ORANGE, GREEN = (0.25, 0.56, 1.0), (0.45, 0.42, 0.98), (1.0, 0.62, 0.18), (0.22, 0.78, 0.42)
PINK, TEAL, GREY, RED = (1.0, 0.42, 0.62), (0.18, 0.72, 0.78), (0.50, 0.54, 0.64), (1.0, 0.36, 0.33)

SWITCHES = (
    Switch("dark_mode", "Dark mode", "moon.fill", "sun.max.fill", INDIGO, "Dark or light, for the whole Mac."),
    Switch("keep_awake", "Keep awake", "cup.and.saucer.fill", "cup.and.saucer", ORANGE,
           "The Mac and its screen stay on while Mint runs. Right-click its tile for a time limit."),
    Switch("hidden_files", "Hidden files", "eye.fill", "eye.slash.fill", BLUE,
           "Show the files Finder normally hides (names that start with a dot)."),
    Switch("dock", "Hide Dock", "dock.arrow.down.rectangle", "dock.rectangle", TEAL,
           "The Dock slides away until you go to its edge."),
    Switch("menu_bar", "Hide menu bar", "menubar.arrow.up.rectangle", "menubar.rectangle", TEAL,
           "The menu bar slides away until you go to the top."),
    Switch("desktop_icons", "Desktop icons", "square.grid.3x3.fill", "square.dashed", BLUE,
           "The files on your desktop. Off only hides them: nothing is moved or deleted."),
    Switch("do_not_disturb", "Do Not Disturb", "bell.slash.fill", "bell.fill", INDIGO,
           "No notifications. The first time, macOS asks you to add two small shortcuts."),
    Switch("mute", "Mute sound", "speaker.slash.fill", "speaker.wave.2.fill", RED, "The Mac's sound, not the microphone."),
    Switch("night_shift", "Night Shift", "sunset.fill", "sunset", ORANGE, "Warmer screen colours for the evening."),
    Switch("screen_off", "Screen off", "display", "display", GREY, "Only the screen sleeps. Any key wakes it.", action=True),
    Switch("lock", "Lock screen", "lock.fill", "lock.fill", GREY, "Locks the Mac at once.", action=True),
    Switch("file_extensions", "File extensions", "doc.text.fill", "doc.text", BLUE,
           "Show .pdf, .jpg and so on after every file name.", shown=False),
    Switch("true_tone", "True Tone", "sun.dust.fill", "sun.dust", ORANGE,
           "Screen colours that follow the light around you.", shown=False),
    Switch("stage_manager", "Stage Manager", "squares.leading.rectangle.fill", "squares.leading.rectangle", TEAL,
           "Your recent windows in a strip at the side.", shown=False),
    Switch("widgets", "Desktop widgets", "widget.small", "widget.small", PINK, "The widgets on your desktop.", shown=False),
    Switch("natural_scroll", "Natural scrolling", "arrow.up.arrow.down.circle.fill", "arrow.up.arrow.down.circle",
           GREEN, "Content follows your fingers. Many people turn it off for a mouse.", shown=False),
    Switch("wifi", "Wi-Fi", "wifi", "wifi.slash", BLUE,
           "Off also cuts Mint off from its AI until it is on again.", shown=False),
    Switch("screen_saver", "Screen saver", "sparkles.tv.fill", "sparkles.tv.fill", GREY, "Starts it now.",
           shown=False, action=True),
)
# How Settings ▸ Mint apps ▸ Switches groups them.
GROUPS = (("Screen", ("dark_mode", "night_shift", "true_tone")),
          ("Sleep and lock", ("keep_awake", "screen_off", "screen_saver", "lock")),
          ("Finder and desktop", ("hidden_files", "file_extensions", "desktop_icons", "widgets")),
          ("Dock, menu bar and windows", ("dock", "menu_bar", "stage_manager")),
          ("Sound and the rest", ("mute", "do_not_disturb", "wifi", "natural_scroll")))
BY_KEY = {s.key: s for s in SWITCHES}
KEYS = tuple(BY_KEY)


# --- which ones the tab shows ---------------------------------------------------------------------------------

def _chosen() -> dict:
    value = prefs.get(PREF)
    return value if isinstance(value, dict) else {}


def shows(key: str) -> bool:
    value = _chosen().get(key)
    return BY_KEY[key].shown if not isinstance(value, bool) else value


def show(key: str, on: bool) -> None:
    prefs.set(PREF, {**_chosen(), key: bool(on)})


def show_all(on: bool) -> None:
    prefs.set(PREF, {key: bool(on) for key in KEYS})


def shown() -> list[Switch]:
    """The switches on the tab, in their order; the ones this Mac doesn't have are left out."""
    return [s for s in SWITCHES if shows(s.key) and available(s.key)]


# --- the ways in ----------------------------------------------------------------------------------------------

_libs: dict = {}
_clients: dict = {}
_change = threading.Lock()         # one change at a time (two quick clicks on Finder's would cross)


def _lib(name: str):
    if name not in _libs:
        _libs[name] = ctypes.CDLL({
            "dock": "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices",
            "sky": "/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight",
            "scroll": "/System/Library/PrivateFrameworks/PreferencePanesSupport.framework/PreferencePanesSupport",
        }[name])
    return _libs[name]


def _client(name: str):
    """A CoreBrightness client (CBTrueToneClient, CBBlueLightClient), made once."""
    if name not in _clients:
        import objc
        from Foundation import NSBundle
        NSBundle.bundleWithPath_("/System/Library/PrivateFrameworks/CoreBrightness.framework").load()
        _clients[name] = objc.lookUpClass(name).alloc().init()
    return _clients[name]


def _pref(domain: str, key: str, default: bool) -> bool:
    """A preference of macOS as on / off (Finder keeps some as "TRUE", "YES" or 1)."""
    import CoreFoundation as CF
    where = CF.kCFPreferencesAnyApplication if domain == GLOBAL else domain
    CF.CFPreferencesAppSynchronize(where)
    value = CF.CFPreferencesCopyAppValue(key, where)
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes")
    return bool(value)


def _write(domain: str, key: str, on: bool) -> None:
    done = subprocess.run(["defaults", "write", domain, key, "-bool", "true" if on else "false"],
                          capture_output=True, text=True, timeout=10)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or "macOS didn't save it").strip()[:160])


def _osa(script: str, timeout: float = 15) -> str:
    done = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    if done.returncode != 0:
        said = done.stderr.strip()
        if "-1743" in said:
            app = "Finder" if '"Finder"' in script else "System Events"
            raise RuntimeError(f"allow it in System Settings ▸ Privacy & Security ▸ Automation ▸ Hey Mint ▸ {app}.")
        raise RuntimeError(said[:160] or "macOS refused")
    return done.stdout.strip()


def _announce(name: str) -> None:
    from Foundation import NSDistributedNotificationCenter
    NSDistributedNotificationCenter.defaultCenter().postNotificationName_object_userInfo_deliverImmediately_(
        name, None, None, True)


def _dock() -> bool:
    fn = _lib("dock").CoreDockGetAutoHideEnabled
    fn.restype = ctypes.c_bool
    return bool(fn())


def _dock_set(what: str, on: bool) -> None:
    """The Dock and the menu bar hide through System Events. (CoreDock's and SkyLight's own setters no longer do it on
    macOS 27: one is ignored, the other only changes the stored value while the bar stays.)"""
    _osa(f'tell application "System Events" to tell dock preferences to set {what} to {"true" if on else "false"}')


def _dark() -> bool:
    fn = _lib("sky").SLSGetAppearanceThemeLegacy
    fn.restype = ctypes.c_bool
    return bool(fn())


def _wifi() -> bool | None:
    from mint.tools import mac
    said = mac.wifi("status").strip()
    return True if said.endswith("On") else False if said.endswith("Off") else None


def _awake() -> bool:
    from mint.tools import mac
    return mac._awake()["state"] == "on"


def _focus() -> bool | None:
    from mint.tools import mac
    return mac.focus_now()


# --- Finder's hidden files -----------------------------------------------------------------------------------

def _finder_pid() -> int:
    """Finder's process, 0 when it isn't running. (Not NSRunningApplication: what it knows only moves on with the main
    thread's event loop, and a Finder that had quit still counted as running.)"""
    import os
    done = subprocess.run(["pgrep", "-x", "-U", str(os.getuid()), "Finder"], capture_output=True, text=True, timeout=5)
    return int((done.stdout.split() or ["0"])[0])


def _quit_finder(pid: int, again: bool = False) -> None:
    """Ask Finder to quit; `again`: it didn't answer the first time (seen once in a while), so ask by Apple event."""
    if again:
        subprocess.run(["osascript", "-e", 'with timeout of 3 seconds\ntell application "Finder" to quit\nend timeout'],
                       capture_output=True, check=False, timeout=8)
        return
    import AppKit
    app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)   # (by bundle id: maybe an old one)
    if app is not None:
        app.terminate()


def _start_finder() -> None:
    subprocess.run(["open", "-g", "-b", FINDER], check=False, timeout=10)


# Runs beside Mint while Finder is being restarted: whatever happens to Mint (an error, a quit, a crash), a Finder that is
# gone is started again. It looks from the 12th second on, for two minutes: a busy Finder may quit once its copy is done.
_KEEPER = ("sleep 12; n=0; while [ $n -lt 24 ]; do pgrep -x -U $(id -u) Finder >/dev/null || open -g -b com.apple.finder; "
           "n=$((n+1)); sleep 5; done")


def _finder_keeper():
    return subprocess.Popen(["/bin/sh", "-c", _KEEPER], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)


NOTE = " Note: "                 # what follows it in turn()'s sentence is worth telling a person


def _hidden_files(on: bool) -> str:
    """Finder reads this one only when it starts. Its Quit is asked for politely: Finder refuses while it copies
    something, and then nothing is changed. Whatever happens, Finder is running again at the end, with the folders
    that were open. -> "" or a note (the folders could not be opened again)."""
    pid = _finder_pid()
    if not pid:
        _write(FINDER, "AppleShowAllFiles", on)
        return ""
    windows = _finder_windows()
    keeper = _finder_keeper()
    _quit_finder(pid)
    if not _until(lambda: _finder_pid() != pid, QUIT / 4):
        try:
            _quit_finder(pid, again=True)
        except subprocess.TimeoutExpired:
            log.info("Finder didn't answer the second quit")
        if not _until(lambda: _finder_pid() != pid, QUIT):
            raise RuntimeError("Finder is busy (copying something?). Try again when it is done.")   # (the keeper stays)
    try:
        _write(FINDER, "AppleShowAllFiles", on)          # (with Finder closed: it can't write its old value back)
    finally:
        try:
            _start_finder()
            if _until(_finder_pid, 5.0):
                keeper.terminate()
            if windows:
                subprocess.run(["open", "-g", *windows], check=False, timeout=10)
        except (OSError, subprocess.SubprocessError):
            log.info("Finder's start or its folders", exc_info=True)           # (the keeper starts it)
            windows = None
    return "" if windows is not None else f"{NOTE}the folders that were open in Finder weren't opened again."


def _finder_windows() -> list[str] | None:
    """The folders open in Finder, back to front (None when macOS doesn't let Mint ask)."""
    try:
        said = _osa('tell application "Finder"\nset out to ""\nrepeat with w in (get Finder windows)\ntry\n'
                    'set out to (POSIX path of ((target of w) as alias)) & linefeed & out\nend try\nend repeat\n'
                    'return out\nend tell', timeout=6)
    except (RuntimeError, subprocess.TimeoutExpired):
        return None
    return [line for line in said.splitlines() if line.startswith("/")]


def _until(check, seconds: float, step: float = 0.05) -> bool:
    end = time.monotonic() + seconds
    while True:
        if check():
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(step)


# --- reading and changing --------------------------------------------------------------------------------------

_has: dict = {}


def available(key: str) -> bool:
    """Does this Mac have it (asked once: the notch looks at its height many times a second)."""
    if key != "true_tone":
        return True
    if key not in _has:
        try:
            _has[key] = bool(_client("CBTrueToneClient").supported())
        except Exception:
            _has[key] = False
    return _has[key]


def _read(key: str) -> bool | None:
    if key == "dark_mode":
        return _dark()
    if key == "keep_awake":
        return _awake()
    if key == "hidden_files":
        return _pref(FINDER, "AppleShowAllFiles", False)
    if key == "dock":
        return _dock()
    if key == "menu_bar":
        return _pref(GLOBAL, "_HIHideMenuBar", False)
    if key == "desktop_icons":
        return not _pref(WINDOWS, "StandardHideDesktopIcons", False)
    if key == "widgets":
        return not _pref(WINDOWS, "StandardHideWidgets", False)
    if key == "stage_manager":
        return _pref(WINDOWS, "GloballyEnabled", False)
    if key == "file_extensions":
        return _pref(GLOBAL, "AppleShowAllExtensions", False)
    if key == "natural_scroll":
        return _pref(GLOBAL, "com.apple.swipescrolldirection", True)
    if key == "mute":
        from mint.voice import devices             # (asked of CoreAudio: no osascript every few seconds)
        out = devices.default_device(True)
        muted = devices._uint(out, "mute", devices.OUTPUT) if out else None
        return bool(muted) if muted is not None else _osa("output muted of (get volume settings)", 5) == "true"
    if key == "night_shift":
        from mint.tools import mac
        return mac._night_status(_client("CBBlueLightClient"))["enabled"]
    if key == "true_tone":
        return bool(_client("CBTrueToneClient").enabled())
    if key == "wifi":
        return _wifi()
    if key == "do_not_disturb":
        return _focus()
    return None


def state(key: str) -> bool | None:
    """On, off, or None (an action, or macOS doesn't tell)."""
    try:
        return _read(key)
    except Exception:
        log.debug("switch %s: state", key, exc_info=True)
        return None


def states(keys) -> dict:
    return {key: state(key) for key in keys if key in BY_KEY and not BY_KEY[key].action}


def _set(key: str, on: bool, minutes: float) -> str | None:
    """Change it. A string: what the module that did it said (it recorded its own undo)."""
    from mint.tools import mac
    if key == "keep_awake":
        return mac.keep_awake("on" if on else "off", minutes)
    if key == "night_shift":
        return mac.night_shift("on" if on else "off")
    if key == "wifi":
        return mac.wifi("on" if on else "off")
    if key == "do_not_disturb":
        return mac.focus("on" if on else "off")
    if key == "mute":
        from mint.tools import everyday
        return everyday.system_action("mute" if on else "unmute")
    if key == "dark_mode":
        _lib("sky").SLSSetAppearanceThemeLegacy(ctypes.c_bool(on))
    elif key == "dock":
        _dock_set("autohide", on)
    elif key == "menu_bar":
        _dock_set("autohide menu bar", on)
    elif key == "hidden_files":
        return _hidden_files(on)
    elif key == "desktop_icons":
        _write(WINDOWS, "StandardHideDesktopIcons", not on)
    elif key == "widgets":
        _write(WINDOWS, "StandardHideWidgets", not on)
    elif key == "stage_manager":
        _write(WINDOWS, "GloballyEnabled", on)
    elif key == "file_extensions":
        _osa(f'tell application "Finder" to set all name extensions showing of Finder preferences to {"true" if on else "false"}')
    elif key == "natural_scroll":
        _write(GLOBAL, "com.apple.swipescrolldirection", on)
        _lib("scroll").setSwipeScrollDirection(ctypes.c_bool(on))
        _announce("SwipeScrollDirectionDidChangeNotification")
    elif key == "true_tone":
        _client("CBTrueToneClient").setEnabled_(on)
    return None


def turn(key: str, on: bool, minutes: float = 0) -> str:
    """Switch it on or off. -> "Hidden files on." or "FAILED: …" / "NOT DONE YET: …"."""
    switch = BY_KEY.get(key)
    if switch is None or switch.action:
        return f"FAILED: there is no switch '{key}'."
    if not available(key):
        return f"FAILED: this Mac has no {switch.title}."
    on = bool(on)
    with _change:
        before = state(key)
        # (keep awake again: another time limit; Do Not Disturb: maybe only what Mint remembers, see mac.focus_now)
        if before is on and key != "do_not_disturb" and not (key == "keep_awake" and on):
            return f"{switch.title}: already {'on' if on else 'off'}."
        try:
            said = _set(key, on, minutes)
        except Exception as error:
            log.info("switch %s: %s", key, error)
            return f"FAILED: {switch.title}: {error}"
        note = said if said and said.startswith(NOTE) else ""
        if said and not note:
            if key in ("wifi", "mute") and not _until(lambda: state(key) is not (not on), SETTLE):
                return f"FAILED: macOS didn't switch {switch.title}."          # (they don't look themselves)
            return said
        if not _until(lambda: state(key) is on, SETTLE):
            return f"FAILED: macOS didn't switch {switch.title}."
    from mint.tools import undo
    undo.record("switch", f"{switch.title} {'on' if on else 'off'}", {"kind": "switch", "key": key, "on": not on})
    return f"{switch.title} {'on' if on else 'off'}.{note}"


def run(key: str) -> str:
    """The ones that happen once: lock, screen off, screen saver."""
    from mint.tools import everyday
    if key == "lock":
        return everyday.system_action("lock")
    if key == "screen_off":
        return everyday.system_action("sleep_display")
    if key == "screen_saver":
        subprocess.run(["open", "-a", "ScreenSaverEngine"], check=False, timeout=10)
        return "Screen saver started."
    return f"FAILED: there is no action '{key}'."


_ON = ("", "on", "true", "enable", "yes", "start")
_OFF = ("off", "false", "disable", "no", "stop")


def meaning(key: str, value: str) -> bool | str | None:
    """What a word asks of a switch: True, False, "status", "toggle", or None (not a word it knows). "hide" and "show"
    are about the thing: hiding the Dock turns its switch (auto-hide) on, hiding the desktop icons turns theirs off."""
    value = str(value or "").strip().lower().replace("-", "").replace(" ", "")
    if value in _ON:
        return True
    if value in _OFF:
        return False
    if value in ("hide", "show", "autohide"):
        return (value != "show") == (key in ("dock", "menu_bar"))
    return {"status": "status", "?": "status", "toggle": "toggle"}.get(value)


def control(key: str, value: str = "") -> str:
    """By voice: mac control=<key> value=on|off|toggle|status."""
    switch = BY_KEY.get(key)
    if switch is None:
        return f"FAILED: there is no switch '{key}'."
    want = meaning(key, value)
    if want is None:
        return f"FAILED: {switch.title} takes on, off or status, not '{value}'."
    if switch.action:
        return run(key) if want in (True, "toggle") else f"Nothing done: {switch.title} only starts; any key ends it."
    if want == "status":
        now = state(key)
        return f"{switch.title}: {'unknown' if now is None else 'on' if now else 'off'}."
    return turn(key, not state(key) if want == "toggle" else want)
