# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Add any connector from plain words or a link: "Zepto", "I want to connect to the Zepto MCP",
"https://mcp.zepto.co.in/mcp".

    find(text, say)   what the user typed -> a plan to show (nothing is saved, nothing signs in):
                        a link        that MCP server, checked live (it answers, and how it signs in)
                        words         Mint's ready connectors first (Linear, Slack...), then the official MCP
                                      Registry, then Claude Haiku with web search (Gemini with Google Search when
                                      Mint's Claude isn't signed in) for the app's official MCP server - checked
                                      live too. No MCP server at all: the REST builder (hub_builder.plan).
    connect(plan, values, say)   after the user's Connect in the popup: saved as connections/built/<id>.json,
                      any pasted key into the vault, then the browser sign-in and a live read (hub.connect).

How a server signs in (mcp_client.probe):
    oauth       OAuth with open registration: the browser, the user's own account, Allow - nothing to paste
    own_client  OAuth without open registration: a client ID the user makes on the app's developer page
    token       answers 401 with no OAuth: a key the user makes (in its own header when the docs say so)
    open        answers without any sign-in

A server found by research counts as the app's own when its address carries the app's name (mcp.zepto.co.in for
Zepto) or is on the app's website; anything else is shown with a plain warning, and connecting it is the user's
call. A link the user pasted is theirs: Mint checks that it answers like an MCP server and says who runs it.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import re
import time
import urllib.parse

from mint.tools import hub
from mint.tools import hub_builder
from mint.tools import mcp_client

log = logging.getLogger("mint.tools.connector_finder")

OWN_CLIENT_PORT = 47653                        # the sign-in return address an app made by the user must list
OWN_CLIENT_REDIRECT = f"http://127.0.0.1:{OWN_CLIENT_PORT}/callback"
_URL = re.compile(r"https?://[^\s<>\"'`]+", re.I)
# Words around an app's name that aren't the name: "I want to connect to the Zepto MCP server, please".
FILLER = {
    "i", "id", "i'd", "we", "want", "wanna", "would", "like", "love", "to", "connect", "connecting", "connection",
    "connector", "connectors", "add", "link", "integrate", "integration", "set", "setup", "up", "hook", "the", "a",
    "an", "my", "our", "mcp", "mcps", "server", "servers", "remote", "official", "app", "apps", "with", "please",
    "pls", "can", "could", "you", "me", "into", "in", "mint", "hey", "for", "plugin", "plugins", "tool", "tools",
    "use", "using", "of", "and", "account", "it", "let's", "lets", "help", "how", "do", "is", "there", "any",
    "make", "get", "new", "service", "data", "access", "through", "via", "on", "from", "this", "mac", "model",
    "context", "protocol"}


def parse(text: str) -> tuple[str, str]:
    """(link, app name) from what the user typed; either may be empty."""
    text = " ".join(str(text or "").split())
    found = _URL.search(text)
    url = found.group(0).rstrip(".,;:!?)]}") if found else ""
    rest = (text[:found.start()] + " " + text[found.end():]) if found else text
    words = [w for w in re.split(r"[\s,;:!?()\"]+", rest) if w]
    kept = [w for w in words if w.lower().strip(".'’") not in FILLER]
    name = " ".join(kept).strip(" .'’")
    if name and name == name.lower():
        name = " ".join(w[:1].upper() + w[1:] for w in name.split())
    return url, name[:60]


def name_from(url: str) -> str:
    """mcp.zepto.co.in -> Zepto, api.githubcopilot.com -> Githubcopilot, mcp.linear.app -> Linear."""
    site = hub_builder.site_of(url)
    label = site.split(".")[0] if site else ""
    return (label[:1].upper() + label[1:]) if label else "Connector"


def _private_host(url: str) -> bool:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if not host or host in ("localhost",) or host.endswith((".local", ".internal", ".localhost")):
        return True
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified


# Domains where anyone can have a subdomain: a server there is never "the app's own" by its address.
SHARED_HOSTS = {"github.io", "vercel.app", "netlify.app", "herokuapp.com", "workers.dev", "pages.dev",
                "notion.site", "web.app", "firebaseapp.com", "glitch.me", "replit.app", "repl.co", "onrender.com",
                "fly.dev", "railway.app", "deno.dev", "azurewebsites.net", "cloudfront.net", "appspot.com",
                "ngrok.io", "ngrok-free.app", "trycloudflare.com", "modal.run", "smithery.ai", "gitbook.io",
                "blogspot.com", "wordpress.com", "framer.app", "webflow.io", "supabase.co", "run.app"}
# Words too common to make a domain the app's own ("Acme App" doesn't own app.com).
GENERIC = {"app", "apps", "mail", "cloud", "api", "mcp", "server", "web", "get", "the", "my", "online", "connect",
           "data", "hub", "labs", "tech", "inc", "ai", "io", "dev", "store", "shop", "pay", "chat", "docs"}


# A vendor whose domain isn't its name, spelled the way the domain's name part is: squareup.com is Square's own.
ALIASES = {"squareup": "square"}


def _flat(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def owns(name: str, url: str) -> bool:
    """The server is on the app's own domain: the registrable domain's name part IS the app's name (or one of its
    words) - zepto.co.in for Zepto, swiggy.com for Swiggy Instamart; never evil-zepto-login.com or
    zepto.attacker.io. `name` is what the user asked for, not what a web page or a model called the app."""
    site = hub_builder.site_of(url)
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if not site or any(host == d or host.endswith("." + d) for d in SHARED_HOSTS):
        return False
    label = _flat(site.split(".")[0])
    label = ALIASES.get(label, label)
    if not label or label in GENERIC:
        return False
    words = [_flat(w) for w in re.split(r"[\s\-_.]+", name or "") if len(_flat(w)) >= 3]
    return label == _flat(name) or label in [w for w in words if w not in GENERIC]


def link_ok(url: str) -> str:
    """'' when Mint may use this link the user gave, else plain words why not."""
    url = str(url or "")
    if not url:
        return "paste the server's link (it starts with https://)"
    if not mcp_client.safe_endpoint(url, url):
        return "that link must start with https:// (Mint never sends a sign-in over plain http)"
    return ""


def found_ok(url: str) -> bool:
    """A link research found: https, a public host - never this Mac or the home network."""
    return str(url or "").lower().startswith("https://") and mcp_client.safe_endpoint(url) and not _private_host(url)


def _ready_for(url: str) -> hub.Service | None:
    """Mint's own catalog entry for this server address, if it has one."""
    want = url.rstrip("/").lower()
    for s in hub.SERVICES:
        if any(u.rstrip("/").lower() == want for _sub, u in s.servers):
            return s
    return None


def _ready_plan(s: hub.Service) -> dict:
    st = hub.status(s)
    return {"kind": "ready", "id": s.id, "name": s.name, "slug": s.slug, "what": s.what, "status": st,
            "official": True, "server": s.servers[0][1] if s.servers else "", "site": (s.domains or ("",))[0],
            "how": ("Already connected." if st in ("connected", "failing") else
                    "A one-time setup first: Mint shows the steps and a form." if st == "setup" else
                    "Sign in with your own account in the browser and press Allow - nothing to paste."),
            "examples": list(s.examples[:2]), "source": "Mint's list"}


def _same(a: str, b: str) -> bool:
    return str(a or "").rstrip("/") == str(b or "").rstrip("/")


def server_of(path) -> tuple[bool, str, str]:
    """(the file exists, its first server address or "", the id inside it or "") - any content, never raising: a
    file that isn't a connector reads as one with no server."""
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return False, "", ""
    except (OSError, ValueError):
        return True, "", ""
    if not isinstance(data, dict):
        return True, "", ""
    servers = data.get("servers")
    first = servers[0] if isinstance(servers, list) and servers else None
    url = first[1] if isinstance(first, (list, tuple)) and len(first) >= 2 and isinstance(first[1], str) else ""
    cid = data.get("id") if isinstance(data.get("id"), str) else ""
    return True, url, cid


def _claims(cid: str) -> list[str]:
    """The servers of every file that is connector `cid` (by the id inside it; a file with none by its name)."""
    out = []
    for f in hub.BUILT_DIR.glob("*.json"):
        exists, url, inside = server_of(f)
        if exists and (inside or f.stem) == cid:
            out.append(url)
    return out


def _kept_ids() -> set[str]:
    """Ids that have a sign-in or pasted keys in the vault."""
    from mint.core import vault
    return set(vault.known())


def orphans() -> list[str]:
    """Ids with keys kept in the vault but no connector file (and not one of Mint's own): left by a file that was
    deleted by hand. remove(<id>) cleans one up."""
    own = {s.id for s in hub.SERVICES}
    return [cid for cid in sorted(_kept_ids()) if cid not in own and not _claims(cid)]


def free_for(cid: str, server: str) -> bool:
    """`cid` can be `server`'s id: nothing else claims it, and its file name isn't another connector's file."""
    exists, _url, inside = server_of(hub.BUILT_DIR / f"{cid}.json")
    if exists and (inside or cid) != cid:
        return False
    return all(not url or _same(url, server) for url in _claims(cid))     # (a damaged file gives its name up:
                                                                          # make_room deletes its sign-in first)


def make_room(cid: str, server: str) -> str:
    """Before a connector is written as `cid` for `server`: a sign-in kept under `cid` that any other server (or an
    unreadable file) could have made is deleted first, and so is the sign-in of a different connector whose file is
    about to be overwritten - a key never passes to a different server. "" when ready."""
    claims = _claims(cid)
    if not all(url and _same(url, server) for url in claims) or (not claims and cid in _kept_ids()):
        problem = _sign_out(cid)          # (no file at all but a key kept under this id: an orphan, never inherited)
        if problem:
            return problem
    path = hub.BUILT_DIR / f"{cid}.json"
    exists, url, inside = server_of(path)
    if exists and inside and inside != cid and not _same(url, server):
        return _release(inside, url, path)      # the file overwritten was connector `inside`
    return ""


def _release(cid: str, server: str, path) -> str:
    """The file `path` (connector `cid` on `server`; `server` "" for a damaged file) is going: its sign-in goes too
    - unless another file is still that connector. Another healthy file with this id on the same server is the
    very same connector; for a damaged file (it can't say its server) any other file with this id is the real one.
    A file with another server under the same id doesn't keep it: whose key it is can't be told, and a key must
    never reach a server it wasn't made for (that one signs in again)."""
    for f in hub.BUILT_DIR.glob("*.json"):
        if f == path:
            continue
        _exists, url, other = server_of(f)
        if (other or f.stem) != cid or not url:
            continue
        if not server or _same(url, server):
            return ""
    return _sign_out(cid)


def _sign_out_file(stem: str, inside: str, server: str | None) -> str:
    """A file's sign-in is kept under its connector's id - the id inside it, or its name when it has none - and
    only that one goes (see _release); never a sign-in that merely shares the file's name."""
    # A file with no id inside is one hub never loads: it can't say whose sign-in a same-named one is (damaged).
    return _release(inside or stem, (server or "") if inside else "", hub.BUILT_DIR / f"{stem}.json")


def _remove_file(path) -> str:
    """This exact file: its sign-in deleted, then the file. -> "removed" or why not."""
    _exists, url, inside = server_of(path)
    problem = _sign_out_file(path.stem, inside, url)
    if problem:                                 # its sign-in is still here: keep the file so it can be removed later
        return problem
    path.unlink(missing_ok=True)
    return "removed"


def _new_id(name: str, url: str) -> str:
    """A file name for it: its name, kept apart from Mint's own connectors (and from another server of that name)."""
    cid = hub_builder.slug(name)
    reserved = set()
    for s in hub.SERVICES:                      # never a word that names one of Mint's own ("drive" is Google)
        names = {s.id, hub._norm(s.name), hub._norm(s.name).split(" (")[0]} | {hub._norm(a) for a in s.aliases} \
            | {sub for sub, _u in s.servers}
        reserved |= {n.replace(" ", "_") for n in names if n} | {n.split()[0] for n in names if n}
    if cid in reserved or cid.split("_")[0] in reserved:
        cid = f"{cid}_mcp"
    base, n = cid, 1
    for f in sorted(hub.BUILT_DIR.glob("*.json")):    # this very server already has an id under this name: keep it
        _exists, old, inside = server_of(f)
        have = inside or f.stem
        if old and _same(old, url) and (have == base or have.startswith(base + "_")) and free_for(have, url):
            return have
    while True:
        if free_for(cid, url):
            return cid
        n += 1
        host = hub_builder.slug(urllib.parse.urlsplit(url).hostname or "x")[:20]
        cid = f"{base}_{host}" if n == 2 else f"{base}_{host}_{n - 1}"


def from_url(url: str, name: str = "", say=None, official: bool | None = None, source: str = "link",
             what: str = "", key_page: str = "", key_header: str = "", site: str = "") -> dict:
    """A plan for one MCP server address: probed live (it answers? how does it sign in?)."""
    say = say or (lambda _t: None)
    url = url.strip()
    name = (name or "").strip() or name_from(url)
    problem = link_ok(url)
    if problem:
        return {"name": name, "error": problem}
    ready = _ready_for(url)
    if ready is not None:
        return _ready_plan(ready)
    host = urllib.parse.urlsplit(url).hostname or ""
    say(f"Checking that {host} answers…")
    p = mcp_client.probe(url)
    if not p.get("reachable"):
        return {"name": name, "server": url, "error": (f"{host} didn't answer. Check the link - an MCP server's "
                                                       "link usually ends in /mcp or /sse")}
    if p.get("auth") != "oauth" and not p.get("mcp") and p.get("status") != 401:
        # A web page, a 404, a 500...: not an MCP server - never ask for a key to send there.
        return {"name": name, "server": url, "error": (f"{host} answered, but not like an MCP server. Check the "
                                                       "link - an MCP server's link usually ends in /mcp or /sse")}
    run_by = hub_builder.site_of(url)
    if official is None:
        official = owns(name, url)
    plan = {"id": _new_id(name, url), "name": name, "server": url, "site": run_by, "official": bool(official),
            "source": source, "what": what or f"{name}'s tools, through its MCP server.", "fields": [],
            "setup": [], "setup_url": "", "redirect_port": 0, "token_header": "", "token_prefix": "Bearer "}
    auth = p.get("auth")
    if auth == "oauth" and (p.get("dcr") or p.get("cimd")):
        plan.update(kind="oauth", how=f"Sign in with your own {name} account in the browser and press Allow - "
                                      "nothing to paste.")
    elif auth == "oauth":
        plan.update(kind="own_client", fields=["client_id"], optional=["client_secret"],
                    redirect_port=OWN_CLIENT_PORT,
                    how=(f"{name} wants an app you make once on its developer page; then you sign in in the "
                         "browser."),
                    setup=[f"On {name}'s developer page, make an OAuth app (any name, e.g. 'Hey Mint').",
                           f"Add this redirect URL exactly: {OWN_CLIENT_REDIRECT}",
                           "Copy its Client ID (and Client secret, if it shows one) into the boxes below."],
                    setup_url=key_page if key_page.startswith("https://") else "")
    elif auth == "none":
        plan.update(kind="open", how="It needs no sign-in: Mint can use it right away.")
    else:
        header = key_header.strip() if re.fullmatch(r"[A-Za-z0-9-]{1,40}", key_header.strip() or "-") else ""
        if header.lower() == "authorization":
            header = ""
        plan.update(kind="token", fields=["token"], token_header=header, token_prefix="" if header else "Bearer ",
                    how=f"It wants a key (API key or token) you make on {name}'s site.",
                    setup=[f"Make an API key or token on {name}'s site.", "Paste it in the box below."],
                    setup_url=key_page if key_page.startswith("https://") else "")
    return plan


# --- research --------------------------------------------------------------------------------------------------

RESEARCH = """The user of a Mac assistant typed: "{text}". They want to connect it to {name} through MCP \
(Model Context Protocol) - like adding a custom connector in Claude or ChatGPT.
1. Run WebSearch now (never answer from memory): "{name} official MCP server URL", and "{name} MCP github" if needed.
2. WebFetch the most official page you found (the vendor's own docs or its own GitHub organisation) to confirm the \
exact https URL of {name}'s REMOTE MCP server (streamable HTTP or SSE, not a package to install).
Reply with ONLY this JSON (no other text):
{{"app": "proper name", "website": "vendor's main domain", "mcp_url": "exact https URL, or empty if none", \
"official": true if run by {name} itself, "sign_in": "oauth|api_key|none|unknown", \
"key_page": "https URL where a user makes the key, if api_key", "key_header": "header the key goes in, if not \
Authorization", "what": "one plain line: what it lets you do", "source": "the page that gives the URL"}}"""


def _json_in(text: str) -> dict:
    start = (text or "").find("{")
    if start < 0:
        return {}
    try:
        data = json.JSONDecoder().raw_decode(text[start:])[0]
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _brain() -> str:
    try:
        from mint.core import prefs
        return str(prefs.get("brain") or "gemini")
    except Exception:
        return "gemini"


def research(text: str, name: str, say=None) -> dict:
    """What the web says about `name`'s MCP server: ChatGPT with web search on the user's ChatGPT plan (when that is
    the thinking brain), else Claude Haiku with web search on the user's Claude plan, else
    Gemini with Google Search (hub_builder.research). {} when neither found anything."""
    say = say or (lambda _t: None)
    brain = _brain()
    try:
        if brain == "chatgpt":                       # one brain at a time: no Claude behind ChatGPT
            from mint.agents import codex_plan
            if codex_plan.can_search():
                say(f"Searching the web for {name}'s connector (ChatGPT)…")
                data = _json_in(codex_plan.ask_web(RESEARCH.format(text=text.replace('"', "'"), name=name),
                                                   timeout=150))
                if data:
                    data["by"] = "ChatGPT"
                    return data
        elif brain == "claude":                      # Gemini chosen: straight to Gemini, whatever is signed in
            from mint.agents import claude_plan
            if claude_plan.can_search():
                say(f"Searching the web for {name}'s connector (Claude Haiku)…")
                data = _json_in(claude_plan.ask_web(RESEARCH.format(text=text.replace('"', "'"), name=name),
                                                    timeout=150))
                if data:
                    data["by"] = "Claude Haiku"
                    return data
    except Exception as error:
        log.info("%s research %s: %s", "chatgpt" if brain == "chatgpt" else "claude", name, str(error)[:160])
    say(f"Searching the web for {name}'s connector (Gemini)…")
    try:
        info = hub_builder.research(name)
    except Exception as error:
        log.info("gemini research %s: %s", name, str(error)[:160])
        return {}
    if not info:
        return {}
    return {"app": name, "website": info.get("website") or "", "mcp_url": info.get("mcp_url") or "",
            "sign_in": "api_key" if (info.get("auth") or {}).get("type") in ("bearer", "header") else "unknown",
            "key_page": info.get("token_page") or "", "what": "", "source": info.get("docs") or "", "by": "Gemini",
            "_info": info}


# --- find -------------------------------------------------------------------------------------------------------

def find(text: str, say=None) -> dict:
    """What the user typed -> a plan (see the module notes); {"error": ...} with plain words when there's none."""
    say = say or (lambda _t: None)
    started = time.monotonic()
    url, name = parse(text)
    if url:
        plan = from_url(url, name, say)
    elif not name:
        return {"error": "Type an app's name (for example Zepto) or paste its MCP server link."}
    else:
        plan = _by_name(text, name, say)
    plan.setdefault("asked", text)
    plan["took"] = round(time.monotonic() - started, 1)
    return plan


def _by_name(text: str, name: str, say) -> dict:
    ready = hub.get(name)
    if ready is not None and _norm(name) in _names(ready):
        return _ready_plan(ready)
    say("Looking in the official MCP Registry…")
    try:
        hits = hub_builder.own_servers(name)
    except Exception:
        hits = []
    for hit in hits[:3]:
        plan = from_url(hit["url"], name, say, official=True, source="the official MCP Registry",
                        what=(hit.get("description") or "")[:200])
        if not plan.get("error"):
            return plan
    info = research(text, name, say)
    app = " ".join(str(info.get("app") or name).split())[:60] or name
    if _flat(name) not in _flat(app):           # the model's name for it is only kept when it agrees with the user's
        app = name
    mcp_url = str(info.get("mcp_url") or "").strip()
    if mcp_url and found_ok(mcp_url):
        website = str(info.get("website") or "")
        official = owns(name, mcp_url)          # the user's own words decide "official", not the research
        plan = from_url(mcp_url, app, say, official=official,
                        source=f"web search ({info.get('by', 'research')})", what=str(info.get("what") or "")[:200],
                        key_page=str(info.get("key_page") or ""), key_header=str(info.get("key_header") or ""),
                        site=website)
        plan["source_url"] = str(info.get("source") or "")[:300] if str(info.get("source") or "").startswith(
            "https://") else ""
        if not plan.get("error"):
            return plan
        log.info("found %s but it didn't answer: %s", mcp_url, plan.get("error"))
    # No MCP server: the app's REST API, from its docs (Gemini reads them; nothing is saved yet).
    say(f"No MCP server found for {app} - reading its API docs instead…")
    try:
        p = hub_builder.plan(app, found=info.get("_info")) if info.get("_info") else hub_builder.plan(app)
    except Exception as error:
        p = {"error": str(error)}
    if p.get("error"):
        return {"name": app, "error": (f"couldn't find a way to connect {app}: no MCP server, and "
                                       f"{p['error']}. If you have its MCP link, paste it instead")}
    with hub_builder._lock:
        hub_builder._plans[p["id"]] = p
    return {"kind": "rest", "id": p["id"], "name": p["name"], "what": p.get("what", ""), "how": p.get("how", ""),
            "official": True, "site": (p.get("domains") or [""])[0], "fields": list(p.get("fields") or []),
            "setup": list(p.get("setup") or []), "setup_url": p.get("setup_url", ""),
            "source": "the app's API docs", "server": (p.get("servers") or [["", ""]])[0][1]}


def _norm(text: str) -> str:
    return hub._norm(text)


def _names(s: hub.Service) -> set[str]:
    out = {s.id, _norm(s.name)} | {_norm(a) for a in s.aliases} | {sub for sub, _u in s.servers}
    out |= {_norm(s.name).split()[0]} if _norm(s.name) else set()
    return out


# --- connect ----------------------------------------------------------------------------------------------------

def _sign_out(cid: str) -> str:
    """Delete `cid`'s sign-in from this Mac: through hub when it can read the file, else straight from the vault (a
    damaged file can still have a token there). "" when done, else plain words why not. A file with one of Mint's
    own ids is only a shadow (hub never loads it): Mint's own sign-in under that id is never touched."""
    if cid in {s.id for s in hub.SERVICES}:
        return ""
    s = hub.get(cid)
    if s is not None and s.id == cid:
        words = hub.disconnect(cid)
        return "" if words.startswith("DONE") else words.split(": ", 1)[-1]
    from mint.core import vault
    if not vault.available():
        return hub.KEYCHAIN_WORDS
    try:
        vault.forget(cid)
    except vault.VaultError:
        return hub.KEYCHAIN_WORDS
    hub._forget_clients(cid)
    hub._drop_state(cid)
    try:
        from mint.tools import connector_guide
        connector_guide.forget(cid)
    except Exception:
        log.debug("guide", exc_info=True)
    return ""


def save(plan: dict) -> str:
    """Write the plan as connections/built/<id>.json (a hub connector). -> its id."""
    cid = plan["id"]
    path = hub.BUILT_DIR / f"{cid}.json"
    problem = make_room(cid, plan["server"])    # another server under this name: its sign-in doesn't belong here
    if problem:
        raise RuntimeError(problem)
    data = {"id": cid, "name": plan["name"], "kind": plan["kind"], "servers": [[cid, plan["server"]]],
            "what": plan.get("what", ""), "domains": [plan["site"]] if plan.get("site") else [],
            "fields": list(plan.get("fields") or []), "setup": list(plan.get("setup") or []),
            "setup_url": plan.get("setup_url", ""), "built": time.strftime("%Y-%m-%d"),
            "source": plan.get("source", ""), "official": bool(plan.get("official")),
            "verified": "added by the user; checked live when connected",
            "redirect_port": int(plan.get("redirect_port") or 0), "token_header": plan.get("token_header", ""),
            "token_prefix": plan.get("token_prefix", "Bearer ")}
    hub.BUILT_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    tmp.replace(path)
    return cid


def _drop_older(cid: str, server: str) -> None:
    """After `cid` connected: an older entry for this very server (an earlier try, under another name) goes."""
    for other in hub.BUILT_DIR.glob("*.json"):
        _exists, url, inside = server_of(other)
        if other.stem == cid or inside == cid or not url or not _same(url, server):
            continue
        _remove_file(other)


def connect(plan: dict, values: dict | None = None, say=None, opener=None) -> tuple[bool, str]:
    """The user pressed Connect: save it, keep any pasted values, sign in, read once. Blocking (the browser
    sign-in can take minutes) - on a worker thread. -> (worked, plain words)."""
    say = say or (lambda _t: None)
    values = {k: hub.clean_paste(v) for k, v in (values or {}).items() if hub.clean_paste(v)}
    kind = plan.get("kind")
    if plan.get("error") or not kind:
        return False, plan.get("error") or "nothing to connect"
    if kind == "rest":
        p = hub_builder._plans.get(plan["id"])
        if not p:
            return False, "that plan is gone - look it up again"
        words = hub_builder.save_now(plan["id"])
        return not words.startswith(("NOT DONE", "FAILED")), words.split(": ", 1)[-1]
    if kind == "ready":
        s = hub.get(plan["id"])
        if s is None:
            return False, "that connector is gone"
        if s.fields and values:
            saved = hub.save_pasted(s.id, values)
            if saved != "saved":
                return False, saved
        if s.fields and not hub._pasted_ok(s):
            return False, "needs_setup"
        words = hub.connect(s.id, say=say, opener=opener, again=hub.status(s) == "failing")
        return words.startswith("DONE"), words.split(": ", 1)[-1]
    missing = [f for f in plan.get("fields") or [] if not values.get(f)]
    if missing:
        return False, "paste the " + " and ".join(f.replace("_", " ") for f in missing) + " first"
    try:
        cid = save(plan)
    except RuntimeError as error:
        return False, str(error)
    s = hub.get(cid)
    if s is None or s.id != cid:
        return False, "couldn't save the connector"
    if plan.get("fields"):
        from mint.core import vault
        try:
            vault.Slot(cid, "auth").drop()        # new values: an old sign-in doesn't belong to them
            for field in list(plan["fields"]) + list(plan.get("optional") or []):
                vault.set_secret(cid, field, values.get(field, ""))
        except vault.VaultError:
            return False, hub.KEYCHAIN_WORDS
    if kind in ("oauth", "own_client"):
        say(f"Opening your browser - sign in to {plan['name']} there and press Allow…")
    else:
        say(f"Checking {plan['name']}…")
    words = hub.connect(cid, say=say, opener=opener, again=True)
    if words.startswith("DONE"):
        _drop_older(cid, plan["server"])
    return words.startswith("DONE"), words.split(": ", 1)[-1]


def remove(cid: str) -> str:
    """An added connector, gone: its sign-in deleted, its file removed."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", cid or ""):
        return f"no added connector called '{cid}'"
    # `cid` is the connector's id (Settings and hub know it by the id inside its file); a file whose name says it
    # but holds another id is that other connector, never this one.
    own = hub.BUILT_DIR / f"{cid}.json"
    exists, url, inside = server_of(own)
    if exists and inside in (cid, ""):
        first = own
    else:
        first = next((f for f in sorted(hub.BUILT_DIR.glob("*.json")) if server_of(f)[2] == cid), None)
        if first is None:
            if cid in orphans():                # keys kept for a connector whose file is gone: the cleanup
                problem = _sign_out(cid)
                return problem or "removed"
            return f"no added connector called '{cid}'"
        _exists, url, _inside = server_of(first)
    # Every file that is this connector (same id, same server) goes - the sign-in only with the last one.
    same = [first] + [f for f in sorted(hub.BUILT_DIR.glob("*.json")) if f != first and server_of(f)[2] == cid
                      and url and _same(server_of(f)[1], url)]
    result = "removed"
    for f in same:
        words = _remove_file(f)
        if words != "removed" and result == "removed":
            result = words
    return result
