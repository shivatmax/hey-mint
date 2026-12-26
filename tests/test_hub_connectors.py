# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Real connectors (hub.py, mcp_client.py, vault.py) against a fake app server on 127.0.0.1 that speaks MCP over
Streamable HTTP and the MCP OAuth flow: protected-resource metadata, auth-server metadata, Dynamic Client
Registration, PKCE, the browser redirect, the token, refresh, revoke. Nothing leaves this Mac."""
import base64
import hashlib
import http.server
import json
import threading
import time
import urllib.parse
import urllib.request

import pytest

try:
    from mint.core import vault
    from mint.tools import hub, mcp_client
except ImportError:
    from mint import hub, mcp_client, vault


class App:
    """The fake app: one MCP endpoint at /mcp and its own sign-in server."""

    def __init__(self):
        self.clients, self.codes, self.tokens, self.refreshes, self.revoked = {}, {}, {}, 0, []
        self.calls, self.expire_next = [], False
        self.sse = True
        self.cimd = False
        app = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, code, data, headers=None):
                body = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return self.rfile.read(n)

            def do_GET(self):  # noqa: N802
                u = urllib.parse.urlsplit(self.path)
                q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
                if u.path in ("/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-protected-resource"):
                    return self._json(200, {"resource": app.url, "authorization_servers": [app.base],
                                            "scopes_supported": ["read", "write"]})
                if u.path == "/.well-known/oauth-authorization-server":
                    meta = {"issuer": app.base, "authorization_endpoint": app.base + "/authorize",
                            "token_endpoint": app.base + "/token", "registration_endpoint": app.base + "/register",
                            "revocation_endpoint": app.base + "/revoke",
                            "code_challenge_methods_supported": ["S256"],
                            "token_endpoint_auth_methods_supported": ["none"]}
                    if app.cimd:
                        meta["client_id_metadata_document_supported"] = True
                    return self._json(200, meta)
                if u.path == "/authorize":
                    assert q["code_challenge_method"] == "S256"
                    assert q["client_id"] in app.clients
                    assert q["redirect_uri"] in app.clients[q["client_id"]]
                    code = "code-" + str(len(app.codes))
                    app.codes[code] = (q["code_challenge"], q["redirect_uri"], q.get("resource"))
                    back = q["redirect_uri"] + "?" + urllib.parse.urlencode(
                        {"code": code, "state": app.wrong_state or q["state"], "iss": app.base})
                    self.send_response(302)
                    self.send_header("Location", back)
                    self.end_headers()
                    return
                self._json(404, {})

            def do_POST(self):  # noqa: N802
                u = urllib.parse.urlsplit(self.path)
                raw = self._body()
                if u.path == "/register":
                    data = json.loads(raw)
                    cid = "client-" + str(len(app.clients))
                    app.clients[cid] = data["redirect_uris"]
                    return self._json(201, {"client_id": cid})
                if u.path == "/token":
                    f = {k: v[0] for k, v in urllib.parse.parse_qs(raw.decode()).items()}
                    if f["grant_type"] == "authorization_code":
                        challenge, redirect, resource = app.codes.pop(f["code"])
                        made = base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest())
                        if made.decode().rstrip("=") != challenge or f["redirect_uri"] != redirect:
                            return self._json(400, {"error": "invalid_grant"})
                        app.resource_seen = f.get("resource")
                    elif f["grant_type"] == "refresh_token":
                        if f["refresh_token"] not in app.tokens.values():
                            return self._json(400, {"error": "invalid_grant"})
                        app.refreshes += 1
                    token = f"tok-{time.time_ns()}"
                    refresh = f"ref-{time.time_ns()}"
                    app.tokens[token] = refresh
                    return self._json(200, {"access_token": token, "refresh_token": refresh, "expires_in": 3600,
                                            "token_type": "Bearer"})
                if u.path == "/revoke":
                    f = {k: v[0] for k, v in urllib.parse.parse_qs(raw.decode()).items()}
                    app.revoked.append(f["token"])
                    return self._json(200, {})
                if u.path == "/mcp":
                    auth = self.headers.get("Authorization", "")
                    token = auth.removeprefix("Bearer ")
                    if token not in app.tokens or app.expire_next:
                        app.expire_next = False
                        return self._json(401, {"error": "invalid_token"}, {
                            "WWW-Authenticate": f'Bearer resource_metadata="{app.base}/.well-known/'
                                                f'oauth-protected-resource/mcp"'})
                    msg = json.loads(raw)
                    if "id" not in msg:
                        self.send_response(202)
                        self.end_headers()
                        return
                    method = msg["method"]
                    if method == "initialize":
                        result = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                                  "serverInfo": {"name": "fake"}}
                    elif method == "tools/list":
                        if not msg.get("params", {}).get("cursor"):
                            result = {"tools": [
                                {"name": "list_issues", "description": "List my issues.",
                                 "inputSchema": {"type": "object", "properties": {"limit": {"type": "number"}}},
                                 "annotations": {"readOnlyHint": True}},
                                {"name": "create_issue", "description": "Create an issue.",
                                 "inputSchema": {"type": "object", "properties": {"title": {"type": "string"}},
                                                 "required": ["title"]}}], "nextCursor": "p2"}
                        else:
                            result = {"tools": [{"name": "delete_issue", "description": "Delete an issue.",
                                                 "inputSchema": {"type": "object"},
                                                 "annotations": {"destructiveHint": True}}]}
                    elif method == "tools/call":
                        app.calls.append(msg["params"])
                        result = {"content": [{"type": "text", "text": f"ran {msg['params']['name']}"}]}
                    else:
                        result = {}
                    reply = {"jsonrpc": "2.0", "id": msg["id"], "result": result}
                    if app.sse:
                        body = f"event: message\ndata: {json.dumps(reply)}\n\n".encode()
                        self.send_response(200)
                        self.send_header("Content-Type", "text/event-stream")
                        self.send_header("Mcp-Session-Id", "s1")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return
                    return self._json(200, reply, {"Mcp-Session-Id": "s1"})
                self._json(404, {})

        self.wrong_state = ""
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.url = self.base + "/mcp"
        threading.Thread(target=lambda: self.server.serve_forever(0.02), daemon=True).start()

    def close(self):
        self.server.shutdown()


def browser(url):
    """The user's browser: follows the sign-in redirect back to Mint's loopback (the user pressed Allow)."""
    threading.Thread(target=lambda: urllib.request.urlopen(url, timeout=10).read(), daemon=True).start()


@pytest.fixture
def app(tmp_path, monkeypatch):
    a = App()
    keys = {}
    monkeypatch.setattr(vault, "DIR", tmp_path / "connections")
    monkeypatch.setattr(vault, "FILE", tmp_path / "connections" / "vault.bin")
    monkeypatch.setattr(vault, "_keychain_get", lambda: keys.get("k", ""))
    monkeypatch.setattr(vault, "_keychain_set", lambda v: keys.__setitem__("k", v) or True)
    monkeypatch.setattr(hub, "DIR", tmp_path / "connections")
    monkeypatch.setattr(hub, "STATE", tmp_path / "connections" / "state.json")
    monkeypatch.setattr(hub, "BUILT_DIR", tmp_path / "connections" / "built")
    service = hub.Service("fake", "Fake Tracker", "Issues.", "oauth", (("fake", a.url),), aliases=("tracker",))
    monkeypatch.setattr(hub, "SERVICES", (service,))
    monkeypatch.setattr(mcp_client, "LOGIN_WAIT", 15)
    vault.reset_cache()
    hub.reset()
    a.keys = keys
    yield a
    a.close()
    vault.reset_cache()
    hub.reset()


def test_sse_messages_parse():
    body = b'event: message\ndata: {"id": 1, "result": {}}\n\n: comment\ndata: {"id": 2,\ndata: "x": 1}\n\n'
    assert mcp_client.sse_messages(body) == [{"id": 1, "result": {}}, {"id": 2, "x": 1}]


def test_probe_sees_open_registration(app):
    found = mcp_client.probe(app.url)
    assert found["auth"] == "oauth" and found["dcr"] and not found["cimd"]
    assert found["issuer"] == app.base


def test_connect_signs_in_lists_tools_and_tests(app):
    words = hub.connect("fake", opener=browser)
    assert words.startswith("DONE: Connected to Fake Tracker"), words
    assert app.resource_seen == app.url                   # RFC 8707 resource sent
    names = [t["full"] for t in hub.tool_list()]
    assert names == ["fake.list_issues", "fake.create_issue", "fake.delete_issue"]   # both pages
    assert app.calls and app.calls[0]["name"] == "list_issues"                         # the live read
    assert hub.status(hub.get("fake")) == "connected"


def test_tokens_are_encrypted_on_disk(app):
    hub.connect("fake", opener=browser)
    raw = vault.FILE.read_bytes()
    assert b"tok-" not in raw and b"access_token" not in raw
    assert oct(vault.FILE.stat().st_mode)[-3:] == "600"
    vault.reset_cache()
    assert vault.slot("fake").get()["tokens"]["access_token"].startswith("tok-")    # the Keychain key opens it


def test_expired_token_is_refreshed_and_the_call_retried(app):
    hub.connect("fake", opener=browser)
    app.expire_next = True
    out = hub.call("fake.list_issues", {"limit": 1})
    assert out.startswith("Fake Tracker · list_issues") and app.refreshes == 1


def test_token_near_expiry_refreshes_before_the_request(app):
    hub.connect("fake", opener=browser)
    saved = vault.slot("fake").get()
    saved["tokens"]["expires_at"] = time.time() + 10
    vault.slot("fake").put(saved)
    hub.call("fake.list_issues", {})
    assert app.refreshes == 1


def test_state_mismatch_saves_nothing(app):
    app.wrong_state = "forged"
    words = hub.connect("fake", opener=browser)
    assert words.startswith("FAILED") and "state" in words
    assert not vault.slot("fake").get()


def test_plain_json_answers_work_too(app):
    app.sse = False
    assert hub.connect("fake", opener=browser).startswith("DONE")


def test_reading_runs_changing_needs_the_request(app):
    hub.connect("fake", opener=browser)
    t = hub.find_tool("fake.create_issue")
    assert hub.allowed(hub.find_tool("fake.list_issues"), {}, "what are my issues") == ""
    assert hub.allowed(t, {"title": "x"}, "what are my issues").startswith("NOT DONE")
    assert hub.allowed(t, {"title": "x"}, "yes") == ""                       # the yes after Mint asked
    assert hub.allowed(t, {"title": "y"}, "create an issue called y") == ""
    gone = hub.find_tool("fake.delete_issue")
    assert gone["risk"] == ["deletes"]
    assert hub.allowed(gone, {}, "create an issue").startswith("NOT DONE")
    assert hub.allowed(gone, {}, "don't delete it").startswith("NOT DONE")
    assert hub.allowed(gone, {}, "delete that issue") == ""


def test_find_text_lists_connected_tools(app):
    hub.connect("fake", opener=browser)
    text = hub.find_text("fake tracker issues")
    assert "fake.list_issues" in text and "args:" in text
    assert hub.find_text("weather tomorrow") == ""
    assert "Fake Tracker" in hub.prompt_line()


def test_disconnect_revokes_and_forgets(app):
    hub.connect("fake", opener=browser)
    words = hub.disconnect("fake")
    assert words.startswith("DONE") and app.revoked
    assert not vault.slot("fake").get() and hub.status(hub.get("fake")) == "off"
    assert hub.call("fake.list_issues", {}).startswith("FAILED")


def test_signed_out_server_says_connect_again(app):
    hub.connect("fake", opener=browser)
    app.tokens.clear()                                     # the app revoked everything
    out = hub.call("fake.list_issues", {})
    assert out.startswith("FAILED") and "connect" in out.lower()
    assert hub.status(hub.get("fake")) == "needs_signin"


def test_cimd_is_used_when_offered(app, monkeypatch):
    app.cimd = True
    auth = mcp_client.OAuth(app.url, vault.slot("x"), client_metadata_url="https://example.com/client.json")
    meta = mcp_client.auth_server(app.base)
    assert auth._client(meta, "http://127.0.0.1:1/callback") == {"client_id": "https://example.com/client.json"}


def test_own_client_skips_registration(app):
    auth = mcp_client.OAuth(app.url, vault.slot("x"), client={"client_id": "mine", "client_secret": "s"})
    assert auth._client({}, "http://127.0.0.1:1/callback")["client_id"] == "mine"


def test_setup_services_need_their_paste_first(app, monkeypatch):
    s = hub.Service("tok", "Tokened", "x", "token", (("tok", app.url),), fields=("token",))
    monkeypatch.setattr(hub, "SERVICES", hub.SERVICES + (s,))
    assert hub.status(s) == "setup"
    assert hub.connect("tok").startswith("NOT DONE") and "setup" in hub.connect("tok")
    hub.save_pasted("tok", {"token": " abc "})
    assert vault.secrets("tok")["token"] == "abc"


def test_non_https_is_refused():
    with pytest.raises(mcp_client.McpError):
        mcp_client.request("GET", "http://example.com/x")


def test_slack_token_shape_is_read():
    tokens = mcp_client.OAuth._keep({"ok": True, "authed_user": {"access_token": "xoxp-1", "scope": "a"}})
    assert tokens["access_token"] == "xoxp-1"


def test_catalog_lookup_by_alias_and_part():
    assert hub.get("jira").id == "atlassian"
    assert hub.get("google sheets").id == "google"
    assert hub.get("sheets").id == "google"
    assert hub.get("linear").kind == "oauth"
    assert hub.get("nothing like it") is None


def test_a_change_with_no_answer_is_not_reported_as_failed(monkeypatch):
    """"FAILED: couldn't reach" made the model send it again, though the app may have done it."""
    import socket
    import threading

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()                      # takes the request, never answers
    held = []                              # (a socket let go of would close: that is not "no answer")
    threading.Thread(target=lambda: held.extend(listener.accept() for _ in range(2)), daemon=True).start()
    url = f"http://127.0.0.1:{listener.getsockname()[1]}/mcp"

    class Slow:
        def call(self, name, args):
            mcp_client.request("POST", url, {}, b"{}", timeout=0.3)

    service = type("S", (), {"id": "x", "name": "Tracker", "kind": "token"})()
    monkeypatch.setattr(hub, "get", lambda _id: service)
    monkeypatch.setattr(hub, "client", lambda s, sub: Slow())
    monkeypatch.setattr(hub, "allowed", lambda t, a: "")
    for read, starts in ((False, "UNVERIFIED"), (True, "FAILED")):
        monkeypatch.setattr(hub, "find_tool", lambda full, read=read: {"service": "x", "sub": "", "name": "create_issue",
                                                                       "read": read})
        assert hub.call("x.create_issue", {}).startswith(starts)
    listener.close()


def test_an_old_yes_does_not_run_an_old_action(monkeypatch):
    from mint.tools import connector_maker
    t = {"read": False, "risk": ["deletes"], "name": "delete_issue", "full": "x.delete_issue", "app": "X"}
    action = {"changes": True, "risk": ["deletes"], "id": "wipe", "title": "Delete all", "asks": []}
    now = {"t": 1000.0}
    hub._pending.clear()
    connector_maker._state["pending"] = None
    monkeypatch.setattr(time, "time", lambda: now["t"])
    said = {"words": "show my issues"}
    monkeypatch.setattr(connector_maker, "_request", lambda: said["words"])
    asks = (lambda: hub.allowed(t, {}, said["words"]),
            lambda: connector_maker._allowed({"id": "c"}, action, {}))
    for ask in asks:
        said["words"] = "show my issues"
        assert ask().startswith("NOT DONE")
        now["t"] += 3600
        said["words"] = "yes"
        assert ask().startswith("NOT DONE")
        now["t"] += 30
        said["words"] = "yes please"
        assert ask() == ""
