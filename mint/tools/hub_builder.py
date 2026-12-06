# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The AI connector builder: "connect Cal.com" for an app Mint has no ready connector for.

    build(name)       finds the best way in, reads the plan back (nothing is saved yet):
                        1. the official MCP Registry (registry.modelcontextprotocol.io): a remote server hosted on
                           the app's own domain; its sign-in is probed (open registration -> just Allow)
                        2. research (Gemini with Google Search): the app's official MCP server if the registry
                           doesn't list it, else its REST API - base address, how to get a key, the useful calls -
                           written as a declarative spec (api_spec.py; no code is made)
    save(plan_id)     after the user's yes: saved to connections/built/<id>.json, then the sign-in (browser) or
                      Mint's setup form for the key. It counts as connected only after a live read worked.

Only servers and APIs on the app's own domain are used: Mint never routes the user's account through a third
party's server it found in a list.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.parse

from mint.tools import api_spec
from mint.tools import hub
from mint.tools import mcp_client

log = logging.getLogger("mint.tools.hub_builder")

REGISTRY = "https://registry.modelcontextprotocol.io/v0/servers"
MODELS = ["gemini-3.5-flash", "gemini-3.7-flash", "gemini-3.5-flash-lite"]
_plans: dict[str, dict] = {}
_lock = threading.Lock()


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")[:40] or "app"


def site_of(url: str) -> str:
    """The registrable part of a host: api.cal.com -> cal.com, mcp.linear.app -> linear.app (good enough for
    the two-part public suffixes Mint meets: co.uk, com.au...)."""
    host = urllib.parse.urlsplit(url if "://" in url else f"https://{url}").hostname or ""
    parts = host.lower().split(".")
    if len(parts) >= 3 and parts[-2] in ("co", "com", "org", "net", "ac", "gov") and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def names_site(name: str, site: str) -> bool:
    """The site carries the app's name: cal.com for Cal.com, toggl.com for Toggl Track, pipedrive.com."""
    words = [w for w in re.split(r"[^a-z0-9]+", name.lower()) if len(w) >= 3] or [slug(name).replace("_", "")]
    flat = site.lower().replace("-", "").replace(".", "")
    return any(w in flat for w in words)


def same_site(url: str, site: str) -> bool:
    return bool(site) and site_of(url) == site_of(site)


# --- 1. the registry ------------------------------------------------------------------------------------------

def registry(name: str) -> list[dict]:
    """Remote servers in the official MCP Registry for `name`: [{"name", "url", "website", "description"}]."""
    url = f"{REGISTRY}?{urllib.parse.urlencode({'search': name, 'limit': 30})}"
    data = mcp_client.get_json(url) or {}
    out, seen = [], set()
    want = slug(name).replace("_", "")
    for entry in data.get("servers") or []:
        server = entry.get("server") if isinstance(entry.get("server"), dict) else entry
        for remote in server.get("remotes") or []:
            if remote.get("type") not in ("streamable-http", "http") or not remote.get("url"):
                continue
            if remote["url"] in seen or "{" in remote["url"]:
                continue
            seen.add(remote["url"])
            out.append({"name": server.get("name", ""), "url": remote["url"],
                        "website": server.get("websiteUrl") or "", "description": server.get("description") or ""})
    # The app's own servers first: its name in the server's host.
    out.sort(key=lambda r: (want not in site_of(r["url"]).replace(".", "").replace("-", ""),
                            "readonly" in r["url"], len(r["url"])))
    return out


def own_servers(name: str, site: str = "") -> list[dict]:
    """Registry servers hosted on the app's own domain (`site`, else a domain carrying its name)."""
    want = slug(name).replace("_", "")
    keep = []
    for r in registry(name):
        host_site = site_of(r["url"])
        if site and same_site(r["url"], site):
            keep.append(r)
        elif not site and want and want in host_site.replace(".", "").replace("-", "") and \
                (not r["website"] or same_site(r["website"], r["url"])):
            keep.append(r)
    return keep


# --- 2. research ----------------------------------------------------------------------------------------------

RESEARCH = """Research how a desktop assistant can read and change a user's data in {name} through {name}'s OWN \
official interfaces. Use web search; only the vendor's own docs count. Report, with the doc URL for each fact:
1. The official website domain of {name}.
2. Does {name} run an official remote MCP server (an https URL on its own domain)? Give the exact URL, or say none.
3. Its REST API base URL (https).
4. How a single user gets access for their own account: a personal API key / token (the exact page URL to make \
one, and the exact header format, e.g. "Authorization: Bearer <key>" or "X-Api-Key: <key>"), or only OAuth apps.
5. The 4-8 most useful calls for everyday use (at least 2 that only read): method, path, what it does, and its \
parameters (which go in the path, query or JSON body; which are required)."""

EXTRACT = """From these research notes about {name}, fill this JSON exactly (no other text). Use only facts in \
the notes; leave a field empty when the notes don't say it.
{{"website": "domain.com", "mcp_url": "https://... or empty", "api_base_url": "https://...",
 "auth": {{"type": "bearer|header|query|basic|oauth_only", "header": "header name for type=header",
          "prefix": "text before the key in that header, may be empty", "param": "query parameter for type=query"}},
 "token_page": "https://... where the user makes a key", "docs": "https://...",
 "token_steps": ["short plain steps to make the key, for a non-technical person"],
 "headers": {{"extra required header": "value"}},
 "actions": [{{"name": "snake_case", "description": "what it does, one line", "method": "GET|POST|PUT|PATCH|DELETE",
   "path": "/path/{{id}}", "query": ["param"], "body": ["field"],
   "properties": {{"param": {{"type": "string", "description": "..."}}}}, "required": ["id"],
   "read": true}}]}}
Notes:
{notes}"""


def research(name: str) -> dict:
    """What the app's own docs say (EXTRACT's JSON). Gemini with Google Search; when that isn't available (its
    search quota is separate and runs out), Mint's own web search plus the vendor's doc pages, read by Gemini."""
    from mint.core import llm
    notes = _grounded_notes(name) or _searched_notes(name)
    if not notes:
        return {}
    data = llm.think(EXTRACT.format(name=name, notes=notes[:24000]), MODELS, json=True, kind="connector research")
    if not isinstance(data, dict):
        return {}
    if data.get("api_base_url") and not data.get("actions"):
        data["actions"] = _actions(name, data)
    return data


ACTIONS = """{name}'s REST API, base {base}. From these doc pages (and what {name}'s API reference documents - only calls you are sure exist), list the 4-8 most useful calls for everyday use, at least 2 that only read and need no id (e.g. list my items, who am I). Paths are relative to the base. JSON only:
{{"actions": [{{"name": "snake_case", "description": "one line", "method": "GET|POST|PUT|PATCH|DELETE",
 "path": "/path/{{id}}", "query": ["param"], "body": ["field"], "properties": {{"param": {{"type": "string"}}}},
 "required": ["id"], "read": true}}]}}
Pages:
{pages}"""


def _actions(name: str, data: dict) -> list:
    """A second look for the calls: the API reference pages on the docs site, then the model reads them."""
    from mint.core import llm
    pages = []
    try:
        from mint.agents import tools as agent_tools
        text = agent_tools.web_search(f"{name} API reference endpoints list GET", 6)
        docs_site = site_of(str(data.get("docs") or data.get("api_base_url") or ""))
        urls = [u for u in re.findall(r"https://[^\s)\]>\"']+", text)
                if same_site(u, docs_site) or _looks_like_docs(u, name)][:2]
        pages = [f"## {u}\n{agent_tools.fetch_url(u, 9000)}" for u in urls]
    except Exception as error:
        log.info("api reference %s: %s", name, error)
    answer = llm.think(ACTIONS.format(name=name, base=data["api_base_url"], pages="\n\n".join(pages)[:24000]),
                       MODELS, json=True, kind="connector actions")
    return list((answer or {}).get("actions") or []) if isinstance(answer, dict) else []


def _grounded_notes(name: str) -> str:
    from mint.core import llm
    for thinks, which in ((llm.claude_thinks, "claude"), (llm.chatgpt_thinks, "chatgpt")):
        if not thinks("connector research"):            # the chosen brain, with its own web search
            continue
        try:
            if which == "claude":
                from mint.agents import claude_plan as brain
            else:
                from mint.agents import codex_plan as brain
            notes = brain.ask_web(RESEARCH.format(name=name))
            if str(notes).strip():
                return notes
        except Exception as error:
            log.info("%s research %s: %s", which, name, str(error)[:120])
        break
    from google.genai import types
    try:
        notes, _ = llm.generate(RESEARCH.format(name=name), MODELS[:2],
                                config_extra={"tools": [types.Tool(google_search=types.GoogleSearch())]})
        return notes
    except Exception as error:
        log.info("grounded research %s: %s", name, str(error)[:120])
        return ""


def _searched_notes(name: str) -> str:
    """Search results and the top doc pages, as notes for the extraction."""
    try:
        from mint.agents import tools as agent_tools
    except Exception:
        return ""
    found, pages = [], []
    for query in (f"{name} API authentication personal API key bearer token documentation",
                  f"{name} official remote MCP server URL", f"{name} REST API reference endpoints"):
        try:
            text = agent_tools.web_search(query, 6)
        except Exception as error:
            log.info("search %s: %s", query, error)
            continue
        found.append(f"## Search: {query}\n{text[:4000]}")
        for url in re.findall(r"https://[^\s)\]>\"']+", text):
            if len(pages) < 3 and url not in pages and _looks_like_docs(url, name):
                pages.append(url)
    for url in pages:
        try:
            found.append(f"## Page: {url}\n{agent_tools.fetch_url(url, 7000)}")
        except Exception:
            pass
    return "\n\n".join(found)


def _looks_like_docs(url: str, name: str) -> bool:
    want = slug(name).split("_")[0]
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return bool(want) and want in host.replace("-", "") and any(w in url.lower() for w in (
        "api", "developer", "docs", "mcp", "token", "auth"))


# --- the plan -------------------------------------------------------------------------------------------------

def _kind_from_probe(p: dict) -> str:
    if p.get("auth") == "oauth":
        return "oauth" if p.get("dcr") or p.get("cimd") else "own_client"
    return "token" if p.get("reachable") else ""


def plan(name: str, found: dict | None = None, registry_hits: list | None = None) -> dict:
    """The best way to connect `name`. Pure apart from network reads; `found` / `registry_hits` for tests."""
    name = " ".join((name or "").split())
    cid = slug(name)
    hits = own_servers(name) if registry_hits is None else registry_hits
    for hit in hits[:4]:
        p = mcp_client.probe(hit["url"])
        kind = _kind_from_probe(p)
        if kind == "oauth":
            return {"id": cid, "name": name, "kind": "oauth", "servers": [[cid, hit["url"]]],
                    "what": hit["description"][:200], "how": f"{name}'s own MCP server ({site_of(hit['url'])}), "
                    "sign-in in the browser", "source": "MCP Registry", "domains": [site_of(hit["url"])]}
    info = research(name) if found is None else found
    site = site_of(info.get("website") or "") if info.get("website") else ""
    local = api_spec.ALLOW_LOCAL and urllib.parse.urlsplit(str(info.get("api_base_url") or "")).hostname == \
        "127.0.0.1"                                       # tests: a fake API on this Mac
    if not local and (not site or not names_site(name, site)):
        # The site is the one thing every address is checked against, and it comes from a model reading web pages:
        # it must at least carry the app's name, or nothing found here is trusted with the user's key.
        return {"id": cid, "name": name, "error": f"couldn't confirm {name}'s own website, so Mint won't send a key "
                                                  "anywhere"}
    mcp_url = str(info.get("mcp_url") or "")
    if mcp_url.startswith("https://") and same_site(mcp_url, site):
        p = mcp_client.probe(mcp_url)
        if _kind_from_probe(p) == "oauth":
            return {"id": cid, "name": name, "kind": "oauth", "servers": [[cid, mcp_url]],
                    "what": f"{name}'s data through its own MCP server.",
                    "how": f"{name}'s own MCP server ({site_of(mcp_url)}), sign-in in the browser",
                    "source": "research", "domains": [site_of(mcp_url)]}
    auth = info.get("auth") or {}
    if not info.get("api_base_url"):
        return {"id": cid, "name": name, "error": f"couldn't find an official way into {name}'s data"}
    if auth.get("type") == "oauth_only":
        return {"id": cid, "name": name, "error": (f"{name}'s API only lets registered apps in (OAuth apps), with no "
                                                   "personal key - Mint can't connect it on its own yet")}
    base, per_account = _account_base(str(info["api_base_url"]))
    if not local and not same_site(base.replace("{account}", "x"), site):
        return {"id": cid, "name": name, "error": f"the API address found isn't on {name}'s own site ({site})"}
    actions = _relative(base, info.get("actions") or [])
    if auth.get("prefix") and not str(auth["prefix"]).endswith(" ") and auth.get("type") == "header":
        auth = dict(auth, prefix=str(auth["prefix"]) + " ")
    try:
        spec = api_spec.check({"base_url": base, "auth": auth, "headers": info.get("headers") or {},
                               "actions": actions})
    except api_spec.SpecError as error:
        return {"id": cid, "name": name, "error": f"the API notes weren't usable ({error})"}
    token_page = str(info.get("token_page") or "")
    if token_page and not token_page.startswith("https://"):
        token_page = ""
    steps = [str(x) for x in (info.get("token_steps") or [])][:6] or [
        f"Open {name}'s settings page for API keys (Mint opens it).", "Make a new key and copy it."]
    if per_account:
        steps.append(f"Type your own {name} address part in Mint's form (the word before "
                     f".{site_of(base.replace('{account}', 'x'))} in your browser's address bar).")
    steps.append("Paste the key into Mint's form and press Connect.")
    return {"id": cid, "name": name, "kind": "spec", "servers": [[cid, spec["base_url"]]], "spec": spec,
            "fields": (["account"] if per_account else []) + ["token"], "setup": steps, "setup_url": token_page, "domains": [site or site_of(spec["base_url"])],
            "what": "; ".join(a["description"] for a in spec["actions"][:4])[:300],
            "how": f"{name}'s REST API ({site_of(spec['base_url'])}) with a key you make", "source": "research",
            "docs": info.get("docs", "")}


PLACEHOLDERS = {"companydomain", "yourcompany", "your-company", "yourdomain", "your-domain", "your_domain",
                "company", "subdomain", "yoursubdomain", "your-subdomain", "example", "{subdomain}", "{domain}",
                "{company}", "{companydomain}", "{account}", "{instance}", "instance", "yourinstance", "account"}


def _account_base(url: str) -> tuple[str, bool]:
    """An API whose address carries the customer's own name (companydomain.pipedrive.com): its first label becomes
    {account}, which the user types in Mint's form."""
    parts = urllib.parse.urlsplit(url)
    host = parts.netloc
    label, _, rest = host.partition(".")
    if label.lower() in PLACEHOLDERS and rest.count(".") >= 1:
        return urllib.parse.urlunsplit((parts.scheme, "{account}." + rest, parts.path, "", "")).rstrip("/"), True
    return url.rstrip("/"), False


def _relative(base: str, actions: list) -> list:
    """Paths written with the base's own path in front (/api/v2/deals under .../api/v2): made relative."""
    prefix = urllib.parse.urlsplit(base.replace("{account}", "x")).path.rstrip("/")
    if not prefix:
        return list(actions)
    out = []
    for a in actions:
        a = dict(a)
        path = str(a.get("path") or "")
        if path.startswith(prefix + "/"):
            a["path"] = path[len(prefix):]
        out.append(a)
    return out


def plan_words(p: dict) -> str:
    if p.get("error"):
        return f"NOT DONE: {p['error']}."
    lines = [f"Plan for {p['name']}: {p['how']}."]
    if p["kind"] == "spec":
        reads = [a["name"] for a in p["spec"]["actions"] if a["read"]]
        changes = [a["name"] for a in p["spec"]["actions"] if not a["read"]]
        lines.append(f"Reads: {', '.join(reads)}." + (f" Changes (only when asked): {', '.join(changes)}."
                                                      if changes else ""))
        host = urllib.parse.urlsplit(p["spec"]["base_url"].replace("{account}", "<your account>")).netloc
        lines.append(f"The key goes only to {host}. The user makes it on the app's site and pastes it into Mint's "
                     "form.")
    else:
        lines.append("The user signs in in the browser and presses Allow; nothing to paste.")
    lines.append(f"Read this back in a sentence and ask whether to set it up. ONLY after a yes: connector "
                 f"action=save_built plan_id={p['id']}. It counts as connected only after a live read works.")
    return " ".join(lines)


def build(name: str) -> str:
    name = " ".join((name or "").split())
    if not name:
        return "NOT DONE: which app? connector action=build name=<app>."
    ready = hub.get(name)
    if ready is not None:
        return f"{ready.name} already has a ready connector: connector action=connect name={ready.id}."
    started = time.time()
    p = plan(name)
    p["made_at"] = started
    p["asked"] = _request_words()                # the request that asked for the plan is never its yes
    with _lock:
        _plans[p["id"]] = p
    return plan_words(p)


# A yes to the plan read back: these words in the user's latest request ("connect it" or "set it up" alone is how
# the build was asked for, not an answer to the plan).
YES_WORDS = ("yes", "yeah", "yep", "yup", "sure", "ok", "okay", "go ahead", "do it", "please do", "confirm",
             "save it", "go for it", "sounds good", "alright", "all right", "haan", "han ji")


def _request_words() -> str:
    try:
        from mint.tools.connector_maker import _request
        return _request() or ""
    except Exception:
        return ""


def said_yes(request: str) -> bool:
    """The user's latest request says yes (not "don't", not "no")."""
    from mint.tools.harness import _asked
    request = " ".join((request or "").lower().replace("’", "'").split())
    if not request or re.match(r"^(no|nope|nah|not now|don't|do not|cancel|stop|wait)\b", request):
        return False
    return any(re.search(r"\b" + re.escape(w) + r"\b", request) and _asked(request, w) for w in YES_WORDS)


def save(plan_id: str) -> str:
    """The model's save_built: only after the user's yes to the plan, in their latest request. No live request
    (or one that can't be read) is no yes; nor is the request that asked for the plan."""
    with _lock:
        p = _plans.get(plan_id) or (list(_plans.values())[-1] if _plans and not plan_id else None)
    if not p or p.get("error"):
        return "NOT DONE: no plan to save - connector action=build name=<app> first."
    not_yet = "NOT YET: the user hasn't said yes to the plan. Read it back and wait for their yes."
    try:
        from mint.tools.connector_maker import _request
        request = " ".join((_request() or "").lower().replace("’", "'").split())
    except Exception:
        return not_yet
    if not request or request == " ".join(str(p.get("asked") or "").lower().split()) or not said_yes(request):
        return not_yet
    return save_now(p["id"])


def save_now(plan_id: str) -> str:
    """Save a plan the user agreed to (the voice yes, or Settings' Set it up button) and start its sign-in."""
    with _lock:
        p = _plans.get(plan_id)
    if not p or p.get("error"):
        return "NOT DONE: no plan to save."
    data = {k: p[k] for k in ("id", "name", "kind", "servers", "what", "domains") if k in p}
    data.update({"fields": p.get("fields") or [], "setup": p.get("setup") or [], "setup_url": p.get("setup_url", ""),
                 "built": time.strftime("%Y-%m-%d"), "source": p.get("source", ""),
                 "verified": "built by Mint; checked live when connected"})
    if p.get("spec"):
        data["spec"] = p["spec"]
        data["test"] = [p["id"], p["spec"].get("test", "")]
    from mint.tools import connector_finder
    server = (p.get("servers") or [["", ""]])[0][1]
    if not connector_finder.free_for(p["id"], server):    # another connector has this name: a new one for this
        new = connector_finder._new_id(p["name"], server)
        p = dict(p, id=new, servers=[[new, u] for _sub, u in p.get("servers") or []])
        data.update(id=new, servers=p["servers"])
        if data.get("test"):
            data["test"] = [new] + list(data["test"][1:])
        with _lock:
            _plans[new] = p
    problem = connector_finder.make_room(p["id"], server)
    if problem:                                  # another server's sign-in is under this name and couldn't go
        return f"NOT DONE: {problem}."
    hub.BUILT_DIR.mkdir(parents=True, exist_ok=True)
    (hub.BUILT_DIR / f"{p['id']}.json").write_text(json.dumps(data, indent=1))
    if data["fields"]:
        from mint.ui import hub_setup
        return hub_setup.start(p["id"])
    return hub._connect_in_background(p["id"])


def remove(cid: str) -> str:
    path = hub.BUILT_DIR / f"{slug(cid)}.json"
    if not path.exists():
        return f"NOT DONE: no built connector called '{cid}'."
    hub.disconnect(cid)
    path.unlink()
    return f"DONE: removed the {cid} connector."
