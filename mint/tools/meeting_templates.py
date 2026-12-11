# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Note templates: the shape of the notes Mint writes for a meeting.

A template is a context line (what kind of meeting this is) plus ordered sections, each with one line telling the
model what goes there. Built in: general, standup, one_on_one, sales_call, interview. Your own live as Markdown
files in <Application Support>/Mint/note-templates/*.md - edit them by hand, like skills:

    ---
    name: Weekly review
    when: weekly review, retro, team retrospective
    ---
    ## Wins
    what went well, with who did it
    ## To improve
    what to change next time
    ## Action items
    owner, task, due day

`pick(meta, transcript_head)` chooses a template from the title / calendar event words first (cheap, no model),
then the first minutes of talk. `prompt_for(id)` is the section list for the notes prompt; `build_prompt(...)` is the
whole prompt. The model answers with the token NOTHING_TO_SUMMARIZE when there was no substance (`is_nothing`).

Tool: note_templates (list, show, set_default, create).
"""

from __future__ import annotations

import logging
import os
import re
import unicodedata
from pathlib import Path

log = logging.getLogger("mint.tools.meeting_templates")

NOTHING = "NOTHING_TO_SUMMARIZE"
DEFAULT_PREF = "meeting_template"          # "auto" (default) or a template id
ACTION_FORMAT = "- [ ] **<owner>** - <task> (due YYYY-MM-DD if said) [m:ss]"

# What every template obeys.
RULES = f"""Rules:
- Only what the transcript supports. Never invent an owner, a date, a number or a name: use "Unassigned" when no
  owner is clear and leave the due date out when none was said.
- Action items are written exactly as: {ACTION_FORMAT}
  ("You" when the user took it on; a name only when the transcript gives it; a due date only when one was said,
  as YYYY-MM-DD). "None recorded." when there are none.
- Add [m:ss] times to decisions, action items and key points.
- If the talk has no substance (greetings, silence, mic checks, filler, a few words), answer with exactly
  {NOTHING} and nothing else."""

_ACTIONS = ("Action items", "- [ ] **<owner>** - <task> (due YYYY-MM-DD if said) [m:ss]; \"None recorded.\" if none")

BUILTIN: dict[str, dict] = {
    "general": {
        "name": "General meeting",
        "when": "any meeting that is not one of the others",
        "context": "a meeting",
        "sections": [
            ("Summary", "2-3 short lines: what the meeting was for and where it landed. Plain words, no filler."),
            ("Decisions", "- bullet per decision (with [m:ss]); \"None recorded.\" if none"),
            _ACTIONS,
            ("Open questions", "unresolved questions or follow-ups; omit the section if none"),
            ("Key points", "grouped by topic: a \"### <topic>\" line, then 2-5 bullets with the facts, numbers, "
                           "names and reasons that were said (with [m:ss]); who said what when known"),
        ],
    },
    "standup": {
        "name": "Standup",
        "when": "daily standup, scrum, stand-up, team check-in",
        "context": "a team standup",
        "sections": [
            ("Summary", "one or two lines: the team's overall state and the biggest risk"),
            ("Updates", "one \"### <person>\" per speaker, then three bullets: **Yesterday**, **Today**, "
                        "**Blockers** (\"none\" when they said none). Leave a bullet out only if it was not said."),
            ("Blockers", "every blocker with who is blocked and who can unblock it, if said; "
                         "\"None recorded.\" if none"),
            _ACTIONS,
        ],
    },
    "one_on_one": {
        "name": "1:1",
        "when": "1:1, one on one, manager check-in, skip-level, mentoring",
        "context": "a one-to-one conversation between two people",
        "sections": [
            ("Summary", "2-3 lines: what the conversation covered and its tone"),
            ("Wins", "what went well, praise, progress (with [m:ss])"),
            ("Concerns", "worries, risks, things that are not working; who raised them"),
            ("Feedback", "feedback given either way, in the speaker's own terms"),
            ("Career and growth", "goals, skills, promotion, learning; omit the section if not discussed"),
            ("Follow-ups", "what each side agreed to bring up or check next time"),
            _ACTIONS,
        ],
    },
    "sales_call": {
        "name": "Sales call",
        "when": "sales call, demo, discovery call, pricing call, prospect, customer call",
        "context": "a sales, demo or customer discovery call",
        "sections": [
            ("Summary", "who the customer is, what they want, and how warm the deal is - as said, not guessed"),
            ("Needs", "the customer's problems, goals and use case, in their words where it matters"),
            ("Objections", "concerns, blockers, competitors mentioned, and how each was answered"),
            ("Budget and timeline", "price talk, budget, decision makers, deadlines - only what was said; "
                                    "\"Not discussed.\" if not"),
            ("Next steps", "agreed next steps with owner and date when said"),
            _ACTIONS,
        ],
    },
    "interview": {
        "name": "Interview",
        "when": "interview, candidate, hiring, screening call, technical interview",
        "context": "a job interview",
        "sections": [
            ("Role", "the role and level discussed, and the candidate's background in 1-2 lines"),
            ("Signals", "one bullet per competency that came up (e.g. problem solving, communication, ownership, "
                        "role skills): the evidence said, with [m:ss], marked strong, mixed or weak"),
            ("Concerns", "gaps or open doubts, each tied to something said"),
            ("Recommendation", "a hire / no hire / need more signal lean, only if the interviewer said or clearly "
                               "implied one; else \"Not stated.\" Judge only job-relevant evidence."),
            _ACTIONS,
        ],
        "extra_rules": ("Never comment on or infer age, gender, race, religion, nationality, disability, family "
                        "situation, health, accent or appearance; leave such remarks out entirely."),
    },
}

# Words in the title / calendar event that choose a template, checked in this order.
_TITLE_WORDS: list[tuple[str, tuple[str, ...]]] = [
    ("interview", ("interview", "candidate", "hiring panel", "screening call", "phone screen")),
    ("standup", ("standup", "stand-up", "stand up", "scrum", "daily sync", "daily check", "daily catch")),
    ("one_on_one", ("1:1", "1-1", "1on1", "one on one", "one-on-one", "one to one", "one-to-one", "skip level",
                    "skip-level", "check-in with", "catch up with")),
    ("sales_call", ("demo", "sales", "discovery", "pricing", "prospect", "pitch", "proposal", "renewal",
                    "quote")),
]
# Words in the first minutes of talk (only when the title said nothing).
MIN_TALK_HITS = {"interview": 2}          # one stray phrase ("your background in design") is not an interview
_TALK_WORDS: list[tuple[str, tuple[str, ...]]] = [
    ("interview", ("tell me about yourself", "walk me through your resume", "your background", "the candidate",
                   "why do you want to work")),     # needs 2 different ones (see MIN_TALK_HITS)
    ("standup", ("yesterday i", "blockers", "nothing blocking", "today i'm", "today i will", "my update")),
    ("sales_call", ("your budget", "pricing", "what are you using today", "competitor", "our pricing", "the demo",
                    "free trial")),
    ("one_on_one", ("how are you feeling", "career growth", "how's the workload", "my feedback for you")),
]


# --- where user templates live -----------------------------------------------------------------------------------

def support_dir() -> Path:
    return Path(os.environ.get("MINT_SUPPORT") or "~/Library/Application Support/Mint").expanduser()


def templates_dir() -> Path:
    return support_dir() / "note-templates"


def _norm(text) -> str:
    """One spelling for an id: NFC (macOS file names are often NFD), case-folded, trimmed - any script."""
    return unicodedata.normalize("NFC", str(text or "")).strip().casefold()


def _slug(text: str) -> str:
    """A template id from a name: letters and digits of any script (Ретро, 会议), everything else becomes _."""
    return re.sub(r"[\W_]+", "_", _norm(text)).strip("_")[:40]


# --- user template files -----------------------------------------------------------------------------------------

def parse_template(text: str, fallback_name: str = "") -> dict | None:
    """A template file -> {"name", "when", "context", "sections": [(heading, instruction)]}; None without sections."""
    text = str(text or "").replace("\r\n", "\n")
    meta: dict[str, str] = {}
    body = text
    head = re.match(r"\s*---\n(.*?)\n---[ \t]*\n?", text, re.S)
    if head:
        body = text[head.end():]
        for line in head.group(1).splitlines():
            key, sep, value = line.partition(":")
            if sep and key.strip():
                meta[key.strip().lower()] = value.strip()
    sections: list[tuple[str, str]] = []
    for part in re.split(r"^##\s+", body, flags=re.M)[1:]:
        title, _, rest = part.partition("\n")
        title = title.strip().strip("#").strip()
        if title:
            sections.append((title[:60], " ".join(rest.split())[:300]))
    if not sections:
        return None
    name = meta.get("name") or fallback_name or "Custom"
    return {"name": name, "when": meta.get("when", ""), "context": meta.get("context") or f"a {name.lower()} meeting",
            "sections": sections, "user": True}


def user_templates() -> dict[str, dict]:
    """id (the file name) -> template, from <support>/note-templates/*.md. Unreadable files are skipped."""
    found: dict[str, dict] = {}
    try:
        files = sorted(templates_dir().glob("*.md"))
    except OSError:
        return {}
    for path in files:
        try:
            parsed = parse_template(path.read_text(), path.stem.replace("_", " ").replace("-", " ").title())
        except (OSError, UnicodeDecodeError):
            continue
        if parsed:
            parsed["file"] = str(path)
            found[_slug(path.stem) or _norm(path.stem)] = parsed
    return found


def all_templates() -> dict[str, dict]:
    """Built-ins, then yours (a file called like a built-in replaces it)."""
    merged = dict(BUILTIN)
    for tid, tpl in user_templates().items():
        base = BUILTIN.get(tid)
        if base and base.get("extra_rules") and not tpl.get("extra_rules"):
            tpl = {**tpl, "extra_rules": base["extra_rules"]}        # replacing a built-in never drops its guardrail
        merged[tid] = tpl
    return merged


def get(template_id: str) -> dict:
    """The template for an id; unknown ids give general."""
    return all_templates().get(_norm(template_id)) or BUILTIN["general"]


def exists(template_id: str) -> bool:
    return _norm(template_id) in all_templates()


# --- choosing ----------------------------------------------------------------------------------------------------

def _prefs_get(key: str):
    try:
        from mint.core import prefs
        return prefs.get(key)
    except Exception:
        return None


def default_id() -> str:
    """The chosen default ("auto" = pick by the meeting)."""
    value = _norm(_prefs_get(DEFAULT_PREF) or "auto")
    return value if value == "auto" or exists(value) else "auto"


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", text) for w in words)


def _event_text(meta: dict) -> str:
    event = meta.get("event") if isinstance(meta.get("event"), dict) else {}
    return f"{meta.get('title') or ''} {event.get('title') or ''}".lower()


def pick(meta: dict, transcript_head: str = "") -> str:
    """The template id for a meeting: the user's default when not "auto"; else your own templates' `when` words and
    the built-ins' title words (title / calendar event); a plain "sync" with two people is a 1:1; else the first
    minutes of talk; else general. Cheap: no model."""
    meta = meta or {}
    chosen = default_id()
    if chosen != "auto":
        return chosen
    title = _event_text(meta)
    mine = user_templates()
    for tid, tpl in mine.items():
        words = tuple(w.strip().lower() for w in re.split(r"[,;]", tpl.get("when", "")) if len(w.strip()) > 2)
        if title.strip() and _has(title, words):
            return tid
    for tid, words in _TITLE_WORDS:
        if _has(title, words):
            return tid
    if _has(title, ("sync", "catch-up", "catchup", "check-in", "checkin")):
        event = meta.get("event") if isinstance(meta.get("event"), dict) else {}
        people = event.get("attendees") or []
        if len(people) == 2:
            return "one_on_one"
    head = str(transcript_head or "")[:3000].lower()
    if head:
        for tid, words in _TALK_WORDS:
            hits = sum(1 for w in words if _has(head, (w,)))
            if hits >= MIN_TALK_HITS.get(tid, 1):
                return tid
    return "general"


# --- the prompt --------------------------------------------------------------------------------------------------

def prompt_for(template_id: str) -> str:
    """The notes prompt's section list for a template, with the rules (never invent owners/dates, the action item
    format, NOTHING_TO_SUMMARIZE). Ends before the title/date lines, which build_prompt() adds."""
    tpl = get(template_id)
    sections = []
    for heading, how in tpl["sections"]:
        sections.append(f"## {heading}\n{how}" if how else f"## {heading}")
    extra = f"\n- {tpl['extra_rules']}" if tpl.get("extra_rules") else ""
    return (f"This is {tpl['context']}. Use exactly these sections, in this order (leave a section out only when "
            f"its line says it may be omitted):\n\n" + "\n\n".join(sections) + "\n\n" + RULES + extra)


def build_prompt(template_id: str, title_hint: str = "", when: str = "unknown", length: str = "") -> str:
    """The whole notes prompt up to the transcript (append the transcript). `title_hint` is the "; it was recorded
    as 'X' - keep that unless it is generic" clause; `when` / `length` are the date and duration texts."""
    return (
        "You are writing the notes of a meeting the user recorded, from its transcript.\n"
        "\"You\" is the user (their microphone); \"Others\" / names are the other participants from the call audio\n"
        "(\"Others (2)\" means a second voice within that 2-minute piece, not necessarily the same person all\n"
        "meeting). Timestamps are [m:ss] from the start.\n\n"
        "Write Markdown, in the language of the meeting, concise and concrete. Use the speakers' real names\n"
        "wherever the transcript gives them (never invent one). Start with:\n\n"
        f"# <a short, specific title for the meeting{title_hint}>\n"
        f"**Date:** {when} · **Length:** {length}\n"
        "**Attendees:** <\"You\" and the names of people who spoke or were addressed; never list or count labels\n"
        "like \"Others (2)\" or \"Person (2)\" (another voice in the room); omit the line if nobody is identifiable>\n\n"
        + prompt_for(template_id) + "\n\nTranscript:\n")


def is_nothing(text: str) -> bool:
    """True when the model said there was nothing to summarise (the token alone, possibly in quotes / fences)."""
    return str(text or "").strip().strip("`\"' \n.").upper().startswith(NOTHING)


# --- the tool ----------------------------------------------------------------------------------------------------

def listing() -> str:
    chosen = default_id()
    rows = []
    for tid, tpl in all_templates().items():
        tag = " (yours)" if tpl.get("user") else ""
        mark = " [default]" if tid == chosen else ""
        rows.append(f"- {tid}: {tpl['name']}{tag}{mark} - {tpl.get('when') or 'no when-to-use line'}")
    auto = " [default]" if chosen == "auto" else ""
    return ("Note templates:\n" + "\n".join(rows)
            + f"\n- auto: picks by the meeting's title and first minutes{auto}\nYour own: {templates_dir()}")


def show(template_id: str) -> str:
    tid = _norm(template_id)
    if not exists(tid):
        return f"NOT DONE: no template called '{template_id}'. " + listing()
    tpl = get(tid)
    lines = [f"{tpl['name']} ({tid}) - {tpl.get('when') or ''}"]
    lines += [f"- {h}: {how}" if how else f"- {h}" for h, how in tpl["sections"]]
    if tpl.get("file"):
        lines.append(f"Edit it in {tpl['file']}")
    return "\n".join(lines)


def set_default(template_id: str) -> str:
    tid = _norm(template_id)
    if tid not in ("auto", "") and not exists(tid):
        return f"NOT DONE: no template called '{template_id}'. " + listing()
    value = tid or "auto"
    try:
        from mint.core import prefs
        prefs.set(DEFAULT_PREF, value)
    except Exception as error:
        return f"FAILED: could not save the setting: {error}"
    return ("DONE: Mint picks the template by the meeting from now on." if value == "auto"
            else f"DONE: new meetings use the {get(value)['name']} template ({value}).")


_ACTION_HEADS = {"action", "actions", "action item", "action items", "to do", "to dos", "todo", "todos",
                 "next actions", "my action items"}


def _is_actions(heading: str) -> bool:
    """Is this section heading the action-items section (Actions, Action items, To-dos ...)?"""
    return " ".join(re.sub(r"[\W_]+", " ", _norm(heading)).split()) in _ACTION_HEADS


def create(name: str, sections: list[str] | str, when: str = "", folder: Path | None = None) -> str:
    """A user template file from words: sections as a list or a comma / semicolon / newline separated string."""
    name = " ".join(str(name or "").split())[:60]
    if isinstance(sections, str):
        sections = re.split(r"[,;\n]+", sections)
    heads = [" ".join(str(s).split())[:60] for s in sections if str(s).strip()]
    if not name or not heads:
        return "NOT DONE: a template needs a name and at least one section."
    tid = _slug(name)
    if not tid:
        return "NOT DONE: that name has no letters or numbers."
    if tid in BUILTIN:
        return (f"NOT DONE: '{name}' is a built-in template and cannot be replaced (it carries rules of its own). "
                f"Pick another name, for example '{name} - mine'.")
    folder = folder or templates_dir()
    path = folder / f"{tid}.md"
    if path.exists():
        return f"NOT DONE: you already have a template called {name} ({path}). Edit that file, or pick another name."
    seen_actions = False
    kept = []
    for h in heads:
        if _is_actions(h):
            if seen_actions:
                continue                  # one action-items section only
            seen_actions = True
        kept.append(h)
    heads = kept
    if not seen_actions:
        heads.append("Action items")
    body = "".join(f"## {h}\n"
                   + (_ACTIONS[1] if _is_actions(h) else "only what was said, with [m:ss]")
                   + "\n" for h in heads)
    text = f"---\nname: {name}\nwhen: {when or name.lower()}\n---\n{body}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    except OSError as error:
        return f"FAILED: could not save the template: {error}"
    return f"DONE: created the {name} template ({tid}) with {len(heads)} sections. Edit it any time: {path}"


PROMPT = """Note templates: the shape of meeting notes. "what note templates do I have" -> note_templates \
action=list; "show the standup template" -> action=show id=standup; "always use the one-on-one template" / \
"go back to picking by itself" -> action=set_default id=<id> / id=auto; "make a template for retros with went well, \
to improve and actions" -> action=create name=Retro sections="Went well, To improve, Actions" when="retro, \
retrospective". Templates are Markdown files the user can also edit by hand."""


def declarations():
    from google.genai import types
    S = types.Type.STRING
    return [types.FunctionDeclaration(
        name="note_templates",
        description=("The templates for meeting notes (general, standup, one_on_one, sales_call, interview, and the "
                     "user's own files): list them, show one, set_default (an id, or auto = pick by the meeting), "
                     "create a new one from a name and a list of sections."),
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "action": types.Schema(type=S, enum=["list", "show", "set_default", "create"]),
            "id": types.Schema(type=S, description="show / set_default: the template id, or auto"),
            "name": types.Schema(type=S, description="create: the template's name"),
            "sections": types.Schema(type=S, description="create: section names, comma separated"),
            "when": types.Schema(type=S, description="create: words in a meeting title that should choose it")},
            required=["action"]))]


def tool(args: dict) -> str:
    action = str(args.get("action") or "list").lower()
    if action == "show":
        return show(str(args.get("id") or args.get("name") or "general"))
    if action == "set_default":
        return set_default(str(args.get("id") or args.get("name") or "auto"))
    if action == "create":
        return create(str(args.get("name") or ""), str(args.get("sections") or ""), str(args.get("when") or ""))
    return listing()


HANDLERS = {"note_templates": tool}
