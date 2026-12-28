# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Meetings: record a call without a bot, then write its transcript and notes.

    "record this meeting"                      "take notes of this call"
    "stop recording"                           "what did we decide in the Acme call?"
    "what were my action items from yesterday's standup?"

Nothing joins the call. MintRecorder (launcher/recorder, a small Swift helper inside
Mint.app) records two tracks on the Mac, side by side and on the same clock:

    others.wav   everything the Mac plays - the other people in Google Meet (in any
                 browser), Zoom, Teams, Slack huddles, FaceTime... - through a Core Audio
                 process tap (macOS 14.2+, the "System Audio Recording Only" permission)
    you.wav      the microphone

When the recording stops, both tracks are transcribed by Gemini in two-minute pieces
(silent pieces are skipped). Mic lines are "You", call lines are "Others", or the
speaker's name when it is said. Your voice leaking from the speakers into the mic (no
headphones) is dropped where the call track has the same words at the same time. Then a
Flash model writes the notes: summary, decisions, action items with owners, open
questions and key quotes with their times.

Everything goes into <storage>/Meetings/<YYYY-MM-DD HH.MM> <title>/:
transcript.md, notes.md, meta.json and the audio (compressed to .m4a afterwards).
Audio is uploaded to Gemini only for a recording the user started.
"""

from __future__ import annotations

import datetime as dt
import fcntl
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mint.app.pending_work import report
from mint.core import config, logs, nudge, pools

log = logging.getLogger("mint.tools.meetings")

TRACKS = (("you", "You"), ("others", "Others"))
NOTES_MODELS = [m for m in (os.environ.get("MINT_NOTES_MODEL"), "gemini-3.7-flash", "gemini-3.5-flash",
                            "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-lite-latest") if m]
KEEP_WAV = os.environ.get("MINT_MEETING_KEEP_WAV") == "1"
MEETING_SITES = re.compile(r"meet\.google\.com/[a-z]{3,4}-|teams\.(?:microsoft|live)\.com|zoom\.us/(?:wc|j)/|"
                           r"app\.zoom\.us|whereby\.com/|app\.slack\.com/huddle|meet\.jit\.si/|webex\.com/|around\.co/|"
                           r"discord\.com/channels/|gotomeet(?:ing)?\.com/|ringcentral\.com/", re.I)
# Slack on the web opens a huddle in a window of its own that has no address (it starts as about:blank and is filled by
# the Slack tab, which stays on /client/...): only its title says Slack. See huddle_window.
SLACK_TAB = re.compile(r"^https://(?:[\w-]+\.)*slack(?:-gov)?\.com/", re.I)
SLACK_TITLE = re.compile(r"(?:^|\s)[-\u2013|]\s+Slack\b(?P<after>(?:\s*\[[^\]]*\])?\W*)$", re.I)
NO_ADDRESS = re.compile(r"^(?:about:blank(?:[#?].*)?|missing value)?$", re.I)
CHROME_FAMILY = {"com.google.Chrome": "Google Chrome", "com.brave.Browser": "Brave Browser",
                 "com.microsoft.edgemac": "Microsoft Edge", "company.thebrowser.Browser": "Arc"}
# Meeting apps (and their helpers) by bundle id: one of them playing sound means the call is still on.
MEETING_BUNDLES = ("us.zoom.", "com.microsoft.teams", "com.apple.FaceTime", "com.cisco.webex", "Cisco-Systems.Spark",
                   "com.gotomeeting.", "com.around.", "co.teamgram.Tuple", "com.hnc.Discord", "com.skype.",
                   "com.apple.avconferenced")
# What may be offered as a meeting. NOT CALL_APPS in session.py: that list (every browser, recorders...) only
# decides where Mint steps aside from the mic. A meeting is a native call app, or a browser with a meeting tab.
NATIVE_CALL_APPS = ("us.zoom", "com.microsoft.teams", "com.apple.facetime", "com.apple.avconferenced",
                    "com.cisco.webex", "cisco-systems.spark", "com.tinyspeck.slackmacgap", "net.whatsapp.",
                    "desktop.whatsapp", "com.whatsapp.", "com.hnc.discord", "com.skype.", "ru.keepcoder.telegram",
                    "com.tdesktop.telegram", "com.logmein.gotomeeting", "com.gotomeeting.", "com.ringcentral",
                    "com.around.", "co.teamgram.tuple", "com.google.chrome.app.kjgfgldnnfoeklkmfkjfagphfepbbdan")
# Never a meeting, whatever else matches: voice assistants, dictation, recorders.
NEVER_MEETING = ("com.openai.", "com.anthropic.", "ai.perplexity.", "com.google.gemini", "com.electron.wispr",
                 "com.wispr", "com.superwhisper", "com.goodsnooze.macwhisper", "com.raycast.", "com.apple.siri",
                 "com.apple.assistant", "com.apple.speech", "com.apple.dictation", "com.loom.", "com.obsproject.",
                 "com.apple.quicktimeplayerx", "com.apple.voicememos")
# Browsers whose tabs can be read (Chrome family by AppleScript name, Safari); others are never offered.
# Chat apps: a voice note or clip also holds the mic, so these count as a call only while they play sound too.
CHAT_APPS = ("com.tinyspeck.slackmacgap", "net.whatsapp.", "desktop.whatsapp", "com.whatsapp.", "com.hnc.discord",
             "ru.keepcoder.telegram", "com.tdesktop.telegram")
# Browsers whose tabs can be read: bundle id -> AppleScript name. Helpers map to their parent exactly (browser_bundle).
BROWSER_NAMES = {**CHROME_FAMILY, "com.apple.Safari": "Safari"}

MAX_RECORDING = 4 * 3600   # the recorder stops by itself after this (its --seconds)
END_GRACE = 45             # default of prefs "meeting_end_grace": seconds with the call off the mic AND silent -> stop
AUTO_STOP_POLL = 5         # how often the call is checked while recording (seconds)
MEETING_DEBOUNCE = 15      # seconds a call must hold the mic before it is offered / auto-recorded
TABS_BUDGET = 4.0          # no further copy of a browser is asked for its tabs after this long
TAB_CACHE_TTL = 4.0        # a browser's tabs are read at most this often
RESUME_AFTER = 120         # an unfinished meeting folder untouched this long, with no recorder, is picked up
RETRY_WINDOW = 7 * 86400   # a failed / partial meeting keeps its raw WAVs this long for action=retry (sweep_audio)
AUTO_RETRIES = 3           # notes that failed (offline, the model busy, a full disk) are picked up again this often

_lock = threading.RLock()
LITE = False               # set by Mint Lite, which does the meetings (detection, recorder, notes) when it is running
WORKER = False             # set in the one-shot notes worker (`python -m ... meetings process <folder>`)
_rec: dict = {}            # the recording in progress (see "Recording"): proc, folder, title, started, levels...
_processing: dict[str, str] = nudge.NudgeDict()   # folder -> what is happening ("transcribing 3/10")


# --- Mint Lite does the meetings: the full Mint asks it ----------------------------------------------------------
# While a live Mint Lite owns "meetings" (lite_client), Lite detects calls, offers, records, shows the recorder pill and
# starts the notes worker. In the full Mint the functions below then answer from Lite (a cached look at lite.sock, never
# a wait on the main thread) or ask it to act. Lite gone: they work in this process, as they always did.

_listeners: list = []


def on_change(listener) -> None:
    """listener() whenever the meeting state changes here (Lite redraws its pill)."""
    _listeners.append(listener)


def off_change(listener) -> None:
    if listener in _listeners:
        _listeners.remove(listener)


def changed() -> None:
    nudge.poke()                         # the island / notch rest between events: this is one
    for listener in list(_listeners):
        try:
            listener()
        except Exception:
            log.debug("meeting listener", exc_info=True)


_remote_owner = {"at": -1e9, "on": False}
_rcache: dict = {"at": -1e9, "data": {}, "busy": False}


def lite_owns() -> bool:
    """The full Mint only: a live Mint Lite does the meetings (checked every 2 s at most)."""
    if LITE or WORKER:
        return False
    if _rec:
        return False                     # a recording of THIS process (started before Lite was back) is answered and stopped here
    now = time.monotonic()
    if now - _remote_owner["at"] > 2.0:
        try:
            from mint.app import lite_client
            on = lite_client.owns("meetings")
        except Exception:
            on = False
        _remote_owner.update(at=now, on=on)
    return bool(_remote_owner["on"])


def mark_recording_here(on: bool) -> None:
    """The full Mint's own recording is written to a marker file while a Lite exists, so Lite does not offer or start a second
    recording over it. Lite's own recordings never mark."""
    if LITE or WORKER:
        return
    try:
        from mint.app import lite_client
        path = lite_client.recording_here_path()
        if not on:
            path.unlink(missing_ok=True)
        elif lite_client.pid_path().exists():
            path.write_text(json.dumps({"pid": os.getpid()}))
    except OSError:
        log.debug("recording-here marker", exc_info=True)


def _remote(command: str, timeout: float = 5.0, **args) -> dict | None:
    """Ask Lite; its answer, or None when it can't be reached (the caller then does the job here)."""
    from mint.app import lite_client
    answer = lite_client.request(command, timeout, **args)
    return answer if answer.get("ok") else None


def _refresh_remote() -> None:
    try:
        answer = _remote("meeting_status", 1.5)
        if answer is not None:
            _rcache.update(at=time.monotonic(), data=answer)
    finally:
        _rcache["busy"] = False


def remote_state() -> dict:
    """Lite's meeting state (recording, phase, elapsed, title, levels, view, call, processing, ready, video, folder, text) as
    last seen: never waits (a refresh runs aside, once a second at most) except the very first look."""
    now = time.monotonic()
    if now - _rcache["at"] > 30:
        _rcache["busy"] = True
        _refresh_remote()
    elif now - _rcache["at"] > 1.0 and not _rcache["busy"]:
        _rcache["busy"] = True
        threading.Thread(target=_refresh_remote, daemon=True, name="meeting-remote").start()
    return _rcache["data"]


def remote_busy() -> bool:
    """Lite is recording or writing notes (the updater must not restart the app now)."""
    if not lite_owns():
        return False
    state = remote_state()
    return bool(state.get("recording") or state.get("phase") or state.get("processing"))


# --- Where things are ---------------------------------------------------------------------

def storage_root() -> Path:
    """The Mint storage folder: Settings > Storage, else ~/Documents/Mint."""
    try:
        from mint.core import prefs
        chosen = str(prefs.get("storage_folder") or "").strip()
    except Exception:
        chosen = ""
    return Path(os.path.expanduser(chosen)) if chosen else Path.home() / "Documents" / "Mint"


def meetings_root() -> Path:
    from mint.core import config
    return config.storage("Meetings")


def recorder_path() -> Path | None:
    """MintRecorder: $MINT_RECORDER, the dev build, then inside the app (config.app_bundles: also for Lite)."""
    explicit = os.environ.get("MINT_RECORDER", "")
    if explicit and os.path.isfile(explicit) and os.access(explicit, os.X_OK):
        return Path(explicit)
    return config.bundled_binary("MintRecorder", config.PROJECT_ROOT / "build" / "MintRecorder")


def _safe_name(title: str) -> str:
    name = re.sub(r"[/\\:*?\"<>|\n\r\t]+", " ", title).strip(" .")
    return re.sub(r"\s+", " ", name)[:80] or "Meeting"


def _stamp(seconds: float) -> str:
    seconds = int(max(0, seconds))
    h, rest = divmod(seconds, 3600)
    return f"{h}:{rest // 60:02d}:{rest % 60:02d}" if h else f"{rest // 60}:{rest % 60:02d}"


def _duration(seconds: float) -> str:
    minutes = int(round(seconds / 60))
    if seconds < 60:
        return f"{int(seconds)} s"
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"


def _read_meta(folder: Path) -> dict:
    try:
        return json.loads((folder / "meta.json").read_text())
    except (OSError, ValueError):
        return {}


def _write_meta(folder: Path, meta: dict) -> None:
    tmp = folder / f"meta.{threading.get_ident()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(meta, f, indent=1, ensure_ascii=False)
    tmp.replace(folder / "meta.json")


def _notify(text: str) -> None:
    if LITE or WORKER:
        return                           # no Mint session here to tell: the notification and Lite's pill say it
    try:
        from mint.tools.work import _notify_mint
        _notify_mint(text)
    except Exception as error:
        log.info("notify: %s", error)


# --- What the meeting is called ----------------------------------------------------------

def _recorder_json(*args: str, timeout: float = 5) -> dict:
    binary = recorder_path()
    if binary is None:
        return {}
    try:
        done = subprocess.run([str(binary), *args], capture_output=True, text=True, timeout=timeout)
        return json.loads(done.stdout.strip().splitlines()[-1]) if done.stdout.strip() else {}
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return {}


def meeting_status() -> dict:
    """Does a call look active? (meeting apps running, who holds the mic). Mint itself is left out."""
    return _recorder_json("meeting-status", "--ignore", str(os.getpid()))


def check() -> dict:
    """Permissions and devices, without asking for anything."""
    return _recorder_json("check")


def _calendar_title() -> str:
    """The calendar event happening now (or starting within 10 minutes), only if Calendar access
    was already given - never asks."""
    try:
        import EventKit
        from Foundation import NSDate
        if EventKit.EKEventStore.authorizationStatusForEntityType_(EventKit.EKEntityTypeEvent) not in (3, 4):
            return ""
        from mint.tools import everyday as skills
        store, problem = skills._event_store(EventKit.EKEntityTypeEvent)
        if problem or store is None:
            return ""
        now = time.time()
        predicate = store.predicateForEventsWithStartDate_endDate_calendars_(
            NSDate.dateWithTimeIntervalSince1970_(now - 4 * 3600), NSDate.dateWithTimeIntervalSince1970_(now + 600), None)
        best, best_score = "", -1.0
        for event in store.eventsMatchingPredicate_(predicate) or []:
            if event.isAllDay():
                continue
            begins = float(event.startDate().timeIntervalSince1970())
            ends = float(event.endDate().timeIntervalSince1970())
            if not (begins - 600 <= now <= ends + 300):
                continue
            where = " ".join(str(x or "") for x in (event.location(), event.notes(), event.URL()))
            # A call link beats a plain block of time; the most recently started wins ties.
            score = (2 if MEETING_SITES.search(where) or "zoom" in where.lower() else 0) + begins / 1e10
            if score > best_score:
                best, best_score = str(event.title() or ""), score
        return best.strip()
    except Exception as error:
        log.info("calendar title: %s", error)
        return ""


BROWSER_SITES = ("Google Meet", "Teams", "Zoom", "Slack huddle", "Discord", "Webex", "Call")     # what _site_name says


def _site_name(url: str) -> str:
    return ("Google Meet" if "meet.google" in url else "Teams" if "teams." in url else
            "Zoom" if "zoom.us" in url else "Slack huddle" if "slack.com" in url else
            "Discord" if "discord.com" in url else "Webex" if "webex.com" in url else "Call")


def huddle_window(url: str, title: str, slack_open: bool) -> bool:
    """Is this tab the window Slack on the web holds a huddle in? It has no address of its own and Slack's title
    ("Ana Ruiz (DM) - Northwind - Slack"), next to a Slack tab in the same browser (`slack_open`: it is what opened and
    fills it). A window that took over the Slack tab's address is known by the microphone Slack puts after its title.
    An ordinary Slack tab is no huddle, whatever else in the browser uses the microphone."""
    slack = SLACK_TITLE.search(title or "")
    if not slack:
        return False
    if NO_ADDRESS.match(url or ""):
        return slack_open
    return bool(SLACK_TAB.match(url)) and "\U0001f3a4" in slack["after"]


def _huddle_title(tab: str) -> str:
    """"Ana Ruiz (DM) - Northwind - Slack" -> "Huddle with Ana Ruiz", "design (Channel) - ..." -> "Huddle in #design";
    "" when the title names nobody ("- Northwind - Slack", the Huddles page)."""
    text = re.sub(r"^(?:[*!\u2022]|\(\d+\)|\s)+", "", SLACK_TITLE.sub("", tab or ""))
    marked = re.match(r"(.+?)\s*\((DM|Channel)\)(?:\s+-\s|$)", text, re.I)
    if marked:
        who = marked[1]
        return f"Huddle with {who}" if marked[2].upper() == "DM" else f"Huddle in #{who.lstrip('#')}"
    if text.startswith("-"):
        return ""                                       # "- Northwind": the window before anybody is in it
    name, dash, _workspace = text.partition(" - ")       # ("Ana Ruiz, Jo Park - Acme - Europe - 2 new items")
    if not dash or name.lower() in ("huddle", "huddles"):
        return ""
    return name if name.lower().startswith("huddle") else f"Huddle: {name}"


def _tab_script(name: str) -> str:
    """Every tab as "address<tab>title". One that can't be read (it is just closing) is left out, not the whole list."""
    # (the separators are made outside "tell": inside it `tab` is the browser's word for a tab, not the character, and no
    # title ever arrived)
    title = "name" if name == "Safari" else "title"
    return ('set {sep, nl} to {character id 9, character id 10}\n'
            f'tell application "{name}" to repeat with w in windows\nrepeat with t in tabs of w\ntry\n'
            f'set out to out & (URL of t) & sep & ({title} of t) & nl\nend try\nend repeat\nend repeat')


_running_cache: dict = {"at": -1e9, "ids": set()}


def _running_bundles() -> set[str]:
    """Bundle ids of the running apps (cached 2 s: the mic poll is fast)."""
    now = time.monotonic()
    if now - _running_cache["at"] < 2.0:
        return set(_running_cache["ids"])
    try:
        import AppKit
        ids = {str(a.bundleIdentifier() or "") for a in AppKit.NSWorkspace.sharedWorkspace().runningApplications()}
    except Exception:
        ids = set()
    _running_cache.update(at=now, ids=ids)
    return set(ids)


def _read_tabs(name: str) -> list[tuple[str, str]]:
    """[(url, title)] of every tab of a RUNNING browser (the caller checked; this never launches one, opens or
    focuses anything). Chrome, Brave and Edge are asked by process number, every running copy (browser_tabs, about 0.05 s):
    a script by name reaches only one copy, or fails when that is an agent's. When one did not answer, and for the others,
    one osascript, up to 4 s. Never on a fast poll without the cache (meeting_tab)."""
    from mint.tools import browser_tabs
    copies = browser_tabs.instances(next((b for b, n in CHROME_FAMILY.items() if n == name), ""))
    tabs, missed, began = [], not copies, time.monotonic()
    for pid in copies:
        if time.monotonic() - began > TABS_BUDGET:
            missed = True
            break
        found = browser_tabs.read(pid)
        if found is None and pid == copies[0]:            # the user's own (open longest) may just have been busy
            found = browser_tabs.read(pid)
        if found is None:
            missed = True
        tabs += found or []
    if missed:
        tabs += [tab for tab in _script_tabs(name) if tab not in tabs]
    return tabs


def _script_tabs(name: str) -> list[tuple[str, str]]:
    """The same, asked with a script by the browser's name (macOS asks the user for permission the first time)."""
    try:
        done = subprocess.run(["osascript", "-e", f'set out to ""\n{_tab_script(name)}\nreturn out'],
                              capture_output=True, text=True, timeout=4)
    except (OSError, subprocess.TimeoutExpired):
        return []
    tabs = []
    for line in done.stdout.splitlines():
        url, _, title = line.partition("\t")
        tabs.append((url, title.strip()))
    return tabs


_tab_cache: dict[str, tuple[float, list]] = {}


def meeting_tabs(name: str, ttl: float = TAB_CACHE_TTL) -> list[tuple[str, str]]:
    """[(site, tab title)] of EVERY meeting tab in the running browser `name` ("Google Chrome", "Safari"...).
    Cached `ttl` seconds per browser, so the 1.5 s mic poll costs one osascript every few seconds."""
    now = time.monotonic()
    with _lock:
        hit = _tab_cache.get(name)
        if hit and now - hit[0] < ttl:
            return list(hit[1])
    tabs = _read_tabs(name)
    slack_open = any(SLACK_TAB.match(url) for url, _title in tabs)
    # A huddle's window is only there during the huddle; a Teams or Discord tab may be open all day: huddles first.
    found = [("Slack huddle", title) for url, title in tabs if huddle_window(url, title, slack_open)]
    found += [(_site_name(url), title) for url, title in tabs if MEETING_SITES.search(url)]
    with _lock:
        _tab_cache[name] = (time.monotonic(), found)
    return list(found)


def meeting_tab(name: str, ttl: float = TAB_CACHE_TTL) -> tuple[str, str]:
    """The first meeting tab of the browser `name`: (site, title), else ("", "")."""
    found = meeting_tabs(name, ttl)
    return found[0] if found else ("", "")


def _browser_call(site: str = "") -> tuple[str, str]:
    """(site, tab title) of a call open in a running Chromium browser or Safari - of that `site` when given - else
    ("", "")."""
    running = _running_bundles()
    names = [name for bundle, name in CHROME_FAMILY.items() if bundle in running]
    if "com.apple.Safari" in running:
        names.append("Safari")
    for name in names:
        for found in meeting_tabs(name, ttl=0):
            if found[0] and site in ("", found[0]):
                return found
    return "", ""


def browser_bundle(bundle: str) -> str:
    """The browser app a mic-holding process belongs to, by exact id: the app itself or its ".helper..." processes
    (com.google.Chrome.helper -> com.google.Chrome; com.google.Chrome.canary.* is another app). A web view of any
    app (com.apple.WebKit.*) is taken for Safari's - the caller then needs Safari running."""
    low = (bundle or "").lower()
    if any(low.startswith(p) for p in NEVER_MEETING):
        return ""
    for known in BROWSER_NAMES:
        k = known.lower()
        if low == k or low.startswith(k + ".helper"):
            return known
    if low.startswith("com.apple.webkit.") or low.startswith("com.apple.safari."):
        return "com.apple.Safari"
    return ""


def browser_name(bundle: str) -> str:
    """The scriptable browser name ("Google Chrome", "Safari") a process belongs to, else ""."""
    return BROWSER_NAMES.get(browser_bundle(bundle), "")


def is_native_call_app(bundle: str) -> bool:
    low = (bundle or "").lower()
    return bool(low) and not any(low.startswith(p) for p in NEVER_MEETING) and \
        any(low.startswith(p) for p in NATIVE_CALL_APPS)


def meeting_caller(users: list[dict], tabs=None, running=None, outputs=None, keep: str = "") -> dict | None:
    """Which process holding the mic is a MEETING (not a voice assistant, dictation, a recorder)? A native call
    app (a chat app only while it also plays sound), or a browser that is RUNNING while one of its tabs is a
    meeting site. -> {"key", "name", "user"} or None. `users` are audio_devices.mic_users(); `outputs` the
    lower-cased bundle ids playing sound; `running` the running bundle ids; `tabs` reads a browser's tabs.
    `keep`: the key of the browser call being tracked - it stays the call while its meeting tab is still open and the
    browser still plays sound, although the mic was let go (muted), so a muted call is not taken for an ended one."""
    def calls_in(name: str) -> list[tuple[str, str]]:
        return [c for c in ([tabs(name)] if tabs else meeting_tabs(name)) if c[0]]

    def tracked(parent: str, calls: list[tuple[str, str]]) -> tuple[str, str] | None:
        """The call being tracked, while its tab is still there and doesn't say it is over: tabs that change places, or
        another meeting tab, don't make it a new call."""
        held = next((c for c in calls if keep == f"{parent}:{c[0]}" and not tab_over(c[1])), None)
        # (A Teams or Discord tab stays open all day: a huddle that starts then is the call, not that tab.)
        return None if held and held[0] in ("Teams", "Discord") and calls[0][0] == "Slack huddle" else held
    outputs = {o.lower() for o in (outputs or ())}
    for user in users:
        bundle = str(user.get("bundle") or "")
        if not is_native_call_app(bundle):
            continue
        low = bundle.lower()
        chat = next((p for p in CHAT_APPS if low.startswith(p)), "")
        if chat and not any(o.startswith(chat) for o in outputs):
            continue                                  # a voice note: the mic alone proves nothing
        return {"key": low, "name": str(user.get("name") or bundle), "user": user}
    asked = set()
    for user in users:
        parent = browser_bundle(str(user.get("bundle") or ""))
        if not parent or parent in asked:
            continue
        asked.add(parent)
        if parent not in (_running_bundles() if running is None else running):
            continue                                  # asking would launch it
        calls = calls_in(BROWSER_NAMES[parent])
        call = tracked(parent, calls) or next(iter(calls), None)
        if call:
            return {"key": f"{parent}:{call[0]}", "name": call[0], "user": user}
    if keep and ":" in keep:
        parent = keep.partition(":")[0]
        if parent in BROWSER_NAMES and any(o.startswith(parent.lower()) for o in outputs) and \
                parent in (_running_bundles() if running is None else running):
            call = tracked(parent, calls_in(BROWSER_NAMES[parent]))
            if call:
                return {"key": keep, "name": call[0], "user": {"bundle": parent, "name": BROWSER_NAMES[parent]},
                        "muted": True}
    return None


def mic_set(users: list[dict]) -> frozenset:
    """Who holds the mic, as a comparable value: (pid, bundle) of each of audio_devices.mic_users(). A meeting answer
    belongs to ONE such set - when the set changes (the mic user switched) the cached answer is stale and is dropped
    at once, never served for the next few seconds (see session._meeting_poll)."""
    return frozenset((u.get("pid"), str(u.get("bundle") or "").lower()) for u in users or ())


def answer_for(cached: dict | None, asked_for: frozenset | None, users: list[dict]) -> dict | None:
    """The cached meeting answer, only while it still answers for the people now holding the mic."""
    return cached if cached is not None and asked_for == mic_set(users) else None


_CALL_APPS = {"google meet", "teams", "microsoft teams", "zoom", "zoom.us", "zoom workplace", "slack", "slack huddle",
              "discord", "webex", "whatsapp", "facetime", "skype", "telegram", "gotomeeting", "goto meeting", "whereby", "jitsi", "ringcentral", "around",
              "tuple", "google chrome", "brave browser", "microsoft edge", "arc", "safari"}


def _untitled(title: str) -> bool:
    """A name Mint gave ("Meeting", "Zoom call"), not one from the calendar or the user ("Sales call")."""
    name = " ".join(str(title or "").replace("\u200e", "").lower().split())
    return name in ("", "meeting", "call", "call call") or name.removesuffix(" call") in _CALL_APPS


def _app_call() -> str:
    """"Zoom call": the meeting app on the microphone now, or ""."""
    app = meeting_status().get("call_app")
    return f"{app} call" if app and app != "browser" else ""


_huddle = {"title": ""}         # the last name guess_title took from a huddle's window (not the calendar's, not the user's)


def guess_title() -> str:
    """From the calendar event now, else the call's browser tab, else the meeting app in use."""
    _huddle["title"] = ""
    title = _calendar_title()
    if title:
        return title
    call = str(on_call().get("app") or "")
    if call and call not in BROWSER_SITES:
        return _app_call()                          # a call in the Zoom app: not named after a Teams tab left open
    site, tab = _browser_call(call)
    if site == "Slack huddle":
        _huddle["title"] = _huddle_title(tab)[:80]
        return _huddle["title"] or f"{site} call"
    if site:
        # Only Google Meet's title is the meeting's: "Meet - Weekly sync". Teams and Zoom put the page there ("Chat",
        # "Zoom Meeting"), "Meet - abc-defg-hij" says nothing, and a tab nobody is known to be in may be an old one.
        named = re.fullmatch(r"(?:Google )?Meet\s*[-\u2013|:]\s*(.+)", tab) if call == site == "Google Meet" else None
        if named and not re.fullmatch(r"[a-z]{3,4}-[a-z]{3,4}-[a-z]{3,4}", named[1]):
            return named[1][:80]
        return f"{site} call"
    return _app_call()


# --- Recording ----------------------------------------------------------------------------

# One recording at a time. `_rec` is that recording's own dict, replaced (never emptied in place) when it
# ends, so a thread holding it - the reader, stop(), the call watcher - never picks up the next one:
#   {"starting": True, "title", "started"}      while start() guesses the title and launches the recorder
#   {"proc", "folder", "title", "started", ...} recording ({"stopping": True} once it is being stopped)

# --- The call Mint has noticed (set by the session when a call app takes the mic) ------------

_call: dict = {}


def call_started(app: str) -> None:
    """A call app took the microphone: the recorder control appears. Its title is looked up aside."""
    with _lock:
        before = _call.get("app")
        if before == app:
            return
        _call.update(app=app, since=time.time(), title="")
        if not before and _rec.get("proc") is not None and not _rec.get("stopping"):
            _rec["in_call"] = True         # recording already, then a call began: the recording belongs to it too
            _rec.pop("call_over_at", None)
    changed()

    def look():
        try:
            title = guess_title()
        except Exception:
            title = ""
        with _lock:
            if _call.get("app") == app:
                _call["title"] = title
    threading.Thread(target=look, daemon=True, name="meeting-title").start()


def call_ended(app_gone: bool = True) -> None:
    """The call's offer goes. With `app_gone` (the call app let go of the microphone or quit, see
    lite_meetings.GONE_AFTER) a recording that belongs to the call (started during it, or by it - whoever started
    it) is marked "call over": _watch_call stops it once the recorder agrees for end_grace() seconds (or cannot tell
    for that long). A call app that still holds the microphone (a quiet Slack huddle) is not over: no mark."""
    with _lock:
        was = bool(_call)
        _call.clear()
        if app_gone and _rec.get("in_call") and _rec.get("proc") is not None and not _rec.get("stopping"):
            _rec.setdefault("call_over_at", time.time())
    if was:
        changed()


def on_call() -> dict:
    """{"app", "since", "title"} while a call has the microphone, else {}."""
    if lite_owns():
        return dict(remote_state().get("call") or {})
    with _lock:
        return dict(_call)


def phase() -> str:
    """starting | recording | stopping | "" - for the recorder control."""
    if lite_owns():
        return str(remote_state().get("phase") or "")
    with _lock:
        if _rec.get("starting"):
            return "starting"
        if _rec.get("stopping"):
            return "stopping"
        if is_recording():
            return "recording"
        return "starting" if _rec else ""


def current_title() -> str:
    if lite_owns():
        return str(remote_state().get("title") or "")
    with _lock:
        return str(_rec.get("title") or "")


def processing() -> dict:
    """Meetings whose notes are being written: folder -> what is happening."""
    if lite_owns():
        return dict(remote_state().get("processing") or {})
    with _lock:
        return dict(_processing)


def is_recording() -> bool:
    if lite_owns():
        return bool(remote_state().get("recording"))
    with _lock:
        proc = _rec.get("proc")
        return (proc is not None and (proc.poll() is None or bool(_rec.get("restarting")))
                and not _rec.get("stopping"))


def elapsed() -> float:
    if lite_owns():
        state = remote_state()
        return float(state.get("elapsed") or 0.0) if state.get("recording") else 0.0
    with _lock:
        return time.time() - _rec["started"] if is_recording() else 0.0


def busy() -> bool:
    """Recording (or starting / stopping one) or still writing notes (Mint must stay loaded). Not when Lite does it:
    Lite keeps going without the full Mint."""
    if lite_owns():
        return False
    with _lock:
        return bool(_rec) or bool(_processing)


def levels() -> dict:
    """The latest input levels (RMS 0..1) for a recording indicator: {"others", "you", "seconds"}."""
    if lite_owns():
        return dict(remote_state().get("levels") or {})
    with _lock:
        return dict(_rec.get("levels") or {})


def _drop(rec: dict) -> None:
    """Forget `rec` as the current recording (only if it still is)."""
    global _rec
    _v2_active_stop(rec)
    with _lock:
        if _rec is rec:
            _rec = {}
            nudge.poke()
    mark_recording_here(False)
    changed()


def _has_audio(folder: Path) -> bool:
    """At least a second of sound on disk (a WAV header alone is 44 bytes) - in the folder, or in a later part of a
    recording the recorder restarted (folder/parts/N)."""
    places = [folder]
    try:
        places += [p for p in (folder / "parts").iterdir() if p.is_dir()]
    except OSError:
        pass
    for place in places:
        for name, _label in TRACKS:
            for ext, least in ((".wav", 44 + 32000), (".m4a", 1000)):
                try:
                    if (place / f"{name}{ext}").stat().st_size > least:
                        return True
                except OSError:
                    pass
    return False


RESTART_WINDOW = 120.0           # the recorder dying twice inside this many seconds is a crash loop: give up (yogurt's rule)
RESTART_MAX = 2                  # restarts allowed inside RESTART_WINDOW (a long call may see a few unrelated crashes)
RESTART_BACKOFF = (1.0, 3.0)     # seconds to wait before restart number 1, 2 inside the window
MAX_PARTS = 20                   # parts of one recording, however far apart the crashes


def _read_events(rec: dict, proc, started: threading.Event) -> dict:
    """Read the recorder's JSON lines until it closes stdout. -> which of "stopped" / "error" it said."""
    said = {"stopped": False, "error": False}
    for line in proc.stdout:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("event")
        with _lock:
            if kind == "started":
                now = {"others": bool(event.get("system_audio")), "you": bool(event.get("mic"))}
                before = rec.get("tracks") or {}
                rec["tracks"] = {k: bool(now[k] or before.get(k)) for k in now}      # (a later part may lack one)
                rec["input_device"] = event.get("input_device", "") or rec.get("input_device", "")
                # Each recorder's audio clock starts when IT is going (after setup, maybe a permission prompt), not
                # when it was launched: a part sits at the gap between its "started" and part 1's.
                heard = time.time()
                if rec.get("audio_started") is None:
                    rec["audio_started"] = heard
                elif rec.get("part", 1) > 1:
                    rec["part_offset"] = heard - rec["audio_started"]
                    try:
                        from mint.tools import meeting_parts
                        meeting_parts.write_offset(meeting_parts.part_folder(rec["folder"], rec["part"]),
                                                   rec["part_offset"])
                    except OSError:
                        log.info("part offset", exc_info=True)
                started.set()
            elif kind == "level":
                rec["levels"] = {k: event.get(k) for k in ("others", "you", "seconds")}
                if rec.get("part", 1) > 1 and rec["levels"].get("seconds") is not None:
                    rec["levels"]["seconds"] = int(rec["levels"]["seconds"] + rec.get("part_offset", 0))
            elif kind == "warning":
                rec.setdefault("warnings", []).append(str(event.get("message", "")))
            elif kind == "error":
                rec["error"] = str(event.get("message", ""))
                said["error"] = True
                started.set()
            elif kind == "stopped":
                said["stopped"] = True
                rec["seconds"] = float(event.get("seconds") or 0)
                rec["why"] = str(event.get("why") or "")
                rec["had_sound"] = {k: bool(event.get(f"{k}_had_sound") or (rec.get("had_sound") or {}).get(k))
                                    for k in ("others", "you")}
    return said


def _pause(rec: dict, seconds: float) -> bool:
    """Wait `seconds` (the recording being stopped by hand ends the wait). -> True when it was stopped."""
    end = time.time() + seconds
    while time.time() < end:
        with _lock:
            if rec.get("stopping") or _rec is not rec:
                return True
        time.sleep(min(0.2, max(0.0, end - time.time())))
    with _lock:
        return bool(rec.get("stopping")) or _rec is not rec


def _mic_args(mic: bool) -> list[str]:
    """What Settings say about the microphone, for the recorder (launcher/recorder/MicChoice.swift decides)."""
    if not mic:
        return ["--no-mic"]
    from mint.core import prefs
    uid = str(prefs.get("input_device") or "")
    return (["--mic", uid] if uid else []) + (["--bluetooth-mic"] if prefs.get("bluetooth_mic") else [])


def _restart_recorder(rec: dict):
    """The recorder died mid-call (no "stopped" line): start it again as the next part of the same recording, in
    folder/parts/N, on the same clock (part.json says when it began; meeting_parts.join puts the parts together in
    the after-call pipeline, with silence over the gap). Bounded: a third death inside RESTART_WINDOW, MAX_PARTS parts,
    or less than a minute left of the time limit gives up. -> the new process, or None (finish the recording)."""
    from mint.tools import meeting_parts
    now = time.time()
    with _lock:
        recent = [t for t in rec.get("crashes", []) if now - t < RESTART_WINDOW]
        number = rec.get("part", 1) + 1
        left = MAX_RECORDING - (now - rec["started"])
        if (len(recent) >= RESTART_MAX or number > MAX_PARTS or left < 60 or rec.get("binary") is None
                or rec.get("stopping") or _rec is not rec):
            return None
        rec["crashes"] = recent + [now]
    delay = RESTART_BACKOFF[min(len(recent), len(RESTART_BACKOFF) - 1)]
    try:
        if _pause(rec, delay):
            return None
        offset = time.time() - (rec.get("audio_started") or rec["started"])    # (provisional: see _read_events)
        folder = meeting_parts.part_folder(rec["folder"], number)
        meeting_parts.write_offset(folder, offset)
        with _lock:
            if rec.get("stopping") or _rec is not rec:
                return None
            proc = subprocess.Popen([str(rec["binary"]), "record", "--out", str(folder), "--seconds",
                                     str(int(left))] + _mic_args(rec.get("mic", True)),
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    text=True, bufsize=1)
            rec.update(proc=proc, part=number, part_offset=offset)
            rec.pop("restarting", None)
            rec.setdefault("warnings", []).append(
                f"the recorder stopped by itself and was started again at {_stamp(offset)}; a few seconds around "
                "then may be missing")
        log.warning("recorder died: restarted as part %d at %s", number, _stamp(offset))
        return proc
    except OSError:
        log.warning("recorder could not be restarted", exc_info=True)
        return None


def _reader(rec: dict, started: threading.Event) -> None:
    proc = rec["proc"]
    while True:
        said = _read_events(rec, proc, started)
        started.set()
        with _lock:
            alive = _rec is rec and not rec.get("stopping")
            crashed = alive and not said["stopped"] and not said["error"] and rec.get("tracks") is not None
            if crashed:
                rec["restarting"] = True        # from this moment a stop is a stop of a recording, not "none running"
        if crashed:
            proc.wait()
            for pipe in (proc.stdin, proc.stdout):          # (a dead recorder's pipes are not left open)
                try:
                    pipe.close()
                except (OSError, ValueError, AttributeError):
                    pass
            nxt = _restart_recorder(rec)
            if nxt is not None:
                proc = nxt
                continue
        break
    rec["eof"].set()
    proc.wait()
    with _lock:
        rec.pop("restarting", None)
        if _rec is not rec or rec.get("stopping"):
            return
        rec["stopping"] = True          # this thread finishes it
        nudge.poke()
        answered = rec.get("answered")
        folder = rec["folder"]
        if rec.get("why") == "time limit":
            reason = f"it reached the {_duration(MAX_RECORDING)} limit"
        else:
            reason = rec.get("error") or f"the recorder exited ({proc.returncode})"
    log.warning("recorder ended: %s", reason)
    if _has_audio(folder):
        _finish_recording(rec, reason=reason)
        _notify(report(f"(Meeting recording stopped by itself: {reason}. Writing the transcript and notes of what "
                       "was recorded; tell the user briefly.)", True))
        return
    # Nothing was recorded (a permission refused, the device gone at once): no empty meeting is left behind.
    _stop_video(rec)
    _drop(rec)
    shutil.rmtree(folder, ignore_errors=True)
    if answered:
        _notify(report(f"(The meeting recording could not start: {reason}. Nothing was recorded; tell the user "
                       "briefly.)", False))


# A meeting tab that says the call is over (Meet "You left the meeting" / "Rejoin", Zoom "Meeting ended", Teams
# "You left" / "Thanks for joining"): its sound is not the call.
ENDED_TAB = re.compile(r"(?:you(?:'ve|\u2019ve| have)? left(?: the (?:meeting|call|webinar))?|"
                       r"(?:the |this |your )?(?:meeting|call|webinar)(?: has| was)?(?: been)? ended(?: (?:by|for) .*)?|"
                       r"thanks for joining.*|rejoin(?: (?:the )?(?:meeting|call))?|"
                       r"you(?:'ve|\u2019ve| have| were)?(?: been)? removed from .*)[.!]?", re.I)
_TAB_BRAND = re.compile(r"\s*[-\u2013|]\s*(?:Google Meet|Meet|Microsoft Teams|Zoom)$", re.I)


def tab_over(title: str) -> bool:
    """Does this meeting tab's title say the call is over? The whole title must: "Rejoin rate review" is a meeting."""
    return bool(ENDED_TAB.fullmatch(_TAB_BRAND.sub("", " ".join(str(title or "").split()))))


BROWSER_MUTED_MAX = 20 * 60    # a browser call that let go of the mic (muted) counts this long on its sound alone


WINDOW_GONE = 8.0              # a Zoom call whose meeting window has been gone this long is over, though Zoom keeps the mic
MEETING_WINDOW = re.compile(r"zoom meeting|zoom webinar", re.I)


def _same_call(info: dict, state: dict) -> bool:
    """A native call app holds the mic. Is it THIS recording's call? The recording binds to the call app that held
    the mic first (state["app"]). It stays the same call while that app is among the apps on the mic (the recorder's
    "call_app" is only the FIRST holder and can flip between two apps; "call_apps" lists them all). When the bound app
    has no process on the mic any more (it let go, or only its mic helper left) and another call app holds it, that
    is another call: not this one (the end grace then stops the recording as usual). A Zoom call whose meeting window
    - once seen - has been gone for WINDOW_GONE seconds is over even while Zoom keeps the mic (state["window_gone"]);
    a minimised window or one on another desktop is still listed, and a list with no readable title (no Screen
    Recording permission, the list failed) says nothing: neither seen nor gone."""
    now = time.time()
    app = str(info.get("call_app") or "")
    on_mic = info.get("call_apps")
    on_mic = set(on_mic) if isinstance(on_mic, dict) else ({app} if app else set())
    if not state.get("app"):
        state["app"] = app
    elif state["app"] not in on_mic:
        return False
    titles = info.get("call_windows")
    if state["app"] == "Zoom" and app == "Zoom" and isinstance(titles, list) and any(str(t).strip() for t in titles):
        if any(MEETING_WINDOW.search(str(t)) for t in titles):
            state["window_seen"], state["window_at"] = True, now
        elif state.get("window_seen") and now - state.get("window_at", now) >= WINDOW_GONE:
            state["window_gone"] = True
            return False
    return True


def _call_active(recorder_pid: int, state: dict | None = None) -> bool | None:
    """Is the call still on? A native call app on the mic or playing sound, or a browser holding the mic while one
    of its tabs is a meeting. None when the recorder cannot tell."""
    info = _recorder_json("meeting-status", "--ignore", f"{os.getpid()},{recorder_pid}")
    if not info:
        return None
    state = state if state is not None else {}
    if info.get("call_likely"):
        return _same_call(info, state)
    outputs = [str(b) for b in info.get("audio_output_users") or []]
    if any(b.startswith(MEETING_BUNDLES) for b in outputs):
        return True
    # A browser: holding the mic with a meeting tab is the call. Muted (mic released) while its sound plays still
    # counts - but only on a tab that doesn't say the call is over, and for BROWSER_MUTED_MAX after the browser
    # last held the mic in this recording, so a forgotten tab next to a video can't keep recording for hours.
    now = time.time()
    state.setdefault("since", now)
    on_mic = bool(info.get("browser_on_mic"))
    if not (on_mic or any(browser_name(b) for b in outputs)):
        return False
    running = _running_bundles()
    names = [n for bundle, n in CHROME_FAMILY.items() if bundle in running]
    if "com.apple.Safari" in running:
        names.append("Safari")
    tabs = [t for n in names for t in meeting_tabs(n)]
    if on_mic:
        if any(site for site, _t in tabs):
            state["mic_at"] = now
            return True
        return False
    if now - state.get("mic_at", state["since"]) >= BROWSER_MUTED_MAX:
        return False
    return any(site and not tab_over(title) for site, title in tabs)


def end_grace() -> float:
    """Seconds the call must be gone (off the mic and silent) before the recording stops: prefs meeting_end_grace."""
    try:
        from mint.core import prefs
        value = float(prefs.get("meeting_end_grace"))
    except Exception:
        return float(END_GRACE)
    return min(1800.0, max(5.0, value)) if value == value else float(END_GRACE)


def _watch_call(rec: dict) -> None:
    """Stop the recording like a meeting app does: once the call app / meeting tab has let go of the mic AND
    stopped playing sound for prefs "meeting_end_grace" seconds, the notes are written in the background. Only
    after a call was seen at all - an in-person recording (just the mic) is stopped by hand."""
    seen, quiet_since, state = False, time.time(), {}
    while not rec["eof"].wait(AUTO_STOP_POLL):
        with _lock:
            if _rec is not rec or rec.get("stopping"):
                return
            proc = rec["proc"]              # (a recorder that died is started again: a new process)
        with pools.pool():                  # (this thread has no autorelease pool: CoreAudio / AppKit calls leaked)
            active = _call_active(proc.pid, state)
        now = time.time()
        if state.pop("window_gone", None):           # the call's window is gone: the call is over, whatever Zoom holds
            _stop_call_over(rec, WINDOW_GONE, "its meeting window closed")
            return
        over = rec.get("call_over_at")          # the call app let go of the mic (call_ended)
        if rec.get("in_call") and not seen:      # a call noticed after the recording began belongs to it too: it
            seen, quiet_since = True, now        # is quiet from now, not from when the watcher started
        if active:
            seen, quiet_since = True, now
            rec.pop("call_over_at", None)
            continue
        grace = end_grace()
        if over and now - over >= grace:         # the call app let go of the mic, and the recorder does not hear a
            _stop_call_over(rec, now - over)     # call either (False) or cannot tell (None): the call is over
            return
        if active is None:
            continue
        if seen and now - quiet_since >= grace:
            _stop_call_over(rec, now - quiet_since)
            return


def _stop_call_over(rec: dict, quiet: float, why: str = "") -> None:
    log.info("no call for %d s: stopping the recording", quiet)
    if why:
        text = _stop(rec, reason="the call ended")
        if text.startswith("Stopped"):
            _notify(report(f"(Meeting notes) The call is over ({why}), so I stopped recording '{rec['title']}'. "
                           "Writing the transcript and notes now. (Tell the user briefly.)", True))
        return
    text = _stop(rec, reason="the call ended")
    if text.startswith("Stopped"):
        _notify(report(f"(Meeting notes) The call is over, so I stopped recording '{rec['title']}' - nothing has "
                       f"used the microphone or played call sound for {_duration(quiet)}. Writing the "
                       "transcript and notes now. (Tell the user briefly.)", True))


# --- The small recorder (island.py) -------------------------------------------------------------

_view = {"mode": "full"}      # the recorder capsule while recording: "full" | "mini" (a tiny pill) | "hidden"


def recorder_view() -> str:
    if lite_owns():
        return str(remote_state().get("view") or "full")
    with _lock:
        return str(_view["mode"])


def set_recorder_view(mode: str) -> None:
    if lite_owns() and _remote("meeting_show", 3.0, mode=mode) is not None:
        return
    with _lock:
        _view["mode"] = mode if mode in ("full", "mini", "hidden") else "full"
    changed()


def show_recorder() -> str:
    """Bring the recorder capsule back (it was minimised or hidden). Any thread."""
    if lite_owns():
        answer = _remote("meeting_show", 3.0, mode="full")
        if answer is not None:
            return str(answer.get("text") or "The recorder is showing.")
    if not is_recording() and phase() not in ("starting", "stopping"):
        return "No meeting is being recorded."
    set_recorder_view("full")
    return f"The recorder is showing ({_stamp(elapsed())} so far)."


def start(title: str = "", video: bool = False, mic: bool = True) -> str:
    """Record the meeting's audio (the user's mic and the call) - and with `video`, the call's window too,
    into the same folder."""
    global _rec
    from mint.core import parts
    if not parts.on("meetings"):
        return parts.off_words("meetings")
    if LITE:
        from mint.app import lite_client
        if lite_client.mint_recording():
            return MINT_RECORDING                  # the full Mint's recorder is on this call: no second one over it
    if lite_owns():
        answer = _remote("meeting_start", 40.0, title=title, video=bool(video), mic=bool(mic))
        if answer is not None:
            return str(answer.get("text") or "")
    with _lock:
        if _rec.get("starting"):
            return "Already starting a recording."
        if _rec.get("stopping"):
            return f"Still stopping the recording of '{_rec['title']}' - try again in a moment."
        if is_recording():
            return f"Already recording '{_rec['title']}' ({_stamp(elapsed())} so far)."
        if _rec:
            return "The last recording is just ending - try again in a moment."
        # Taken now: guessing the title can take a while, and a second start must not launch a second recorder.
        rec = {"starting": True, "title": (title or "").strip() or "Meeting", "started": time.time()}
        _rec = rec
        nudge.poke()
        _view["mode"] = "full"
    changed()
    try:
        from mint.tools import meeting_needs
        needs = meeting_needs.missing(fresh=True, ask=True)
        if needs:                                  # nothing could write it down or make notes of it: not recorded
            _drop(rec)
            return meeting_needs.short(needs)
        binary = recorder_path()
        if binary is None:
            _drop(rec)
            return "The meeting recorder (MintRecorder) is not installed. Run install.sh to rebuild Mint."
        title = (title or "").strip() or guess_title() or "Meeting"
        now = dt.datetime.now()
        folder = meetings_root() / f"{now:%Y-%m-%d %H.%M} {_safe_name(title)}"
        n = 2
        while folder.exists():
            folder = folder.with_name(f"{now:%Y-%m-%d %H.%M} {_safe_name(title)} ({n})")
            n += 1
        folder.mkdir(parents=True)
        os.chmod(folder, 0o700)
        meta = {"title": title, "started": now.isoformat(timespec="seconds"), "status": "recording"}
        if title == _huddle["title"]:
            meta["named_by"] = "huddle"             # the next huddle with the same person has the same name
        earlier = _earlier_part(title, now)
        if earlier is not None:
            meta["continues"] = earlier.name
        _v2_at_start(meta)
        _write_meta(folder, meta)
        if not parts.on("meetings"):               # switched off while the title was looked up
            _drop(rec)
            shutil.rmtree(folder, ignore_errors=True)
            return parts.off_words("meetings")
        try:
            proc = subprocess.Popen([str(binary), "record", "--out", str(folder), "--seconds", str(MAX_RECORDING)]
                                    + _mic_args(mic),
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    text=True, bufsize=1)
        except OSError as error:
            _drop(rec)
            shutil.rmtree(folder, ignore_errors=True)
            return f"Could not start the recorder: {error}"
    except BaseException:
        _drop(rec)
        raise
    started = threading.Event()
    with _lock:
        rec.pop("starting", None)
        rec.update(proc=proc, folder=folder, title=title, started=time.time(), warnings=[], levels={},
                   eof=threading.Event(), in_call=bool(_call.get("app")), binary=binary, mic=bool(mic), part=1)
    mark_recording_here(True)
    changed()
    threading.Thread(target=_reader, args=(rec, started), daemon=True, name="meeting-recorder").start()
    threading.Thread(target=_watch_call, args=(rec,), daemon=True, name="meeting-call-watch").start()
    if not parts.on("meetings"):                   # switched off just now: who did it saw nothing to stop yet
        _stop(rec)
        return parts.off_words("meetings")
    # The first recording may wait on a permission prompt: answer anyway after a few seconds.
    started.wait(8)
    if rec.get("error"):
        try:
            proc.wait(2)        # an error usually ends the recorder
        except subprocess.TimeoutExpired:
            pass
    with _lock:
        rec["answered"] = True
        error, warnings, tracks = rec.get("error"), list(rec.get("warnings", [])), rec.get("tracks")
        failed = bool(error) and proc.poll() is not None
        mine = failed and _rec is rec and not rec.get("stopping")
        if mine:
            rec["stopping"] = True
            nudge.poke()
    if failed:
        if mine:
            _drop(rec)
            shutil.rmtree(folder, ignore_errors=True)
        return f"Could not record: {error}"
    if not rec.get("stopping"):
        _v2_live_start(rec, folder)              # (also while macOS still asks for the recording permission)
        _v2_active_start(rec, folder)
    if tracks is None:
        return (f"Starting to record '{title}'. macOS may be asking for permission to record the microphone "
                "or system audio - approve it.")
    what = ("your microphone and the call audio" if tracks.get("you") and tracks.get("others")
            else "only your microphone" if tracks.get("you") else "only the call audio")
    if video:
        from mint.tools import screenrec
        call = on_call()
        answer = screenrec.record_meeting_video(folder / "video.mp4", call.get("app", ""), call.get("title", ""),
                                                mic=mic)
        if screenrec.recording_file() == str(folder / "video.mp4"):
            with _lock:
                rec["video"] = str(folder / "video.mp4")
            meta = _read_meta(folder)
            meta["video"] = "video.mp4"
            _write_meta(folder, meta)
            what += ", and a video of " + (answer.split("Recording ", 1)[-1].split(" (")[0] or "the call")
        else:
            what += f" (the video did not start: {answer[:160]})"
    text = f"Recording '{title}' - {what}. Say 'stop recording' when the meeting ends."
    if warnings:
        text += " Note: " + "; ".join(warnings)
    return text


def _finish_recording(rec: dict, reason: str = "") -> Path:
    """Close the recorder's paperwork for `rec` and start the transcript and notes in the background."""
    global _rec
    _stop_video(rec)
    _v2_live_stop(rec)
    _v2_active_stop(rec)
    folder = rec["folder"]
    with _lock:
        if _rec is rec:
            _rec = {}
            nudge.poke()
            _view["mode"] = "full"
        _processing[str(folder)] = "queued"      # busy() from the recording straight into the notes
    mark_recording_here(False)
    changed()
    meta = _read_meta(folder)
    seconds = rec.get("seconds") or (time.time() - rec["started"])
    if rec.get("part", 1) > 1:
        seconds = time.time() - rec["started"]          # the last part's clock starts late: the whole call's is the wall
    meta.update(title=rec["title"], seconds=round(seconds, 1), status="recorded",
                ended=dt.datetime.now().isoformat(timespec="seconds"), warnings=rec.get("warnings", []),
                tracks=rec.get("tracks") or {}, had_sound=rec.get("had_sound") or {},
                input_device=rec.get("input_device", ""))
    if reason:
        meta["stopped_because"] = reason
    if rec.get("in_call"):
        meta["call_seen"] = True            # (a call app held the mic, at the start or from some point of the recording)
    try:
        _write_meta(folder, meta)
    except OSError:                         # (a full disk: the notes are still started, and picked up again later)
        log.warning("meta.json of %s not written", folder.name, exc_info=True)
    if LITE:
        # Started now, in this thread (a quitting Lite must not lose it to a daemon thread); a thread waits for it.
        try:
            proc = spawn_worker(folder)
        except Exception:
            log.exception("starting the notes worker")
            proc = None
        threading.Thread(target=_after_worker, args=(folder, proc), daemon=True, name="meeting-notes").start()
    else:
        threading.Thread(target=_process_and_tell, args=(folder,), daemon=True, name="meeting-notes").start()
    return folder


EXIT_TRANSIENT = 1              # the notes worker's exit codes: failed, may work later (Gemini busy, no network) ...
EXIT_PERMANENT = 4              # ... failed for good (no audio was recorded at all)
MINT_RECORDING = "Mint is already recording this call"
RETRY_AFTER = 60.0              # a notes worker that failed is tried once more after this
_problem: dict = {}


def last_problem() -> dict:
    """{"text", "at"} of the last notes that could not be written (Lite's pill shows it for a few seconds)."""
    return dict(_problem)


def _after_worker(folder: Path, proc) -> None:
    """Lite: wait for the notes worker. A failure (non-zero exit, but not "another process is writing it") is tried once more
    after RETRY_AFTER; a second failure is told to the user (a notification and the pill) - the audio is kept and
    resume_pending tries again later."""
    try:
        code = proc.wait() if proc is not None else 0
        title = _read_meta(Path(folder)).get("title") or Path(folder).name
        text = ""
        if code == EXIT_PERMANENT:
            text = f"No audio was recorded for {title}"           # nothing to try again
        elif code not in (0, 3):
            time.sleep(RETRY_AFTER)
            again = spawn_worker(folder)
            code = again.wait() if again is not None else 0
            if code == EXIT_PERMANENT:
                text = f"No audio was recorded for {title}"
            elif code not in (0, 3):
                from mint.core import prefs
                text = f"Couldn't write the notes for {title}. " + (
                    "Ask Mint to retry them." if prefs.assistant() else "The recording is kept; Mint tries again when it next starts.")
        if text:
            _problem.clear()
            _problem.update(text=text, at=time.time())
            try:
                from mint.tools import everyday as skills
                skills.notify("Meeting notes", text)
            except Exception:
                log.info("notes-failed notification", exc_info=True)
    except Exception:
        log.exception("waiting for the notes worker")
    finally:
        with _lock:
            _processing.pop(str(folder), None)
        changed()


def _stop(rec: dict | None, reason: str = "") -> str:
    """Stop `rec` (None: the current recording) and hand it to _finish_recording - that very recording,
    even if another one has started meanwhile."""
    with _lock:
        rec = _rec if rec is None else rec
        proc = rec.get("proc")
        if rec.get("starting"):
            return "The recording is still starting - try again in a moment."
        if rec.get("stopping"):
            return f"Already stopping '{rec['title']}'."
        if proc is None or (proc.poll() is not None and not rec.get("restarting")) or _rec is not rec:
            return "No meeting is being recorded."
        rec["stopping"] = True
        nudge.poke()
        title, seconds = rec["title"], time.time() - rec["started"]
    changed()
    try:
        proc.stdin.write("stop\n")
        proc.stdin.flush()
    except (OSError, ValueError):
        pass
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
    rec["eof"].wait(2)      # the reader takes the "stopped" line
    _finish_recording(rec, reason)
    return f"Stopped '{title}' after {_duration(seconds)}. Writing the transcript and notes..."


def stop() -> str:
    if lite_owns():
        answer = _remote("meeting_stop", 40.0)
        if answer is not None:
            return str(answer.get("text") or "")
    return _stop(None)


def switched_off() -> None:
    """Mint Meetings was switched off: Copilot and a recording of this process end; its notes are still written. (Not on the main
    thread: it takes a moment.)"""
    if lite_owns():
        return                                     # (Lite does it)
    try:
        from mint.core import prefs
        if prefs.get("copilot"):                   # (never used: its code isn't loaded to ask)
            from mint.tools import copilot
            if copilot.is_on():
                copilot.stop()
    except Exception:
        log.warning("stopping Copilot", exc_info=True)
    if is_recording():
        _stop(None)


def _stop_video(rec: dict) -> None:
    """The meeting's video ends with its audio."""
    if not rec.get("video"):
        return
    try:
        from mint.tools import screenrec
        if screenrec.recording_file() == rec["video"]:
            screenrec.stop()
    except Exception:
        log.exception("stopping the meeting video")


def has_video() -> bool:
    if lite_owns():
        return bool(remote_state().get("video"))
    with _lock:
        return bool(_rec.get("video"))


CONTINUE_WITHIN = 15 * 60    # a meeting restarted this soon under the same title is the same meeting


def _earlier_part(title: str, now: dt.datetime) -> Path | None:
    """The recording of this same meeting that was stopped minutes ago (stopped by mistake, then started
    again): its transcript goes into this part's notes."""
    try:
        folders = sorted((f for f in meetings_root().iterdir() if f.is_dir()), key=lambda f: f.name, reverse=True)
    except OSError:
        return None
    for folder in folders[:6]:
        meta = _read_meta(folder)
        if meta.get("title", "").strip().lower() != title.strip().lower() or not meta.get("ended"):
            continue
        try:
            ended = dt.datetime.fromisoformat(meta["ended"])
        except ValueError:
            continue
        if 0 <= (now - ended).total_seconds() <= CONTINUE_WITHIN:
            # Untitled calls share a name ("Meeting", "Zoom call"): one that ended by itself and the next are two calls.
            # (So do two huddles with the same person, see start().)
            named_by_mint = _untitled(title) or meta.get("named_by") == "huddle"
            return None if named_by_mint and meta.get("stopped_because") == "the call ended" else folder
    return None


def _earlier_transcript(meta: dict, folder: Path) -> str:
    """The transcripts of the earlier parts of this meeting (oldest first), for its notes."""
    parts, seen = [], set()
    while meta.get("continues") and meta["continues"] not in seen:
        seen.add(meta["continues"])
        earlier = folder.parent / meta["continues"]
        try:
            parts.insert(0, (earlier / "transcript.md").read_text())
        except OSError:
            break
        meta = _read_meta(earlier)
    if not parts:
        return ""
    return ("EARLIER PART(S) OF THIS SAME MEETING (the recording was stopped and started again; its timestamps "
            "restart at 0:00):\n" + "\n".join(parts) + "\nTHE PART RECORDED NOW:\n")


def _snapshot(folder: Path, scratch: Path) -> float:
    """Copies of the tracks being recorded, with WAV headers that match what is written so far.
    -> seconds recorded."""
    import struct
    from mint.tools import meeting_parts
    if meeting_parts.has_parts(folder):             # the recorder was restarted: all the parts, in time
        return meeting_parts.snapshot(folder, scratch)
    longest = 0
    for name, _label in TRACKS:
        source = folder / f"{name}.wav"
        if not source.exists():
            continue
        data = source.read_bytes()
        body = (len(data) - 44) // 2 * 2
        if body <= 0:
            continue
        head = bytearray(data[:44])
        struct.pack_into("<I", head, 4, 36 + body)
        struct.pack_into("<I", head, 40, body)
        (scratch / f"{name}.wav").write_bytes(bytes(head) + data[44:44 + body])
        longest = max(longest, body)
    return longest / 32000


def notes_so_far(folder: Path | None = None) -> str:
    """Transcript and notes of the meeting being recorded, up to now - the recording goes on."""
    import tempfile
    if folder is None and lite_owns():
        state = remote_state()
        if not state.get("recording") or not state.get("folder"):
            return "No meeting is being recorded right now."
        folder = Path(state["folder"])           # Lite records; the snapshot and its notes are done here
    with _lock:
        if folder is None:
            if not is_recording():
                return "No meeting is being recorded right now."
            folder = _rec["folder"]
    folder = Path(folder)
    meta = _read_meta(folder)
    scratch = Path(tempfile.mkdtemp(prefix="mint-meeting-"))
    try:
        meta["seconds"] = round(_snapshot(folder, scratch), 1)
        if meta["seconds"] < 5:
            return "The recording has only just started - nothing to summarise yet."
        report: dict = {}
        rows = transcribe(scratch, report=report)
        if report.get("nothing_heard"):
            return "I couldn't transcribe what has been recorded so far. The recording goes on."
        transcript = transcript_markdown(rows, meta)
        if not rows and not meta.get("continues"):
            return f"Nothing has been said yet in the {_duration(meta['seconds'])} recorded."
        notes, _model = write_notes(folder, _earlier_transcript(meta, folder) + transcript, meta)
        (folder / "notes so far.md").write_text(notes)
        (folder / "transcript so far.md").write_text(transcript)
        return (f"(The meeting '{meta.get('title')}' is STILL being recorded - notes of the first "
                f"{_duration(meta['seconds'])}, saved in {folder}/notes so far.md; the full notes come when it "
                "ends. Tell the user the gist briefly, or answer what they asked from it.)\n\n" + notes[:3000])
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def status() -> str:
    if lite_owns():
        answer = _remote("meeting_status", 2.0)
        if answer is not None and answer.get("text"):
            return str(answer["text"])
    with _lock:
        if _rec.get("starting"):
            return "Starting to record..."
        if _rec.get("stopping"):
            return f"Stopping the recording of '{_rec['title']}'..."
        if is_recording():
            lv = _rec.get("levels") or {}
            text = f"Recording '{_rec['title']}' for {_stamp(elapsed())}"
            if lv:
                text += f" (levels: call {lv.get('others') or 0:.3f}, mic {lv.get('you') or 0:.3f})"
            if _rec.get("warnings"):
                text += ". " + "; ".join(_rec["warnings"])
            return text + "."
        if _processing:
            return "Not recording. " + "; ".join(f"{Path(f).name}: {what}" for f, what in _processing.items()) + "."
    last = list_meetings(1)
    return "Not recording." + (f" Last meeting: {last[0]['name']} ({last[0]['state']})." if last else "")


# --- Unfinished meetings ------------------------------------------------------------------

RETRYABLE = ("partial", "failed", "recording", "recorded", "transcribing")


def _recorder_folders() -> set[str]:
    """Folders a MintRecorder process (this Mint's or any other) is recording into now."""
    try:
        done = subprocess.run(["ps", "-axww", "-o", "command="], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return set()
    out = set()
    for line in done.stdout.splitlines():
        if "MintRecorder" in line and " record --out " in line:
            folder = re.sub(r"(?: --(?:seconds \S+|no-mic|no-system))+$", "", line.split(" record --out ", 1)[1])
            out.add(re.sub(r"/parts/\d+$", "", folder))          # (a restarted recorder writes folder/parts/N)
    return out


def _queue(folders: list[Path]) -> list[Path]:
    """Mark folders as waiting for their notes (busy() stays True); the ones already taken are left out."""
    recording = _recorder_folders()
    taken = []
    with _lock:
        for folder in folders:
            if str(folder) in _processing or _rec.get("folder") == folder or str(folder) in recording:
                continue
            _processing[str(folder)] = "queued"
            taken.append(folder)
    return taken


def _process_all(folders: list[Path]) -> list[dict]:
    """process() each queued folder in turn; ones with no audio at all are marked failed."""
    results = []
    for folder in folders:
        try:
            with notes_lock(folder) as got:
                if not got:
                    results.append({"title": folder.name, "status": "busy", "folder": str(folder)})
                    continue
                results.append(_process_one(folder))
        except Exception as error:
            log.exception("resuming %s", folder.name)
            results.append({"title": folder.name, "status": "failed", "error": str(error)[:300], "folder": str(folder)})
        finally:
            with _lock:
                _processing.pop(str(folder), None)
    return results


def _process_one(folder: Path) -> dict:
    """One folder of _process_all (its notes lock is held): its meta, with "status" (a folder with no audio is failed)."""
    try:
        if not _has_audio(folder):
            meta = _read_meta(folder)
            meta.update(status="failed", error="nothing was recorded (no audio saved)", no_audio=True)
            _write_meta(folder, meta)
            return dict(meta, folder=str(folder))
        meta = _read_meta(folder)
        if meta.get("status") == "recording":
            meta.setdefault("stopped_because", "Mint quit during the recording")
            _write_meta(folder, meta)
        done = process(folder)
        if done.get("status") in ("done", "partial"):
            try:
                _announce_ready(done, (Path(done["folder"]) / "notes.md").read_text()[:2500])
            except OSError:
                pass
            if not (WORKER or LITE):
                _v2_review(Path(done["folder"]))
        return done
    except Exception as error:
        log.exception("resuming %s", folder.name)
        return {"title": folder.name, "status": "failed", "error": str(error)[:300], "folder": str(folder)}


# Where meeting_ax notes the Teams switches it turned on (the same file as meeting_ax.STATE_FILE; a test checks).
NATIVE_NOTE = Path.home() / "Library" / "Application Support" / "Mint" / "teams-tree-ask.json"


def _native_recovery() -> None:
    """(The Zoom/Teams/Webex timeline preview only.) Undo Teams switches an earlier Mint left on, whatever the preview
    setting is now. Without a note nothing is imported or done."""
    try:
        if not NATIVE_NOTE.exists():
            return
        from mint.tools import meeting_ax
        meeting_ax.start_recovery()
    except Exception:
        log.debug("native timeline recovery", exc_info=True)


def resume_pending(min_age: float = RESUME_AFTER) -> list[str]:
    """Meetings left unfinished (Mint quit or crashed while recording or writing the notes): folders whose
    meta says recording/recorded/transcribing, untouched for `min_age` seconds, with no recorder writing
    them. Their transcript and notes are written in the background, one after another, then Mint is told.
    -> the folder names taken."""
    _native_recovery()
    if lite_owns():
        return []                                # Lite picks them up (and starts their workers)
    try:
        folders = sorted(p for p in meetings_root().iterdir() if p.is_dir())
    except OSError:
        return []
    now, stale = time.time(), []
    for folder in folders:
        meta = _read_meta(folder)
        failed = meta.get("status") == "failed"
        if failed:
            if meta.get("no_audio") or int(meta.get("auto_retries") or 0) >= AUTO_RETRIES or not _has_audio(folder):
                continue
        elif meta.get("status") not in ("recording", "recorded", "transcribing"):
            continue
        times = [p.stat().st_mtime for p in (folder / "meta.json", *(folder / f"{n}.wav" for n, _l in TRACKS))
                 if p.exists()]
        if times and now - max(times) >= min_age and not (failed and now - max(times) >= RETRY_WINDOW):
            stale.append(folder)
    todo = _queue(stale)
    for folder in todo:
        meta = _read_meta(folder)
        if meta.get("status") == "failed":
            meta["auto_retries"] = int(meta.get("auto_retries") or 0) + 1
            try:
                _write_meta(folder, meta)
            except OSError:
                log.info("counting the retry of %s", folder.name, exc_info=True)
    if todo:
        threading.Thread(target=_resume, args=(todo,), daemon=True, name="meeting-resume").start()
    threading.Thread(target=sweep_audio, daemon=True, name="meeting-audio-sweep").start()
    return [f.name for f in todo]


def sweep_audio(window: float = RETRY_WINDOW) -> list[str]:
    """Failed and partial meetings keep their raw WAVs (about 115 MB an hour a track) for action=retry - not for
    ever (audit, Dec 2026: they stayed even with meeting_keep_audio off). Once untouched for `window`, they go the
    way a finished meeting's do (_compress): deleted when the recording is not to be kept, else compressed to
    .m4a (retry still works from that). -> the folders swept. Runs at start (resume_pending)."""
    try:
        folders = [p for p in meetings_root().iterdir() if p.is_dir()]
    except OSError:
        return []
    now, swept = time.time(), []
    for folder in folders:
        meta = _read_meta(folder)
        if meta.get("status") not in ("failed", "partial"):
            continue
        wavs = [folder / f"{n}.wav" for n, _l in TRACKS if (folder / f"{n}.wav").exists()]
        if not wavs or (folder / "parts").exists():          # (parts not joined yet: never touch the audio)
            continue
        try:
            newest = max(p.stat().st_mtime for p in wavs + [folder / "meta.json"] if p.exists())
        except (OSError, ValueError):
            continue
        if now - newest < window:
            continue
        with _lock:
            if str(folder) in _processing or _rec.get("folder") == folder:
                continue
            _processing[str(folder)] = "tidying the audio"
        try:
            _compress(folder)
            if not _has_audio(folder):
                meta = _read_meta(folder)
                meta["no_audio"] = True
                _write_meta(folder, meta)
            swept.append(folder.name)
        except Exception:
            log.exception("sweeping the audio of %s", folder.name)
        finally:
            with _lock:
                _processing.pop(str(folder), None)
    return swept


def _resume(folders: list[Path]) -> None:
    if LITE:                                     # Lite starts a worker per meeting, one after another
        for folder in folders:
            try:
                proc = spawn_worker(folder)
            except Exception:
                log.exception("starting the notes worker for %s", folder.name)
                proc = None
            _after_worker(folder, proc)
        return
    results = _process_all(folders)
    lines = "\n".join(f"- '{m.get('title')}': {_state_text(m)} ({m.get('folder')})" for m in results)
    _notify(report(f"(The notes of {len(results)} recorded meeting(s) had not been written (Mint was closed, or "
                   f"writing them failed). They have been picked up again:\n{lines}\nTell the user briefly.)",
                   all(m.get("status") in ("done", "partial") for m in results)))


def retry(which: str = "") -> str:
    """Write the transcript and notes again: the named meeting, else the latest partial/interrupted one."""
    if which:
        matches = find(which)
    else:
        matches = [m for m in list_meetings(100) if m["status"] in RETRYABLE and _has_audio(Path(m["folder"]))]
    if not matches:
        return (f"No recorded meeting matches '{which}'." + _recent_hint() if which
                else "No meeting is waiting for its notes to be redone.")
    m = matches[0]
    folder = Path(m["folder"])
    if not _has_audio(folder):
        return f"'{m['title']}' ({m['name'][:16]}) has no audio kept, so its notes cannot be redone."
    queued = _queue([folder])
    for other in [] if which or queued else matches[1:]:         # (the latest is being recorded: the one before it is meant)
        if _queue([Path(other["folder"])]):
            m, folder, queued = other, Path(other["folder"]), True
            break
    if not queued:
        return f"'{m['title']}' ({m['name'][:16]}) is being recorded or written already: {m['state']}."
    threading.Thread(target=_process_and_tell, args=(folder,), daemon=True, name="meeting-notes").start()
    return f"Writing the transcript and notes of '{m['title']}' ({m['name'][:16]}) again; they arrive when ready."


# --- Transcription ------------------------------------------------------------------------

# Gemini's own timestamps drift inside a two-minute piece (in testing, a line at 1:09 came back as
# 1:26). So the Mac finds the stretches of speech from the audio level first, Gemini is told where
# they are and says which stretch each line starts in, and the line gets that stretch's exact time.

_TIMING = """
Speech was detected at these times in the clip (seconds from its start), numbered:
{segments}
Return JSON: a list of {{{fields}"seg": <number of the stretch where the item starts>, "text": "<words>"}},
one item per sentence or short phrase (at most about 25 words), in order. Several items may share a stretch."""

_YOU_PROMPT = """This is the microphone of the person recording a meeting ("the user").
Transcribe exactly what the user says, in the original language. Only the main, close voice: skip faint,
distant or tinny voices (other participants coming out of the speakers). Silence or no clear speech: return [].
Do not summarise, do not translate, do not add labels.""" + _TIMING.replace("{fields}", "")

_OTHERS_PROMPT = """This is the audio of a video call (the other participants, as the computer played it).
Transcribe the speech exactly, in the original language. "who": "Speaker 1", "Speaker 2"... for the different voices,
numbered in order of first appearance in this clip (a voice keeps its number inside the clip); "" when only one voice
speaks. Never put a person's name in "who": names are worked out later from the whole call. Ignore notification
sounds and music. Silence: return []. Do not summarise, do not
translate.""" + _TIMING.replace("{fields}", '"who": "<speaker>", ')


def speech_segments(samples, rate: int = 16000, gap: float = 0.45, shortest: float = 0.2) -> list[tuple[float, float]]:
    """(start, end) seconds where someone speaks, from the level in 20 ms frames: above the
    noise floor (its 20th percentile) by 8 dB and above -47 dBFS; pauses under `gap` bridged."""
    import numpy as np
    hop = rate // 50
    n = len(samples) // hop
    if n == 0:
        return []
    rms = np.empty(n, np.float32)
    for k in range(0, n, 3000):                 # a minute at a time: a 3 hour track as floats is 700 MB
        frames = samples[k * hop: min(n, k + 3000) * hop].astype(np.float32).reshape(-1, hop)
        rms[k:k + 3000] = np.sqrt((frames ** 2).mean(axis=1))
    threshold = max(float(np.percentile(rms, 20)) * 2.5, 150.0)
    loud = rms > threshold
    out: list[list[float]] = []
    i = 0
    while i < n:
        if loud[i]:
            j = i
            while j < n and loud[j]:
                j += 1
            begin, end = i / 50, j / 50
            if out and begin - out[-1][1] < gap:
                out[-1][1] = end
            else:
                out.append([begin, end])
            i = j
        else:
            i += 1
    return [(a, b) for a, b in out if b - a >= shortest]


def _fewer(segments: list[tuple[float, float]], most: int = 90) -> list[tuple[float, float]]:
    """Merge across the shortest pauses until at most `most` stretches are left (keeps the prompt small)."""
    segs = [list(x) for x in segments]
    while len(segs) > most:
        k = min(range(len(segs) - 1), key=lambda i: segs[i + 1][0] - segs[i][1])
        segs[k][1] = segs[k + 1][1]
        del segs[k + 1]
    return [(a, b) for a, b in segs]


def _place(rows: list[dict], segments: list[tuple[float, float]], length: float) -> list[float]:
    """A time for each row: the start of its stretch, or spread through the stretch by words when
    several rows share one. Rows whose stretch number is missing or out of order use Gemini's time."""
    times: list[float | None] = []
    last = -1
    for r in rows:
        try:
            seg = int(r.get("seg"))
        except (TypeError, ValueError):
            seg = -1
        if 0 <= seg < len(segments) and seg >= last:
            times.append(None)
            r["_seg"] = seg
            last = seg
        else:
            r["_seg"] = None
            try:
                times.append(min(max(0.0, float(r.get("s") or 0)), length))
            except (TypeError, ValueError):
                times.append(0.0)
    by_seg: dict[int, list[int]] = {}
    for i, r in enumerate(rows):
        if r["_seg"] is not None:
            by_seg.setdefault(r["_seg"], []).append(i)
    for seg, members in by_seg.items():
        a, b = segments[seg]
        words = [max(1, len(str(rows[i].get("text", "")).split())) for i in members]
        total, before = sum(words), 0
        for i, w in zip(members, words):
            times[i] = a + (b - a) * before / total
            before += w
    for r in rows:
        r.pop("_seg", None)
    return [float(t or 0) for t in times]


def local_transcriber() -> bool:
    """Meetings transcribed on this Mac (local_speech.py): setting meeting_transcriber "local", or "auto" (default)
    once a speech model is downloaded. Gemini otherwise."""
    from mint.core import prefs
    from mint.voice import local_speech, speech_text
    choice = str(prefs.get("meeting_transcriber") or "auto")
    if _local_only():
        return True                     # chosen: the call audio never goes to Gemini
    return choice == "auto" and local_speech.ready() and local_speech.speaks(prefs.get("speech_language"))


def _local_only() -> bool:
    from mint.core import gemini_keys, prefs
    return str(prefs.get("meeting_transcriber") or "auto") == "local" or gemini_keys.off()


WINDOW = 20.0          # local meetings: speech is sent in stretches of at most this many seconds, cut at pauses


def _windows(segments: list[tuple[float, float]], longest: float = WINDOW, gap: float = 1.2) -> list[tuple[float, float]]:
    """Speech segments joined into stretches: a pause over `gap` or a stretch over `longest` starts a new one."""
    out: list[list[float]] = []
    for a, b in segments:
        if out and a - out[-1][1] < gap and b - out[-1][0] <= longest:
            out[-1][1] = b
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _stretches(samples) -> list[tuple[float, float]]:
    """The speech stretches of a track (_windows), none longer than ~1.5 x WINDOW: on the microphone the call
    often comes back through the speakers without a pause for minutes (one 12-minute stretch was seen), and a row that long
    has no time to compare with the call track. A long one is cut at the quietest tenth of a second near each limit."""
    from mint.voice import local_speech, speech_text
    out = []
    for a, b in _windows(speech_segments(samples)):
        if b - a <= WINDOW * 1.5:
            out.append((a, b))
            continue
        first = int(a * 16000)
        for i, j in local_speech.pieces(samples[first:int(b * 16000)], WINDOW):
            out.append((a + i / 16000, a + j / 16000))
    return out


def _samples(wav: Path):
    import wave as wavelib

    import numpy as np
    with wavelib.open(str(wav)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16)


def _transcribe_track_local(wav: Path, diarized: bool, on_piece=None, terms: list[str] | None = None) -> list[dict]:
    """One track on this Mac -> rows {"s", "e", "who", "label", "text", "piece"}: its speech, in stretches up to WINDOW
    seconds, through the chosen model and Handy's tidy-up. On the call track the stretches are cut where Sortformer
    (when that helper is downloaded) hears the speaker change, so a row is one voice and never ends with somebody
    else's reply; "label" is the diarizer's number for it (a hint only: meeting_speakers.attribute makes the voices
    of the whole call from the voiceprints). `terms`: the names and jargon to bias the model towards (the meeting's
    own, see meeting_words; default Settings' words)."""
    from mint.core import prefs
    from mint.tools import meeting_speakers, meeting_words
    from mint.voice import local_speech, speech_text
    samples = _samples(wav)
    hints = terms if terms is not None else meeting_words.meeting_terms({})      # for the model (titles, companies too)
    words = speech_text.words_from(prefs.get("dictation_words"))                 # the user's own: these rewrite the text
    language = str(prefs.get("speech_language") or "auto")
    if not local_speech.ready():
        raise FileNotFoundError("no speech model is downloaded (Settings ▸ Mint apps ▸ Dictation)")
    turns = local_speech.diarize(samples) if diarized else []
    runs = meeting_speakers.speaker_runs(turns) if turns else []
    windows = _stretches(samples)
    rows = []
    failures = 0
    for index, (wa, wb) in enumerate(windows):
        pieces = meeting_speakers.cut_windows([(wa, wb)], runs) if runs else [(wa, wb, None)]
        try:
            for k, (a, b, label) in enumerate(pieces):
                lead = 0.2 if k == 0 else 0.0                     # (a cut between two voices takes no padding)
                tail = 0.2 if k == len(pieces) - 1 else 0.0
                begin, end = max(0, int((a - lead) * 16000)), min(len(samples), int((b + tail) * 16000))
                try:
                    heard = local_speech.transcribe(samples[begin:end], language=language, vocabulary=hints)
                except Exception as error:
                    log.info("local piece at %s: %s", _stamp(a), error)
                    failures += 1
                    if failures == index + 1 and failures >= min(3, len(windows)):
                        raise                           # nothing works (the model, the engine): the caller decides
                    rows.append({"s": a, "e": b, "who": "", "piece": 0, "failed": True,
                                 "text": f"[{_stamp(a)}-{_stamp(b)} could not be transcribed]"})
                    continue
                text = speech_text.clean(heard["text"], words, heard.get("language") or
                                         (language if language != "auto" else ""),
                                         prefs.get("speech_fillers") is not False)
                text = " ".join(text.split())                # one line per row (the transcript joins rows into turns)
                if not text:
                    continue
                rows.append({"s": a, "e": b, "who": f"Speaker {label + 1}" if label is not None else "",
                             "label": label, "text": text, "piece": 0})
        finally:
            if on_piece:
                on_piece(len(windows))
    return rows


def _transcribe_track(wav: Path, prompt: str, on_piece=None) -> list[dict]:
    """One track -> rows {"s", "who", "text", "piece"}, in 2-minute pieces, silent ones skipped."""
    import numpy as np
    from google.genai import types

    from mint.core.llm import generate, parse_json
    from mint.tools.video import CHUNK_SECONDS, TRANSCRIBE_MODELS, _chunks
    pieces = _chunks(wav)

    def one(item):
        index, piece = item
        start = float(index * CHUNK_SECONDS)
        try:
            try:
                start, data, loud = piece()
            except Exception as error:
                log.info("piece at %s could not be read: %s", _stamp(start), error)
                return [{"s": start, "who": "", "piece": index, "failed": True,
                         "text": f"[{_stamp(start)}-{_stamp(start + CHUNK_SECONDS)} could not be transcribed]"}]
            samples = np.frombuffer(data[44:], np.int16)
            segments = _fewer(speech_segments(samples)) if loud else []
            if not segments:
                return []
            listing = "\n".join(f"#{i}: {a:.1f}-{b:.1f}" for i, (a, b) in enumerate(segments))
            try:
                text, _model = generate([types.Part.from_bytes(data=data, mime_type="audio/wav"),
                                         prompt.format(segments=listing)], TRANSCRIBE_MODELS, json_mode=True)
                rows = parse_json(text) if text.strip() else []
            except Exception as error:
                log.info("piece at %s: %s", _stamp(start), error)
                return [{"s": start + segments[0][0], "who": "", "piece": index, "failed": True,
                         "text": f"[{_stamp(start)}-{_stamp(start + CHUNK_SECONDS)} could not be transcribed]"}]
            rows = [r for r in (rows if isinstance(rows, list) else [])
                    if isinstance(r, dict) and str(r.get("text", "")).strip()]
            times = _place(rows, segments, len(samples) / 16000)
            return [{"s": start + t, "who": str(r.get("who") or "").strip(), "text": str(r["text"]).strip(),
                     "piece": index} for t, r in zip(times, rows)]
        finally:
            if on_piece:
                on_piece(len(pieces))

    with ThreadPoolExecutor(6) as pool:
        parts = list(pool.map(one, enumerate(pieces)))
    return sorted((r for part in parts for r in part), key=lambda r: r["s"])


def _drop_echo(you: list[dict], others: list[dict]) -> list[dict]:
    """Mic lines that are really the call playing through the speakers (meeting_speakers.drop_echo: by overlap in
    time and word by word, so a long line is cut rather than kept or dropped whole)."""
    from mint.tools import meeting_speakers
    return meeting_speakers.drop_echo(you, others)


def _drop_leaked(you: list[dict], wavs: dict, report: dict | None = None) -> list[dict]:
    """Mic lines that the audio shows to be the call's leak (meeting_echo: loudness curves of both tracks, only when the
    microphone follows the call at a steady delay). Runs before the word check, which stays as the safety net."""
    if "you" not in wavs or "others" not in wavs:
        return you
    from mint.tools import meeting_echo
    kept, found = meeting_echo.drop_leaked(you, wavs["you"], wavs["others"])
    if report is not None:
        report.update(found)
    return kept


def _audio_file(folder: Path, name: str) -> Path | None:
    for ext in (".wav", ".m4a"):
        if (folder / f"{name}{ext}").exists():
            return folder / f"{name}{ext}"
    return None


def _as_wav(path: Path, scratch: Path) -> Path:
    """The transcriber wants 16 kHz mono WAV; recordings already are, re-processed .m4a are not."""
    if path.suffix == ".wav":
        return path
    out = scratch / f"{path.stem}.16k.wav"
    subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(path), str(out)],
                   capture_output=True, timeout=900, check=True)
    return out


def _beyond_limit(wav: Path) -> float:
    """Seconds of `wav` past the transcriber's limit (video.MAX_SECONDS), which are left out."""
    import wave

    from mint.tools.video import MAX_SECONDS
    try:
        with wave.open(str(wav)) as w:
            beyond = w.getnframes() / w.getframerate() - MAX_SECONDS
        return beyond if beyond > 1 else 0.0
    except (OSError, EOFError, wave.Error):
        return 0.0


def _attribute_call(folder, you, others, wav, meta, report) -> list | None:
    """The call track's rows get their voices and names (meeting_speakers.run). When that fails the rows are plain
    "Others" and report["voices"] is None, so no speakers.json is written (a file would say the voices are settled)."""
    try:
        from mint.tools import meeting_speakers
        voices = meeting_speakers.run(folder, you, others, wav, meta)
    except Exception as error:
        log.info("voices of the call: %s", error)
        voices = None
        for r in others:
            r["speaker"] = "Others"
        try:
            meeting_speakers.path(folder).unlink(missing_ok=True)       # an earlier run's file would be stale
        except Exception:
            log.debug("stale speakers.json", exc_info=True)
    if report is not None:
        report["voices"] = voices
    return voices


def _a_call(meta, others) -> bool:
    """Does the meeting show that it was (or may have been) a call? A call app held the mic when it started (meta "app"),
    one was noticed while recording ("call_seen"), the calendar event has a call link, the call track's transcription
    failed (its words are unknown), or the recorder could not capture the call's sound (its tap failed: the call's
    voices may be on the microphone). A silent call track says nothing; an older meta says nothing. When unsure: a call."""
    meta = meta or {}
    event = meta.get("event") or {}
    tracks = meta.get("tracks") or {}
    return bool(meta.get("app") or meta.get("call_seen") or event.get("url")
                or tracks.get("others") is False
                or any("system audio" in str(w).lower() for w in meta.get("warnings") or [])
                or any(r.get("failed") for r in others))


def _attribute_room(folder, you, others, wav, meta, report) -> None:
    """An in-person meeting (the preview setting `meeting_room_voices` is on, under 10 % of the words from the call
    track, no sign of a call in the meta, and Mint knows the user's voice): the voices on the microphone track are told
    apart, "You" for the user's own, "Person (n)" for the rest (meeting_speakers.run_room). Never during a call.
    report["voices"] gets them and report["room"] is set. With the setting off nothing runs and an old room file is left
    alone. With it on, a meeting that was a room in an earlier run and is decided not to be one now loses its old room
    voices (speakers.json); when the attempt fails the old file stays."""
    report = report if report is not None else {}
    report.pop("room", None)
    voices = None
    try:
        from mint.core import prefs
        from mint.tools import meeting_speakers
        if prefs.get("meeting_room_voices") is not True:
            return                                          # off: exactly what Mint did before (old room files stay)
        if wav is not None and not _a_call(meta, others) and meeting_speakers.in_room(you, others):
            voices = meeting_speakers.run_room(you, wav)
        if not voices and meeting_speakers.load(folder).get("room"):
            meeting_speakers.path(folder).unlink(missing_ok=True)       # (an earlier run's file would be stale)
    except Exception as error:
        log.info("voices of the room: %s", error)
        return
    if voices:
        report["room"] = True
        report["voices"] = [*(report.get("voices") or []), *voices]


def transcribe(folder: Path, progress=None, report: dict | None = None) -> list[dict]:
    """Both tracks -> rows {"s", "speaker", "text"} merged by time. `report` gets "failed_pieces" (pieces
    that could not be transcribed) and "cut_seconds" (audio past the length limit, left out)."""
    tracks = {}
    todo = [(name, label, _audio_file(folder, name)) for name, label in TRACKS]
    todo = [t for t in todo if t[2] is not None]
    done, total = [0], [0]
    lock = threading.Lock()

    def on_piece(count):
        with lock:
            done[0] += 1
            if progress:
                progress(done[0], total[0])

    from mint.tools import meeting_words
    try:
        terms = meeting_words.meeting_terms(_read_meta(folder))
    except Exception:
        log.info("meeting words", exc_info=True)
        terms = []
    spelling = meeting_words.spelling_line(terms)
    prompts = {"you": _YOU_PROMPT + ("\n" + spelling if spelling else ""),
               "others": _OTHERS_PROMPT + ("\n" + spelling if spelling else "")}
    local = local_transcriber()
    for name, _label, path in todo:
        total[0] += max(1, int((path.stat().st_size - 44) / 32000 / 120) + 1) if path.suffix == ".wav" else 1
    from mint.core import llm
    llm.client()    # made once here: threads racing to make it close each other's connections
    scratch = folder / ".work"
    scratch.mkdir(exist_ok=True)
    try:
        wavs = {name: _as_wav(path, scratch) for name, _label, path in todo}
        cut = max([_beyond_limit(wav) for wav in wavs.values()] or [0.0])
        if local:
            # On this Mac: one track after the other (one model, one GPU); progress counts stretches, not pieces.
            # Progress counts the stretches of both tracks, known up front (it went backwards per track).
            try:
                total[0] = sum(len(_stretches(_samples(wav))) for wav in wavs.values()) or 1
            except Exception:
                log.debug("counting the stretches", exc_info=True)    # (the estimate above stays)
            tracks, engines = {}, set()
            for name, wav in wavs.items():
                try:
                    tracks[name] = _transcribe_track_local(wav, diarized=(name == "others"), on_piece=on_piece,
                                                            terms=terms)
                    engines.add("local")
                except Exception as error:
                    if _local_only():
                        log.info("local transcription of %s failed (%s) - set to this Mac only", name, error)
                        tracks[name] = [{"s": 0.0, "who": "", "piece": 0, "failed": True,
                                         "text": f"[could not be transcribed on this Mac: {str(error)[:120]}]"}]
                        continue
                    log.info("local transcription of %s failed (%s): Gemini", name, error)
                    total[0] += max(1, int((wav.stat().st_size - 44) / 32000 / 120) + 1)
                    tracks[name] = _transcribe_track(wav, prompts[name], on_piece)
                    engines.add("gemini")
            if report is not None:
                report["engine"] = "+".join(sorted(engines)) or "local"
        else:
            with ThreadPoolExecutor(2) as pool:
                futures = {name: pool.submit(_transcribe_track, wav, prompts[name], on_piece)
                           for name, wav in wavs.items()}
                tracks = {name: f.result() for name, f in futures.items()}
        you, others = tracks.get("you", []), tracks.get("others", [])
        you = _drop_leaked(you, wavs, report)
        you = _drop_echo(you, others)
        _attribute_call(folder, you, others, wavs.get("others"), _read_meta(folder), report)
        _attribute_room(folder, you, others, wavs.get("you"), _read_meta(folder), report)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    if report is not None:
        report["failed_pieces"] = sum(1 for part in tracks.values() for r in part if r.get("failed"))
        report["nothing_heard"] = bool(report["failed_pieces"]) and \
            all(r.get("failed") for part in tracks.values() for r in part)
        report["cut_seconds"] = round(cut, 1)
    rows = [{"s": r["s"], "speaker": r.get("speaker") or "You", "text": r["text"]} for r in you]
    rows += [{"s": r["s"], "speaker": r.get("speaker") or "Others", "text": r["text"]} for r in others]
    return sorted(rows, key=lambda r: (r["s"], r["speaker"] != "You"))


def transcript_markdown(rows: list[dict], meta: dict) -> str:
    """Rows joined into turns: a new line when the speaker changes or after ~30 s."""
    head = [f"# {meta.get('title') or 'Meeting'}", "",
            f"{_when(meta)} · {_duration(float(meta.get('seconds') or 0))} · "
            + ("**You** = your voice, **Person (n)** = the other people in the room (a number is the same person all "
               "through the meeting)" if meta.get("room") else
               "**You** = your microphone, **Others** = the call audio (a numbered voice is the same person all through the call)"),
            ""]
    lines, speaker, start, words = [], None, 0.0, []
    for row in rows:
        if words and (row["speaker"] != speaker or row["s"] - start > 30):
            lines.append(f"[{_stamp(start)}] **{speaker}:** {' '.join(words)}")
            words = []
        if not words:
            speaker, start = row["speaker"], row["s"]
        words.append(row["text"])
    if words:
        lines.append(f"[{_stamp(start)}] **{speaker}:** {' '.join(words)}")
    if not lines:
        lines = ["(No speech was recognised.)"]
    return "\n".join(head) + "\n" + "\n\n".join(lines) + "\n"


def _when(meta: dict) -> str:
    try:
        return dt.datetime.fromisoformat(meta["started"]).strftime("%A %-d %B %Y, %H:%M")
    except (KeyError, ValueError):
        return ""


# --- Notes --------------------------------------------------------------------------------

_NOTES = """You are writing the notes of a meeting the user recorded, from its transcript.
"You" is the user (their microphone); "Others" / names are the other participants from the call audio
("Others (2)" means a second voice within that 2-minute piece, not necessarily the same person all
meeting). Timestamps are [m:ss] from the start.

Write Markdown, in the language of the meeting, concise and concrete, only what the transcript supports. Use the
speakers' real names wherever the transcript gives them (never invent one). Exactly these sections, in this order:

# <a short, specific title for the meeting{title_hint}>
**Date:** {when} · **Length:** {length}
**Attendees:** <"You" and the names of people who spoke or were addressed; unnamed voices may well be those
same people, so never list or count labels like "Others (2)" or "Person (2)" (another voice in the room); omit the line if nobody is identifiable>

## Summary
2-3 short lines: what the meeting was for and where it landed. Plain words, no filler.

## Decisions
- bullet per decision (with [m:ss]); "None recorded." if none

## Action items
- [ ] **<owner>** - <task> (due <date> if said) [m:ss]   ("You" when the user took it on; a name when the
  owner is clear from context, e.g. the person from the company that has the CFO; else "Unassigned");
  "None recorded." if none

## Open questions
- unresolved questions or follow-ups; omit the section if none

## Key points
Grouped by topic: a "### <topic>" line, then 2-5 bullets with the facts, numbers, names and reasons that were
said (with [m:ss]). Name who said what ("Asha: ...", "You: ...") whenever the speaker is known; an exact short
quote only when the wording matters.

Transcript:
"""


def write_notes(folder: Path, transcript: str, meta: dict) -> tuple[str, str]:
    """-> (notes markdown, model)."""
    from mint.core import llm
    given = meta.get("title") or ""
    hint = f"; it was recorded as '{given}' - keep that unless it is generic" if given else ""
    templates = _v2("meeting_templates")
    template = None
    if templates is not None:
        try:
            template = meta.get("template") or templates.pick(meta, transcript[:3000])
            prompt = templates.build_prompt(template, hint, _when(meta) or "unknown",
                                            _duration(float(meta.get("seconds") or 0))) + transcript[:400_000]
        except Exception:
            log.info("note template", exc_info=True)
            template = None
    if template is None:
        prompt = _NOTES.format(title_hint=hint, when=_when(meta) or "unknown",
                               length=_duration(float(meta.get("seconds") or 0))) + transcript[:400_000]
    try:                                 # who is who: the user's name and the invited people (never invented)
        from mint.tools import meeting_items
        from mint.tools import meeting_words
        spelling = meeting_words.spelling_line(meeting_words.meeting_terms(meta))
        prompt = ("Who is who:\n" + meeting_items.people_for(meta).block() + "\nName an action item's owner only "
                  "from these people or from names said in the transcript; otherwise write Unassigned.\n"
                  + (spelling + "\n" if spelling else "") + "\n" + prompt)
    except Exception:
        log.info("who is who", exc_info=True)
    llm.check_brain()               # (the notes worker is a new process: it does not know yet whether Claude is signed in)
    text, model = llm.think(prompt, NOTES_MODELS, kind="meeting notes", with_model=True, errors=True)
    text = (text or "").strip()
    if template is not None:
        meta["template"] = template                      # process() writes meta
        if templates.is_nothing(text):
            return (f"# {meta.get('title') or 'Meeting'}\n\n**Date:** {_when(meta)}\n\n"
                    "Nothing to summarize: no real discussion was recorded.\n"), model
    if not text:
        raise RuntimeError("no model wrote the notes")
    if text.startswith("```"):
        text = re.sub(r"^```[a-z]*\s*|\s*```$", "", text)
    return text + "\n", model


def _compress(folder: Path) -> None:
    """WAV (about 115 MB an hour a track) -> AAC .m4a (about 14 MB), once transcribed."""
    if KEEP_WAV:
        return
    from mint.tools import meeting_parts
    if meeting_parts.has_parts(folder):
        return                       # the parts are not joined yet: every file stays until a join succeeds
    try:
        from mint.core import prefs
        keep = prefs.get("meeting_keep_audio")
    except Exception:
        keep = True
    for name, _label in TRACKS:
        if keep is False:
            # Settings > Storage: "keep the recording" is off - the transcript and notes are what stays.
            (folder / f"{name}.wav").unlink(missing_ok=True)
            continue
        wav = folder / f"{name}.wav"
        m4a = folder / f"{name}.m4a"
        if not wav.exists():
            continue
        try:
            done = subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", "-b", "32000", str(wav), str(m4a)],
                                  capture_output=True, timeout=1800)
            if done.returncode == 0 and m4a.exists() and m4a.stat().st_size > 1000:
                wav.unlink()
        except (OSError, subprocess.TimeoutExpired) as error:
            log.info("compress %s: %s", wav.name, error)


def process(folder: Path, compress: bool = True) -> dict:
    """Transcript and notes for a recorded meeting folder. -> meta (with "status")."""
    folder = Path(folder)
    meta = _read_meta(folder)
    key = str(folder)

    def progress(done, total):
        with _lock:
            _processing[key] = f"transcribing {done}/{total}"

    with _lock:
        _processing[key] = "transcribing"
    try:
        meta["status"] = "transcribing"
        _write_meta(folder, meta)
        t0 = time.time()
        report: dict = {}
        from mint.tools import meeting_parts
        if meeting_parts.has_parts(folder):          # the recorder died mid-call and went on in parts: one file again
            meeting_parts.join(folder)
        rows = transcribe(folder, progress, report)
        if report.get("nothing_heard"):     # no notes from "could not be transcribed" lines; an older transcript stays
            raise RuntimeError("none of the audio could be transcribed")
        meta["transcribe_seconds"] = round(time.time() - t0, 1)
        failed, cut = report.get("failed_pieces", 0), report.get("cut_seconds", 0)
        if not meta.get("seconds"):
            sizes = [(folder / f"{n}.wav").stat().st_size for n, _l in TRACKS if (folder / f"{n}.wav").exists()]
            meta["seconds"] = round(max(sizes) / 32000, 1) if sizes else max([r["s"] for r in rows] or [0])
        if report.get("room"):
            meta["room"] = True                      # (an in-person meeting: the transcript's first line says so)
        else:
            meta.pop("room", None)
        transcript = transcript_markdown(rows, meta)
        (folder / "transcript.md").write_text(transcript)
        if report.get("engine"):
            meta["engine"] = report["engine"]
        if report.get("voices"):
            try:
                from mint.tools import meeting_speakers
                meeting_speakers.save(folder, report["voices"], engine=report.get("engine") or "",
                                      **({"room": True} if report.get("room") else {}))
            except Exception:
                log.info("speakers.json", exc_info=True)
        named = _v2_name_speakers(folder, meta, report)
        if named:
            transcript = (folder / "transcript.md").read_text()
        meta["lines"] = len(rows)
        with _lock:
            _processing[key] = "writing notes"
        if rows:
            notes, model = write_notes(folder, _earlier_transcript(meta, folder) + transcript, meta)
            meta["notes_model"] = model
            found = re.match(r"#\s+(.+)", notes)
            if found and _untitled(meta.get("title")):
                meta["title"] = found.group(1).strip()[:80]
        else:
            notes = f"# {meta.get('title') or 'Meeting'}\n\n**Date:** {_when(meta)}\n\nNo speech was recognised.\n"
        (folder / "notes.md").write_text(notes)
        for name in ("notes so far.md", "transcript so far.md"):
            (folder / name).unlink(missing_ok=True)
        final = transcript_markdown(rows, meta)                                   # with the final title
        if named and "\n" in transcript:
            final = final.split("\n", 1)[0] + "\n" + transcript.split("\n", 1)[1]   # ... and the speakers' names
        (folder / "transcript.md").write_text(final)
        # Anything left out: "partial", and the audio stays as it is (WAV) for action=retry.
        complete = not failed and not cut
        meta["status"] = "done" if complete else "partial"
        for field, value in (("failed_pieces", failed), ("cut_seconds", cut)):
            if value:
                meta[field] = value
            else:
                meta.pop(field, None)
        meta.pop("error", None)
        _write_meta(folder, meta)
        _v2_learn_voices(folder, meta)                  # before _compress: it reads the call's WAV
        if compress and complete:
            _compress(folder)
        # A generic folder name ("Meeting") gets the title the notes found.
        wanted = folder.with_name(folder.name[:16] + " " + _safe_name(meta["title"]))
        if folder.name[17:] in ("Meeting", "") and wanted != folder and not wanted.exists():
            folder.rename(wanted)
            folder = wanted
        meta["folder"] = str(folder)
        _v2_after_notes(folder, meta)
        return meta
    except Exception as error:
        log.exception("meeting notes failed")
        meta.update(status="failed", error=str(error)[:300])
        try:
            _write_meta(folder, meta)
        except OSError:
            log.warning("meta.json of %s not written", folder.name, exc_info=True)
        meta["folder"] = str(folder)
        return meta
    finally:
        with _lock:
            _processing.pop(key, None)


def _missing(meta: dict) -> str:
    """What a partial transcript lacks, in words ("" when nothing)."""
    parts = []
    if meta.get("failed_pieces"):
        n = int(meta["failed_pieces"])
        parts.append(f"{n} two-minute piece{'s' if n != 1 else ''} could not be transcribed")
    if meta.get("cut_seconds"):
        parts.append(f"the last {_duration(float(meta['cut_seconds']))} (past the length limit) were left out")
    return " and ".join(parts)


def _state_text(meta: dict) -> str:
    """A meeting's state for lists and status lines."""
    state = meta.get("status") or "unknown"
    if state == "partial":
        if meta.get("no_audio"):
            return f"partial - {_missing(meta) or 'some audio was not transcribed'}; the audio is no longer kept"
        return f"partial - {_missing(meta) or 'some audio was not transcribed'}; audio kept, action=retry redoes it"
    if state == "failed":
        retry_hint = "" if meta.get("no_audio") else "; action=retry redoes it"
        return f"failed ({meta.get('error') or 'unknown error'}){retry_hint}"
    return state


_ready: dict = {}          # the notes written last: {"folder", "title", "summary", "at"}


def last_ready() -> dict:
    """The meeting whose notes were finished last (the capsule's "Notes ready" opens this one). The notes worker is
    another process: it leaves the same facts in a small file."""
    with _lock:
        mine = dict(_ready)
    try:
        from mint.app import lite_client
        row = json.loads(lite_client.ready_path().read_text())
        if isinstance(row, dict) and float(row.get("at") or 0) > float(mine.get("at") or 0):
            return row
    except (OSError, ValueError, TypeError):
        pass
    return mine


def _summary_line(notes: str) -> str:
    """The first line of the notes' Summary section."""
    section = re.search(r"## Summary\s*\n(.*?)(?:\n## |\Z)", notes, re.S)
    for line in (section.group(1) if section else notes).splitlines():
        line = line.strip().lstrip("-*> ").strip()
        if line and not line.startswith("#"):
            return line[:140]
    return ""


def open_latest_notes() -> bool:
    """Open the notes of the meeting finished last (else the newest meeting) on screen. True if something opened."""
    ready = last_ready()
    folder = Path(ready["folder"]) if ready.get("folder") else None
    if folder is None:
        latest = list_meetings(1)
        folder = Path(latest[0]["folder"]) if latest else None
    if folder is None:
        return False
    target = folder / "notes.md" if (folder / "notes.md").exists() else folder
    subprocess.run(["open", str(target)], capture_output=True, check=False)
    return True


def _announce_ready(meta: dict, notes: str) -> None:
    """Remember the finished notes (for the capsule) and post one notification: title + the summary's first line."""
    with _lock:
        _ready.clear()
        _ready.update(folder=str(meta["folder"]), title=str(meta.get("title") or "Meeting"),
                      summary=_summary_line(notes), at=time.time())
        row = dict(_ready)
    try:
        from mint.app import lite_client
        lite_client.ready_path().write_text(json.dumps(row))
    except OSError:
        log.info("notes-ready file", exc_info=True)
    try:
        from mint.tools import everyday as skills
        skills.notify(f"Notes ready: {meta.get('title') or 'Meeting'}"[:80], _summary_line(notes) or "Open Mint's Meetings folder.")
    except Exception:
        log.info("notes-ready notification failed", exc_info=True)


def _process_and_tell(folder: Path) -> None:
    with notes_lock(folder) as got:
        if not got:
            log.info("the notes of %s are being written by another process", Path(folder).name)
            with _lock:
                _processing.pop(str(folder), None)
            return
        _process_and_tell_locked(folder)


def _process_and_tell_locked(folder: Path) -> None:
    try:
        meta = process(folder)
        notes = ""
        if meta.get("status") in ("done", "partial"):
            try:
                notes = (Path(meta["folder"]) / "notes.md").read_text()[:2500]
            except OSError:
                pass
            _announce_ready(meta, notes)      # before the "writing" state ends: the capsule opens THIS meeting
            _v2_review(Path(meta["folder"]))
    finally:
        with _lock:
            _processing.pop(str(folder), None)     # queued by _finish_recording/_queue: never left behind
    if meta.get("status") in ("done", "partial"):
        gap = ""
        if meta["status"] == "partial":
            gap = (f" They are only partial: {_missing(meta)}. The audio is kept, so they can be redone later "
                   "(meeting action=retry) - mention this.")
        _notify(report(f"(The notes of the meeting '{meta.get('title')}' are ready, saved in {meta['folder']}.{gap} "
                       "Tell the user in one or two sentences - the gist and how many action items; do not read it "
                       f"all out.)\n\n{notes}", True))
    else:
        _notify(report(f"(The meeting '{meta.get('title')}' was recorded, but writing its notes failed: "
                       f"{meta.get('error', 'unknown error')}. The audio is kept in {meta['folder']}. Tell the user "
                       "briefly.)", False))


# --- Past meetings ------------------------------------------------------------------------

def list_meetings(limit: int = 20) -> list[dict]:
    """Newest first: {"name", "title", "folder", "started", "seconds", "state"}."""
    root = meetings_root()
    out = []
    for folder in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True):
        meta = _read_meta(folder)
        status = meta.get("status") or ("done" if (folder / "notes.md").exists() else "unknown")
        with _lock:
            working, current = _processing.get(str(folder)), _rec.get("folder") == folder
        if working:
            state = working
        elif current:
            state = "recording"
        elif status in ("recording", "recorded", "transcribing"):
            state = "recorded, no notes (interrupted); action=retry writes them"
        else:
            state = _state_text(dict(meta, status=status))
        out.append({"name": folder.name, "title": meta.get("title") or folder.name[17:], "folder": str(folder),
                    "started": meta.get("started") or "", "seconds": meta.get("seconds") or 0, "state": state,
                    "status": status})
        if len(out) >= limit:
            break
    return out


_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def find(query: str) -> list[dict]:
    """Meetings matching a description ("yesterday's standup", "the Acme call", "last"), best first."""
    meetings = list_meetings(500)
    q = (query or "").lower().strip()
    if not q or q in ("last", "latest", "last meeting", "the last one", "most recent"):
        return meetings[:1]
    today = dt.date.today()
    days: set[dt.date] = set()
    if "today" in q:
        days.add(today)
    if "yesterday" in q:
        days.add(today - dt.timedelta(days=1))
    for i, name in enumerate(_WEEKDAYS):
        if name in q:
            back = (today.weekday() - i) % 7 or (7 if "last" in q else 0)
            days.add(today - dt.timedelta(days=back))
    date = re.search(r"\d{4}-\d{2}-\d{2}", q)
    if date:
        try:
            days.add(dt.date.fromisoformat(date.group()))
        except ValueError:      # "2026-13-45": no such day - match on the words instead
            pass
    stop = {"the", "a", "an", "in", "on", "of", "call", "meeting", "meetings", "with", "from", "today", "yesterday",
            "last", "what", "did", "we", "decide", "s", "my", "our", "this", "that", "week"} | set(_WEEKDAYS)
    words = [w for w in re.findall(r"\w+", q) if w not in stop and len(w) > 1]
    scored = []
    for m in meetings:
        score = 0.0
        try:
            day = dt.date.fromisoformat(m["name"][:10])
        except ValueError:
            day = None
        if days:
            if day not in days:
                continue
            score += 2
        title = m["title"].lower()
        score += sum(3 for w in words if w in title)
        if words and score < 3 * len(words):
            try:
                body = (Path(m["folder"]) / "notes.md").read_text().lower()
            except OSError:
                body = ""
            score += sum(1 for w in words if w in body)
        if score > 0 or (days and not words):
            scored.append((score, m))
    scored.sort(key=lambda x: -x[0])     # stable: newest first among equals
    return [m for _s, m in scored]


def open_meeting(which: str, show: bool = False) -> str:
    """The notes of one meeting (for questions about it); `show` opens them on screen."""
    matches = find(which)
    if not matches:
        return f"No recorded meeting matches '{which}'." + _recent_hint()
    m = matches[0]
    folder = Path(m["folder"])
    notes = folder / "notes.md"
    if not notes.exists():
        return f"'{m['title']}' ({m['name'][:16]}) has no notes yet: {m['state']}."
    gap = ""
    if m["status"] == "partial":
        gap = (f"\n(These notes are partial: {_missing(_read_meta(folder)) or 'some audio was not transcribed'}. "
               "The audio is kept; meeting action=retry writes them again.)")
    if show:
        subprocess.run(["open", str(notes)], capture_output=True, check=False)
    text = notes.read_text()
    others = ""
    if len(matches) > 1:
        others = "\nOther matches: " + "; ".join(x["name"] for x in matches[1:4])
    return (f"Notes of '{m['title']}' ({m['name'][:16]}, {_duration(float(m['seconds'] or 0))}), from {notes}"
            f" (full transcript: {folder / 'transcript.md'}):{gap}\n\n{text[:8000]}{others}")


def _recent_hint() -> str:
    recent = list_meetings(5)
    return (" Recent meetings: " + "; ".join(m["name"] for m in recent)) if recent else " No meetings were recorded yet."


def to_reminders(which: str = "", everyone: bool = False) -> str:
    """The meeting's action items as Reminders: the user's own ("You"), or everyone's.
    Each is titled with the task and who owns it; a due day said in the meeting is kept."""
    from mint.tools import everyday as skills
    matches = find(which or "last")
    if not matches:
        return f"No recorded meeting matches '{which}'." + _recent_hint()
    m = matches[0]
    notes = Path(m["folder"]) / "notes.md"
    if not notes.exists():
        return f"'{m['title']}' has no notes yet."
    section = re.search(r"## Action items\s*\n(.*?)(?:\n## |\Z)", notes.read_text(), re.S)
    items = re.findall(r"^- \[[ x]\] \*\*(.+?)\*\*\s*[-–:]\s*(.+?)\s*(?:\[\d+:\d\d\])?\s*$",
                       section.group(1) if section else "", re.M)
    mine = [(who, what) for who, what in items if everyone or who.strip().lower() in ("you", "me")]
    if not mine:
        return (f"'{m['title']}' has no action items" + ("" if everyone else " for you") + "."
                + (f" Others have {len(items)}; ask for everyone's." if items and not everyone else ""))
    made = []
    for who, what in mine:
        title = what if who.strip().lower() in ("you", "me") else f"{who}: {what}"
        result = skills.create_reminder(f"{title} ({m['title']})")
        made.append(title if not result.lower().startswith(("could not", "mint is not allowed", "access")) else
                    f"FAILED {title}: {result}")
    return f"Added {len(mine)} reminder(s) from '{m['title']}': " + "; ".join(made)


def listing(which: str = "") -> str:
    rows = find(which) if which else list_meetings(15)
    if not rows:
        return "No recorded meetings" + (f" match '{which}'." if which else " yet.")
    return "\n".join(f"- {m['name'][:16]} · {m['title']} · {_duration(float(m['seconds'] or 0))} · {m['state']}"
                     for m in rows[:15]) + f"\n(Saved in {meetings_root()})"


# --- The tool -----------------------------------------------------------------------------

PROMPT = """Meetings: Mint can record a call on this Mac without joining it (Google Meet, Zoom, Teams, Slack \
huddles, FaceTime - both the user's mic and the call audio), then write a transcript and notes. "record this \
meeting", "take notes of this call", "start recording" during a call -> meeting action=start (video=true for \
"record the meeting with video" / "video and transcript") (a video of \
the screen - "record my screen", "start video recording" - is screen_record instead) (pass title only if the user \
names the meeting). While recording, "what's been said so far?", "summary so far", "give me the transcript \
and summary", "what did they say about X?" -> action=so_far: it does NOT stop the recording - never stop a \
meeting unless the user says it is over or says stop. "stop recording", "the meeting is over" -> action=stop (when only a screen recording is running, \
screen_record stop); the notes arrive later by \
themselves (recording also stops by itself shortly after the call app or meeting tab lets go of the mic and goes quiet, or after 4 hours). \
If notes came out partial or were interrupted, "try the notes again" -> action=retry (which= optional). \
For questions about a past meeting - "what did we decide in the Acme call?", "my action items from \
yesterday's standup" - use action=open with which=<how the user described it> and answer from the notes \
(open with show=true only when the user wants to see them). "Add my action items to reminders" / "remind me \
of what I have to do from that meeting" -> action=reminders (which= the meeting, default the last one; \
everyone=true for all owners). Never start recording on your own; recording is \
only for calls the user asks to record, and tell them it is recording."""


def declarations():
    from google.genai import types

    def s(kind, description):
        return types.Schema(type=kind, description=description)
    S = types.Type.STRING
    return [types.FunctionDeclaration(
        name="meeting",
        description=("Record a meeting/call on this Mac without a bot (the user's microphone and the call audio as "
                     "two tracks), then a transcript and notes (summary, decisions, action items, quotes) saved in "
                     "Mint's Meetings folder. Actions: start, stop, so_far (transcript and notes of the meeting being "
                     "recorded, up to now - the recording goes on), status, list (past meetings, optionally "
                     "matching `which`), open (the notes of one past meeting, to answer questions about it), "
                     "retry (write the transcript and notes again for `which`, else the latest partial or "
                     "interrupted meeting), reminders (turn the meeting's action items into Reminders: the "
                     "user's own, or everyone's with everyone=true), show_recorder (bring back the small recorder "
                     "capsule the user minimised or hid - 'show the recorder')."),
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "action": types.Schema(type=S, enum=["start", "stop", "so_far", "status", "list", "open",
                                                                "retry", "reminders", "show_recorder"]),
            "video": types.Schema(type=types.Type.BOOLEAN, description="start: also record a video of the call's "
                                                                       "window (with sound) - 'record the meeting with video'"),
            "title": s(S, "start: the meeting's name if the user gave one (otherwise it is guessed from the "
                          "calendar or the call)"),
            "which": s(S, "open/list/retry: which meeting, as the user said it - 'Acme call', 'yesterday's standup', "
                          "'Monday', '2026-09-28', 'last'"),
            "show": types.Schema(type=types.Type.BOOLEAN, description="open: also open the notes on screen"),
            "everyone": types.Schema(type=types.Type.BOOLEAN, description="reminders: everyone's action items, "
                                                                           "not only the user's")},
            required=["action"]))]


def tool(args: dict) -> str:
    action = str(args.get("action") or "status").lower()
    if action == "start":
        return start(str(args.get("title") or ""), bool(args.get("video")))
    if action == "stop":
        return stop()
    if action == "show_recorder":
        return show_recorder()
    if action == "so_far":
        return _so_far_tool()
    if action == "list":
        return listing(str(args.get("which") or ""))
    if action == "open":
        return open_meeting(str(args.get("which") or "last"), bool(args.get("show")))
    if action == "retry":
        return retry(str(args.get("which") or ""))
    if action == "reminders":
        return to_reminders(str(args.get("which") or ""), bool(args.get("everyone")))
    return status()


def _so_far_tool() -> str:
    """Answers within 25 s; a long meeting's notes so far arrive a little later as a message."""
    state: dict = {}

    def run():
        try:
            state["result"] = notes_so_far()
        except Exception as error:
            log.exception("notes so far")
            state["result"] = f"FAILED: could not write the notes so far: {error}"
        if state.get("late"):
            _notify(report(state["result"], state["result"]))
    worker = threading.Thread(target=run, daemon=True, name="meeting-so-far")
    worker.start()
    worker.join(25)
    if worker.is_alive():
        state["late"] = True
        return ("Writing the notes so far - the recording goes on. They come as a message in a moment; tell the "
                "user in a few words.")
    return state["result"]


HANDLERS = {"meeting": tool}


# --- The notes worker: `python -m <this module> process <folder>` -------------------------------------------------------
# One process per recorded meeting, started by Mint Lite (which stays small: no transcription, speakers or Gemini there).
# It is detached, so a restart of Lite does not stop it; it exits when the notes are written. A lock file in the folder
# (flock: the kernel lets go of it if the worker dies) keeps two from writing the same meeting's notes.

_held: dict[str, tuple[int, int]] = {}      # folder -> (fd, thread id) of the holder in this process


def _lock_file(folder: Path | str) -> Path:
    return Path(folder) / ".notes.lock"


class notes_lock:
    """`with notes_lock(folder) as got:` - got is False when another process is writing this meeting's notes. Re-entrant
    in the process that holds it."""

    def __init__(self, folder) -> None:
        self.key = str(folder)
        self.fd = None
        self.got = False
        self.nested = False

    def __enter__(self) -> bool:
        held = _held.get(self.key)
        if held is not None:
            if held[1] == threading.get_ident():          # the holding thread only: another thread waits its turn like a process
                self.nested = self.got = True
                return True
            return False
        try:
            fd = os.open(_lock_file(self.key), os.O_CREAT | os.O_RDWR, 0o600)
        except OSError:
            return True                      # no folder to lock in: nothing to protect either
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        self.fd, self.got = fd, True
        _held[self.key] = (fd, threading.get_ident())
        return True

    def __exit__(self, *exc) -> None:
        if self.fd is not None:
            _held.pop(self.key, None)
            try:
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            finally:
                os.close(self.fd)


def worker_running(folder: Path | str) -> bool:
    """Some process holds this folder's notes lock."""
    with notes_lock(folder) as got:
        return not got


def worker_module() -> str:
    name = __name__
    if name == "__main__":
        spec = globals().get("__spec__")
        name = spec.name if spec is not None else "mint.tools.meetings"
    return name


def worker_log() -> Path:
    folder = Path.home() / "Library" / "Logs" / "Mint"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "meeting-worker.log"


# --- Meetings v2 (meeting_hooks.py): loaded on first use, so Mint Lite's import of this module stays small ---------

def _hooks():
    import importlib
    return importlib.import_module(f"{__package__}.meeting_hooks")


def record_mode(app: str, audit: bool = True) -> str:
    """"auto" (record), "ask" (offer) or "never" for a call `app` holds the mic in (meeting_hooks.record_mode)."""
    return _hooks().record_mode(app, audit)


def _v2(*args, **kwargs):
    return _hooks()._v2(*args, **kwargs)


def v2_external_ask(*args, **kwargs):
    return _hooks().v2_external_ask(*args, **kwargs)


def _v2_at_start(*args, **kwargs):
    return _hooks()._v2_at_start(*args, **kwargs)


def _v2_spawn(*args, **kwargs):
    return _hooks()._v2_spawn(*args, **kwargs)


def _v2_live_start(*args, **kwargs):
    return _hooks()._v2_live_start(*args, **kwargs)


def _v2_live_stop(*args, **kwargs):
    return _hooks()._v2_live_stop(*args, **kwargs)


def _v2_active_start(*args, **kwargs):
    return _hooks()._v2_active_start(*args, **kwargs)


def _v2_active_stop(*args, **kwargs):
    return _hooks()._v2_active_stop(*args, **kwargs)


def _v2_name_speakers(*args, **kwargs):
    return _hooks()._v2_name_speakers(*args, **kwargs)


def _v2_learn_voices(*args, **kwargs):
    return _hooks()._v2_learn_voices(*args, **kwargs)


def _v2_after_notes(*args, **kwargs):
    return _hooks()._v2_after_notes(*args, **kwargs)


def _v2_wait_embedding(folder: Path | None = None) -> None:
    """Before this worker ends: wait (bounded) for the meeting's search embedding - unless other meetings are waiting
    for their notes (a backlog after a crash or restart): then it is left to the lazy path at the next question."""
    try:
        from mint.tools import meeting_ask
        if folder is not None:
            for other in meetings_root().iterdir():
                if other.is_dir() and other != folder and _read_meta(other).get("status") in ("recorded", "transcribing"):
                    return
        meeting_ask.wait_background(meeting_ask.WORKER_WAIT)
    except Exception:
        log.info("waiting for the meeting embedding", exc_info=True)


def _v2_has_items(*args, **kwargs):
    return _hooks()._v2_has_items(*args, **kwargs)


def _v2_review(*args, **kwargs):
    return _hooks()._v2_review(*args, **kwargs)


def _v2_spawn_review(*args, **kwargs):
    return _hooks()._v2_spawn_review(*args, **kwargs)


def _v2_worker(*args, **kwargs):
    return _hooks()._v2_worker(*args, **kwargs)


def spawn_worker(folder: Path | str):
    """Start the notes worker for a recorded folder, detached. -> the Popen, or None when one already runs for it."""
    folder = Path(folder)
    if worker_running(folder):
        log.info("notes for %s: a worker is already on it", folder.name)
        return None
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONPATH=os.pathsep.join(p for p in sys.path if p))
    out = logs.open_capped(worker_log())
    try:
        return subprocess.Popen([sys.executable, "-m", worker_module(), "process", str(folder)], stdin=subprocess.DEVNULL,
                                stdout=out, stderr=out, env=env, cwd=str(config.PROJECT_ROOT), start_new_session=True)
    finally:
        out.close()


def _worker_main(argv: list[str]) -> int:
    """`process <folder>`: transcript, speakers and notes for one recorded meeting, then the notification. 0 written (done
    or partial), 1 failed, 2 bad arguments, 3 another process is already writing it."""
    if len(argv) == 2 and argv[0] in ("live", "review") and Path(argv[1]).is_dir():
        from mint.core import llm
        llm.check_brain()                # (a new process: see write_notes)
        return _v2_worker(argv[0], Path(argv[1]))
    if len(argv) != 2 or argv[0] != "process":
        print("usage: python -m mint.tools.meetings process|live|review <meeting folder>", file=sys.stderr)
        return 2
    folder = Path(argv[1])
    if not folder.is_dir():
        print(f"no such folder: {folder}", file=sys.stderr)
        return 2
    print(f"  {time.strftime('%H:%M:%S')} [meeting notes: {folder.name}]", flush=True)
    with notes_lock(folder) as got:
        if not got:
            print("  [meeting notes: another process is writing them]", flush=True)
            return 3
        meta = _read_meta(folder)
        if meta.get("status") == "done" and (folder / "notes.md").exists():
            return 0
        with _lock:
            _processing[str(folder)] = "queued"
        result = _process_one(folder)
        with _lock:
            _processing.pop(str(folder), None)
    print(f"  {time.strftime('%H:%M:%S')} [meeting notes: {result.get('status')}]", flush=True)
    if result.get("status") in ("done", "partial"):
        _v2_spawn_review(Path(result.get("folder") or folder))
        _v2_wait_embedding(folder)      # (this process ends when it returns: let the search embedding finish, bounded)
        return 0
    return EXIT_PERMANENT if result.get("no_audio") else EXIT_TRANSIENT


def main(argv: list[str] | None = None) -> int:
    import importlib
    real = importlib.import_module(worker_module()) if __name__ == "__main__" else sys.modules[__name__]
    real.WORKER = True                        # (run as __main__, the rest of Mint imports the module under its own name)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return real._worker_main(sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    raise SystemExit(main())
