# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Personal customisation: custom.json, next to the mint package.

Edits apply without restarting: the file is re-read whenever it changes. The
session prompt (who you are, your accounts, your routines) is rebuilt on each
reconnect; aliases and routines are looked up live on every call.

    {
      "about_me": "I'm Alex, a developer at Acme. Keep answers short.",
      "accounts":        {"work": "alex@example.com"},
      "slack_workspaces": {"work": "Acme"},
      "aliases":         {"on call": "on-call"},
      "chrome_profiles": {"alex@example.com": "Profile 2"},
      "routines": {
        "start work": {
          "description": "Work Gmail and the on-call channel",
          "steps": [
            {"tool": "open_chrome", "account": "work", "url": "mail.google.com"},
            {"tool": "open_slack", "workspace": "work", "channel": "on-call"}
          ]
        }
      }
    }
"""

from __future__ import annotations

import json
import logging
import re
import sys
from pathlib import Path

from mint.core import config

log = logging.getLogger("mint.core.custom")

PATH = config.PROJECT_ROOT / "custom.json"
_cache: dict = {}
_mtime: float = -1.0
_problem = ""          # why the file as it is now can't be read, in plain words ("" = fine)
_said = ""             # the problem already told to the user

# A comma before } or ] - the commonest slip in a file edited by hand (6-22 Dec: 84 launches ran without it).
# Strings are matched first, so commas inside them stay.
_TRAILING = re.compile(r'("(?:\\.|[^"\\])*")|,(?=\s*[}\]])')


def _parse(text: str) -> dict:
    try:
        found = json.loads(text)
    except json.JSONDecodeError as error:
        try:
            found = json.loads(_TRAILING.sub(lambda m: m.group(1) or "", text))
        except json.JSONDecodeError:
            raise error from None
    if not isinstance(found, dict):
        raise ValueError("not a set of named settings")
    return found


def get() -> dict:
    """The current custom.json, re-read if it has changed. {} if absent or invalid."""
    global _cache, _mtime, _problem, _said
    try:
        mtime = PATH.stat().st_mtime
    except FileNotFoundError:
        _cache, _mtime, _problem = {}, -1.0, ""
        return _cache
    if mtime != _mtime:
        try:
            _cache = _parse(PATH.read_text(encoding="utf-8-sig"))
            _problem = _said = ""
        except (OSError, ValueError) as error:
            # Keep the last good version rather than silently dropping everything. The file is never rewritten.
            print(f"  [custom.json can't be read, keeping the previous version: {error}]",
                  file=sys.stderr, flush=True)
            line = getattr(error, "lineno", 0)
            _problem = ("Mint can't read your custom.json file" + (f" (look near line {line})" if line else "")
                        + ", so changes in it are not being used. Fix it and save; Mint has not changed it.")
        _mtime = mtime
    return _cache


def unsaid_problem() -> str:
    """What to tell the user about an unreadable file: each problem once, "" otherwise."""
    global _said
    get()
    if not _problem or _problem == _said:
        return ""
    _said = _problem
    return _problem


def alias(text: str) -> str:
    """The user's own word for something, translated. Unchanged if not an alias."""
    wanted = " ".join(text.lower().split())
    for key, value in get().get("aliases", {}).items():
        if " ".join(key.lower().split()) == wanted:
            return value
    return text


def routines() -> dict[str, dict]:
    return {name: (spec if isinstance(spec, dict) else {"steps": spec})
            for name, spec in get().get("routines", {}).items()}


PERSONALITY_LIMIT = 100


def prompt_addendum() -> str:
    """What Gemini should know about this particular user."""
    from mint.core import prefs
    settings = get()
    parts = []
    if user := str(prefs.get("user_name") or "").strip():
        parts.append(f"The user's name is {user}; use it now and then, naturally.")
    if personality := " ".join(str(prefs.get("personality") or "").split())[:PERSONALITY_LIMIT]:
        # Tone and nature only: every rule above (tools, safety, short replies,
        # language, goodbyes) still applies.
        parts.append(f"Your personality, chosen by the user: {personality}. Let it show in how you speak and "
                     "react - wording, humour, attitude - while you still do what is asked, follow every rule "
                     "above, and keep replies as short as before.")
    from mint.tools.diet import clip
    for about in (str(prefs.get("about_me") or "").strip(), settings.get("about_me")):
        if about:
            parts.append(f"About the user: {clip(str(about), 400, 'recall has more')}")
    # Each list is capped: the tools resolve the user's names themselves (jev.resolve), so the prompt only needs
    # the gist (9 Oct: the fixed prompt stays small however much is set up).
    if accounts := settings.get("accounts"):
        parts.append(clip("The user's accounts, by the names they use: " +
                          "; ".join(f"'{k}' = {v}" for k, v in accounts.items()) +
                          ". Pass the name or the address to open_chrome as `account`.", 300))
    if workspaces := settings.get("slack_workspaces"):
        parts.append(clip("Slack workspaces by the user's names: " +
                          "; ".join(f"'{k}' = {v}" for k, v in workspaces.items()) + ".", 250))
    if aliases := settings.get("aliases"):
        parts.append(clip("The user's own words: " +
                          "; ".join(f"'{k}' means {v}" for k, v in aliases.items()) + ".", 250))
    if found := routines():
        parts.append(clip("Routines (use_tool run_routine when the user asks for one by name or clearly means "
                          "it): " + "; ".join(f"'{n}'" + (f" - {s['description']}" if s.get("description") else "")
                                             for n, s in found.items()) + ".", 300))
    if extra := settings.get("instructions"):
        parts.append(f"The user's standing instructions: {clip(str(extra), 500)}")
    try:
        from mint.tools import extra as extra_tools
        parts.append(extra_tools.prompt_text())      # skills, memories, reachable apps
    except Exception as error:
        print(f"  [skills/memories unavailable: {error}]", file=sys.stderr, flush=True)
    try:
        from mint.agents import orchestrator
        from mint.tools import diet as tool_diet
        if not tool_diet.enabled():                  # with the diet on, find_tools serves the roster and rules
            parts += [orchestrator.prompt_text(), orchestrator.PROMPT]
    except Exception:
        pass
    return "\n".join(parts)
