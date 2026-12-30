# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A small MCP client for real connectors: Streamable HTTP + OAuth 2.1, standard library only.

Mint talks to an app's own MCP server (Linear, Notion, Google Sheets...) the way Claude or Cursor do, without the
`mcp` package and its web-server dependencies (starlette, uvicorn...): the app stays small.

    Client(url, auth=OAuth(...)|Token(...)|None)
        .tools()                    tools/list, all pages, cached for the session
        .call(name, arguments)      tools/call -> CallResult(text, is_error, structured)

    OAuth(server_url, store, opener)   the MCP authorization flow:
        Protected Resource Metadata (from the 401's WWW-Authenticate, else the well-known paths) ->
        the authorization server's metadata (RFC 8414 / OpenID, with path insertion) ->
        a client: one the user made (client id + secret), a Client ID Metadata Document, or Dynamic Client
        Registration -> the browser with PKCE (S256), `state` and `resource` -> a one-shot server on 127.0.0.1
        takes the code -> the token request -> tokens kept in `store` (vault.py, encrypted) and refreshed
        before they expire.

No socket stays open between calls: each request is one urllib request (the battery work wants 0 sockets at rest).
The Mcp-Session-Id a server hands out is kept and sent back; a 404 on it starts a new session.
"""

from __future__ import annotations

import base64
import hashlib
import html
import http.server
import json
import logging
import re
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

log = logging.getLogger("mint.tools.mcp_client")

PROTOCOL = "2025-06-18"
CLIENT_NAME = "Hey Mint"
TIMEOUT = 30.0
LOGIN_WAIT = 300.0              # seconds the browser sign-in may take
REFRESH_EARLY = 120.0           # refresh this long before the access token expires
MAX_BODY = 8_000_000


class McpError(Exception):
    """The server answered with an error, or something on the way failed."""


class Unreadable(McpError, ValueError):
    """An answer Mint can't read (not JSON, or nested too deep to parse): an McpError for the MCP side, and a
    ValueError for the callers that already treat a bad body as one."""


UNREADABLE = "the app's server sent an answer Mint couldn't read"
_loads = json.loads


def loads(text):
    """json.loads that never raises anything but Unreadable (RecursionError on a reply nested ~100,000 deep)."""
    try:
        return _loads(text)
    except (ValueError, RecursionError, MemoryError):
        raise Unreadable(UNREADABLE) from None


class NoAnswer(McpError):
    """The request went out and no answer came back: whether it was done is unknown."""


class AuthNeeded(McpError):
    """No usable token: the user has to sign in (again)."""


@dataclass
class CallResult:
    text: str
    is_error: bool = False
    structured: object = None


# --- HTTP ------------------------------------------------------------------------------------------------------

@dataclass
class Reply:
    status: int
    headers: dict
    body: bytes

    def json(self):
        return loads(self.body.decode("utf-8", "replace") or "null")

    def header(self, name: str) -> str:
        return self.headers.get(name.lower(), "")


class _SameHost(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only on the same host: a token must never ride a redirect to somewhere else."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            return None
        if not newurl.lower().startswith("https://") and req.full_url.lower().startswith("https://"):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_SameHost)


_THIS_MAC = re.compile(r"http://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(?=[/?#]|$)", re.I)


def _may_reach(url: str) -> bool:
    """https, or plain http to this Mac itself: the whole host, not one that starts like it (localhost.evil.example)."""
    return url.lower().startswith("https://") or bool(_THIS_MAC.match(url))


def request(method: str, url: str, headers: dict | None = None, body: bytes | None = None,
            timeout: float = TIMEOUT) -> Reply:
    """One HTTP request; any status comes back as a Reply (urllib raises for >= 400)."""
    if not _may_reach(url):
        raise McpError(f"refusing a non-HTTPS address: {url[:80]}")
    req = urllib.request.Request(url, data=body, method=method, headers=dict(headers or {}))
    req.add_header("User-Agent", f"{CLIENT_NAME} (MCP client)")
    try:
        with _opener.open(req, timeout=timeout) as resp:
            return Reply(resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read(MAX_BODY))
    except urllib.error.HTTPError as error:
        try:
            data = error.read(MAX_BODY)
        except Exception:
            data = b""
        return Reply(error.code, {k.lower(): v for k, v in (error.headers or {}).items()}, data)
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as error:
        reason = getattr(error, "reason", error)
        # urllib wraps what fails while connecting or sending; a bare one came while waiting for the answer.
        kind = McpError if isinstance(error, urllib.error.URLError) else NoAnswer
        raise kind(f"couldn't reach {urllib.parse.urlsplit(url).netloc}: {reason}") from None


def post_form(url: str, fields: dict, auth: tuple[str, str] | None = None) -> Reply:
    headers = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
    if auth:
        raw = f"{urllib.parse.quote(auth[0], safe='')}:{urllib.parse.quote(auth[1], safe='')}".encode()
        headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
    body = urllib.parse.urlencode({k: v for k, v in fields.items() if v not in (None, "")}).encode()
    return request("POST", url, headers, body)


def _loopback(url: str) -> bool:
    return (urllib.parse.urlsplit(url).hostname or "") in ("127.0.0.1", "localhost", "::1")


def safe_endpoint(url: str, server_url: str = "") -> bool:
    """An address from a server's metadata that Mint may open or post to: https (or loopback only when the server
    itself is on this Mac - tests), and nothing that `open` could take as an option or another kind of file."""
    url = str(url or "")
    if not url or url.startswith("-") or any(c in url for c in "\r\n\0 "):
        return False
    if url.lower().startswith("https://") and urllib.parse.urlsplit(url).hostname:
        return True
    return url.lower().startswith("http://") and _loopback(url) and (not server_url or _loopback(server_url))


def get_json(url: str) -> dict | None:
    try:
        reply = request("GET", url, {"Accept": "application/json"}, timeout=15)
    except McpError:
        return None
    if reply.status != 200:
        return None
    try:
        data = reply.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def sse_messages(body: bytes) -> list:
    """The JSON messages in a text/event-stream body."""
    out, data = [], []
    for raw in body.decode("utf-8", "replace").splitlines() + [""]:
        line = raw.rstrip("\r")
        if not line:
            if data:
                try:
                    out.append(loads("\n".join(data)))
                except ValueError:
                    pass
                data = []
        elif line.startswith("data:"):
            data.append(line[5:].lstrip(" "))
    return out


# --- discovery -------------------------------------------------------------------------------------------------

def _origin(url: str) -> tuple[str, str]:
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}", parts.path.rstrip("/")


def resource_metadata_url(www_authenticate: str) -> str:
    for part in www_authenticate.split(","):
        key, _, value = part.strip().partition("=")
        if key.strip().lower().endswith("resource_metadata"):
            return value.strip().strip('"')
    return ""


def challenge_scope(www_authenticate: str) -> str:
    for part in www_authenticate.split(","):
        key, _, value = part.strip().partition("=")
        if key.strip().lower().split()[-1:] == ["scope"]:
            return value.strip().strip('"')
    return ""


# Scopes Mint never asks for unless an app's own entry names them (hub.Service.scopes) or the server's own 401
# challenge does: running the account (admin, owner), its billing, acting as someone else, or deleting - not what
# reading and everyday changes need.
PRIVILEGED = {"admin", "administrator", "admins", "owner", "sudo", "superuser", "root", "manage", "management",
              "delete", "destroy", "purge", "billing", "payment", "payments", "impersonate", "impersonation"}


def least_scopes(supported) -> str:
    """The scopes to ask for when neither the app's entry nor the server's challenge names any: never every scope
    the server lists (that asked for admin and webhook-managing rights Mint never uses). The listed scopes without
    the privileged ones; "" (no scope sent: the server's own default) when nothing ordinary is listed."""
    keep = []
    for raw in supported or []:
        scope = str(raw or "").strip()
        words = set(re.split(r"[^a-z0-9]+", scope.lower())) - {""}
        if scope and " " not in scope and "*" not in scope and not words & PRIVILEGED:
            keep.append(scope)
    return " ".join(dict.fromkeys(keep))


def _challenge(server_url: str) -> str:
    """The WWW-Authenticate of the server's own 401 to a request without a sign-in (its scope="..." is the scope
    MCP says to ask for first); '' when it doesn't send one. Only at sign-in: one small request."""
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": PROTOCOL, "capabilities": {},
                                  "clientInfo": {"name": CLIENT_NAME, "version": "1"}}}).encode()
    try:
        reply = request("POST", server_url, {"Content-Type": "application/json",
                                             "Accept": "application/json, text/event-stream"}, body, timeout=15)
    except McpError:
        return ""
    return reply.header("www-authenticate") if reply.status == 401 else ""


def protected_resource(server_url: str, hint: str = "") -> dict:
    """RFC 9728 metadata: the hinted URL, then /.well-known/oauth-protected-resource{path}, then the root one."""
    origin, path = _origin(server_url)
    tried = [hint] if hint and safe_endpoint(hint, server_url) else []
    tried += [f"{origin}/.well-known/oauth-protected-resource{path}", f"{origin}/.well-known/oauth-protected-resource"]
    for url in dict.fromkeys(u for u in tried if u):
        data = get_json(url)
        if data and data.get("authorization_servers") and all(
                safe_endpoint(a, server_url) for a in data["authorization_servers"][:1]):
            resource = str(data.get("resource") or "")
            if resource and _origin(resource)[0] != origin:
                continue                      # metadata for another server: not this one's
            return data
    return {}


def legacy_resource(server_url: str) -> dict:
    """Servers from before protected-resource metadata (MCP 2025-03-26): the sign-in server is the server's own
    origin."""
    origin, _path = _origin(server_url)
    return {"authorization_servers": [origin], "resource": server_url} if auth_server(origin) else {}


def auth_server(issuer: str) -> dict:
    """RFC 8414 / OpenID Connect discovery, with path insertion for issuers that have a path."""
    origin, path = _origin(issuer)
    tried = ([f"{origin}/.well-known/oauth-authorization-server{path}",
              f"{origin}/.well-known/openid-configuration{path}",
              f"{origin}{path}/.well-known/openid-configuration"] if path else
             [f"{origin}/.well-known/oauth-authorization-server", f"{origin}/.well-known/openid-configuration"])
    for url in tried:
        data = get_json(url)
        if data and data.get("authorization_endpoint") and data.get("token_endpoint"):
            ends = [data["authorization_endpoint"], data["token_endpoint"]] + [
                data[k] for k in ("registration_endpoint", "revocation_endpoint") if data.get(k)]
            if all(safe_endpoint(e, issuer) for e in ends):
                return data
            log.warning("ignoring sign-in metadata with unsafe addresses from %s", origin)
    return {}


def probe(server_url: str) -> dict:
    """What signing in to this MCP server needs, without signing in:
    {"reachable", "auth": "none"|"oauth"|"unknown", "dcr", "cimd", "issuer", "scopes", "resource"}."""
    out = {"reachable": False, "auth": "unknown", "dcr": False, "cimd": False, "issuer": "", "scopes": [],
           "resource": server_url}
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": PROTOCOL, "capabilities": {},
                                  "clientInfo": {"name": CLIENT_NAME, "version": "probe"}}}).encode()
    try:
        reply = request("POST", server_url, {"Content-Type": "application/json",
                                             "Accept": "application/json, text/event-stream"}, body, timeout=15)
    except McpError:
        return out
    out["reachable"] = True
    out["status"] = reply.status
    out["mcp"] = _speaks_mcp(reply)
    hint = resource_metadata_url(reply.header("www-authenticate")) if reply.status == 401 else ""
    prm = protected_resource(server_url, hint) or legacy_resource(server_url)
    if not prm:
        # No sign-in metadata: "none" only for a real JSON-RPC answer; "unknown" (a key, maybe) only for a 401.
        out["auth"] = "none" if reply.status == 200 and out["mcp"] else "unknown"
        return out
    out["auth"] = "oauth"
    out["resource"] = prm.get("resource") or server_url
    out["scopes"] = list(prm.get("scopes_supported") or [])
    out["issuer"] = prm["authorization_servers"][0]
    meta = auth_server(out["issuer"])
    out["dcr"] = bool(meta.get("registration_endpoint"))
    out["cimd"] = bool(meta.get("client_id_metadata_document_supported"))
    return out


def _speaks_mcp(reply: Reply) -> bool:
    """The answer to `initialize` is JSON-RPC (plain JSON or an event stream), not a web page."""
    try:
        if "event-stream" in reply.header("content-type"):
            messages = sse_messages(reply.body)
        else:
            messages = [reply.json()]
    except (ValueError, UnicodeDecodeError):
        return False
    return any(isinstance(m, dict) and m.get("jsonrpc") == "2.0" and ("result" in m or "error" in m)
               for m in messages)


# --- the sign-in -----------------------------------------------------------------------------------------------

def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


DONE_PAGE = """<!doctype html><meta charset=utf-8><title>{title}</title>
<body style="font:16px -apple-system,system-ui;margin:12vh auto;max-width:34em;text-align:center;color:#1d2b24">
<div style="font-size:44px">{icon}</div><h2>{title}</h2><p>{text}</p></body>"""


def _said(body: bytes) -> str:
    """An error answer in plain words: a JSON-RPC or OAuth error's own message when there is one (Slack: "App is
    not enabled for Slack MCP server access. Please enable it here: https://..."), else the start of the body."""
    try:
        data = loads(body)
    except ValueError:
        data = None
    if isinstance(data, dict):
        error = data.get("error")
        words = error.get("message") if isinstance(error, dict) else data.get("error_description") or error
        if isinstance(words, str) and words.strip():
            return " ".join(words.split())[:300]
    return body[:200].decode("utf-8", "replace")


class RegistrationRefused(McpError):
    """The sign-in server refused Mint's client registration (DCR)."""


def _plain(body: bytes) -> str:
    """An error page's words without its HTML ("403 Forbidden", not <html><head>...)."""
    text = _said(body)
    if "<" in text and ">" in text:
        title = re.search(r"<title>(.*?)</title>", text, re.I | re.S)
        text = title.group(1) if title else re.sub(r"<[^>]+>", " ", text)
    return " ".join(html.unescape(text).split())[:160]


class Loopback:
    """A one-shot web server on 127.0.0.1 that takes the browser's redirect back after sign-in."""

    def __init__(self, port: int = 0, path: str = "/callback", host: str = "127.0.0.1"):
        self.path = path
        self.result: dict = {}
        self.got = threading.Event()
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                parts = urllib.parse.urlsplit(self.path)
                query = {k: v[0] for k, v in urllib.parse.parse_qs(parts.query).items()}
                if parts.path != owner.path or not (query.get("code") or query.get("error")):
                    # not the sign-in coming back (a stray visit, a prefetch): it doesn't end the wait
                    self.send_response(404)
                    self.end_headers()
                    return
                failed = query.get("error")
                page = DONE_PAGE.format(
                    icon="⚠️" if failed else "✅", title="Not connected" if failed else "Connected",
                    text=html.escape(query.get("error_description") or failed or "")
                    if failed else "You can close this tab and go back to Mint.")
                data = page.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                if not owner.got.is_set():
                    owner.result = query
                    owner.got.set()

            def log_message(self, *_):
                pass

        self.server = http.server.HTTPServer(("127.0.0.1", port), Handler)
        self.port = self.server.server_address[1]
        self.redirect_uri = f"http://{host}:{self.port}{path}"
        self._thread = threading.Thread(target=self._serve, name="mint-oauth-loopback", daemon=True)
        self._thread.start()

    def _serve(self):
        self.server.timeout = 0.5
        while not self.got.is_set() and not getattr(self, "_closed", False):
            self.server.handle_request()

    def wait(self, timeout: float = LOGIN_WAIT) -> dict:
        self.got.wait(timeout)
        return self.result

    def close(self):
        self._closed = True
        self.got.set()
        try:
            self.server.server_close()
        except Exception:
            pass


def _open_browser(url: str) -> None:
    import subprocess
    if not _may_reach(url):
        raise McpError("refusing to open a sign-in page that isn't a web address")
    subprocess.run(["open", url], check=False, timeout=15)


@dataclass
class Token:
    """A fixed bearer token (a personal access token or API key) the user pasted."""
    value: str
    header: str = "Authorization"
    prefix: str = "Bearer "

    def headers(self) -> dict:
        return {self.header: f"{self.prefix}{self.value}"}

    def refresh(self, seen: str = "") -> bool:
        return False


_locks: dict[str, threading.Lock] = {}
_locks_lock = threading.Lock()


def _refresh_lock(key: str) -> threading.Lock:
    with _locks_lock:
        return _locks.setdefault(key, threading.Lock())


DEAD_REFRESH = {"invalid_grant", "invalid_client", "unauthorized_client", "invalid_refresh_token",
                "token_revoked", "token_expired"}


class OAuth:
    """Tokens for one MCP server. `store` is a dict-like with get/put/drop for this connector (vault.Slot);
    `client` the user's own client {"client_id", "client_secret"} when the server has no registration."""

    def __init__(self, server_url: str, store, client: dict | None = None, client_metadata_url: str = "",
                 opener: Callable[[str], None] = _open_browser, scopes: str = ""):
        self.server_url = server_url
        self.store = store
        self.own_client = {k: v for k, v in (client or {}).items() if v}
        self.client_metadata_url = client_metadata_url
        self.opener = opener
        self.scopes = scopes
        self.send_resource = True           # RFC 8707; Google's and Slack's sign-in don't take it
        self.redirect_host = "127.0.0.1"    # Slack wants "localhost", spelled as its app lists it
        self.redirect_port = 0              # 0: any free port; Slack matches the port too, so it gets a fixed one
        self._lock = _refresh_lock(server_url)   # one refresh at a time per server, across every OAuth object

    # tokens --------------------------------------------------------------------------------------------------
    def _saved(self) -> dict:
        return self.store.get() or {}

    def connected(self) -> bool:
        return bool(self._saved().get("tokens", {}).get("access_token"))

    def headers(self) -> dict:
        tokens = self._saved().get("tokens") or {}
        if not tokens.get("access_token"):
            raise AuthNeeded("not signed in")
        if tokens.get("expires_at") and time.time() > tokens["expires_at"] - REFRESH_EARLY:
            if not self.refresh(seen=tokens["access_token"]):
                raise AuthNeeded("the sign-in expired")
            tokens = self._saved().get("tokens") or {}
        return {"Authorization": f"Bearer {tokens['access_token']}"}

    def refresh(self, seen: str = "") -> bool:
        """A new access token from the refresh token; False when there is none or it was refused.
        `seen`: the access token the caller was refused with - if another thread already replaced it, done."""
        with self._lock:
            saved = self._saved()
            tokens, client, meta = saved.get("tokens") or {}, saved.get("client") or {}, saved.get("meta") or {}
            if seen and tokens.get("access_token") and tokens["access_token"] != seen:
                return True
            if not tokens.get("refresh_token") or not meta.get("token_endpoint"):
                return False
            reply = self._token_request(meta, client, {"grant_type": "refresh_token",
                                                       "refresh_token": tokens["refresh_token"]},
                                        saved.get("resource") or self.server_url)
            try:
                answer = reply.json()
            except ValueError:
                answer = {}
            error = str((answer or {}).get("error") or "") if isinstance(answer, dict) else ""
            if reply.status != 200 or error or not (answer or {}).get("access_token") and not (
                    isinstance(answer, dict) and isinstance(answer.get("authed_user"), dict)):
                log.info("refresh refused for %s: %s %s", self.server_url, reply.status, error or reply.body[:120])
                if error in DEAD_REFRESH and reply.status in (200, 400, 401):
                    saved["tokens"] = {}             # only a dead refresh token is forgotten; a hiccup keeps it
                    self.store.put(saved)
                    return False
                temporary = (reply.status in (408, 429) or not 400 <= reply.status < 500       # 5xx, 200, 0
                             or (reply.status in (401, 403, 404) and not error))                # a gateway page
                if temporary:
                    # The sign-in server is busy or down (or answered without a token): the sign-in is still good.
                    # Not AuthNeeded - that would show the app as signed out and hide it until a reconnect.
                    raise McpError(f"{self.server_url} sign-in server didn't answer properly ({reply.status}); "
                                   "the sign-in is kept - try again in a moment")
                return False
            saved["tokens"] = self._keep(answer, old=tokens)
            self.store.put(saved)
            return True

    @staticmethod
    def _keep(data: dict, old: dict | None = None) -> dict:
        if isinstance(data, dict) and not data.get("access_token") and isinstance(data.get("authed_user"), dict):
            data = dict(data["authed_user"], **{k: v for k, v in data.items() if k == "scope" and v})  # Slack
        if not isinstance(data, dict) or not data.get("access_token"):
            raise McpError("the sign-in server sent no access token")
        tokens = {"access_token": data["access_token"], "token_type": data.get("token_type", "Bearer"),
                  "refresh_token": data.get("refresh_token") or (old or {}).get("refresh_token", ""),
                  "scope": data.get("scope", ""), "refreshed_at": time.time()}
        if data.get("expires_in"):
            try:
                tokens["expires_at"] = time.time() + float(data["expires_in"])
            except (TypeError, ValueError):
                pass
        return tokens

    def _token_request(self, meta: dict, client: dict, fields: dict, resource: str) -> Reply:
        fields = dict(fields, client_id=client.get("client_id", ""))
        if resource and self.send_resource:
            fields["resource"] = resource
        secret = client.get("client_secret", "")
        methods = meta.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
        if secret and "client_secret_post" not in methods and "client_secret_basic" in methods:
            return post_form(meta["token_endpoint"], fields, auth=(client["client_id"], secret))
        if secret:
            fields["client_secret"] = secret
        return post_form(meta["token_endpoint"], fields)

    def forget(self) -> None:
        """Revoke (when the server can) and drop the tokens."""
        saved = self._saved()
        tokens, meta, client = saved.get("tokens") or {}, saved.get("meta") or {}, saved.get("client") or {}
        endpoint = meta.get("revocation_endpoint")
        if endpoint:
            for kind in ("refresh_token", "access_token"):
                if tokens.get(kind):
                    try:
                        post_form(endpoint, {"token": tokens[kind], "token_type_hint": kind,
                                             "client_id": client.get("client_id", "")})
                    except McpError:
                        pass
        self.store.drop()

    # the browser sign-in -------------------------------------------------------------------------------------
    def sign_in(self, www_authenticate: str = "", wait: float | None = None,
                status: Callable[[str], None] | None = None) -> None:
        """The whole flow; raises McpError with plain words when it can't finish."""
        say = status or (lambda _t: None)
        prm = protected_resource(self.server_url, resource_metadata_url(www_authenticate)) or \
            legacy_resource(self.server_url)
        if not prm:
            raise McpError("this server doesn't say where to sign in")
        issuer = prm["authorization_servers"][0]
        meta = auth_server(issuer)
        if not meta:
            raise McpError(f"couldn't read the sign-in settings of {urllib.parse.urlsplit(issuer).netloc}")
        resource = prm.get("resource") or self.server_url
        scope = self.scopes or challenge_scope(www_authenticate) or challenge_scope(_challenge(self.server_url)) \
            or least_scopes(prm.get("scopes_supported") or [])
        try:
            loop = Loopback(port=self.redirect_port, host=self.redirect_host)
        except OSError:
            raise McpError(f"the sign-in return port {self.redirect_port} is busy - another sign-in may still be "
                           "open; close it and try again") from None
        try:
            try:
                client = self._client(meta, loop.redirect_uri)
            except RegistrationRefused:
                # Some sign-in servers' firewalls refuse a registration naming 127.0.0.1 (Zepto: a bare nginx 403,
                # 5 Dec 2026) and take the same one with "localhost" - which reaches the same return listener.
                if "://127.0.0.1:" not in loop.redirect_uri:
                    raise
                loop.redirect_uri = loop.redirect_uri.replace("://127.0.0.1:", "://localhost:", 1)
                client = self._client(meta, loop.redirect_uri)
            verifier, challenge = pkce()
            state = secrets.token_urlsafe(24)
            params = {"response_type": "code", "client_id": client["client_id"], "redirect_uri": loop.redirect_uri,
                      "code_challenge": challenge, "code_challenge_method": "S256", "state": state}
            if self.send_resource:
                params["resource"] = resource
            if scope:
                params["scope"] = scope
            if "accounts.google.com" in meta["authorization_endpoint"]:
                params.update(access_type="offline", prompt="consent")    # Google sends a refresh token only so
            url = meta["authorization_endpoint"] + ("&" if "?" in meta["authorization_endpoint"] else "?") + \
                urllib.parse.urlencode(params)
            if not safe_endpoint(meta["authorization_endpoint"], self.server_url):
                raise McpError("the sign-in page address isn't a safe web address; nothing opened")
            say("Opening your browser to sign in…")
            self.opener(url)
            answer = loop.wait(LOGIN_WAIT if wait is None else wait)
        finally:
            loop.close()
        if not answer:
            raise McpError("the sign-in wasn't finished in the browser (it timed out)")
        if answer.get("error"):
            raise McpError(f"the sign-in was refused: {answer.get('error_description') or answer['error']}")
        if answer.get("state") != state:
            raise McpError("the browser came back with the wrong sign-in (state mismatch); nothing saved")
        if meta.get("authorization_response_iss_parameter_supported") and not answer.get("iss"):
            raise McpError("the browser came back without saying which sign-in server it was; nothing saved")
        if answer.get("iss") and meta.get("issuer") and answer["iss"].rstrip("/") != meta["issuer"].rstrip("/"):
            raise McpError("the browser came back from a different sign-in server; nothing saved")
        reply = self._token_request(meta, client, {"grant_type": "authorization_code", "code": answer.get("code", ""),
                                                   "redirect_uri": loop.redirect_uri, "code_verifier": verifier},
                                    resource)
        if reply.status != 200:
            raise McpError(f"the sign-in server refused the code ({reply.status}: "
                           f"{reply.body[:160].decode('utf-8', 'replace')})")
        keep_meta = {k: meta.get(k) for k in ("issuer", "token_endpoint", "revocation_endpoint",
                                              "token_endpoint_auth_methods_supported")}
        self.store.put({"tokens": self._keep(reply.json()), "client": client, "meta": keep_meta,
                        "resource": resource, "connected_at": time.time()})

    def _client(self, meta: dict, redirect_uri: str) -> dict:
        if self.own_client.get("client_id"):
            return dict(self.own_client)
        if self.client_metadata_url and meta.get("client_id_metadata_document_supported"):
            return {"client_id": self.client_metadata_url}
        endpoint = meta.get("registration_endpoint")
        if not endpoint:
            raise McpError("this app needs its own sign-in client (a client ID) before Mint can connect")
        body = json.dumps({"client_name": CLIENT_NAME, "redirect_uris": [redirect_uri],
                           "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
                           "token_endpoint_auth_method": "none", "application_type": "native"}).encode()
        reply = request("POST", endpoint, {"Content-Type": "application/json", "Accept": "application/json"}, body)
        if reply.status not in (200, 201):
            raise RegistrationRefused(f"the app didn't accept Mint as a client ({reply.status}: {_plain(reply.body)})")
        data = reply.json()
        if not data.get("client_id"):
            raise McpError("the app registered Mint but sent no client id")
        return {"client_id": data["client_id"], "client_secret": data.get("client_secret", "")}


# --- the MCP session -------------------------------------------------------------------------------------------

@dataclass
class Client:
    url: str
    auth: object = None                       # OAuth | Token | None
    session_id: str = ""
    protocol: str = PROTOCOL
    _tools: list | None = None
    _next: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)
    server_name: str = ""
    ready: bool = False

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.auth is not None:
            h.update(self.auth.headers())
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        if self.protocol:
            h["MCP-Protocol-Version"] = self.protocol
        return h

    def _post(self, message: dict, retried: bool = False):
        body = json.dumps(message).encode()
        headers = self._headers()
        reply = request("POST", self.url, headers, body)
        if reply.status == 401 and self.auth is not None and not retried:
            used = headers.get("Authorization", "").removeprefix("Bearer ")
            if self.auth.refresh(seen=used):
                return self._post(message, retried=True)
            raise AuthNeeded(reply.header("www-authenticate") or "the server wants a new sign-in")
        if reply.status == 401:
            raise AuthNeeded(reply.header("www-authenticate") or "not signed in")
        if reply.status == 403:
            raise McpError("the app refused (403): this account may not have access, or more permission is needed")
        if reply.status == 404 and self.session_id and not retried and message.get("method") != "initialize":
            self.session_id, self.ready = "", False    # the server forgot the session: start again
            self._initialize()
            return self._post(message, retried=True)
        if reply.status == 202:
            return None
        if reply.status >= 400:
            raise McpError(f"the app's server answered {reply.status}: {_said(reply.body)}")
        if reply.header("mcp-session-id"):
            self.session_id = reply.header("mcp-session-id")
        if "id" not in message:
            return None
        kind = reply.header("content-type").lower()
        messages = sse_messages(reply.body) if "text/event-stream" in kind else [reply.json()]
        for item in messages:
            if isinstance(item, dict) and item.get("id") == message["id"]:
                if item.get("error"):
                    err = item["error"]
                    raise McpError(f"{err.get('message') or err}")
                return item.get("result")
        raise McpError("the app's server sent no answer")

    def _rpc(self, method: str, params: dict | None = None):
        with self._lock:
            self._next += 1
            message = {"jsonrpc": "2.0", "id": self._next, "method": method}
            if params is not None:
                message["params"] = params
        result = self._post(message)
        if result is not None and not isinstance(result, dict):     # a result is an object (the MCP spec)
            raise Unreadable(UNREADABLE)
        return result

    def _initialize(self) -> None:
        self.protocol = PROTOCOL
        result = self._rpc("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                          "clientInfo": {"name": CLIENT_NAME, "version": "1"}}) or {}
        self.protocol = result.get("protocolVersion") or PROTOCOL
        self.server_name = ((result.get("serverInfo") or {}).get("name") or "")
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.ready = True

    def ensure(self) -> None:
        if not self.ready:
            self._initialize()

    def tools(self, fresh: bool = False) -> list[dict]:
        if self._tools is not None and not fresh:
            return self._tools
        self.ensure()
        found, cursor = [], None
        for _ in range(20):
            result = self._rpc("tools/list", {"cursor": cursor} if cursor else {}) or {}
            listed = result.get("tools")
            found += [t for t in (listed if isinstance(listed, list) else []) if isinstance(t, dict) and t.get("name")]
            cursor = result.get("nextCursor")
            if not cursor:
                break
        self._tools = found
        return found

    def call(self, name: str, arguments: dict | None = None) -> CallResult:
        self.ensure()
        result = self._rpc("tools/call", {"name": name, "arguments": arguments or {}}) or {}
        parts = []
        content = result.get("content")
        for item in content if isinstance(content, list) else []:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            elif item.get("type") == "resource":
                res = item.get("resource") or {}
                parts.append(str(res.get("text") or res.get("uri") or ""))
            elif item.get("type") == "resource_link":
                parts.append(f"{item.get('name', '')} {item.get('uri', '')}".strip())
            elif item.get("type") in ("image", "audio"):
                parts.append(f"[{item['type']} {item.get('mimeType', '')}]")
        structured = result.get("structuredContent")
        if not parts and structured is not None:
            try:
                parts.append(json.dumps(structured, ensure_ascii=False))
            except (ValueError, TypeError, RecursionError):
                parts.append("[an answer Mint couldn't read]")
        return CallResult("\n".join(p for p in parts if p), bool(result.get("isError")), structured)

    def close(self) -> None:
        if not self.session_id:
            return
        try:
            request("DELETE", self.url, self._headers(), timeout=5)
        except Exception:
            pass
        self.session_id, self.server_name, self.ready = "", "", False
