# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Tool declarations and dispatch.

Tier 0 tools run as direct system calls and return in milliseconds.
Tier 1 is `desktop`, which hands a goal to Desktop Voice / Jev.
Tier 2 is `look`, which captures the screen for the model to inspect.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time

from google.genai import types

from mint.core import config, custom, jev
from mint.screen import ocr, vision
from mint.tools import apps, documents, fastinput, macos, page_check, workspace
from mint.tools import everyday as skills
from mint.tools.desktop import bridge

log = logging.getLogger("mint.tools.registry")


def _fn(name: str, description: str, properties: dict, required: list[str] | None = None):
    return types.FunctionDeclaration(
        name=name,
        description=description,
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                key: types.Schema(**value) for key, value in properties.items()
            },
            required=required or [],
        ),
    )


STRING = {"type": types.Type.STRING}
INTEGER = {"type": types.Type.INTEGER}


def declarations() -> list[types.FunctionDeclaration]:
    functions = [
        # --- Tier 0 ----------------------------------------------------------
        _fn("open_app", "Instantly launch or switch to a Mac application by name.",
            {"name": {**STRING, "description": "Application name, e.g. 'Finder', 'Safari', 'Notes'."}},
            ["name"]),
        _fn("open_url", "Instantly open a web address in a new browser tab (reuses a tab already showing it). "
            "The browser is picked for you: one the user names, else the user's browser rules (e.g. "
            "entertainment in Brave), else the browser in front. Don't open a browser with open_app first.",
            {"url": {**STRING, "description": "Address such as 'youtube.com' or 'https://example.com'."},
             "browser": {**STRING, "description": "Only when the user named a browser: Chrome, Brave, Safari..."}},
            ["url"]),
        _fn("open_folder", "Instantly open a folder in Finder.",
            {"name": {**STRING, "description": "Folder name such as 'Downloads', or a full path."}},
            ["name"]),
        _fn("scroll", "Instantly scroll the window under the pointer.",
            {"direction": {**STRING, "description": "up, down, left or right."},
             "amount": {**INTEGER, "description": "Number of scroll steps; about 5 is one screen. Default 3."}},
            ["direction"]),
        _fn("press_key", "Instantly press a key, optionally with modifiers.",
            {"key": {**STRING, "description": "return, escape, tab, space, up, down, left, right, a letter or a digit."},
             "modifiers": {"type": types.Type.ARRAY, "items": {"type": types.Type.STRING},
                           "description": "Any of command, control, option, shift."},
             "times": {**INTEGER, "description": "How many presses. Default 1."}},
            ["key"]),
        _fn("set_volume", "Instantly set the Mac's output volume.",
            {"level": {**INTEGER, "description": "0 to 100."}}, ["level"]),
        _fn("media_key", "Instantly play, pause, skip or go back a track (Spotify / Music, else the media keys). Use "
            "pause for stop.",
            {"action": {**STRING, "description": "play, pause, next or previous (playpause only to toggle)."}},
            ["action"]),
        _fn("frontmost_app", "Which application is in front right now.", {}),
        _fn("list_windows", "List the visible windows as app name and title.", {}),
        _fn("read_clipboard", "Read the text currently on the clipboard.", {}),
        _fn("write_clipboard", "Put text on the clipboard.",
            {"text": {**STRING, "description": "Text to copy."}}, ["text"]),
        _fn("quit_app", "Ask an application to quit. Confirm with the user first if work may be unsaved.",
            {"name": {**STRING, "description": "Application name."}}, ["name"]),

        # --- Skills (also instant) ----------------------------------------------
        _fn("type_text",
            "Instantly insert text at the cursor in whatever field is focused, in any app. "
            "Use for dictation and for writing text you composed. Much faster than the desktop tool "
            "when the right field is already focused.",
            {"text": {**STRING, "description": "Exactly the text to insert."},
             "press_return": {"type": types.Type.BOOLEAN,
                              "description": "Press Return afterwards, e.g. to submit a search. Never to send a message unless asked."}},
            ["text"]),
        _fn("get_selected_text",
            "Read the text the user has selected in the front app, to answer about it ('summarise this', "
            "'what does this mean'). To CHANGE selected text (rewrite, more formal, fix, shorten, translate "
            "it in place) use edit_selection instead - it reads and replaces in one step.", {}),
        _fn("get_status", "Current local time and date, battery level, and volume.", {}),
        _fn("set_timer",
            "Start a timer, or stop one with cancel=true. When it ends, the user gets a notification and you announce it.",
            {"minutes": {"type": types.Type.NUMBER, "description": "Length in minutes; 0.5 is thirty seconds."},
             "label": {**STRING, "description": "What the timer is for, e.g. 'tea'. To cancel: which one, or 'all'."},
             "cancel": {"type": types.Type.BOOLEAN, "description": "Stop a running timer instead of starting one."}}),
        _fn("notify", "Show a macOS notification.",
            {"title": {**STRING}, "message": {**STRING}}, ["title"]),
        _fn("system_action", "Lock the screen, sleep the display, switch dark mode, or mute.",
            {"action": {**STRING, "description":
                        "lock, sleep_display, dark_mode_on, dark_mode_off, toggle_dark_mode, mute, unmute."}},
            ["action"]),
        _fn("calendar_events", "The user's calendar events from today onwards.",
            {"days": {**INTEGER, "description": "How many days to cover, starting today. Default 1."}}),
        _fn("create_reminder",
            "Create a reminder in the Reminders app, optionally due at a time, in the list the user names. "
            "To CHANGE a reminder (\"actually make it 11\", \"add a note\"), call it again with the SAME title: "
            "it updates that reminder instead of adding a second one. Call get_status first if you need the "
            "current time to work out the due time.",
            {"title": {**STRING, "description": "Just the task; extra detail goes in notes."},
             "in_minutes": {**INTEGER, "description": "Due this many minutes from now."},
             "when": {**STRING, "description": "Due at a local date-time, ISO format, e.g. 2026-09-24T09:00."},
             "list": {**STRING, "description": "The Reminders list the user named ('my Groceries list' -> "
                      "'Groceries'). Leave out for the default list."},
             "notes": {**STRING, "description": "Notes for the reminder."},
             "create_list": {"type": types.Type.BOOLEAN,
                             "description": "Make the list if it does not exist. Only when the user asked for a new list."}},
            ["title"]),
        _fn("create_event",
            "Add an event to the Calendar app (instant, EventKit). Use this, never run_applescript, for Calendar. "
            "If it clashes with an event on that calendar it is NOT booked: the answer names the clash and the "
            "next free slot; do what the user said about clashes, else ask.",
            {"title": {**STRING},
             "start": {**STRING, "description": "Local ISO start, e.g. 2026-10-06T15:00."},
             "end": {**STRING, "description": "Local ISO end. Or give minutes."},
             "minutes": {**INTEGER, "description": "Length in minutes (default 60) when there is no end."},
             "calendar": {**STRING, "description": "The calendar the user named ('my Work calendar' -> 'Work'). "
                          "Leave out for the default calendar."},
             "location": {**STRING}, "notes": {**STRING},
             "allow_overlap": {"type": types.Type.BOOLEAN,
                               "description": "Book even if it clashes (only when the user says so)."},
             "create_calendar": {"type": types.Type.BOOLEAN,
                                 "description": "Make the calendar if missing. Only when the user asked."}},
            ["title", "start"]),
        _fn("create_note", "Create a note in the Notes app, in the folder the user names.",
            {"title": {**STRING}, "body": {**STRING, "description": "The note's text; one item per line for a list."},
             "folder": {**STRING, "description": "The Notes folder the user named ('my Work folder' -> 'Work'). "
                        "Leave out for the default folder."},
             "create_folder": {"type": types.Type.BOOLEAN,
                               "description": "Make the folder if it does not exist. Only when the user asked."}},
            ["title"]),
        _fn("compose_email",
            "Make a pre-filled email draft for the user to review and send. It never sends. With app='Mail' "
            "(or when the user says the Mail app) it is a real draft in Apple Mail, saved in Drafts, with the "
            "recipient and subject checked; otherwise it opens in the user's default mail app. Write the body "
            "yourself from what the user asked.",
            {"to": {**STRING, "description": "Recipient address, if known."},
             "subject": {**STRING}, "body": {**STRING},
             "app": {**STRING, "description": "'Mail' when the user wants the Mail app; leave out for their "
                     "default mail app."}}),
        _fn("list_emails",
            "List the newest messages in the macOS MAIL APP's inbox. Only when the user asks about "
            "the Mail app or does not care which account. For Gmail or a named account (e.g. "
            "'my acme Gmail'), use open_chrome with that account and read_window instead: "
            "the Mail app may hold other accounts' mail.",
            {"count": {**INTEGER, "description": "How many, default 5."}}),
        _fn("read_email", "Read one message from the macOS Mail app's inbox in full (see list_emails).",
            {"number": {**INTEGER, "description": "Its position from list_emails, 1 = newest."}},
            ["number"]),

        # --- Accounts, Slack, routines --------------------------------------------
        _fn("open_chrome",
            "Open Google Chrome as one particular account (Chrome profile), optionally at a URL. "
            "Use whenever the user names an account, email or profile: 'open my acme Chrome', "
            "'open Gmail in alex@example.com'. Pass their words for the account; it is matched "
            "to a real profile, and if that is ambiguous the result lists the choices to ask about.",
            {"account": {**STRING, "description": "The account as the user said it: an email, name or nickname."},
             "url": {**STRING, "description":
                     "Optional plain address, e.g. mail.google.com, docs.new, calendar.google.com, "
                     "notion.so. The profile already selects the account: never put an email or "
                     "account in the URL (mail.google.com/mail/u/<email> shows Gmail's error page)."}},
            ["account"]),
        _fn("open_slack",
            "Open Slack, optionally switch to a workspace, and optionally jump to a channel, DM or person "
            "by name. Use this for anything in Slack rather than the desktop tool.",
            {"workspace": {**STRING, "description": "Workspace as the user said it. Omit to stay in the current one."},
             "channel": {**STRING, "description": "Channel or person to open, e.g. 'on-call' or 'Nina'."}}),
        _fn("list_accounts", "List the Chrome profiles and Slack workspaces available.", {}),
        _fn("read_window",
            "Read ALL the text in the front window - a web page, a Gmail inbox or open email, a "
            "document, an app - exactly, including parts scrolled out of view. Use it to read "
            "anything before summarising, extracting or copying it somewhere else. Prefer it over "
            "look whenever the goal is the words rather than the picture.",
            {"max_chars": {**INTEGER, "description": "Cap on text returned. Default 12000."}}),
        _fn("list_open",
            "What is open right now: the app in front, and every Chrome window with its profile "
            "and tabs (* = the selected tab). Check this BEFORE opening something - it may already "
            "be open, and reusing it is what a person would do.", {}),
        _fn("switch_to",
            "Bring an already-open Chrome tab or window to the front, by words from its title, "
            "e.g. 'Inbox acme' or 'Untitled document'. Works across Spaces.",
            {"what": {**STRING}}, ["what"]),
        _fn("export_doc_pdf",
            "Export the open Google Doc itself as a PDF, exactly as Docs renders it, and open it. "
            "Use this - not create_pdf - when the user asks to export or download a Google Doc as PDF.",
            {"open_after": {"type": types.Type.BOOLEAN}}),
        _fn("plan_task",
            "Start a multi-step task: state the goal and the ordered steps BEFORE doing any of "
            "them. Use for anything with three or more steps. The steps are tracked and shown to "
            "the user, and every tool result will remind you what comes next.",
            {"goal": {**STRING},
             "steps": {"type": types.Type.ARRAY, "items": {"type": types.Type.STRING},
                       "description": "Short imperative steps in order, e.g. 'Read today's calendar'."}},
            ["goal", "steps"]),
        _fn("step_done",
            "Mark a step of the current task finished (or failed), with a one-line result saying what you "
            "checked (what the window, file or page showed).",
            {"step": {**STRING, "description": "Step number: '2', or '3.1' for a sub-step."},
             "result": {**STRING},
             "failed": {"type": types.Type.BOOLEAN}},
            ["step", "result"]),
        _fn("create_pdf",
            "Write a nicely formatted PDF and open it. Compose the full content yourself. Content "
            "uses light Markdown: '# Heading', '- bullet', '**bold**', blank lines between "
            "paragraphs. Saved where the user asks (save_to), else in Mint's Documents folder.",
            {"title": {**STRING}, "content": {**STRING},
             "save_to": {**STRING, "description": "Where the user asked for it: a folder or a full .pdf path. "
                                                  "Leave empty for Mint's Documents folder."},
             "open_after": {"type": types.Type.BOOLEAN, "description": "Open it when done. Default true."}},
            ["title", "content"]),
        _fn("run_routine",
            "Run one of the user's saved routines by name. The available routines are listed in "
            "your instructions.",
            {"name": {**STRING, "description": "The routine, as the user said it."}},
            ["name"]),

        # --- Tier 1 ----------------------------------------------------------
        _fn("desktop",
            "Drive the screen to do something that the instant tools cannot: click a specific "
            "button or link, type into a particular field, choose a menu item, pick a search "
            "result. Reads the screen through the accessibility tree and reports what actually "
            "happened. Takes about a second per step, so prefer the instant tools when they fit. "
            "Give one clear goal in plain words, and name targets unambiguously.",
            {"goal": {**STRING, "description":
                      "One goal, e.g. 'click the Sign in button' or "
                      "'type lo-fi into the search box and press return'."}},
            ["goal"]),

        # --- Tier 2 ----------------------------------------------------------
        _fn("set_preference",
            "Read or change Mint's OWN settings (the Mint Settings window, not macOS): any switch by the name on "
            "screen ('is See my screen while I talk on?' -> setting='See my screen while I talk', value=status; "
            "'turn off Little sounds' -> value=off). Also how you behave or look, when the user asks: 'don't speak, just "
            "chat' / 'mute your voice' -> spoken_replies off; 'talk to me again' / 'speak' -> spoken_replies on; "
            "only the words 'turn off voice' -> Voice off; "
            "'turn off the mic' -> microphone off (then they can only type); 'make it purple' "
            "-> theme; 'move to the bottom left' -> position; also the orb's face, the on-screen "
            "effects, word-by-word captions, whether you listen while you work, and the activity "
            "timeline ('remember what I work on' -> activity_timeline on; 'delete my timeline' -> "
            "activity_timeline clear; 'remember what I see on screen' -> screen_memory on), where Mint saves what it makes ('save everything in my Dropbox' -> "
            "storage_folder = that folder's path, e.g. ~/Dropbox/Mint; 'default' resets it), instant "
            "simple commands, and where screenshots go ('whenever I say screenshot, just put it on the clipboard' -> "
            "screenshot_to = clipboard; file; both), and the language you answer in ('always answer in Hindi' -> "
            "reply_language = Hindi; 'answer in whatever language I speak' -> reply_language = auto). Confirm "
            "briefly what you changed.",
            {"setting": {**STRING, "description":
                         "spoken_replies, microphone, theme, position, face, effects, word_animation, "
                         "listen_while_working, activity_timeline, screen_memory, storage_folder, instant_commands, "
                         "screenshot_to, reply_language, or a setting's name as written in Mint's Settings."},
             "value": {**STRING, "description":
                       "status (only read it); on/off for switches (activity_timeline, screen_memory also: clear); theme: mint (green), blue, aurora (teal/violet), sunset "
                       "(orange), rose (pink), mono (white); position: top-right, "
                       "top-left, top-center, bottom-right, bottom-left."}},
            ["setting", "value"]),

        _fn("chat_action",
            "Manage the chat window's conversation when the user asks: 'clear the chat' -> clear "
            "(window only; memory is kept); 'summarise / compact our conversation' -> summarize "
            "(a Flash model summarises it, a summary card appears, and you are restarted with just "
            "that summary as context - like compacting); 'start a new session / start "
            "fresh / new conversation' -> new_session (saves this conversation to memory, then "
            "restarts you with a clean context).",
            {"action": {**STRING, "enum": ["clear", "summarize", "new_session"]}}, ["action"]),
        _fn("show_chat",
            "Open or close the chat window (conversation history, typing box, settings). Use "
            "when the user says 'show me the chat', 'open the chat', 'hide the chat'.",
            {"open": {"type": types.Type.BOOLEAN}}, ["open"]),

        _fn("stop_listening",
            "Go back to sleep and wait for the wake word. Call this when the user says "
            "they are done - 'that's all', 'go to sleep', 'stop listening', 'thanks, bye'. "
            "Say a short goodbye first.", {}),

        _fn("look",
            "Capture the screen and look at it. Use when you need to SEE something: read a chart "
            "or image, judge a layout, work out why an action did not behave as expected, or find "
            "a control the desktop tool could not. Do not call it routinely before acting.",
            {"display": {**INTEGER, "description":
                         "Which display: 0 for everything, 1 for the main one. Default 0."}}),
        _fn("ui_act",
            "THE way to click, type into or pick anything in an app's window. It reads every "
            "control on screen (buttons, fields, links, menu items - with their real roles, so a "
            "button is never confused with a heading of the same words), picks the one you "
            "describe (an open dialog always wins), moves the pointer there and clicks like a "
            "person, then checks what changed. For typing it clicks the field, pastes the text "
            "and checks the field holds it. One control per call; call again for the next step.",
            {"action": {**STRING, "enum": ["click", "type", "double_click", "right_click", "dismiss", "show"],
                        "description": "dismiss closes the open dialog, menu or popup (Escape, its close "
                                       "button, or a click beside it); target can be empty. show only points at "
                                       "a control and never presses it ('where is the Export button', 'which "
                                       "button do I press'; not for files or people); target 'numbers' tags "
                                       "everything clickable with numbers."},
             "target": {**STRING, "description":
                        "The control in plain words, as specific as you can: 'Create project button "
                        "in the dialog', 'Project name field', 'New project in the menu', 'the chat "
                        "message box', 'Choose project'."},
             "text": {**STRING, "description": "For type: exactly what to type."},
             "press_return": {"type": types.Type.BOOLEAN, "description": "For type: press Return after."},
             "app": {**STRING, "description": "Optional: the app it is in, if not the one in front. "
                                            "'Mint' for your own chat window and its buttons."}},
            ["action", "target"]),
        _fn("ui_elements",
            "List the controls in the front window right now (each with an id like s12:7, role, label and "
            "where it is; says if a dialog is open). Use it when you are unsure what is on "
            "screen or what to call a control - it is exact, unlike a screenshot.",
            {"since": {**STRING, "description": "Optional: a snapshot id from an earlier list of the same "
                                                "window (like s12) - only what changed since (+ new, ~ changed, "
                                                "- gone)."}}),
        _fn("click_text",
            "Click a piece of text you can name on screen - a sidebar item, tab, button or link "
            "label - in apps the desktop tool cannot see into (Slack, some Electron apps). The "
            "screen's text is read on this Mac and the label is matched exactly or by a classifier, "
            "so it can only click text that is really there. It reports whether the screen changed.",
            {"text": {**STRING, "description": "The label as it appears, or as the user described it, e.g. 'Huddles'."},
             "double": {"type": types.Type.BOOLEAN, "description": "Double-click."},
             "app": {**STRING, "description": "Optional: the app whose window has the text, if not the one in "
                                            "front - then only that window is read."}},
            ["text"]),
        _fn("click_at",
            "Click something you can see in the latest look screenshot, named by `target`. Mint "
            "finds it itself - by its Accessibility name, the screen's text, then a vision model - "
            "so name it well; x and y (0-1000 across the screenshot) are only a hint of where to "
            "search, because pointing is 30-80 px off. This is the FALLBACK for controls ui_act "
            "cannot find (Slack, canvases, games, some Electron apps). Prefer ui_act whenever it works.",
            {"target": {**STRING, "description":
                        "What to click: its visible text or a short description ('Uninstall', 'Search "
                        "Extensions in Marketplace', 'the gear icon left of Search')."},
             "x": {"type": types.Type.NUMBER, "description": "Hint: about where it is, 0-1000 from the left edge."},
             "y": {"type": types.Type.NUMBER, "description": "Hint: about where it is, 0-1000 from the top edge."},
             "button": {**STRING, "description": "left (default) or right."},
             "double": {"type": types.Type.BOOLEAN, "description": "Double-click."}},
            ["target"]),
        _fn("drag",
            "Drag one thing onto or to another with the mouse: a file onto a folder, a card to another column, "
            "a slider's knob, a window edge, a selection. Name each end by its text or a short description "
            "(found like click_at's target); x/y (0-1000 across the latest look) are hints, or the place itself "
            "when it has no name. Look afterwards to check it landed.",
            {"from_target": {**STRING, "description": "What to pick up: its text or a short description."},
             "to_target": {**STRING, "description": "Where to drop it: its text or a short description."},
             "from_x": {"type": types.Type.NUMBER, "description": "Hint: start, 0-1000 from the left."},
             "from_y": {"type": types.Type.NUMBER, "description": "Hint: start, 0-1000 from the top."},
             "to_x": {"type": types.Type.NUMBER, "description": "Hint: end, 0-1000 from the left."},
             "to_y": {"type": types.Type.NUMBER, "description": "Hint: end, 0-1000 from the top."},
             "seconds": {"type": types.Type.NUMBER, "description": "How long the move takes (0.25-2, default 0.6)."}},
            []),
    ]

    if config.ALLOW_SHELL:
        functions.append(
            _fn("run_shell",
                "Run a shell command on the Mac and return its output. Use for file and system "
                "work that has no better tool. Never run destructive commands without asking.",
                {"command": {**STRING, "description": "The command to run."}}, ["command"])
        )
    if not config.desktop_engine():
        functions = [f for f in functions if f.name != "desktop"]
    return functions


def tools() -> list[types.Tool]:
    result = [types.Tool(function_declarations=declarations())]
    if config.ALLOW_SEARCH:
        result.insert(0, types.Tool(google_search=types.GoogleSearch()))
    return result


# --- Dispatch ----------------------------------------------------------------

def _calendar_tool(args: dict) -> str:
    """The calendar as words for the model and, for today, as a schedule card on the island."""
    days = args.get("days", 1)
    text = skills.calendar_events(days)
    try:
        if int(days or 1) <= 1:
            import datetime as _dt

            from mint.ui.island import island
            island.show_schedule({"day": f"{_dt.datetime.now():%A}", "date": f"{_dt.datetime.now():%-d %B}",
                                  "events": skills.calendar_rows(), "reminders": [], "news": [], "weather": None})
    except Exception:
        pass
    return text


def _number(value) -> float | None:
    """An optional numeric argument (click_at's hint), None when absent or not a number."""
    try:
        return float(value) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None


def _times(args: dict):
    """How often to press a key: once when the user has just said yes to the button it presses."""
    from mint.core import guard
    return 1 if guard.only()[0] else args.get("times", 1)


def _password_prompt(key: str = "", modifiers=None) -> str:
    """Why nothing is typed: the app in front is a terminal that waits for a password ('' = it is not). `key`: only this
    key, which matters when it puts characters in (Escape and Control-C still work)."""
    from mint.screen import hands, terminals
    held = modifiers if isinstance(modifiers, (list, tuple)) else str(modifiers or "").replace("+", " ").split()
    if key and not hands._puts_text(key, [str(m).lower() for m in held]):
        return ""
    return f"NOT TYPED: {terminals.ASKING}." if terminals.asking_password(hands.front_pid()) else ""


_SYNC = {
    "open_app": lambda a: macos.open_app(a["name"]),
    "open_url": lambda a: page_check.doubt(a["url"]) or page_check.opened(a["url"],
                                                                                macos.open_url(a["url"], a.get("browser", ""))),
    "open_folder": lambda a: macos.open_folder(a["name"]),
    "scroll": lambda a: fastinput.scroll(a.get("direction", "down"), a.get("amount", 3)),
    "press_key": lambda a: _password_prompt(str(a["key"]), a.get("modifiers")) or __import__("mint.tools.harness", fromlist=["harness"]).key_refusal(str(a["key"]), a.get("modifiers")) or \
        fastinput.press_key(a["key"], a.get("modifiers"), _times(a)),
    "set_volume": lambda a: fastinput.set_volume(a["level"]),
    "media_key": lambda a: fastinput.media_key(a["action"]),
    "frontmost_app": lambda a: macos.frontmost_app(),
    "list_windows": lambda a: macos.list_windows(),
    "read_clipboard": lambda a: macos.read_clipboard(),
    "write_clipboard": lambda a: macos.write_clipboard(a["text"]),
    "quit_app": lambda a: macos.quit_app(a["name"]),
    "run_shell": lambda a: macos.run_shell(a["command"]),
    "type_text": lambda a: _password_prompt() or skills.type_text(a["text"], bool(a.get("press_return", False))),
    "get_selected_text": lambda a: skills.get_selected_text(),
    "get_status": lambda a: skills.get_status(),
    "notify": lambda a: skills.notify(a["title"], a.get("message", "")),
    "system_action": lambda a: skills.system_action(a["action"]),
    "calendar_events": lambda a: _calendar_tool(a),
    "create_reminder": lambda a: skills.create_reminder(a["title"], a.get("in_minutes"), a.get("when"),
                                                        a.get("list"), a.get("notes"), bool(a.get("create_list"))),
    "create_event": lambda a: skills.create_event(a["title"], a["start"], a.get("end"), a.get("minutes"),
                                                  a.get("calendar"), a.get("location"), a.get("notes"),
                                                  bool(a.get("allow_overlap")), bool(a.get("create_calendar"))),
    "create_note": lambda a: skills.create_note(a["title"], a.get("body", ""), a.get("folder"),
                                                bool(a.get("create_folder"))),
    "compose_email": lambda a: skills.compose_email(a.get("to", ""), a.get("subject", ""), a.get("body", ""),
                                                    a.get("app")),
    "list_emails": lambda a: skills.list_emails(a.get("count", 5)),
    "read_email": lambda a: skills.read_email(a["number"]),
    "list_accounts": lambda a: apps.list_accounts(),
    "click_text": lambda a: ocr.click_text(a["text"], bool(a.get("double", False)), a.get("app") or None),
    "ui_act": lambda a: _ui_act(a),
    "ui_elements": lambda a: __import__("mint.screen.ground", fromlist=["ground"]).summary(since=a.get("since") or None),
    # Not offered to the model: the grounding benchmark, run through the app for its permissions.
    "ground_bench": lambda a: __import__("mint.screen.groundbench", fromlist=["run"]).run(a),
    "read_window": lambda a: documents.read_window(int(a.get("max_chars", 12000))),
    "list_open": lambda a: workspace.describe(),
    "switch_to": lambda a: workspace.switch_to(a["what"]),
    "export_doc_pdf": lambda a: documents.export_doc_pdf(a.get("open_after", True) is not False),
    "create_pdf": lambda a: documents.create_pdf(a["title"], a["content"], a.get("open_after", True) is not False,
                                                 str(a.get("save_to") or "")),
    "drag": lambda a: vision.drag(
        str(a.get("from_target") or ""), str(a.get("to_target") or ""), _number(a.get("from_x")),
        _number(a.get("from_y")), _number(a.get("to_x")), _number(a.get("to_y")), _number(a.get("seconds")) or 0.6),
    "click_at": lambda a: vision.click_at(
        _number(a.get("x")), _number(a.get("y")), a.get("button", "left"), bool(a.get("double", False)),
        str(a.get("target") or "")),
}


def _screen_words(limit: int = 45) -> str:
    """With a look: the app in front and the words in its window with where they are (0-1000 across the screenshot) -
    read on the Mac, exact, so the model needn't make out small text in the picture (seen 9 Oct: it guessed points
    in Telegram's window that landed on the desktop behind)."""
    try:
        import AppKit
        front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        area = vision._last_area
        from mint.screen import keep_out
        if front is not None and keep_out.private_pid(int(front.processIdentifier())):
            return f"\n[In front: a password app, left out of the picture. {keep_out.NOT_READ}]"
        try:
            # That window alone: never Mint's own notch ("Clicking 'BotFather'") or another window's words.
            mine, _, window = ocr.read_window(front)
        except Exception:
            items, _ = ocr.read_screen()
            window = ocr._front_window()
            mine = [i for i in items if window is None or ocr._inside(i, window)]
        if not area:
            return ""
        head = f"\n[In front: {front.localizedName() if front else 'nothing'}"
        head += "" if window else " - no window of it is on screen; open_app it again"
        if not mine:
            return head + "]"
        def at(i):
            x = (i["x"] + i["w"] / 2 - area["left"]) / max(1, area["width"]) * 1000
            y = (i["y"] + i["h"] / 2 - area["top"]) / max(1, area["height"]) * 1000
            return f"{int(x)},{int(y)}"
        rows = sorted(mine, key=lambda i: (round(i["y"] / 8), i["x"]))[:limit]
        return head + ". Words in its window (x,y): " + "; ".join(f"'{i['text'][:40]}' {at(i)}" for i in rows) + "]"
    except Exception as error:
        log.debug("screen words: %s", error)
        return ""


def _fallback_in(loop: asyncio.AbstractEventLoop):
    """A Desktop Voice runner callable from a worker thread: the bridge lives on `loop`."""
    def run(goal: str) -> str:
        return asyncio.run_coroutine_threadsafe(bridge.run_goal(goal), loop).result(timeout=120)
    return run


async def _open_slack(args: dict) -> str:
    fallback = _fallback_in(asyncio.get_running_loop())
    return await asyncio.to_thread(
        apps.open_slack, args.get("workspace", ""), args.get("channel", ""), fallback)


async def _open_chrome(args: dict) -> str:
    if args.get("url"):
        doubt = await asyncio.to_thread(page_check.doubt, args["url"])
        if doubt:
            return doubt
    fallback = _fallback_in(asyncio.get_running_loop())
    return await asyncio.to_thread(
        apps.open_chrome, args.get("account", ""), args.get("url", ""), fallback)


async def _routine_step(tool: str, step: dict) -> str:
    """One step of the user's own routine. A button they wrote down there is one they asked for; anything else that needs
    their word is asked for with the card."""
    from mint.core import guard

    async def run() -> str:
        from mint.tools import harness
        mark = harness.scripted.set(True)
        try:
            return (await dispatch(tool, step))[0]
        finally:
            harness.scripted.reset(mark)
    named = str(step.get("target") or step.get("text") or "") if tool in ("ui_act", "click_text", "click_at") else \
        re.split(r"\s*>\s*", str(step.get("path") or ""))[-1] if tool == "menu" else ""
    with guard.said_yes(named):
        result = await run()
    return await guard.ask_for_click(result, tool, step, run)


async def _run_routine(name: str) -> str:
    found = custom.routines()
    from mint.screen import operator, repeat          # screen work the user named (operate action=name)
    if not any(n.lower() == name.strip().lower() for n in found) and repeat.named(name) and operator.enabled():
        return operator.start(name)
    if not found:
        return "There are no routines. They are defined in custom.json under 'routines'."
    options = {n: f"routine '{n}'" + (f": {s.get('description')}" if s.get("description") else "")
               for n, s in found.items()}
    chosen, why = jev.resolve(name, options, what="routine")
    if chosen is None:
        return why
    results = []
    for number, step in enumerate(found[chosen].get("steps", []), 1):
        step = dict(step)
        tool = step.pop("tool", "")
        result = await _routine_step(tool, step)
        results.append(f"{number}. {tool}: {result}")
    return f"Ran '{chosen}':\n" + "\n".join(results)


def ui_act_which(args: dict) -> str:
    """When this click names several controls alike: tag them, nothing pressed, and the question to ask. Else ''."""
    from mint.screen import ground
    app = ground.running_app(str(args["app"])) if args.get("app") else None
    if args.get("_number") or (args.get("app") and app is None) or (not args.get("app") and ground.OWN_CHAT_OPEN):
        return ""
    try:
        return ground.which_one(str(args.get("action", "click")), str(args.get("target", "")), str(args.get("text", "")),
                                bool(args.get("press_return", False)), app)
    except Exception:
        log.debug("which one?", exc_info=True)
        return ""


def _ui_act(args: dict) -> str:
    from mint.screen import ground
    if args.get("app"):
        import AppKit

        from mint.screen import axkit
        wanted = str(args["app"]).lower()
        app = ground.running_app(str(args["app"]))      # "Visual Studio Code" runs as "Code"
        from mint.core import prefs
        if wanted in ("mint", "jarvis", prefs.name().lower()):
            return ground.own_act(str(args.get("action", "click")), str(args.get("target", "")),
                                  str(args.get("text", "")))
        if app is None:
            return f"FAILED: {args['app']} is not running; open it first."
        __import__("mint.ui.window_glow", fromlist=["glow"]).glow(pid=app.processIdentifier(), seconds=4.0)  # its window glows
        # Not brought forward here: ground.act presses through Accessibility in the background when
        # it can, and brings the app forward itself only for the pointer or keyboard.
        return ground.act(str(args.get("action", "click")), str(args.get("target", "")),
                          str(args.get("text", "")), bool(args.get("press_return", False)), app=app,
                          number=args.get("_number"))
    if ground.OWN_CHAT_OPEN and not args.get("app") and not args.get("_number") \
            and str(args.get("action", "click")) == "click":
        # Mint's chat is open: "the Sleep button" means Mint's own, if it has one.
        target = set(ground._words(str(args.get("target", ""))))
        if any(set(ground._words(c["label"])) & target - {"button", "the", "in", "chat"} for c in ground.own_controls()):
            result = ground.own_act("click", str(args.get("target", "")))
            if not result.startswith("FAILED"):
                return result
    return ground.act(str(args.get("action", "click")), str(args.get("target", "")),
                      str(args.get("text", "")), bool(args.get("press_return", False)), number=args.get("_number"))


_KEY_WORDS = {
    "return": "Return", "enter": "Return", "escape": "Escape", "esc": "Escape",
    "space": "Space", "tab": "Tab", "up": "up arrow", "down": "down arrow",
    "left": "left arrow", "right": "right arrow",
}


def _fallback_goal(name: str, args: dict) -> str | None:
    """The same action phrased for the desktop tool, or None if it cannot express it.

    Without Accessibility, synthesised keys and scrolls are silently dropped.
    Desktop Voice holds that permission itself, so it can do the same thing a
    little slower. Relying on the model to make this switch failed in testing:
    it told the user to grant permission instead.
    """
    if name == "scroll":
        times = max(1, round(int(args.get("amount", 3)) / 4))
        return f"scroll {args.get('direction', 'down')} {times} times"
    if name == "press_key" and not args.get("modifiers"):
        key = _KEY_WORDS.get(str(args.get("key", "")).lower())
        return f"press {key}" if key else None
    if name == "media_key" and str(args.get("action", "")).lower() in ("playpause", "play", "pause"):
        return "press Space to play or pause"
    if name == "type_text":
        goal = f"type {args.get('text', '')} into the focused text field"
        return goal + (" and press Return" if args.get("press_return") else "")
    return None


# Opening an app or a site returns as soon as it is requested, not when the
# window is ready. The model often issues "open" and the next action in the same
# breath; in testing a scroll landed 66ms after a URL opened and hit nothing.
_OPENERS = {"open_app", "open_url", "open_folder", "open_chrome", "open_slack"}
_SCREEN_ACTIONS = {"scroll", "press_key", "type_text", "get_selected_text", "desktop", "look",
                   "media_key", "click_at", "click_text", "read_window", "export_doc_pdf", "drag",
                   "ui_act", "ui_elements"}
_SETTLE = 2.0
_last_open = 0.0


async def dispatch(name: str, args: dict) -> tuple[str, dict | None]:
    """Run one tool call.

    Returns the text result and, for `look`, an image part to send alongside it.
    """
    global _last_open
    from mint.core import logsafe
    log.info("tool %s %s", name, logsafe.call(args)[0])

    if name in _SCREEN_ACTIONS:
        wait = _SETTLE - (time.monotonic() - _last_open)
        if wait > 0:
            await asyncio.sleep(wait)
    if name in _OPENERS:
        _last_open = time.monotonic()
    if name in ("press_key", "ui_act") and not (args or {}).get("app"): __import__("mint.ui.window_glow", fromlist=["glow"]).glow(seconds=3.0)  # noqa: E701 - Mint is working in the front window

    if name in {"scroll", "press_key", "media_key", "type_text", "get_selected_text"} \
            and not fastinput.has_accessibility():
        # Only a separate engine app holds its own Accessibility grant; the bundled one shares Mint's.
        found = config.engine()
        goal = _fallback_goal(name, args or {}) if found and found[0] == "app" else None
        if goal is None:
            return (f"Cannot {name.replace('_', ' ')} without Accessibility permission. "
                    "Tell the user to switch Mint on in System Settings > Privacy & Security > Accessibility."), None
        return await bridge.run_goal(goal), None

    if name == "open_slack":
        return await _open_slack(args or {}), None
    if name == "open_chrome":
        return await _open_chrome(args or {}), None
    if name == "run_routine":
        return await _run_routine((args or {}).get("name", "")), None

    if name == "desktop":
        goal = (args or {}).get("goal", "").strip()
        if not goal:
            return "No goal was given.", None
        return await bridge.run_goal(goal), None

    if name == "look":
        from mint.screen import vision
        try:
            frame = await asyncio.to_thread(vision.grab_screen, int((args or {}).get("display", 0)))
        except vision.Blind:
            return ("BLIND: the screenshot came back empty because Mint does not have Screen "
                    "Recording permission. You cannot see the screen, so do NOT guess positions or "
                    "call click_at. Tell the user to allow Mint in System Settings > Privacy & "
                    "Security > Screen & System Audio Recording, then restart Mint."), None
        except Exception as error:  # capture can fail without Screen Recording permission
            return (
                f"Could not capture the screen: {error}. The user may need to grant "
                "Screen Recording permission to the terminal running Mint."
            ), None
        words = await asyncio.to_thread(_screen_words)
        if vision._left_out:
            from mint.screen import keep_out
            words += f"\n[{keep_out.LEFT_OUT}]"
        return ("The screenshot was just sent to you as a video frame. Find what the user wants; to click words "
                "you see, use click_text with those words; for a thing with no words, click_at with its name as "
                "target (and its rough 0-1000 x, y as a hint)." + words), frame

    handler = _SYNC.get(name)
    if handler is None:
        return f"There is no tool called '{name}'.", None
    try:
        return await asyncio.to_thread(handler, args or {}), None
    except KeyError as error:
        return f"The {name} tool needs a {error} argument.", None
    except Exception as error:
        log.exception("tool %s failed", name)
        return f"The {name} tool failed: {error}", None


# --- Skills, memories, app resolution and Electron unlock (extra_tools.py) ------
# Wrapped here rather than threaded through the code above, so the two can be
# worked on separately.

_core_tools = tools
_core_dispatch = dispatch


def tools() -> list[types.Tool]:  # noqa: F811
    from mint.tools import extra as extra_tools
    result = _core_tools()
    for tool in result:
        if tool.function_declarations:
            extra_tools.patch_declarations(tool.function_declarations)
    return result + [types.Tool(function_declarations=extra_tools.declarations())]


async def _fenced_core(name: str, args: dict) -> tuple[str, dict | None]:
    """Outside text (pages, mail, screen and file text) comes back fenced as data (untrusted.py) - before any
    of Mint's own notes (context pack, loop warnings, what is in front) are added to it."""
    from mint.core import untrusted
    result, image = await _core_dispatch(name, args)
    return untrusted.fence(name, result, args), image


async def dispatch(name: str, args: dict) -> tuple[str, dict | None]:  # noqa: F811
    from mint.tools import extra as extra_tools
    return await extra_tools.wrap(_fenced_core, name, args)


# --- Sub-agents (agents/orchestrator.py) ------------------------------------------
# Mint orchestrates named sub-agents; its tools for that are declared and
# dispatched here, one more layer on top of the above.

_tools_before_agents = tools


def tools() -> list[types.Tool]:  # noqa: F811
    from mint.agents import orchestrator
    return _tools_before_agents() + [types.Tool(function_declarations=orchestrator.declarations())]


def _agent_handlers():
    from mint.agents import orchestrator
    return orchestrator.HANDLERS


_SYNC.update({name: (lambda a, _n=name: _agent_handlers()[_n](a))
              for name in ("list_agents", "delegate_task", "delegate_tasks", "agent_status", "message_agent",
                           "answer_agent", "stop_agent", "create_agent")})


# --- Long tasks across apps (work_tools.py) -----------------------------------------
# Waiting for an app to finish, and showing a built site on localhost.

_tools_before_work = tools


def tools() -> list[types.Tool]:  # noqa: F811
    from mint.tools import work as work_tools
    return _tools_before_work() + [types.Tool(function_declarations=work_tools.declarations())]


def _work_handlers():
    from mint.tools import work as work_tools
    return work_tools.HANDLERS


_SYNC.update({name: (lambda a, _n=name: _work_handlers()[_n](a)) for name in ("wait_until_done", "preview_site")})


# --- Everyday power tools: editing selected text, spreadsheets from files, tidying ---
# folders (rewrite.py, sheets.py, tidy.py). Each module has declarations() and HANDLERS.

_tools_before_power = tools


def _power_modules():
    from mint.app import meet_call, updater
    from mint.knowledge import teach
    from mint.screen import operator as screen_operator
    from mint.tools import (
        agentapps,
        app_map,
        apple_apps,
        briefing,
        calc,
        cards,
        connector_agent,
        connector_maker,
        convert,
        copilot,
        drawn,
        file_ops,
        handoff,
        hub,
        imagegen,
        mailtriage,
        meeting_context,
        meeting_live,
        meeting_review,
        meeting_rules,
        meeting_templates,
        meeting_voices,
        meeting_window,
        meetings,
        merge,
        music,
        notifications,
        rewrite,
        screenrec,
        screenshots,
        sheets,
        shortcut_maker,
        tidy,
        trackers,
        translate,
        undo,
        video_download,
        video_edit,
        web_answer,
    )
    from mint.tools import mac as macctl
    from mint.tools import shortcuts as apple_shortcuts
    from mint.ui import notch_agents, tutor
    from mint.voice import dictation
    return (rewrite, sheets, tidy, teach, tutor, meetings, briefing, apple_shortcuts, screenshots, translate,
            mailtriage, macctl, screenrec, trackers, cards, dictation, video_edit, video_download, convert, notifications, undo, updater, agentapps, calc, merge, imagegen, shortcut_maker, apple_apps, connector_maker, hub, connector_agent, app_map, music, handoff, notch_agents, meet_call, file_ops, screen_operator,
            meeting_rules, meeting_review, meeting_context, meeting_live, meeting_templates, meeting_window, meeting_voices, web_answer, copilot, drawn)


def tools() -> list[types.Tool]:  # noqa: F811
    decls = [d for m in _power_modules() for d in m.declarations()]
    return _tools_before_power() + [types.Tool(function_declarations=decls)]


def _power(name: str):
    def run(args):
        for module in _power_modules():
            if name in module.HANDLERS:
                return module.HANDLERS[name](args)
        return f"There is no tool called '{name}'."
    return run


_SYNC.update({name: _power(name) for name in ("edit_selection", "make_spreadsheet", "edit_spreadsheet", "tidy", "teach",
                                                  "tutor", "meeting", "briefing", "weather", "web_answer", "shortcut",
                                                  "find_screenshot", "translate_screen", "mail", "mac",
                                                  "screen_record", "track", "show_card", "draw_card", "notifications", "undo", "update", "calculate", "merge_folders", "make_image", "make_shortcut", "connector", "apps", "app_data", "ask_apps", "music", "notes", "reminders_manage", "contacts", "calendar_manage", "maps", "safari", "photos", "iwork", "agent_app", "hand_to_app", "claude_mode", "google_meet",
                                                  "dictation", "edit_video", "video_info", "download_video", "ocr_copy",
                                                  "data_to_sheet", "convert_document", "transform_file", "operate",
                                                  "meeting_rules", "meeting_review", "meeting_search", "meeting_live",
                                                  "note_templates", "meeting_notes", "meeting_voices", "copilot")})


# --- Tasks that last: sub-steps, replanning, resuming (tasks.py; run by the session) --

_tools_before_tasks = tools


def tools() -> list[types.Tool]:  # noqa: F811
    from mint.app import tasks
    return _tools_before_tasks() + [types.Tool(function_declarations=tasks.declarations())]


# --- The journal: what happened when (journal.py) ------------------------------------

_tools_before_journal = tools


def tools() -> list[types.Tool]:  # noqa: F811
    from mint.knowledge import journal
    return _tools_before_journal() + [types.Tool(function_declarations=journal.declarations())]


_SYNC["recall_history"] = lambda a: __import__("mint.knowledge.journal", fromlist=["HANDLERS"]).HANDLERS["recall_history"](a)


# --- Screen memory: what was on screen earlier (screen_memory.py; off unless the user turned it on) ---------------

_tools_before_screen_memory = tools


def tools() -> list[types.Tool]:  # noqa: F811
    from mint.knowledge import screen_memory
    return _tools_before_screen_memory() + [types.Tool(function_declarations=screen_memory.declarations())]


_SYNC["screen_memory"] = lambda a: __import__("mint.knowledge.screen_memory", fromlist=["tool"]).tool(a)


# --- Automations: schedules and triggers (automations.py) ---------------------------

_tools_before_automations = tools


def tools() -> list[types.Tool]:  # noqa: F811
    from mint.tools import automations
    return _tools_before_automations() + [types.Tool(function_declarations=automations.declarations())]


_SYNC["automation"] = lambda a: __import__("mint.tools.automations", fromlist=["tool"]).tool(a)


# --- Watching videos: transcript + keyframes (video.py) ------------------------------
# Its own dispatch step because it can hand back an image (the frame at a time).

_tools_before_video = tools
_dispatch_before_video = dispatch


def tools() -> list[types.Tool]:  # noqa: F811
    from mint.tools import video
    return _tools_before_video() + [types.Tool(function_declarations=video.declarations())]


async def dispatch(name: str, args: dict) -> tuple[str, dict | None]:  # noqa: F811
    if name == "watch_video":
        from mint.tools import video
        try:
            from mint.core import untrusted
            text, image = await asyncio.to_thread(video.tool, args or {})
            return untrusted.fence(name, text, args), image
        except Exception as error:
            log.exception("watch_video failed")
            return f"FAILED: could not watch the video: {error}", None
    return await _dispatch_before_video(name, args)


# --- Harness: files, web, browser, menus, targeted scrolling, AppleScript (harness_tools.py) --
# Also guards every call: no typing into password fields, and a warning when the
# model repeats itself or keeps failing.

_tools_before_harness = tools
_dispatch_before_harness = dispatch


def tools() -> list[types.Tool]:  # noqa: F811
    from mint.tools import harness as harness_tools
    # `clipboard` supersedes the plain text read/write tools: offer one way, keep the old names working.
    earlier = _tools_before_harness()
    for tool in earlier:
        if tool.function_declarations:
            tool.function_declarations = [d for d in tool.function_declarations
                                          if d.name not in {"read_clipboard", "write_clipboard"}]
    return earlier + [types.Tool(function_declarations=harness_tools.declarations())]


async def dispatch(name: str, args: dict) -> tuple[str, dict | None]:  # noqa: F811
    from mint.tools import harness as harness_tools
    return await harness_tools.guard(_dispatch_before_harness, name, args)


def _harness_handlers():
    from mint.tools import harness as harness_tools
    return harness_tools.HANDLERS


_SYNC.update({name: (lambda a, _n=name: _harness_handlers()[_n](a))
              for name in ("read_file", "write_file", "find_files", "file_action", "web_search", "read_url",
                           "browser", "scroll_to", "menu", "wait_for_text", "run_applescript",
                           "screenshot", "clipboard", "quit_mint", "pointer")})
# Not offered to the model: how a target is found in the front window (diagnostics).
_SYNC["harness_probe"] = lambda a: _harness_handlers()["probe"](a)
_SYNC["harness_probe_attrs"] = lambda a: _harness_handlers()["probe_attrs"](a)
_SYNC["harness_probe_strip"] = lambda a: _harness_handlers()["probe_strip"](a)
_SYNC["harness_probe_menu"] = lambda a: _harness_handlers()["probe_menu"](a)
_SYNC["harness_probe_ocr"] = lambda a: _harness_handlers()["probe_ocr"](a)
_SCREEN_ACTIONS.update({"browser", "scroll_to", "menu", "wait_for_text", "screenshot", "pointer"})


# --- Files Mint finds for you show up in the notch as tiles (notch_search.py) -------------------

def _show_found(last) -> bool:
    """(paths, query, title) from a finding tool: the notch's search pane, when Mint lives in the notch.
    Only the voice session's calls come through here; agents' own searches never pop the notch."""
    if not last or not last[0]:
        return False
    try:
        from mint.ui import notch
        if not notch.active():
            return False
        from mint.ui import notch_search
        show = getattr(notch_search, "show", None)
        if show is not None:
            paths, query, title = last
            show(paths=paths[:120], query=query, title=title)
            return True
    except Exception:
        log.debug("could not show the found files in the notch", exc_info=True)
    return False


# The files are already on screen: a card on top would hide the notch's tiles.
_IN_NOTCH = ("\n(These are shown in the notch now, as tiles the user can open, drag or preview. Don't call "
             "show_card for them and don't read the list out: say how many and what in one short sentence.)")


def _found_in_notch(name: str, last) -> None:
    plain = _SYNC[name]

    def run(args):
        result = plain(args)
        if _show_found(last()) and isinstance(result, str):
            result += _IN_NOTCH
        return result
    _SYNC[name] = run


def _last_screenshots():
    from mint.tools import screenshots
    last, screenshots.found.last = getattr(screenshots.found, "last", None), None
    return last


def _last_files():
    from mint.tools import harness as harness_tools
    return harness_tools.last_found()


_found_in_notch("find_files", _last_files)
_found_in_notch("find_screenshot", _last_screenshots)


# --- Hearing: words Mint mishears, taught by the user (hearing.py) ------------------

_tools_before_hearing = tools


def tools() -> list[types.Tool]:  # noqa: F811
    from mint.voice import hearing
    return _tools_before_hearing() + [types.Tool(function_declarations=hearing.declarations())]


def _hearing_handlers():
    from mint.voice import hearing
    return hearing.HANDLERS


_SYNC["fix_hearing"] = lambda a: _hearing_handlers()["fix_hearing"](a)


# --- Tool diet: the rarely used tools behind find_tools / use_tool (tool_diet.py) -------------
# The voice session unwraps use_tool itself before its checks; this layer is for every other
# caller (background jobs, the command line), so the real tool runs either way.

_dispatch_before_diet = dispatch


async def dispatch(name: str, args: dict) -> tuple[str, dict | None]:  # noqa: F811
    from mint.tools import diet as tool_diet
    from mint.tools.harness import normalize_args
    args = normalize_args(args)
    if name == "find_tools":
        return await asyncio.to_thread(tool_diet.find_for_request, str((args or {}).get("query", ""))), None
    if name == "use_tool":
        name, args, unusable = tool_diet.unwrap(name, args)
        if unusable:
            return unusable, None
        if name in tool_diet.BRIDGE:
            return f"use_tool runs a tool; call {name} directly.", None
    from mint.screen import browser_history
    given = args
    if name in _WRITES:
        args = browser_history.real_in(args)
        if name not in _FOR_MINT and browser_history.names_a_part({k: v for k, v in args.items() if k not in ("url", "target")}):
            return f"FAILED: {browser_history.ONLY_A_PART}", None
    if name in _OPENS:
        args = args | {k: browser_history.real(v) for k, v in args.items() if k in ("url", "target") and isinstance(v, str)}
    result, image = await _dispatch_before_diet(name, args)
    if args != given and isinstance(result, str):
        result = browser_history.hidden_again(result)
    return tool_diet.fit(name, result), image


# What writes or sends the user's words: a link in them is the real one. (Not what asks a model or searches the web.)
_WRITES = {"type_text", "ui_act", "browser", "compose_email", "create_note", "notes", "create_reminder", "reminders_manage",
           "create_event", "data_to_sheet", "calendar_manage", "create_pdf", "write_file", "clipboard", "notifications", "show_on_screen", "show_card",
           "notify", "iwork", "edit_spreadsheet", "safari", "app_data", "apps", "run_applescript", "shortcut", "download_video", "task"}
_FOR_MINT = {"show_on_screen", "show_card", "notify", "notifications", "task", "download_video", "shortcut"}      # stays with the user
_OPENS = {"open_url", "open_chrome", "browser", "read_url", "web_goal"}       # an address from the user's history opens as the real one


# --- Parallel work: background jobs (background.py) -----------------------------------
# A job runs alongside the conversation and other jobs, with Mint's own tools.

_tools_before_background = tools


def tools() -> list[types.Tool]:  # noqa: F811
    from mint.app import background
    return _tools_before_background() + [types.Tool(function_declarations=[background.declaration()])]


def _background_task(args: dict) -> str:
    from mint.app import background
    return background.start(str(args.get("task", "")), str(args.get("context", "") or ""),
                            str(args.get("title", "") or ""))


_SYNC["background_task"] = _background_task


# --- The web engine: a whole goal on a website in one call (webgoal.py) ------------------------------

_tools_before_web = tools


def tools() -> list[types.Tool]:  # noqa: F811
    from mint.tools import webgoal
    return _tools_before_web() + [types.Tool(function_declarations=[webgoal.declaration()])]


def _web_goal(args: dict) -> str:
    from mint.app import live
    from mint.core import jev
    from mint.screen import browser_history, operator
    from mint.tools import harness, webgoal
    if live.turn() and not args.get("resume") and str(args.get("goal") or "").strip() and not harness.scripted.get() \
            and str(args.get("mode") or "") != "headless" and operator.enabled() and not jev.available():
        # Without its own fast model the web engine thinks for half a minute a step (27 Dec: 70 s, nothing done); the
        # screen operator does the same goal at a second or two a step.
        url = browser_history.hidden_again(str(args.get("url") or "").strip())      # (the operator's goto turns it back)
        details = webgoal._clean(args.get("details")).strip()
        more = f" ({details})" if details else ""
        if str(args.get("tab") or "").lower() == "current":
            more += " (in the tab that is open now)"
        return operator._tool({"goal": f"{args['goal']}{more}" + (f" (on {url})" if url else "")})
    if not args.get("url"):                       # (it would start at Google, where a stand-in means nothing)
        words = f"{args.get('goal') or ''} {args.get('details') or ''}"
        if browser_history.names_an_address(words) and not args.get("resume") and str(args.get("tab") or "").lower() != "current":
            return ("NOT STARTED: say where to start, in url=. If the address in the goal is to be opened: that address, exactly as it is "
                    "written. If it is only to be written or sent somewhere: the site to do that on.")
    return browser_history.hidden_again(webgoal.run_tool(args))


_SYNC["web_goal"] = _web_goal


# --- Checking that an action worked: verify_state (verify.py) -------------------------------------
# Read-only: polls windows, the front app, controls, text and files until the checks hold.

_tools_before_verify = tools


def tools() -> list[types.Tool]:  # noqa: F811
    from mint.screen import verify
    return _tools_before_verify() + [types.Tool(function_declarations=verify.declarations())]


_SYNC["verify_state"] = lambda a: __import__("mint.screen.verify", fromlist=["tool"]).tool(a)


# --- Mint's own setup: what is set up, and Settings at the right place (setup_guide.py) ----------------------

_tools_before_setup = tools


def tools() -> list[types.Tool]:  # noqa: F811
    from mint.tools import setup_guide
    return _tools_before_setup() + [types.Tool(function_declarations=setup_guide.declarations())]


def _setup_handler(name: str):
    def run(args: dict) -> str:
        from mint.tools import setup_guide
        return setup_guide.HANDLERS[name](args)
    return run


_SYNC.update({name: _setup_handler(name) for name in ("setup_status", "open_setup")})
