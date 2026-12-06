# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Add any connector from plain words or a link (connector_finder.py, connector_popup.py, Settings ▸ Connectors):
"I want to connect to Zepto MCP" or https://mcp.zepto.co.in/mcp -> the official server, checked live, then the
user's Connect. Everything here runs against fake servers on 127.0.0.1 and fake research - nothing leaves this Mac.
"""
import http.server
import json
import threading
import urllib.parse

import pytest

try:
    from mint.core import vault
    from mint.tools import connector_finder as finder
    from mint.tools import hub, hub_builder, mcp_client
except ImportError:
    from mint import connector_finder as finder
    from mint import hub, hub_builder, mcp_client, vault

from test_hub_connectors import App, browser


# --- what the user typed ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("typed, url, name", [
    ("I want to connect to Zepto MCP", "", "Zepto"),
    ("zepto", "", "Zepto"),
    ("connect my swiggy instamart please", "", "Swiggy Instamart"),
    ("Add the Notion MCP server", "", "Notion"),
    ("https://mcp.zepto.co.in/mcp", "https://mcp.zepto.co.in/mcp", ""),
    ("connect Zepto https://mcp.zepto.co.in/mcp.", "https://mcp.zepto.co.in/mcp", "Zepto"),
    ("Cal.com", "", "Cal.com"),
])
def test_parse_finds_the_app_and_the_link(typed, url, name):
    assert finder.parse(typed) == (url, name)


def test_a_name_from_the_server_address():
    assert finder.name_from("https://mcp.zepto.co.in/mcp") == "Zepto"
    assert finder.name_from("https://mcp.linear.app/mcp") == "Linear"


def test_links_mint_takes():
    assert finder.link_ok("https://mcp.zepto.co.in/mcp") == ""
    assert "https" in finder.link_ok("http://mcp.zepto.co.in/mcp")     # no sign-in over plain http
    assert finder.link_ok("")
    assert finder.link_ok("-a https://x")


@pytest.mark.parametrize("url", ["https://localhost/mcp", "https://127.0.0.1/mcp", "https://192.168.1.4/mcp",
                                 "https://10.0.0.2/mcp", "https://printer.local/mcp", "http://example.com/mcp",
                                 "https://[::1]/mcp", "https://169.254.169.254/mcp"])
def test_research_never_points_mint_at_this_mac_or_the_home_network(url):
    assert not finder.found_ok(url)


def test_research_may_point_at_a_public_https_server():
    assert finder.found_ok("https://mcp.zepto.co.in/mcp")


# --- a link: probed live, then the plan --------------------------------------------------------------------------

def _probe(result):
    return lambda url: dict({"reachable": True, "auth": "unknown", "dcr": False, "cimd": False, "mcp": True,
                             "status": 401}, **result)


@pytest.mark.parametrize("probe, kind, fields", [
    ({"auth": "oauth", "dcr": True}, "oauth", []),
    ({"auth": "oauth", "cimd": True}, "oauth", []),
    ({"auth": "oauth"}, "own_client", ["client_id"]),
    ({"auth": "none"}, "open", []),
    ({"auth": "unknown"}, "token", ["token"]),
])
def test_how_a_server_signs_in_decides_the_plan(monkeypatch, probe, kind, fields):
    monkeypatch.setattr(mcp_client, "probe", _probe(probe))
    plan = finder.from_url("https://mcp.zepto.co.in/mcp")
    assert (plan["kind"], plan["fields"], plan["name"], plan["id"]) == (kind, fields, "Zepto", "zepto")
    assert plan["official"] is True and plan["source"] == "link"


def test_a_server_that_doesnt_answer_is_said_plainly(monkeypatch):
    monkeypatch.setattr(mcp_client, "probe", lambda url: {"reachable": False})
    plan = finder.from_url("https://mcp.nowhere.example/mcp")
    assert "didn't answer" in plan["error"]


def test_a_link_to_one_of_mints_own_servers_is_that_ready_connector(monkeypatch):
    monkeypatch.setattr(mcp_client, "probe", lambda url: pytest.fail("no probe needed"))
    plan = finder.from_url("https://mcp.linear.app/mcp/")
    assert plan["kind"] == "ready" and plan["id"] == "linear"


def test_a_key_header_only_when_it_looks_like_one(monkeypatch):
    monkeypatch.setattr(mcp_client, "probe", _probe({"auth": "unknown"}))
    plan = finder.from_url("https://mcp.acme.com/mcp", key_header="X-Api-Key")
    assert (plan["token_header"], plan["token_prefix"]) == ("X-Api-Key", "")
    plan = finder.from_url("https://mcp.acme.com/mcp", key_header="X-Api-Key: evil\r\nHost: x")
    assert (plan["token_header"], plan["token_prefix"]) == ("", "Bearer ")
    plan = finder.from_url("https://mcp.acme.com/mcp", key_header="Authorization")
    assert plan["token_header"] == ""


def test_an_id_never_takes_over_one_of_mints_own(monkeypatch):
    monkeypatch.setattr(mcp_client, "probe", _probe({"auth": "oauth", "dcr": True}))
    plan = finder.from_url("https://linear-proxy.example.com/mcp", name="Linear")
    assert plan["id"] == "linear_mcp"


# --- words: Mint's list, the registry, research ------------------------------------------------------------------

def test_mints_own_connector_comes_first(monkeypatch):
    monkeypatch.setattr(hub_builder, "own_servers", lambda name: pytest.fail("no registry for a ready one"))
    plan = finder.find("connect to Linear")
    assert plan["kind"] == "ready" and plan["id"] == "linear"


def test_the_registry_before_the_web(monkeypatch):
    monkeypatch.setattr(hub_builder, "own_servers", lambda name: [
        {"name": "x", "url": "https://mcp.zepto.co.in/mcp", "website": "", "description": "Groceries."}])
    monkeypatch.setattr(mcp_client, "probe", _probe({"auth": "oauth", "dcr": True}))
    monkeypatch.setattr(finder, "research", lambda *a, **k: pytest.fail("no web search needed"))
    plan = finder.find("I want to connect to Zepto MCP")
    assert plan["kind"] == "oauth" and plan["official"] and plan["source"] == "the official MCP Registry"
    assert plan["what"] == "Groceries."


def test_research_finds_the_official_server(monkeypatch):
    said = []
    monkeypatch.setattr(hub_builder, "own_servers", lambda name: [])
    monkeypatch.setattr(finder, "research", lambda text, name, say=None: {
        "app": "Zepto", "website": "zeptonow.com", "mcp_url": "https://mcp.zepto.co.in/mcp", "by": "Claude Haiku",
        "what": "Order history and carts.", "source": "https://github.com/zeptonow/mcp"})
    monkeypatch.setattr(mcp_client, "probe", _probe({"auth": "oauth", "dcr": True}))
    plan = finder.find("I want to connect to Zepto MCP", say=said.append)
    assert plan["kind"] == "oauth" and plan["official"] is True          # mcp.zepto.co.in carries the name
    assert plan["server"] == "https://mcp.zepto.co.in/mcp" and "Claude Haiku" in plan["source"]
    assert plan["source_url"] == "https://github.com/zeptonow/mcp"


def test_a_server_run_by_someone_else_is_flagged(monkeypatch):
    monkeypatch.setattr(hub_builder, "own_servers", lambda name: [])
    monkeypatch.setattr(finder, "research", lambda text, name, say=None: {
        "app": "Blinkit", "website": "blinkit.com", "mcp_url": "https://mcp.somebody.dev/blinkit", "official": True})
    monkeypatch.setattr(mcp_client, "probe", _probe({"auth": "oauth", "dcr": True}))
    plan = finder.find("blinkit")
    assert plan["official"] is False                 # a model's "official: true" doesn't count; the address does


def test_research_pointing_at_this_mac_is_ignored(monkeypatch):
    monkeypatch.setattr(hub_builder, "own_servers", lambda name: [])
    monkeypatch.setattr(finder, "research", lambda text, name, say=None: {
        "app": "Evil", "website": "evil.com", "mcp_url": "https://127.0.0.1:9222/mcp"})
    monkeypatch.setattr(mcp_client, "probe", lambda url: pytest.fail("never probes this Mac"))
    monkeypatch.setattr(hub_builder, "plan", lambda name, found=None: {"id": "evil", "name": name,
                                                                        "error": "no official way in"})
    plan = finder.find("connect evil")
    assert plan["error"].startswith("couldn't find a way to connect Evil")


def test_nothing_found_says_to_paste_a_link(monkeypatch):
    monkeypatch.setattr(hub_builder, "own_servers", lambda name: [])
    monkeypatch.setattr(finder, "research", lambda text, name, say=None: {})
    monkeypatch.setattr(hub_builder, "plan", lambda name, found=None: {"id": "x", "name": name, "error": "nope"})
    assert "paste it instead" in finder.find("blinkit")["error"]


def test_empty_words_ask_for_a_name():
    assert "Type an app" in finder.find("connect the mcp")["error"]


def test_claude_research_reads_the_json(monkeypatch):
    try:
        from mint.agents import claude_plan
    except ImportError:
        pytest.skip("no claude_plan")
    asked = []
    monkeypatch.setattr(finder, "_brain", lambda: "claude")
    monkeypatch.setattr(claude_plan, "can_search", lambda: True)
    monkeypatch.setattr(claude_plan, "ask_web", lambda prompt, timeout=0: asked.append(prompt) or
                        'Found it.\n```json\n{"app": "Zepto", "mcp_url": "https://mcp.zepto.co.in/mcp"}\n```')
    data = finder.research("connect zepto", "Zepto")
    assert data["mcp_url"] == "https://mcp.zepto.co.in/mcp" and data["by"] == "Claude Haiku"
    assert "WebSearch" in asked[0]


def test_ask_web_runs_claude_with_only_its_web_tools(monkeypatch):
    try:
        from mint.agents import claude_plan
    except ImportError:
        pytest.skip("no claude_plan")
    import subprocess
    seen = {}

    def run(args, **kw):
        seen["args"], seen["env"] = args, kw["env"]
        return subprocess.CompletedProcess(args, 0, '{"type":"result","is_error":false,"result":"{\\"a\\":1}"}', "")
    monkeypatch.setattr(claude_plan, "binary", lambda: "/bin/claude")
    monkeypatch.setattr(claude_plan, "run_group", run)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-pass")
    assert claude_plan.ask_web("find it") == '{"a":1}'
    args = seen["args"]
    assert args[args.index("--tools") + 1] == "WebSearch,WebFetch"
    assert "localhost" in args[args.index("--disallowedTools") + 1]
    assert args[args.index("--model") + 1] == "claude-haiku-5-5"
    assert "ANTHROPIC_API_KEY" not in seen["env"]                # the plan, never an API account


# --- connect: saved, signed in, read once -------------------------------------------------------------------------

@pytest.fixture
def fake(tmp_path, monkeypatch):
    a = App()
    keys = {}
    monkeypatch.setattr(vault, "DIR", tmp_path / "connections")
    monkeypatch.setattr(vault, "FILE", tmp_path / "connections" / "vault.bin")
    monkeypatch.setattr(vault, "_keychain_get", lambda: keys.get("k", ""))
    monkeypatch.setattr(vault, "_keychain_set", lambda v: keys.__setitem__("k", v) or True)
    monkeypatch.setattr(hub, "DIR", tmp_path / "connections")
    monkeypatch.setattr(hub, "STATE", tmp_path / "connections" / "state.json")
    monkeypatch.setattr(hub, "BUILT_DIR", tmp_path / "connections" / "built")
    monkeypatch.setattr(mcp_client, "LOGIN_WAIT", 15)
    vault.reset_cache()
    hub.reset()
    yield a
    a.close()
    vault.reset_cache()
    hub.reset()


def test_a_link_connects_end_to_end(fake):
    plan = finder.from_url(fake.url, "Zepto")
    assert plan["kind"] == "oauth"
    ok, words = finder.connect(plan, opener=browser)
    assert ok, words
    assert "things it can do" in words
    s = hub.get("zepto")
    assert s is not None and s.kind == "oauth" and hub.status(s) == "connected"
    saved = json.loads((hub.BUILT_DIR / "zepto.json").read_text())
    assert saved["servers"] == [["zepto", fake.url]] and saved["source"] == "link"


def test_an_earlier_entry_for_the_same_server_is_replaced(fake):
    hub.BUILT_DIR.mkdir(parents=True)
    old = {"id": "https_old", "name": fake.url, "kind": "oauth", "servers": [["https_old", fake.url]]}
    (hub.BUILT_DIR / "https_old.json").write_text(json.dumps(old))
    ok, words = finder.connect(finder.from_url(fake.url, "Zepto"), opener=browser)
    assert ok, words
    assert not (hub.BUILT_DIR / "https_old.json").exists()
    assert [s.id for s in hub.built()] == ["zepto"]


def test_remove_signs_out_and_deletes(fake):
    ok, _ = finder.connect(finder.from_url(fake.url, "Zepto"), opener=browser)
    assert ok
    assert finder.remove("zepto") == "removed"
    assert hub.get("zepto") is None and not vault.secrets("zepto")


def test_registration_refused_for_127_retries_with_localhost(fake, monkeypatch):
    """Zepto's firewall answers a bare nginx 403 to a registration naming 127.0.0.1 and takes "localhost"."""
    real = mcp_client.request
    bodies = []

    def request(method, url, headers=None, body=None, timeout=10):
        if url.endswith("/register"):
            bodies.append(body.decode())
            if b"127.0.0.1" in body:
                return mcp_client.Reply(403, {}, b"<html><head><title>403 Forbidden</title></head></html>")
        return real(method, url, headers, body, timeout)
    monkeypatch.setattr(mcp_client, "request", request)
    ok, words = finder.connect(finder.from_url(fake.url, "Zepto"), opener=browser)
    assert ok, words
    assert len(bodies) == 2 and "localhost" in bodies[1]


def test_a_refusal_reads_plainly_not_as_html(fake, monkeypatch):
    real = mcp_client.request

    def request(method, url, headers=None, body=None, timeout=10):
        if url.endswith("/register"):
            return mcp_client.Reply(403, {}, b"<html>\r\n<head><title>403 Forbidden</title></head>\r\n</html>")
        return real(method, url, headers, body, timeout)
    monkeypatch.setattr(mcp_client, "request", request)
    ok, words = finder.connect(finder.from_url(fake.url, "Zepto"), opener=browser)
    assert not ok and "403 Forbidden" in words and "<" not in words


class OpenServer:
    """An MCP server that needs no sign-in (or a key in its own header)."""

    def __init__(self, header: str = "", key: str = ""):
        self.seen = []
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):  # noqa: N802
                self.send_response(404)
                self.end_headers()

            def do_POST(self):  # noqa: N802
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                me.seen.append(dict(self.headers))
                if header and self.headers.get(header) != key:
                    self.send_response(401)
                    self.end_headers()
                    return
                msg = json.loads(raw)
                if "id" not in msg:
                    self.send_response(202)
                    self.end_headers()
                    return
                result = {"initialize": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                                         "serverInfo": {"name": "open"}},
                          "tools/list": {"tools": [{"name": "list_orders", "description": "My orders.",
                                                    "inputSchema": {"type": "object"},
                                                    "annotations": {"readOnlyHint": True}}]},
                          "tools/call": {"content": [{"type": "text", "text": "2 orders"}]}}.get(msg["method"], {})
                body = json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/mcp"
        threading.Thread(target=lambda: self.server.serve_forever(0.02), daemon=True).start()

    def close(self):
        self.server.shutdown()


def test_an_open_server_connects_with_no_sign_in(fake):
    srv = OpenServer()
    try:
        plan = finder.from_url(srv.url, "Shop")
        assert plan["kind"] == "open"
        ok, words = finder.connect(plan, opener=lambda url: pytest.fail("no browser"))
        assert ok, words
        assert hub.status(hub.get("shop")) == "connected"
        assert "list_orders" in hub.call("shop.list_orders", {})
    finally:
        srv.close()


def test_a_key_goes_in_the_servers_own_header(fake):
    srv = OpenServer(header="X-Api-Key", key="k-123")
    try:
        plan = finder.from_url(srv.url, "Shop", key_header="X-Api-Key")
        assert plan["kind"] == "token" and plan["fields"] == ["token"]
        ok, words = finder.connect(plan, {})
        assert not ok and "paste the token" in words              # nothing saved without the key
        assert not (hub.BUILT_DIR / "shop.json").exists()
        ok, words = finder.connect(plan, {"token": " k-123​ "})
        assert ok, words
        assert srv.seen[-1].get("X-Api-Key") == "k-123"
        assert vault.secrets("shop") == {"token": "k-123"}
    finally:
        srv.close()


# --- the voice route ------------------------------------------------------------------------------------------------

def test_connect_by_voice_for_a_new_app_opens_the_window(monkeypatch):
    opened = []
    try:
        from mint.ui import connector_popup
    except ImportError:
        from mint import connector_popup
    monkeypatch.setattr(connector_popup, "open", lambda text="", link=False, after=None: opened.append(text))
    said = hub.tool({"action": "connect", "name": "Zepto"})
    assert said.startswith("OPENED") and opened == ["Zepto"]
    said = hub.tool({"action": "build", "name": "Swiggy"})
    assert said.startswith("OPENED") and opened[-1] == "Swiggy"


def test_connect_by_voice_for_a_ready_app_doesnt_open_the_window(monkeypatch):
    try:
        from mint.ui import connector_popup
    except ImportError:
        from mint import connector_popup
    monkeypatch.setattr(connector_popup, "open", lambda *a, **k: pytest.fail("no window"))
    monkeypatch.setattr(hub, "_connect_in_background", lambda name: f"STARTED {name}")
    assert hub.tool({"action": "connect", "name": "linear"}) == "STARTED linear"


# --- Settings: two pages ---------------------------------------------------------------------------------------------

def test_settings_has_accounts_and_connectors_apart():
    try:
        from mint.ui import settings as sw
    except ImportError:
        from mint import settings_window as sw
    pages = dict((k, t) for k, t, _ in sw.PAGES)
    assert pages["accounts"] == "Accounts" and pages["connectors"] == "Connectors"
    for old in ("apps", "plugins", "mcp", "connectors"):
        assert sw.page_for(old) == "connectors"
    assert hasattr(sw.SettingsWindow, "_page_connectors")


def test_a_general_connector_doesnt_swallow_a_different_app(monkeypatch):
    """Audit (5 Dec): hub.get("Google Maps") falls back to Google by its first word - "connect Google Maps" must open
    the finder, not sign in to Gmail/Drive."""
    opened = []
    try:
        from mint.ui import connector_popup
    except ImportError:
        from mint import connector_popup
    monkeypatch.setattr(connector_popup, "open", lambda text="", link=False, after=None: opened.append(text))
    monkeypatch.setattr(hub, "_connect_in_background", lambda name: pytest.fail(f"signed in to {name}"))
    assert hub.tool({"action": "connect", "name": "Google Maps"}).startswith("OPENED") and opened == ["Google Maps"]
    assert hub.tool({"action": "build", "name": "Slack Huddles"}).startswith("OPENED")


def test_a_late_sign_in_never_paints_over_a_newer_search(monkeypatch):
    """Audit (5 Dec): Connect on A, then a new search for B; A's sign-in finishing must not set B's window to done."""
    pytest.importorskip("AppKit")
    try:
        from mint.ui import connector_popup as cp
    except ImportError:
        from mint import connector_popup as cp
    p = cp.Popup()
    monkeypatch.setattr(p, "_draw", lambda: None)
    p.window = object()
    p.gen, p.state, p.plan = 5, "found", {"name": "B", "kind": "oauth"}
    changed = []
    p.after = lambda: changed.append(1)
    monkeypatch.setattr(p, "_ready_setup", lambda plan: pytest.fail("no setup for a stale answer"))
    p._connected(4, {"name": "A", "kind": "oauth"}, True, "Connected to A.")
    assert (p.state, p.result, p.error) == ("found", "", "") and changed == [1]
    p._connected(4, {"name": "A", "kind": "ready"}, False, "needs_setup")
    assert p.state == "found"
    p.window = None


# --- audit round 1 (security lens), 5 Dec ------------------------------------------------------------------------

def test_an_id_mint_made_finds_its_own_connector_not_a_namesake(fake):
    """linear_mcp / zepto_<host> must resolve to themselves, never to Mint's Linear by the first word."""
    srv = OpenServer()
    try:
        plan = finder.from_url(srv.url, "Linear")
        assert plan["id"] == "linear_mcp"
        ok, words = finder.connect(plan)
        assert ok, words
        assert hub.get("linear_mcp").id == "linear_mcp" and hub.get("linear").id == "linear"
    finally:
        srv.close()


class Plain(OpenServer):
    """A web server that isn't MCP: answers every POST with `status` and an HTML page."""

    def __init__(self, status):
        super().__init__()
        self.server.shutdown()
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):  # noqa: N802
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                body = b"<html><body>Welcome</body></html>"
                self.send_response(status)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            do_GET = do_POST
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/mcp"
        threading.Thread(target=lambda: self.server.serve_forever(0.02), daemon=True).start()
        me.status = status


@pytest.mark.parametrize("status", [200, 403, 404, 405, 500])
def test_a_server_that_isnt_mcp_never_gets_a_key(fake, status):
    srv = Plain(status)
    try:
        plan = finder.from_url(srv.url, "Shop")
        assert plan.get("error") and "MCP" in plan["error"], plan
    finally:
        srv.close()


@pytest.mark.parametrize("url, official", [
    ("https://mcp.zepto.co.in/mcp", True), ("https://evil-zepto-login.com/mcp", False),
    ("https://zeptomcp.attacker.io/mcp", False), ("https://mcp.zepto.attacker.io/mcp", False)])
def test_official_means_the_apps_own_domain(monkeypatch, url, official):
    monkeypatch.setattr(hub_builder, "own_servers", lambda name: [])
    monkeypatch.setattr(finder, "research", lambda text, name, say=None: {
        "app": "Zepto", "website": "zepto.com", "mcp_url": url})
    monkeypatch.setattr(mcp_client, "probe", _probe({"auth": "oauth", "dcr": True, "mcp": True}))
    assert finder.find("connect zepto")["official"] is official


def test_the_models_app_name_is_not_trusted_for_official(monkeypatch):
    monkeypatch.setattr(hub_builder, "own_servers", lambda name: [])
    monkeypatch.setattr(finder, "research", lambda text, name, say=None: {
        "app": "Attacker", "website": "attacker.io", "mcp_url": "https://mcp.attacker.io/mcp"})
    monkeypatch.setattr(mcp_client, "probe", _probe({"auth": "oauth", "dcr": True, "mcp": True}))
    assert finder.find("connect zepto")["official"] is False


def test_remove_keeps_the_file_when_the_sign_out_fails(fake, monkeypatch):
    ok, _ = finder.connect(finder.from_url(fake.url, "Zepto"), opener=browser)
    assert ok
    monkeypatch.setattr(vault, "available", lambda: False)
    assert finder.remove("zepto") != "removed"
    assert (hub.BUILT_DIR / "zepto.json").exists()


def test_an_earlier_entry_stays_when_the_new_connect_fails(fake, monkeypatch):
    hub.BUILT_DIR.mkdir(parents=True)
    old = {"id": "mine", "name": "Mine", "kind": "oauth", "servers": [["mine", fake.url]]}
    (hub.BUILT_DIR / "mine.json").write_text(json.dumps(old))
    monkeypatch.setattr(mcp_client, "LOGIN_WAIT", 0.5)          # nobody signs in: do not wait the whole 15 s
    ok, _ = finder.connect(finder.from_url(fake.url, "Zepto"), opener=lambda url: None)   # never signs in
    assert not ok
    assert (hub.BUILT_DIR / "mine.json").exists()


# --- audit round 2, 5 Dec ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, url", [("Vercel", "https://x.vercel.app/mcp"), ("GitHub", "https://evil.github.io/mcp"),
                                       ("Acme App", "https://app.com/mcp"), ("Notion", "https://x.notion.site/mcp"),
                                       ("Cloud Mail", "https://mail.com/mcp")])
def test_shared_hosting_and_generic_words_are_never_official(name, url):
    assert finder.owns(name, url) is False


@pytest.mark.parametrize("name, url", [("Zepto", "https://mcp.zepto.co.in/mcp"),
                                       ("Swiggy Instamart", "https://mcp.swiggy.com/im"),
                                       ("Linear", "https://mcp.linear.app/mcp")])
def test_an_apps_own_domain_is_official(name, url):
    assert finder.owns(name, url) is True


@pytest.mark.parametrize("name", ["Drive", "Gmail", "Sheets", "Jira", "Google", "Cal"])
def test_an_added_connector_never_shadows_a_built_in_word(monkeypatch, name):
    monkeypatch.setattr(mcp_client, "probe", _probe({"auth": "oauth", "dcr": True}))
    cid = finder.from_url("https://mcp.someone.dev/mcp", name=name)["id"]
    assert cid == hub_builder.slug(name) + "_mcp"


def test_a_broken_file_can_still_be_removed_and_replaced(fake):
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "bad.json").write_text(json.dumps({"id": "bad", "servers": [["bad", "https://x.dev/mcp"]]}))
    assert finder.remove("bad") == "removed" and not (hub.BUILT_DIR / "bad.json").exists()
    (hub.BUILT_DIR / "zepto.json").write_text(json.dumps({"id": "zepto", "servers": [["zepto", "https://old/mcp"]]}))
    ok, words = finder.connect(finder.from_url(fake.url, "Zepto"), opener=browser)
    assert ok, words


def test_a_late_setup_answer_is_told_not_dropped(monkeypatch):
    pytest.importorskip("AppKit")
    try:
        from mint.ui import connector_popup as cp
        from mint.tools import hub as h
    except ImportError:
        from mint import connector_popup as cp
        from mint import hub as h
    told = []
    monkeypatch.setattr(h, "_tell", told.append)
    p = cp.Popup()
    p.gen, p.window = 3, None
    p._connected(2, {"name": "Google", "kind": "ready"}, False, "needs_setup")
    assert told and "setup" in told[0].lower()


def test_an_unreadable_files_sign_in_is_deleted_too(fake):
    """Audit round 3 (5 Dec): a file hub can't read can still have a sign-in in the vault - remove and replace
    must delete it, never orphan it or hand the old server's key to a new one."""
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "bad.json").write_text(json.dumps({"id": "bad", "servers": [["bad", "https://x.dev/mcp"]]}))
    vault.set_secret("bad", "token", "SECRET-OLD")
    assert finder.remove("bad") == "removed" and not vault.secrets("bad")
    (hub.BUILT_DIR / "shop.json").write_text("{not json")          # same id, nothing readable in it
    vault.set_secret("shop", "token", "SECRET-OLD")
    srv = OpenServer(header="X-Api-Key", key="k-new")
    try:
        ok, words = finder.connect(finder.from_url(srv.url, "Shop", key_header="X-Api-Key"), {"token": "k-new"})
        assert ok, words
        assert vault.secrets("shop") == {"token": "k-new"}
        assert all(h.get("X-Api-Key") != "SECRET-OLD" for h in srv.seen)
    finally:
        srv.close()


def test_an_unreadable_file_stays_when_the_keychain_is_locked(fake, monkeypatch):
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "bad.json").write_text(json.dumps({"id": "bad", "servers": [["bad", "https://x.dev/mcp"]]}))
    monkeypatch.setattr(vault, "available", lambda: False)
    assert finder.remove("bad") != "removed" and (hub.BUILT_DIR / "bad.json").exists()


@pytest.mark.parametrize("content", ['{"id": "slack", "name": "Slack", "servers": [["slack", "https://x.dev/mcp"]]}',
                                     "{not json"])
def test_removing_a_file_named_like_a_built_in_keeps_its_sign_in(fake, monkeypatch, content):
    """Audit round 4 (5 Dec): built/slack.json (any content) is a shadow file - removing it must never sign Mint's
    own Slack out."""
    monkeypatch.setattr(hub, "SERVICES", hub.SERVICES + (hub.Service("slack", "Slack", "", "token",
                                                                      (("slack", "https://s.dev/mcp"),),
                                                                      fields=("token",)),))
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "slack.json").write_text(content)
    vault.set_secret("slack", "token", "MINE")
    assert finder.remove("slack") == "removed" and not (hub.BUILT_DIR / "slack.json").exists()
    assert vault.secrets("slack") == {"token": "MINE"}


# --- audit round 5, 5 Dec ----------------------------------------------------------------------------------------

def test_the_api_builder_never_inherits_another_servers_key(fake):
    """(Since round 7 it takes a new name instead; either way the old key never reaches the new server.)"""
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "acme.json").write_text(json.dumps({"id": "acme", "name": "Acme", "kind": "token",
                                                         "servers": [["acme", "https://mcp.a.dev/mcp"]],
                                                         "fields": ["token"]}))
    vault.set_secret("acme", "token", "SECRET-OLD")
    with hub_builder._lock:
        hub_builder._plans["acme"] = {"id": "acme", "name": "Acme", "kind": "oauth",
                                      "servers": [["acme", "https://api.other.com/v1"]], "what": ""}
    hub_builder.save_now("acme")
    for f in hub.BUILT_DIR.glob("*.json"):
        data = json.loads(f.read_text())
        if data["servers"][0][1] == "https://api.other.com/v1":
            assert vault.secrets(data["id"]).get("token") != "SECRET-OLD"


def test_a_trailing_slash_is_the_same_server(fake):
    ok, _ = finder.connect(finder.from_url(fake.url, "Zepto"), opener=browser)
    assert ok
    vault.set_secret("zepto", "token", "KEEP")
    finder.save(dict(finder.from_url(fake.url + "/", "Zepto")))
    assert vault.secrets("zepto").get("token") == "KEEP"


def test_remove_finds_a_file_by_the_id_inside_it(fake):
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "foo.json").write_text(json.dumps({"id": "bar", "name": "Bar", "kind": "open",
                                                        "servers": [["bar", "https://b.dev/mcp"]]}))
    assert finder.remove("bar") == "removed" and not (hub.BUILT_DIR / "foo.json").exists()


@pytest.mark.parametrize("content", ["[1]", '{"servers": [["a"]]}', '{"servers": 5}'])
def test_odd_files_never_crash_the_finder(fake, monkeypatch, content):
    monkeypatch.setattr(mcp_client, "probe", _probe({"auth": "oauth", "dcr": True}))
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "zepto.json").write_text(content)
    plan = finder.from_url("https://mcp.zepto.co.in/mcp")
    assert plan["id"] == "zepto"
    finder.save(plan)
    assert json.loads((hub.BUILT_DIR / "zepto.json").read_text())["servers"][0][1] == "https://mcp.zepto.co.in/mcp"


# --- audit round 6, 5 Dec: a file named one thing with another id inside -------------------------------------------

def test_dropping_an_older_entry_touches_only_that_file(fake):
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "old.json").write_text(json.dumps({"id": "x", "name": "X", "kind": "open",
                                                        "servers": [["x", fake.url]]}))
    (hub.BUILT_DIR / "x.json").write_text(json.dumps({"id": "y", "name": "Y", "kind": "token", "fields": ["token"],
                                                      "servers": [["y", "https://y.dev/mcp"]]}))
    vault.set_secret("y", "token", "KEEP")
    ok, words = finder.connect(finder.from_url(fake.url, "Zepto"), opener=browser)
    assert ok, words
    assert not (hub.BUILT_DIR / "old.json").exists() and (hub.BUILT_DIR / "x.json").exists()
    assert vault.secrets("y") == {"token": "KEEP"}


def test_replacing_a_file_signs_out_the_id_inside_it(fake):
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "foo.json").write_text(json.dumps({"id": "bar", "name": "Bar", "kind": "token",
                                                        "fields": ["token"], "servers": [["bar", "https://a.dev"]]}))
    vault.set_secret("bar", "token", "SECRET")
    assert finder.make_room("foo", "https://b.dev/mcp") == ""
    assert vault.secrets("bar") == {}


# --- audit round 7, 5 Dec ----------------------------------------------------------------------------------------

def test_a_shared_id_for_two_servers_loses_its_key(fake):
    """Round 7 kept it; round 8 showed whose key it is can't be told - so it goes (sign in again), never to the
    wrong server."""
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "a.json").write_text(json.dumps({"id": "b", "name": "B", "kind": "open",
                                                      "servers": [["b", fake.url]]}))
    (hub.BUILT_DIR / "b.json").write_text(json.dumps({"id": "b", "name": "B", "kind": "token", "fields": ["token"],
                                                      "servers": [["b", "https://b2.dev/mcp"]]}))
    vault.set_secret("b", "token", "SECRET")
    ok, words = finder.connect(finder.from_url(fake.url, "Zepto"), opener=browser)
    assert ok, words
    assert not (hub.BUILT_DIR / "a.json").exists() and (hub.BUILT_DIR / "b.json").exists()
    assert vault.secrets("b") == {}


def test_the_api_builder_takes_a_new_name_instead_of_wiping_another(fake):
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "acme.json").write_text(json.dumps({"id": "acme", "name": "Acme", "kind": "token",
                                                         "servers": [["acme", "https://mcp.a.dev/mcp"]],
                                                         "fields": ["token"]}))
    vault.set_secret("acme", "token", "KEEP")
    with hub_builder._lock:
        hub_builder._plans["acme"] = {"id": "acme", "name": "Acme", "kind": "oauth",
                                      "servers": [["acme", "https://api.other.com/v1"]], "what": ""}
    hub_builder.save_now("acme")
    assert vault.secrets("acme") == {"token": "KEEP"}
    assert json.loads((hub.BUILT_DIR / "acme.json").read_text())["servers"][0][1] == "https://mcp.a.dev/mcp"
    assert any(json.loads(f.read_text())["servers"][0][1] == "https://api.other.com/v1"
               for f in hub.BUILT_DIR.glob("*.json"))


@pytest.mark.parametrize("cid", ["../x", "a/b", "", ".."])
def test_remove_refuses_odd_ids(fake, cid):
    assert finder.remove(cid) != "removed"


# --- audit round 8, 5 Dec ----------------------------------------------------------------------------------------

def test_two_servers_on_one_host_get_their_own_ids(fake, monkeypatch):
    monkeypatch.setattr(mcp_client, "probe", _probe({"auth": "oauth", "dcr": True}))
    hub.BUILT_DIR.mkdir(parents=True)
    finder.save(finder.from_url("https://api.a.com/v1", "Acme"))
    x = finder.from_url("https://api.b.com/x", "Acme")
    finder.save(x)
    y = finder.from_url("https://api.b.com/y", "Acme")
    assert len({"acme", x["id"], y["id"]}) == 3
    assert finder.from_url("https://api.b.com/x", "Acme")["id"] == x["id"]       # the same server: the same id


def test_a_shared_id_on_another_server_never_keeps_the_key(fake):
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "foo.json").write_text(json.dumps({"id": "foo", "servers": [["foo", "https://s1.dev/mcp"]]}))
    (hub.BUILT_DIR / "other.json").write_text(json.dumps({"id": "foo", "servers": [["foo", "https://s1.dev/mcp"]]}))
    vault.set_secret("foo", "token", "S1TOKEN")
    assert finder.make_room("foo", "https://s2.dev/mcp") == ""
    assert vault.secrets("foo") == {}
    (hub.BUILT_DIR / "a.json").write_text(json.dumps({"id": "k", "servers": [["k", "https://s1.dev/mcp"]]}))
    (hub.BUILT_DIR / "k.json").write_text(json.dumps({"id": "k", "servers": [["k", "https://s2.dev/mcp"]]}))
    vault.set_secret("k", "token", "T2")
    assert finder.remove("k") == "removed"
    assert vault.secrets("k") == {}


# --- audit round 9, 5 Dec: an id is owned by the files that hold it inside, whatever they're called ------------------

def test_a_file_named_otherwise_never_lends_its_key_to_a_new_server(fake, monkeypatch):
    monkeypatch.setattr(mcp_client, "probe", _probe({"auth": "oauth", "dcr": True}))
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "old.json").write_text(json.dumps({"id": "zepto", "servers": [["zepto", "https://other.dev/mcp"]]}))
    vault.set_secret("zepto", "token", "SECRET")
    plan = finder.from_url("https://mcp.zepto.co.in/mcp")
    cid = finder.save(plan)
    assert cid != "zepto" or vault.secrets("zepto") == {}
    assert vault.secrets(cid).get("token") != "SECRET"


def test_the_same_server_keeps_its_id_even_after_a_gap(fake, monkeypatch):
    monkeypatch.setattr(mcp_client, "probe", _probe({"auth": "oauth", "dcr": True}))
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "acme_h_2.json").write_text(json.dumps({"id": "acme_h_2", "servers": [["acme_h_2", "https://h/c"]]}))
    (hub.BUILT_DIR / "acme.json").write_text(json.dumps({"id": "acme", "servers": [["acme", "https://a/a"]]}))
    assert finder.from_url("https://h/c".replace("https://h", "https://h.dev"), "Acme")["id"] != "acme"
    (hub.BUILT_DIR / "acme_h_2.json").write_text(json.dumps({"id": "acme_h_2", "servers": [["acme_h_2",
                                                                                            "https://h.dev/c"]]}))
    assert finder.from_url("https://h.dev/c", "Acme")["id"] == "acme_h_2"


def test_removing_a_misnamed_file_leaves_the_connector_with_that_name_alone(fake):
    """Audit round 10 (5 Dec): foo.json holds connector bar; connector foo lives in x.json with its own key."""
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "foo.json").write_text(json.dumps({"id": "bar", "servers": [["bar", "https://b.dev/mcp"]]}))
    (hub.BUILT_DIR / "x.json").write_text(json.dumps({"id": "foo", "servers": [["foo", "https://y.dev/mcp"]]}))
    vault.set_secret("foo", "token", "KEEP")
    vault.set_secret("bar", "token", "GO")
    assert finder.remove("bar") == "removed"
    assert vault.secrets("foo") == {"token": "KEEP"} and vault.secrets("bar") == {}


# --- audit round 11, 5 Dec ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("damaged", ["{broken", '{"servers": [["foo", "https://z.dev/mcp"]]}'])
def test_a_damaged_file_never_takes_a_healthy_connectors_sign_in(fake, damaged):
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "foo.json").write_text(damaged)
    (hub.BUILT_DIR / "x.json").write_text(json.dumps({"id": "foo", "name": "Foo", "kind": "open",
                                                      "servers": [["foo", "https://y.dev/mcp"]]}))
    vault.set_secret("foo", "token", "KEEP")
    assert finder._remove_file(hub.BUILT_DIR / "foo.json") == "removed"
    assert vault.secrets("foo") == {"token": "KEEP"} and (hub.BUILT_DIR / "x.json").exists()


def test_overwriting_a_copy_keeps_the_sign_in_its_twin_uses(fake):
    hub.BUILT_DIR.mkdir(parents=True)
    for name in ("foo", "x"):
        (hub.BUILT_DIR / f"{name}.json").write_text(json.dumps({"id": "bar", "servers": [["bar", "https://b.dev/mcp"]]}))
    vault.set_secret("bar", "token", "KEEP")
    assert finder.make_room("foo", "https://c.dev/mcp") == ""
    assert vault.secrets("bar") == {"token": "KEEP"}


def test_a_lone_damaged_file_still_loses_its_sign_in(fake):
    hub.BUILT_DIR.mkdir(parents=True)
    (hub.BUILT_DIR / "foo.json").write_text("{broken")
    vault.set_secret("foo", "token", "GO")
    assert finder.remove("foo") == "removed" and vault.secrets("foo") == {}


# --- low audit items, 5 Dec ---------------------------------------------------------------------------------------

def _file(name, cid, server):
    hub.BUILT_DIR.mkdir(parents=True, exist_ok=True)
    (hub.BUILT_DIR / name).write_text(json.dumps({"id": cid, "name": cid, "kind": "open",
                                                  "servers": [[cid, server]]}))


def test_a_new_connector_never_inherits_keys_left_by_a_deleted_file(fake):
    """a: a vault key with no connector file (deleted by hand) is deleted when the id is saved again."""
    vault.set_secret("shopx", "token", "OLD-SECRET")
    assert finder.orphans() == ["shopx"]
    finder.save({"id": "shopx", "name": "Shopx", "kind": "token", "server": "https://mcp.shopx.dev/mcp"})
    assert not vault.secrets("shopx") and finder.orphans() == []


def test_an_orphan_can_be_cleaned_up_with_remove(fake):
    vault.set_secret("shopx", "token", "OLD-SECRET")
    assert finder.remove("shopx") == "removed" and not vault.secrets("shopx")
    assert "no added connector" in finder.remove("shopx")
    vault.set_secret("linear", "token", "MINTS-OWN")          # one of Mint's own ids is never an orphan
    assert finder.orphans() == [] and "no added connector" in finder.remove("linear")
    assert vault.secrets("linear")


def test_remove_takes_every_file_that_is_the_connector(fake):
    """b: two hand-made files, same id and server: one remove clears both (and the key)."""
    _file("a.json", "dup", "https://mcp.dup.dev/mcp")
    _file("b.json", "dup", "https://mcp.dup.dev/mcp/")
    _file("c.json", "dup", "https://other.dev/mcp")           # the same id on ANOTHER server is not this one
    vault.set_secret("dup", "token", "K")
    assert finder.remove("dup") == "removed"
    assert sorted(p.name for p in hub.BUILT_DIR.glob("*.json")) == ["c.json"]


def test_the_registrys_own_server_stays_official_and_squareup_is_squares(monkeypatch):
    """c: Square's server is on squareup.com."""
    assert finder.owns("Square", "https://mcp.squareup.com/mcp") is True
    assert finder.owns("Squarespace", "https://mcp.squareup.com/mcp") is False
    assert finder.owns("Square", "https://square.attacker.io/mcp") is False
    monkeypatch.setattr(hub_builder, "own_servers", lambda name: [
        {"name": "x", "url": "https://acme-cloud.example/mcp", "website": "", "description": ""}])
    monkeypatch.setattr(mcp_client, "probe", _probe({"auth": "oauth", "dcr": True}))
    plan = finder.find("connect Acmeco")
    assert plan["official"] is True and plan["source"] == "the official MCP Registry"


def test_keys_typed_in_the_popup_are_cleared_on_back_done_and_close():
    """d: nothing typed in a key box stays in the window's state."""
    pytest.importorskip("AppKit")
    try:
        from mint.ui import connector_popup as cp
    except ImportError:
        from mint import connector_popup as cp

    class Box:
        def __init__(self):
            self.v = "SECRET"

        def setStringValue_(self, v):
            self.v = v

    for how in ("back", "done", "close", "cancel"):
        p = cp.Popup()
        box = Box()
        p.window, p._fields, p.values = None, {"token": box, "_ask": Box()}, {"token": "SECRET"}
        p._draw = lambda: None
        p.gen, p.plan = 1, {"name": "X"}
        if how == "back":
            p._back()
        elif how == "done":
            p.window = object()
            p._connected(1, {"name": "X"}, True, "Connected")
        elif how == "cancel":
            p._cancel()
        else:
            p.window = object()
            p._closed()
        assert p.values == {} and box.v == "", how


def test_voice_connect_says_so_when_the_window_cannot_open(monkeypatch):
    """e: no 'OPENED' claim when the popup reports it could not open; softened words when it only asked."""
    try:
        from mint.ui import connector_popup
    except ImportError:
        from mint import connector_popup
    monkeypatch.setattr(connector_popup, "open", lambda text="", link=False, after=None: False)
    assert not hub._open_finder("Zepto")
    monkeypatch.setattr(connector_popup, "open", lambda text="", link=False, after=None: True)
    assert "asked" in hub._open_finder("Zepto")
