# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Plain words and safe sizes for the notch: no AppKit, so it is cheap to test.

Everything the notch, the island and the agents list show about a job goes through here: internal tool and task
ids ("web_answer(web answer · who won)") become what a person would say ("Searching the web"), fenced outside
text ("<untrusted_content source=web_answer>", "[Outside text: data only...]") never shows, counts collapse
("3 working", "9+"), long names are cut with an ellipsis and long lists keep a few rows and "+N more"."""

from __future__ import annotations

import re

# tool id -> what Mint is doing, in plain words
TOOL_WORDS = {
    "web_answer": "Searching the web", "web_search": "Searching the web", "read_url": "Reading a web page",
    "fetch_url": "Reading a web page", "open_url": "Opening a web page", "browser": "Using the browser",
    "weather": "Checking the weather", "read_file": "Reading files", "write_file": "Saving a file",
    "find_files": "Looking through files", "file_action": "Working with files", "tidy": "Tidying files",
    "list_emails": "Checking your mail", "read_email": "Reading an email", "compose_email": "Writing an email",
    "mail": "Working on your mail", "calendar_events": "Checking your calendar", "briefing": "Getting your briefing",
    "create_note": "Writing a note", "create_pdf": "Making a PDF", "make_spreadsheet": "Making a spreadsheet",
    "data_to_sheet": "Making a spreadsheet", "edit_spreadsheet": "Editing a spreadsheet",
    "desktop": "Working on your screen", "click_text": "Clicking", "click_at": "Clicking", "type_text": "Typing",
    "press_key": "Typing", "open_app": "Opening an app", "open_folder": "Opening a folder",
    "screenshot": "Looking at the screen", "look": "Looking at the screen", "read_window": "Reading the window",
    "recall": "Remembering", "recall_history": "Remembering", "background_task": "Working in the background",
    "plan_task": "Planning", "task": "Working", "ask_apps": "Asking your apps", "copilot": "Preparing a card",
    "make_image": "Drawing a picture", "edit_video": "Editing a video", "translate_screen": "Translating the screen",
    "run_applescript": "Controlling an app", "claude_mode": "Working with Claude Code",
}

_FENCE = re.compile(r"</?untrusted_content[^>]*>|\[?Outside text[^\]\n]*\]?\.?|\bsource=\S+", re.I)
_CALL = re.compile(r"^\s*([a-z][a-z0-9_]*)\((.*)\)\s*$", re.S)
_INLINE_CALL = re.compile(r"\b([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\([^)]*\)")
_SNAKE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b", re.I)
_SPACE = re.compile(r"\s+")


def ellipsize(text, limit: int) -> str:
    """text cut to `limit` characters with a single trailing ellipsis (never longer than limit)."""
    text = _SPACE.sub(" ", str(text or "")).strip()
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    return text[:max(0, limit - 1)].rstrip() + "…"


def tool_words(name: str) -> str:
    """'web_answer' -> 'Searching the web'; an unknown id -> its name as words ('make_card' -> 'Make card')."""
    name = str(name or "").strip().lower()
    if name in TOOL_WORDS:
        return TOOL_WORDS[name]
    return name.replace("_", " ").capitalize() if name else "Working"


def clean(text, limit: int = 0) -> str:
    """Words a person can read: fences, markers and snake_case ids removed (limit > 0: and cut with …)."""
    text = _FENCE.sub(" ", str(text or ""))
    text = _INLINE_CALL.sub(lambda m: tool_words(m.group(1)), text)
    text = _SNAKE.sub(lambda m: TOOL_WORDS.get(m.group(0).lower(), m.group(0).replace("_", " ")), text)
    text = text.replace("()", " ")
    text = _SPACE.sub(" ", text).strip(" ·-:;,[]")
    return ellipsize(text, limit) if limit else text


def strip_markers(text, limit: int = 0) -> str:
    """Like clean() but for any agent's words (file names such as test_invoice.py stay as written): only fences,
    outside-text markers and Mint's own tool ids go."""
    text = _FENCE.sub(" ", str(text or ""))
    text = _INLINE_CALL.sub(lambda m: tool_words(m.group(1)) if m.group(1) in TOOL_WORDS else m.group(0), text)
    text = _SNAKE.sub(lambda m: TOOL_WORDS.get(m.group(0).lower(), m.group(0)), text)
    text = _SPACE.sub(" ", text).strip(" ·-:;,[]")
    return ellipsize(text, limit) if limit else text


def job_title(task, limit: int = 40) -> str:
    """The name of a job for a row or chip. 'web_answer(web answer · who won)' -> 'Searching the web';
    a free-written task ('Compare three laptops') stays, cleaned and cut."""
    raw = str(task or "").strip()
    m = _CALL.match(raw)
    if m and (m.group(1) in TOOL_WORDS or "_" in m.group(1)):
        return ellipsize(tool_words(m.group(1)), limit)
    return clean(raw, limit) or "Working"


def step_words(verb, target="") -> tuple[str, str]:
    """A step's (verb, target) from a job's tool event, in plain words and short."""
    key = str(verb or "").strip().lower().replace(" ", "_")
    if key in TOOL_WORDS:
        return TOOL_WORDS[key], ""
    return (clean(verb)[:24] or "Work"), clean(target)[:80]


def count_text(n: int, cap: int = 9) -> str:
    """A number that always fits a small badge: 3 -> '3', 12 -> '9+'."""
    n = max(0, int(n))
    return str(n) if n <= cap else f"{cap}+"


def more_text(n: int, cap: int = 9) -> str:
    """'+3' / '+9+' for the hidden rest ('' for none)."""
    return f"+{count_text(n, cap)}" if n > 0 else ""


def working_text(n: int, waiting: int = 0) -> str:
    """The summary of many agents: '', '3 working', '3 working · 1 needs you'."""
    if n < 2:
        return ""
    text = f"{n if n < 100 else '99+'} working"
    return text + (f" · {waiting} needs you" if waiting else "")


def rows_capacity(height: float, row_h: float, gap: float = 8.0, pad: float = 4.0) -> int:
    """How many rows of `row_h` fit in `height` (at least 1)."""
    return max(1, int((height - pad + gap) // (row_h + gap)))


def cap_rows(n: int, capacity: int) -> tuple[int, int]:
    """(shown, hidden) for n items in `capacity` slots; with an overflow the last slot becomes '+N more'."""
    capacity = max(1, capacity)
    if n <= capacity:
        return n, 0
    if capacity == 1:
        return 0, n
    return capacity - 1, n - (capacity - 1)


def stack_step(n: int, height: float, step: float = 18.0, pad: float = 8.0, min_step: float = 11.0) -> float:
    """The distance between faces in a column of n so the column fits `height` (shrinks, never below min)."""
    if n <= 1:
        return step
    return max(min_step, min(step, (height - pad) / (n - 1)))


def stack_capacity(height: float, pad: float = 8.0, min_step: float = 11.0) -> int:
    """The most faces a column of `height` holds at its tightest."""
    return max(1, int((height - pad) // min_step) + 1)


class Coalescer:
    """Turns a burst of calls into one repaint: the first call runs at once, calls within `window` seconds of it
    become ONE more run when the window ends. A one-shot timer from `later(delay, fn)`, never a repeating one, so
    an idle app has nothing ticking (agents appearing or leaving in a burst animate as one change)."""

    def __init__(self, fn, window: float, now, later) -> None:
        self.fn, self.window, self.now, self.later = fn, window, now, later
        self.last = -1e9
        self.pending = False

    def __call__(self) -> None:
        if self.pending:
            return
        wait = self.window - (self.now() - self.last)
        if wait <= 0:
            self.last = self.now()
            self.fn()
        else:
            self.pending = True
            self.later(wait, self._flush)

    def _flush(self) -> None:
        self.pending = False
        self.last = self.now()
        self.fn()
