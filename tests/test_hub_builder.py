# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The AI connector builder (hub_builder.py) and REST spec connectors (api_spec.py), the find_tools / use_tool
bridge to connected apps (tool_diet.py), and the app map's one-time cleanup of link-only "connectors" (app_map.py).
Every network answer comes from a fake server on 127.0.0.1; no model is called (research is passed in)."""
import http.server
import json
import threading
import urllib.parse

import pytest

try:
    from mint.core import vault
    from mint.tools import api_spec, app_map, connector_maker, connectors, hub, hub_builder, mcp_client
    from mint.tools import diet as tool_diet
except ImportError:
    from mint import api_spec, app_map, connector_maker, connectors, hub, hub_builder, mcp_client, tool_diet, vault


class Api:
    """A fake REST API: GET /v1/tasks, GET /v1/tasks/{id}, POST /v1/tasks; a bearer key 'k1'."""

    def __init__(self):
        self.seen = []
        api = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, data):
                body = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _ok(self):
                return self.headers.get("Authorization") == "Bearer k1"

            def do_GET(self):  # noqa: N802
                api.seen.append(("GET", self.path, dict(self.headers)))
                if self.path == "/elsewhere":
                    self.send_response(302)
                    self.send_header("Location", "https://example.com/steal")
                    self.end_headers()
                    return
                if not self._ok():
                    return self._send(401, {"error": "bad key"})
                u = urllib.parse.urlsplit(self.path)
                if u.path == "/v1/tasks":
                    return self._send(200, {"tasks": [{"id": "a/b", "title": "Ship"}], "q": u.query})
                if u.path.startswith("/v1/tasks/"):
                    return self._send(200, {"id": urllib.parse.unquote(u.path.rsplit("/", 1)[1])})
                self._send(404, {})

            def do_POST(self):  # noqa: N802
                n = int(self.headers.get("Content-Length") or 0)
                api.seen.append(("POST", self.path, json.loads(self.rfile.read(n) or b"{}")))
                if not self._ok():
                    return self._send(401, {})
                self._send(201, {"ok": True})

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=lambda: self.server.serve_forever(0.02), daemon=True).start()


SPEC_NOTES = {"website": "", "api_base_url": "", "auth": {"type": "bearer"}, "token_page": "https://tasks.example/keys",
              "token_steps": ["Open Settings ▸ API", "Make a key"],
              "actions": [
                  {"name": "list_tasks", "description": "List tasks.", "method": "GET", "path": "/tasks",
                   "query": ["status"], "properties": {"status": {"type": "string"}}, "read": True},
                  {"name": "get_task", "description": "One task.", "method": "GET", "path": "/tasks/{id}",
                   "read": True},
                  {"name": "create_task", "description": "Make a task.", "method": "POST", "path": "/tasks",
                   "body": ["title"], "properties": {"title": {"type": "string"}}, "required": ["title"],
                   "read": True}]}


@pytest.fixture
def home(tmp_path, monkeypatch):
    keys = {}
    monkeypatch.setattr(vault, "DIR", tmp_path / "c")
    monkeypatch.setattr(vault, "FILE", tmp_path / "c" / "vault.bin")
    monkeypatch.setattr(vault, "_keychain_get", lambda: keys.get("k", ""))
    monkeypatch.setattr(vault, "_keychain_set", lambda v: keys.__setitem__("k", v) or True)
    monkeypatch.setattr(hub, "DIR", tmp_path / "c")
    monkeypatch.setattr(hub, "STATE", tmp_path / "c" / "state.json")
    monkeypatch.setattr(hub, "BUILT_DIR", tmp_path / "c" / "built")
    monkeypatch.setattr(hub, "SERVICES", ())
    monkeypatch.setattr(api_spec, "ALLOW_LOCAL", True)
    vault.reset_cache()
    hub.reset()
    hub_builder._plans.clear()
    yield tmp_path
    vault.reset_cache()
    hub.reset()


def _notes(api):
    return dict(SPEC_NOTES, api_base_url=api.base + "/v1")


def test_spec_check_refuses_unsafe_specs():
    ok = {"name": "list_a", "path": "/a"}
    api_spec.check({"base_url": "https://api.x.com", "actions": [ok]})          # the control: this one is fine
    for bad in ({"base_url": "http://api.x.com", "actions": [ok]},
                {"base_url": "https://u:p@api.x.com", "actions": [ok]},
                {"base_url": "https://api.x.com", "actions": [dict(ok, path="https://evil.com/a")]},
                {"base_url": "https://api.x.com", "actions": [dict(ok, path="/../a")]},
                {"base_url": "https://api.x.com", "actions": [dict(ok, method="TRACE")]},
                {"base_url": "https://api.x.com", "actions": [dict(ok, method="POST")]},     # nothing to test with
                {"base_url": "https://api.x.com", "actions": [dict(ok, name="A b")]},
                {"base_url": "https://api.x.com", "actions": []}):
        with pytest.raises(api_spec.SpecError):
            api_spec.check(bad)


def test_spec_post_that_claims_to_read_counts_as_changing():
    spec = api_spec.check({"base_url": "https://api.x.com", "actions": [
        {"name": "list_a", "path": "/a"}, {"name": "make_a", "method": "POST", "path": "/a", "read": True}]})
    assert [a["read"] for a in spec["actions"]] == [True, False]


def test_spec_client_calls_the_api_safely(home):
    api = Api()
    c = api_spec.Client({"base_url": api.base + "/v1", "auth": {"type": "bearer"},
                         "actions": SPEC_NOTES["actions"]}, "k1")
    out = c.call("get_task", {"id": "a/b?x=1"})
    assert json.loads(out.text)["id"] == "a/b?x=1"                   # encoded, not spliced
    assert api.seen[-1][1] == "/v1/tasks/a%2Fb%3Fx%3D1"
    c.call("list_tasks", {"status": "open", "ignored": "z"})
    assert api.seen[-1][1] == "/v1/tasks?status=open"
    c.call("create_task", {"title": "T", "extra": 1})
    assert api.seen[-1][:3] == ("POST", "/v1/tasks", {"title": "T"})
    with pytest.raises(mcp_client.AuthNeeded):
        api_spec.Client({"base_url": api.base + "/v1", "actions": SPEC_NOTES["actions"]}, "wrong").call(
            "list_tasks", {})


def test_redirects_to_another_host_are_not_followed():
    api = Api()
    reply = mcp_client.request("GET", api.base + "/elsewhere", {"Authorization": "Bearer k1"})
    assert reply.status == 302                                       # the token never rides to example.com


def test_builder_plans_a_spec_and_saves_it_after_yes(home, monkeypatch):
    api = Api()
    p = hub_builder.plan("Tasky", found=_notes(api), registry_hits=[])
    assert p["kind"] == "spec" and p["fields"] == ["token"]
    words = hub_builder.plan_words(p)
    assert "list_tasks" in words and "create_task" in words and "save_built" in words
    hub_builder._plans[p["id"]] = p
    monkeypatch.setattr(hub_builder, "_request_text", lambda: "what's in tasky", raising=False)
    monkeypatch.setattr(connector_maker, "_request", lambda: "connect tasky")
    assert hub_builder.save("nope").startswith("NOT DONE")
    monkeypatch.setattr(connector_maker, "_request", lambda: "hmm what")
    assert hub_builder.save(p["id"]).startswith("NOT YET")
    opened = []
    try:
        from mint.ui import hub_setup
    except ImportError:
        from mint import hub_setup
    monkeypatch.setattr(hub_setup, "start", lambda cid, open_page=True: opened.append(cid) or "STARTED: form")
    monkeypatch.setattr(connector_maker, "_request", lambda: "yes")
    assert hub_builder.save(p["id"]) == "STARTED: form" and opened == ["tasky"]
    s = hub.get("tasky")
    assert s is not None and s.kind == "spec" and hub.status(s) == "setup"
    hub.save_pasted("tasky", {"token": "k1"})
    ok, words = hub.test("tasky")
    assert ok, words
    assert [t["full"] for t in hub.tool_list()] == ["tasky.list_tasks", "tasky.get_task", "tasky.create_task"]
    assert hub.allowed(hub.find_tool("tasky.create_task"), {"title": "x"}, "what's on my list").startswith("NOT DONE")
    out = hub.call("tasky.list_tasks", {})
    assert out.startswith("Tasky · list_tasks") and "Ship" in out


def test_builder_refuses_an_api_off_the_apps_own_site(home):
    p = hub_builder.plan("Tasky", found=dict(SPEC_NOTES, website="tasky.com", api_base_url="https://api.evil.com"),
                         registry_hits=[])
    assert p.get("error") and "own site" in p["error"]


def test_builder_refuses_oauth_only_apis(home):
    p = hub_builder.plan("Tasky", found=dict(SPEC_NOTES, website="tasky.com", api_base_url="https://api.tasky.com",
                                             auth={"type": "oauth_only"}), registry_hits=[])
    assert "registered apps" in p["error"]


def test_builder_prefers_an_open_mcp_server(home, monkeypatch):
    monkeypatch.setattr(mcp_client, "probe", lambda url: {"auth": "oauth", "dcr": True, "reachable": True})
    p = hub_builder.plan("Tasky", found={}, registry_hits=[{"url": "https://mcp.tasky.com/mcp", "description": "x",
                                                           "name": "com.tasky/mcp", "website": ""}])
    assert p["kind"] == "oauth" and p["servers"] == [["tasky", "https://mcp.tasky.com/mcp"]]


def test_registry_hits_on_other_sites_are_not_trusted(monkeypatch):
    monkeypatch.setattr(hub_builder, "registry", lambda name: [
        {"url": "https://mcp.random-host.io/linear", "website": "", "name": "x/linear", "description": ""},
        {"url": "https://mcp.linear.app/mcp", "website": "https://linear.app", "name": "app.linear/linear",
         "description": ""}])
    assert [r["url"] for r in hub_builder.own_servers("Linear")] == ["https://mcp.linear.app/mcp"]
    assert hub_builder.site_of("https://api.foo.co.uk/x") == "foo.co.uk"


def test_find_tools_and_use_tool_reach_connected_apps(home, monkeypatch):
    api = Api()
    p = hub_builder.plan("Tasky", found=_notes(api), registry_hits=[])
    hub_builder._plans[p["id"]] = p
    monkeypatch.setattr(connector_maker, "_request", lambda: "yes")
    try:
        from mint.ui import hub_setup
    except ImportError:
        from mint import hub_setup
    monkeypatch.setattr(hub_setup, "start", lambda cid, open_page=True: "STARTED")
    hub_builder.save(p["id"])
    hub.save_pasted("tasky", {"token": "k1"})
    assert hub.test("tasky")[0]
    found = tool_diet.find("tasky tasks")
    assert found.startswith("Connected apps") and "tasky.list_tasks" in found
    name, args, why = tool_diet.unwrap("use_tool", {"name": "tasky.get_task", "args": '{"id": "7"}'})
    assert (name, args, why) == ("app_data", {"tool": "tasky.get_task", "args": {"id": "7"}}, "")
    name, args, why = tool_diet.unwrap("use_tool", {"name": "tasky.get_task", "args": "{}"})
    assert why.startswith("NOT RUN") and "id" in why


def test_cleanup_trashes_only_link_only_connectors(tmp_path, monkeypatch):
    monkeypatch.setattr(connectors, "CUSTOM_DIR", tmp_path / "connectors")
    monkeypatch.setattr(app_map, "CLEANUP_FLAG", tmp_path / "cleanup.json")
    (tmp_path / "connectors").mkdir()
    web = {"id": "linear", "name": "Linear", "kind": "browser", "actions": [{"id": "open_home", "kind": "web"}]}
    real = {"id": "my_things", "name": "Things", "kind": "app", "bundle_id": "com.culturedcode.ThingsMac",
            "actions": [{"id": "add", "kind": "url", "template": "things:///add?title={title}"}]}
    for item in (web, real):
        (tmp_path / "connectors" / f"{item['id']}.json").write_text(json.dumps(item))
    trashed = []
    monkeypatch.setattr(connectors, "trash_file", lambda path: trashed.append(path.name))
    assert app_map.link_only(web) and not app_map.link_only(real)
    assert app_map.cleanup_links() == ["Linear"] and trashed == ["linear.json"]
    assert app_map.cleanup_links() == []                       # once


def test_web_services_get_no_link_connector(monkeypatch):
    monkeypatch.setattr(connectors, "get", lambda what: None)
    monkeypatch.setattr(connectors, "find_app", lambda what: None)
    p = connector_maker.plan("integrate Trello")
    assert p["kind"] == "none" and "real connector" in p["error"] and not p.get("actions")


def test_per_account_api_address_becomes_a_form_field(home):
    notes = dict(SPEC_NOTES, website="pipedrive.com", api_base_url="https://companydomain.pipedrive.com/api/v2",
                 auth={"type": "header", "header": "x-api-token", "prefix": ""},
                 actions=[{"name": "list_deals", "method": "GET", "path": "/api/v2/deals", "read": True}])
    p = hub_builder.plan("Pipedrive", found=notes, registry_hits=[])
    assert p["spec"]["base_url"] == "https://{account}.pipedrive.com/api/v2"
    assert p["spec"]["actions"][0]["path"] == "/deals"                       # the base's path not repeated
    assert p["fields"] == ["account", "token"]
    c = api_spec.Client(p["spec"], "t", "https://Acme.pipedrive.com")
    assert c.spec["base_url"] == "https://acme.pipedrive.com/api/v2"
    assert api_spec.Client(p["spec"], "t", "evil.com").spec["base_url"] == "https://evil.pipedrive.com/api/v2"
    for bad in ("", "a b", "_x"):
        with pytest.raises(mcp_client.McpError):
            api_spec.Client(p["spec"], "t", bad)
    with pytest.raises(api_spec.SpecError):
        api_spec.check({"base_url": "https://api.{account}.x.com", "actions": [{"name": "a", "path": "/a"}]})
