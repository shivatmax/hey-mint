# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Slack matches the sign-in return address exactly, port included: a random loopback port reached Slack as
"redirect_uri did not match any configured URIs". Mint uses one fixed address for Slack, and its manifest lists it."""

import json
import socket

import pytest

try:
    from mint.core import vault
    from mint.tools import hub, mcp_client
except ImportError:
    from mint import hub, mcp_client, vault


def test_slacks_manifest_lists_the_address_mint_sends():
    manifest = json.loads(hub.SLACK_MANIFEST)
    assert manifest["oauth_config"]["redirect_urls"] == [hub.SLACK_REDIRECT]
    s = hub.get("slack")
    assert s.redirect_port == hub.SLACK_PORT and s.redirect_host == "localhost"
    assert hub.SLACK_REDIRECT == f"http://localhost:{hub.SLACK_PORT}/callback"
    assert any(hub.SLACK_REDIRECT in step for step in s.setup)     # for an app made without the manifest


def test_the_loopback_takes_the_fixed_port():
    loop = mcp_client.Loopback(port=0, host="localhost")
    free = loop.port
    loop.close()
    loop = mcp_client.Loopback(port=free, host="localhost")
    try:
        assert loop.redirect_uri == f"http://localhost:{free}/callback"
    finally:
        loop.close()


def test_slacks_sign_in_sends_the_fixed_address(tmp_path, monkeypatch):
    monkeypatch.setattr(vault, "DIR", tmp_path / "c")
    monkeypatch.setattr(vault, "FILE", tmp_path / "c" / "vault.bin")
    keys = {}
    monkeypatch.setattr(vault, "_keychain_get", lambda: keys.get("k", ""))
    monkeypatch.setattr(vault, "_keychain_set", lambda v: keys.__setitem__("k", v) or True)
    vault.reset_cache()
    vault.set_secret("slack", "client_id", "1.2")
    try:
        auth = hub._auth(hub.get("slack"), None)
        assert auth.redirect_port == hub.SLACK_PORT and auth.redirect_host == "localhost"
        sent = []
        monkeypatch.setattr(mcp_client, "protected_resource", lambda *a: {"authorization_servers": ["https://s"]})
        monkeypatch.setattr(mcp_client, "auth_server", lambda *a: {
            "authorization_endpoint": "https://slack.com/oauth/v2_user/authorize", "token_endpoint": "https://t"})
        monkeypatch.setattr(mcp_client, "safe_endpoint", lambda *a: True)
        auth.opener = sent.append
        with pytest.raises(mcp_client.McpError):
            auth.sign_in(wait=0.01)
        assert "redirect_uri=" + mcp_client.urllib.parse.quote(hub.SLACK_REDIRECT, safe="") in sent[0]
    finally:
        vault.reset_cache()


def test_a_busy_port_says_so():
    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    try:
        auth = mcp_client.OAuth("https://mcp.example.com/mcp", None)
        auth.redirect_port = holder.getsockname()[1]
        import unittest.mock as mock
        with mock.patch.object(mcp_client, "protected_resource", lambda *a: {"authorization_servers": ["https://s"]}), \
                mock.patch.object(mcp_client, "auth_server", lambda *a: {"authorization_endpoint": "https://s/a"}):
            with pytest.raises(mcp_client.McpError, match="busy"):
                auth.sign_in(wait=0.01)
    finally:
        holder.close()


def test_a_stray_visit_does_not_end_the_sign_in():
    import urllib.error
    import urllib.request
    loop = mcp_client.Loopback(port=0)
    try:
        for path in ("/callback", "/callback?foo=1", "/favicon.ico"):
            with pytest.raises(urllib.error.HTTPError):
                urllib.request.urlopen(f"http://127.0.0.1:{loop.port}{path}", timeout=3)
        assert not loop.got.is_set()
        urllib.request.urlopen(f"http://127.0.0.1:{loop.port}/callback?code=c1&state=s1", timeout=3).read()
        assert loop.wait(3) == {"code": "c1", "state": "s1"}
    finally:
        loop.close()


def test_a_slack_time_out_names_the_address_to_add(monkeypatch):
    class Auth:
        def connected(self):
            return False

        def sign_in(self, status=None):
            raise mcp_client.McpError("the sign-in wasn't finished in the browser (it timed out)")
    monkeypatch.setattr(hub, "_pasted_ok", lambda s: True)
    monkeypatch.setattr(hub, "_auth", lambda s, opener: Auth())
    monkeypatch.setattr(hub, "_update", lambda *a, **k: None)
    monkeypatch.setattr(hub, "state", lambda cid: {})
    words = hub.connect("slack")
    assert words.startswith("FAILED") and hub.SLACK_REDIRECT in words
    monkeypatch.setattr(hub, "get", lambda n: hub.Service("x", "X", "", "oauth", (("x", "https://x"),)))
    assert "Redirect URLs" not in hub.connect("x")       # a random-port app has nothing to add


def test_slacks_manifest_turns_on_its_mcp_server():
    assert json.loads(hub.SLACK_MANIFEST)["settings"]["is_mcp_enabled"] is True
    assert any("Model Context Protocol" in step for step in hub.get("slack").setup)


def test_a_server_error_is_said_in_plain_words():
    body = (b'{"jsonrpc":"2.0","id":null,"error":{"code":-32600,"message":"App is not enabled for Slack MCP server '
            b'access. Please enable it here: https:\\/\\/api.slack.com\\/apps\\/A1\\/app-assistant"}}')
    assert mcp_client._said(body) == ("App is not enabled for Slack MCP server access. Please enable it here: "
                                      "https://api.slack.com/apps/A1/app-assistant")
    assert mcp_client._said(b'{"error":"invalid_token","error_description":"Token expired"}') == "Token expired"
    assert mcp_client._said(b'{"error":"invalid_token"}') == "invalid_token"
    assert mcp_client._said(b"<html>Bad gateway</html>") == "<html>Bad gateway</html>"
    assert mcp_client._said(b"[1, 2]") == "[1, 2]"


def test_slacks_check_reads_your_profile_not_an_empty_search():
    tools = [{"name": n, "inputSchema": {"type": "object", "properties": {}}, "annotations": {"readOnlyHint": True}}
             for n in ("slack_search_public", "slack_search_channels", "slack_read_user_profile")]
    assert hub._pick_tests(hub.get("slack"), "slack", tools)[0] == ("slack_read_user_profile", {})
