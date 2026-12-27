# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Instant commands: the simplest requests happen the moment the user stops talking.

"volume 30", "turn it up", "next song", "pause", "mute", "lock the screen", "dark mode on"
- a short, fixed list of whole sentences that can mean only one thing. Mint hears the
live transcript of what is being said; when the WHOLE sentence is one of these and
nothing more has been said for 0.6 s, the action runs on the Mac at once, without
waiting for the model. The model still hears the request and calls its tool a moment
later: that call is answered "already done" instead of running twice (claim()).

"scroll down", "again" (after a scroll), "open Safari" (an app of exactly that name) and, with a browser in front,
"next tab", "new tab", "go back", "zoom in" and "reload" are among them.

Gemini's transcript comes about a second after the last word. With an on-device speech model already used for
dictation, the words are read on this Mac instead, a third of a second after it (session._quick_check).

Anything longer or different ("pause the video in Chrome", "volume 30 and open Slack")
does not match and goes the usual way. Turn it off with the pref "instant_commands".
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import time

log = logging.getLogger("mint.app.instant")

QUIET = 0.6          # seconds with no new words before acting
PAUSE = 1.0          # ... after words read on this Mac (from the last word), unless what they do is HARMLESS
HARMLESS = {"press_key", "scroll", "media_key", "set_volume"}      # "lock the screen ... in ten minutes" is not
CLAIM_FOR = 8.0      # the model's own call for the same tool within this long is a duplicate
_WORDS = {"zero": 0, "ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
          "eighty": 80, "ninety": 90, "hundred": 100, "a hundred": 100, "max": 100, "full": 100, "maximum": 100}
AGAIN_FOR = 30.0     # "again", "a little more" mean the last scroll or zoom for this long
# Words that often begin a longer sentence ("play ... some jazz"): a short pause after them is not the end.
_HESITANT = {"next", "skip", "play", "pause", "stop", "resume", "previous", "mute", "again", "more", "go back", "louder",
             "softer", "quieter", "brighter", "dimmer"}
# "Open my calendar" may mean the one on the web: only "the Calendar app" is sure.
_AMBIGUOUS = {"mail", "calendar", "maps", "music", "news", "weather", "contacts", "books", "photos", "notes", "home",
              "stocks", "podcasts", "messages", "reminders", "clock", "games", "tv", "phone"}
_BROWSER_KEYS = (       # (what is said, key, modifiers, what to show) - only with a browser in front
    (r"(?:go to (?:the )?)?next tab", "tab", ["control"], "Next tab"),
    (r"(?:go to (?:the )?)?(?:previous|last) tab", "tab", ["control", "shift"], "Previous tab"),
    (r"(?:open (?:a )?)?new tab", "t", ["command"], "New tab"),
    (r"(?:re-?open|bring back) (?:the |that |my )?(?:last |closed )*tab", "t", ["command", "shift"], "Tab reopened"),
    (r"go back(?: (?:a|one) page)?|(?:go to (?:the )?)?previous page", "[", ["command"], "Back"),
    (r"go forward(?: (?:a|one) page)?", "]", ["command"], "Forward"),
    (r"(?:reload|refresh)(?: (?:the|this) (?:page|tab))?", "r", ["command"], "Reloading"),
    (r"zoom in(?: (?:a (?:bit|little)|more))?", "equal", ["command"], "Zoom in"),
    (r"zoom out(?: (?:a (?:bit|little)|more))?", "minus", ["command"], "Zoom out"),
    (r"(?:reset (?:the )?zoom|actual size|zoom (?:to )?(?:normal|(?:a |one )?(?:hundred|100)(?: ?%| percent)?))", "0",
     ["command"], "Normal size"),
)
# The other ways the model does what was just done by keys or by name: its first call for the same words is that.
_STANDS_IN = {"press_key": {"press_key", "browser", "switch_to", "menu", "ui_act", "click_text", "open_chrome", "open_url",
                            "safari", "shortcut"},
              "scroll": {"scroll", "press_key", "browser", "safari"},
              "open_app": {"open_app", "switch_to", "open_slack", "open_chrome"}}
_done: list[tuple[float, str, str]] = []         # (when, tool, what was said)
_louder: tuple[float, bool] = (float("-inf"), True)     # the last "louder" or "quieter" done here (up?)
_last: tuple[float, str, dict] = (0.0, "", {})     # the last thing done, by an instant command or by the model

_POLITE = r"(?:(?:hey )?mint[, ]*)?(?:please |can you |could you )?"
_END = r"(?: please)?[.!?]*$"


def _volume_now() -> int:
    done = subprocess.run(["osascript", "-e", "output volume of (get volume settings)"], capture_output=True,
                          text=True, timeout=3)
    try:
        return int(done.stdout.strip())
    except ValueError:
        return 50


def _number(text: str) -> int | None:
    text = text.strip().rstrip("%").replace(" percent", "").strip()
    if text.isdigit():
        return max(0, min(100, int(text)))
    return _WORDS.get(text)


def browser_in_front() -> bool:
    try:
        import AppKit

        from mint.tools.browser_choice import BROWSERS
        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        return app is not None and str(app.bundleIdentifier() or "") in BROWSERS
    except Exception:
        log.debug("could not tell which app is in front", exc_info=True)
        return False


_apps: tuple[float, dict] = (0.0, {})
_APP_FOLDERS = ("/Applications", "/Applications/Utilities", "/System/Applications", "/System/Applications/Utilities",
                os.path.expanduser("~/Applications"))


def app_named(said: str) -> str:
    """The installed app with exactly this name, "" when there is none (the model works out the rest)."""
    global _apps
    if time.monotonic() - _apps[0] > 60 or not _apps[1]:
        found = {}
        for folder in _APP_FOLDERS:
            try:
                for name in os.listdir(folder):
                    if name.endswith(".app"):
                        found.setdefault(name[:-4].lower(), name[:-4])
            except OSError:
                continue
        _apps = (time.monotonic(), found)
    return _apps[1].get(said.strip().lower(), "")


def _tidy(said: str) -> str:
    t = " ".join(str(said or "").lower().replace(",", " ").split())
    return re.sub(r"^(?:ok(?:ay)? |so |um+ |uh+ )+", "", t)


def hesitant(said: str) -> bool:
    """A command that is also how longer sentences begin: wait for the full pause (QUIET) before acting on it."""
    t = re.sub(_END, "", re.sub("^" + _POLITE, "", _tidy(said)))
    return t in _HESITANT or bool(re.match(r"(?:open|launch) ", t))


def match(said: str) -> tuple[str, dict, str] | None:
    """(tool, args, what to show) when the whole sentence is an instant command."""
    t = _tidy(said)

    def full(pattern: str):
        return re.fullmatch(_POLITE + "(?:" + pattern + ")" + _END, t)

    if m := full(r"(?:set (?:the )?)?volume (?:to |at )?(\d{1,3}|[a-z ]+?)(?: ?%| percent)?"):
        level = _number(m.group(1))
        if level is not None:
            return "set_volume", {"level": level}, f"Volume {level}%"
    if full(r"(?:turn (?:it|the volume) up|volume up|louder|a bit louder|increase (?:the )?volume)"):
        return "set_volume", {"delta": 12}, "Volume up"         # the level is read when it runs (resolve)
    if full(r"(?:turn (?:it|the volume) down|volume down|quieter|a bit quieter|softer|lower (?:the )?volume)"):
        return "set_volume", {"delta": -12}, "Volume down"
    if full(r"(?:next|skip)(?: (?:song|track|this(?: song)?))?|play (?:the )?next (?:song|track)"):
        return "media_key", {"action": "next"}, "Next track"
    if full(r"previous(?: (?:song|track))?|(?:last|go back to the (?:last|previous)) (?:song|track)|"
            r"play (?:the )?previous (?:song|track)"):
        return "media_key", {"action": "previous"}, "Previous track"
    if full(r"(?:pause|stop|resume|play)(?: (?:the )?(?:music|song|track|it))?|(?:pause|play) music"):
        if not t.startswith(("stop",)) or "music" in t or "song" in t:     # a bare "stop" stops Mint, not music
            play = bool(re.search(r"\b(?:play|resume)\b", t))           # never a blind toggle: "stop" played it
            return "media_key", {"action": "play" if play else "pause"}, "Play" if play else "Pause"
    if full(r"(?:brighter|(?:turn (?:the )?)?brightness up|increase (?:the )?brightness|(?:make (?:the |my )?)?screen brighter)"):
        return "mac", {"control": "brightness", "value": "up"}, "Brighter"
    if full(r"(?:dimmer|dim (?:the |my )?screen|(?:turn (?:the )?)?brightness down|decrease (?:the )?brightness|"
            r"lower (?:the )?brightness)"):
        return "mac", {"control": "brightness", "value": "down"}, "Dimmer"
    if m := full(r"(?:set (?:the )?)?brightness (?:to |at )?(\d{1,3}|[a-z ]+?)(?: ?%| percent)?"):
        level = _number(m.group(1))
        if level is not None:
            return "mac", {"control": "brightness", "value": str(level)}, f"Brightness {level}%"
    if full(r"(?:mute|mute (?:the )?(?:sound|volume|mac|audio))"):
        return "system_action", {"action": "mute"}, "Muted"
    if full(r"(?:unmute|unmute (?:the )?(?:sound|volume|mac|audio))"):
        return "system_action", {"action": "unmute"}, "Unmuted"
    if full(r"lock (?:the |my )?(?:screen|mac|computer)"):
        return "system_action", {"action": "lock"}, "Locking the screen"
    if full(r"(?:turn )?(?:on )?dark mode(?: on)?|switch to dark mode"):
        return "system_action", {"action": "dark_mode_on"}, "Dark mode on"
    if full(r"(?:turn )?(?:off )?dark mode off|light mode(?: on)?|switch to light mode|turn off dark mode"):
        return "system_action", {"action": "dark_mode_off"}, "Dark mode off"
    if m := full(r"(show|hide|turn on|turn off) (?:the |my )?hidden files"):
        on = m.group(1) in ("show", "turn on")
        return "mac", {"control": "hidden_files", "value": "on" if on else "off"}, \
            "Showing hidden files" if on else "Hiding hidden files"
    if m := full(r"(show|hide) (?:the |my )?desktop icons"):
        return "mac", {"control": "desktop_icons", "value": "on" if m.group(1) == "show" else "off"}, \
            "Desktop icons on" if m.group(1) == "show" else "Desktop icons hidden"
    if m := full(r"(auto ?-?hide|hide|(?:always )?show|don'?t hide) (?:the |my )?(dock|menu bar)"):
        on = "hide" in m.group(1) and not m.group(1).startswith("don")
        return "mac", {"control": m.group(2).replace(" ", "_"), "value": "on" if on else "off"}, \
            f"{m.group(2).capitalize()} {'hides itself' if on else 'stays'}"
    if full(r"show (?:me )?(?:the |my )?desktop"):
        return "mac", {"control": "show", "value": "desktop"}, "Desktop"
    if full(r"(?:open |show )?mission control"):
        return "mac", {"control": "show", "value": "mission_control"}, "Mission Control"
    if full(r"(?:(?:keep (?:the |my )?(?:mac|macbook|computer|laptop|screen) (?:awake|on)|stay awake|don'?t (?:go to )?sleep|"
            r"caffeinate|(?:turn |switch )(?:on keep[ -]awake|keep[ -]awake on)|keep[ -]awake(?: on)?)"
            r"(?: until i (?:say (?:otherwise|so|stop)|tell you(?: otherwise| to stop)?|stop you|turn it off))?)"):
        return "mac", {"control": "keep_awake", "value": "on"}, "Staying awake"
    if full(r"(?:turn |switch )(?:off keep[ -]awake|keep[ -]awake off)|keep[ -]awake off"):
        return "mac", {"control": "keep_awake", "value": "off"}, "It may sleep again"
    for words, layout, note in ((r"left(?: half)?", "left_half", "Left half"),
                                (r"right(?: half)?", "right_half", "Right half")):
        if full(rf"(?:snap|move|put) (?:this|the|it)?(?: window)? ?(?:to |on )?(?:the )?{words}"
                rf"|(?:this|the) window (?:to |on )?(?:the )?{words}"):
            return "mac", {"control": "window", "value": layout}, note
    if m := full(r"(?:snap|move|put) (?:this|the|it)?(?: window)? ?(?:to |on |in |into )?(?:the )?"
                 r"(top|bottom|(?:top|bottom)[ -](?:left|right))(?: (half|corner|quarter))?"):
        spot, corner = re.sub(r"[ -]", "_", m.group(1)), re.search(r"[ -]", m.group(1))
        if bool(corner) != (m.group(2) == "half"):       # ("the top half", "the top left corner"; not "top corner")
            layout = spot if corner else f"{spot}_half"
            return "mac", {"control": "window", "value": layout}, layout.replace("_", " ").capitalize()
    if full(r"cent(?:re|er) (?:this|the) window"):          # ("centre this" may be about a text)
        return "mac", {"control": "window", "value": "center"}, "Centred"
    if full(r"(?:put|arrange|tile|lay out) (?:all )?(?:of )?(?:my |the |these )?windows (?:side by side|in columns)"):
        return "mac", {"control": "window", "value": "all_columns"}, "Side by side"
    if full(r"(?:arrange|tile|lay out) (?:all )?(?:of )?(?:my |the |these )?windows|"
            r"(?:put|arrange|tile|lay out) (?:all )?(?:of )?(?:my |the |these )?windows in a grid"):
        return "mac", {"control": "window", "value": "all_grid"}, "Arranging the windows"
    if full(r"maximi[sz]e(?: (?:this|the|it))?(?: window)?"):
        return "mac", {"control": "window", "value": "maximize"}, "Maximised"
    if full(r"(?:make (?:this|it) |go )?full ?screen(?: (?:this|it|the window))?|enter full ?screen"):
        return "mac", {"control": "window", "value": "fullscreen"}, "Full screen"
    if full(r"(?:take a |a |quick )?screenshot(?: (?:this|it|now|please))?|snap (?:it|this|the screen)|"
            r"(?:click|grab) (?:a )?screenshot"):
        return "screenshot", {"what": "screen"}, "Screenshot"
    if full(r"(?:start )?(?:recording|record) (?:my |the )?(?:whole )?screen|start (?:a )?screen recording|"
            r"start (?:a )?video recording"):
        return "screen_record", {"action": "start", "target": "screen"}, "Recording the screen"
    if full(r"stop (?:the )?(?:screen|video) recording|stop recording (?:the |my )?screen"):
        return "screen_record", {"action": "stop"}, "Stopping the recording"
    from mint.app import meet_call
    if meet_call.wants_end(t):
        return "google_meet", {"action": "end"}, "Leaving the call"
    if meet_call.wants_call(t):
        return "google_meet", {"action": "start"}, "Starting a Google Meet"   # (the session runs it: _meet_request)
    # Mint's meeting notes window (meeting_window.py); "open Apple Notes" / "open the Notes app" stay an app launch.
    if full(r"(?:open|show|bring up)(?: me)?(?: (?:my|the))? (?:meeting )?notes(?: window)?"):
        return "meeting_notes", {"action": "open"}, "Opening Notes"
    if full(r"(?:show|open)(?: me)?(?: (?:today'?s|the day'?s|my))? minutes"):
        return "meeting_notes", {"action": "minutes", "date": "today"}, "Today's minutes"
    if m := full(r"(?:scroll|page) (?:the page )?(up|down)(?: (a (?:bit|little)(?: more)?|a lot|more|further|again))?"):
        amount = {"a": 2}.get((m.group(2) or "").split(" ")[0], 5) if m.group(2) != "a lot" else 15
        return "scroll", {"direction": m.group(1), "amount": amount}, f"Scroll {m.group(1)}"
    if m := full(r"(?:(?:do (?:it|that) )?again|once more|(a (?:bit|little) )?more|keep (?:going|scrolling))"):
        when, tool, args = _last
        zoomed = tool == "press_key" and str(args.get("key")) in ("equal", "minus")
        if (tool == "scroll" or zoomed) and time.monotonic() - when < AGAIN_FOR:
            args = dict(args)
            if m.group(1) and tool == "scroll":
                args["amount"] = 2
            return tool, args, "Again"
    for words, key, modifiers, label in _BROWSER_KEYS:
        if full(words):
            return ("press_key", {"key": key, "modifiers": list(modifiers)}, label) if browser_in_front() else None
    if m := full(r"(?:open|launch)(?: up)?(?: the)? ([\w .+&'-]{2,40}?)( app)?"):
        if (m.group(2) or m.group(1) not in _AMBIGUOUS) and (name := app_named(m.group(1))):
            return "open_app", {"name": name}, f"Opening {name}"
    return None


def enabled() -> bool:
    from mint.core import prefs
    value = prefs.get("instant_commands")
    return True if value is None else bool(value)


_model_calls: list[tuple[float, str]] = []     # tools the model itself ran (so instant never repeats one)


def resolve(tool: str, args: dict) -> dict:
    """Relative volume becomes a level - read now, off the event loop."""
    global _louder
    if tool == "set_volume" and "delta" in args:
        _louder = (time.monotonic(), args["delta"] > 0)
        return {"level": max(0, min(100, _volume_now() + int(args["delta"])))}
    return args


def ran(tool: str, args: dict, said: str) -> tuple:
    global _last
    entry = (time.monotonic(), tool, dict(args), said)
    _last = entry[:3]
    _done.append(entry)
    del _done[:-10]
    if tool == "google_meet":            # (begun here with no end reported; the rest count in ended())
        from mint.app import autopilot
        autopilot.acted(tool)
    return entry


_running: dict = {}            # id(entry) of an instant command still at work -> entry
_results: dict = {}            # id(entry) -> (entry, what the tool said)


def started(entry: tuple) -> None:
    _running[id(entry)] = entry


def ended(entry: tuple, result: str) -> None:
    """An instant command is over. It counts as just done from now, not from when it began (a busy Finder takes longer
    than CLAIM_FOR), and what the tool said is kept for the model: it may have failed."""
    _running.pop(id(entry), None)
    now = (time.monotonic(), *entry[1:])
    for i, done in enumerate(_done):
        if done is entry:
            _done[i] = now
            _results[id(now)] = (now, " ".join(str(result or "").split())[:600])
            from mint.app import autopilot
            if autopilot._worked(result):
                autopilot.acted(entry[1])            # "Paused." right after is true
    while len(_results) > 10:
        del _results[next(iter(_results))]


async def settled(tool: str, args: dict | None = None, longest: float = 20.0) -> None:
    """Wait for the same instant command to be over (Finder takes a second or more), so claim() knows how it went."""
    import asyncio
    end = time.monotonic() + longest
    while time.monotonic() < end and any(t == tool and _same(tool, a, args or {})
                                         for _w, t, a, _s in list(_running.values())):
        await asyncio.sleep(0.05)


def model_ran(tool: str, args: dict | None = None) -> None:
    global _last
    _last = (time.monotonic(), tool, dict(args or {}))
    _model_calls.append((time.monotonic(), tool))
    del _model_calls[:-20]


def model_just_ran(tool: str, within: float = 6.0) -> bool:
    """The model already ran this tool for the sentence (its call can come before the transcript settles)."""
    now = time.monotonic()
    return any(t == tool and now - when < within for when, t in _model_calls)


def just_did(tool: str, args: dict, within: float = 4.0) -> bool:
    """Exactly this ran a moment ago (the words were read on this Mac first, and now come from Gemini too)."""
    now = time.monotonic()
    if "delta" in args:                     # "louder": kept as the level it came to (resolve)
        when, up = _louder
        return now - when < within and up == (args["delta"] > 0)
    return any(t == tool and now - when < within and _same(tool, a, args) for when, t, a, _ in _done)


def _same(tool: str, a: dict, b: dict) -> bool:
    if tool == "press_key":
        def keys(x):
            held = x.get("modifiers") or []
            held = [held] if isinstance(held, str) else held
            names = {"cmd": "command", "ctrl": "control", "opt": "option", "alt": "option"}
            return str(x.get("key", "")).lower(), sorted(names.get(str(h).lower(), str(h).lower()) for h in held)
        return keys(a) == keys(b)
    if tool == "scroll":
        return str(a.get("direction", "down")).lower() == str(b.get("direction", "down")).lower()
    if tool == "open_app":
        return str(a.get("name", "")).strip().lower() == str(b.get("name", "")).strip().lower()
    if tool == "set_volume":
        try:
            return abs(int(a.get("level", -99)) - int(b.get("level", 99))) <= 3
        except (TypeError, ValueError):
            return False
    if tool == "mac":
        if str(a.get("control", "")).lower() != str(b.get("control", "")).lower():
            return False
        va, vb = str(a.get("value", "")).lower(), str(b.get("value", "")).lower()
        from mint.tools import mac
        control = str(a.get("control", "")).lower()
        if control in mac.QUICK:                    # "hide the Dock" (on) and the model's "hide" are the same request
            from mint.tools import switches
            return switches.meaning(control, va) == switches.meaning(control, vb)
        # "brighter" vs the model's "up" are the same request; two different numbers are not, nor two layouts.
        return va == vb or (str(a.get("control")).lower() == "brightness" and not (va.isdigit() and vb.isdigit()))
    return str(a.get("action", "")).lower() == str(b.get("action", "")).lower()


def _plain(said: str) -> str:
    words = re.sub(_END, "", re.sub("^" + _POLITE, "", _tidy(said)))
    return " ".join(re.sub(r"[^\w ]+", " ", words).split())


def claim(tool: str, args: dict | None = None, heard: str = "") -> str | None:
    """The model asked for `tool`: if the same thing was just done instantly, say so (once), with what came of it,
    instead of doing it twice. A different request ("now make it 50") runs as usual. `heard`: all the user has said in
    this turn; when that is just the instant command, another tool that does the same (_STANDS_IN) is a repeat too."""
    now = time.monotonic()
    for i, entry in enumerate(_done):
        when, done_tool, done_args, said = entry
        running = id(entry) in _running
        same = done_tool == tool and (args is None or _same(tool, done_args, args or {}))
        if not same and tool in _STANDS_IN.get(done_tool, ()) and heard:
            same = _plain(heard) == _plain(said)
        if same and (running or now - when < CLAIM_FOR):
            if running:
                return (f"NOT FINISHED: it is already running (the user said '{said}'). Do not start it again, and do not "
                        "say it is done; say you're on it.")
            result = _results.pop(id(entry), (None, ""))[1]
            del _done[i]
            if result:
                from mint.app import autopilot
                failed = "" if autopilot._worked(result) else "FAILED: "       # (read by its start: autopilot, pending_work)
                return (f"{failed}It already ran the moment the user finished saying '{said}'. Its result: {result} "
                        "Do not do it again. If it worked, just confirm in two or three words (and pass on a note, if there "
                        "is one); if it did not, tell the user what went wrong.")
            return (f"Already done instantly the moment the user finished saying '{said}'. Do not do it again; "
                    "just confirm in two or three words.")
    return None
