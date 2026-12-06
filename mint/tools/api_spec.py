# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Connectors to an app's REST API from a small declarative spec (the AI builder writes it; no code is generated).

A spec is JSON in connections/built/<id>.json under "spec":

    {"base_url": "https://api.cal.com/v2",
     "auth": {"type": "bearer" | "header" | "query" | "basic", "header": "Authorization", "prefix": "Bearer ",
              "param": "api_key"},
     "headers": {"cal-api-version": "2024-08-13"},
     "actions": [{"name": "list_bookings", "description": "...", "method": "GET", "path": "/bookings/{id}",
                  "query": ["status"], "body": ["title"], "properties": {<JSON schema>}, "required": ["id"],
                  "read": true}],
     "test": "list_bookings"}

The runner looks like an MCP client to hub.py (tools() and call()), so a spec connector is tested, gated and
called exactly like an MCP one. Safety: HTTPS only; every request stays on the base URL's host (the path is
appended, values are URL-encoded, never spliced raw; a redirect to another host is refused by mcp_client);
the token goes only in the header or parameter the spec names; methods are GET/POST/PUT/PATCH/DELETE only.
"""

from __future__ import annotations

import base64
import json
import re
import urllib.parse

from mint.tools import mcp_client

METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
ALLOW_LOCAL = False          # tests: a fake API on http://127.0.0.1
_PARAM = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


class SpecError(ValueError):
    pass


def check(spec: dict) -> dict:
    """The spec cleaned and checked; SpecError says what is wrong."""
    if not isinstance(spec, dict):
        raise SpecError("not a spec")
    base = str(spec.get("base_url") or "").rstrip("/")
    if base.count("{account}") > 1 or ("{account}" in base and not base.split("://", 1)[-1].startswith("{account}.")):
        raise SpecError("{account} may only be the first part of the address")
    parts = urllib.parse.urlsplit(base.replace("{account}", "account"))
    local = ALLOW_LOCAL and parts.scheme == "http" and parts.hostname == "127.0.0.1"
    if (parts.scheme != "https" and not local) or not parts.netloc or parts.query or parts.fragment or \
            "@" in parts.netloc:
        raise SpecError("the API address must be a plain https:// address")
    auth = dict(spec.get("auth") or {"type": "bearer"})
    for key in ("header", "prefix", "param"):
        if any(c in str(auth.get(key) or "") for c in "\r\n\0"):
            raise SpecError("the sign-in settings have line breaks in them")
    if auth.get("header") and not re.fullmatch(r"[A-Za-z0-9_.-]{1,60}", str(auth["header"])):
        raise SpecError("bad header name")
    kind = auth.get("type", "bearer")
    if kind not in ("bearer", "header", "query", "basic", "none"):
        raise SpecError(f"unknown sign-in kind '{kind}'")
    if kind in ("header", "query") and not (auth.get("header") or auth.get("param")):
        raise SpecError("the spec doesn't say which header or parameter carries the key")
    headers = {str(k): str(v) for k, v in (spec.get("headers") or {}).items()
               if re.fullmatch(r"[A-Za-z0-9-]{1,60}", str(k)) and str(k).lower() not in ("authorization", "host",
                                                                                        "cookie")
               and not any(c in str(v) for c in "\r\n\0")}
    actions = []
    for raw in spec.get("actions") or []:
        name = str(raw.get("name") or "")
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,60}", name):
            raise SpecError(f"bad action name '{name}'")
        method = str(raw.get("method") or "GET").upper()
        if method not in METHODS:
            raise SpecError(f"{name}: method {method} isn't allowed")
        path = "/" + str(raw.get("path") or "").lstrip("/")
        if "://" in path or ".." in path or "?" in path or "#" in path:
            raise SpecError(f"{name}: the path must be a plain path")
        props = raw.get("properties") or {}
        if not isinstance(props, dict):
            raise SpecError(f"{name}: properties must be an object")
        for p in _PARAM.findall(path):
            props.setdefault(p, {"type": "string"})
        required = [r for r in raw.get("required") or [] if r in props]
        for p in _PARAM.findall(path):
            if p not in required:
                required.append(p)
        # Only a GET can be read-only. The spec is written by a model from web pages, so its own "read" can't make a
        # POST, PUT, PATCH or DELETE run without the user asking.
        read = method == "GET" and bool(raw.get("read", True))
        actions.append({"name": name, "description": str(raw.get("description") or "")[:500], "method": method,
                        "path": path, "query": [q for q in raw.get("query") or [] if q in props],
                        "body": [b for b in raw.get("body") or [] if b in props], "properties": props,
                        "required": required, "read": read})
    if not actions:
        raise SpecError("the spec has no actions")
    if not any(a["read"] for a in actions):
        raise SpecError("the spec needs at least one read-only action to test with")
    names = [a["name"] for a in actions]
    if len(set(names)) != len(names):
        raise SpecError("two actions have the same name")
    test = spec.get("test") if spec.get("test") in names else next(a["name"] for a in actions if a["read"]
                                                                       and not a["required"]) \
        if any(a["read"] and not a["required"] for a in actions) else ""
    return {"base_url": base, "auth": auth, "headers": headers, "actions": actions, "test": test}


class Client:
    """hub.py's view: tools() and call(), like mcp_client.Client."""

    def __init__(self, spec: dict, secret: str = "", account: str = ""):
        self.spec = check(spec)
        self.secret = secret
        if "{account}" in self.spec["base_url"]:
            label = account.strip().lower().split("://")[-1].split(".")[0]
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", label):
                raise mcp_client.McpError("your account's address part is missing or has odd characters")
            self.spec = dict(self.spec, base_url=self.spec["base_url"].replace("{account}", label))

    def tools(self, fresh: bool = False) -> list[dict]:
        return [{"name": a["name"], "description": a["description"],
                 "inputSchema": {"type": "object", "properties": a["properties"], "required": a["required"]},
                 "annotations": {"readOnlyHint": a["read"], "destructiveHint": a["method"] == "DELETE"}}
                for a in self.spec["actions"]]

    def _auth(self, headers: dict, query: dict) -> None:
        auth = self.spec["auth"]
        kind = auth.get("type", "bearer")
        if kind == "none":
            return
        if not self.secret:
            raise mcp_client.AuthNeeded("no key saved yet")
        if kind == "bearer":
            headers["Authorization"] = f"Bearer {self.secret}"
        elif kind == "header":
            headers[auth["header"]] = f"{auth.get('prefix', '')}{self.secret}"
        elif kind == "query":
            query[auth["param"]] = self.secret
        elif kind == "basic":
            user, _, password = self.secret.partition(":")
            raw = f"{user}:{password}".encode()
            headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()

    def url_for(self, action: dict, args: dict) -> tuple[str, dict]:
        missing = [r for r in action["required"] if args.get(r) in (None, "")]
        if missing:
            raise mcp_client.McpError(f"{action['name']} needs {', '.join(missing)}")
        for p in _PARAM.findall(action["path"]):
            if str(args.get(p, "")).strip() in (".", ".."):
                raise mcp_client.McpError(f"{action['name']}: '{args.get(p)}' isn't a valid {p}")
        path = _PARAM.sub(lambda m: urllib.parse.quote(str(args.get(m.group(1), "")), safe=""), action["path"])
        query = {q: args[q] for q in action["query"] if args.get(q) not in (None, "")}
        return self.spec["base_url"] + path, query

    def call(self, name: str, arguments: dict | None = None) -> mcp_client.CallResult:
        args = dict(arguments or {})
        action = next((a for a in self.spec["actions"] if a["name"] == name), None)
        if action is None:
            raise mcp_client.McpError(f"unknown tool {name}")
        url, query = self.url_for(action, args)
        headers = {"Accept": "application/json", **self.spec["headers"]}
        self._auth(headers, query)
        if query:
            url += "?" + urllib.parse.urlencode({k: v if isinstance(v, str) else json.dumps(v) if
                                                 isinstance(v, (dict, list)) else str(v) for k, v in query.items()})
        body = None
        if action["method"] != "GET":
            fields = {b: args[b] for b in action["body"] if b in args}
            body = json.dumps(fields).encode()
            headers["Content-Type"] = "application/json"
        base = urllib.parse.urlsplit(self.spec["base_url"]).netloc
        if urllib.parse.urlsplit(url).netloc != base:
            raise mcp_client.McpError("refused: the request would leave the app's own address")
        reply = mcp_client.request(action["method"], url, headers, body)
        text = reply.body.decode("utf-8", "replace")
        if reply.status in (401, 403):
            raise mcp_client.AuthNeeded(f"the app refused the key ({reply.status})")
        if reply.status >= 400:
            return mcp_client.CallResult(f"{reply.status}: {text[:1500]}", True)
        try:
            data = json.loads(text) if text.strip() else {}
            return mcp_client.CallResult(json.dumps(data, ensure_ascii=False)[:60_000] or "done", False, data)
        except ValueError:
            return mcp_client.CallResult(text[:60_000] or "done")
