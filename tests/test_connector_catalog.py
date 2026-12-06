# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Every connector Mint offers (4 Dec 2026 review): its sign-in settings, the read that checks it, and an honest
status. Tool shapes below are the servers' documented tool lists (Notion, Atlassian Rovo v2, Todoist, Sentry, Canva,
Trello, Cal.com, Airtable, Google Workspace, GitHub) - the check read must be one that needs no details."""
import pytest

try:
    from mint.core import vault
    from mint.tools import hub, mcp_client
except ImportError:
    from mint import hub, mcp_client, vault


@pytest.fixture
def box(tmp_path, monkeypatch):
    keys = {}
    monkeypatch.setattr(vault, "DIR", tmp_path / "c")
    monkeypatch.setattr(vault, "FILE", tmp_path / "c" / "vault.bin")
    monkeypatch.setattr(vault, "_keychain_get", lambda: keys.get("k", ""))
    monkeypatch.setattr(vault, "_keychain_set", lambda v: keys.__setitem__("k", v) or True)
    monkeypatch.setattr(hub, "DIR", tmp_path / "c")
    monkeypatch.setattr(hub, "STATE", tmp_path / "c" / "state.json")
    monkeypatch.setattr(hub, "BUILT_DIR", tmp_path / "c" / "built")
    vault.reset_cache()
    hub.reset()
    yield keys
    vault.reset_cache()
    hub.reset()


def _t(name, required=(), props=(), read=True):
    schema = {"type": "object", "properties": {p: {"type": "string"} for p in props}}
    if required:
        schema["required"] = list(required)
    return {"name": name, "inputSchema": schema, "annotations": {"readOnlyHint": read}}


# The documented tools (a subset each), in the server's own order.
TOOLS = {
    "notion": [_t("notion-search", props=("query",)), _t("notion-fetch", ("id",), ("id",)),
               _t("notion-create-pages", ("pages",), ("pages",), read=False), _t("notion-get-users"),
               _t("notion-get-teams"), _t("notion-get-self")],
    "atlassian": [_t("getAccessibleAtlassianResources"), _t("atlassianUserInfo"), _t("discover", props=("query",)),
                  _t("searchJiraIssuesUsingJql", ("cloudId", "jql"), ("cloudId", "jql")),
                  _t("getJiraIssue", ("cloudId", "issueIdOrKey"), ("cloudId", "issueIdOrKey"))],
    "todoist": [_t("find-tasks", props=("searchText",)), _t("search", ("query",), ("query",)),
                _t("get-overview", props=("projectId",)), _t("user-info"), _t("list-workspaces")],
    "sentry": [_t("search_events", ("organizationSlug",), ("organizationSlug",)), _t("whoami"),
               _t("find_organizations", props=("query",))],
    "canva": [_t("get-design", ("design_id",), ("design_id",)), _t("list-brand-kits"),
              _t("search-designs", props=("query", "user_intent"))],
    "trello": [_t("trelloSearch", ("query",), ("query",)), _t("trelloReadBoard", ("action",), ("action", "boardId")),
               _t("trelloReadMember", ("action",), ("action",))],
    "calcom": [_t("get_bookings", props=("status",)), _t("get_me"), _t("get_event_types")],
    "airtable": [_t("search_records", ("baseId",), ("baseId",)), _t("list_bases"), _t("list_workspaces")],
    "calendar": [_t("list_events", ("calendarId",), ("calendarId",)), _t("list_calendars", props=("pageSize",))],
    "github": [_t("search_issues", ("query",), ("query",)), _t("get_me"), _t("get_teams", props=("user",))],
    "linear": [_t("list_comments", props=("issueId", "projectId")), _t("get_workspace"), _t("list_teams")],
    "slack": [_t("slack_search_public", props=("query",)), _t("slack_read_user_profile", props=("user_id",))],
}
EXPECT = {"notion": "notion-get-self", "atlassian": "atlassianUserInfo", "todoist": "user-info",
          "sentry": "find_organizations", "canva": "search-designs", "trello": "trelloReadMember",
          "calcom": "get_me", "airtable": "list_bases", "google": "list_calendars", "github": "get_me",
          "linear": "get_workspace", "slack": "slack_read_user_profile"}


def test_every_built_in_connector_has_a_check_read_on_one_of_its_parts():
    for s in hub.SERVICES:
        assert s.test and len(s.test) >= 2 and s.test[1], f"{s.id} has no check read"
        assert s.test[0] in dict(s.servers), f"{s.id}: its check read is on a part it doesn't have"
        for _sub, url in s.servers:
            assert url.startswith("https://"), url


@pytest.mark.parametrize("cid", sorted(EXPECT))
def test_the_check_read_is_the_documented_one_that_needs_no_details(cid):
    s = hub.get(cid)
    sub = s.test[0]
    picks = hub._pick_tests(s, sub, TOOLS[sub])
    assert picks[0][0] == EXPECT[cid], picks


def test_trello_is_checked_with_the_arguments_its_read_needs():
    s = hub.get("trello")
    assert hub._pick_tests(s, "trello", TOOLS["trello"])[0] == ("trelloReadMember", {"action": "get_me"})
    hash(s)                                       # a Service stays hashable (no dict inside)


def test_google_is_not_checked_on_sheets_which_has_no_read_without_a_file():
    """Before: test=("sheets", "") picked a read that needs a spreadsheet id - Google could never connect."""
    s = hub.get("google")
    assert s.test[:2] == ("calendar", "list_calendars")
    sheets = [_t("get_spreadsheet", ("spreadsheetId",), ("spreadsheetId",)),
              _t("get_values", ("spreadsheetId", "range"), ("spreadsheetId", "range"))]
    assert hub._pick_tests(hub.Service("x", "X", "", "oauth", (("sheets", "https://x.test"),)), "sheets",
                           sheets) == []


def test_the_generic_pick_skips_the_apps_own_name_and_needy_reads():
    s = hub.Service("acme", "Acme", "", "oauth", (("acme", "https://x.test/mcp"),))
    tools = [_t("acme_search", props=("query",)), _t("acme_list_comments", props=("issueId",)),
             _t("acme_get_document", props=("documentId",)), _t("acme_list_projects", props=("limit",)),
             _t("acme-get-self")]
    names = [n for n, _ in hub._pick_tests(s, "acme", tools)]
    assert names[:2] == ["acme-get-self", "acme_list_projects"]
    assert names.index("acme_search") > names.index("acme_list_projects")
    assert names[-2:] == ["acme_get_document", "acme_list_comments"] or names.index("acme_list_comments") > 1


@pytest.mark.parametrize("name,read", [
    ("trelloReadBoard", True), ("trelloWriteCard", False), ("trelloSearch", True), ("notion-search", True),
    ("notion-create-pages", False), ("notion-get-self", True), ("slack_send_message", False),
    ("slack_read_channel", True), ("list_issues", True), ("create_issue", False), ("delete_issue", False),
    ("executeRead", False), ("user-info", False)])
def test_read_only_by_name_looks_past_the_apps_name(name, read):
    own = {"trello", "notion", "slack", "linear", "acme"}
    assert hub._read_only({"name": name}, own=own) is read


@pytest.mark.parametrize("name", ["reorder_list_items", "rename_list", "merge_list", "clear_search_history",
                                  "reset_search_index", "trigger_export", "revoke_list", "unarchive_list",
                                  "bulk_get_delete"])
def test_an_unknown_first_word_is_not_taken_for_the_apps_name(name):
    """Audit: only the app's own name is skipped - a write verb Mint doesn't know must not make a write a read."""
    assert hub._read_only({"name": name}) is False
    assert hub._read_only({"name": name}, own={"acme"}) is False
    t = hub._slim({"name": name})
    assert t["read"] is False
    assert hub.allowed(dict(t, full="acme." + name, app="Acme"), {}, request="what's on my list?").startswith(
        "NOT DONE")


@pytest.mark.parametrize("name", ["check_in", "check_out", "get_or_create_label", "find_and_replace",
                                  "show_and_delete", "linear_check_in", "list_and_archive", "fetch_and_send",
                                  "browse_and_buy", "search_and_replace"])
def test_a_name_with_a_change_in_it_is_not_a_read(name):
    """Audit round 2: the first word alone made these reads (no ask first; run as a connection check)."""
    assert hub._read_only({"name": name}, own={"linear"}) is False
    s = hub.get("linear")
    assert [n for n, _ in hub._pick_tests(s, "linear", [{"name": name}, _t("get_workspace")])] == ["get_workspace"]


@pytest.mark.parametrize("name,own", [("slack_search_public_and_private", {"slack"}),
                                      ("getPagesInConfluenceSpace", {"atlassian"}), ("list_docs_in_folder", {"docs"}),
                                      ("get_workflow_run", {"github"}), ("list_workflow_run_artifacts", {"github"})])
def test_real_reads_with_small_words_stay_reads(name, own):
    """Audit round 3: "and", "in", "run" inside a read's name hid it from ask_apps' reads."""
    assert hub._read_only({"name": name}, own=own) is True


@pytest.mark.parametrize("name", ["get_order", "get_schedule", "get_post", "read_post", "get_start_date",
                                  "list_new_issues", "get_new_messages", "get_sync_status", "get_close_date",
                                  "get_join_url", "get_charge", "get_follow_up", "get_import_status",
                                  "get_issue_and_comments", "search_messages_or_files"])
def test_nouns_that_look_like_verbs_keep_a_read_a_read(name):
    """Audit round 4: any change word anywhere hid ordinary reads (get_order, get_schedule)."""
    assert hub._read_only({"name": name}) is True


@pytest.mark.parametrize("name", ["get_and_run", "list_and_notify", "get_and_dispatch", "fetch_and_deploy",
                                  "find_and_email", "get_and_call", "query_and_invoke", "get_and_kill",
                                  "get_and_retry", "find_and_tag", "get_and_claim", "list_and", "get_then_post"])
def test_a_second_job_after_and_or_is_a_change_unless_it_is_a_read(name):
    assert hub._read_only({"name": name}) is False
    assert hub._pick_tests(hub.Service("x", "X", "", "oauth", (("x", "https://x.test"),)), "x",
                           [{"name": name}]) == []


def test_a_read_that_sends_is_never_a_check_read():
    s = hub.Service("acme", "Acme", "", "oauth", (("acme", "https://x.test/mcp"),))
    tools = [_t("get_message_to_email"), _t("list_teams")]
    assert [n for n, _ in hub._pick_tests(s, "acme", tools)] == ["list_teams"]


def test_a_write_is_never_a_check_read():
    s = hub.get("todoist")
    picks = [n for n, _ in hub._pick_tests(s, "todoist", [_t("user-info"), {"name": "reorder_list_items"}])]
    assert picks == ["user-info"]


def test_read_only_annotations_still_win():
    assert hub._read_only({"name": "notion-search", "annotations": {"readOnlyHint": False}}) is False
    assert hub._read_only({"name": "user-info", "annotations": {"readOnlyHint": True}}) is True


def test_read_flags_saved_by_an_older_mint_are_worked_out_again(box, monkeypatch):
    """Audit round 5: tool_list trusted the saved `read`; an older Mint saved get_or_create_label as a read."""
    s = _one_service(monkeypatch)
    hub._update("acme", connected=True, tools={"acme": [
        {"name": "get_or_create_label", "read": True, "risk": [], "schema": {}, "description": ""},
        {"name": "user-info", "read": True, "risk": [], "schema": {}, "description": ""},       # by its notes then
        {"name": "list_items", "read": True, "risk": [], "schema": {}, "description": "",
         "notes": {"readOnlyHint": False}},
        {"name": "user-info2", "read": False, "risk": [], "schema": {}, "description": "",
         "notes": {"readOnlyHint": True}}]})
    reads = {t["name"]: t["read"] for t in hub.tool_list()}
    assert reads == {"get_or_create_label": False, "user-info": True, "list_items": False, "user-info2": True}
    assert hub.saved_tools(s)["acme"][0]["read"] is False
    t = hub.find_tool("acme.get_or_create_label")
    assert hub.allowed(t, {}, request="what labels are there?").startswith("NOT DONE")


def test_the_tools_saved_keep_the_apps_own_notes(box, monkeypatch):
    _one_service(monkeypatch)
    monkeypatch.setattr(hub, "client", _Fake().client)
    hub.test("acme")
    saved = hub.state("acme")["tools"]["acme"]
    assert all(t["notes"] == {"readOnlyHint": True} for t in saved)


@pytest.mark.parametrize("name", ["find_replace", "search_replace", "get_set_flag", "list_update_all"])
def test_change_words_anywhere_make_a_change(name):
    assert hub._read_only({"name": name}) is False


# --- the sign-in settings ----------------------------------------------------------------------------------

def test_google_uses_a_web_client_with_a_fixed_redirect_it_lists():
    """Google's docs: Desktop clients only for flows without a redirect; a Web client matches the URI exactly."""
    s = hub.get("google")
    assert s.redirect_port == hub.GOOGLE_PORT and s.redirect_host == "localhost"
    assert hub.GOOGLE_REDIRECT == f"http://localhost:{hub.GOOGLE_PORT}/callback"
    assert any(hub.GOOGLE_REDIRECT in step for step in s.setup)
    assert not any("Desktop app" in step for step in s.setup)
    assert "clientType=web" in s.setup_url and "isAgent=true" in s.setup_url
    assert s.setup_url.startswith("https://console.cloud.google.com/")
    assert hub.to_copy(s) == (hub.GOOGLE_REDIRECT, "The redirect URI")
    assert hub.GOOGLE_PORT != hub.SLACK_PORT
    assert set(s.fields) == {"client_id", "client_secret"} and not s.send_resource


def test_slack_setup_copies_its_manifest_and_others_copy_nothing():
    assert hub.to_copy(hub.get("slack")) == (hub.SLACK_MANIFEST, "The app manifest")
    assert hub.to_copy(hub.get("linear")) == ("", "")
    assert hub.to_copy(hub.get("github")) == ("", "")


def test_google_scopes_are_ones_its_servers_list():
    listed = {  # each server's protected-resource scopes (probed 4 Dec 2026)
        "gmail.readonly", "gmail.compose", "drive.readonly", "drive.file", "documents", "spreadsheets",
        "calendar.calendarlist.readonly", "calendar.events", "tasks", "userinfo.profile"}
    asked = {s.removeprefix(hub.G) for s in hub.GOOGLE_SCOPES.split()}
    assert asked <= listed and "calendar.calendarlist.readonly" in asked     # the check read's scope


def test_github_steps_say_a_token_sees_one_owners_repositories():
    steps = " ".join(hub.get("github").setup)
    assert "Resource owner" in steps and "organization" in steps


def test_a_redirect_mismatch_hint_names_googles_own_page(box, monkeypatch):
    s = hub.get("google")
    vault.set_secret("google", "client_id", "123-abc.apps.googleusercontent.com")
    vault.set_secret("google", "client_secret", "GOCSPX-secret")

    class A:
        def connected(self):
            return False

        def sign_in(self, status=None):
            raise mcp_client.McpError("the sign-in wasn't finished in the browser (it timed out)")
    monkeypatch.setattr(hub, "_auth", lambda s, opener=None: A())
    words = hub.connect("google")
    assert words.startswith("FAILED") and hub.GOOGLE_REDIRECT in words and "Authorized redirect URIs" in words
    assert s.redirect_port


# --- an honest status --------------------------------------------------------------------------------------

class _Fake:
    def __init__(self, ok=True, parts_down=()):
        self.ok, self.parts_down, self.calls = ok, set(parts_down), []

    def client(self, s, sub=""):
        fake = self

        class C:
            def tools(self, fresh=False):
                if sub in fake.parts_down:
                    raise mcp_client.McpError(f"{sub} API is not enabled")
                return [_t("get_me"), _t("list_calendars")]

            def call(self, name, args):
                fake.calls.append((sub, name, args))
                return mcp_client.CallResult("{}" if fake.ok else "Error: invalid token", not fake.ok, None)
        return C()


def _one_service(monkeypatch):
    s = hub.Service(id="acme", name="Acme", what="", kind="oauth", servers=(("acme", "https://x.test/mcp"),),
                    test=("acme", "get_me"))
    monkeypatch.setattr(hub, "SERVICES", (s,))
    return s


def test_a_failing_check_is_never_shown_as_connected(box, monkeypatch):
    s = _one_service(monkeypatch)
    fake = _Fake()
    monkeypatch.setattr(hub, "client", fake.client)
    assert hub.test("acme")[0] and hub.status(s) == "connected"
    fake.ok = False
    ok, words = hub.test("acme")
    assert not ok and "invalid token" in words
    assert hub.status(s) == "failing"
    assert "last check didn't work" in hub.list_text()
    assert "didn't work" in hub.status_text("acme")
    assert s in hub.connected()                   # still offered for reads (a hiccup must not hide it)
    fake.ok = True
    assert hub.test("acme")[0] and hub.status(s) == "connected"


def test_a_real_read_that_works_clears_a_failed_check(box, monkeypatch):
    s = _one_service(monkeypatch)
    fake = _Fake()
    monkeypatch.setattr(hub, "client", fake.client)
    hub.test("acme")
    fake.ok = False
    hub.test("acme")
    assert hub.status(s) == "failing"
    fake.ok = True
    monkeypatch.setattr(hub, "allowed", lambda *a, **k: "")
    assert hub.call("acme.get_me", {}).startswith("Acme · get_me")
    assert hub.status(s) == "connected"


def test_a_check_that_fails_before_the_first_connect_stays_not_connected(box, monkeypatch):
    s = _one_service(monkeypatch)
    monkeypatch.setattr(hub, "client", _Fake(ok=False).client)
    assert not hub.test("acme")[0]
    assert hub.status(s) == "off"


def test_one_part_of_several_being_off_does_not_fail_the_connection(box, monkeypatch):
    s = hub.Service(id="goo", name="Goo", what="", kind="oauth",
                    servers=(("calendar", "https://c.test/mcp"), ("tasks", "https://t.test/mcp")),
                    test=("calendar", "list_calendars"))
    monkeypatch.setattr(hub, "SERVICES", (s,))
    monkeypatch.setattr(hub, "client", _Fake(parts_down={"tasks"}).client)
    ok, words = hub.test("goo")
    assert ok and "tasks" in words and "Not answering" in words
    assert set(hub.state("goo")["tools"]) == {"calendar"}


def test_the_part_with_the_check_read_being_off_fails(box, monkeypatch):
    s = hub.Service(id="goo", name="Goo", what="", kind="oauth",
                    servers=(("calendar", "https://c.test/mcp"), ("tasks", "https://t.test/mcp")),
                    test=("calendar", "list_calendars"))
    monkeypatch.setattr(hub, "SERVICES", (s,))
    monkeypatch.setattr(hub, "client", _Fake(parts_down={"calendar"}).client)
    ok, words = hub.test("goo")
    assert not ok and "calendar API is not enabled" in words


def test_reconnect_signs_in_again_even_with_a_kept_sign_in(box, monkeypatch):
    _one_service(monkeypatch)
    signed = []

    class A:
        def connected(self):
            return True

        def sign_in(self, status=None):
            signed.append(1)
    monkeypatch.setattr(hub, "_auth", lambda s, opener=None: A())
    monkeypatch.setattr(hub, "client", _Fake().client)
    hub.connect("acme")
    assert signed == []
    hub.connect("acme", again=True)
    assert signed == [1]


# --- Mac-side checks say "Didn't work" when they didn't ------------------------------------------------------

def test_mac_checks_without_access_start_with_didnt_work(monkeypatch):
    try:
        from mint.tools import connectors
    except ImportError:
        from mint import connectors
    monkeypatch.setattr(connectors, "privacy_status", lambda kind: 2)       # denied
    monkeypatch.setattr(connectors, "_calendar_sources", lambda: None)
    for cid in ("calendar", "reminders", "contacts"):
        c = connectors.BY_ID[cid]
        assert c.do_test(c).startswith("Didn't work"), cid
