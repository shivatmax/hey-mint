# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The review after a call: the meeting's action items, approved by click or by voice, then done.

    "do 1 and 3, change 2 to Friday, skip 4"      "make 3 a Linear ticket"      "assign 1 to Sam"

Nothing is done before the user approves it (the panel's "Do selected", or their words). What approval does:

    reminders        a Reminder with the due day and a link to the notes
    calendar         an event: the due day at 10:00 for 30 min (no day: it says so and asks)
    linear / notion  through the connected app's own "create" tool (hub.py); the guard is asked first.
    todoist / jira   Title = the task, description = the quote + the meeting's title and day.
    slack / email    a DRAFT only. It is shown for one more approval ("send 2"); nothing is sent before that,
                     and an email is then opened as a draft in the mail app for the user to press send.
    agent            a background job with the item as its task
    note / none      kept in the notes

Every result is written into items.json (status, receipt or error) and into notes.md as a "## Done after the
meeting" section (rewritten whole each time: running twice never repeats a line). An approval that is not run
within 10 minutes lapses ("expired"). An item approved DURING the call carries "hold": "call_end": it waits for the
call to end, gets its 10 minutes once the notes are ready, and `run_held` does it then.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import os
import re
import threading
from pathlib import Path

from mint.tools import meeting_items as items_store

log = logging.getLogger("mint.tools.meeting_review")

EXPIRE_AFTER = 600.0              # an approved item (or a draft) not run / sent within 10 minutes lapses
RUNNING_STALE = 600.0             # a "running" item untouched this long is taken as dead and may be run again
RECEIPT_RETRY = 3.0               # seconds before write_receipts tries again when the notes are being written
RECEIPT_TRIES = 40
SECTION = "## Done after the meeting"
MAIL_OK = ("Opened a draft", "Made a draft")          # what skills.compose_email says when the draft is there
APP_SERVICE = {"linear": "linear", "notion": "notion", "todoist": "todoist", "jira": "atlassian"}
APP_NAME = {"linear": "Linear", "notion": "Notion", "todoist": "Todoist", "jira": "Jira", "slack": "Slack",
            "email": "email"}
TARGET_WORDS = {"reminders": ("reminder", "reminders", "remind me", "to-do", "todo"),
                "calendar": ("calendar", "event", "meeting invite"),
                "linear": ("linear", "linear ticket", "ticket"), "notion": ("notion", "notion page"),
                "todoist": ("todoist", "task"), "jira": ("jira", "jira ticket", "jira issue"),
                "slack": ("slack", "slack message"), "email": ("email", "e-mail", "mail"),
                "agent": ("agent", "claude", "claude code", "an agent"), "note": ("note", "notes"),
                "none": ("nothing", "none", "no action")}


# --- small helpers ---------------------------------------------------------------------------------------------

def _now() -> dt.datetime:
    return dt.datetime.now()


def _age(item: dict) -> float:
    try:
        return (_now() - dt.datetime.fromisoformat(str(item.get("updated")))).total_seconds()
    except (TypeError, ValueError):
        return 0.0


def _pref(key: str, default):
    try:
        from mint.core import prefs
        value = prefs.get(key)
    except Exception:
        value = None
    return default if value is None or value == "" else value


def _short(text: str, n: int = 90) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def _human_due(iso: str | None) -> str:
    try:
        return dt.date.fromisoformat(str(iso)).strftime("%a %-d %b")
    except (TypeError, ValueError):
        return ""


def _bad(result: str) -> bool:
    return str(result or "").strip().upper().startswith(("FAILED", "NOT DONE", "NOT STARTED", "NOT BOOKED",
                                                         "COULD NOT", "MINT IS NOT ALLOWED", "ACCESS WAS NOT"))


def _first_line(text: str) -> str:
    text = " ".join(str(text or "").split())
    return re.sub(r"^(FAILED|NOT DONE|NOT STARTED|NOT BOOKED)[:.]?\s*", "", text, flags=re.I)[:240]


def meeting_link(folder) -> str:
    return (Path(folder) / "notes.md").as_uri()


def _description(item: dict, folder) -> str:
    title = items_store.meeting_title(folder)
    day = items_store.meeting_date(folder).strftime("%-d %B %Y")
    parts = []
    if item.get("quote"):
        parts.append(f"From the meeting: \"{item['quote']}\"")
    if item.get("owner"):
        parts.append(f"Owner: {item['owner']}")
    if item.get("due"):
        parts.append(f"Due: {item['due']}")
    parts.append(f"Meeting: {title}, {day}")
    parts.append(f"Notes: {meeting_link(folder)}")
    return "\n".join(parts)


def _title(item: dict) -> str:
    owner = item.get("owner")
    return item["text"] if not owner or owner.lower() in ("you", "me") else f"{owner}: {item['text']}"


def _folder_of(which) -> Path | None:
    """A meeting folder from a folder path, or a description of the meeting ("last" -> the newest)."""
    if isinstance(which, Path) or (isinstance(which, str) and os.sep in which and Path(which).is_dir()):
        return Path(which)
    from mint.tools import meetings
    found = meetings.find(str(which or "last"))
    return Path(found[0]["folder"]) if found else None


# --- the state machine -----------------------------------------------------------------------------------------

def _to_ts(value) -> float | None:
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        return dt.datetime.fromisoformat(str(value)).timestamp()
    except (TypeError, ValueError, OSError):
        return None


def _call_over(folder) -> bool:
    """The meeting's recording and notes are finished (meta.json status done / partial / failed). No meta.json at
    all: nothing is recording, so yes."""
    meta = items_store.meeting_meta(folder)
    return not meta or str(meta.get("status") or "").lower() in ("done", "partial", "failed")


def _notes_ready_at(folder) -> float | None:
    """When the notes became ready: meta "finished"; else the time first seen and kept in items.json
    ("notes_ready_at": notes.md's mtime the first time it was needed - never read again, because writing the
    receipts bumps that mtime). None when nothing is known."""
    ts = _to_ts(items_store.meeting_meta(folder).get("finished"))
    if ts is not None:
        return ts
    with items_store._locked(folder):
        data = items_store.load(folder)
        ts = _to_ts(data.get("notes_ready_at"))
        if ts is not None:
            return ts
        try:
            ts = (Path(folder) / "notes.md").stat().st_mtime
        except OSError:
            return None
        data["notes_ready_at"] = ts
        items_store.save(folder, data)
        return ts


def _since(item: dict, folder) -> float:
    """Seconds the approval has been waiting: for an item held until the call ends, since the notes were ready."""
    if item.get("hold") == "call_end":
        ready = _notes_ready_at(folder)
        if ready is not None:
            return max(0.0, _now().timestamp() - ready)
    return _age(item)


def expire(folder) -> list[str]:
    """Approved items (a draft waiting for its send, or an approval) not run within 10 minutes -> "expired". An
    item approved during the call ("hold": "call_end") is not touched while the call is still going, and has its 10
    minutes from the moment the notes are ready."""
    out = []
    with items_store._locked(folder):
        over = _call_over(folder)
        for i in items_store.load(folder)["items"]:
            if i.get("status") != "approved":
                continue
            if i.get("hold") == "call_end" and not over:
                continue
            if _since(i, folder) > EXPIRE_AFTER:
                items_store.update(folder, i["id"], status="expired", receipt=None, hold=None,
                                   error="the approval ran out after 10 minutes - approve it again")
                out.append(i["id"])
    return out


def _open_for_run(item: dict) -> str:
    """'' when the item may be run now, else why not."""
    st = item.get("status")
    if st == "done":
        return "already done"
    if st == "skipped":
        return f"skipped - say 'unskip {item.get('n')}' to bring it back, then do it"
    if st == "running" and _age(item) < RUNNING_STALE:
        return "already running"
    return ""


def _claim(folder, ref, held_only: bool = False) -> tuple[dict | None, str]:
    """Mark the item running (one run at a time per item). -> (item, why not). `held_only`: only an item still
    approved and held until the call ends."""
    with items_store._locked(folder):
        item = items_store.find(items_store.load(folder), ref)
        if item is None:
            return None, f"no item '{ref}'"
        why = _open_for_run(item)
        if why:
            return item, why
        if held_only and not (item.get("status") == "approved" and item.get("hold") == "call_end"):
            return item, "it is no longer waiting for the call to end"
        if item.get("draft") and item.get("status") == "approved":
            return item, "its draft is waiting - say send, or edit it"
        items_store.update(folder, item["id"], status="running", error=None, hold=None)
        return dict(item, status="running"), ""


def _finish(folder, item: dict, ok: bool, receipt: str = "", error: str = "", status: str | None = None) -> None:
    items_store.update(folder, item["id"], status=status or ("done" if ok else "failed"),
                       receipt=receipt or None, error=None if ok else (error or "unknown error"))


# --- the executors -----------------------------------------------------------------------------------------------

def _guard(item: dict, what: str) -> str:
    """'' when the guard lets it through; else its refusal."""
    try:
        from mint.core import guard
        return guard.check_sync("meeting_review", {"action": what, "item": item.get("text"),
                                                   "target": item.get("target")}, "Mint") or ""
    except Exception:
        log.info("guard check failed", exc_info=True)
        return ""


@contextlib.contextmanager
def _panel_approved(request: str):
    """The user's approval in the panel (or by voice) is the ask. hub.call checks hub.allowed again with the
    request in progress (mint.live.request()), which at this point is whatever was last said. Run as a background
    job (live.background, the hub's own way to give code its own request) the check sees `request` - a sentence that
    names the action - for this call and this thread only; the hub's rules and every other caller are untouched."""
    with contextlib.ExitStack() as stack:
        try:
            from mint.app import live
            stack.enter_context(live.background(request))
        except Exception:
            log.info("no live request context", exc_info=True)
        yield


def _do_reminder(item: dict, folder) -> tuple[bool, str, str]:
    from mint.tools import everyday as skills
    when = f"{item['due']}T09:00" if item.get("due") else None
    notes = f"From the meeting '{items_store.meeting_title(folder)}' ({items_store.meeting_date(folder):%-d %b}): " \
            f"{meeting_link(folder)}"
    result = skills.create_reminder(_title(item), when=when, notes=notes)
    if _bad(result) or not str(result).startswith(("Reminder set", "Updated the existing")):
        return False, "", _first_line(result)
    return True, "Reminder set" + (f", due {_human_due(item['due'])}" if item.get("due") else ""), ""


def _do_calendar(item: dict, folder) -> tuple[bool, str, str]:
    from mint.tools import everyday as skills
    if not item.get("due"):
        from mint.core import prefs
        return False, "", ("it needs a day - say 'change N to Friday' and do it again" if prefs.assistant() else
                           "it needs a day - give it one here and do it again")
    start = f"{item['due']}T10:00"
    end = (dt.datetime.fromisoformat(start) + dt.timedelta(minutes=30)).isoformat(timespec="minutes")
    result = skills.create_event(_title(item), start, end, notes=_description(item, folder))
    if _bad(result) or not str(result).startswith(("Added", "Already on")):
        return False, "", _first_line(result)
    return True, f"Event added, {_human_due(item['due'])} 10:00-10:30", ""


_CREATE_VERBS = {"create", "add", "new", "save", "make", "insert"}
_NOUNS = {"linear": ("issue",), "notion": ("page", "pages"), "todoist": ("task", "tasks"),
          "jira": ("issue", "ticket")}
_AVOID = {"comment", "comments", "label", "labels", "project", "projects", "status", "milestone", "document",
          "initiative", "release", "customer", "attachment", "template", "view", "database", "section", "reminder",
          "file", "view", "link", "update", "delete", "move", "duplicate", "relation", "cycle", "team"}


def _words(name: str) -> list[str]:
    return [w.lower() for w in re.split(r"[_\-.\s]+|(?<=[a-z0-9])(?=[A-Z])", name or "") if w]


def find_create_tool(target: str, tools: list[dict] | None = None) -> dict | None:
    """The connected app's tool that makes one issue / page / task: a changing tool whose name starts with a
    create verb (or "save", Linear's) and names the thing. None when the app has none (or is not connected)."""
    if tools is None:
        from mint.tools import hub
        tools = hub.tool_list()
    sid = APP_SERVICE.get(target)
    best, best_score = None, 0
    for t in tools:
        if t.get("service") != sid or t.get("read"):
            continue
        words = _words(t.get("name", ""))
        own = {sid, target}
        words = [w for w in words if w not in own]
        if not words or words[0] not in _CREATE_VERBS or set(words) & _AVOID:
            continue
        score = 5 + (3 if set(words) & set(_NOUNS.get(target, ())) else 0) + (1 if words[0] == "create" else 0)
        score -= len(words)
        if score > best_score:
            best, best_score = t, score
    return best


_TITLE_KEYS = ("title", "summary", "name", "subject", "content", "text")
_BODY_KEYS = ("description", "body", "notes", "details", "markdown", "content")
_DUE_KEYS = ("due", "dueString", "due_string", "dueDate", "due_date", "duedate", "due_at")
_DETAIL_KEYS = re.compile(r"project|team|channel|database|parent|list|board|space|workspace", re.I)


def _lookup(tools: list[dict], service: str, stem: str, detail: str):
    """A required id (team, project, cloud site...) from the app's own list tool: the one named in `detail`, or the
    only one. None when it can't be told - the item then fails with a clear reason instead of guessing."""
    from mint.tools import hub
    stem = stem.lower().removesuffix("id").removesuffix("key").strip("_")
    for t in tools:
        if t.get("service") != service or not t.get("read"):
            continue
        w = _words(t["name"])
        if w[:1] and w[0] in ("list", "get") and any(x.startswith(stem[:4]) for x in w[1:]) and stem:
            text = hub.call(t["full"], {})
            if _bad(text):
                continue
            try:
                body = text.split(":\n", 1)[1] if ":\n" in text else text
                data = json.loads(body)
            except (ValueError, IndexError):
                continue
            rows = data if isinstance(data, list) else next((v for v in data.values() if isinstance(v, list)), []) \
                if isinstance(data, dict) else []
            rows = [r for r in rows if isinstance(r, dict) and (r.get("id") or r.get("key"))]
            hit = [r for r in rows if detail and detail.lower() in " ".join(str(v).lower() for v in r.values()
                                                                             if isinstance(v, str))]
            pick = hit[0] if hit else (rows[0] if len(rows) == 1 else None)
            if pick:
                return pick.get("id") or pick.get("key")
    return None


def _fill(schema: dict, item: dict, folder, tools: list[dict], service: str, missing: list[str], path: str = "") -> dict:
    """Arguments for a create tool from its JSON schema: the title, the description, the due day; a required
    argument it cannot know is looked up, else named in `missing`."""
    props = (schema or {}).get("properties") or {}
    required = set((schema or {}).get("required") or [])
    out: dict = {}
    title_key = next((k for k in _TITLE_KEYS if k in props), None)
    body_key = next((k for k in _BODY_KEYS if k in props and k != title_key), None)
    due_key = next((k for k in _DUE_KEYS if k in props), None)
    if title_key:
        out[title_key] = _title(item)
    if body_key:
        out[body_key] = _description(item, folder)
    if due_key and item.get("due"):
        out[due_key] = item["due"]
    for key, sub in props.items():
        if key in out:
            continue
        kind = sub.get("type") if isinstance(sub, dict) else None
        if kind == "array" and key in required and isinstance(sub.get("items"), dict) \
                and sub["items"].get("type") == "object":
            out[key] = [_fill(sub["items"], item, folder, tools, service, missing, f"{path}{key}.")]
        elif kind == "object" and key in required and sub.get("properties"):
            out[key] = _fill(sub, item, folder, tools, service, missing, f"{path}{key}.")
        elif key in required:
            if sub.get("enum") and re.search(r"type", key, re.I):
                out[key] = next((e for e in sub["enum"] if str(e).lower() in ("task", "issue", "story")), sub["enum"][0])
            elif re.search(r"issue_?type|^type$", key, re.I):
                out[key] = "Task"
            else:
                value = None
                if _DETAIL_KEYS.search(key) and item.get("detail"):
                    value = item["detail"] if not re.search(r"id$", key, re.I) else None
                value = value or _lookup(tools, service, key, item.get("detail") or "")
                if value is None:
                    missing.append(f"{path}{key}")
                else:
                    out[key] = value
    for key in required:
        if key not in out and key not in props:
            missing.append(f"{path}{key}")
    return out


def _receipt_from(text: str, app: str) -> str:
    ident = re.search(r"\b[A-Z][A-Z0-9]{1,9}-\d+\b", text)
    url = re.search(r"https?://[^\s)\"'<>]+", text)
    head = f"{ident.group()} created" if ident else f"created in {app}"
    return head + (f" - {url.group().rstrip('.,')}" if url else "")


def _do_app(item: dict, folder) -> tuple[bool, str, str]:
    from mint.tools import hub
    target = item["target"]
    app = APP_NAME[target]
    tools = hub.tool_list()
    tool = find_create_tool(target, tools)
    if tool is None:
        return False, "", f"{app} is not connected, or has no tool that creates this - connect it, or pick another place"
    missing: list[str] = []
    args = _fill(tool.get("schema") or {}, item, folder, tools, APP_SERVICE[target], missing)
    if missing:
        return False, "", f"{app} needs {', '.join(missing[:3])} - say which (edit the item's detail) and do it again"
    refusal = _guard(item, f"create in {app}")
    if refusal:
        return False, "", _first_line(refusal)
    request = f"create {item['text']} in {app}"
    with _panel_approved(request):                           # the panel's approval is the ask
        blocked = hub.allowed(tool, args, request=request)
        if blocked:
            return False, "", _first_line(blocked)
        result = hub.call(tool["full"], args)
    if _bad(result):
        return False, "", _first_line(result)
    return True, _receipt_from(result, app), ""


def _make_draft(item: dict, folder) -> dict:
    title = items_store.meeting_title(folder)
    day = items_store.meeting_date(folder).strftime("%-d %b")
    body = item["text"] + (f"\n\n(Due {_human_due(item['due'])}.)" if item.get("due") else "") \
        + f"\n\nFrom the meeting '{title}' ({day})."
    return {"to": item.get("detail") or "", "subject": _short(item["text"], 70) if item["target"] == "email" else "",
            "body": body}


def _do_draft(item: dict, folder) -> tuple[bool, str, str, dict]:
    draft = item.get("draft") or _make_draft(item, folder)
    return True, "", "", draft


def _do_agent(item: dict, folder) -> tuple[bool, str, str]:
    from mint.app import background
    try:
        from mint.agents.runtime import hub
        here = getattr(hub, "loop", None) is not None
    except Exception:
        here = False
    if not here:
        # The small review process (beside Mint Lite) has no job runner: Mint itself starts agent tasks.
        from mint.core import prefs
        if not prefs.assistant():
            return False, "", "agent tasks need the notch and chat (Settings, General)"
        return False, "", f"agent tasks start from Mint itself - say \"do {item.get('n', '')}\" to Mint"
    refusal = _guard(item, "start an agent")
    if refusal:
        return False, "", _first_line(refusal)
    task = (f"{item['text']}\n\nContext: this came from the meeting '{items_store.meeting_title(folder)}' on "
            f"{items_store.meeting_date(folder):%-d %B %Y}. The notes are in {Path(folder) / 'notes.md'}"
            + (f' and the words were: "{item["quote"]}"' if item.get("quote") else "")
            + (f". Due: {item['due']}" if item.get("due") else "") + ".")
    result = background.start(task, title=_short(item["text"], 60))
    if _bad(result) or not str(result).startswith("Started"):
        return False, "", _first_line(result)
    ident = re.search(r"task-[\w-]+", result)
    return True, f"agent started{' (' + ident.group() + ')' if ident else ''}", ""


def _execute(item: dict, folder) -> tuple[bool, str, str, dict | None]:
    """-> (worked, receipt, error, a draft to show instead of doing it)."""
    t = item["target"]
    if t == "reminders":
        return (*_do_reminder(item, folder), None)
    if t == "calendar":
        return (*_do_calendar(item, folder), None)
    if t in APP_SERVICE:
        return (*_do_app(item, folder), None)
    if t in ("slack", "email"):
        ok, receipt, error, draft = _do_draft(item, folder)
        return ok, receipt, error, draft
    if t == "agent":
        return (*_do_agent(item, folder), None)
    if t == "note":
        return True, "kept in the notes", "", None
    return True, "no action needed", "", None


def run(folder, item_ids) -> list[str]:
    """Do the approved items (ids "i3" or numbers). One result line per item, starting DONE / DRAFT / FAILED / NOT DONE.
    A slack / email item only gets a draft here; `send` is the second approval. A skipped item is not run."""
    return _run(Path(folder), item_ids, held_only=False)


def run_held(folder) -> list[str]:
    """When the notes are ready: do the items approved during the call ("hold": "call_end") that are still
    approved. Nothing else is run - not a skipped, edited-back or already finished one."""
    folder = Path(folder)
    expire(folder)
    ids = [i["id"] for i in items_store.items(folder)
           if i.get("status") == "approved" and i.get("hold") == "call_end" and not i.get("draft")]
    return _run(folder, ids, held_only=True) if ids else []


def _run(folder: Path, item_ids, held_only: bool) -> list[str]:
    expire(folder)
    lines = []
    for ref in item_ids:
        item, why = _claim(folder, ref, held_only)
        if item is None or why:
            lines.append(f"NOT DONE: {('item ' + str(item['n']) + ' ' if item else '')}{why or 'no such item'}")
            continue
        label = f"{item['n']}. {_short(item['text'], 60)}"
        try:
            ok, receipt, error, draft = _execute(item, folder)
        except Exception as exc:
            log.exception("meeting item %s", item.get("id"))
            ok, receipt, error, draft = False, "", f"{type(exc).__name__}: {str(exc)[:160]}", None
        if draft is not None and ok:
            items_store.update(folder, item["id"], status="approved", receipt="draft ready - not sent", error=None,
                               draft=draft, hold=None)
            lines.append(f"DRAFT {label}: {APP_NAME[item['target']]} draft ready, NOT sent - say 'send {item['n']}' to "
                         f"send it (it lapses in 10 minutes). Text: {_short(draft['body'], 160)}")
        elif ok:
            _finish(folder, item, True, receipt)
            lines.append(f"DONE {label}: {receipt}")
        else:
            _finish(folder, item, False, error=error)
            lines.append(f"FAILED {label}: {error}")
    write_receipts(folder)
    return lines


def edit_draft(folder, ref, **fields) -> str:
    """Change the waiting draft of a slack / email item: to, subject, body. It stays NOT sent."""
    folder = Path(folder)
    changes = {k: " ".join(str(v).split()) if k != "body" else str(v).strip()
               for k, v in fields.items() if k in ("to", "subject", "body") and v is not None}
    with items_store._locked(folder):
        expire(folder)                                # a lapsed draft is not revived by an edit
        item = items_store.find(items_store.load(folder), ref)
        if item is None or not item.get("draft"):
            return "FAILED: that item has no draft waiting."
        if item.get("status") == "expired":
            return f"NOT DONE: that draft lapsed - say 'do {item['n']}' to make a fresh one."
        if item.get("status") != "approved":
            return f"NOT DONE: the draft of {item['n']} is no longer waiting ({item.get('status')}) - do it again."
        if not changes:
            return "NOT DONE: say what to change in the draft (to, subject or body)."
        if "body" in changes and not changes["body"]:
            return "FAILED: a draft needs words."
        draft = dict(item["draft"], **changes)
        items_store.update(folder, item["id"], draft=draft, status="approved")
    return f"DONE: draft of {item['n']} changed - still NOT sent. {_draft_text(item, draft)}"


def _draft_text(item: dict, draft: dict) -> str:
    return (f"Draft{' to ' + draft['to'] if draft.get('to') else ''}"
            f"{' - ' + draft['subject'] if draft.get('subject') else ''}: {_short(draft.get('body', ''), 160)}")


def send(folder, ref) -> str:
    """The second approval: send the draft of a slack item through Slack's own tool, or open the email draft in the
    mail app (the user presses send). Only an item whose draft is waiting and has not lapsed."""
    folder = Path(folder)
    expire(folder)
    item = items_store.find(items_store.load(folder), ref)
    if item is None:
        return f"FAILED: no item '{ref}'."
    if item.get("status") == "expired":
        return f"NOT DONE: the draft of {item['n']} lapsed after 10 minutes - do {item['n']} again for a new one."
    if not item.get("draft") or item.get("status") != "approved":
        return f"NOT DONE: item {item['n']} has no draft waiting to be sent."
    draft, target = item["draft"], item["target"]
    claimed, why = _claim_send(folder, item)
    if why:
        return f"NOT DONE: {why}"
    try:
        if target == "email":
            from mint.tools import everyday as skills
            result = skills.compose_email(draft.get("to", ""), draft.get("subject", ""), draft.get("body", ""))
            ok = not _bad(result) and str(result).startswith(MAIL_OK)
            receipt, error = "draft opened in the mail app - you press send", _first_line(result) or "no answer"
        else:
            ok, receipt, error = _send_slack(item, draft)
    except Exception as exc:
        log.exception("send %s", item.get("id"))
        ok, receipt, error = False, "", f"{type(exc).__name__}: {str(exc)[:160]}"
    items_store.update(folder, claimed["id"], draft=None)
    _finish(folder, claimed, ok, receipt, error)
    write_receipts(folder)
    return (f"DONE {item['n']}: {receipt}" if ok else f"FAILED {item['n']}: {error}")


def _claim_send(folder, item) -> tuple[dict, str]:
    with items_store._locked(folder):
        cur = items_store.find(items_store.load(folder), item["id"])
        if cur is None or cur.get("status") != "approved" or not cur.get("draft"):
            return item, "its draft is no longer waiting"
        items_store.update(folder, cur["id"], status="running")
        return cur, ""


def _send_slack(item: dict, draft: dict) -> tuple[bool, str, str]:
    from mint.tools import hub
    channel = (draft.get("to") or "").strip()
    if not channel:
        return False, "", "no channel or person - edit the item's detail (say 'change N to #channel') and do it again"
    tools = [t for t in hub.tool_list() if t.get("service") == "slack" and not t.get("read")]
    tool = next((t for t in tools if {"send", "message"} <= set(_words(t["name"]))
                 and not set(_words(t["name"])) & {"schedule", "draft"}), None)
    if tool is None:
        return False, "", "Slack is not connected, or has no tool that sends a message"
    props = (tool.get("schema") or {}).get("properties") or {}
    chan_key = next((k for k in ("channel", "channel_id", "channelId", "channel_name", "to", "user") if k in props),
                    None)
    text_key = next((k for k in ("text", "message", "content", "body") if k in props), None)
    if not chan_key or not text_key:
        return False, "", "Slack's send tool takes arguments Mint does not know"
    args = {chan_key: channel, text_key: draft.get("body", "")}
    refusal = _guard(item, "send a Slack message")
    if refusal:
        return False, "", _first_line(refusal)
    request = f"send message to {channel} on slack"
    with _panel_approved(request):                           # the user's "send" is the ask
        blocked = hub.allowed(tool, args, request=request)
        if blocked:
            return False, "", _first_line(blocked)
        result = hub.call(tool["full"], args)
    if _bad(result):
        return False, "", _first_line(result)
    return True, f"sent to {channel} on Slack", ""


# --- notes.md ------------------------------------------------------------------------------------------------------

def receipts_text(folder) -> str:
    rows = []
    for i in items_store.load(folder)["items"]:
        if i.get("status") == "done":
            rows.append(f"- ✓ {i['receipt'] or 'done'}: {i['text']}" if i.get("receipt") else f"- ✓ {i['text']}")
        elif i.get("status") == "failed":
            rows.append(f"- ✗ {i['text']} - failed: {i.get('error') or 'unknown error'}")
    return (SECTION + "\n" + "\n".join(rows) + "\n") if rows else ""


def write_receipts(folder, attempt: int = 0) -> bool:
    """Put the results in notes.md as "## Done after the meeting": the section is rewritten whole (so a second call
    changes nothing). False when there are none or no notes."""
    from mint.tools import meetings
    path = Path(folder) / "notes.md"
    text = receipts_text(folder)
    with meetings.notes_lock(folder) as got:          # the notes worker may be writing this file: never both
        if not got:
            _retry_receipts(folder, attempt)
            return bool(text)
        with _receipts_lock:
            _receipts_waiting.discard(str(Path(folder)))
        return _write_receipts_locked(path, text)


_receipts_waiting: set[str] = set()      # meetings whose receipts wait for the notes (the review process waits too)
_receipts_lock = threading.Lock()


def receipts_pending(folder) -> bool:
    """Receipts for this meeting are still waiting to go into notes.md (a retry is scheduled)."""
    with _receipts_lock:
        return str(Path(folder)) in _receipts_waiting


def _retry_receipts(folder, attempt: int) -> None:
    """The notes are being written by someone else: write the receipts later, off the calling thread."""
    key = str(Path(folder))
    if attempt >= RECEIPT_TRIES:
        log.info("receipts of %s not written: the notes stayed busy", Path(folder).name)
        with _receipts_lock:
            _receipts_waiting.discard(key)
        return
    with _receipts_lock:
        _receipts_waiting.add(key)

    def later():
        try:
            write_receipts(folder, attempt + 1)
        except Exception:
            log.exception("writing receipts later")
            with _receipts_lock:
                _receipts_waiting.discard(key)
    timer = threading.Timer(RECEIPT_RETRY, later)
    timer.daemon = True
    timer.start()


def _write_receipts_locked(path: Path, text: str) -> bool:
    try:
        old = path.read_text()
    except OSError:
        return False
    cut = re.search(r"^## Done after the meeting\s*\n.*?(?=^## |\Z)", old, re.S | re.M)
    base = (old[:cut.start()] + old[cut.end():]) if cut else old
    base = base.rstrip("\n") + "\n"
    new = base + ("\n" + text if text else "")
    if new == old:
        return bool(text)
    tmp = path.with_name(f".notes.{os.getpid()}.{threading.get_ident()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(new)
        tmp.replace(path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise
    return bool(text)


# --- editing ----------------------------------------------------------------------------------------------------

def _today() -> dt.date:
    """The day a spoken "Friday" is counted from (one place, so a test can fix the clock)."""
    return dt.date.today()


def edit(folder, ref, **fields) -> str:
    """Change an item before it is done: text, due ("Friday" or a date; "" clears), owner ("me" = You), target,
    detail. -> DONE ... / FAILED ... A waiting draft follows: a new channel / recipient (detail) or day (due) rebuilds
    it (still NOT sent); new words or a new place clear it, so a fresh draft has to be approved."""
    folder = Path(folder)
    with items_store._locked(folder):                 # the check and the change are one step (a run may be going)
        return _edit_locked(folder, ref, fields)


def _edit_locked(folder: Path, ref, fields: dict) -> str:
    expire(folder)                                    # a lapsed approval is expired first, never carried on by an edit
    item = items_store.find(items_store.load(folder), ref)
    if item is None:
        return f"FAILED: no item '{ref}'."
    if item["status"] in ("done", "running"):
        return f"NOT DONE: item {item['n']} is already {item['status']}."
    changes, said = {}, []
    for key, value in fields.items():
        if value is None:
            continue
        if key == "text":
            text = " ".join(str(value).split())
            if not text:
                return "FAILED: an item needs words."
            changes["text"] = text
            said.append("text")
        elif key == "due":
            raw = str(value).strip()
            if raw.lower() in ("", "none", "no date", "clear", "null"):
                changes["due"] = None
                said.append("no due day")
            else:
                got = items_store._iso_date(raw) or items_store.resolve_due(
                    raw, max(items_store.meeting_date(folder), _today()))
                if got is None:
                    return f"FAILED: I could not read '{raw}' as a day."
                changes["due"] = got
                said.append(f"due {_human_due(got)}")
        elif key == "owner":
            owner = str(value).strip()
            changes["owner"] = "You" if owner.lower() in ("me", "myself", "you", "i") else (owner or None)
            said.append(f"owner {changes['owner'] or 'nobody'}")
        elif key == "target":
            target = target_from_words(str(value))
            if target is None:
                return f"FAILED: '{value}' is not a place I can send it to."
            if target not in items_store.allowed_targets() and target in items_store.APP_TARGETS:
                return f"NOT DONE: {APP_NAME[target]} is not connected - connect it first, or pick another place."
            changes["target"] = target
            said.append(f"to {APP_NAME.get(target, target)}")
        elif key == "detail":
            changes["detail"] = " ".join(str(value).split())
            said.append("detail")
    if not changes:
        return "NOT DONE: nothing to change."
    tail = ""
    has_draft = bool(item.get("draft")) and item["status"] == "approved"
    if ("target" in changes and changes["target"] != item["target"]) or "text" in changes:
        changes["draft"] = None
        if item["status"] in ("approved", "expired", "failed"):
            changes.update(status="suggested", error=None, receipt=None, hold=None)
    elif item["status"] in ("expired", "failed"):
        changes.update(status="suggested", error=None, hold=None)
    elif has_draft and (("detail" in changes and changes["detail"] != item.get("detail"))
                        or ("due" in changes and changes["due"] != item.get("due"))):
        merged = dict(item, **{k: v for k, v in changes.items() if k in ("due", "detail")})
        fresh = _make_draft(merged, folder)
        draft = dict(item["draft"], to=fresh["to"])
        if "due" in changes and changes["due"] != item.get("due"):
            draft.update(subject=fresh["subject"], body=fresh["body"])
        changes["draft"] = draft
        tail = " The draft was rebuilt, still NOT sent - " + _draft_text(item, draft)
    # an owner / detail / day change must not give an approval a new 10 minutes: only a new status does
    keep_clock = item["status"] == "approved" and "status" not in changes
    items_store.update(folder, item["id"], _touch=not keep_clock, **changes)
    return f"DONE: changed item {item['n']} ({', '.join(said)}).{tail}"


def skip(folder, refs) -> str:
    folder = Path(folder)
    done, bad = [], []
    with items_store._locked(folder):                 # check and set together: a run cannot slip in between
        for ref in refs:
            item = items_store.find(items_store.load(folder), ref)
            if item is None:
                bad.append(str(ref))
            elif item["status"] in ("done", "running"):
                bad.append(f"{item['n']} (already {item['status']})")
            else:
                items_store.update(folder, item["id"], status="skipped", draft=None, error=None, hold=None)
                done.append(str(item["n"]))
    out = (f"DONE: skipped {', '.join(done)}." if done else "")
    if bad:
        out += (" " if out else "") + f"NOT DONE: {', '.join(bad)} - no such open item."
    return out or "NOT DONE: nothing to skip."


def mark_done(folder, refs) -> str:
    """The user did these themselves: done, with nothing run. A running or finished item is left as it is."""
    folder = Path(folder)
    done, bad = [], []
    with items_store._locked(folder):
        for ref in refs:
            item = items_store.find(items_store.load(folder), ref)
            if item is None:
                bad.append(str(ref))
            elif item["status"] in ("done", "running"):
                bad.append(f"{item['n']} (already {item['status']})")
            else:
                items_store.update(folder, item["id"], status="done", receipt="Marked done by you", draft=None,
                                   error=None, hold=None)
                done.append(str(item["n"]))
    out = (f"DONE: marked {', '.join(done)} as done." if done else "")
    if bad:
        out += (" " if out else "") + f"NOT DONE: {', '.join(bad)} - no such open item."
    return out or "NOT DONE: nothing to mark."


def unskip(folder, refs) -> str:
    """Bring skipped items back (as "suggested"); they are not done until the user says so."""
    folder = Path(folder)
    done, bad = [], []
    with items_store._locked(folder):
        for ref in refs:
            item = items_store.find(items_store.load(folder), ref)
            if item is not None and item["status"] == "skipped":
                items_store.update(folder, item["id"], status="suggested", error=None)
                done.append(str(item["n"]))
            else:
                bad.append(f"{item['n']} (not skipped)" if item else str(ref))
    out = (f"DONE: brought back {', '.join(done)} - say do {done[0]} to do it." if done else "")
    if bad:
        out += (" " if out else "") + f"NOT DONE: {', '.join(bad)}."
    return out or "NOT DONE: nothing to bring back."


def target_from_words(text: str) -> str | None:
    """"a Linear ticket", "Notion", "reminders", "slack message" -> a target key (None if it names none)."""
    t = " ".join(re.sub(r"[^a-z0-9#@ -]", " ", str(text).lower()).split())
    t = re.sub(r"^(?:a|an|the|my|to|in|into|as)\s+", "", t)
    t = re.sub(r"^(?:a|an|the)\s+", "", t)
    if t in items_store.TARGETS:
        return t
    for target, words in TARGET_WORDS.items():
        if t in words:
            return target
    for target, words in TARGET_WORDS.items():
        if any(re.search(rf"\b{re.escape(w)}\b", t) for w in words if len(w) > 3):
            return target
    return None


# --- the voice ----------------------------------------------------------------------------------------------------

_VERBS = (r"do|run|approve|change|make|skip|unskip|un-skip|restore|bring|drop|ignore|remove|assign|reassign|send|set"
          r"|move|push|edit|rename|put|due")
_SPLIT = re.compile(rf"(?:^|\s*[,;.]\s*|\s+and\s+|\s+then\s+|\s+also\s+)(?=(?:please\s+)?(?:{_VERBS})\b)", re.I)
_NUMS = r"(?:(?:numbers?|items?|#)\s*)?(\d+(?:\s*(?:,|and|&|\+)\s*\d+)*)"


def _numbers(text: str) -> list[int]:
    return [int(n) for n in re.findall(r"\d+", text)]


def _fm(pattern: str, text: str):
    return re.fullmatch(pattern, text, re.I)


def _parse_clause(c: str) -> dict | None:
    """One spoken command -> {"op", ...}; None when it is not one of the known shapes. Case of names is kept."""
    c = " ".join(c.strip().replace("’", "'").split())
    c = re.sub(r"^(?:please|ok|okay|yes|and|now)\s+", "", c, flags=re.I).strip(" .!")
    if not c:
        return {"op": "noop"}
    if _fm(r"(?:do|run|approve|go ahead with|create)\s+(?:all|everything|them all|all of them|the rest)", c):
        return {"op": "do", "numbers": "all"}
    m = _fm(rf"(?:do|run|approve|go ahead with|create)\s+{_NUMS}", c)
    if m:
        return {"op": "do", "numbers": _numbers(m.group(1))}
    m = _fm(rf"(?:unskip|un-skip|restore|bring back|undo (?:the )?skip(?:ping)?(?: of)?)\s+{_NUMS}", c)
    if m:
        return {"op": "unskip", "numbers": _numbers(m.group(1))}
    m = _fm(rf"(?:skip|drop|ignore|remove|delete)\s+{_NUMS}", c)
    if m:
        return {"op": "skip", "numbers": _numbers(m.group(1))}
    if _fm(r"(?:skip|drop|ignore)\s+(?:all|everything)", c):
        return {"op": "skip", "numbers": "all"}
    m = _fm(rf"send\s+{_NUMS}", c)
    if m:
        return {"op": "send", "numbers": _numbers(m.group(1))}
    m = _fm(r"send\s+(?:number\s+|item\s+|#)?(\d+)\s+(?:to|as|in|into|over to)\s+(.+)", c)
    if m:
        target = target_from_words(m.group(2))
        field = {"target": target} if target else {"detail": m.group(2).strip()}
        return {"op": "edit", "n": int(m.group(1)), "fields": field}
    m = _fm(r"(?:assign|reassign|give)\s+(?:number\s+|item\s+|#)?(\d+)\s+to\s+(.+)", c)
    if m:
        return {"op": "edit", "n": int(m.group(1)), "fields": {"owner": m.group(2).strip()}}
    m = _fm(r"make\s+(?:number\s+|item\s+|#)?(\d+)\s+(.+)", c)
    if m:
        what = re.sub(r"^(?:it\s+)?(?:a|an|into|to be)\s+", "", m.group(2), flags=re.I)
        target = target_from_words(what)
        if target:
            return {"op": "edit", "n": int(m.group(1)), "fields": {"target": target}}
    m = _fm(r"(?:set|put|move|push|change|make)\s+(?:the\s+)?(?:due(?: date| day)?\s+(?:of|for|on)\s+)?"
            r"(?:number\s+|item\s+|#)?(\d+)\s+(?:due|to|for|by|on)\s+(.+)", c)
    if m and items_store.resolve_due(m.group(2), _today()):
        return {"op": "edit", "n": int(m.group(1)), "fields": {"due": m.group(2)}}
    m = _fm(r"(?:change|set|edit|rename)\s+(?:number\s+|item\s+|#)?(\d+)\s+(?:to|into|as)\s+(.+)", c)
    if m:
        x, n = m.group(2).strip(), int(m.group(1))
        target = target_from_words(x)
        if target and len(x.split()) <= 3:
            return {"op": "edit", "n": n, "fields": {"target": target}}
        if re.fullmatch(r"[#@][\w-]+", x):
            return {"op": "edit", "n": n, "fields": {"detail": x}}
        return {"op": "edit", "n": n, "fields": {"text": x}}
    m = _fm(r"due\s+(?:of\s+|for\s+)?(\d+)\s+(.+)", c)
    if m and items_store.resolve_due(m.group(2), _today()):
        return {"op": "edit", "n": int(m.group(1)), "fields": {"due": m.group(2)}}
    return None


def parse_voice(words: str) -> tuple[list[dict], list[str]]:
    """-> (commands, clauses nothing here understood)."""
    parts = [p for p in _SPLIT.split(" ".join(str(words or "").split())) if p and p.strip()]
    cmds, unknown = [], []
    for part in parts:
        cmd = _parse_clause(part)
        if cmd is None:
            unknown.append(part)
        elif cmd["op"] != "noop":
            cmds.append(cmd)
    return cmds, unknown


_VOICE_PROMPT = """The user is reviewing the numbered action items of a meeting and said something about them.
Turn it into commands. Items:
{items}
Today is {today}. Said: "{words}"
Commands (JSON list): {{"op": "do", "numbers": [1,3] or "all"}} | {{"op": "skip", "numbers": [..]}} | {{"op": "unskip", "numbers": [..]}} (bring a skipped item back) |
{{"op": "send", "numbers": [..]}} (send a waiting draft) |
{{"op": "edit", "n": 2, "fields": {{"due": "Friday", "owner": "Sam", "target": "linear", "text": "...", "detail": "..."}}}}
target is one of {targets}. Only fields the user said. If the words are not about these items reply [].
Reply with the JSON list only."""


def _llm_commands(folder, words: str) -> list[dict]:
    from mint.core import llm
    rows = "\n".join(f"{i['n']}. {i['text']} (owner {i['owner'] or '?'}, due {i['due'] or '-'}, to {i['target']})"
                     for i in items_store.items(folder) if i["status"] not in ("skipped",))
    try:
        data = llm.think(_VOICE_PROMPT.format(items=rows, today=_today().isoformat(), words=words,
                                              targets=", ".join(items_store.allowed_targets())),
                         json=True, kind="meeting review voice")
    except Exception:
        log.info("voice llm failed", exc_info=True)
        return []
    data = data.get("commands") if isinstance(data, dict) else data
    out = []
    for c in data if isinstance(data, list) else []:
        if isinstance(c, dict) and c.get("op") in ("do", "skip", "unskip", "send", "edit"):
            out.append(c)
    return out


def _coerce_numbers(raw) -> list[int] | str:
    """Item numbers from whatever the model or the tool gave: 3, "3", "1,3", "1 and 3", [1, "3"], ["1,3"], "all"."""
    if raw is None or isinstance(raw, bool):
        return []
    if isinstance(raw, (list, tuple, set)):
        out: list[int] = []
        for x in raw:
            got = _coerce_numbers(x)
            if got == "all":
                return "all"
            out += [n for n in got if n not in out]
        return out
    if isinstance(raw, (int, float)):
        return [int(raw)]
    text = str(raw).strip().lower()
    if text in ("all", "everything", "*", "them all", "all of them", "the rest"):
        return "all"
    return _numbers(text)


def _resolve_numbers(folder, numbers, statuses=("suggested", "failed", "expired")) -> list[int]:
    got = _coerce_numbers(numbers)
    if got == "all":
        return [i["n"] for i in items_store.items(folder) if i["status"] in statuses and i["target"] != "none"]
    return got


def apply_voice(folder, words: str) -> str:
    """"do 1 and 3, change 2 to Friday, skip 4": edits, skips and un-skips first (in the order said), then the ones
    to do ("do all" is worked out after all of those, so it never takes what was just skipped), then sends.
    -> what was done, line by line (DONE / DRAFT / FAILED / NOT DONE)."""
    folder = Path(folder)
    expire(folder)
    cmds, unknown = parse_voice(words)
    if unknown:
        extra = _llm_commands(folder, " ".join(unknown) if cmds else words)
        if extra:
            cmds += extra
        else:
            if not cmds:
                return (f"NOT DONE: I could not tell what to do with the items from \"{_short(words, 100)}\". Say "
                        "for example: do 1 and 3, change 2 to Friday, skip 4, make 3 a Linear ticket.")
            cmds.append({"op": "unknown", "clauses": unknown})
    out, doing, sending = [], [], []
    for c in cmds:
        op = c.get("op")
        if op == "edit":
            fields = c.get("fields") if isinstance(c.get("fields"), dict) else {}
            n = c.get("n")
            out.append(edit(folder, n, **fields) if n is not None else "NOT DONE: which item number?")
        elif op == "skip":
            out.append(skip(folder, _resolve_numbers(folder, c.get("numbers"))))
        elif op == "unskip":
            out.append(unskip(folder, _coerce_numbers(c.get("numbers")) or []))
        elif op == "do":
            doing.append(c.get("numbers"))
        elif op == "send":
            sending.append(c.get("numbers"))
        elif op == "unknown":
            out.append("NOT DONE: I did not understand: " + "; ".join(c["clauses"]))
    todo: list = []
    for spec in doing:
        todo += [n for n in _resolve_numbers(folder, spec) if n not in todo]
    if todo:
        out += run(folder, todo)
    elif doing:
        out.append("NOT DONE: nothing left to do - the items are done, skipped or have no action.")
    for spec in sending:
        for n in _resolve_numbers(folder, spec, statuses=("approved",)):
            out.append(send(folder, n))
    return "\n".join(x for x in out if x) or "NOT DONE: nothing to do."


# --- looking at it -----------------------------------------------------------------------------------------------

def summary_text(folder) -> str:
    folder = Path(folder)
    rows = items_store.items(folder)
    head = f"Action items of '{items_store.meeting_title(folder)}' ({items_store.meeting_date(folder):%a %-d %b}):"
    if not rows:
        return head + " none."
    lines = []
    for i in rows:
        bits = [i["owner"] or "no owner", f"due {_human_due(i['due'])}" if i["due"] else "no due day",
                f"-> {APP_NAME.get(i['target'], i['target'])}", i["status"]]
        extra = f" [{i['receipt']}]" if i.get("receipt") else (f" [{i['error']}]" if i.get("error") else "")
        lines.append(f"{i['n']}. {i['text']} ({', '.join(bits)}){extra}")
    return head + "\n" + "\n".join(lines)


def ensure_extracted(folder) -> None:
    """Read the notes for action items - always, also when items.json exists (items found live during the call
    must not block the notes' own). extract() never duplicates and never touches an edit or a status; when the
    notes have not changed since the last read nothing is asked of the model again."""
    try:
        if not items_store.extracted_current(folder):
            items_store.extract(folder)
    except Exception:
        log.exception("extracting action items")


def open_review(folder) -> str:
    """After the call: find the items (if not found yet) and show the panel. Where the panel cannot be shown (no
    window system here, or Settings turned it off) a notification and a text summary stand in for it."""
    folder = Path(folder)
    ensure_extracted(folder)
    expire(folder)
    rows = [i for i in items_store.items(folder) if i["status"] in ("suggested", "approved", "failed", "expired")]
    if not rows:
        return f"NOT DONE: '{items_store.meeting_title(folder)}' has no action items to review."
    shown = False
    if _pref("meeting_review_panel", True):
        try:
            from mint.ui import meeting_review_window
            shown = bool(meeting_review_window.show(folder))
        except Exception:
            log.info("review panel unavailable", exc_info=True)
    text = summary_text(folder)
    if not shown:
        try:
            from mint.tools import everyday as skills
            skills.notify(f"{len(rows)} action items: {_short(items_store.meeting_title(folder), 40)}",
                          "Say 'do 1 and 3' or 'skip 2' to act on them.")
        except Exception:
            log.info("review notification failed", exc_info=True)
        return f"DONE: showed a notification (no panel). {text}"
    return f"DONE: opened the review panel with {len(rows)} item(s). {text}"


def run_async(folder, ids, done=None) -> threading.Thread:
    """For the panel: `run` on a worker thread; done(lines) is called when it ends."""
    def go():
        lines = run(folder, ids)
        if done:
            done(lines)
    th = threading.Thread(target=go, daemon=True, name="meeting-review-run")
    th.start()
    return th


# --- the tool ------------------------------------------------------------------------------------------------------

PROMPT = """Meeting action items: after a recorded call Mint finds its action items and shows a review panel. \
"show / open the action items", "review the meeting" -> meeting_review action=open (the latest meeting, or which= \
the one the user names). What the user says about the items by number - "do 1 and 3", "do all", "change 2 to \
Friday", "make 3 a Linear ticket", "assign 1 to Sam", "skip 4", "send 2 to Notion" - goes whole into \
meeting_review action=voice words=<their words> (it does them). Or action=do numbers="1,3"|"all", edit n= with \
text/due/owner/target/detail, edit_draft n= with to/subject/body, skip numbers=, unskip numbers= (a skipped item \
is never done until it is un-skipped), list (read them out). Nothing is done until the user says do / yes. \
Slack and email items only make a DRAFT first: read it to the user and send only after they say send (action=send \
n=) - never send on your own."""


def declarations():
    from google.genai import types
    S = types.Type.STRING

    def s(desc):
        return types.Schema(type=S, description=desc)
    return [types.FunctionDeclaration(
        name="meeting_review",
        description=("The action items of a recorded meeting: open (show the review panel), list, do (the numbers "
                     "or all: reminders, calendar, connected apps, agents; Slack/email only make a draft), send (the "
                     "second approval of a draft), edit (n + text/due/owner/target/detail), edit_draft (n + to/subject/body of a "
                     "waiting draft), skip, unskip (bring a skipped item back), voice (the user's "
                     "words: 'do 1 and 3, change 2 to Friday, skip 4')."),
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "action": types.Schema(type=S, enum=["open", "list", "do", "send", "edit", "edit_draft", "skip", "unskip",
                                                 "voice"]),
            "which": s("the meeting as the user said it ('the Acme call', 'yesterday's standup'); default the latest"),
            "numbers": s("do/skip/send: item numbers like '1,3', or 'all'"),
            "n": types.Schema(type=types.Type.INTEGER, description="edit / send: the item number"),
            "text": s("edit: new wording"), "due": s("edit: a day ('Friday', '2026-12-12'; '' clears it)"),
            "owner": s("edit: who ('Sam', 'me')"),
            "target": s("edit: reminders, calendar, linear, notion, todoist, jira, slack, email, agent, note, none"),
            "detail": s("edit: team / project / channel / recipient"),
            "to": s("edit_draft: the channel or address the waiting draft goes to"),
            "subject": s("edit_draft: the email subject"), "body": s("edit_draft: the message text"),
            "words": s("voice: what the user said about the items")},
            required=["action"]))]


def _numbers_arg(args: dict) -> list[int] | str:
    raw = args.get("numbers")
    return _coerce_numbers(raw if raw is not None else args.get("n"))


def _first_n(args: dict) -> int | None:
    got = _coerce_numbers(args.get("n") if args.get("n") is not None else args.get("numbers"))
    return got[0] if isinstance(got, list) and got else None


def tool(args: dict) -> str:
    action = str(args.get("action") or "list").lower()
    folder = _folder_of(args.get("which") or "last")
    if folder is None:
        return "FAILED: no recorded meeting matches that."
    if action == "open":
        return open_review(folder)
    ensure_extracted(folder)
    if action == "list":
        expire(folder)
        return summary_text(folder)
    if action == "voice":
        return apply_voice(folder, str(args.get("words") or ""))
    if action == "do":
        nums = _resolve_numbers(folder, _numbers_arg(args))
        if not nums:
            return "NOT DONE: say which items (numbers, or all)."
        lines = run(folder, nums)
        return "\n".join(lines)
    if action == "send":
        nums = _resolve_numbers(folder, _numbers_arg(args), statuses=("approved",))
        if not nums:
            return "NOT DONE: no draft is waiting to be sent (or say which number)."
        return "\n".join(send(folder, n) for n in nums)
    if action == "skip":
        nums = _resolve_numbers(folder, _numbers_arg(args))
        return skip(folder, nums) if nums else "NOT DONE: say which items to skip."
    if action == "unskip":
        nums = _numbers_arg(args)
        nums = [i["n"] for i in items_store.items(folder) if i["status"] == "skipped"] if nums == "all" else nums
        return unskip(folder, nums) if nums else "NOT DONE: say which skipped items to bring back."
    if action == "run_held":
        return "\n".join(run_held(folder)) or "NOT DONE: nothing is waiting for the call to end."
    if action == "edit_draft":
        n = _first_n(args)
        if n is None:
            return "NOT DONE: which item number?"
        return edit_draft(folder, n, **{k: args.get(k) for k in ("to", "subject", "body") if args.get(k) is not None})
    if action == "edit":
        n = _first_n(args)
        if n is None:
            return "NOT DONE: which item number?"
        fields = {k: args.get(k) for k in ("text", "due", "owner", "target", "detail") if args.get(k) is not None}
        return edit(folder, n, **fields)
    return "FAILED: unknown action."


HANDLERS = {"meeting_review": tool}
