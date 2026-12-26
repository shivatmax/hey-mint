# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Audit fixes for real connectors (Dec 2026): a read-only hint never hides a change, "Connected" is re-checked,
sign-ins ask for fewer scopes, a built connector needs a real yes, rows say Connected only after a real check,
ask_apps keeps its deadline, and a connector Test has an overall time cap. No network: fakes only."""
import json
import sys
import time
import urllib.parse

import pytest

try:
    from mint.core import untrusted, vault
    from mint.tools import app_library, connector_agent, connector_guide, connector_maker, connectors, hub
    from mint.tools import hub_builder, mcp_client
    from mint.ui import data_view
except ImportError:
    from mint import (app_library, connector_agent, connector_guide, connector_maker, connectors, data_view, hub,
                      hub_builder, mcp_client, untrusted, vault)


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
    services = (hub.Service("fake", "Fake Tracker", "Issues.", "oauth", (("fake", "https://fake.test/mcp"),)),
                hub.Service("tok", "Tokened", "Repos.", "token", (("tok", "https://tok.test/mcp"),),
                            fields=("token",)))
    monkeypatch.setattr(hub, "SERVICES", services)
    vault.reset_cache()
    hub.reset()
    yield services
    vault.reset_cache()
    hub.reset()


# --- 1. a read-only hint never makes a change a read ----------------------------------------------------------------

@pytest.mark.parametrize("name", ["send_message", "slack_send_message", "delete_issue", "create_page", "updateIssue",
                                  "post_message", "archive_channel", "add_reaction", "invite_user",
                                  "search_and_replace"])
def test_a_change_name_wins_over_read_only_hint(name):
    tool = {"name": name, "annotations": {"readOnlyHint": True}}
    assert hub._read_only(tool, {"slack"}) is False


@pytest.mark.parametrize("name", ["list_issues", "search", "notion-search", "summarize_thread", "get_workspace"])
def test_read_only_hint_still_counts_for_reads(name):
    assert hub._read_only({"name": name, "annotations": {"readOnlyHint": True}}, {"notion"}) is True


def test_ask_apps_is_never_offered_a_change_with_a_read_only_hint(home, monkeypatch):
    s = home[0]
    tools = {"fake": [
        {"name": "list_issues", "read": True, "schema": {"type": "object"}, "description": "Issues",
         "notes": {"readOnlyHint": True}},
        {"name": "post_message", "read": True, "schema": {"type": "object"}, "description": "Post",
         "notes": {"readOnlyHint": True}},
        {"name": "send_email", "read": True, "schema": {"type": "object"}, "description": "Send",
         "notes": {"readOnlyHint": True}},
        {"name": "add_comment", "read": True, "schema": {"type": "object"}, "description": "Comment"}]}
    hub._update("fake", connected=True, tools=tools)
    schemas, _table = connector_agent.tools_for([s])
    assert [x["name"] for x in schemas] == ["fake__list_issues"]
    assert hub.find_tool("fake.post_message")["read"] is False


# --- 2. "Connected" is checked again -------------------------------------------------------------------------------

def test_a_connection_whose_sign_in_is_gone_needs_a_sign_in(home):
    fake, tok = home
    hub._update("fake", connected=True)
    hub._update("tok", connected=True)
    vault.slot("other").put({"x": 1})            # the vault is open, and holds nothing for these two
    assert hub.status(fake) == "needs_signin" and hub.status(tok) == "needs_signin"
    assert hub.connected() == [] and hub.prompt_line() == ""
    hub.reverify(live=False)
    assert hub.state("fake").get("signed_out") and hub.state("tok").get("signed_out")


def test_a_kept_sign_in_stays_connected(home):
    fake, tok = home
    hub._update("fake", connected=True)
    hub._update("tok", connected=True)
    vault.slot("fake").put({"tokens": {"access_token": "a", "refresh_token": "r"}})
    vault.set_secret("tok", "token", "t")
    hub.reverify(live=False)
    assert hub.status(fake) == "connected" and hub.status(tok) == "connected"


def test_status_never_opens_the_keychain(home, monkeypatch):
    """Building the prompt stays cheap: with the vault not read yet, status doesn't read it (no Keychain call)."""
    hub._update("fake", connected=True)
    vault.reset_cache()

    def no(*a):
        raise AssertionError("status must not ask the Keychain")
    monkeypatch.setattr(vault, "_keychain_get", no)
    assert hub.status(home[0]) == "connected"
    hub.prompt_line()


def test_a_locked_keychain_marks_it_failing_not_connected(home, monkeypatch):
    hub._update("fake", connected=True)
    vault.slot("fake").put({"tokens": {"access_token": "a"}})
    vault.reset_cache()

    def locked():
        raise vault.VaultError("locked")
    monkeypatch.setattr(vault, "_keychain_get", locked)
    hub.reverify(live=False)
    assert hub.status(home[0]) == "failing"


def test_live_recheck_has_a_time_budget(home, monkeypatch):
    hub._update("fake", connected=True)
    hub._update("tok", connected=True)
    vault.slot("fake").put({"tokens": {"access_token": "a"}})
    vault.set_secret("tok", "token", "t")
    tested = []

    def slow_test(cid):
        tested.append(cid)
        if cid == "tok":
            time.sleep(5)
        else:
            hub._update(cid, signed_out=True)     # the app refused the sign-in (revoked)
        return False, "x"
    monkeypatch.setattr(hub, "test", slow_test)
    started = time.monotonic()
    hub.reverify(live=True, budget=0.5)
    assert time.monotonic() - started < 2.5
    assert sorted(tested) == ["fake", "tok"]
    assert hub.status(home[0]) == "needs_signin"


def test_recheck_later_runs_at_most_once_in_a_while(home, monkeypatch):
    ran = []
    monkeypatch.setattr(hub, "reverify", lambda live=False, budget=0: ran.append(live))
    monkeypatch.setattr(hub, "_reverified", {"local": 0.0, "live": 0.0})
    assert hub.reverify_later(live=True, wait=True)
    assert not hub.reverify_later(live=True, wait=True)
    assert ran == [True]


# --- 3. sign-in scopes -------------------------------------------------------------------------------------------

def _scope_of_sign_in(monkeypatch, scopes_supported, scopes="", www=""):
    monkeypatch.setattr(mcp_client, "protected_resource", lambda url, hint="": {
        "authorization_servers": ["https://as.test"], "resource": url, "scopes_supported": scopes_supported})
    monkeypatch.setattr(mcp_client, "auth_server", lambda issuer: {
        "authorization_endpoint": "https://as.test/authorize", "token_endpoint": "https://as.test/token"})
    monkeypatch.setattr(mcp_client, "_challenge", lambda url: www, raising=False)
    opened = []
    auth = mcp_client.OAuth("https://app.test/mcp", {}, client={"client_id": "c"}, opener=opened.append,
                            scopes=scopes)
    with pytest.raises(mcp_client.McpError):
        auth.sign_in(wait=0.01)
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(opened[0]).query))
    return query.get("scope")


def test_sign_in_never_asks_for_every_listed_scope(monkeypatch):
    scope = _scope_of_sign_in(monkeypatch, ["read", "write", "admin", "issues:delete", "org:manage",
                                            "offline_access"])
    granted = set((scope or "").split())
    assert not granted & {"admin", "issues:delete", "org:manage"}


def test_sign_in_uses_the_servers_challenge_or_the_apps_own_scopes(monkeypatch):
    assert _scope_of_sign_in(monkeypatch, ["read", "admin"], www='Bearer scope="read"') == "read"
    assert _scope_of_sign_in(monkeypatch, ["read", "admin"], scopes="a b") == "a b"


# --- 4. a built connector is saved only after a real yes ------------------------------------------------------------

@pytest.fixture
def plan(home, monkeypatch):
    p = {"id": "tasky", "name": "Tasky", "kind": "oauth", "servers": [["tasky", "https://tasky.test/mcp"]],
         "how": "x", "asked": "connect tasky"}
    hub_builder._plans.clear()
    hub_builder._plans["tasky"] = p
    saved = []
    monkeypatch.setattr(hub_builder, "save_now", lambda pid: saved.append(pid) or "STARTED")
    yield saved
    hub_builder._plans.clear()


@pytest.mark.parametrize("request_words", ["", "connect tasky", "set it up", "connect it", "set up tasky"])
def test_save_needs_a_yes(plan, monkeypatch, request_words):
    monkeypatch.setattr(connector_maker, "_request", lambda: request_words)
    assert hub_builder.save("tasky").startswith("NOT YET") and plan == []


@pytest.mark.parametrize("request_words", ["yes", "yes set it up", "ok go ahead", "sure, save it",
                                           "please go ahead and connect it"])
def test_save_after_a_yes(plan, monkeypatch, request_words):
    monkeypatch.setattr(connector_maker, "_request", lambda: request_words)
    assert hub_builder.save("tasky") == "STARTED" and plan == ["tasky"]


def test_the_request_that_asked_for_the_plan_is_not_its_yes(plan, monkeypatch):
    hub_builder._plans["tasky"]["asked"] = "connect tasky and go ahead"
    monkeypatch.setattr(connector_maker, "_request", lambda: "connect tasky and go ahead")
    assert hub_builder.save("tasky").startswith("NOT YET") and plan == []


def test_save_refuses_when_the_request_cant_be_read(plan, monkeypatch):
    def broken():
        raise RuntimeError("no live session")
    monkeypatch.setattr(connector_maker, "_request", broken)
    assert hub_builder.save("tasky").startswith("NOT YET") and plan == []


# --- 5. rows say Connected only after a real check ------------------------------------------------------------------

darwin = pytest.mark.skipif(sys.platform != "darwin", reason="connectors read macOS apps")


def _installed(monkeypatch, schemes=("facetime",)):
    def app_for(bundles):
        b = bundles[0] if isinstance(bundles, (tuple, list)) else bundles
        return {"bundle_id": b, "name": "Some App", "path": f"/Applications/{b}.app", "schemes": list(schemes)}
    monkeypatch.setattr(connectors, "app_for", app_for)
    monkeypatch.setattr(connectors, "_verified", {})


@darwin
@pytest.mark.parametrize("cid", ["facetime", "podcasts", "maps"])
def test_installed_alone_is_not_connected(monkeypatch, cid):
    _installed(monkeypatch)
    s = connectors.BY_ID[cid].status()
    assert s["state"] == "installed" and s["detail"] == "Ready to open"
    assert connectors.STATES["installed"] == "Installed"


@darwin
def test_a_link_that_opens_the_app_is_a_real_check(monkeypatch):
    _installed(monkeypatch)
    monkeypatch.setattr(connectors, "_scheme_owner", lambda scheme: "/Applications/com.apple.FaceTime.app")
    assert connectors.BY_ID["facetime"].status(deep=True)["state"] == "connected"
    monkeypatch.setattr(connectors, "_scheme_owner", lambda scheme: "/Applications/Other.app")
    assert connectors.BY_ID["facetime"].status(deep=True)["state"] == "installed"


@darwin
def test_connect_checks_it_and_then_it_is_connected(monkeypatch):
    _installed(monkeypatch)
    monkeypatch.setattr(connectors, "_scheme_owner", lambda scheme: "/Applications/com.apple.FaceTime.app")
    c = connectors.BY_ID["facetime"]
    words = c.connect()
    assert "links open it" in words
    assert c.status()["state"] == "connected"


@darwin
def test_meetings_and_slack_are_not_connected_without_a_check(monkeypatch):
    monkeypatch.setattr(connectors, "app_for", lambda bundles: None)
    monkeypatch.setattr(connectors, "_verified", {})
    monkeypatch.setattr(connectors, "_mic_status", lambda: -1, raising=False)
    assert connectors.BY_ID["meetings"].status()["state"] != "connected"
    assert connectors.BY_ID["slack"].status()["state"] == "missing"
    monkeypatch.setattr(connectors, "_mic_status", lambda: 2)
    assert connectors.BY_ID["meetings"].status()["state"] == "setup"
    monkeypatch.setattr(connectors, "_mic_status", lambda: 3)        # macOS allows the microphone: a real check
    assert connectors.BY_ID["meetings"].status()["state"] == "connected"


@darwin
def test_a_connector_with_no_app_and_no_check_is_not_connected(monkeypatch):
    monkeypatch.setattr(connectors, "_verified", {})
    c = connectors.Connector("x", "X", "star", "Does x.")
    assert c.status()["state"] != "connected"


@darwin
def test_installed_rows_read_ready_to_open_in_the_library():
    g = app_library.groups(installed={"com.apple.FaceTime"},
                           states={"facetime": {"state": "installed", "detail": "Ready to open"}})
    row = next(r for r in g["on_mac"] if r["id"] == "facetime")
    assert row["state"] == "ready" and row["detail"] == "Ready to open"
    assert "facetime" not in [r["id"] for r in g["connected"]]


@darwin
def test_used_in_the_browser_is_not_connected():
    g = app_library.groups(installed={"com.hnc.Discord"}, mine={"discord": {"how": "browser"},
                                                                 "trello": {"how": "browser"}})
    assert not {"discord", "trello"} & {r["id"] for r in g["connected"]}
    rows = {r["id"]: r for k in ("browser", "on_mac", "suggested") for r in g[k]}
    assert rows["trello"]["detail"] == "In your browser" and rows["discord"]["detail"] == "In your browser"


# --- 6. ask_apps keeps its deadline ----------------------------------------------------------------------------------

def test_ask_apps_answers_with_what_came_back_by_the_deadline(home, monkeypatch):
    from mint.agents import providers
    s = home[0]
    tools = {"fake": [{"name": "list_issues", "read": True, "schema": {"type": "object"}, "description": "Issues"},
                      {"name": "get_workspace", "read": True, "schema": {"type": "object"}, "description": "W"}]}
    hub._update("fake", connected=True, tools=tools)
    monkeypatch.setattr(hub, "connected", lambda: [s])
    monkeypatch.setattr(connector_guide, "ensure", lambda cid: "")
    monkeypatch.setattr(data_view, "show", lambda v: True)

    class C:
        def call(self, name, args):
            if name == "list_issues":
                time.sleep(6)
            return mcp_client.CallResult(json.dumps({"name": name}), False, None)
    monkeypatch.setattr(hub, "client", lambda s, sub="": C())
    seen = []

    def fake_chat(agent, system, messages, tools, effort=None):
        seen.append([m.copy() for m in messages])
        if len(seen) == 1:
            return {"text": "", "tool_calls": [{"id": "1", "name": "fake__list_issues", "args": {}},
                                               {"id": "2", "name": "fake__get_workspace", "args": {}}],
                    "provider": "gemini", "model": "m"}
        return {"text": "# Partial\nThe workspace answered; issues didn't.", "tool_calls": []}
    monkeypatch.setattr(providers, "chat", fake_chat)
    started = time.monotonic()
    out = connector_agent.ask("what's in fake tracker", show=False, deadline=3.0)
    took = time.monotonic() - started
    assert took < 4.5, took
    assert "issues didn't" in out and out.startswith(f"<{untrusted.TAG}")
    tool_msgs = {m["name"]: m["content"] for m in seen[-1] if m["role"] == "tool"}
    assert "in time" in tool_msgs["fake__list_issues"] and "get_workspace" in tool_msgs["fake__get_workspace"]


# --- 7. a connector Test has an overall time cap ----------------------------------------------------------------------

def test_a_test_of_many_parts_runs_them_together_within_a_cap(home, monkeypatch):
    many = hub.Service("goog", "Goog", "Many parts.", "oauth",
                       tuple((p, f"https://{p}.test/mcp") for p in ("cal", "a", "b", "c", "d", "e")),
                       test=("cal", "list_calendars"))
    monkeypatch.setattr(hub, "SERVICES", (many,))
    monkeypatch.setattr(hub, "TEST_CAP", 1.5)

    class C:
        def __init__(self, part):
            self.part = part

        def tools(self, fresh=False):
            time.sleep(0.6 if self.part != "e" else 10)
            return [{"name": "list_calendars", "inputSchema": {"type": "object"}}]

        def call(self, name, args):
            return mcp_client.CallResult("ok", False, None)
    monkeypatch.setattr(hub, "client", lambda s, sub="": C(sub))
    monkeypatch.setattr(connector_guide, "ensure_later", lambda cid: None)
    started = time.monotonic()
    ok, words = hub.test("goog")
    took = time.monotonic() - started
    assert ok, words
    assert took < 2.5, took                       # six parts x 0.6 s one after another would be 3.6 s
    assert "e (" in words and "in time" in words  # the one that didn't answer is named, honestly


# --- audit round 2 ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["message_search", "email_search", "label_list", "order_history", "get_update_status"])
def test_a_hinted_read_with_a_noun_first_stays_a_read(name):
    assert hub._read_only({"name": name, "annotations": {"readOnlyHint": True}}) is True


@pytest.mark.parametrize("name", ["bulk_delete_issues", "get_issue_and_close", "fetch_then_post", "list_or_assign",
                                  "message_user"])
def test_a_hinted_tool_that_changes_things_is_not_a_read(name):
    assert hub._read_only({"name": name, "annotations": {"readOnlyHint": True}}) is False


def test_a_busy_sign_in_server_keeps_the_sign_in(monkeypatch):
    saved = {"tokens": {"access_token": "old", "refresh_token": "r", "expires_at": 1},
             "meta": {"token_endpoint": "https://auth.test/token"}, "client": {"client_id": "c"}}

    class Store:
        def get(self):
            return saved

        def put(self, value):
            saved.update(value)
    auth = mcp_client.OAuth("https://mcp.test/mcp", Store())
    monkeypatch.setattr(auth, "_token_request",
                        lambda *a, **k: mcp_client.Reply(503, {}, b"Service Unavailable"))
    with pytest.raises(mcp_client.McpError) as raised:
        auth.refresh()
    assert not isinstance(raised.value, mcp_client.AuthNeeded)
    assert saved["tokens"]["refresh_token"] == "r"                 # kept: a hiccup is not a sign-out
    monkeypatch.setattr(auth, "_token_request",
                        lambda *a, **k: mcp_client.Reply(400, {}, b'{"error": "invalid_grant"}'))
    assert auth.refresh() is False and saved["tokens"] == {}       # a dead refresh token is


def test_reads_started_after_a_slow_plan_still_get_time(home, monkeypatch):
    from mint.agents import providers
    s = home[0]
    tools = {"fake": [{"name": "list_issues", "read": True, "schema": {"type": "object"}, "description": "Issues"}]}
    hub._update("fake", connected=True, tools=tools)
    monkeypatch.setattr(hub, "connected", lambda: [s])
    monkeypatch.setattr(connector_guide, "ensure", lambda cid: "")
    monkeypatch.setattr(data_view, "show", lambda v: True)

    class C:
        def call(self, name, args):
            time.sleep(0.3)
            return mcp_client.CallResult(json.dumps({"issues": ["CF-1"]}), False, None)
    monkeypatch.setattr(hub, "client", lambda s, sub="": C())
    seen = []

    def fake_chat(agent, system, messages, tools, effort=None):
        seen.append([m.copy() for m in messages])
        if len(seen) == 1:
            time.sleep(5.0)                                         # planning ran late
            return {"text": "", "tool_calls": [{"id": "1", "name": "fake__list_issues", "args": {}}],
                    "provider": "gemini", "model": "m"}
        return {"text": "# Issues\nCF-1", "tool_calls": []}
    monkeypatch.setattr(providers, "chat", fake_chat)
    connector_agent.ask("what's in fake tracker", show=False, deadline=8.0)
    tool_msgs = {m["name"]: m["content"] for m in seen[-1] if m["role"] == "tool"}
    assert "CF-1" in tool_msgs["fake__list_issues"]


@pytest.mark.parametrize("status,body", [(503, b'{"error": "temporarily_unavailable"}'), (500, b'{"error": "server_error"}'),
                                         (429, b'{"error": "slow_down"}')])
def test_a_busy_server_with_an_error_code_keeps_the_sign_in(monkeypatch, status, body):
    saved = {"tokens": {"access_token": "old", "refresh_token": "r", "expires_at": 1},
             "meta": {"token_endpoint": "https://auth.test/token"}, "client": {"client_id": "c"}}

    class Store:
        def get(self):
            return saved

        def put(self, value):
            saved.update(value)
    auth = mcp_client.OAuth("https://mcp.test/mcp", Store())
    monkeypatch.setattr(auth, "_token_request", lambda *a, **k: mcp_client.Reply(status, {}, body))
    with pytest.raises(mcp_client.McpError) as raised:
        auth.refresh()
    assert not isinstance(raised.value, mcp_client.AuthNeeded) and saved["tokens"]["refresh_token"] == "r"


@pytest.mark.parametrize("status,body,dead", [(503, b'{"error": "invalid_grant"}', False), (403, b"<html>Blocked</html>", False),
                                              (404, b"", False), (400, b'{"error": "invalid_grant"}', True)])
def test_only_a_real_dead_sign_in_clears_the_tokens(monkeypatch, status, body, dead):
    saved = {"tokens": {"access_token": "old", "refresh_token": "r", "expires_at": 1},
             "meta": {"token_endpoint": "https://auth.test/token"}, "client": {"client_id": "c"}}

    class Store:
        def get(self):
            return saved

        def put(self, value):
            saved.update(value)
    auth = mcp_client.OAuth("https://mcp.test/mcp", Store())
    monkeypatch.setattr(auth, "_token_request", lambda *a, **k: mcp_client.Reply(status, {}, body))
    if dead:
        assert auth.refresh() is False and saved["tokens"] == {}
    else:
        with pytest.raises(mcp_client.McpError):
            auth.refresh()
        assert saved["tokens"]["refresh_token"] == "r"


def test_a_script_that_timed_out_is_unverified_not_failed(monkeypatch):
    from mint.tools import connector_maker, connectors, harness
    item = {"name": "Acme", "id": "acme", "actions": []}
    action = {"id": "add", "title": "Add a row", "changes": True, "params": [], "kind": "applescript"}
    monkeypatch.setattr(connectors, "custom", lambda cid: item)
    monkeypatch.setattr(connector_maker, "_match_action", lambda i, w: action)
    monkeypatch.setattr(connector_maker, "check_action", lambda a, t, compile_it: action)
    monkeypatch.setattr(connector_maker, "_target", lambda i: {})
    monkeypatch.setattr(connector_maker, "_allowed", lambda *a: "")
    monkeypatch.setattr(connector_maker, "_execute", lambda *a: (False, "it took more than 30 s"))
    assert connector_maker.run("acme", "add").startswith("UNVERIFIED")
    monkeypatch.setattr(harness, "_osascript", lambda script, timeout=20.0: (False, "timed out after 30s"))
    assert harness.run_applescript({"script": 'tell application "Notes" to count notes'}).startswith("UNVERIFIED")
