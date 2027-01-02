# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Tier 0: direct system calls. No model, no accessibility walk, no waiting.

Everything here finishes in milliseconds. Scrolling, keys, volume, launching an
app or a URL. These are the actions that make the assistant feel instant, so they
must never be routed through the screen-driving loop.

Key events need Accessibility permission for the process running this code (the
terminal app, or Python itself). Launching apps and URLs needs no permission.
"""

from __future__ import annotations

import contextlib
import subprocess
import threading
import time

import ApplicationServices
import Quartz

from mint.tools import keyboard_layout

# Virtual key codes, the same ones the Swift side uses. The letters, digits and signs are US positions: only
# used when the user's keyboard layout can't be read (keyboard_layout.py).
KEYS = {
    "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51,
    "escape": 53, "esc": 53, "left": 123, "right": 124, "down": 125, "up": 126,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121, "forwarddelete": 117,
    "a": 0, "b": 11, "c": 8, "d": 2, "e": 14, "f": 3, "g": 5, "h": 4, "i": 34,
    "j": 38, "k": 40, "l": 37, "m": 46, "n": 45, "o": 31, "p": 35, "q": 12,
    "r": 15, "s": 1, "t": 17, "u": 32, "v": 9, "w": 13, "x": 7, "y": 16, "z": 6,
    "0": 29, "1": 18, "2": 19, "3": 20, "4": 21, "5": 23, "6": 22, "7": 26,
    "8": 28, "9": 25, "comma": 43, "period": 47, "slash": 44, "minus": 27,
    "equal": 24, "grave": 50, "[": 33, "]": 30, "leftbracket": 33, "rightbracket": 30,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98,
    "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111,
}

MODIFIERS = {
    "command": Quartz.kCGEventFlagMaskCommand, "cmd": Quartz.kCGEventFlagMaskCommand,
    "control": Quartz.kCGEventFlagMaskControl, "ctrl": Quartz.kCGEventFlagMaskControl,
    "option": Quartz.kCGEventFlagMaskAlternate, "alt": Quartz.kCGEventFlagMaskAlternate,
    "shift": Quartz.kCGEventFlagMaskShift,
    "function": Quartz.kCGEventFlagMaskSecondaryFn, "fn": Quartz.kCGEventFlagMaskSecondaryFn,
}


# The names above that stand for a character: its key is wherever the current layout has it.
_CHARS = {name: name for name in KEYS if len(name) == 1}
_CHARS.update({"comma": ",", "period": ".", "slash": "/", "minus": "-", "equal": "=", "grave": "`",
               "leftbracket": "[", "rightbracket": "]", "plus": "+"})


def has_accessibility() -> bool:
    """Whether THIS process may post key events. Granted to the terminal, not to Mint."""
    return bool(ApplicationServices.AXIsProcessTrusted())


def request_accessibility() -> bool:
    """Ask macOS for Accessibility, showing the system prompt.

    An application does not appear in the Accessibility list until it has asked
    at least once, which is why adding "Mint" by hand is impossible: the
    permission belongs to the terminal hosting this process, and the terminal
    has never asked. This call makes it ask, which puts it in the list.
    """
    return bool(ApplicationServices.AXIsProcessTrustedWithOptions(
        {ApplicationServices.kAXTrustedCheckOptionPrompt: True}
    ))


_stop = threading.local()


def stop_asked() -> bool:
    """Mint's stop switch, or the stop of the job running on this thread (stop_also)."""
    from mint.app import control
    check = getattr(_stop, "check", None)
    return control.stopped() or bool(check is not None and check())


@contextlib.contextmanager
def stop_also(check):
    """On this thread, `check()` true stops input too: the screen job's own stop doesn't set Mint's switch."""
    before = getattr(_stop, "check", None)
    _stop.check = check
    try:
        yield
    finally:
        _stop.check = before


MINE = 0x4D494E54          # on every event Mint sends: its own shortcuts tell them from the user's keys


def _post(event, pid: int | None = None, even_if_stopped: bool = False) -> None:
    """Post an event system-wide, or straight to one process.

    Targeting a pid matters for multi-key sequences: in testing, focus moved to
    another app halfway through a Slack quick-switch, and the rest of the keys
    typed into that app. Events posted to a pid cannot land anywhere else.
    """
    if stop_asked() and not even_if_stopped:     # the user said stop: no more input from Mint
        return
    try:
        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGEventSourceUserData, MINE)
    except (TypeError, ValueError):
        pass
    if pid is not None:
        Quartz.CGEventPostToPid(pid, event)
    else:
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


# Without Accessibility, macOS drops synthesised events without any error, so a
# scroll would report success while nothing moved. Say so instead, and point the
# model at the desktop tool, whose app does hold the permission.
_NO_ACCESS = ("Did nothing: Mint lacks Accessibility permission, so key and scroll "
              "events are blocked. Use the desktop tool for this instead.")


def press_key(key: str, modifiers: list[str] | None = None, times: int = 1,
              pid: int | None = None, even_if_stopped: bool = False) -> str:
    """Press a key, optionally with modifiers, one or more times.

    With `pid`, the key goes only to that process, whatever is in front.
    `even_if_stopped`: only for the Escape that cancels a drag the user stopped.
    """
    if not has_accessibility():
        return _NO_ACCESS
    name = key.strip().lower()
    if name not in KEYS and len(name) == 1 and name.isprintable() and not modifiers:       # "*", "+", "é": the character itself
        times = max(1, min(int(times), 50))
        done = type_unicode(key.strip() * times, pid)
        return f"Pressed {key.strip()}" + (f" {times} times" if times > 1 else "") if done == times else \
            f"NOT ALL PRESSED: {done} of {times}"
    flags = 0
    for modifier in modifiers or []:
        found = MODIFIERS.get(modifier.strip().lower())
        if found is None:
            return f"Unknown modifier '{modifier}'. Use command, control, option, shift or fn."
        flags |= found
    code = KEYS.get(name)
    char = _CHARS.get(name) or (name if len(name) == 1 and name.isprintable() and not name.isspace() else "")
    if char:
        command = bool(flags & MODIFIERS["command"])
        where = keyboard_layout.find(char, command=command, held=command or bool(flags & MODIFIERS["control"]))
        if where == keyboard_layout.NO_KEY:
            return f"Cannot press '{char}': this keyboard layout has no plain key for it, so nothing was pressed."
        if where is None and command and keyboard_layout.no_answer:
            return f"Cannot press '{char}': the keyboard layout can't be read right now, so nothing was pressed. Try again."
        if where is not None:
            code = where[0]
            for extra in where[1]:
                flags |= MODIFIERS[extra]
    if code is None:
        return f"Unknown key '{key}'. Known keys include return, escape, tab, arrows, letters and digits."

    times = max(1, min(int(times), 50))
    for _ in range(times):
        down = Quartz.CGEventCreateKeyboardEvent(None, code, True)
        up = Quartz.CGEventCreateKeyboardEvent(None, code, False)
        # Always set the flags, even to none: an event made without a source
        # takes the current modifier state, and a Return right after a ⌘V went
        # out as ⌘Return - Chrome then opened the address in a background tab
        # and ChatGPT dropped the message (24 Sep).
        Quartz.CGEventSetFlags(down, flags)
        Quartz.CGEventSetFlags(up, flags)
        _post(down, pid, even_if_stopped)
        _post(up, pid, even_if_stopped)
        time.sleep(0.012)

    spoken = "+".join((modifiers or []) + [name])
    return f"Pressed {spoken}" + (f" {times} times" if times > 1 else "")


# Typing as key events: one character per event, a short gap. Long text would take seconds (and is
# what the paste is for), so callers keep to this length.
UNICODE_MAX = 400
UNICODE_GAP = 0.008


# --- the typing stays where it began ----------------------------------------------------------------------
#
# The keys are sent to one process, so they can't reach another app; but the user can click another field or
# window of that app (or switch away) in the middle of a long text. TypingWatch notices, and the typing stops.

def _front_pid() -> int | None:
    try:
        import AppKit
        front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        return int(front.processIdentifier()) if front is not None else None
    except Exception:
        return None


def _focused(pid: int | None):
    try:
        from mint.screen import axkit
        return axkit.focused_element(pid) if pid else None
    except Exception:
        return None


def _window_of(element):
    try:
        from mint.screen import axkit
        return axkit.attr(element, "AXWindow")
    except Exception:
        return None


def _is_password(element) -> bool:
    try:
        from mint.screen import axkit
        return axkit.attr(element, "AXSubrole") == "AXSecureTextField"
    except Exception:
        return False


def _since_user_acted() -> float:
    """Seconds since the user last clicked or pressed a modifier (what moves the focus; Mint's typing does
    neither). Unknown: a long time."""
    try:
        return min(float(Quartz.CGEventSourceSecondsSinceLastEventType(Quartz.kCGEventSourceStateHIDSystemState,
                                                                       kind))
                   for kind in (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventRightMouseDown,
                                Quartz.kCGEventFlagsChanged))
    except Exception:
        return 1e9


class TypingWatch:
    """Where typing into app `pid` began. moved() -> why it must stop now, or ''."""

    def __init__(self, pid: int | None, element=None, started: float | None = None) -> None:
        self.pid = pid
        self.started = time.monotonic() if started is None else started
        self.element = element if element is not None else _focused(pid)
        self.window = _window_of(self.element) if self.element is not None else None
        self.in_front = bool(pid) and _front_pid() == pid
        self.reason = ""
        self._next = 0.0

    def stepped(self) -> None:
        """Mint just typed Return or Tab, which may move the focus by itself."""
        self.stepping = True
        self._next = 0.0

    stepping = False

    def moved(self, now: bool = True) -> str:
        """`now=False`: look only when due (an app slow to answer is asked less often)."""
        if self.reason or not self.pid:
            return self.reason
        began = time.monotonic()
        if not now and began < self._next:
            return ""
        self.reason = self._look()
        self._next = time.monotonic() + 9 * (time.monotonic() - began)     # at most a tenth of the time
        return self.reason

    def _look(self) -> str:
        front = _front_pid()
        if front == self.pid:
            self.in_front = True
        elif self.in_front and front is not None:
            return "the user switched to another app"
        stepping, self.stepping = self.stepping, False
        current = _focused(self.pid)
        if current is None:
            return ""
        if self.element is None:
            self.element, self.window = current, _window_of(current)
            return ""
        if current == self.element:
            return ""
        if _is_password(current):
            return "the focus moved to a password field"
        window = _window_of(current)
        if self.window is not None and window is not None and window != self.window:
            return "the focus moved to another window"
        if not stepping and _since_user_acted() < time.monotonic() - self.started:
            return "the user moved the focus to another field"
        self.element, self.window = current, window or self.window     # the app moved it (a cell editor, a form)
        return ""


def why_stopped() -> str:
    """Why the last type_unicode on this thread stopped before the end because the focus moved ('' if it didn't)."""
    return getattr(_stop, "reason", "")


# Apps of their own (not web pages) where Return sends the message.
_SEND_ON_RETURN = ("com.apple.mobilesms", "com.apple.ichat", "com.apple.mail", "net.whatsapp.whatsapp",
                   "ru.keepcoder.telegram", "org.telegram.desktop", "com.tdesktop.telegram", "jp.naver.line.mac",
                   "com.tencent.xinwechat", "com.tencent.qq", "com.kakao.kakaotalkmac", "com.viber.osx",
                   "us.zoom.xos", "com.electron.lark", "com.alibaba.dingtalkmac", "org.whispersystems.signal-desktop",
                   "com.hnc.discord", "com.tinyspeck.slackmacgap", "com.microsoft.teams")


def _return_may_send(pid: int | None) -> bool:
    """Could a Return in app `pid` send or submit what is there? Web pages, Chromium/Electron apps and chat or
    mail apps. Not terminals, native text fields and documents."""
    try:
        from mint.screen import effect, hands, terminals
        if not pid or terminals.is_terminal(pid):
            return False
        app = hands.app_of(pid)
        bundle = getattr(app, "bundleIdentifier", None)
        if callable(bundle) and str(bundle() or "").lower().startswith(_SEND_ON_RETURN):
            return True
        if effect.LIVE.chromium(pid):
            return True
        focused = _focused(pid)
        return focused is not None and effect.in_web_area(focused)
    except Exception:
        return False


def _paste(text: str, pid: int, watch: TypingWatch) -> int:
    """All of `text` as one paste, the clipboard put back after. -> how many characters went in."""
    if stop_asked():
        return 0
    _stop.reason = watch.moved()
    if _stop.reason:
        return 0
    import AppKit

    from mint.tools import everyday
    with everyday._Clipboard() as clip:
        clip.board.clearContents()
        clip.board.setString_forType_(text, AppKit.NSPasteboardTypeString)
        said = press_key("v", ["command"], pid=pid)
        time.sleep(0.15)
    watch.stepped()
    return len(text) if said.startswith("Pressed") else 0


def type_unicode(text: str, pid: int | None = None, gap: float = UNICODE_GAP,
                 watch: TypingWatch | None = None) -> int:
    """Type `text` as key events that carry the characters themselves (any language, any layout; the
    clipboard is not touched). They go only to one process: `pid`, else the app in front when typing began.
    Return/Tab are real keys. Except: several lines where Return may send (_return_may_send) are pasted in one
    piece (Shift+Return would submit a web form and move up a spreadsheet; a paste does neither). Stops if the focus
    leaves where it began (why_stopped()).
    -> how many characters were sent (fewer also if the user said stop)."""
    _stop.reason = ""
    if not has_accessibility():
        return 0
    pid = pid or _front_pid()
    watch = watch or TypingWatch(pid)
    sent = 0
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if "\n" in text.rstrip("\n") and _return_may_send(pid):      # (one line and a line break at its end: that Return is meant)
        return _paste(text, pid, watch)
    for ch in text:
        if stop_asked():
            break
        _stop.reason = watch.moved(now=sent == 0)
        if _stop.reason:
            break
        if ch in "\n\t":
            for down in (True, False):
                event = Quartz.CGEventCreateKeyboardEvent(None, KEYS["tab"] if ch == "\t" else KEYS["return"], down)
                Quartz.CGEventSetFlags(event, 0)
                _post(event, pid)
                time.sleep(gap)
            watch.stepped()
            sent += 1
            continue
        for down in (True, False):
            # Key code 0 with the character attached: the app reads the character, not the key.
            event = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
            Quartz.CGEventKeyboardSetUnicodeString(event, len(ch.encode("utf-16-le")) // 2, ch)
            Quartz.CGEventSetFlags(event, 0)       # never inherit a held ⌘ (see press_key)
            _post(event, pid)
            time.sleep(gap)
        sent += 1
    return sent


def stopped_words(sent: int, total: int, why: str) -> str:
    return (f"only {sent} of {total} characters were typed, then {why} - the rest was not typed. Look again, and "
            "type only the rest into the right field.")


def scroll(direction: str = "down", amount: int = 3) -> str:
    """Scroll the window under the pointer. `amount` is roughly one screen per 5."""
    if not has_accessibility():
        return _NO_ACCESS
    direction = direction.strip().lower()
    if direction not in {"up", "down", "left", "right"}:
        return "Direction must be up, down, left or right."

    amount = max(1, min(int(amount), 40))
    step = 5
    vertical = horizontal = 0
    if direction == "down":
        vertical = -step
    elif direction == "up":
        vertical = step
    elif direction == "left":
        horizontal = step
    else:
        horizontal = -step

    # A wheel event goes to the window under its location, which by default is
    # wherever the pointer happens to be - often another app. Aim it at the
    # front window instead, without moving the visible pointer.
    target = _front_window_point()
    if target is not None:
        from mint.screen import bg_pointer
        from mint.ui.effects import fx
        fx.scroll(target.x, target.y, direction)
        # Mint's own pointer first: the wheel goes to that window only, whatever the user's pointer is over.
        mine = bg_pointer.scroll(target.x, target.y, vertical, horizontal, amount)
        if mine.landed:
            return f"Scrolled {direction} {amount} times (Mint's own pointer; the user's cursor did not move)"
        if mine.sent and mine.checked and bg_pointer.proven(mine.target.pid):
            return (f"Scrolled {direction} {amount} times (Mint's own pointer), but nothing moved - it is probably at "
                    f"its end; try the other direction")
    from mint.screen import effect
    was = effect.pointer_at()
    for _ in range(amount):
        event = Quartz.CGEventCreateScrollWheelEvent(
            None, Quartz.kCGScrollEventUnitLine, 2, vertical, horizontal
        )
        if target is not None:
            Quartz.CGEventSetLocation(event, target)
        _post(event)
        time.sleep(0.02)
    if target is not None:
        # A wheel event placed with a location takes the pointer there (seen 9 Oct, macOS 27): put it back.
        time.sleep(0.05)
        effect.give_pointer_back(was, (target.x, target.y))
    return f"Scrolled {direction} {amount} times"


def _front_window_point():
    """A point well inside the front app's frontmost window, in global coordinates."""
    import AppKit

    front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
    if front is None:
        return None
    pid = front.processIdentifier()
    windows = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
        Quartz.kCGNullWindowID) or []
    # The list is ordered front to back, so the first match is the front window.
    for window in windows:
        if window.get("kCGWindowOwnerPID") != pid or window.get("kCGWindowLayer", 0) != 0:
            continue
        bounds = window.get("kCGWindowBounds") or {}
        width, height = bounds.get("Width", 0), bounds.get("Height", 0)
        if width < 100 or height < 100:
            continue
        # Below the toolbar, a little right of centre, where page content is.
        return Quartz.CGPointMake(bounds["X"] + width * 0.6, bounds["Y"] + height * 0.55)
    return None


def set_volume(level: int) -> str:
    """Set output volume, 0 to 100."""
    asked, level = int(level), max(0, min(int(level), 100))
    was = subprocess.run(["osascript", "-e", "output volume of (get volume settings)"],
                         capture_output=True, text=True, check=False).stdout.strip()
    subprocess.run(
        ["osascript", "-e", f"set volume output volume {level}"],
        capture_output=True, check=False,
    )
    if was.isdigit() and int(was) != level:
        from mint.tools import undo
        undo.record("volume", f"volume {was} → {level}", {"kind": "volume", "level": int(was)})
    return f"Volume set to {level}" + (". That is the most the Mac has by itself: Mint Sound can boost it, such as mac mint_app, app Mint Sound, value boost 200" if asked > 100 else "")


_MEDIA_ACTIONS = {"play": "play", "resume": "play", "pause": "pause", "stop": "pause", "playpause": "playpause",
                  "toggle": "playpause", "next": "next", "skip": "next", "previous": "previous", "prev": "previous",
                  "back": "previous"}


def _player(action: str) -> str | None:
    """Spotify or Music, told directly (AppleScript: no Accessibility needed, and no toggling blind): pause only
    pauses, play only plays. With neither open nothing is sent - a media key would start one (macOS hands Play to
    the last player, which is how a quit Spotify kept coming back). None: leave it to the media key."""
    try:
        from mint.tools import music
        running = music._running_apps()
    except Exception:
        return None
    if not running:
        if action == "play":
            # A bare "play" never opens a closed player: half-heard words ("I want you to play...") and the
            # model's media key started a Spotify the user had quit (Dec 2026). Naming a song or a playlist
            # (the music tool) still opens it.
            return ("Spotify and Music are both closed, so nothing was started. To start music, name a song, artist "
                    "or playlist (the music tool opens the player), or open the app.")
        return "Nothing is playing in Spotify or Music (neither is open), so there's nothing to " + {
            "pause": "pause", "playpause": "pause", "next": "skip", "previous": "go back in"}[action] + "."
    app = music.pick_app()
    if action == "playpause":
        action = "pause" if music._state_only(app) == "playing" else "play"
    return {"pause": music.pause, "play": music.resume, "next": music.next_track,
            "previous": music.previous_track}[action](app)


def media_key(action: str) -> str:
    """Play, pause, next or previous track: Spotify and Music are told directly (_player); anything else gets the
    hardware media key.

    Media keys are NSSystemDefined events rather than ordinary key events, so they go
    through AppKit; CGEventCreateKeyboardEvent cannot express them.
    """
    import AppKit  # imported lazily: only this function needs it

    action = _MEDIA_ACTIONS.get(str(action or "").strip().lower().replace("/", "").replace(" ", "").replace("_", ""))
    if action is None:
        return "Action must be play, pause, playpause, next or previous."
    said = _player(action)
    if said is not None:
        return said
    if not has_accessibility():
        return _NO_ACCESS
    codes = {"playpause": 16, "play": 16, "pause": 16, "next": 17, "previous": 18}
    code = codes[action]
    for state in (0xA, 0xB):  # key down, then key up
        event = AppKit.NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
            AppKit.NSEventTypeSystemDefined, AppKit.NSZeroPoint, state << 8,
            0, 0, None, 8, (code << 16) | (state << 8), -1,
        )
        _post(event.CGEvent())
    return f"Sent media key: {action}"
