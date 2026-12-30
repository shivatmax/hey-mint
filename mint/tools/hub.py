# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Real connectors: Mint reads and changes data in Linear, Notion, Google Sheets... through their own servers.

These are not the app map (app_map.py: which apps are on this Mac and how Mint drives their windows). A
connector here signs in once and then answers from the app's data without opening anything: "what's assigned
to me in Linear?", "add a row to the budget sheet", "find the onboarding page in Notion".

How each service connects (SERVICES, best first):

    oauth       the app's own MCP server with open registration: Connect opens the browser, the user clicks
                Allow, nothing to paste (Linear, Notion, Atlassian, Trello, Sentry, Todoist, Canva, Airtable, Cal.com)
    own_client  the app wants a sign-in client the user makes once (Google: "personal mode"; Slack: an internal
                app from the manifest Mint gives). Mint shows the steps; the user pastes the client ID (and secret)
                into Mint's own form (hub_setup.py), never into the chat
    token       a personal access token the user makes on the app's site (GitHub), or a key an added server
                wants (in its own header when it says so)
    open        an MCP server that needs no sign-in at all (one the user added by its address)
    spec        a connector the AI builder made from the app's API docs (hub_builder.py, api_spec.py)
    composio    an app reached through Composio's hosted MCP server with the user's own Composio key, added only
                after its live check passed (composio.py: "Jira (via Composio)"; never Mail, Calendar, Notes,
                Reminders, Messages or Finder)

A connector counts as connected only after a live read worked (`test`). Sign-ins are kept encrypted (vault.py);
what is not secret (state, the tool list) is in ~/Library/Application Support/Mint/connections/state.json.

The model reaches connector tools through find_tools / use_tool (tool_diet.py): find_tools("linear issues")
lists `linear.list_issues` with its arguments, and use_tool runs it here (call()). Reading runs at once;
changing needs the user's request to ask for it, and sending, deleting or paying needs those very words or a
yes after Mint asked (the rules of connector_maker). Every result is outside text (untrusted.py).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import unicodedata
from dataclasses import dataclass

from mint.core import vault
from mint.tools import mcp_client

log = logging.getLogger("mint.tools.hub")

DIR = vault.DIR
STATE = DIR / "state.json"
BUILT_DIR = DIR / "built"
# Mint's Client ID Metadata Document (an https URL that is the client id). Empty until one is hosted and a real
# sign-in with it has been checked: until then every keyless server is joined by Dynamic Client Registration,
# which all of them offer (checked 4 Dec 2026).
CIMD_URL = ""
IDLE_CLOSE = 600.0           # forget an MCP session after this long unused (no socket is kept anyway)
RESULT_MAX = 60_000


@dataclass(frozen=True)
class Service:
    id: str
    name: str
    what: str                               # one line: what Mint can do with it
    kind: str                               # oauth | own_client | token | spec | composio
    servers: tuple = ()                     # ((sub id, MCP URL), ...); tool names are "<sub>.<tool>"
    slug: str = ""                          # brands.py logo
    examples: tuple = ()
    bundles: tuple = ()                     # its Mac app, for suggestions from the app map
    domains: tuple = ()                     # its web app
    aliases: tuple = ()
    setup: tuple = ()                       # own_client / token: the steps, in plain words
    setup_url: str = ""                     # where those steps start
    fields: tuple = ()                      # what the user pastes: client_id, client_secret, token
    scopes: str = ""                        # OAuth scopes to ask for ("" = what the server lists)
    send_resource: bool = True              # RFC 8707 `resource` (Google's sign-in doesn't take it)
    redirect_host: str = "127.0.0.1"        # Slack matches "localhost" redirects only
    test: tuple = ()                        # (sub, tool[, ((arg, value), ...)]): a small read that proves it
    verified: str = ""                      # what was checked, and when
    manifest: str = ""                      # own_client: a ready app manifest (Slack)
    redirect_port: int = 0                  # a fixed sign-in return port (0: any free one)
    token_header: str = ""                  # token: the header the key goes in ("" = Authorization)
    token_prefix: str = "Bearer "           # token: what comes before the key in that header
    source: str = ""                        # added ones: "link" (the user's own address), "found" (the finder)...


G = "https://www.googleapis.com/auth/"
GOOGLE_SCOPES = " ".join(G + s for s in (
    "gmail.readonly", "gmail.compose", "drive.readonly", "drive.file", "documents", "spreadsheets",
    "calendar.calendarlist.readonly", "calendar.events", "tasks", "userinfo.profile"))

SLACK_SCOPES = ("search:read.public search:read.private search:read.mpim search:read.im search:read.files "
                "search:read.users files:read channels:history groups:history mpim:history im:history "
                "channels:read groups:read im:read mpim:read users:read users:read.email chat:write "
                "reactions:read reactions:write canvases:read")

# Slack matches the sign-in return address exactly, port included (Dec 2026: a random port gave "redirect_uri did
# not match any configured URIs"), so Mint always uses this one, and the manifest lists it.
SLACK_PORT = 47651
SLACK_REDIRECT = f"http://localhost:{SLACK_PORT}/callback"

# Google: the client is a Web application (its docs, Dec 2026: Desktop clients only for flows without a redirect),
# which matches the redirect URI exactly, port included - so Mint uses this one and the steps say to add it.
GOOGLE_PORT = 47652
GOOGLE_REDIRECT = f"http://localhost:{GOOGLE_PORT}/callback"
# Google Cloud's personal-mode setup: picks the Workspace APIs and their MCP services, a Web client, "AI agent" on.
GOOGLE_SETUP_URL = ("https://console.cloud.google.com/auth/overview/personal?apis=ws,wsmcp,tasksmcp&clientType=web"
                    "&isAgent=true")

SLACK_MANIFEST = json.dumps({
    "display_information": {"name": "Hey Mint", "description": "Lets Hey Mint on my Mac read and search my Slack."},
    "oauth_config": {"redirect_urls": [SLACK_REDIRECT], "pkce_enabled": True,
                     "scopes": {"user": SLACK_SCOPES.split()}},
    # is_mcp_enabled: Slack's MCP server refuses an app without it ("App is not enabled for Slack MCP server access")
    "settings": {"org_deploy_enabled": False, "socket_mode_enabled": False, "token_rotation_enabled": False,
                 "is_mcp_enabled": True},
}, indent=2)

SERVICES: tuple[Service, ...] = (
    Service("linear", "Linear", "Find, read, create and update issues, projects and comments.", "oauth",
            (("linear", "https://mcp.linear.app/mcp"),), "linear",
            ("what's assigned to me in Linear?", "make a Linear issue: fix the notch glow"),
            ("com.linear",), ("linear.app",), test=("linear", "get_workspace"),
            verified="DCR + CIMD; signed in and read live 2026-12-04"),
    Service("notion", "Notion", "Search, read and write pages and databases.", "oauth",
            (("notion", "https://mcp.notion.com/mcp"),), "notion",
            ("find the onboarding page in Notion", "add these notes to my Notion roadmap"),
            ("notion.id",), ("notion.so", "notion.com"), test=("notion", "notion-get-self"),
            verified="DCR + CIMD; registration and sign-in page checked 2026-12-04"),
    Service("atlassian", "Jira and Confluence", "Search and update Jira issues; read and write Confluence pages.",
            "oauth", (("atlassian", "https://mcp.atlassian.com/v2/mcp"),), "atlassian",
            ("what are my open Jira tickets?", "find the release checklist in Confluence"),
            (), ("atlassian.net", "atlassian.com"), aliases=("jira", "confluence", "atlassian"),
            scopes=("read:me read:account offline_access read:jira:agent-interface write:jira:agent-interface "
                    "search:jira:agent-interface read:confluence:agent-interface write:confluence:agent-interface "
                    "search:confluence:agent-interface search:rovo:agent-interface"),
            test=("atlassian", "atlassianUserInfo"),            # needs no cloudId (Rovo MCP v2 docs, Nov 2026)
            verified="DCR + CIMD; registration and sign-in page checked 2026-12-04"),
    Service("todoist", "Todoist", "Add, find and complete tasks and projects.", "oauth",
            (("todoist", "https://ai.todoist.net/mcp"),), "todoist",
            ("add 'send invoice' to Todoist for Friday", "what's due today in Todoist?"),
            ("com.todoist.mac.Todoist",), ("todoist.com",), test=("todoist", "user-info"), verified="DCR + CIMD; registration and sign-in page checked 2026-12-04"),
    Service("sentry", "Sentry", "Look up errors, issues and releases.", "oauth",
            (("sentry", "https://mcp.sentry.dev/mcp"),), "sentry",
            ("any new Sentry errors today?",), (), ("sentry.io",), test=("sentry", "find_organizations"), verified="DCR + CIMD; registration and sign-in page checked 2026-12-04"),
    Service("canva", "Canva", "Find and make designs.", "oauth", (("canva", "https://mcp.canva.com/mcp"),), "canva",
            ("find my last Canva presentation",), ("com.canva.CanvaDesktop",), ("canva.com",),
            test=("canva", "search-designs"),                   # it has no profile read; all its arguments optional
            verified="DCR + CIMD; registration and sign-in page checked 2026-12-04"),
    Service("trello", "Trello", "Read and update boards, lists and cards.", "oauth",
            (("trello", "https://mcp.trello.com/v1"),), "trello",
            ("what's on my Launch board?", "add a card 'write the FAQ' to To do"), ("com.atlassian.trello",),
            ("trello.com",),
            test=("trello", "trelloReadMember", (("action", "get_me"),)),   # no read without arguments (its own docs)
            verified="DCR + CIMD; registration and sign-in page checked 2026-12-04"),
    Service("calcom", "Cal.com", "See and manage your bookings and availability.", "oauth",
            (("calcom", "https://mcp.cal.com/mcp"),), "caldotcom",
            ("what meetings are booked tomorrow?",), (), ("cal.com",), aliases=("cal com", "cal"),
            test=("calcom", "get_me"), verified="DCR + CIMD; registration and sign-in page checked 2026-12-04"),
    Service("google", "Google (Gmail, Drive, Sheets…)",
            "Search and read Gmail and draft replies; find Drive files; read and edit Docs and Sheets; plan in "
            "Google Calendar - straight from Google, without opening anything.", "own_client",
            (("gmail", "https://gmailmcp.googleapis.com/mcp/v1"), ("drive", "https://drivemcp.googleapis.com/mcp/v1"),
             ("docs", "https://docsmcp.googleapis.com/mcp/v1"), ("sheets", "https://sheetsmcp.googleapis.com/mcp/v1"),
             ("calendar", "https://calendarmcp.googleapis.com/mcp/v1"),
             ("tasks", "https://tasksmcp.googleapis.com/mcp/v1")), "google",
            ("add a row to my budget sheet", "what did Sam email me about the contract?", "find the Q3 deck in Drive"),
            (), ("docs.google.com", "sheets.google.com", "mail.google.com", "drive.google.com", "calendar.google.com"),
            ("gmail", "google sheets", "sheets", "google docs", "drive", "google drive", "google calendar"),
            setup=("Open Google Cloud's personal mode setup (Mint opens it) and sign in with the Google account to "
                   "connect.",
                   "Pick or create a project (any name, for example 'Hey Mint').",
                   "Client type: Web application (already picked). Name it 'Hey Mint' and add the redirect URI "
                   f"{GOOGLE_REDIRECT} exactly. Keep 'Use this client for an AI-powered agent' ticked.",
                   "Accept the policy and press Continue: Google turns on Gmail, Drive, Docs, Sheets, Calendar and "
                   "Tasks and their connections for you.",
                   "Copy the Client ID and the Client secret into Mint's form, then press Connect and allow access "
                   "in the browser."),
            setup_url=GOOGLE_SETUP_URL,
            fields=("client_id", "client_secret"), scopes=GOOGLE_SCOPES, send_resource=False,
            redirect_host="localhost", redirect_port=GOOGLE_PORT,
            test=("calendar", "list_calendars"),   # Sheets and Docs have no read without a file id
            verified="servers answer; sign-in needs the user's own client (checked 2026-12-04)"),
    Service("slack", "Slack", "Search messages and files, read channels and threads, and send a message when you "
            "ask.", "own_client", (("slack", "https://mcp.slack.com/mcp"),), "slack",
            ("what did the team say in #launch today?", "search Slack for the invoice thread"),
            ("com.tinyspeck.slackmacgap",), ("slack.com",),
            setup=("Open Slack's app page (Mint opens it) and choose Create New App, then From a manifest.",
                   "Pick your workspace, paste the manifest Mint copied for you, and press Create.",
                   "Press Install to Workspace (your admin may have to approve it).",
                   f"Made the app another way? Open OAuth & Permissions, add the Redirect URL {SLACK_REDIRECT} "
                   "exactly, and press Save URLs; then open Agents & AI Apps and turn on Model Context Protocol.",
                   "Open Basic Information, copy the Client ID (digits with a dot) into Mint's form, then press "
                   "Connect and allow access in the browser."),
            setup_url="https://api.slack.com/apps?new_app=1", fields=("client_id",), scopes=SLACK_SCOPES,
            send_resource=False, redirect_host="localhost", manifest=SLACK_MANIFEST, redirect_port=SLACK_PORT,
            test=("slack", "slack_read_user_profile"),   # you; its searches need words (checked live 2026-12-04)
            verified="server needs an internal or directory app (Slack docs, 2026-12-04)"),
    Service("github", "GitHub", "Issues, pull requests, code search and repositories.", "token",
            (("github", "https://api.githubcopilot.com/mcp/"),), "github",
            ("what PRs are waiting for my review?", "open issues on hey-mint"), ("com.github.GitHubClient",),
            ("github.com",), setup=("Open GitHub's token page (Mint opens it).",
                                    "Resource owner: a token sees one owner's repositories - pick your organization "
                                    "for work repositories (an organization owner may have to approve the token), or "
                                    "yourself for your own.",
                                    "Repository access: All repositories (or pick them). Permissions: Issues, Pull "
                                    "requests and Contents - Read-only (Read and write if Mint should change them).",
                                    "Generate the token and copy it into Mint's form. Mint only sees what the token "
                                    "can see."),
            setup_url="https://github.com/settings/personal-access-tokens/new", fields=("token",),
            test=("github", "get_me"), verified="server answers 401 without a token (probed 2026-12-04)"),
    Service("airtable", "Airtable", "Read and update bases, tables and records.", "oauth",
            (("airtable", "https://mcp.airtable.com/mcp"),), "airtable",
            ("add a lead to the CRM base", "what's in the content calendar this week?"), (), ("airtable.com",),
            test=("airtable", "list_bases"), verified="DCR; registration and sign-in page checked 2026-12-04"),
)

_lock = threading.RLock()
_clients: dict[tuple[str, str], tuple[mcp_client.Client, float]] = {}
_state: dict | None = None
_busy: dict[str, str] = {}                  # id -> what is happening ("signing in")


# --- the registry ---------------------------------------------------------------------------------------------

def built() -> list[Service]:
    """Connectors the AI builder made (hub_builder.py): a Service per file in connections/built/."""
    out = []
    if not BUILT_DIR.exists():
        return out
    for path in sorted(BUILT_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text())
            servers = tuple(tuple(s) for s in data.get("servers") or ())
            out.append(Service(data["id"], data["name"], data.get("what", ""), data.get("kind", "spec"), servers,
                               data.get("slug", ""), tuple(data.get("examples") or ()), (),
                               tuple(data.get("domains") or ()), tuple(data.get("aliases") or ()),
                               tuple(data.get("setup") or ()), data.get("setup_url", ""),
                               tuple(data.get("fields") or ()), data.get("scopes", ""),
                               bool(data.get("send_resource", True)), data.get("redirect_host", "127.0.0.1"),
                               tuple(tuple(x.items()) if isinstance(x, dict) else x for x in data.get("test") or ()),
                               data.get("verified", ""), redirect_port=int(data.get("redirect_port") or 0),
                               token_header=str(data.get("token_header") or ""),
                               token_prefix=str(data.get("token_prefix", "Bearer ")),
                               source=str(data.get("source") or "")))
        except Exception:
            log.warning("skipping a broken connector file %s", path.name)
    return out


def _spec(cid: str) -> dict:
    try:
        return json.loads((BUILT_DIR / f"{cid}.json").read_text()).get("spec") or {}
    except Exception:
        return {}


def services() -> list[Service]:
    own = {s.id for s in SERVICES}
    out = list(SERVICES) + [s for s in built() if s.id not in own]
    try:                                         # apps added through Composio (state only: no network, no Keychain)
        from mint.tools import composio
        taken = {s.id for s in out}
        out += [s for s in composio.services() if s.id not in taken]
    except Exception:
        log.debug("composio apps", exc_info=True)
    return out


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower()).split())


def get(name: str) -> Service | None:
    """By id, name, alias or a sub-server ("sheets" -> google). An exact id always wins (an added connector's id
    "linear_mcp" is that one, never Mint's Linear by its first word)."""
    exact = str(name or "").strip()
    want = _norm(name)
    if not want:
        return None
    every = services()
    for s in every:
        if s.id == exact:
            return s
    for s in every:
        if want in (s.id, _norm(s.name)) or want in (_norm(a) for a in s.aliases) or \
                want in (sub for sub, _ in s.servers):
            return s
    for s in every:
        if want.split()[0] in (s.id, _norm(s.name).split()[0]):
            return s
    return None


# --- state (no secrets) ---------------------------------------------------------------------------------------

def _load() -> dict:
    global _state
    if _state is None:
        try:
            _state = json.loads(STATE.read_text()) if STATE.exists() else {}
        except Exception:
            _state = {}
    return _state


def _save() -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_load(), indent=1))
    tmp.replace(STATE)


def state(cid: str) -> dict:
    with _lock:
        return dict(_load().get(cid) or {})


def _update(cid: str, **values) -> None:
    with _lock:
        entry = dict(_load().get(cid) or {})
        entry.update(values)
        _load()[cid] = entry
        _save()


def _drop_state(cid: str) -> None:
    with _lock:
        if _load().pop(cid, None) is not None:
            _save()


def reset() -> None:
    """Tests."""
    global _state
    with _lock:
        _state = None
        _clients.clear()
        _busy.clear()


def status(s: Service) -> str:
    """connected | failing | needs_signin | setup | off. "failing": signed in, but the last check read didn't work
    (Settings never shows "Connected" next to a Test that fails). "connected" is the saved word of the last check,
    re-checked cheaply: a sign-in that is no longer in the vault (as already read - no Keychain call here) is
    "needs_signin" at once; reverify() checks the rest (the Keychain, and a live read) in the background."""
    st = state(s.id)
    if st.get("connected"):
        if st.get("signed_out") or _sign_in_kept(s) is False:
            return "needs_signin"
        return "failing" if st.get("failing") else "connected"
    if s.fields and not _pasted_ok(s):
        return "setup"
    return "off"


def _vault_entry(s: Service, data: dict) -> dict:
    """The vault entry that holds `s`'s sign-in: its own, or the Composio key for an app added through Composio."""
    return (data.get("composio") if s.kind == "composio" else data.get(s.id)) or {}


def _kept(s: Service, entry: dict) -> bool:
    """Whether a vault entry ({"auth": ..., "pasted": ...}) holds what `s` needs to read: a token for a token
    connector (or a spec one that takes a key), an access or refresh token for a browser sign-in, the Composio
    key for an app added through Composio (its entry is the "composio" one: _vault_entry)."""
    pasted = entry.get("pasted") or {}
    if s.kind == "composio":
        return bool(pasted.get("api_key"))
    if s.kind == "token" or (s.kind == "spec" and "token" in s.fields):
        return bool(pasted.get("token"))
    if s.kind in ("oauth", "own_client"):
        tokens = (entry.get("auth") or {}).get("tokens") or {}
        return bool(tokens.get("access_token") or tokens.get("refresh_token"))
    return True


def _sign_in_kept(s: Service) -> bool | None:
    """From the vault as this process last read it (one stat, never the Keychain): None when it hasn't been read
    yet or changed since - status() must stay cheap for every prompt."""
    try:
        data = vault._cache
        if data is None or vault._mtime() != vault._cache_at:
            return None
        return _kept(s, _vault_entry(s, data))
    except Exception:
        return None


def connected() -> list[Service]:
    """The apps Mint may read from: signed in (a failing last check still counts - a network hiccup must not hide
    an app; its reads say what is wrong)."""
    return [s for s in services() if status(s) in ("connected", "failing")]


def _pasted_ok(s: Service) -> bool:
    try:
        have = vault.secrets(s.id) if s.fields else {}
    except vault.VaultError:
        return False
    return all(have.get(f) and not wrong_paste(s.id, f, have[f]) for f in s.fields)


# What a pasted value must look like, where the app's pages show several look-alike values side by side.
# Slack's Basic Information page shows the Client ID (digits.digits) next to the Client secret and Signing
# secret (32 hex letters each): a secret pasted as the Client ID reaches Slack as "Invalid client_id parameter".
SHAPES = {
    ("slack", "client_id"): (r"\d+\.\d+", "that isn't Slack's Client ID - it is all digits with one dot in the "
                             "middle, like 1234567890123.1234567890123. A 32-letter value is the Client secret or "
                             "the Signing secret: Mint doesn't need those"),
    ("google", "client_id"): (r"[\w-]+\.apps\.googleusercontent\.com", "that isn't Google's Client ID - it ends in "
                              ".apps.googleusercontent.com. The other value, starting GOCSPX-, is the Client secret"),
}


def clean_paste(value) -> str:
    """A pasted value without spaces, line breaks or the invisible characters web pages carry (zero-width
    spaces, a byte-order mark): those are never part of an ID, a secret or a token."""
    return "".join(c for c in str(value or "") if not c.isspace() and unicodedata.category(c) != "Cf")


def wrong_paste(cid: str, field: str, value: str) -> str:
    """Plain words when `value` can't be this field (a secret pasted as the ID); "" when it can."""
    shape = SHAPES.get((cid, field))
    if shape and not re.fullmatch(shape[0], str(value or ""), re.ASCII):
        return shape[1]
    return ""


def to_copy(s: Service) -> tuple[str, str]:
    """(text, what it is) Mint puts on the clipboard for a one-time setup: Slack's app manifest, or the exact
    redirect URI a fixed-port client (Google) must list; ("", "") when nothing."""
    if s.manifest:
        return s.manifest, "The app manifest"
    if s.redirect_port and s.kind == "own_client":
        return f"http://{s.redirect_host}:{s.redirect_port}/callback", "The redirect URI"
    return "", ""


KEYCHAIN_WORDS = "the Keychain is locked or didn't answer - unlock the Mac and try again"


# --- clients --------------------------------------------------------------------------------------------------

def _auth(s: Service, opener=None):
    pasted = vault.secrets(s.id) if s.fields else {}
    if s.kind == "open":
        return None
    if s.kind == "token":
        if not pasted.get("token"):
            raise mcp_client.AuthNeeded("no token yet")
        return mcp_client.Token(pasted["token"], s.token_header or "Authorization",
                                s.token_prefix if s.token_header else "Bearer ")
    client = {k: pasted.get(k, "") for k in ("client_id", "client_secret")} if s.kind == "own_client" else None
    auth = mcp_client.OAuth(s.servers[0][1], vault.slot(s.id), client=client,
                            client_metadata_url=CIMD_URL if s.kind == "oauth" else "",
                            scopes=s.scopes, **({"opener": opener} if opener else {}))
    auth.send_resource = s.send_resource
    auth.redirect_host = s.redirect_host
    auth.redirect_port = s.redirect_port
    return auth


def client(s: Service, sub: str = ""):
    """An MCP client for one part of the service (or the REST runner for a spec connector)."""
    if s.kind == "spec":
        from mint.tools import api_spec
        pasted = vault.secrets(s.id) if s.fields else {}
        return api_spec.Client(_spec(s.id), pasted.get("token", ""), pasted.get("account", ""))
    sub = sub or s.servers[0][0]
    if s.kind == "composio":                     # its MCP address comes from a Composio session (composio.py)
        from mint.tools import composio
        with _lock:
            found = _clients.get((s.id, sub))
            if found and time.time() - found[1] < IDLE_CLOSE:
                _clients[(s.id, sub)] = (found[0], time.time())
                return found[0]
            made = composio.Client(sub)
            _clients[(s.id, sub)] = (made, time.time())
            return made
    url = dict(s.servers).get(sub)
    if not url:
        raise mcp_client.McpError(f"{s.name} has no part called '{sub}'")
    key = (s.id, sub)
    with _lock:
        found = _clients.get(key)
        if found and time.time() - found[1] < IDLE_CLOSE:
            _clients[key] = (found[0], time.time())
            return found[0]
        made = mcp_client.Client(url, auth=_auth(s))
        _clients[key] = (made, time.time())
        return made


def _forget_clients(cid: str) -> None:
    with _lock:
        for key in [k for k in _clients if k[0] == cid]:
            _clients.pop(key, None)


# --- connect, test, disconnect --------------------------------------------------------------------------------

def connect(name: str, say=None, opener=None, again: bool = False) -> str:
    """Sign in (the browser) and prove it with a live read. Plain words back; DONE / NOT DONE / FAILED first.
    `again`: sign in even when a sign-in is kept (Reconnect, after a failing check)."""
    s = get(name)
    if s is None:
        return (f"NOT DONE: no ready connector for '{name}'. connector action=build name={name} researches the app "
                "and makes one.")
    if s.kind == "composio":                     # its sign-in lives in Composio: the same path that added it
        from mint.tools import composio
        return composio.connect(s.servers[0][0], say=say, opener=opener)
    say = say or (lambda _t: None)
    if s.fields and not _pasted_ok(s):
        return (f"NOT DONE: {s.name} needs a one-time setup first. connector action=setup name={s.id} shows the "
                f"steps and Mint's form to paste the {' and '.join(f.replace('_', ' ') for f in s.fields)} into.")
    with _lock:
        if _busy.get(s.id):
            return f"NOT DONE: {s.name} is already {_busy[s.id]} - finish it in the browser."
        _busy[s.id] = "signing in"
    try:
        if s.kind in ("oauth", "own_client"):
            auth = _auth(s, opener)
            if again or not auth.connected() or state(s.id).get("signed_out"):
                say(f"Opening your browser to connect {s.name}…")
                auth.sign_in(status=say)
        _forget_clients(s.id)
        ok, words = test(s.id)
        if not ok:
            return f"FAILED: {s.name} signed in, but reading from it didn't work: {words}"
        return f"DONE: Connected to {s.name}. {words}"
    except mcp_client.McpError as error:
        _update(s.id, last_error=str(error)[:300])
        hint = ""
        if s.redirect_port and "timed out" in str(error):    # the app's page showed the refusal, not Mint
            where = {"slack": "the app's Redirect URLs (OAuth & Permissions)",
                     "google": "the client's Authorized redirect URIs (Google Cloud ▸ Clients)"}.get(
                         s.id, "the app's redirect URLs")
            hint = (f". If {s.name}'s page said the redirect URI didn't match, add "
                    f"http://{s.redirect_host}:{s.redirect_port}/callback to {where}, save, and connect again.")
        return f"FAILED: {s.name} isn't connected: {error}{hint}"
    except vault.VaultError:
        return f"FAILED: {s.name} isn't connected: {KEYCHAIN_WORDS}."
    finally:
        with _lock:
            _busy.pop(s.id, None)


# Check reads, best first: "who am I" reads, then the account's own lists. Whole name words, after the app's name
# ("notion-get-self", "slack_read_user_profile"), never fragments ("me" must not pick list_comments).
SELF_READS = (("whoami",), ("get", "me"), ("me",), ("get", "self"), ("get", "user", "info"), ("user", "info"),
              ("get", "viewer"), ("get", "current", "user"), ("get", "my", "profile"), ("get", "profile"),
              ("read", "user", "profile"), ("atlassian", "user", "info"), ("get", "user"))
LIST_READS = (("get", "workspace"), ("list", "workspaces"), ("get", "accessible", "atlassian", "resources"),
              ("list", "teams"), ("list", "projects"), ("find", "projects"), ("list", "bases"), ("list", "boards"),
              ("get", "boards"), ("list", "organizations"), ("find", "organizations"), ("list", "calendars"),
              ("list", "task", "lists"), ("list", "users"))
# An argument the schema doesn't mark required but a call can't do without (Linear's list_comments wants one of
# issueId/projectId; a search wants words).
_NEEDY_ARG = re.compile(r"(?:^|_)(?:ids?|query|q|url|uri|key|path|keywords?|terms?)$|[a-z](?:Id|Ids|Url|Key)$")


def own_names(s: Service, sub: str = "") -> set[str]:
    """The words of the app's own name, as its tool names may start with them (notion-, slack_, trello)."""
    return {w for w in {s.id, sub, *name_words(s.name)} if w}


def _check_words(s: Service, sub: str, name: str) -> tuple[str, ...]:
    words = name_words(name)
    own = own_names(s, sub)
    while len(words) > 1 and words[0] in own:
        words = words[1:]
    return tuple(words)


def _pick_tests(s: Service, sub: str, tools: list[dict]) -> list[tuple[str, dict]]:
    """Small reads to check a connection with, best first (the service's own `test` read first)."""
    out: list[tuple[str, dict]] = []
    if s.test and s.test[0] == sub and len(s.test) > 1 and s.test[1]:
        out.append((s.test[1], dict(s.test[2]) if len(s.test) > 2 else {}))   # args as ((name, value), ...)
    reads = [t for t in tools if _read_only(t, own_names(s, sub)) and not (t.get("inputSchema") or {}).get("required")
             and not set(name_words(t.get("name", ""))) & {"download", "export"} and not _risk(t)]
    known = SELF_READS + LIST_READS

    def rank(t: dict) -> tuple:
        words = _check_words(s, sub, t["name"])
        props = list(((t.get("inputSchema") or {}).get("properties") or {}).keys())
        needy = sum(1 for p in props if _NEEDY_ARG.search(p))
        if words in known:
            return (0, known.index(words), 0)
        first = words[:1]
        if first in (("search",), ("fetch",), ("query",), ("lookup",)):
            kind = 3                              # wants words to search for, almost always
        elif needy:
            kind = 4
        elif first in (("list",), ("get",), ("find",), ("read",)):
            kind = 1
        else:
            kind = 2
        return (kind, len(props), t["name"])
    for t in sorted(reads, key=rank):
        if all(name != t["name"] for name, _args in out):
            out.append((t["name"], {}))
    return out


TEST_TRIES = 3
TEST_CAP = 45.0             # seconds a whole Test may take (Google lists six servers' tools, each up to 30 s)
LATE = "didn't answer in time"


def _in_time(jobs: dict, ends: float) -> dict:
    """Run {key: fn} all at once on daemon threads; {key: ("ok", value) | ("error", exception)} for the ones that
    finished by `ends` (time.monotonic()); the rest are left out (they finish on their own, unwaited)."""
    out: dict = {}

    def run(key, fn):
        try:
            out[key] = ("ok", fn())
        except BaseException as error:           # noqa: BLE001 - handed back to the caller as it came
            out[key] = ("error", error)
    threads = [threading.Thread(target=run, args=item, name=f"connector-test-{item[0]}", daemon=True)
               for item in jobs.items()]
    for t in threads:
        t.start()
    for t in threads:
        t.join(max(0.0, ends - time.monotonic()))
    return dict(out)


def test(name, guide: bool = True) -> tuple[bool, str]:
    """List the tools of every part (all at once) and run one small read, within TEST_CAP seconds in all. Saves
    the state either way. `name`: a connector's name, or the Service itself (one not listed yet: composio.py).
    `guide`: start its guide (connector_guide) when it passed - composio.py does that itself, after its own check."""
    s = name if isinstance(name, Service) else get(name)
    if s is None:
        return False, f"no connector called '{name}'"
    found, notes, broken = {}, [], {}
    ends = time.monotonic() + TEST_CAP
    try:
        sub = (s.test[0] if s.test else "") or s.servers[0][0]
        listed = _in_time({part: (lambda part=part: client(s, part).tools(fresh=True)) for part, _url in s.servers},
                          ends - TEST_CAP / 3)   # the last third is for the check read
        for kind, value in listed.values():     # a sign-in that is gone counts first, whichever part said it
            if kind == "error" and isinstance(value, mcp_client.AuthNeeded):
                raise value
        for part, _url in s.servers:
            late = f"{s.name} {LATE} ({TEST_CAP:.0f} s)" if part == sub else LATE
            kind, value = listed.get(part, ("error", mcp_client.McpError(late)))
            if kind == "error":
                if not isinstance(value, (mcp_client.McpError, vault.VaultError)):
                    raise value
                if part == sub or len(s.servers) == 1:
                    raise value
                broken[part] = str(value)[:160]  # one of several parts (Google's Tasks...) may be off
                continue
            found[part] = [_slim(t, own_names(s, part)) for t in value]
        if not found.get(sub):
            raise mcp_client.McpError(f"{s.name} listed no tools to read with")
        picks = _pick_tests(s, sub, [t["raw"] for t in found.get(sub, [])])[:TEST_TRIES]
        failed = ""
        for pick in picks:                       # one tool wanting an argument it didn't say it needs is no failure
            if time.monotonic() >= ends:
                failed = failed or f"{s.name} {LATE} ({TEST_CAP:.0f} s)"
                break
            kind, result = _in_time({"read": lambda pick=pick: client(s, sub).call(*pick)}, ends).get(
                "read", ("error", mcp_client.McpError(f"{s.name} {LATE} ({TEST_CAP:.0f} s)")))
            if kind == "error":
                raise result
            if not result.is_error:
                notes.append(f"Checked: {pick[0]} answered.")
                failed = ""
                break
            failed = failed or (result.text[:200] or "the test read failed")
        if failed:
            raise mcp_client.McpError(failed)
        if not picks:                            # listing its tools needed the sign-in: that much is proven
            notes.append("Signed in (it listed its tools); it has no read without details to try.")
        if broken:
            notes.append("Not answering: " + "; ".join(f"{part} ({why})" for part, why in broken.items()) + ".")
        total = sum(len(v) for v in found.values())
        _update(s.id, connected=True, signed_out=False, failing=False, tested_at=time.time(), last_error="",
                tools={sub: [{k: v for k, v in t.items() if k != "raw"} for t in ts] for sub, ts in found.items()})
        try:                                     # its guide (connector_guide.py): made once, in the background
            if guide:
                from mint.tools import connector_guide
                connector_guide.ensure_later(s.id)
        except Exception:
            log.debug("guide", exc_info=True)
        return True, f"{total} things it can do. " + " ".join(notes)
    except mcp_client.AuthNeeded as error:
        _update(s.id, signed_out=True, last_error=str(error)[:300])
        if s.kind == "composio":                 # the Composio key, not an app sign-in: composio.py's own words
            return False, str(error)
        return False, "the sign-in is missing or expired - connect it again"
    except mcp_client.McpError as error:
        _update(s.id, last_error=str(error)[:300], **({"failing": True} if state(s.id).get("connected") else {}))
        if s.kind == "composio":                 # the server's words fenced; Mint's own Composio words as they are
            from mint.tools import composio
            return False, composio.error_words(error)
        return False, str(error)
    except vault.VaultError:
        return False, KEYCHAIN_WORDS


# --- checking "connected" again -------------------------------------------------------------------------------

RECHECK_BUDGET = 20.0       # seconds a live re-check of every connected app may take, all of them at once
RECHECK_LOCAL_EVERY = 300.0
RECHECK_LIVE_EVERY = 900.0
GONE_WORDS = "the sign-in is no longer on this Mac - connect it again"
_reverified = {"local": 0.0, "live": 0.0}
_reverify_lock = threading.Lock()


def reverify(live: bool = False, budget: float = RECHECK_BUDGET) -> dict[str, str]:
    """Check that every app marked connected still is: its sign-in is still in the vault (local; a missing
    Keychain key or deleted tokens -> "needs_signin"; a locked Keychain -> "failing"), and with `live` one small
    read each (test()), all at once, waiting `budget` seconds at most (a revoked token -> "needs_signin").
    Off the main thread (app start, Settings open). {id: status} afterwards."""
    marked = [s for s in services() if state(s.id).get("connected") and not state(s.id).get("signed_out")]
    if not marked:
        return {}
    try:
        with vault._lock:
            data = vault._load()
    except vault.VaultError:
        for s in marked:
            _update(s.id, failing=True, last_error=KEYCHAIN_WORDS)
        return {s.id: status(s) for s in marked}
    for s in marked:
        if not _kept(s, _vault_entry(s, data)):
            _forget_clients(s.id)
            _update(s.id, signed_out=True, last_error=GONE_WORDS)
    if live:
        ends = time.monotonic() + max(0.0, budget)
        threads = []
        for s in marked:
            if status(s) not in ("connected", "failing"):
                continue

            def run(cid=s.id):
                try:
                    test(cid)
                except Exception:
                    log.debug("recheck %s", cid, exc_info=True)
            t = threading.Thread(target=run, name=f"recheck-{s.id}", daemon=True)
            t.start()
            threads.append(t)
        for t in threads:                        # still running at the end: its result is saved when it comes
            t.join(max(0.0, ends - time.monotonic()))
    return {s.id: status(s) for s in marked}


def reverify_later(live: bool = False, wait: bool = False) -> bool:
    """reverify() in the background, at most every few minutes (a live one every RECHECK_LIVE_EVERY). For app
    start and Settings open; never per prompt. True when a check was started."""
    now = time.monotonic()
    kind, every = ("live", RECHECK_LIVE_EVERY) if live else ("local", RECHECK_LOCAL_EVERY)
    with _reverify_lock:
        if _reverified[kind] and now - _reverified[kind] < every:
            return False
        _reverified[kind] = now
        if live:
            _reverified["local"] = now

    def run():
        try:
            reverify(live=live)
        except Exception:
            log.debug("recheck", exc_info=True)
    t = threading.Thread(target=run, name="connector-recheck", daemon=True)
    t.start()
    if wait:
        t.join()
    return True


def disconnect(name: str) -> str:
    s = get(name)
    if s is None:
        return f"NOT DONE: no connector called '{name}'."
    if s.kind == "composio":                     # removed from Mint; its sign-in is in the user's Composio account
        from mint.tools import composio
        return composio.remove(s.id)
    if not vault.available():                    # nothing revoked at the app if Mint can't also delete it here
        return f"NOT DONE: {s.name} is still connected: {KEYCHAIN_WORDS}."
    try:
        if s.kind in ("oauth", "own_client"):
            _auth(s).forget()
    except Exception:
        log.debug("revoke", exc_info=True)
    try:
        vault.forget(s.id)
    except vault.VaultError:
        return f"NOT DONE: {s.name} is still connected: {KEYCHAIN_WORDS}."
    _forget_clients(s.id)
    _drop_state(s.id)
    try:
        from mint.tools import connector_guide
        connector_guide.forget(s.id)
    except Exception:
        log.debug("guide", exc_info=True)
    return f"DONE: {s.name} is disconnected and its sign-in is deleted from this Mac."


def save_pasted(name: str, values: dict) -> str:
    """From Mint's own form (hub_setup.py): never through the model."""
    s = get(name)
    if s is None:
        return "no such connector"
    try:
        return _save_pasted(s, values)
    except vault.VaultError:
        return f"not saved: {KEYCHAIN_WORDS}"


def _save_pasted(s: Service, values: dict) -> str:
    clean = {}
    for f in s.fields:
        value = clean_paste(values.get(f))
        if f == "account":
            value = value.lower().split("://")[-1].split(".")[0]
        clean[f] = value
    for f, value in clean.items():
        if value and wrong_paste(s.id, f, value):   # (an earlier right value stays; a wrong one counts as unset)
            return f"not saved: {wrong_paste(s.id, f, value)}"
    for f, value in clean.items():
        if value:
            vault.set_secret(s.id, f, value)
    vault.Slot(s.id, "auth").drop()            # a new client: the old sign-in doesn't belong to it
    _forget_clients(s.id)
    if _pasted_ok(s):
        return "saved"
    have = vault.secrets(s.id)
    return "missing: " + ", ".join(f for f in s.fields if not have.get(f) or wrong_paste(s.id, f, have[f]))


# --- tools of connected apps ----------------------------------------------------------------------------------

def name_words(name: str) -> list[str]:
    """createIssue / save_issue / list-teams -> lower-case words (camelCase split before lowering)."""
    return [w.lower() for w in re.split(r"[_\-.\s]+|(?<=[a-z0-9])(?=[A-Z])", name or "") if w]


def _read_only(tool: dict, own=()) -> bool:
    """Read-only by the app's own annotations, else by the first word of its name - after the app's own name
    (`own`: "trelloReadBoard", "notion-search"). Only that name is skipped: an unknown first word ("reorder") is
    taken as the verb, so a write never passes as a read."""
    notes = tool.get("annotations") or {}
    words = name_words(tool.get("name", ""))
    while len(words) > 1 and words[0] in own:
        words = words[1:]                         # the app's own name first: trelloReadBoard, notion-search
    if notes.get("readOnlyHint") is True:
        # The app's own hint, unless the name says it changes something (an app may mark send_message read-only
        # by mistake): the name wins, so ask_apps and "reads run at once" never reach a change.
        return not _names_a_change(words)
    if notes.get("readOnlyHint") is False or notes.get("destructiveHint"):
        return False
    if not words or words[0] not in READ_VERBS or set(words) & ALWAYS_CHANGE:
        return False
    # Two jobs in one name (get_or_create_label, find_and_replace, fetch_and_send): a read only when every part
    # after "and" / "or" / "then" starts with a read verb too. Other words are nouns (get_order, get_schedule).
    for i, word in enumerate(words[:-1]):
        if word in JOINERS and words[i + 1] not in READ_VERBS | JOINED_NOUNS:
            return False
    return words[-1] not in JOINERS


READ_VERBS = {"get", "list", "search", "read", "find", "fetch", "query", "view", "show", "describe", "whoami",
              "lookup", "count", "download", "export", "retrieve", "browse"}
JOINERS = {"and", "or", "then"}
# Names with these words anywhere are changes (find_replace, search_and_update, get_set_flag); the first word must
# also be a read verb, and every part after "and" / "or" too. Not a complete list of change words.
ALWAYS_CHANGE = {"replace", "delete", "create", "remove", "send", "update", "write", "set"}
# First words that make a name a change, whatever the app's read-only hint says (with ALWAYS_CHANGE anywhere).
CHANGE_VERBS = ALWAYS_CHANGE | {
    "add", "post", "put", "patch", "edit", "modify", "change", "move", "rename", "archive", "unarchive", "close",
    "reopen", "complete", "assign", "unassign", "invite", "share", "publish", "reply", "forward", "comment", "react",
    "insert", "append", "upsert", "save", "upload", "import", "submit", "merge", "approve", "reject", "cancel",
    "trash", "purge", "erase", "clear", "pay", "charge", "refund", "transfer", "purchase", "buy", "order", "mark",
    "schedule", "book", "duplicate", "copy", "restore", "subscribe", "unsubscribe", "star", "unstar", "pin",
    "unpin", "label", "tag", "join", "leave", "kick", "ban", "lock", "unlock", "enable", "disable", "toggle",
    "reset", "revoke", "grant", "link", "unlink", "attach", "detach", "resolve", "run", "execute", "trigger",
    "start", "stop", "make", "new", "draft", "email", "message", "notify", "apply", "manage"}


# First words that are usually nouns: "message_search", "label_list", "order_history" read; "message_user" doesn't.
NOUNISH = {"message", "email", "label", "tag", "schedule", "order", "comment", "draft", "link", "star", "pin",
           "book", "copy", "share", "post"}


def _names_a_change(words: list[str]) -> bool:
    """The name (its words after the app's own name) says it changes something - for a tool the app marks
    read-only: its first word is a change verb (not a noun followed by a read verb: "message_search"), or it does
    two jobs ("get_issue_and_close", "fetch_then_post"). A change word further in is a noun there
    ("get_update_status")."""
    if not words:
        return False
    first_is_noun = words[0] in NOUNISH and len(words) > 1 and (words[1] in READ_VERBS or words[1] in JOINED_NOUNS)
    if words[0] in CHANGE_VERBS and not first_is_noun:
        return True
    if any(w in ALWAYS_CHANGE and not (i and words[i - 1] in READ_VERBS) for i, w in enumerate(words)):
        return True                                # "bulk_delete_issues"; but "get_update_status" reads
    return any(w in JOINERS and words[i + 1] not in READ_VERBS | JOINED_NOUNS for i, w in enumerate(words[:-1]))


# What may follow a joiner and still be a read: "search_public_and_private", "get_issue_and_comments".
JOINED_NOUNS = {"private", "public", "shared", "archived", "closed", "children", "descendants", "replies",
                "comments", "members", "details", "metadata", "content", "contents", "history", "status",
                "labels", "users", "teams", "projects", "files", "attachments"}


def _risk(tool: dict) -> list[str]:
    words = set(name_words(tool.get("name", "")))
    out = []
    if (tool.get("annotations") or {}).get("destructiveHint") or words & {"delete", "remove", "archive", "trash",
                                                                          "purge", "erase"}:
        out.append("deletes")
    if words & {"send", "post", "reply", "forward", "publish", "share", "invite", "message", "email", "comment"}:
        out.append("sends")
    if words & {"pay", "charge", "refund", "transfer", "purchase", "buy", "order", "invoice"}:
        out.append("pays")
    return out


def _slim(tool: dict, own=()) -> dict:
    return {"name": tool["name"], "description": " ".join(str(tool.get("description") or "").split())[:600],
            "schema": tool.get("inputSchema") or {"type": "object"}, "read": _read_only(tool, own), "risk": _risk(tool),
            "notes": {k: v for k, v in (tool.get("annotations") or {}).items()
                      if k in ("readOnlyHint", "destructiveHint")}, "raw": tool}


def tool_list() -> list[dict]:
    """Every tool of every connected app: {"full": "linear.list_issues", "service", "sub", ...}. Whether a tool
    only reads is worked out again here from its name and the app's own notes (never only what an older Mint
    saved): a tool saved without its notes keeps its saved answer unless its name now says it changes things."""
    out = []
    for s in connected():
        for sub, ts in saved_tools(s).items():
            out += [dict(t, full=f"{sub}.{t['name']}", service=s.id, sub=sub, app=s.name) for t in ts]
    return out


def saved_tools(s: Service) -> dict[str, list[dict]]:
    """{sub: [tool]} as last listed (state.json), with `read` worked out again (see tool_list)."""
    out = {}
    for sub, ts in (state(s.id).get("tools") or {}).items():
        own = own_names(s, sub)
        out[sub] = []
        for t in ts:
            if "notes" in t:
                read = _read_only({"name": t["name"], "annotations": t["notes"]}, own)
            else:
                read = bool(t.get("read")) and _name_may_read(t["name"], own)
            out[sub].append(dict(t, read=read))
    return out


def _name_may_read(name: str, own=()) -> bool:
    """False when the name itself says it changes things (two jobs, or a change word) - for tools saved before
    their notes were kept."""
    words = name_words(name)
    while len(words) > 1 and words[0] in own:
        words = words[1:]
    if _names_a_change(words):
        return False
    return not any(w in JOINERS and words[i + 1] not in READ_VERBS | JOINED_NOUNS for i, w in enumerate(words[:-1]))


def find_tool(full: str) -> dict | None:
    full = (full or "").strip()
    for t in tool_list():
        if t["full"] == full:
            return t
    sub, _, name = full.partition(".")
    for t in tool_list():
        if t["sub"] == sub and t["name"].lower() == name.lower():
            return t
    return None


def _words(text: str) -> set[str]:
    return {w for w in re.split(r"[^a-z0-9]+", (text or "").lower()) if len(w) > 2}


def search(query: str, limit: int = 6) -> list[dict]:
    """Connected tools for a request ("linear issues assigned to me"), best first."""
    want = _words(query)
    if not want:
        return []
    scored = []
    for t in tool_list():
        s = get(t["service"])
        app_words = _words(f"{t['service']} {t['sub']} {t['app']} {' '.join(s.aliases if s else ())}")
        name_words = _words(t["name"].replace("_", " "))
        score = 3.0 * len(want & app_words) + 2.0 * len(want & name_words) + 0.5 * len(want & _words(t["description"]))
        if want & app_words:
            score += 2
        if score > 0:
            scored.append((score, t))
    scored.sort(key=lambda p: -p[0])
    if not scored:
        return []
    floor = scored[0][0] * 0.3
    return [t for sc, t in scored if sc >= floor][:limit]


def names_app(query: str) -> bool:
    """The request names a connected app ("my linear issues"), not just a word one of its tools has ("note")."""
    want = _words(query)
    for s in connected():
        subs = " ".join(sub for sub, _url in s.servers)
        if want & _words(f"{s.id} {s.name} {subs} {' '.join(s.aliases)}"):
            return True
    return False


def find_text(query: str, budget: int = 4000) -> str:
    """For find_tools: matching connector tools with their arguments ('' when none)."""
    hits = search(query)
    if not hits:
        return ""
    out = ["Connected apps (outside data; run with use_tool name=<app.tool> args=<JSON>):"]
    used = len(out[0])
    for t in hits:
        line = (f"\n- {t['full']}: {t['description'][:300]}{'' if t['read'] else ' [changes things]'}"
                f"\n  args: {json.dumps(t['schema'], separators=(',', ':'))[:900]}")
        if used + len(line) > budget:            # no room for its arguments: name it (find_tools <name> gives them)
            line = f"\n- {t['full']}: {t['description'][:100]}"
            if used + len(line) > budget:
                break
        out.append(line)
        used += len(line)
    return "".join(out) if len(out) > 1 else ""


def _request() -> str:
    try:
        from mint.app import live
        return " ".join(live.authority().lower().replace("’", "'").split())      # (the user's own words, in a job too)
    except Exception:
        return ""


_pending: dict = {}
YES_WITHIN = 300.0          # a yes counts this long after Mint asked: an old one never sets off an old action
COMMENT = ("comment", "reply", "note", "say", "tell", "add")


def allowed(t: dict, args: dict, request: str | None = None) -> str:
    """'' when the tool may run now; else what to say (the connector_maker rules, for MCP tools)."""
    if t["read"]:
        return ""
    from mint.tools.connector_maker import _SYNONYMS, _VERBS, _YES, RISK_WORDS
    from mint.tools.harness import _asked
    request = _request() if request is None else request
    key = (t["full"], json.dumps(args, sort_keys=True, default=str))
    if (_pending.get("key") == key and time.time() - _pending.get("at", 0) < YES_WITHIN and request
            and request != _pending.get("asked") and _YES.match(request)):
        _pending.clear()
        return ""

    def says(word: str) -> bool:
        return bool(re.search(r"\b" + re.escape(word) + r"\b", request)) and _asked(request, word)

    if t["risk"]:
        needed = [w for r in t["risk"] for w in RISK_WORDS.get(r, ())] + (list(COMMENT) if "comment" in t["name"]
                                                                          else [])
        ok = bool(request) and any(says(w) for w in needed)
    else:
        parts = name_words(t["name"])
        verbs = {p for p in parts if p in _VERBS | {"upsert"}} or ({parts[0]} if parts else set())
        verbs |= {w for v in list(verbs) for w in _SYNONYMS.get(v, ())}
        verbs |= {"update", "change", "edit", "set", "add", "create", "make", "new", "move", "assign", "mark",
                  "close", "complete", "rename", "write", "put", "fill", "append", "insert"} \
            if verbs & {"update", "create", "set", "edit", "add", "make", "write", "insert", "append", "save",
                        "upsert", "new"} else set()
        ok = bool(request) and any(says(w) for w in verbs)
    if ok:
        return ""
    _pending.update(key=key, asked=request, at=time.time())
    what = " and ".join(t["risk"]) or "changes things"
    return (f"NOT DONE: {t['full']} {what} in {t['app']}, and the user's request didn't ask for that. Say what it "
            "would do, ask, and run it again only after their yes.")


def call(full: str, args: dict | None = None) -> str:
    """Run one connector tool (use_tool routes here). DONE/FAILED/NOT DONE first; results are outside data."""
    args = dict(args or {})
    t = find_tool(full)
    if t is None:
        apps = ", ".join(s.name for s in connected()) or "none yet"
        return (f"FAILED: no connected tool called '{full}'. Connected apps: {apps}. find_tools with the job "
                "(e.g. 'linear issues') lists their tools.")
    blocked = allowed(t, args)
    if blocked:
        return blocked
    s = get(t["service"])
    try:
        result = client(s, t["sub"]).call(t["name"], args)
    except mcp_client.AuthNeeded as error:
        _update(s.id, signed_out=True)
        if s.kind == "composio":
            return f"FAILED: {s.name}: {error}."
        return f"FAILED: the {s.name} sign-in expired. Ask the user to say 'connect {s.name}' (it opens the browser)."
    except mcp_client.McpError as error:
        if isinstance(error, mcp_client.NoAnswer) and not t["read"]:
            return (f"UNVERIFIED: {s.name} · {t['name']}: no answer came back, so it may or may not have been done. "
                    "Do NOT run it again: look it up first, and tell the user.")
        if "not found" in str(error).lower() or "unknown tool" in str(error).lower():
            test(s.id)                          # the app changed its tools: read them again
        return f"FAILED: {s.name} · {t['name']}: {_server_words(s, error)}"
    except vault.VaultError:
        return f"FAILED: {s.name}: {KEYCHAIN_WORDS}."
    except (ValueError, OSError) as error:
        return f"FAILED: {s.name} · {t['name']}: {_server_words(s, error)}"
    text = result.text[:RESULT_MAX] or "(no text)"
    if result.is_error:
        return f"FAILED: {s.name} · {t['name']}: {_server_words(s, text[:1500])}"
    worked(s.id)
    return f"{s.name} · {t['name']}:\n{text}"


def _server_words(s: Service, said) -> str:
    """An app's error for the model: fenced as outside data (Composio apps: whatever its length, and Mint's own
    Composio errors as they are - composio.error_words)."""
    if s.kind == "composio":
        from mint.tools import composio
        if isinstance(said, BaseException):
            return composio.error_words(said)
        return composio.fenced(said, cap=1500)
    return _outside(str(said))


def worked(cid: str) -> None:
    """A real read answered: a connection whose last check failed is working again."""
    if state(cid).get("failing"):
        _update(cid, failing=False, last_error="")


# --- words for the model and the user -------------------------------------------------------------------------

def _outside(text: str) -> str:
    """The app's own words inside Mint's FAILED line: fenced as outside data (a FAILED line isn't fenced)."""
    try:
        from mint.core import untrusted
        return untrusted.wrap("app_data", text) if len(text) >= untrusted.MIN_CHARS else text
    except Exception:
        return text


def prompt_line() -> str:
    on = connected()
    if not on:
        return ""
    return ("Connected apps (real data, no window needed): " + ", ".join(s.name for s in on)
            + ". Questions about their data (what's in progress, a project's state, summaries): use_tool "
              "name=ask_apps args={\"question\": <their words>} - it reads deeply and shows the details on screen. "
              "One exact read or a change: find_tools with the app and the job, then use_tool. Prefer these over "
              "opening the app.")


def list_text() -> str:
    rows, setup, ready = [], [], []
    for s in services():
        st = status(s)
        if st == "connected":
            rows.append(f"{s.name} (connected)")
        elif st == "failing":
            rows.append(f"{s.name} (signed in, but its last check didn't work: test it again)")
        elif st == "needs_signin":
            rows.append(f"{s.name} (sign-in expired: connect again)")
        elif st == "off":
            ready.append(s.name)
        else:
            setup.append(s.name)
    out = []
    if rows:
        out.append("Connected: " + "; ".join(rows) + ".")
    if ready:
        out.append("Ready to connect (browser sign-in): " + ", ".join(ready) + ".")
    if setup:
        out.append("Need a one-time setup first: " + ", ".join(setup) + ".")
    out.append("Any other app or MCP server: connector action=connect name=<app> opens Mint's Add a connector "
               "window, which finds it.")
    return " ".join(out)


def status_text(name: str) -> str:
    s = get(name)
    if s is None:
        return f"No connector called '{name}'. " + list_text()
    st, info = status(s), state(s.id)
    words = {"connected": "connected", "failing": "signed in, but its last check read didn't work",
             "needs_signin": "connected before, but the sign-in expired",
             "setup": "needs a one-time setup", "off": "not connected"}[st]
    extra = ""
    if info.get("tools"):
        extra = f" {sum(len(v) for v in info['tools'].values())} tools."
    if info.get("last_error") and st != "connected":
        if s.kind == "composio":                 # the server's words: fenced (Mint's own fixed words plain)
            from mint.tools import composio
            extra += f" Last problem: {composio.problem_words(info['last_error'])}"
        else:
            extra += f" Last problem: {info['last_error'][:160]}"
    return f"{s.name}: {words}. {s.what}{extra}"


def suggestions(installed_bundles: set[str] | None = None) -> list[Service]:
    """Connectors worth offering: their Mac app is installed, or always for the big ones."""
    out = []
    for s in services():
        if status(s) == "connected":
            continue
        if installed_bundles and set(s.bundles) & installed_bundles:
            out.append(s)
    return out


# --- the tool -------------------------------------------------------------------------------------------------

PROMPT = """Connectors - real connections to apps' own data (Linear, Notion, Jira, Todoist, Google Gmail/Drive/Docs/\
Sheets/Calendar, Slack, GitHub, Airtable...), no window needed. "Connect Linear" -> connector action=connect \
name=linear (opens the browser; the user clicks Allow; tell them that). One-time setups (Google, Slack, GitHub) -> action=setup name=<it>: Mint shows the steps and its own form - NEVER ask the user to say or type a \
client secret, token or key in the chat. "Which apps are connected?" -> action=list. An app not listed -> \
action=connect name=<app> (e.g. "connect my Zepto", "add the Swiggy MCP"): Mint's Add a connector window opens, \
finds the app's official MCP server and checks it; the user presses Connect there. Using a \
connected app: find_tools with the app and the job, then use_tool with the tool's full name (e.g. \
linear.list_issues). Reading runs at once; anything that changes, sends or deletes needs the user's request to \
ask for it - otherwise say what it would do and ask. action=disconnect only when the user asks. Composio (optional, \
the user's own key; apps Mint has no connector for, e.g. HubSpot, Salesforce): action=setup name=composio opens \
Mint's key form; then action=connect name="<app> through Composio". Mail, Calendar, Notes, Reminders, Messages \
and Finder always stay local. The apps on this Mac and how Mint drives their windows are a different thing: the \
apps tool."""


def declarations():
    from google.genai import types
    S = types.Type.STRING
    return [types.FunctionDeclaration(
        name="connector",
        description=("Real connectors to apps' data (Linear, Notion, Jira, Todoist, Google, Slack, GitHub, Airtable, "
                     "or ANY other app or MCP server, e.g. Zepto, Swiggy): list, status, connect (browser sign-in; an "
                     "app Mint has no ready connector for opens Mint's Add a connector window, which finds its "
                     "official MCP server), setup (steps + Mint's own form for a client ID or token), test, "
                     "disconnect, build (same window as connect for a new app)."),
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "action": types.Schema(type=S, enum=["list", "status", "connect", "setup", "test", "disconnect",
                                                 "build", "save_built"]),
            "name": types.Schema(type=S, description="The app or service, in the user's words."),
            "plan_id": types.Schema(type=S, description="save_built: the id build gave (after the user's yes)")},
            required=["action"])),
        types.FunctionDeclaration(
            name="app_data",
            description=("Run a connected app's own tool (Linear, Notion, Google...): its full name as find_tools "
                         "lists it (e.g. linear.list_issues) and its arguments. Usually reached through use_tool."),
            parameters=types.Schema(type=types.Type.OBJECT, properties={
                "tool": types.Schema(type=S, description="The tool's full name, app.tool."),
                "args": types.Schema(type=S, description="Its arguments as a JSON object.")},
                required=["tool"]))]


def tool(args: dict) -> str:
    action = str(args.get("action") or "list").lower()
    name = str(args.get("name") or "").strip()
    try:
        if action == "list":
            return list_text()
        if action == "status":
            return status_text(name) if name else list_text()
        if action == "connect":
            if name and not _exactly(name):
                from mint.tools import composio
                if composio.wants(name):         # "through Composio", or a Composio app with the user's key set
                    return composio.connect_in_background(name)
            if name and not _exactly(name):      # not one of Mint's: the finder (official MCP server, by research)
                opened = _open_finder(name)
                if opened:
                    return opened
            return _connect_in_background(name)
        if action == "setup":
            if _norm(name) == "composio":
                from mint.ui import composio_setup
                return composio_setup.start()
            from mint.ui import hub_setup
            return hub_setup.start(name)
        if action == "test":
            ok, words = test(name)
            return ("DONE: " if ok else "FAILED: ") + words
        if action == "disconnect":
            from mint.tools.harness import _asked
            request = _request()
            if not request or not any(_asked(request, w) for w in ("disconnect", "remove", "delete", "forget",
                                                                     "sign out", "log out", "unlink", "turn off")):
                return "NOT DONE: the user didn't ask to disconnect it. Ask first."
            return disconnect(name)
        if action == "build":
            opened = _open_finder(name) if name and not _exactly(name) else ""
            if opened:
                return opened
            from mint.tools import hub_builder
            return hub_builder.build(name)
        if action == "save_built":
            from mint.tools import hub_builder
            return hub_builder.save(str(args.get("plan_id") or ""))
        return f"FAILED: connector has no action '{action}'."
    except Exception as error:
        log.exception("connector")
        return f"FAILED: {error}"


def _exactly(name: str) -> Service | None:
    """One of Mint's connectors by its own id, name, alias or part - not get()'s first-word guess ("Google Maps"
    is not Google, "Slack Huddles" not Slack)."""
    s = get(name)
    want = _norm(name)
    if s is None or not want:
        return None
    names = {s.id, _norm(s.name), _norm(s.name).split(" (")[0]} | {_norm(a) for a in s.aliases} | {
        sub for sub, _u in s.servers}
    return s if want in names or want in {n.split()[0] for n in names if n} and len(want.split()) == 1 else None


def _open_finder(name: str) -> str:
    """Mint's "Add a connector" window, looking for `name` (connector_popup.py): the user sees what was found and
    presses Connect there - nothing is saved or signed in before. "" when the window can't open (no screen)."""
    try:
        from mint.ui import connector_popup
        if connector_popup.open(name) is False:
            return ""
    except Exception:
        log.debug("finder window", exc_info=True)
        return ""
    return (f"OPENED: asked Mint's Add a connector window to open and find {name}'s official connector (its MCP "
            "server), checking that it works. Tell the user, in one short sentence, to look for that window and "
            "press Connect there if it shows - nothing connects until they do.")


def _connect_in_background(name: str) -> str:
    """The browser sign-in can take minutes: start it, answer now, and say the outcome when it is done."""
    s = get(name)
    if s is None or s.fields and not _pasted_ok(s):
        return connect(name)                     # an instant answer (not found / needs setup)
    if status(s) == "connected" and not state(s.id).get("signed_out"):
        ok, words = test(s.id)
        if ok:
            return f"DONE: {s.name} is already connected. {words}"

    def run():
        try:
            words = connect(s.id)                # progress stays quiet: only the outcome is told, once
        except Exception as error:
            log.exception("connect %s", s.id)
            words = f"FAILED: {s.name} isn't connected: {error}"
        from mint.app.pending_work import report
        done = words.startswith("DONE")
        _tell(report(words.split(": ", 1)[-1] if done else words.replace("FAILED: ", ""), done))

    threading.Thread(target=run, name=f"connect-{s.id}", daemon=True).start()
    return (f"STARTED: Mint opened the browser to connect {s.name}. Tell the user to sign in there and press Allow; "
            "Mint says when it is connected.")


def _tell(text: str) -> None:
    """The outcome of a sign-in that finished after the turn: a notification, and Mint says it."""
    try:
        from mint.tools import everyday as skills
        skills.notify("Connectors", text[:200])
    except Exception:
        pass
    try:
        from mint.app.pending_work import report
        from mint.tools.work import _notify_mint
        _notify_mint(report(f"(Mint's connector sign-in, not the user.) {text} Tell the user now, in one short "
                            "sentence.", getattr(text, "ok", None)))
    except Exception:
        log.info("connector: %s", text)


HANDLERS = {"connector": tool, "app_data": lambda a: call(str(a.get("tool") or a.get("name") or ""),
                                                          _json_args(a.get("args")))}


def _json_args(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(str(raw or "").strip() or "{}")
        return value if isinstance(value, dict) else {}
    except ValueError:
        return {}


def health() -> dict:
    """For the doctor / settings: {id: status}."""
    return {s.id: status(s) for s in services()}


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "probe":
        for s in services():
            for sub, url in s.servers:
                print(s.id, sub, mcp_client.probe(url))
    else:
        print(list_text())

