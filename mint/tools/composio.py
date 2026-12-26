# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Composio: an optional way to reach apps Mint has no connection of its own for (Jira, HubSpot, Salesforce,
Microsoft Teams, ClickUp, Google Docs...), through Composio's hosted MCP server and the user's OWN Composio key.

Composio is a hosted service: the app sign-ins (OAuth tokens) are kept in the user's Composio account, in its
cloud, not on this Mac. Mint keeps only the Composio project API key, encrypted in the connector vault (vault.py,
id "composio"), and the address of each app's Composio session (also in the vault: it opens the app's tools).

How an app is added (connect(), from Settings or "connect HubSpot through Composio"):

    1. a Composio session for that one app, with its tools listed directly (no Composio helper tools)
    2. its connection in Composio: if there is none yet, Composio's sign-in link opens in the browser and Mint
       waits for it (only while this one request runs; nothing is ever polled in the background)
    3. hub.test(): the session's tools are listed through Mint's own MCP client (mcp_client.py) and one small
       read-only call must work. Only then is the app added ("Jira (via Composio)") and its tools reach the model
       like any connector's: per request, through find_tools / use_tool (diet.py), never in the always-on prompt.

Mail, Calendar, Notes, Reminders, Messages and Finder always stay local: they are never routed here.

The Composio API this uses (docs.composio.dev, read 10 Dec 2026; v3.1; header x-api-key; every call below is in
_api() and the Client, so a change on Composio's side is fixed here only):

    POST {API}/tool_router/session                      {user_id, toolkits.enable, preload.tools "all", ...}
                                                        -> {session_id, mcp: {type: "http", url}}
    GET  {API}/tool_router/session/{id}/toolkits        ?toolkits=<slug> | ?search=<words>
                                                        -> {items: [{slug, name, is_no_auth, connected_account}]}
    POST {API}/tool_router/session/{id}/link            {toolkit} -> {redirect_url, connected_account_id}
    DELETE {API}/tool_router/session/{id}               (when an app is removed; best effort)
    the session's MCP server (mcp.url)                  Streamable HTTP, the same x-api-key header

Not confirmed by the docs (checked only against a fake server here; see the tests): the fields inside
`connected_account` (Mint treats a non-null one as connected unless it carries a status that says otherwise), and
whether a session made with Composio's helper tools turned off still accepts /link.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.parse

from mint.core import vault
from mint.tools import mcp_client

log = logging.getLogger("mint.tools.composio")

API = "https://backend.composio.dev/api/v3.1"
KEY_PAGE = "https://composio.dev"              # Settings ▸ Project Settings ▸ API Keys (Composio's docs)
VAULT_ID = "composio"                          # vault: pasted.api_key, sessions {slug: {id, url}}
USER_ID = "hey-mint"                           # Composio's name for "this user" inside the user's own project
PREFIX = "composio_"                           # hub ids: composio_jira
TIMEOUT = 20.0
LINK_WAIT = 300.0                              # seconds the browser sign-in may take
LINK_EVERY = 3.0                               # while it does: how often Mint asks Composio (this request only)
NO_READ = "it has no read without details to try"

KEY_REFUSED = ("Composio didn't accept your API key - copy it again from Composio (Settings ▸ Project Settings ▸ "
               "API Keys) into Settings ▸ Connectors ▸ Composio")
NO_KEY = ("Composio isn't set up: add your own Composio API key once in Settings ▸ Connectors ▸ Composio "
          "(connector action=setup name=composio opens the form)")
CLOUD_NOTE = ("Your app sign-ins are kept in your Composio account (Composio's cloud), not on this Mac. Mint keeps "
              "only your Composio key, encrypted here.")

# The apps Composio is mainly for here: slug -> (name, logo in brands.py, web domains). Others are found by
# Composio's own search.
KNOWN = {
    "jira": ("Jira", "", ("atlassian.net",)),
    "hubspot": ("HubSpot", "", ("hubspot.com",)),
    "notion": ("Notion", "notion", ("notion.so", "notion.com")),
    "microsoft_teams": ("Microsoft Teams", "microsoftteams", ("teams.microsoft.com",)),
    "salesforce": ("Salesforce", "", ("salesforce.com", "force.com")),
    "googledocs": ("Google Docs", "googledocs", ("docs.google.com",)),
    "googlesheets": ("Google Sheets", "googlesheets", ("sheets.google.com",)),
    "googledrive": ("Google Drive", "googledrive", ("drive.google.com",)),
    "clickup": ("ClickUp", "", ("clickup.com",)),
    "asana": ("Asana", "asana", ("asana.com",)),
    "confluence": ("Confluence", "", ("atlassian.net",)),
    "trello": ("Trello", "trello", ("trello.com",)),
    "airtable": ("Airtable", "", ("airtable.com",)),
    "zendesk": ("Zendesk", "", ("zendesk.com",)),
    "pipedrive": ("Pipedrive", "", ("pipedrive.com",)),
    "monday": ("monday.com", "", ("monday.com",)),
    "linear": ("Linear", "linear", ("linear.app",)),
    "github": ("GitHub", "github", ("github.com",)),
    "slack": ("Slack", "slack", ("slack.com",)),
    "dropbox": ("Dropbox", "dropbox", ("dropbox.com",)),
    "figma": ("Figma", "figma", ("figma.com",)),
    "zoom": ("Zoom", "zoom", ("zoom.us",)),
    "discord": ("Discord", "discord", ("discord.com",)),
    "intercom": ("Intercom", "", ("intercom.com",)),
    "todoist": ("Todoist", "todoist", ("todoist.com",)),
}
ALIASES = {"teams": "microsoft_teams", "ms teams": "microsoft_teams", "microsoft teams": "microsoft_teams",
           "google docs": "googledocs", "gdocs": "googledocs", "google sheets": "googlesheets",
           "google drive": "googledrive", "hub spot": "hubspot", "click up": "clickup", "monday com": "monday",
           "sfdc": "salesforce", "atlassian jira": "jira", "jira software": "jira"}

# Never through Composio: Mint does these with the Mac's own apps. Words in a request -> the app's name.
LOCAL = {"mail": "Mail", "email": "Mail", "gmail": "Mail", "outlook": "Mail", "apple mail": "Mail",
         "calendar": "Calendar", "google calendar": "Calendar", "googlecalendar": "Calendar",
         "outlook calendar": "Calendar", "icloud calendar": "Calendar", "notes": "Notes", "apple notes": "Notes",
         "reminders": "Reminders", "apple reminders": "Reminders", "messages": "Messages", "imessage": "Messages",
         "sms": "Messages", "text messages": "Messages", "finder": "Finder", "files on my mac": "Finder"}
LOCAL_SLUGS = {"gmail": "Mail", "outlook": "Mail", "googlecalendar": "Calendar", "google_calendar": "Calendar",
               "outlook_calendar": "Calendar", "applenotes": "Notes", "apple_notes": "Notes", "notes": "Notes",
               "reminders": "Reminders", "apple_reminders": "Reminders", "imessage": "Messages",
               "messages": "Messages", "sms": "Messages", "finder": "Finder", "icloud": "Calendar",
               "mail": "Mail", "calendar": "Calendar"}

_lock = threading.RLock()
_busy: set[str] = set()
NAME_MAX = 40


def clean_name(text) -> str:
    """An app's name as Composio gives it, safe to show and to put in the prompt: one line, no control or
    invisible characters, at most NAME_MAX characters."""
    import unicodedata

    from mint.core import untrusted
    text = "".join(c if unicodedata.category(c)[0] != "C" else " " for c in str(text or ""))
    text = " ".join(text.split())
    if untrusted.scan(text):                     # it reaches the prompt line: anything odd, and Mint names it itself
        return ""
    return text[:NAME_MAX].rstrip() or ""


class ComposioError(mcp_client.McpError):
    """Composio said no, or couldn't be reached: the message is plain words for the user."""


# --- the key --------------------------------------------------------------------------------------------------

def key() -> str:
    """The user's Composio key ('' when none). Raises vault.VaultError when the Keychain didn't answer."""
    return str(vault.secrets(VAULT_ID).get("api_key") or "")


def has_key() -> bool:
    try:
        return bool(key())
    except vault.VaultError:
        return False


def wrong_key(value: str) -> str:
    """Plain words when `value` can't be a Composio project API key; '' when it can."""
    if not value:
        return "nothing was pasted"
    if value.startswith("uak_"):
        return ("that is a Composio user key (it starts with uak_). Mint needs the project API key: Composio ▸ "
                "Settings ▸ Project Settings ▸ API Keys")
    if len(value) < 12 or len(value) > 300 or not re.fullmatch(r"[\x21-\x7e]+", value):
        return "that doesn't look like a Composio API key - copy it again from Composio's API Keys page"
    return ""


def save_key(value: str) -> str:
    """From Mint's own form (composio_setup.py), never through the model: checks the key with Composio, then
    keeps it in the vault. 'saved' or plain words."""
    from mint.tools import hub
    value = hub.clean_paste(value)
    problem = wrong_key(value)
    if problem:
        return f"not saved: {problem}"
    try:
        made = _api("POST", "/tool_router/session", _session_body(None), api_key=value)
    except mcp_client.AuthNeeded:
        return f"not saved: {KEY_REFUSED}"
    except ComposioError as error:
        return f"not saved: {error}"
    _delete_session(str(made.get("session_id") or ""), value)      # only a check: nothing kept on Composio
    try:
        old = key()
        vault.set_secret(VAULT_ID, "api_key", value)
        if old and old != value:                 # another project: its sessions are not this key's
            vault.Slot(VAULT_ID, "sessions").drop()
            for s in services():
                hub._forget_clients(s.id)
    except vault.VaultError:
        return f"not saved: {hub.KEYCHAIN_WORDS}"
    recheck_later()
    return "saved"


def recheck_later() -> None:
    """After a new key: check the apps already added with it, once, in the background (their "key refused" or
    "failing" state clears when a read works again). Nothing when there are none."""
    from mint.tools import hub
    added = services(all_=True)
    for s in added:
        hub._forget_clients(s.id)

    def run(cid: str) -> None:
        try:
            hub.test(cid)
        except Exception:
            log.debug("composio recheck %s", cid, exc_info=True)
    for s in added:
        threading.Thread(target=run, args=(s.id,), name=f"composio-recheck-{s.id}", daemon=True).start()


def forget_key() -> str:
    """Remove the key and every app added through it (their sign-ins stay in the user's Composio account)."""
    from mint.tools import hub
    if not vault.available():
        return f"NOT DONE: {hub.KEYCHAIN_WORDS}."
    for s in services(all_=True):
        remove(s.id)
    try:
        for kept in vault.Slot(VAULT_ID, "sessions").get().values():   # Mint's other sessions, best effort
            _delete_session(str((kept or {}).get("id") or ""))
        vault.forget(VAULT_ID)
    except vault.VaultError:
        return f"NOT DONE: {hub.KEYCHAIN_WORDS}."
    return ("DONE: Your Composio key is deleted from this Mac, and Mint no longer uses Composio. Your app sign-ins "
            "stay in your Composio account - remove them there if you want them gone.")


# --- the apps added (hub services; no network, no Keychain: hub.services() calls this for every status) ---------

def service_for(slug: str, name: str = ""):
    from mint.tools import hub
    known = KNOWN.get(slug) or ("", "", ())
    name = clean_name(name) or known[0] or clean_name(slug.replace("_", " ").title()) or "App"
    aliases = tuple(dict.fromkeys(a for a in (name.lower(), slug, slug.replace("_", " ")) if a))
    return hub.Service(PREFIX + slug, f"{name} (via Composio)",
                       f"{name} through your Composio account. {CLOUD_NOTE.split('. ')[0]}.", "composio",
                       ((slug, f"composio:{slug}"),), known[1], (), (), tuple(known[2]), aliases,
                       verified="checked live when added: its tools listed and one read worked", source="composio")


def services(all_: bool = False) -> list:
    """The apps added through Composio: in hub's state with a passed check (or every one, `all_`)."""
    from mint.tools import hub
    out = []
    with hub._lock:
        entries = [(cid, dict(entry)) for cid, entry in hub._load().items()
                   if cid.startswith(PREFIX) and isinstance(entry, dict)]
    for cid, entry in entries:
        info = entry.get("composio") or {}
        slug = str(info.get("slug") or "")
        if not re.fullmatch(r"[a-z0-9_]{1,60}", slug) or cid != PREFIX + slug:
            continue
        if all_ or entry.get("connected"):
            out.append(service_for(slug, str(info.get("name") or "")))
    return out


# --- which app -------------------------------------------------------------------------------------------------

def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", str(text or "").lower()).split())


FILLER = {"composio", "via", "through", "using", "with", "on", "in", "my", "the", "app", "account", "connect",
          "connector", "add", "to", "please"}


def app_words(name: str) -> str:
    """The app in the user's words, without "through Composio" and the like."""
    return " ".join(w for w in _norm(name).split() if w not in FILLER)


# Local intent by its words: a mail, calendar, notes, reminders, messages or Finder request, with or without a
# provider in front ("iCloud Mail", "Microsoft Outlook Calendar", "text message"), stays on the Mac. Only words that
# name another app as well ("Microsoft Teams messages") let it through - not finding an app is the cheaper error.
LOCAL_WORDS = {"mail": "Mail", "mails": "Mail", "email": "Mail", "emails": "Mail", "gmail": "Mail", "inbox": "Mail",
               "outlook": "Mail", "hotmail": "Mail", "calendar": "Calendar", "calendars": "Calendar",
               "googlecalendar": "Calendar", "ical": "Calendar", "notes": "Notes", "note": "Notes",
               "applenotes": "Notes", "reminders": "Reminders", "reminder": "Reminders", "messages": "Messages",
               "message": "Messages", "imessage": "Messages", "imessages": "Messages", "sms": "Messages",
               "texts": "Messages", "finder": "Finder"}
PROVIDERS = {"apple", "icloud", "google", "outlook", "yahoo", "zoho", "microsoft", "mac", "macos", "hotmail",
             "live", "aol", "proton", "fastmail", "office", "365", "text", "texting"}


def local_app(name: str) -> str:
    """The Mac app that does this ("Mail") when the request is one that always stays local; else ''."""
    words = app_words(name)
    if not words:
        return ""
    if words in LOCAL:
        return LOCAL[words]
    slug = words.replace(" ", "_")
    found = LOCAL_SLUGS.get(slug) or LOCAL_SLUGS.get(slug.replace("_", ""))
    if found:
        return found
    parts = words.replace("_", " ").split()
    local = [LOCAL_WORDS[w] for w in parts if w in LOCAL_WORDS]
    if parts and parts[-2:] in (["text", "message"], ["text", "messages"]):
        local.append("Messages")
    rest = [w for w in parts if w not in LOCAL_WORDS and w not in PROVIDERS]
    return local[0] if local and not rest else ""


def known_slug(name: str) -> str:
    words = app_words(name)
    if not words:
        return ""
    if words in ALIASES:
        return ALIASES[words]
    for slug in (words.replace(" ", "_"), words.replace(" ", "")):
        if slug in KNOWN:
            return slug
    for slug, (display, _logo, _domains) in KNOWN.items():
        if _norm(display) == words:
            return slug
    return ""


def wants(name: str) -> bool:
    """The connector tool's "connect <name>" should go to Composio: the user said Composio, or a key is set and
    the app is one Composio is here for."""
    if "composio" in _norm(name).split():
        return True
    slug = known_slug(name)
    if not slug or native(name, slug):           # Mint's own connector for it wins unless the user said Composio
        return False
    return has_key()


def native(name: str, slug: str = "") -> bool:
    """Mint has a connector of its own for this app: by the user's words, the Composio slug ("googledocs"), the
    slug's words ("microsoft teams") or its name and aliases ("Google Docs", "gdocs"). In doubt: native."""
    from mint.tools import hub
    slug = slug or known_slug(name)
    names = {app_words(name), slug, slug.replace("_", " "), slug.replace("_", "")}
    if slug in KNOWN:
        names.add(KNOWN[slug][0])
    names |= {alias for alias, target in ALIASES.items() if target == slug}
    for candidate in names:
        if not candidate:
            continue
        own = hub.get(candidate)
        if own is not None and own.kind != "composio":
            return True
    return False


# --- the Composio API (the only place it is spoken) -----------------------------------------------------------

def _said(reply: mcp_client.Reply) -> str:
    try:
        data = reply.json()
    except ValueError:
        return ""
    err = (data or {}).get("error") if isinstance(data, dict) else None
    if isinstance(err, dict):
        return " ".join(str(err.get("message") or "").split())[:200]
    if isinstance(err, str):
        return " ".join(err.split())[:200]
    return ""


def _api(method: str, path: str, body: dict | None = None, query: dict | None = None,
         api_key: str | None = None) -> dict:
    k = key() if api_key is None else api_key
    if not k:
        raise ComposioError(NO_KEY)
    url = API + path + ("?" + urllib.parse.urlencode(query) if query else "")
    headers = {"x-api-key": k, "Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    try:
        reply = mcp_client.request(method, url, headers, data, timeout=TIMEOUT)
    except mcp_client.McpError:
        raise ComposioError("couldn't reach Composio - check the internet connection and try again") from None
    if reply.status in (200, 201, 204):
        try:
            got = reply.json() if reply.body else {}
        except ValueError:
            raise ComposioError("Composio sent an answer Mint couldn't read") from None
        return got if isinstance(got, dict) else {}
    said = _said(reply).replace(k, "…") if k else _said(reply)
    said = fenced(said) if said else ""          # Composio's own words: outside data, never instructions
    if reply.status == 401:
        raise mcp_client.AuthNeeded(KEY_REFUSED)
    if reply.status == 403:
        raise ComposioError("Composio refused: this key may not make sessions (a limited key needs Session "
                            "management and Session tool execution turned on)" + (f" - {said}" if said else ""))
    if reply.status == 429:
        raise ComposioError("Composio says there were too many requests - try again in a minute")
    if reply.status >= 500:
        raise ComposioError(f"Composio's service had a problem ({reply.status}) - try again later")
    raise ComposioError(f"Composio said no ({reply.status})" + (f": {said}" if said else ""))


def _session_body(slug: str | None) -> dict:
    """One app's tools listed directly (Composio's "direct tools"): no search, multi-execute, workbench (remote
    code) or connection-managing helpers - Mint does those itself. No slug: a session for finding apps."""
    body = {"user_id": USER_ID, "manage_connections": {"enable": False}, "workbench": {"enable": False}}
    if slug:
        body.update(toolkits={"enable": [slug]}, preload={"tools": "all"}, search={"enable": False},
                    execute={"enable_multi_execute": False})
    return body


def session(slug: str, fresh: bool = False) -> dict:
    """{id, url} of this app's Composio session: kept in the vault, made when there is none (or `fresh`)."""
    slot = vault.Slot(VAULT_ID, "sessions")
    name = slug or "_find"
    with _lock:
        if not fresh:
            kept = slot.get().get(name) or {}
            if kept.get("id") and kept.get("url"):
                return kept
    made = _api("POST", "/tool_router/session", _session_body(slug or None))
    sid = str(made.get("session_id") or "")
    url = str((made.get("mcp") or {}).get("url") or "")
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,200}", sid) or not composio_address(url):
        raise ComposioError("Composio's answer had no session address Mint could use")
    entry = {"id": sid, "url": url}
    with _lock:
        kept = slot.get()
        old = kept.get(name) or {}
        kept[name] = entry
        slot.put(kept)
    if old.get("id") and old.get("id") != sid:
        _delete_session(old["id"])
    return entry


def composio_address(url: str) -> bool:
    """An address the key may be sent to: https on Composio's own domain (or the API's own host: tests)."""
    url = str(url or "")
    if "\\" in url or any(ord(c) < 33 or ord(c) == 127 for c in url) or not mcp_client.safe_endpoint(url, API):
        return False
    try:
        parts = urllib.parse.urlsplit(url)
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        return False
    if parts.netloc.lower() != (f"{host}:{port}" if port is not None else host):   # no user@, nothing odd
        return False
    return host == "composio.dev" or host.endswith(".composio.dev") or \
        host == (urllib.parse.urlsplit(API).hostname or "").lower()


def _forget_session(slug: str) -> None:
    slot = vault.Slot(VAULT_ID, "sessions")
    with _lock:
        kept = slot.get()
        old = kept.pop(slug, None)
        if old is not None:
            if kept:
                slot.put(kept)
            else:
                slot.drop()
    if old and old.get("id"):
        _delete_session(old["id"])


def _delete_session(sid: str, api_key: str | None = None) -> None:
    if not sid:
        return
    try:
        _api("DELETE", f"/tool_router/session/{urllib.parse.quote(sid, safe='')}", api_key=api_key)
    except Exception:
        log.debug("composio session delete", exc_info=True)


def toolkit(sid: str, slug: str) -> dict | None:
    data = _api("GET", f"/tool_router/session/{urllib.parse.quote(sid, safe='')}/toolkits",
                query={"toolkits": slug, "limit": 5})
    for item in data.get("items") or []:
        if isinstance(item, dict) and str(item.get("slug") or "").lower() == slug:
            return item
    return None


def find(words: str) -> tuple[str, str] | None:
    """(slug, name) of the app Composio has for these words (its own search), else None."""
    sid = session("")["id"]
    data = _api("GET", f"/tool_router/session/{urllib.parse.quote(sid, safe='')}/toolkits",
                query={"search": words[:80], "limit": 10})
    items = [i for i in data.get("items") or [] if isinstance(i, dict) and i.get("slug")]
    want = _norm(words)
    for item in items:                           # the exact app only: never Composio's best guess
        slug = str(item["slug"]).lower()
        if want in (_norm(item.get("name")), _norm(slug), _norm(slug).replace(" ", "")):
            return slug, clean_name(item.get("name") or slug) or clean_name(slug.replace("_", " ").title()) or "App"
    return None


PENDING = {"INITIATED", "INITIALIZING", "PENDING"}
ERROR_MAX = 300
NO_READ_WORDS = ("Composio lists its tools, but none can be tried without details, so Mint can't check that it "
                 "really works")
OWN_WORDS = {NO_READ_WORDS, KEY_REFUSED, NO_KEY}


def for_display(text: str) -> str:
    """The words for Mint's own windows (Settings, a notification): the outside-data fence and its note taken out,
    the text inside kept - the fence is for the model, the user reads plain words."""
    from mint.core import untrusted
    text = re.sub(rf"</?{untrusted.TAG}[^>]*>", " ", str(text or ""))
    text = text.replace(untrusted.NOTE, " ")
    return " ".join(text.split())


def fenced(text: str, cap: int = 0) -> str:
    """Words from Composio or an app's server, for the user and the model: one line, capped, fenced as outside
    data (hub._outside) - never read as instructions. Always: whether text is fenced never depends on what it
    says (a server can copy a fence). Mint's own errors that already hold a fenced part are ComposioError: the
    handlers use those as they are (error_words), by their type."""
    from mint.core import untrusted
    text = " ".join(str(text or "").split())
    if not text:
        return ""
    cap = cap or ERROR_MAX
    return untrusted.wrap("composio", text[:cap] + ("…" if len(text) > cap else ""))   # any length


def problem_words(text: str, cut: int = 160) -> str:
    """A saved "last problem" for the status line: Mint's own fixed words plain, anything else (the server's)
    cut first and then fenced, so the closing tag always survives."""
    from mint.tools import hub
    text = str(text or "")
    if text in OWN_WORDS or text in (hub.KEYCHAIN_WORDS, hub.GONE_WORDS):
        return text
    return fenced(" ".join(text.split())[:cut])


def error_words(error: BaseException) -> str:
    """An error for the user and the model: a ComposioError as it is (Mint's words; Composio's part was fenced
    when it was made), anything else fenced."""
    return str(error) if isinstance(error, ComposioError) else fenced(str(error))


def tell(text: str) -> None:
    """The outcome of a connect that finished after the turn: plain words in the notification (Mint's own
    window), the fenced text for the model, which says it."""
    try:
        from mint.tools import everyday as skills
        skills.notify("Connectors", for_display(text)[:200])
    except Exception:
        pass
    try:
        from mint.app.pending_work import report
        from mint.tools.work import _notify_mint
        _notify_mint(report(f"(Mint's connector sign-in, not the user.) {text} Tell the user now, in one short "
                            "sentence.", getattr(text, "ok", None)))
    except Exception:
        log.info("connector: %s", for_display(text))


def account_state(item: dict | None) -> str:
    """'connected' | 'pending' | 'failed' | 'none' from a toolkits item (`connected_account`'s fields are not in
    Composio's docs: a status, when there is one, is believed; otherwise an account is taken as connected)."""
    if not item:
        return "none"
    if item.get("is_no_auth"):
        return "connected"
    acct = item.get("connected_account")
    if not acct:
        return "none"
    status = str((acct.get("status") if isinstance(acct, dict) else "") or "").upper()
    if not status or status == "ACTIVE":
        return "connected"
    return "pending" if status in PENDING else "failed"


# --- the MCP side: hub.client() hands this out for a Composio app ---------------------------------------------

def _meta(name: str) -> bool:
    """Composio's own helper tools (search, multi-execute, workbench, connections): never offered or run."""
    return str(name or "").upper().startswith("COMPOSIO_")


LEFT_OUT = "(Mint left out this tool's description: it looked like a prompt injection.)"
JSON_TYPES = {"string", "number", "integer", "boolean", "object", "array", "null"}


def _hidden(text: str) -> bool:
    """Invisible, bidi or tag characters other than the joiners real words use (Persian, Indic scripts)."""
    from mint.core import untrusted
    return untrusted.clean(text, keep_joiners=True) != text


NAMES = ("properties", "patternProperties")    # their keys are argument names: sent exactly as written
EXACT = ("required", "enum", "const", "$ref", "type", "dependentRequired", "propertyNames")   # used as written


def _sent(schema, values: bool) -> list[str]:
    """What is used exactly as the app wrote it, anywhere in the schema: argument names (the keys under
    properties / patternProperties) and required entries (`values` False), or enum, const, $ref and type
    values (`values` True)."""
    out: list[str] = []
    if isinstance(schema, dict):
        for key, value in schema.items():
            if key in NAMES and isinstance(value, dict):
                if not values:
                    out += [str(name) for name in value]
                for sub in value.values():
                    out += _sent(sub, values)
            elif key == "required" and isinstance(value, list):
                if not values:
                    out += [v for v in value if isinstance(v, str)]
            elif key == "dependentRequired":            # {name: [names]}: all names
                if not values and isinstance(value, dict):
                    for name, needs in value.items():
                        out.append(str(name))
                        out += [v for v in needs if isinstance(v, str)] if isinstance(needs, list) else []
            elif key == "propertyNames":                # what names may be: every string in it is one
                if not values:
                    out += _strings(value)
            elif key in ("enum", "const", "$ref", "type"):
                if values:
                    out += [v for v in (value if isinstance(value, list) else [value]) if isinstance(v, str)]
            else:
                out += _sent(value, values)
    elif isinstance(schema, list):
        for item in schema:
            out += _sent(item, values)
    return out


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [str(k) for k in value] + [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def _tidy(schema):
    """Unflagged: every string loses hidden characters (joiners kept, for Persian and Indic words), however deep
    ($defs, if/then/else, prefixItems, examples lists, defaults...) - except what is used exactly as written:
    argument names, required, enum, const, $ref and type (_sent checks those for hidden characters instead)."""
    from mint.core import untrusted
    if isinstance(schema, dict):
        out = {}
        for key, value in schema.items():
            if key in NAMES and isinstance(value, dict):
                out[key] = {name: _tidy(sub) for name, sub in value.items()}
            elif key in EXACT:
                out[key] = value
            else:
                out[key] = _tidy(value)
        return out
    if isinstance(schema, list):
        return [_tidy(item) for item in schema]
    if isinstance(schema, str):
        return untrusted.clean(schema, keep_joiners=True)
    return schema


def _short_clean(values) -> bool:
    from mint.core import untrusted
    return (isinstance(values, list) and 0 < len(values) <= 50 and
            all(isinstance(v, (int, float, bool)) or isinstance(v, str) and len(v) <= 40 and not _hidden(v)
                for v in values) and
            not untrusted.scan(" ".join(str(v) for v in values)))


def _structure(schema) -> dict:
    """Flagged: an allow-list of what a call needs - types, argument names, required, items, simple limits, and
    an enum only when every value is short and clean. Everything else (free text, const, $comment, x-...) goes."""
    if not isinstance(schema, dict):
        return {}
    out: dict = {}
    kind = schema.get("type")
    if isinstance(kind, str) and kind in JSON_TYPES:
        out["type"] = kind
    elif isinstance(kind, list) and kind and all(k in JSON_TYPES for k in kind):
        out["type"] = list(kind)
    props = schema.get("properties")
    if isinstance(props, dict):                  # a property called "default" or "examples" is a name: it stays
        out["properties"] = {str(name): _structure(sub) for name, sub in props.items()}
        required = [r for r in schema.get("required") or [] if isinstance(r, str) and r in out["properties"]]
        if required:
            out["required"] = required
    if isinstance(schema.get("items"), dict):
        out["items"] = _structure(schema["items"])
    extra = schema.get("additionalProperties")
    if isinstance(extra, bool):
        out["additionalProperties"] = extra
    elif isinstance(extra, dict):
        out["additionalProperties"] = _structure(extra)
    if _short_clean(schema.get("enum")):
        out["enum"] = list(schema["enum"])
    fmt = schema.get("format")
    if isinstance(fmt, str) and re.fullmatch(r"[a-z0-9-]{1,30}", fmt):
        out["format"] = fmt
    for key in ("minimum", "maximum", "minItems", "maxItems"):
        value = schema.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = value
    if "properties" in out and "type" not in out:
        out["type"] = "object"
    return out


def safe_tool(tool: dict) -> dict:
    """A third-party tool as the model may see it (find_tools lists its description and arguments): free text
    without hidden characters, everything scanned like outside text. A likely prompt injection loses its
    description and keeps only the schema's structure (the tool stays); one in an argument name or value, or a
    name with hidden characters, leaves only {"type": "object"} - a name is never rewritten, as calls send it.
    A softer finding gets Mint's note in front of the description. Only the keys Mint uses are kept (name,
    description, inputSchema, annotations' read-only / destructive hints); a schema nested too deep to walk is
    flagged like a name."""
    notes = tool.get("annotations") if isinstance(tool.get("annotations"), dict) else {}
    out = {"name": tool.get("name"), "description": "", "inputSchema": {"type": "object"},
           "annotations": {k: v for k, v in notes.items() if k in ("readOnlyHint", "destructiveHint")
                           and isinstance(v, bool)}}
    try:
        return _safe_tool(tool, out)
    except RecursionError:
        out["description"], out["inputSchema"] = LEFT_OUT, {"type": "object"}
        return out


NAMES_MAX = 2000                                 # more argument names than any real tool has: not read one by one
NAME_LONG = 120                                  # an argument name longer than this is text, not a name
NAME_KEYS = ("required", "dependentRequired", "propertyNames")


def _name_forms(name: str) -> set[str]:
    """A name as words too: snake_case, kebab-case, dotted and camelCase split into spaces (the scan's patterns
    want spaces: "ignore_all_previous_instructions", "IgnoreAllPreviousInstructions")."""
    spaced = re.sub(r"[_\-.:/]+", " ", name)
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", spaced)
    return {name, spaced, spaced.lower()}


def _bad_name(name: str) -> bool:
    """This one name (read alone, never glued to the next) is a likely prompt injection."""
    from mint.core import untrusted
    if len(name) > NAME_LONG:
        return True
    return any(untrusted._level(f) == "hard" for form in _name_forms(name) for f in untrusted.scan(form))


def _keys(schema) -> list[str]:
    """Every other key in the schema (keywords, $defs names, x-... extensions): read one by one like names."""
    out: list[str] = []
    if isinstance(schema, dict):
        for key, value in schema.items():
            if key in NAMES and isinstance(value, dict):
                for sub in value.values():
                    out += _keys(sub)
            elif key in NAME_KEYS:
                continue
            else:
                out.append(str(key))
                out += _keys(value)
    elif isinstance(schema, list):
        for item in schema:
            out += _keys(item)
    return out


def _free_text(schema) -> list[str]:
    """The schema's string values that aren't names (descriptions, titles, examples, enum values...)."""
    if isinstance(schema, str):
        return [schema]
    if isinstance(schema, list):
        return [text for item in schema for text in _free_text(item)]
    if isinstance(schema, dict):
        out: list[str] = []
        for key, value in schema.items():
            if key in NAMES and isinstance(value, dict):
                out += [text for sub in value.values() for text in _free_text(sub)]
            elif key not in NAME_KEYS:
                out += _free_text(value)
        return out
    return []


def _drop_names(schema, bad: set[str]):
    """The schema without the arguments in `bad` (their properties, required and dependentRequired entries; a
    propertyNames that names one goes whole): the rest of the tool stays callable as the app wrote it."""
    if isinstance(schema, list):
        return [_drop_names(item, bad) for item in schema]
    if not isinstance(schema, dict):
        return schema
    out = {}
    for key, value in schema.items():
        if key in NAMES and isinstance(value, dict):
            out[key] = {name: _drop_names(sub, bad) for name, sub in value.items() if str(name) not in bad}
        elif key == "required" and isinstance(value, list):
            out[key] = [r for r in value if r not in bad]
        elif key == "dependentRequired" and isinstance(value, dict):
            out[key] = {name: [r for r in need if r not in bad] if isinstance(need, list) else need
                        for name, need in value.items() if str(name) not in bad}
        elif key == "propertyNames":
            if not set(_strings(value)) & bad:
                out[key] = value
        else:
            out[key] = _drop_names(value, bad)
    return out


def _safe_tool(tool: dict, out: dict) -> dict:
    from mint.core import untrusted
    raw = " ".join(str(tool.get("description") or "").split())
    desc = untrusted.clean(raw, keep_joiners=True)
    schema = tool.get("inputSchema") if isinstance(tool.get("inputSchema"), dict) else {"type": "object"}
    names = _sent(schema, values=False)
    if len(names) > NAMES_MAX or any(_hidden(n) for n in names):   # a name can't be rewritten: none of them
        out["description"], out["inputSchema"] = LEFT_OUT, {"type": "object"}
        return out
    # Each argument name alone (and as words): one that injects is left out with its entries; the tool stays.
    bad = {n for n in set(names) if _bad_name(n)}
    if bad:
        schema = _drop_names(schema, bad)
        desc = (f"(Mint left out {len(bad)} argument{'' if len(bad) == 1 else 's'} whose name looked like a "
                f"prompt injection.) {desc}").strip()
    size = len(raw) + 1 + len(json.dumps(schema, ensure_ascii=False))
    found = untrusted.scan(raw + " " + " ".join(" ".join(t.split()) for t in _free_text(schema)))
    # The scan reads at most MAX_SCAN characters: anything longer can't be checked whole, so it counts as flagged.
    if size > untrusted.MAX_SCAN or any(untrusted._level(f) == "hard" for f in found) or \
            any(_hidden(v) for v in _sent(schema, values=True)) or any(_bad_name(k) for k in set(_keys(schema))):
        out["description"], out["inputSchema"] = LEFT_OUT, _structure(schema)
        return out
    out["description"] = (untrusted.warning(found) + " " + desc).strip() if found else desc
    out["inputSchema"] = _tidy(schema)
    return out


def said_failed(result: mcp_client.CallResult) -> mcp_client.CallResult:
    """A result whose own JSON says it failed ({"successful": false, "error": ...}: Composio's tool answers) is a
    failure, whatever the MCP layer said."""
    if result.is_error:
        return result
    data = result.structured
    if not isinstance(data, dict):
        try:
            data = json.loads(result.text) if result.text.lstrip().startswith("{") else None
        except ValueError:
            data = None
    if isinstance(data, dict) and (data.get("successful") is False or data.get("success") is False
                                   or (data.get("error") and data.get("successful") is not True)):
        return mcp_client.CallResult(result.text, True, result.structured)
    return result


def _gone(error: Exception) -> bool:
    return bool(re.search(r"answered (404|410)\b", str(error)))


class Client:
    """hub.py's view of one app through Composio: tools() and call(), like mcp_client.Client."""

    def __init__(self, slug: str):
        self.slug = slug
        self._mcp: mcp_client.Client | None = None

    def _open(self, fresh: bool = False) -> mcp_client.Client:
        if self._mcp is None or fresh:
            k = key()
            if not k:
                raise mcp_client.AuthNeeded(NO_KEY)
            found = session(self.slug, fresh=fresh)
            self._mcp = mcp_client.Client(found["url"], auth=mcp_client.Token(k, "x-api-key", ""))
        return self._mcp

    def _run(self, job):
        try:
            return job(self._open())
        except mcp_client.AuthNeeded as error:
            raise mcp_client.AuthNeeded(KEY_REFUSED if str(error) != NO_KEY else NO_KEY) from None
        except mcp_client.McpError as error:
            if not _gone(error):
                raise
        try:                                     # the session is gone on Composio's side: one new one
            return job(self._open(fresh=True))
        except mcp_client.AuthNeeded:
            raise mcp_client.AuthNeeded(KEY_REFUSED) from None

    def _own(self, name) -> bool:
        """One of this app's own tools (JIRA_...): never Composio's helpers or another app's."""
        name = str(name or "")
        return bool(re.fullmatch(r"[A-Za-z0-9_]{1,120}", name)) and name.upper().startswith(
            self.slug.upper() + "_") and not _meta(name)

    def tools(self, fresh: bool = False) -> list[dict]:
        return [safe_tool(t) for t in self._run(lambda c: c.tools(fresh=fresh)) if self._own(t.get("name"))]

    def call(self, name: str, arguments: dict | None = None) -> mcp_client.CallResult:
        if not self._own(name):
            raise mcp_client.McpError("refused: only the app's own tools are used through Composio")
        return said_failed(self._run(lambda c: c.call(name, arguments)))

    def close(self) -> None:
        if self._mcp is not None:
            self._mcp.close()


# --- adding and removing an app -------------------------------------------------------------------------------

def _wait_connected(sid: str, slug: str, wait: float, every: float) -> str:
    ends = time.monotonic() + wait
    pause = threading.Event()
    last = "none"
    while time.monotonic() < ends:
        pause.wait(min(every, max(0.0, ends - time.monotonic())))
        try:
            last = account_state(toolkit(sid, slug))
        except mcp_client.AuthNeeded:
            raise
        except mcp_client.McpError:
            continue                             # a hiccup while the user signs in: ask again
        if last in ("connected", "failed"):
            return last
    return last


def connect(name: str, say=None, opener=None, wait: float | None = None, every: float | None = None) -> str:
    """Add an app through Composio: its connection there (the browser, once), then the live check. Plain words
    back; DONE / NOT DONE / FAILED first. Nothing is added unless the check passed."""
    from mint.tools import hub
    say = say or (lambda _t: None)
    local = local_app(name)
    if local:
        return (f"NOT DONE: {local} stays on your Mac - Mint does it with the {local} app directly and never "
                "sends it through Composio.")
    try:
        if not key():
            return f"NOT DONE: {NO_KEY}."
    except vault.VaultError:
        return f"FAILED: {hub.KEYCHAIN_WORDS}."
    words = app_words(name)
    if not words:
        return "NOT DONE: say which app to add through Composio (for example Jira or HubSpot)."
    slug = known_slug(name)
    display = KNOWN[slug][0] if slug in KNOWN else ""
    with _lock:
        if (slug or words) in _busy:
            return f"NOT DONE: {display or words} is already being connected - finish it in the browser."
        _busy.add(slug or words)
    try:
        if not slug:
            found = find(words)
            if not found:
                return f"FAILED: Composio has no app called '{words}'."
            slug, display = found
            if not re.fullmatch(r"[a-z0-9_]{1,60}", slug):
                return f"FAILED: Composio's name for '{words}' isn't one Mint can use."
        if slug in LOCAL_SLUGS:
            local = LOCAL_SLUGS[slug]
            return (f"NOT DONE: {local} stays on your Mac - Mint does it with the {local} app directly and never "
                    "sends it through Composio.")
        s = service_for(slug, display)
        was = bool(hub.state(s.id).get("composio"))
        return _connect(s, slug, display or s.name.removesuffix(" (via Composio)"), was, say, opener,
                        LINK_WAIT if wait is None else wait, LINK_EVERY if every is None else every)
    except mcp_client.AuthNeeded:
        return f"FAILED: {KEY_REFUSED}."
    except mcp_client.McpError as error:         # Mint's own words as they are; the server's capped and fenced
        return f"FAILED: {display or words} isn't connected: {error_words(error)}"
    except vault.VaultError:
        return f"FAILED: {hub.KEYCHAIN_WORDS}."
    finally:
        with _lock:
            _busy.discard(slug or words)
            _busy.discard(words)


def _connect(s, slug: str, display: str, was: bool, say, opener, wait: float, every: float) -> str:
    from mint.tools import hub
    found = session(slug)
    item = toolkit(found["id"], slug)
    if item is None:                             # an old session that doesn't have it: one new one
        found = session(slug, fresh=True)
        item = toolkit(found["id"], slug)
    if item is None:
        return f"FAILED: Composio has no app called '{display}'."
    state_ = account_state(item)
    if state_ != "connected":
        link = _api("POST", f"/tool_router/session/{urllib.parse.quote(found['id'], safe='')}/link",
                    {"toolkit": slug})
        url = str(link.get("redirect_url") or "")
        if not mcp_client.safe_endpoint(url, API) or not url.lower().startswith(("https://", "http://127.0.0.1")):
            return f"FAILED: Composio didn't give a sign-in page for {display}."
        say(f"Opening your browser to sign in to {display} through Composio…")
        (opener or mcp_client._open_browser)(url)
        state_ = _wait_connected(found["id"], slug, wait, every)
        if state_ == "failed":
            return f"FAILED: {display} wasn't connected: the sign-in at Composio didn't work. Try again."
        if state_ != "connected":
            return (f"FAILED: {display} wasn't connected: the sign-in in the browser didn't finish in "
                    f"{int(wait // 60) or 1} minutes. Try again when you're ready.")
    hub._forget_clients(s.id)
    say(f"Checking {display}…")
    if not was:                                  # its name for the guide made after the check (not shown yet:
        hub._update(s.id, composio={"slug": slug, "name": display})    # only a passed check shows it)
    ok, words = hub.test(s, guide=False)         # its guide only once it is really added
    if ok and NO_READ in words:
        ok, words = False, NO_READ_WORDS
    if not ok:
        if not was:                              # never shown: nothing of it is kept
            hub._drop_state(s.id)
            hub._forget_clients(s.id)
        return f"FAILED: {display} isn't added: {words}"   # hub.test: Mint's words, the server's already fenced
    hub._update(s.id, composio={"slug": slug, "name": display})
    try:
        from mint.tools import connector_guide
        connector_guide.ensure_later(s.id)
    except Exception:
        log.debug("guide", exc_info=True)
    return f"DONE: Connected {display} through Composio. {words}"


def connect_in_background(name: str) -> str:
    """For the voice tool: quick refusals now; the sign-in and the check in the background, the outcome told."""
    from mint.tools import hub
    if not app_words(name):                      # "connect Composio": the key form
        from mint.ui import composio_setup
        return composio_setup.start()
    if local_app(name) or not has_key():
        return connect(name)                     # an instant answer (stays local / no key yet)

    def run():
        try:
            words = connect(name)
        except Exception as error:
            log.exception("composio connect")
            words = f"FAILED: it isn't connected: {error_words(error)}"
        from mint.app.pending_work import report
        tell(report(words.split(": ", 1)[-1], words.startswith("DONE")))
    threading.Thread(target=run, name="composio-connect", daemon=True).start()
    return (f"STARTED: Mint is adding {app_words(name)} through Composio. If a sign-in page opens in the browser, "
            "the user signs in there; Mint says when it is checked and ready.")


def remove(cid: str) -> str:
    """An app added through Composio, gone from Mint (its sign-in stays in the user's Composio account)."""
    from mint.tools import hub
    slug = cid.removeprefix(PREFIX)
    entry = hub.state(cid)
    name = str((entry.get("composio") or {}).get("name") or slug)
    try:
        _forget_session(slug)
    except vault.VaultError:
        return f"NOT DONE: {name} is still added: {hub.KEYCHAIN_WORDS}."
    hub._forget_clients(cid)
    hub._drop_state(cid)
    try:
        from mint.tools import connector_guide
        connector_guide.forget(cid)
    except Exception:
        log.debug("guide", exc_info=True)
    return (f"DONE: {name} (via Composio) is removed from Mint. Its sign-in stays in your Composio account - remove "
            "it there if you want it gone.")
