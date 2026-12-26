# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The Copilot profile: who "you" are on a call, so Copilot knows who is being asked and what to expect.

Asked once, in a small setup window (`mint.ui.copilot_setup`), the first time Copilot is turned on (the call pill, the
voice tool or the Settings switch), and editable any time from Settings > Mint apps > Meetings > Copilot profile. Saved in the
`copilot_profile` pref. Everything here is pure (no window, no clock, no network) so it is tested directly:

* `normalize` / `load` / `save`  - the stored shape
* `names`                         - the words that mean "you" (name, nicknames) for question detection
* `profile_text`                  - the line the answer prompt gets ("Alex Rivera, product manager at Acme ...")
* `tips`                          - two or three short "what to expect" lines from the meeting title, people and profile
* `needs_setup` / `gate`          - the first-time flow: set up first, then start
"""

from __future__ import annotations

import contextlib
import os
import re
import subprocess
import sys

HELP_CHOICES = (
    ("answers", "Suggest answers to questions people ask me"),
    ("facts", "Quick facts from my apps (tickets, messages, documents)"),
    ("recap", "Reminders of what was said earlier on the call"),
)
HELP_KEYS = tuple(k for k, _ in HELP_CHOICES)
LIMITS = {"name": 80, "nicknames": 120, "role": 100, "company": 100, "work": 600}
SETUP_MODULE = "mint.ui.copilot_setup"


def _line(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def normalize(data) -> dict:
    """Any stored / typed value -> the profile shape. `nicknames` is a comma separated string, `help` a list of keys (all
    three when it was never chosen), `done` whether the setup was finished."""
    data = data if isinstance(data, dict) else {}
    nick = data.get("nicknames") or ""
    if isinstance(nick, (list, tuple)):
        nick = ", ".join(str(n) for n in nick)
    chosen = data.get("help")
    if not isinstance(chosen, (list, tuple)):
        chosen = list(HELP_KEYS)
    return {"name": _line(data.get("name"), LIMITS["name"]), "nicknames": _line(nick, LIMITS["nicknames"]),
            "role": _line(data.get("role"), LIMITS["role"]), "company": _line(data.get("company"), LIMITS["company"]),
            "work": _line(data.get("work"), LIMITS["work"]),
            "help": [k for k in HELP_KEYS if k in chosen], "done": bool(data.get("done"))}


def load() -> dict:
    from mint.core import prefs
    return normalize(prefs.get("copilot_profile"))


def save(data: dict) -> dict:
    """Store the profile as finished. The name also goes to Settings > You when that is still empty."""
    from mint.core import prefs
    profile = normalize({**normalize(data), "done": True})
    prefs.check_file()           # this process may be long open: re-read the file first, or its old copy overwrites changes
    prefs.set("copilot_profile", profile)
    if profile["name"] and not str(prefs.get("user_name") or "").strip():
        prefs.set("user_name", profile["name"])
    return profile


def needs_setup(profile: dict | None = None) -> bool:
    return not normalize(profile if profile is not None else load())["done"]


def wants(profile: dict, key: str) -> bool:
    return key in normalize(profile)["help"]


def display_name(profile: dict, user_name: str = "") -> str:
    return normalize(profile)["name"] or str(user_name or "").strip()


def names(profile: dict, user_name: str = "", extra=()) -> list[str]:
    """The words that mean "you": the profile's name and nicknames, Settings > You, and the older `copilot_names` pref."""
    from mint.tools import copilot
    p = normalize(profile)
    found: list[str] = []
    for source in (copilot.user_names(p["name"], p["nicknames"]), copilot.user_names(user_name, extra)):
        for n in source:
            if n not in found:
                found.append(n)
    return found


def profile_text(profile: dict, about: str = "") -> str:
    """One short paragraph for the answer prompt: role and company, what they work on, and the free "about me" text."""
    p = normalize(profile)
    who = p["name"]
    job = p["role"] + (f" at {p['company']}" if p["role"] and p["company"] else p["company"])
    parts = []
    if who or job:
        parts.append(", ".join(x for x in (who, job) if x) + ".")
    if p["work"]:
        parts.append(f"Works on: {p['work']}.".replace("..", "."))
    if about and _line(about, 300) not in " ".join(parts):
        parts.append(_line(about, 300))
    return " ".join(parts) or "(nothing given)"


# --- tips --------------------------------------------------------------------------------------------------------------

_KINDS = (
    (r"interview|candidate|hiring|screen(?:ing)?|recruit", "interview",
     ["Expect \"tell me about yourself\", a time you handled a conflict, and why this role. Keep each answer under a minute.",
      "Have one or two numbers ready for what you achieved; ask about the team and next steps at the end."]),
    (r"stand-?up|daily|sync\b|scrum", "standup",
     ["Expect \"what did you do, what is next, anything blocked?\". Lead with what is done and what is blocked.",
      "Know the status of your open tickets before it is your turn."]),
    (r"\b1[:\-/ ]?1\b|one[- ]on[- ]one|catch[- ]?up|check[- ]?in", "one_on_one",
     ["Expect questions about progress, blockers and priorities. Name one win and one thing you need help with.",
      "Have a question ready about feedback or growth."]),
    (r"demo|pitch|sales|customer|prospect|discovery|onboarding|renewal|qbr", "customer",
     ["Expect questions on price, timeline, integrations and security. Say \"let me confirm\" rather than guess a number.",
      "Ask what success looks like for them before you answer feature questions."]),
    (r"retro|post-?mortem|incident|review", "review",
     ["Expect \"what went wrong, why, and what changes?\". Keep to facts and dates; offer one concrete fix."]),
    (r"plan(?:ning)?|roadmap|kick-?off|priorit|sprint|okr|budget|forecast", "planning",
     ["Expect questions on dates, scope and owners. Know what you can commit to and what depends on others.",
      "If asked for a date you are unsure of, give a range and say what it depends on."]),
    (r"invest|board|fundrais|all[- ]hands|town ?hall|exec", "leadership",
     ["Expect numbers: growth, runway, risks. Lead with the answer, then the reason.",
      "It is fine to say \"I will follow up with the exact figure\"."]),
)


def meeting_kind(title: str) -> str:
    low = str(title or "").lower()
    for pattern, kind, _t in _KINDS:
        if re.search(pattern, low):
            return kind
    return ""


def tips(profile: dict, title: str = "", attendees=(), limit: int = 3) -> list[str]:
    """Two or three short tips on what to expect: from the kind of meeting (the title), who is on it and the profile. Fixed
    rules, no model call: free, instant, the same every time."""
    p = normalize(profile)
    out: list[str] = []
    low = str(title or "").lower()
    for pattern, _kind, texts in _KINDS:
        if re.search(pattern, low):
            out.extend(texts)
            break
    people = [str(a).strip() for a in attendees or () if str(a or "").strip()]
    if people and len(out) < limit:
        shown = ", ".join(people[:3]) + (f" and {len(people) - 3} more" if len(people) > 3 else "")
        out.append(f"With {shown}: they will ask you directly, so have your main points ready.")
    if p["role"] and len(out) < limit:
        what = f" on {p['work'].split('.')[0][:60]}" if p["work"] else ""
        out.append(f"As {p['role']}{what}, expect questions on status, risks and what is next.")
    if not out:
        out = ["Expect a question or two about your own work: status, blockers, what is next.",
               "If you are not sure of a fact, say you will check and follow up."]
    if wants(p, "facts") and len(out) < limit:
        out.append("Questions that need facts from your apps get a quick lookup; the card says where it came from.")
    return [_line(t, 200) for t in out[:limit]]


# --- the first-time flow ----------------------------------------------------------------------------------------------

def spawn_setup() -> bool:
    """Open the setup window (its own small process: any caller, any thread). It stays single: asking again while it is
    open only brings it to the front. True when it was launched."""
    try:
        from mint.core import config
        env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONPATH=os.pathsep.join(p for p in sys.path if p))
        subprocess.Popen([sys.executable, "-m", SETUP_MODULE], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, env=env, cwd=str(config.PROJECT_ROOT), start_new_session=True)
        return True
    except Exception:
        return False


def ask_once(profile: dict | None = None, asked: bool | None = None, mark=None, spawn=None) -> bool:
    """Without a finished profile, open the setup window once (a user who closes it is not asked again at every start;
    Settings > Edit Copilot profile... is always there). Never blocks anything: Copilot runs with what is known (your name
    from Settings > You) and reads the profile when it is saved. -> True when the window was opened."""
    if not needs_setup(profile):
        return False
    if asked is None:
        from mint.core import prefs
        asked = bool(prefs.get("copilot_setup_asked"))
    if asked:
        return False
    if not (spawn or spawn_setup)():
        return False
    if mark is not None:
        mark()
    else:
        with contextlib.suppress(Exception):
            from mint.core import prefs
            prefs.set("copilot_setup_asked", True)
    return True


def gate(start, spawn=None, profile: dict | None = None, asked: bool | None = None, mark=None, ok=None) -> str:
    """Turn Copilot on at once, and the first time also open the setup window (non-blocking). -> text for the user."""
    text = start()
    if (ok() if ok is not None else True) and ask_once(profile, asked, mark, spawn):
        text += " A short setup window opened to tell it who you are; Copilot picks it up when you save."
    return text
