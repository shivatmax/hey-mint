# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""App-managed preferences: settings.json, next to the mint package.

Unlike custom.json (the user's own file: accounts, aliases, routines), this one
is written by Mint whenever something is switched in the menu or the
console. Hand edits work too: the file is checked every couple of seconds and
changes apply at once, shortcuts included.

    {
      "theme": "mint",              mint | blue | aurora | sunset | rose | mono
      "position": "bottom-right",   top-right | top-left | top-center |
                                    bottom-right | bottom-left | custom
      "origin": null,               [x, top] once the panel has been dragged
      "face": true,                 the orb's eyes
      "cursor_effects": true,       sparks, ripples and highlights on screen
      "word_animation": true,       captions appear word by word
      "voice": true,                false = silent: replies are shown, not spoken
      "voice_loudness": 1.0,        how loud Mint speaks: 0 to 1.5
      "mic": true,                  false = microphone off; type instead
      "shortcuts": {"toggle": "cmd+j", "close": ""},
      "listen_while_working": true, still hears you mid-task
      "follow_up_seconds": 6,       after a reply, listen this long for a follow-up; then the wake word again
      "timeline": false,            the activity timeline (timeline.py): app, window title, page address
      "screen_memory": false,       screen memory (screen_memory.py): the front window's text when it changes, 14 days
      "storage_folder": "",         where Mint saves what it makes; "" = ~/Documents/Mint (config.storage)
      "meeting_offer": true,        when a call starts, offer to take notes (meetings.py)
      "meeting_keep_audio": true,   keep meeting recordings (compressed) next to their notes
      "copilot": false,             Mint Copilot on calls: text cards with suggested answers (copilot.py)
      "stop_words": ["stop", "cancel", ...]   said alone, these stop everything
      "voice_lock": true,           only your voice reaches Gemini (after Train my voice)
      "addressee_check": true,      ignore follow-ups said to someone else
      "vocabulary": [],             extra names and words for Mint to expect
      "assistant_name": "Mint",     what it is called; "Hey <name>" wakes it
      "user_name": "", "about_me": "",   who you are (Settings > You)
      "personality": "",            up to 100 characters: "funny and a bit sarcastic"; "" = default
      "voice_name": "",             one of the 30 Gemini live voices; "" = Zephyr
      "speaking_style": "",         e.g. "warm and calm, a little faster"
      "hearing_fixes": [],          words Mint misheard: [{"heard": "amen", "meant": "Aman"}]
      "unload_after_minutes": 0,    >0: asleep this long, unload; Mint Ear listens (and Mint Lite keeps dictation,
                                    the clipboard, meetings and file actions). 0 = never (the default since 1.0.2:
                                    the notch must answer a hover at once; costs ~250-330 MB while loaded)
      "input_device": "",           CoreAudio UIDs; "" follows the system default
      "output_device": "",
      "echo_cancellation": "auto",  auto (off with headphones) | on | off
      "share_mic": true,            step aside while a call or meeting uses the mic
      "share_mic_apps": [],         extra bundle ids to step aside for
      "lock_strictness": "balanced" relaxed | balanced | strict
    }
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import shutil
import threading
import time

from mint.core import config

log = logging.getLogger("mint.core.prefs")

PATH = config.PROJECT_ROOT / "settings.json"

DEFAULTS: dict = {
    "theme": "mint",
    # Bottom right: at the top it sat on Chrome's profile and menu buttons.
    "position": "bottom-right",
    "origin": None,
    "face": True,
    "cursor_effects": True,
    "cute_agents": True,        # sub-agents as critters from a toy box (critters.py)
    "cute_effects": True,       # a small flourish per action, paw prints on clicks (cute_fx.py)
    "auto_emotions": True,      # the orb shows feelings on its own in conversation (moods.py)
    "agents_use_mint": False,   # other AI apps (Claude Code, Codex, Cursor...) may hand Mint screen jobs (use_server.py)
    "notch_mode": False,        # Mint lives in the camera notch like a Dynamic Island (notch.py)
    "notch_words": True,        # notch mode: the words show in the notch as they are spoken
    "notch_controls": True,     # notch mode: controls when the pointer rests on the notch
    "notch_idle_face": True,    # notch mode: the little Mint beside the camera when idle (off: a plain notch)
    "stay_hidden": False,       # hidden until needed: a plain notch (no orb) until hover, the talk keys or a reply (⌃⌥H)
    "notch_playful": True,      # notch mode: bouncy springs, hops, breathing with the voice
    "notch_music": True,        # notch mode: what's playing in the notch (artwork, bars, the player on hover)
    "notch_shelf": True,        # notch mode: a file shelf (drag files to the notch; AirDrop, share)
    "notch_home_side": "calendar",  # notch mode: beside Mint on Home - calendar (the battery until it may read them) / battery / widgets / none
    "notch_battery": True,      # notch mode: battery badge, and a peek when plugged in or unplugged
    "notch_search": True,       # notch mode: Spotlight in the notch - files and apps, grids, drag out
    "notch_switches": True,     # notch mode: the Switches tab - dark mode, keep awake, hidden files, the Dock (switches.py)
    "switches": {},             # which switches that tab shows: {key: bool}, only what the user changed (Settings ▸ Mint apps ▸ Switches)
    "star_ask": {},             # the one ask for a GitHub star (app/star.py): {"done", "since", "asked"}
    "home_tips_dismissed": [],  # notch mode: "Set up" chips (notch_tips) the user closed with their ×
    # The character system (plans/grokbot-notch-overhaul.md)
    "status_badge": True,       # a little badge on Mint's face: dots while working, red on error, green when done
    "poke_play": True,          # poke Mint: a slap, three quick ones make it dizzy, keep going and it gets annoyed
    "greeting": True,           # a sparkly hello when Mint wakes up for the day
    "window_glow": True,        # a glowing border round the window Mint is working in
    "notch_composer": True,
    "notch_agents_bar": True,   # notch mode: a slim bar under the notch with what your coding agents are doing     # notch mode: type to Mint right in the notch
    "ui_sounds": False,         # soft little sounds for open, done, error, pokes (off until the user turns them on)
    "haptics": True,            # a small tap on a Force Touch trackpad for switches, copy and done (Settings)
    "sound_volume": 0.7,        # how loud those sounds are, 0..1
    "sounds_notch": True,       # sounds: the notch opening and closing
    "sounds_tasks": True,       # sounds: a task done or failed, a message sent, a file dropped
    "sounds_play": True,        # sounds: pokes, dizzy, the morning hello
    "wander": True,             # the orb takes a little trip near home now and then (motion.py)
    "motion": "full",           # animation: full (bouncy, playful) / calm (gentle, fewer extras) / minimal (fades only)
    "notch_open_after": 0.5,    # notch mode: resting on the small row this long (s) opens the full notch
    "notch_close_after": 1.0,   # notch mode: an opened notch folds this long (s) after the pointer leaves it
    "notch_open_to": "auto",    # notch mode: the tab the open notch shows first - auto / home / switches / windows / search / shelf / agents
    "menubar_icon": True,       # Mint's icon in the menu bar at all (Mint Lite shows it, loaded or not); off: none anywhere
    "menubar_face": True,       # the menu bar icon is Mint's face and shows its state
    # Claude mode (notch_agents): Claude Code and Codex in the notch. quiet = only a pop-up when one asks you something
    # or finishes (the default since 8 Oct) / auto = also live while they work / on = the Agents tab always / off.
    "agent_mode": "quiet",
    "agent_approvals": True,    # an agent's permission request or question opens the notch on it
    "agent_open_on_done": True, # a finished agent's summary shows in the notch for a few seconds
    "agent_compact": False,     # the Agents tab minimized to one line (the minimize button in the pane)
    "agent_telegram": "away",   # coding agents message you on Telegram: away (from the Mac) / always / off
    "agent_checks": True,       # read agents' test runs, risky steps and changed files (agent_tests.py): verdicts in alerts and answers
    "agent_fix_loop": False,    # with Mint's Claude Code hooks: send Claude back when it stops or pushes with failing / untested tests
    # Which agent events pop up in the notch / beside the orb: "important" = only when a session finishes or needs you
    # (asks a question or waits for a permission); "all" = every event (started, failed, too).
    "agent_alerts": "important",
    # The guard (guard.py): ask before deleting / changing / risky commands. all / delete / off.
    "guard": "all",
    # Google Meet calls with Mint (meet_call.py): share the whole screen ("screen") or not ("off"); the longest call.
    "meet_share": "screen",
    "meet_max_minutes": 120,
    # Who is let into Mint's call without asking: everyone (whoever has the link) / first / ask (Telegram).
    "meet_admit": "everyone",
    "word_animation": True,
    # "Voice" (Settings ▸ General). Off: no wake word, no microphone, no spoken replies and no talk keys, and none of their models
    # are loaded; the notch, the chat and the jobs stay. "mic" and "voice" below are the quick buttons of a voice that is on.
    "voice_on": True,
    # "Notch and chat" (Settings ▸ General). Off: the full Mint - voice, chat, notch, jobs - never loads (launcher/ear), and
    # everything that is Mint Lite's goes on: dictation, clipboard, meetings, files, windows, the Mint apps.
    "assistant_on": True,
    # The small apps that come with Mint, each on its own page of Settings ▸ Mint apps and in General (core/parts.on). Off, nothing
    # of it runs: no shortcut, no menu row, nothing noted down. (File Actions' switch is "file_actions_on".)
    "dictation_on": True,
    "clipboard_on": True,
    "meetings_on": True,
    # Mint Clipboard (core/clip_rules.py has the choices): days a copy is kept (0 = until it is deleted), how many, MB of pictures.
    "clipboard_days": 7,
    "clipboard_most": 500,
    "clipboard_space": 500,
    "clipboard_text": True, "clipboard_pictures": True, "clipboard_files": True,      # what is kept
    "clipboard_skip_apps": [],          # bundle identifiers: what is copied in these isn't
    "clipboard_secret_minutes": 15,     # a copied key or token shows in the list this long (memory only); 0 = never
    "clipboard_formatting": False,      # bold, links and tables are kept and pasted too
    "clipboard_click": "pick",          # a click on a clip: pick / paste / copy
    "clipboard_place": "mint",          # where its window opens: mint / pointer / center
    "clipboard_size": "normal",         # normal / tall
    "clipboard_paused_until": 0,        # (time.time())
    "voice": True,
    "voice_loudness": 1.0,              # how loud Mint speaks, 0..1.5 (voice/loudness.py; Mint Sound's row for Mint sets it too)
    "mic": True,
    # ⌘J opens the console and closes it again; Esc closes it too. "close" is
    # empty by default: ⌘H is macOS's Hide in every app, and a global hotkey
    # would take it away from all of them. "talk" wakes Mint to listen without the
    # wake word. "dictate": hold it to dictate at the cursor (a key combo, or one
    # modifier on its own: right_option, right_command, right_control, right_shift,
    # fn), tap it twice for hands-free; "dictate_toggle" starts/stops hands-free. "talk_hold": hold it (fn+ctrl, or
    # any key combo) and talk - no wake word - and let go: Mint works on what was said.
    "shortcuts": {"toggle": "cmd+j", "close": "", "talk": "ctrl+option+space", "dictate": "fn", "talk_hold": "fn+ctrl",
                  "dictate_toggle": "", "clipboard": "ctrl+option+v",
                  "hide": "ctrl+option+h", "files": "ctrl+option+f",
                  "files_all": "ctrl+option+shift+f"},
    # Window layouts (tools/windows.py; Mint Lite holds the keys and watches the drags). Off until switched on in Settings ▸
    # Windows, except for someone who has Rectangle: its shortcuts and choices are taken over once (window_rectangle_seen).
    "window_keys_on": False,        # ⌃⌥← and the others
    "window_drag": False,           # let go of a window at a screen edge: a half, a corner, the whole screen
    "window_keys": {},              # {layout: shortcut}, only what the user changed ("" = none)
    "window_repeat": "size",        # the same shortcut again: size (half, two thirds, third) | display (the next one) | none
    "window_gap": 0,                # points between windows
    "window_rectangle_seen": False,
    "window_mac_tiling": [],        # the parts of macOS's own dragging to an edge that were on before window_drag took its place
    "notch_windows": True,          # notch mode: the Windows tab
    "notch_boards_on": True,        # notch mode: the Board tab - widgets the user arranges (notch_board, mint/widgets)
    "notch_boards": [],             # the user's boards (mint/widgets/boards.py); []: the first ready one
    "notch_board": "",              # the id of the board that shows
    "notch_home": {},               # Home's own widgets (mint/widgets/home.py): {"cols", "items"}; {}: the usual ones
    "notch_home_buttons": None,     # Home's round buttons, in order; None: all
    "notch_follow": False,          # Home shows what fits the app in front (mint/widgets/moments.py)
    "notch_moments": [],            # what shows with which apps; []: as it came
    "notch_version": "",           # the one that is in use: Save in the window puts the changes there
    "notch_versions": [],           # how the notch was arranged, saved under names (mint/widgets/versions.py)
    "notch_drag_windows": True,     # notch mode: a window dragged to the notch is offered layouts (needs Mint Windows)
    "notch_drag_layouts": [],       # which ones, in order (tools/windows.py keys); []: notch_drop.USUAL
    "notch_drag_files": True,       # notch mode: a file dragged to the notch is offered actions next to the shelf (mint/drops)
    "notch_drops_off": [],          # the drops (mint/drops) that were switched off
    "notch_counts": {},             # what the counter widgets counted today
    "notch_links_hidden": {},       # quick links hidden for today (mint/widgets/links): {id: until when}
    # The Mint apps that were added (tools/mint_apps.py): {id: {"on", "version", "auto", "set": {option: value}}}.
    "mint_apps_pinned": [],             # page keys ("speech", "app:peek"): rows of their own in the Settings sidebar
    "mint_apps_auto_update": True,      # new versions of them go in by themselves ("auto": False = not this one)
    "mint_parts": {},           # Mint's own apps: added ones True ({"windows": True}), removed ones False ({"files": False}) (core/parts.py)
    "mint_apps": {},
    # File Actions (file_ops.py): "Mint File Actions" in Finder's right-click ▸ Quick Actions menu.
    "file_actions_finder": True,
    # File Actions is its own feature (it runs in Mint Lite): on/off, which kinds of file it acts on, the wheel's
    # actions per selection type ({"pdf": ["convert:docx", "text", ...]}; a missing type uses file_ops.WHEEL_DEFAULTS),
    # how many wedges it shows (4-8), and whether the AI actions (Summarise, Translate, Tables) are offered.
    "file_actions_on": True,
    "settings_goto": "",            # a Settings page another process asked for (read once, then cleared)
    "file_actions_kinds": ["pdf", "image", "video", "audio", "document", "sheet", "slides", "archive", "folder",
                           "other"],
    "file_wheel": {},
    "file_wheel_slots": 6,
    "file_actions_ai": True,
    # Words dictation should spell exactly (names, jargon), comma-separated.
    "dictation_words": "",
    "fn_offer": {},             # the one-click fn / globe key offer: {"answer": "declined" or "done", "at": time} (fn_key.py)
    # Speech to text on this Mac (local_speech.py, Handy's engine). dictation_engine: "auto" (a downloaded model,
    # else Gemini), "local" or "gemini". speech_model: a local_speech.CATALOG id. speech_language: "auto" or a code.
    # Mint without Gemini (mint/app/local_live.py). runs_on: "" (Gemini when there is a key, else this Mac), "mac" or
    # "gemini". local_brain: a local_brain.CATALOG id. local_voice: "" (the best that is here), "mac",
    # "mac:<voice id>" or "supertonic:F1".
    "runs_on": "",
    "local_brain": "",
    "local_voice": "",
    "dictation_engine": "auto",
    "speech_model": "parakeet-unified-en-0.6b",
    "speech_language": "auto",
    "speech_fillers": True,         # drop "um", "uh"... from what the local model heard
    "dictation_ai_tidy": False,     # local dictation: also the AI clean-up (Gemini) - punctuation style, corrections
    "dictation_keep_audio": True,   # keep each dictation's recording (history: play, transcribe again)
    "dictation_history_keep": 50,   # dictations kept in the history (0 = none)
    "meeting_transcriber": "auto",  # meetings: "auto" (on this Mac when a model is there), "local" or "gemini"
    # Where screenshots go: "both" (a file and the clipboard), "clipboard" or "file".
    "screenshot_to": "both",
    # Keep hearing the user while a task runs; "stop" (any of stop_words) cuts it off.
    "listen_while_working": True,
    # The activity timeline (timeline.py) - off until the user turns it on.
    "timeline": False,
    # Screen memory (screen_memory.py) - off until the user turns it on. skip: app names / bundle ids it never keeps
    # (comma-separated); paused_until: 0 = not paused, -1 = until resumed, else a time; days: how long text is kept.
    "screen_memory": False,
    # screen requests done once are kept and replayed without a model (mint/screen/repeat.py)
    "operator_repeat": False,
    # the screen operator runs a reply's steps one by one while the model is still writing it
    "operator_stream": True,
    "screen_memory_skip": "",
    "screen_memory_paused_until": 0,
    "screen_memory_days": 14,
    "screen_memory_ocr": False,     # also read text from pictures (Apple Vision; keeps ~25-30 MB more in memory)
    # Where Mint saves what it makes ("" = ~/Documents/Mint), and meeting notes.
    "storage_folder": "",
    "meeting_offer": True,
    "dictation_live_text": True,   # dictation: the words show live under the notch while you talk (local model only)
    "meeting_needs_told": [],       # where "meetings need a key / the voice model" was said already (meeting_needs.py)
    "meeting_auto_record": False,   # a detected meeting starts recording by itself (the small recorder shows it)
    "meeting_end_grace": 45,        # seconds after the call app lets go of the mic and the sound before recording stops
    "meeting_keep_audio": True,
    # Meetings v2 (meeting_rules / meeting_review / meeting_live / meeting_context / meeting_window).
    "meeting_rules": {},             # {app or site key: "auto"|"ask"|"never"}; unset keys follow the two switches above
    "meeting_window_days": 30,       # 15 or 30: meetings listed and their audio kept this long (notes stay)
    "meeting_review_panel": True,    # after a call: the action-items review panel
    "meeting_live": True,            # during a call: "create a ticket?" suggestions ("OK, do it")
    # Mint Copilot (copilot.py): on a call it listens (text only, never speaks into the call) and shows a card with a
    # suggested answer when someone asks you a question. Default off.
    "copilot": False,
    "copilot_names": [],             # nicknames besides the first name in Settings > You ("Alex", "Lex")
    "copilot_profile": {},           # who you are on calls, from the first-time setup: name, nicknames, role, company, work, help, done
    "copilot_setup_asked": False,    # the setup window was opened once (a user who closed it is not asked at every start)
    "copilot_tips": True,            # a short, dismissible "what to expect" card when a Copilot call starts
    "copilot_lookups": True,         # may check connected apps (Linear, Slack...) and the web for facts
    "meeting_ask_embeddings": True,  # "ask my meetings": also search by meaning (an embedding per piece of transcript, made after a meeting and when you ask)
    "meeting_brief": False,          # a brief one minute before calendar meetings (off until turned on)
    "meeting_voice_profiles": False, # remember attendees' voices (on this Mac) to name speakers - opt-in
    "meeting_room_voices": False,   # preview: tell the people of an in-person meeting apart on the microphone ("Person (1)")
    "meeting_speaker_timeline": True,  # Google Meet in Chrome: note who the call shows speaking, to name voices
    "meeting_speaker_timeline_apps": False,  # PREVIEW: the same for the Zoom, Teams and Webex apps (needs Accessibility)
    # Simple commands ("volume 30", "next song") run the moment you stop talking (instant.py).
    "instant_commands": True,
    # ... read on this Mac by the speech model used for dictation, sooner than Gemini's transcript has them. None =
    # when that model is downloaded and the Mac has 16 GB of memory or more; True = with less too; False = never.
    "quick_commands": None,
    # While you still speak: the app you name is started behind your windows and the site you name is looked up (early.py).
    "start_early": True,
    # A picture of the window in front goes to Gemini as you begin to speak, so questions about the screen are answered
    # sooner (seeing.py). Off until switched on.
    "see_while_talking": False,
    # Voice lock: only the enrolled voice reaches Gemini (needs "Train my voice").
    "voice_lock": True,
    # Follow-ups are checked by Jev: said to Mint, or to someone else?
    "addressee_check": True,
    # After Mint is done, it listens this many seconds for a follow-up, then needs the wake word
    # again (listening.py). 0 = the wake word every time.
    "follow_up_seconds": 6,
    # True (default again since 12 Oct): while Mint only waits for the wake word, the plain microphone - echo
    # cancellation only in a conversation. Echo cancellation all the time cost ~10-15% of a core all day (with
    # the Mac kept from idle sleep) and the battery went with it. What made it the default off on 8 Oct is
    # fixed: a rebuild that failed half-way jammed every start after it (tap left installed, 12 Oct) and is
    # retried 4 times; the switch happens after the user's words (the reply waits for it, nothing is dropped).
    # False: one microphone mode all the time (more battery). Calls still get the plain microphone.
    "quiet_while_waiting": True,
    # How readily the wake word fires: normal | high (catches more, a few more false starts) | low.
    "wake_sensitivity": "normal",
    # A voice model that stalls, answers slowly or fails: use the next one for a while (live_models.py).
    "switch_when_slow": True,
    # The voice models to use, best first ([] = Mint's pool), and each one's tokens-a-minute limit.
    "voice_models": [],
    "live_tpm_limit": 65000,
    # Extra words and names for Mint to expect (see vocab.py).
    "vocabulary": [],
    # The welcome window (onboarding.py) has been seen, finished or skipped.
    "onboarded": False,
    # Where it is: the page last shown ("" = none), and whether its window was still open when Mint quit.
    "onboarding_step": "",
    "onboarding_open": False,
    # Who's who.
    "assistant_name": "Mint",
    "user_name": "",
    "about_me": "",
    # How the assistant comes across, in the user's words (Settings > General > Personality).
    # Up to 100 characters; "" = its default personality.
    "personality": "",
    # How Mint sounds: a Gemini live voice ("" = config.VOICE) and a free-text style.
    "voice_name": "",
    "speaking_style": "",
    # The language Mint answers in: "auto" follows the user; otherwise always this one.
    "reply_language": "auto",
    # The wake phrase ("" = "Hey <assistant name>"); wake_models: more phrases that also wake it.
    "wake_phrase": "",
    "wake_models": [],
    # Shortcuts (the Shortcuts app) Mint may not run, by name; empty = all allowed.
    "shortcuts_blocked": [],
    # The mini music player shows by itself when music starts (Spotify / Music).
    "music_player_auto": True,
    # Updates of the packaged app: checked at launch and every 12 h, installed while the Mac is idle.
    "auto_update": True,
    "update_channel": "stable",
    # Mishearings the user corrected (hearing.py; the fix_hearing tool).
    "hearing_fixes": [],
    # Near the Live context limit, compact the conversation at a quiet moment instead of letting the
    # server drop its oldest turns (compaction.py).
    "auto_compact": True,
    # Minutes asleep and idle before Mint unloads and Mint Ear listens instead
    # (mint/app/ear.py). 0 = stay loaded - the default (again, Dec 2026): the notch answers a hover at once and an
    # asleep, loaded Mint costs almost nothing (notch.py: no ticker runs while asleep). Was 20 for 0.9.1-1.0.1;
    # saved values were reset to 0 once (UNLOAD_NEVER_KEY), after which a chosen value stays.
    "unload_after_minutes": 0,
    # Audio. Devices are CoreAudio UIDs; "" follows the system default.
    "input_device": "",
    "output_device": "",
    "echo_cancellation": "auto",       # auto (off with headphones) | on | off
    "share_mic": True,                 # step aside while a call or meeting app uses the mic
    # During a call: keep listening for the wake word on the plain microphone (False: let go of it entirely).
    "listen_in_calls": True,
    # Listen for the wake word through a Bluetooth headset's own mic (AirPods...). Off (default): the Mac's own
    # microphone - a headset mic held open switches the earbuds to call quality (everything sounds muddy).
    "bluetooth_mic": False,
    "share_mic_apps": [],              # extra bundle ids to step aside for
    # Which model does Mint's thinking: "gemini" (default) | "claude" (the user's Claude plan, agents/claude_plan.py) |
    # "chatgpt" (the user's ChatGPT plan, agents/codex_plan.py). ONE at a time, and no fallback between Claude and
    # ChatGPT: whichever is chosen falls back to Gemini when it can't answer. Not stored until chosen: it is derived
    # from the old claude_brain switch (see get()), so people who had Think with Claude on stay on Claude.
    "brain": "gemini",
    # Who looks at the screen (screen_model.py): "" = the same as thinking, else "provider/model".
    "screen_model": "",
    "screen_model_fallback": "",    # the screen model the user let the usual ones take over from ("" = none)
    "chatgpt_model": "gpt-6-luna",             # gpt-6-luna | gpt-6.1-sol | gpt-6-astra (agents/codex_plan.py MODELS)
    # brain "google" = the user's Google AI Pro plan through the Antigravity CLI (agents/agy_plan.py); not the Gemini key.
    "google_model": "gemini-4-hydrogen-low",   # gemini-4-hydrogen-low | -medium | -high (agents/agy_plan.py MODELS)
    # Think with Claude (agents/claude_plan.py): Mint's long jobs (ask_apps, background_task) run on the user's own
    # Claude plan through the Claude Code CLI, signed in separately for Mint; Gemini stays the voice and the backup.
    "claude_brain": False,
    "claude_brain_model": "claude-haiku-5-5",   # claude-haiku-5-5 | claude-sonnet-5-5 | claude-opus-5-5
    # What the chosen brain (Claude or ChatGPT) covers: "everything" = also Mint's background thinking (meeting notes, connector research
    # and plans, summaries, briefings, drafts...: llm.think) / "long" = only the long jobs (ask_apps, background_task).
    # Gemini answers whenever Claude can't (signed out, over its limit, busy). Audio, pictures and quick in-turn steps
    # stay on Gemini.
    "claude_for": "everything",
    # Voice lock strictness: relaxed | balanced | strict.
    "lock_strictness": "balanced",
    # Telegram remote control (telegram.py): on only with a bot token and this switch; read-only
    # phone requests never send, delete or buy; notify sends tracker and agent news to the chat.
    "telegram_enabled": False,
    "telegram_read_only": False,
    "telegram_notify": True,
    # Email remote control (email_remote.py): requests emailed to `email_address` from the allowed senders
    # ("list": email_allowed, empty = the address itself; "all" needs a secret word), with subjects starting
    # with email_prefix; replies only to the verified sender. Read through IMAP + SMTP ("imap": an app password
    # in the Keychain; IDLE, seconds) or Apple Mail ("mail": the account added in Internet Accounts, no password;
    # email_mail_account "" = every inbox). "auto": IMAP when the address has an app password, else Mail.
    "email_enabled": False,
    "email_address": "",
    "email_allow": "list",
    "email_allowed": "",
    "email_prefix": "Mint:",
    "email_read_only": False,
    "email_imap_host": "",             # "" = from the address (Gmail, iCloud, Fastmail, Yahoo; else imap.<domain>)
    "email_smtp_host": "",             # "host" or "host:port"; "" = from the address
    "email_auth_server": "",           # whose Authentication-Results to trust; "" = known for Gmail, iCloud, Yahoo, Fastmail
    "email_backend": "auto",           # "auto" (app password saved: IMAP, else Mail) | "imap" | "mail"
    "email_mail_account": "",          # the Mail account watched; "" = every inbox
    "stop_words": ["stop", "stop it", "stop everything", "cancel", "cancel that", "abort",
                   "enough", "hold on", "never mind", "nevermind", "shut up",
                   # Hindi, only as the whole utterance (control._ALONE).
                   "ruko", "ruk jao", "bas karo", "rehne do", "रुको", "रुक जाओ", "बस करो", "रहने दो"],
    # The voice session declares only the everyday tools; the rest are found with find_tools and run with
    # use_tool (tool_diet.py). False = declare every tool, as before (takes effect at Mint's next start).
    "tool_diet": True,
    # The Settings window: False shows each page's essentials only; True also shows the technical rows (a custom
    # wake phrase, echo cancellation, model providers…). Settings ▸ General ▸ Show advanced settings, or Show more.
    "settings_advanced": False,
}

THEMES = ("mint", "blue", "aurora", "sunset", "rose", "mono")
POSITIONS = ("top-right", "top-left", "top-center", "bottom-right", "bottom-left")

_lock = threading.RLock()
_values: dict = {}
_mtime = None
_listeners: list = []
_damaged = False               # the file on disk can't be read: copied aside before it is written over
_lost = False                  # ... and nothing was known from before either (it was so when Mint started)


def _mtime_now():
    try:
        return PATH.stat().st_mtime
    except OSError:
        return None


def _load() -> dict:
    global _damaged, _lost
    try:
        stored = json.loads(PATH.read_text(encoding="utf-8-sig"))         # (some editors put a mark in front)
        _damaged = not isinstance(stored, dict)
        _lost = _damaged and (_lost or not _values)
        return stored if isinstance(stored, dict) else dict(_values)
    except FileNotFoundError:
        _damaged = _lost = False
        return {}
    except (OSError, ValueError) as error:            # not JSON, or not even text
        _damaged = True
        _lost = _lost or not _values
        log.warning("settings.json unreadable, keeping current settings: %s", error)
        print(f"  [settings.json is not valid JSON, ignoring the edit: {error}]", flush=True)
        return dict(_values)


def _ensure_loaded() -> None:
    global _mtime
    if _mtime is None and not _values:
        _values.update(_load())
        _mtime = _mtime_now()
        if _migrate(_values):
            # Mint Lite and the full Mint can both be the first to load: look at the file again right before
            # writing, so one does not write over what the other just saved (or migrated).
            now = _load()
            _values.clear()
            _values.update(now)
            _mtime = _mtime_now()
            if _migrate(_values):
                _save()


DISPLAY_VERSION = 2


UNLOAD_NEVER_KEY = "migrated_unload_never"


def _migrate(values: dict) -> bool:
    """Once per settings file. 8 Oct (display 2): coding agents pop up only when they ask or finish - an "auto"
    saved before that (the old default, written by turning Claude mode back on) becomes "quiet", and a finished
    agent's pop-up, which is half of that, comes back on."""
    fresh = not values
    changed = False
    if not values.get(UNLOAD_NEVER_KEY):
        # Dec 2026: "Free memory when asleep" is Never by default (the notch answers a hover at once). Everybody's
        # saved value (20 was the old default, and what the popup recommended) goes back to the default ONCE; a
        # value chosen afterwards stays. A new user has nothing to reset: the marker is saved with their first setting.
        values[UNLOAD_NEVER_KEY] = True
        if "unload_after_minutes" in values:
            values["unload_after_minutes"] = 0
        changed = not fresh
    if "mint_parts" not in values:
        # Dec 2026: Mint Windows and Mint Switches are installed by who wants them (core/parts.py). Who uses one keeps it.
        notch = values.get("notch_mode", DEFAULTS["notch_mode"]) and values.get("notch_switches") is not False
        windows = any(values.get(key) for key in ("window_keys_on", "window_drag", "window_keys", "window_gap", "window_repeat"))
        used = {"windows": windows, "switches": bool(notch)}
        values["mint_parts"] = {} if fresh else {key: True for key, on in used.items() if on}
        changed = not fresh
    if values.get("notch_calendar") is False and "notch_home_side" not in values:
        values["notch_home_side"] = "none" if values.get("notch_battery") is False else "battery"       # Dec 2026: "Calendar" was a switch; now it is what shows beside Mint on Home
        changed = True
    if int(values.get("display_version") or 0) >= DISPLAY_VERSION:
        return changed
    if fresh:                         # a new user: already on today's defaults (saved with the first setting)
        values["display_version"] = DISPLAY_VERSION
        return False
    if values.get("agent_mode") == "auto":
        values["agent_mode"] = "quiet"
    if values.get("agent_open_on_done") is False:
        del values["agent_open_on_done"]
    values["display_version"] = DISPLAY_VERSION
    return True


def assistant() -> bool:
    """Is "Notch and chat" on, the full Mint?"""
    return is_on("assistant_on")             # (launcher/ear reads it the same way)


def voice() -> bool:
    """Is "Voice" on: talking to Mint, and Mint talking?"""
    return is_on("voice_on")                 # (launcher/ear reads it the same way)


def ask_word() -> str:
    """How the user asks Mint for something, for the sentences on the screen: "say", or "type" with voice off."""
    return "say" if voice() else "type"


def hears() -> bool:
    """May Mint listen: voice is on, and its microphone button too."""
    return voice() and bool(get("mic"))


def speaks() -> bool:
    """Are replies said out loud?"""
    return voice() and bool(get("voice"))


def muted() -> bool:
    """The microphone button is off, which is worth showing. (With voice off there is no microphone to be off.)"""
    return voice() and not get("mic")


def hear_again() -> None:
    """Somebody asks to be heard: the voice and its microphone, whichever was off."""
    set("mic", True)                         # (first: with voice on again it is heard at once)
    set("voice_on", True)


def is_on(key: str) -> bool:
    """A switch that is on unless somebody switched it off (a 0 typed by hand too)."""
    value = get(key)
    return not (isinstance(value, (bool, int, float)) and value == 0)


KEEP_ALL = {"clipboard_days": 0, "clipboard_most": 3000, "clipboard_space": 10000}       # (the most that core/clip_rules.py offers)


def lost() -> bool:
    """settings.json can't be read and what was chosen isn't known: nothing is deleted because of a default then."""
    with _lock:
        _ensure_loaded()
        return _lost


def is_set(key: str) -> bool:
    """Has the user (or Mint for them) chosen this setting, rather than it being the default?"""
    with _lock:
        _ensure_loaded()
        return key in _values


BRAINS = ("gemini", "claude", "chatgpt", "google")


def _brain(values: dict) -> str:
    """The thinking brain: the chosen one, else (settings from before ChatGPT, or never chosen) Claude when the old
    claude_brain switch was on, else Gemini. A bad value counts as never chosen."""
    chosen = values.get("brain")
    if chosen in BRAINS:
        return chosen
    return "claude" if values.get("claude_brain") else "gemini"


def get(key: str):
    with _lock:
        _ensure_loaded()
        value = _brain(_values) if key == "brain" else _values.get(key, DEFAULTS.get(key))
    if isinstance(value, dict) and isinstance(DEFAULTS.get(key), dict):
        return {**DEFAULTS[key], **value}
    return value


def _save() -> None:
    global _mtime, _damaged, _lost
    if _lost:                     # nobody chose the defaults that count from now on: they delete none of the kept copies
        for key, all_of_it in KEEP_ALL.items():
            _values.setdefault(key, all_of_it)
        _lost = False
    if _damaged:
        try:                      # the user's choices are still in there: keep them, don't write over the only copy
            shutil.copy2(PATH, PATH.with_name(PATH.name + ".damaged"))
            log.warning("settings.json couldn't be read; kept a copy as %s.damaged", PATH.name)
        except FileNotFoundError:
            pass
        except OSError as error:
            log.warning("could not keep a copy of the damaged settings: %s", error)
            return
        _damaged = False
    try:
        # Written beside it and renamed over it: a reader (Mint Lite, the Ear's file watcher) never sees half a file.
        temp = PATH.with_name(f"{PATH.name}.{os.getpid()}.tmp")
        temp.write_text(json.dumps(_values, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.chmod(temp, 0o600)
        os.replace(temp, PATH)
        _mtime = _mtime_now()
    except OSError as error:
        log.warning("could not save settings: %s", error)


LOCK_WAIT = 0.25               # s: the longest a save waits for another process's (set() may be on the main thread)


@contextlib.contextmanager
def _file_lock():
    """Read-change-write as one step across processes. Never a reason not to save: a lock that can't be made, or one
    held longer than LOCK_WAIT, is gone without."""
    handle = None
    try:
        handle = os.open(PATH.with_name(PATH.name + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
        until = time.monotonic() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= until:
                    log.info("settings.json is held by another process: saving anyway")
                    break
                time.sleep(0.005)
    except OSError as error:
        log.debug("no lock for settings.json: %s", error)
    try:
        yield
    finally:
        if handle is not None:
            os.close(handle)          # closing lets go of the lock


_queue = None                  # the worker that tells listeners about main-thread changes (_notify)


def _tell(changes: list) -> None:
    for key, value in changes:
        for listener in list(_listeners):
            try:
                listener(key, value)
            except Exception:
                log.exception("settings listener failed")


def _notify(changes: list) -> None:
    """Run the listeners. A change made on the main thread (a Settings switch, a menu click, a hand
    edit picked up by the menu's poll) is passed on to one worker thread, in order: listeners do real
    work - reload the wake word models, rebuild the audio engine, reconnect - and on the main thread
    that froze every window until it finished, or for good if it waited on a busy thread. Listeners
    already run on whichever thread changed the setting; the value itself is saved before this."""
    if not changes or not _listeners:
        return
    if threading.current_thread() is not threading.main_thread():
        _tell(changes)
        return
    global _queue
    with _lock:
        if _queue is None:
            import queue
            _queue = queue.Queue()

            def work():
                while True:
                    _tell(_queue.get())
            threading.Thread(target=work, daemon=True, name="mint-settings-changed").start()
    _queue.put(list(changes))


def set(key: str, value) -> None:   # noqa: A001 - mirrors get()
    with _lock, _file_lock():
        _ensure_loaded()
        # Another process (Mint Lite, a setup window, a hand edit) may have written since the last look: take that
        # in first, or this save puts the old values back over it.
        changes = _reload()
        if not (key in _values and _values[key] == value):
            _values[key] = value
            _save()
            changes = [c for c in changes if c[0] != key] + [(key, value)]
    _notify(changes)


def update(key: str, change) -> None:
    """Change part of a setting that holds many things: `change(value on disk now)` -> the new value, as one step with
    respect to every other process (set() with a value put together before would undo what another one just saved)."""
    with _lock, _file_lock():
        _ensure_loaded()
        changes = _reload()
        value = change(get_raw(key))
        if not (key in _values and _values[key] == value):
            _values[key] = value
            _save()
            changes = [c for c in changes if c[0] != key] + [(key, value)]
    _notify(changes)


def name() -> str:
    """What the assistant is called (Settings ▸ You); "Mint" by default."""
    value = str(get("assistant_name") or "").strip()
    return value[:30] or "Mint"


def toggle(key: str) -> bool:
    value = not bool(get(key))
    set(key, value)
    return value


def write_full() -> None:
    """Spell every setting out in the file, so it can be edited by hand."""
    with _lock:
        _ensure_loaded()
        for key, value in DEFAULTS.items():
            _values.setdefault(key, _brain(_values) if key == "brain" else value)
        _save()


def check_file() -> None:
    """Pick up hand edits. Cheap: one stat unless the file changed."""
    with _lock:
        changes = _reload()
    _notify(changes)


def _reload() -> list:
    """Under _lock: read the file again if it changed on disk; [(key, value)] of what is different now."""
    global _mtime
    mtime = _mtime_now()
    if mtime is None or mtime == _mtime:
        return []
    old = {k: get_raw(k) for k in set_of_keys()}
    fresh = _load()
    _values.clear()
    _values.update(fresh)
    _mtime = mtime
    return [(k, get_raw(k)) for k in set_of_keys() if get_raw(k) != old.get(k)]


def get_raw(key: str):
    return _brain(_values) if key == "brain" else _values.get(key, DEFAULTS.get(key))


def set_of_keys() -> list:
    return sorted({*DEFAULTS, *_values})


def on_change(listener) -> None:
    """listener(key, value), called on whichever thread changed the setting."""
    _listeners.append(listener)
