# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint's own settings by the names on screen, for voice: "is See my screen while I talk on?", "turn off Little
sounds". The titles are the ones in mint/ui/settings.py (a test keeps them the same).

What voice may change:
    FREE    either way.
    WORDS   off at any time; on only when the user's own words ask for it (it lets Mint see, keep or do more).
    SAFER   on at any time; off only in Settings (it is a protection).
    FIXED   never: it can be read and the Settings page opened.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from mint.core import parts, prefs

FREE, WORDS, SAFER, FIXED = "free", "words", "safer", "fixed"


@dataclass(frozen=True)
class Setting:
    key: str
    title: str              # "{name}" = the assistant's name
    page: str               # the Settings page key
    level: str = FREE
    old: str = ""           # set_preference's own id for it, when it has one


def _page(page: str, rows: str, level: str = FREE) -> list[Setting]:
    return [Setting(key, title, page, level) for key, title in (row.split(":", 1) for row in rows.split("|"))]


SWITCHES: list[Setting] = [
    *_page("general", "stay_hidden:Hidden until needed|menubar_icon:{name} in the menu bar|"
                      "share_visible:Visible in screen sharing"),
    *_page("general", "operator_enabled:Use apps by itself|operator_repeat:Repeat things it has done", WORDS),
    Setting("listen_while_working", "Keep listening while it works", "general", old="listen_while_working"),
    *_page("voice", "bluetooth_mic:Listen with AirPods' mic"),
    *_page("voice", "voice_lock:Voice lock|addressee_check:Ignore talk meant for others", SAFER),
    Setting("voice_on", "Voice", "general", WORDS),
    Setting("voice", "Spoken replies", "speaking", old="spoken_replies"),
    Setting("word_animation", "Word-by-word captions", "speaking", old="word_animation"),
    Setting("face", "Face on the orb", "looks", old="face"),
    Setting("cursor_effects", "On-screen effects", "looks", old="effects"),
    *_page("looks", "ui_sounds:Little sounds|haptics:Haptic feedback|menubar_face:Face in the menu bar|"
                    "auto_emotions:Expressions during conversation|status_badge:Status badge|"
                    "cute_effects:Action flourishes|cute_agents:Critter helpers|window_glow:Glow round its window|"
                    "poke_play:Poke to play|greeting:Morning hello|wander:Little trips|music_player_auto:Music player|"
                    "sounds_notch:Notch opening and closing|sounds_tasks:Tasks|sounds_play:Play"),
    *_page("notch", "notch_boards_on:Your boards|notch_follow:Follow the app I use|notch_words:Words in the notch|notch_controls:Controls on hover|"
                    "notch_idle_face:Little Mint when idle|notch_playful:Playful motion|notch_music:Music in the notch|"
                    "notch_shelf:File shelf|notch_drag_files:Actions for a dragged file|notch_battery:Battery|"
                    "notch_search:Search in the notch|notch_switches:Mac switches|notch_windows:Windows|notch_composer:Type in the notch"),
    *_page("windows", "window_keys_on:Keyboard shortcuts|notch_drag_windows:Drag to the notch"),
    *_page("files", "file_actions_on:Mint Files"),
    *_page("speech", "dictation_on:Mint Dictation"),
    *_page("clipboard", "clipboard_on:Mint Clipboard|clipboard_text:Keep text|clipboard_pictures:Keep pictures|"
                        "clipboard_files:Keep files|clipboard_formatting:Keep bold, links and tables", WORDS),
    *_page("meetings", "meetings_on:Mint Meetings", WORDS),
    *_page("models", "notch_agents_bar:Agents bar under the notch|agent_checks:Check their work|"
                     "agent_open_on_done:Pop up when one finishes"),
    *_page("models", "agent_approvals:Pop up when one asks you something", SAFER),
    *_page("models", "agent_fix_loop:Send it back to fix failing tests", WORDS),
    *_page("accounts", "telegram_notify:Alerts to Telegram"),
    *_page("accounts", "telegram_read_only:Read-only from Telegram|email_read_only:Read-only by email", SAFER),
    Setting("timeline", "Activity timeline", "storage", old="activity_timeline"),
    *_page("storage", "see_while_talking:See my screen while I talk|screen_memory_ocr:Also read text from pictures",
           WORDS),
    Setting("screen_memory", "Screen memory", "storage", old="screen_memory"),
    *_page("meetings", "meeting_auto_record:Record meetings automatically|copilot:Copilot on calls", WORDS),
    *_page("meetings", "meeting_offer:Offer to take notes on calls|meeting_live:Suggest actions during the call|"
                       "meeting_review_panel:Review action items after a call|meeting_brief:Brief me before meetings"),
]

# Pop-ups: read by their names here; changed by voice only where set_preference already could.
# (key, title, page, settings.py's option list, set_preference's id)
CHOICES = (
    ("guard", "Ask before deleting or changing", "general", "GUARD_LEVELS", ""),
    ("follow_up_seconds", "Keep listening after a reply", "general", "FOLLOW_UP", ""),
    ("unload_after_minutes", "Free memory when asleep", "general", "UNLOAD", ""),
    ("wake_sensitivity", "Sensitivity", "voice", "WAKE_SENSITIVITY", ""),
    ("lock_strictness", "Voice lock strictness", "voice", "STRICTNESS", ""),
    ("echo_cancellation", "Echo cancellation", "voice", "ECHO", ""),
    ("reply_language", "Answer in", "speaking", "LANGUAGES", "reply_language"),
    ("theme", "Theme", "looks", "THEMES", "theme"),
    ("position", "Orb position", "looks", "POSITIONS", "position"),
    ("motion", "How much it moves", "looks", "MOTION", ""),
    ("notch_home_side", "Beside Mint on Home", "notch", "HOME_SIDES", ""),
    ("screenshot_to", "Screenshots go to", "clipboard", "SCREENSHOTS", "screenshot_to"),
    ("clipboard_days", "Keep copies", "clipboard", "CLIP_DAYS", ""),
    ("clipboard_most", "Keep at most", "clipboard", "CLIP_MOST", ""),
    ("clipboard_space", "Space for pictures", "clipboard", "CLIP_SPACE", ""),
    ("clipboard_secret_minutes", "Show passwords and keys for", "clipboard", "CLIP_SECRETS", ""),
)
# What people call some of them.
ALSO = {"notch_home_side": ("calendar in the notch", "notch calendar", "home in the notch"),
        "voice_on": ("hey mint", "wake word"), "file_actions_on": ("files", "file actions"), "dictation_on": ("dictation",),
        "clipboard_on": ("clipboard", "clipboard history"), "meetings_on": ("meetings", "meeting notes"),
        "clipboard_secret_minutes": ("show keys and tokens for", "keys and tokens")}
_IDS = {"mic": "microphone", "instant_commands": "instant_commands", "storage_folder": "storage_folder"}
_ALL = (SWITCHES + [Setting(key, title, page, FIXED, old) for key, title, page, _, old in CHOICES]
        + [Setting("mic", "Microphone", "voice", old="microphone"),
           Setting("instant_commands", "Instant commands", "general", old="instant_commands"),
           Setting("storage_folder", "Mint folder", "storage", FIXED, "storage_folder")])

ON = {"on", "true", "yes", "enable", "enabled", "1", "show"}
OFF = {"off", "false", "no", "disable", "disabled", "0", "hide"}
ASKING = {"", "?", "status", "state", "check", "get", "read", "current", "is it on", "on or off", "on?", "off?"}


def _norm(text: str) -> str:
    name = prefs.name().lower()
    text = str(text or "").lower().replace("{name}", "mint")
    if name != "mint":
        text = re.sub(rf"\b{re.escape(name)}\b", "mint", text)
    text = re.sub(r"[’']", "", text)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def title(setting: Setting) -> str:
    return setting.title.replace("{name}", prefs.name())


def find(words: str) -> Setting | None:
    """The setting `words` name: its title, key or id; a title said inside a longer phrase; or the first three
    words or more of one title."""
    said = _norm(words)
    if not said:
        return None
    for setting in _ALL:
        if said in (_norm(setting.title), _norm(setting.key), _norm(setting.old), *ALSO.get(setting.key, ())):
            return setting
    inside = [s for s in _ALL if " " in _norm(s.title) and f" {_norm(s.title)} " in f" {said} "]
    if inside:
        return max(inside, key=lambda s: len(_norm(s.title)))
    if len(said.split()) >= 3:
        starts = [s for s in _ALL if _norm(s.title).startswith(said + " ")]
        if len(starts) == 1:
            return starts[0]
    return None


def named_in(words: str) -> Setting | None:
    """A switch or pop-up whose whole on-screen name (two words or more) is in `words` - for the setup tools, where a
    single word ("calendar", "microphone") means the macOS permission or the account."""
    said = f" {_norm(words)} "
    found = [s for s in _ALL if " " in _norm(s.title) and f" {_norm(s.title)} " in said]
    return max(found, key=lambda s: len(_norm(s.title))) if found else None


def where(setting: Setting) -> str:
    from mint.tools import setup_guide
    return f"{prefs.name()} Settings ▸ {setup_guide.page_title(setting.page)}"


def _value_words(setting: Setting) -> str:
    if setting.key in ("mic", "voice") and not prefs.voice():
        return "OFF for now (Voice is off, so nothing is heard or said)"
    value = parts.on(setting.page) if setting.key in parts.SWITCHED.values() else prefs.get(setting.key)
    choice = next((c for c in CHOICES if c[0] == setting.key), None)
    if choice:
        try:
            from mint.ui import settings as window
            found = next((o[1] for o in getattr(window, choice[3]) if o[0] == value), None)
        except Exception:
            found = None
        return f"'{found or value}'"
    if setting.key == "storage_folder":
        from mint.core import config
        return str(config.storage())
    return "ON" if value else "OFF"


def _voice_parts() -> str:
    """With Voice on: what of it is on. (Somebody who says "voice" may mean only one of the two.)"""
    mic, spoken = bool(prefs.get("mic")), bool(prefs.get("voice"))
    return (f"Its microphone is {'ON' if mic else 'OFF: nothing is heard until microphone is on'}. Spoken replies are "
            f"{'ON' if spoken else 'OFF: if the user wants to hear you, set spoken_replies on'}.")


def missing(setting: Setting) -> str:
    """The app this setting belongs to when that isn't installed (core/parts.py), said for the user; "" = it is there."""
    part = {"notch_windows": "windows", "notch_switches": "switches",
            "screenshot_to": "general"}.get(setting.key, setting.page)       # (Mint takes screenshots without Mint Clipboard too)
    if parts.has(part):
        return ""
    title_ = parts.title(part)
    return (f"'{title(setting)}' belongs to {title_}, which isn't installed. Tell the user; if they want it, the mac tool's "
            f"mint_app installs it (or Settings ▸ Mint apps).")


def describe(setting: Setting) -> str:
    if missing(setting):
        return missing(setting)
    return (f"{prefs.name()}'s own setting '{title(setting)}' is {_value_words(setting)} ({where(setting)}). Not a "
            "macOS setting: don't look in System Settings." + (f" {_voice_parts()}" if setting.key == "voice_on" and prefs.voice() else ""))


def user_words() -> str:
    """What the user themself said for this request ('' for a background job or the command line)."""
    try:
        from mint.app import live
        if live._job.get() is not None:
            return ""
        return live.current_request() or ""
    except Exception:
        return ""


_FILLER = re.compile(r"\b(?:hey|hi|ok|okay|mint|please|can|could|would|will|you|now|thanks|thank|for|me|the|my|"
                     r"setting|switch|option|feature|in|mints|settings|again)\b")


def asked_on(setting: Setting, request: str, off: bool = False) -> bool:
    """Did the user's own words ask to turn this on (`off`: off), and nothing else? (Anything left over - "never mind", "Alex
    said", a condition - refuses.)"""
    said, name = _norm(request), _norm(setting.title)
    words = name.split()
    also = () if off else ALSO.get(setting.key, ())            # ("turn off the wake word" isn't "turn off voice": that is more)
    phrases = [name, *also] + [" ".join(words[:n]) for n in range(len(words) - 1, 2, -1)]
    way, verb = ("off", "disable") if off else ("on", "enable")
    for phrase in map(re.escape, phrases):
        found = re.search(rf"\b(?:(?:turn|switch) (?:back )?{way} (?:the )?{phrase}|{verb} (?:the )?{phrase}|"
                          rf"(?:turn|switch) (?:the )?{phrase} (?:setting |switch )?(?:back )?{way})\b", said)
        if found:
            return not _FILLER.sub(" ", said[:found.start()] + " " + said[found.end():]).split()
    return False


def asked_to_install(setting: Setting, request: str) -> bool:
    """Did the user's own words ask for that app itself ("install Mint Clipboard", "bring back meetings"), and nothing else?"""
    said = _norm(request)
    for phrase in map(re.escape, (_norm(setting.title), *ALSO.get(setting.key, ()))):
        # ("get meeting notes" asks for the notes, "get Mint Meetings" and "get meetings back" for the app)
        found = (re.search(rf"\b(?:(?:re)?install|bring back|put back) (?:the )?{phrase}(?: app)?(?: back| again)?\b", said)
                 or re.search(rf"\b(?:add|get|put) (?:the )?{phrase}(?: app)?(?: back| again)\b", said)
                 or re.search(rf"\b(?:add|get) (?:the )?(?:{phrase} app|{phrase if phrase.startswith('mint') else 'mint ' + phrase})\b", said))
        if found:
            return not _FILLER.sub(" ", said[:found.start()] + " " + said[found.end():]).split()
    return False


_voice_was: dict = {}


def take_voice_was() -> dict:
    """What the last request to turn Voice on or off changed, as it was before (for undo.py): {} when it changed nothing."""
    was = dict(_voice_was)
    _voice_was.clear()
    return was


def _change_voice(setting: Setting, on: bool) -> str:
    """Voice as a whole: on and off only in the user's own words, since off ends all listening. A model that says "voice" may mean
    the spoken replies or the microphone, so every answer names those."""
    _voice_was.clear()
    asked = asked_on(setting, user_words(), off=not on)
    if on and prefs.voice() and (prefs.get("mic") or not asked):
        return f"'Voice' is already on. {_voice_parts()}"
    if not on and not prefs.voice():
        return "'Voice' is already off."
    if on and not asked:
        return (f"NOT CHANGED: 'Voice' is turned on only when the user asks in their own words ('turn on voice'), or in "
                f"{where(setting)}. Ask them; don't do it for them.")
    if on:
        _voice_was.update({key: False for key, was in (("mic", prefs.get("mic")), ("voice_on", prefs.voice())) if not was})
        prefs.hear_again()                       # (with its microphone: a voice that can't hear would be no use)
        return f"Mint's setting 'Voice' is now on. {_voice_parts()}"
    if not asked:
        return ("NOT CHANGED: 'Voice' ends all listening and talking, so it goes off only when the user says exactly that ('turn off "
                "voice'). To only stop speaking: spoken_replies off. To only stop listening: microphone off.")
    _voice_was["voice_on"] = True
    prefs.set(setting.key, False)
    return ("Mint's setting 'Voice' is now off: nothing listens any more, the talk keys do nothing and you answer in text. The "
            "notch and the chat stay. Tell the user how it comes back: type 'turn on voice' in the chat, or Settings, General.")


_calendar_was: dict = {}


def take_calendar_was() -> dict:
    """What the last request about the notch's calendar changed, as it was before (for undo.py)."""
    was = dict(_calendar_was)
    _calendar_was.clear()
    return was


def _change_calendar(on: bool) -> str:
    """"Turn the notch calendar on", or off: beside Mint on Home is the week, or the battery again."""
    from mint.ui import notch_calendar
    _calendar_was.clear()
    was = prefs.get("notch_home_side")
    if on and not notch_calendar.available():
        then = " It shows beside Mint on the notch's Home as soon as macOS lets Mint see the calendar."
    else:
        then = ""
    if (was == "calendar") == on:
        return f"The calendar in the notch is already {'on' if on else 'off'}.{then}"
    _calendar_was["notch_home_side"] = was
    prefs.set("notch_home_side", "calendar" if on else "battery")
    if then:
        return "The calendar in the notch is on, but Mint can't see the calendar yet." + then
    return ("The week now shows beside Mint on the notch's Home." if on else "The week no longer shows beside Mint on the notch's Home. "
            "Something else can: Mint Settings, Customize notch, Beside Mint on Home.")


def change(setting: Setting, value: str) -> str:
    """Turn a switch on or off by voice, within its level."""
    value = str(value or "").strip().lower()
    if missing(setting):
        return f"NOT CHANGED: {missing(setting)}"
    if setting.key == "notch_home_side" and value in ON | OFF:
        return _change_calendar(value in ON)
    if setting.level == FIXED:
        return (f"NOT CHANGED: '{title(setting)}' is changed in {where(setting)} (it is {_value_words(setting)}). "
                "Tell the user; open_setup opens it if they want.")
    now = parts.on(setting.page) if setting.key in parts.SWITCHED.values() else bool(prefs.get(setting.key))
    if value == "toggle":
        on = not now
    elif value in ON or value in OFF:
        on = value in ON
    else:
        return f"NOT CHANGED: say on or off for '{title(setting)}' (or status to read it)."
    if setting.key == "voice_on":
        return _change_voice(setting, on)
    if on == now:
        return f"'{title(setting)}' is already {'on' if on else 'off'}."
    if setting.level == SAFER and not on:
        return (f"NOT CHANGED: '{title(setting)}' protects the user, so it is only turned off by hand, in "
                f"{where(setting)}. Tell them; open_setup opens it if they want.")
    if setting.level == WORDS and on and not asked_on(setting, user_words()):
        return (f"NOT CHANGED: '{title(setting)}' is turned on only when the user asks in their own words ('turn on "
                f"{title(setting)}'), or in {where(setting)}. Ask them; don't do it for them.")
    prefs.set(setting.key, on)
    return f"{prefs.name()}'s setting '{title(setting)}' is now {'on' if on else 'off'}."
