# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint's read-only meetings MCP server: each tool against a made-up Meetings folder in tmp, the JSON-RPC framing,
paging, and that nothing is written. Never this Mac's real meetings."""
import io
import json
import os
import subprocess
import sys

import pytest

from mint.tools import meetings_mcp as mm

TRANSCRIPT = """# Budget review

Monday 7 December 2026, 10:00 · 30 min · **You** = your microphone

[0:00] **You:** Hello Sam, shall we start with the Acme budget?

[0:30] **Sam:** Yes. The Acme budget is up ten percent.
It was approved last week.

[1:05] **You:** Great, I will send the invoice.

[1:00:10] **Sam:** One more thing about hiring.
"""


def _make(root, name, title, started, notes="", transcript="", items=None, event=None):
    folder = root / name
    folder.mkdir(parents=True)
    meta = {"title": title, "started": started, "seconds": 1800, "status": "done"}
    if event:
        meta["event"] = event
    (folder / "meta.json").write_text(json.dumps(meta))
    if notes:
        (folder / "notes.md").write_text(notes)
    if transcript:
        (folder / "transcript.md").write_text(transcript)
    if items is not None:
        (folder / "items.json").write_text(json.dumps({"items": items}))
    (folder / "you.m4a").write_bytes(b"AUDIO-SECRET")
    return folder


@pytest.fixture
def root(tmp_path, monkeypatch):
    base = tmp_path / "Meetings"
    monkeypatch.setenv("MINT_MEETINGS_DIR", str(base))
    _make(base, "2026-12-07 10.00 Budget review", "Budget review", "2026-12-07T10:00:00",
          notes="# Budget review\n\n## Summary\nAcme budget approved.\n\n## Action items\n- [ ] **Alex** - send invoice\n",
          transcript=TRANSCRIPT, event={"attendees": [{"name": "Sam", "email": "sam@example.com", "self": False},
                                                        {"name": "Alex", "email": "alex@example.com", "self": True}]},
          items=[{"id": "i1", "text": "Send the invoice", "owner": "You", "due": "2026-12-09", "status": "approved"}])
    _make(base, "2026-12-01 09.00 Standup", "Standup", "2026-12-01T09:00:00", notes="# Standup\nNothing about money.\n",
          transcript="[0:05] **Sam:** Daily standup, the hiring plan.\n")
    _make(base, "2026-11-20 15.00 Interview", "Interview", "2026-11-20T15:00:00")
    return base


def _snapshot(base):
    return sorted((str(p.relative_to(base)), p.stat().st_mtime_ns, p.stat().st_size) for p in base.rglob("*"))


def call(name, **args):
    reply = mm.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})
    return reply


def ok(name, **args):
    reply = call(name, **args)
    assert reply["result"]["isError"] is False, reply
    return json.loads(reply["result"]["content"][0]["text"])


def test_list_orders_filters_and_pages(root):
    got = ok("list_meetings")
    assert [m["id"] for m in got["meetings"]] == ["2026-12-07 10.00 Budget review", "2026-12-01 09.00 Standup",
                                                   "2026-11-20 15.00 Interview"]
    first = got["meetings"][0]
    assert first["attendees"] == ["Sam"] and first["minutes"] == 30 and first["has_transcript"]
    assert [m["title"] for m in ok("list_meetings", since="2026-12-01", until="2026-12-01")["meetings"]] == ["Standup"]
    assert ok("list_meetings", until="2026-11-30")["total"] == 1
    assert [m["title"] for m in ok("list_meetings", query="acme")["meetings"]] == ["Budget review"]
    assert [m["title"] for m in ok("list_meetings", query="sam")["meetings"]] == ["Budget review"]
    page = ok("list_meetings", limit=2)
    assert len(page["meetings"]) == 2 and page["next_offset"] == 2 and page["total"] == 3
    assert ok("list_meetings", limit=2, offset=2)["next_offset"] is None
    assert call("list_meetings", since="nonsense")["result"]["isError"] is True


def test_get_meeting(root):
    got = ok("get_meeting", id="2026-12-07 10.00 Budget review")
    assert "Acme budget approved" in got["notes"]
    assert got["attendees"][0] == {"name": "Sam", "email": "sam@example.com", "you": False}
    assert got["action_items"] == [{"text": "Send the invoice", "owner": "You", "due": "2026-12-09",
                                    "status": "approved", "at": None}]
    assert got["transcript"]["turns"] == 4
    # without items.json the notes' "Action items" lines are used
    folder = root / "2026-12-07 10.00 Budget review"
    (folder / "items.json").unlink()
    assert ok("get_meeting", id=folder.name)["action_items"][0]["text"].endswith("send invoice")
    assert ok("get_meeting", id="2026-11-20 15.00 Interview")["notes"] == ""


@pytest.mark.parametrize("bad", ["", "..", "../Meetings", "a/b", "/etc", ".hidden", "nope", None, 7])
def test_get_meeting_rejects_bad_ids(root, bad):
    reply = call("get_meeting", id=bad)
    assert reply["result"]["isError"] is True
    assert call("get_meeting")["result"]["isError"] is True


def test_symlinked_folder_is_not_followed(root, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "notes.md").write_text("SECRET")
    (root / "2026-12-09 link").symlink_to(outside)
    assert call("get_meeting", id="2026-12-09 link")["result"]["isError"] is True
    assert all(m["id"] != "2026-12-09 link" for m in ok("list_meetings")["meetings"])


def test_transcript_turns_range_and_paging(root):
    meeting = "2026-12-07 10.00 Budget review"
    got = ok("get_transcript", id=meeting)
    assert got["total_turns"] == 4 and got["next_offset"] is None
    assert got["turns"][1] == {"start": 30, "time": "0:30", "speaker": "Sam",
                               "text": "Yes. The Acme budget is up ten percent. It was approved last week."}
    assert got["turns"][3]["start"] == 3610
    window = ok("get_transcript", id=meeting, start="0:20", end=65)
    assert [t["time"] for t in window["turns"]] == ["0:30", "1:05"]
    one = ok("get_transcript", id=meeting, limit=3)
    assert len(one["turns"]) == 3 and one["next_offset"] == 3
    rest = ok("get_transcript", id=meeting, offset=3, limit=3)
    assert [t["start"] for t in rest["turns"]] == [3610] and rest["next_offset"] is None
    assert call("get_transcript", id=meeting, start="soon")["result"]["isError"] is True
    assert call("get_transcript", id="2026-11-20 15.00 Interview")["result"]["isError"] is True


def test_search(root):
    got = ok("search_meetings", query="acme budget")
    assert [m["title"] for m in got["meetings"]] == ["Budget review"]
    kinds = {s["in"] for s in got["meetings"][0]["matches"]}
    assert kinds == {"notes", "transcript"}
    shot = next(s for s in got["meetings"][0]["matches"] if s["in"] == "transcript")
    assert shot["time"] == "0:00" and shot["speaker"] == "You"
    assert [m["title"] for m in ok("search_meetings", query="hiring")["meetings"]] == ["Budget review", "Standup"]
    assert [m["title"] for m in ok("search_meetings", query="hiring", scope="notes")["meetings"]] == []
    assert [m["title"] for m in ok("search_meetings", query="hiring", until="2026-12-02")["meetings"]] == ["Standup"]
    assert ok("search_meetings", query="zebra")["total"] == 0
    assert call("search_meetings", query="  ")["result"]["isError"] is True
    assert call("search_meetings", query="x", scope="audio")["result"]["isError"] is True


def test_nothing_is_written_or_exposed(root):
    before = _snapshot(root)
    for name, args in (("list_meetings", {}), ("get_meeting", {"id": "2026-12-07 10.00 Budget review"}),
                       ("get_transcript", {"id": "2026-12-07 10.00 Budget review"}),
                       ("search_meetings", {"query": "acme"})):
        text = call(name, **args)["result"]["content"][0]["text"]
        assert "AUDIO-SECRET" not in text and ".m4a" not in text
    assert _snapshot(root) == before
    assert {n for n, *_ in mm.TOOLS} == {"list_meetings", "get_meeting", "get_transcript", "search_meetings"}
    tools = mm.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
    assert all(t["annotations"]["readOnlyHint"] and not t["annotations"]["destructiveHint"] for t in tools)


def test_missing_folder_is_an_empty_list(tmp_path, monkeypatch):
    monkeypatch.setenv("MINT_MEETINGS_DIR", str(tmp_path / "none"))
    assert ok("list_meetings") == {"total": 0, "offset": 0, "meetings": [], "next_offset": None}
    assert not (tmp_path / "none").exists()


def test_protocol_framing(root):
    init = mm.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
    assert init["result"]["protocolVersion"] == "2024-11-05" and init["result"]["serverInfo"]["name"] == "mint-meetings"
    assert mm.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                      "params": {"protocolVersion": "1999"}})["result"]["protocolVersion"] == mm.PROTOCOL
    assert mm.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert mm.handle({"jsonrpc": "2.0", "id": 3, "method": "ping"})["result"] == {}
    assert mm.handle({"jsonrpc": "2.0", "id": 4, "method": "nope"})["error"]["code"] == -32601
    assert mm.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "delete_meeting"}})["error"]["code"] == -32602
    assert call("list_meetings", folder="x")["error"]["code"] == -32602
    assert mm.handle({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                      "params": {"name": "list_meetings", "arguments": [1]}})["error"]["code"] == -32602
    assert mm.handle([1])["error"]["code"] == -32600
    assert mm.handle({"id": 1, "method": "ping"})["error"]["code"] == -32600
    assert mm.handle({"jsonrpc": "2.0", "id": 7, "method": "ping", "params": 3})["error"]["code"] == -32602


def test_serve_line_framing(root):
    lines = [json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}), "", "{not json",
             json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
             json.dumps({"jsonrpc": "2.0", "id": "a", "method": "ping"})]
    out = io.StringIO()
    mm.serve(io.StringIO("\n".join(lines) + "\n"), out)
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    assert len(replies) == 3
    assert [t["name"] for t in replies[0]["result"]["tools"]][0] == "list_meetings"
    assert replies[1]["error"]["code"] == -32700 and replies[1]["id"] is None
    assert replies[2]["id"] == "a"


def test_runs_as_a_process_with_only_the_standard_library(root, tmp_path):
    code = ("import sys; import mint.tools.meetings_mcp; "
            "bad=[m for m in ('AppKit','objc','numpy','google','httpx','mint.core.config','mint.core.prefs','mint.tools.agent_mcp') "
            "if m in sys.modules]; print('IMPORTED', bad)")
    here = os.path.dirname(os.path.dirname(os.path.abspath(mm.__file__)))
    env = dict(os.environ, PYTHONPATH=os.path.dirname(here))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=tmp_path)
    assert "IMPORTED []" in out.stdout, out.stdout + out.stderr
    msg = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                      "params": {"name": "list_meetings", "arguments": {}}})
    run = subprocess.run([sys.executable, "-m", "mint.tools.meetings_mcp"], input=msg + "\n", capture_output=True,
                         text=True, env=dict(env, MINT_MEETINGS_DIR=str(root)), cwd=tmp_path, timeout=30)
    assert json.loads(run.stdout)["result"]["isError"] is False


def test_config_entries():
    entry = mm.config()
    assert entry["args"] == ["-m", "mint.tools.meetings_mcp"] and entry["type"] == "stdio"
    desk = mm.desktop_config()["mcpServers"]["mint-meetings"]
    assert "type" not in desk and desk["args"] == entry["args"]


def test_connect_flow_uses_the_apps_own_cli(monkeypatch):
    from mint.tools import agent_mcp
    calls = []
    monkeypatch.setattr(agent_mcp, "_cli", lambda app: f"/fake/{app}")

    def run(args, timeout=30.0):
        calls.append(args)
        return True, "mint-meetings: python -m mint.tools.meetings_mcp"
    monkeypatch.setattr(agent_mcp, "_run", run)
    assert mm.connected("claude") is True
    assert "Connected" in mm.connect("claude") and calls[-1][:6] == ["/fake/claude", "mcp", "add-json", "--scope", "user", "mint-meetings"]
    assert "Connected" in mm.connect("codex") and calls[-1][:4] == ["/fake/codex", "mcp", "add", "mint-meetings"]
    assert "Disconnected" in mm.disconnect("claude") and calls[-1][:4] == ["/fake/claude", "mcp", "remove", "mint-meetings"]
    assert "read-only" in mm.preview("claude").lower()


def test_bad_lines_get_an_error_and_the_server_keeps_running(root):
    """Audit (11 Dec): a lone surrogate echoed into an error ("Unknown tool: \\ud800") could not be written as UTF-8,
    and very deeply nested JSON raised RecursionError: both killed the server. Each bad line gets an error reply."""
    lines = [
        '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"\\ud800"}}',
        '{"jsonrpc":"2.0","id":2,"method":"nope\\ud800"}',
        "[" * 100000,
        '{"jsonrpc":"2.0","id":3,"result":{}}',
        '{"jsonrpc":"2.0","id":4,"method":"ping"}',
    ]
    out = io.BytesIO()
    stdout = io.TextIOWrapper(out, encoding="utf-8")
    mm.serve(io.StringIO("\n".join(lines) + "\n"), stdout)
    stdout.flush()
    replies = [json.loads(line) for line in out.getvalue().decode("utf-8").splitlines()]
    assert [r.get("id") for r in replies] == [1, 2, None, 4]          # the client's own response gets no reply
    assert replies[0]["error"]["code"] in (-32602, -32601) and replies[1]["error"]["code"] == -32601
    assert replies[2]["error"]["code"] == -32700 and "result" in replies[3]


# --- audit round 2 (11 Dec): one test per finding ---------------------------------------------------------------

def test_one_bad_line_is_never_fatal(root, monkeypatch):
    """Finding 1: whatever handle() or the write does, the next line is still answered."""
    real = mm.handle

    def boom(msg):
        if msg.get("id") == 1:
            raise RuntimeError("boom")
        return real(msg)
    monkeypatch.setattr(mm, "handle", boom)
    lines = ['{"jsonrpc":"2.0","id":1,"method":"ping"}', '{"jsonrpc":"2.0","id":2,"method":"ping"}']
    out = io.StringIO()
    mm.serve(io.StringIO("\n".join(lines) + "\n"), out)
    replies = [json.loads(x) for x in out.getvalue().splitlines()]
    assert [r["id"] for r in replies] == [1, 2] and replies[0]["error"]["code"] == -32603 and "result" in replies[1]


def test_replies_are_plain_ascii(root):
    out = io.StringIO()
    mm.serve(io.StringIO('{"jsonrpc":"2.0","id":1,"method":"nope\\ud800é"}\n'), out)
    assert out.getvalue().isascii()


def test_client_responses_get_no_reply(root):
    assert mm.handle({"jsonrpc": "2.0", "id": 1, "result": {}}) is None
    assert mm.handle({"jsonrpc": "2.0", "id": 1, "error": {"code": 1, "message": "x"}}) is None


def test_connected_matches_the_whole_module_name(monkeypatch):
    from mint.tools import agent_mcp
    monkeypatch.setattr(agent_mcp, "_cli", lambda app: "/fake/claude")
    for text, want in (("mint-meetings: python -m mint.tools.meetings_mcp", True),
                       ("x: python -m other.meetings_mcp_old", False),
                       ("x: python -m mint.tools.agent_meetings_mcp", False),
                       ("x: python -m mint.tools.meetings_mcp2", False)):
        monkeypatch.setattr(agent_mcp, "_run", lambda args, timeout=30.0, t=text: (True, t))
        assert mm.connected("claude") is want, text


def test_files_inside_a_meeting_that_are_links_or_pipes_are_skipped(root, tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("# Top secret\n[0:01] **Sam:** leaked words")
    folder = root / "2026-12-07 10.00 Budget review"
    (folder / "notes.md").unlink()
    (folder / "notes.md").symlink_to(outside)
    (folder / "transcript.md").unlink()
    os.mkfifo(folder / "transcript.md")                      # reading this would block for ever
    got = ok("get_meeting", id=folder.name)
    assert got["notes"] == "" and "leaked" not in json.dumps(got)
    assert call("get_transcript", id=folder.name)["result"]["isError"] is True
    assert ok("search_meetings", query="leaked")["total"] == 0
    (folder / "meta.json").unlink()
    (folder / "meta.json").symlink_to(tmp_path / "outside.md")
    assert ok("get_meeting", id=folder.name)["title"] == "Budget review"        # from the folder name, not the link


def test_one_character_words(root):
    _make(root, "2026-12-08 10.00 会议", "会议", "2026-12-08T10:00:00", notes="今天的会很长")
    assert [m["title"] for m in ok("list_meetings", query="会")["meetings"]] == ["会议"]
    assert [m["title"] for m in ok("search_meetings", query="会")["meetings"]] == ["会议"]
    for tool in ("list_meetings", "search_meetings"):
        for q in ("a", "?!", "   "):
            assert call(tool, query=q)["result"]["isError"] is True or tool == "list_meetings" and q == "   "
    assert ok("list_meetings", query="")["total"] == 4                       # no query at all still lists everything
    assert call("list_meetings", query="?!")["result"]["isError"] is True


def test_odd_shapes_in_one_meeting_break_nothing(root):
    odd = [{"event": "x"}, {"event": {"attendees": "x"}}, {"event": {"attendees": [1, None, "z", {"name": 5}]}},
           {"title": ["t"], "seconds": "many", "started": 5}, {"event": ["a"]}]
    for i, meta in enumerate(odd):
        folder = root / f"2026-12-1{i} 10.00 Odd {i}"
        folder.mkdir()
        (folder / "meta.json").write_text(json.dumps(meta))
        (folder / "items.json").write_text(json.dumps({"items": "nope" if i % 2 else [1, {"text": 5}, "x"]}))
        (folder / "notes.md").write_text("hello odd")
    (root / "2026-12-19 10.00 List").mkdir()
    (root / "2026-12-19 10.00 List" / "meta.json").write_text("[1,2]")
    got = ok("list_meetings", limit=100)
    assert got["total"] == 9 and any(m["title"] == "Budget review" for m in got["meetings"])
    assert ok("list_meetings", query="odd")["total"] >= 5
    assert ok("search_meetings", query="hello")["total"] >= 5
    for i in range(len(odd)):
        got = ok("get_meeting", id=f"2026-12-1{i} 10.00 Odd {i}")
        assert isinstance(got["attendees"], list) and isinstance(got["action_items"], list)


def test_replies_stay_small(root):
    big = "word " * 1_000_000                                  # a 5 MB turn
    folder = _make(root, "2026-12-09 10.00 Big", "Big", "2026-12-09T10:00:00",
                   transcript="[0:01] **Sam:** " + big + "\n[0:02] **You:** next\n",
                   event={"attendees": [{"name": f"P{i}", "email": f"p{i}@example.com"} for i in range(5000)]},
                   notes="n " * 100000)
    for name, args in (("get_transcript", {"id": folder.name}), ("get_meeting", {"id": folder.name}),
                       ("list_meetings", {"query": "big"}), ("search_meetings", {"query": "word"})):
        text = call(name, **args)["result"]["content"][0]["text"]
        assert len(text) <= mm.MAX_REPLY, (name, len(text))
        if not call(name, **args)["result"]["isError"]:
            json.loads(text)                                    # still valid JSON
    page = ok("get_transcript", id=folder.name)
    assert page["turns"][0]["text"].endswith("[cut]") and len(page["turns"]) == 2 and page["next_offset"] is None
    assert len(ok("get_meeting", id=folder.name)["attendees"]) <= mm.MAX_PEOPLE


def test_a_slow_scan_stops_and_says_so(root, monkeypatch):
    monkeypatch.setattr(mm, "BUDGET", 0.0)
    for tool, args in (("list_meetings", {"query": "acme"}), ("search_meetings", {"query": "acme"})):
        got = ok(tool, **args)
        assert got["stopped_early"] is True, tool
    monkeypatch.setattr(mm, "BUDGET", 5.0)
    assert "stopped_early" not in ok("search_meetings", query="acme")


def test_dates_with_offsets_are_converted_to_local_time(root, monkeypatch):
    monkeypatch.setenv("TZ", "America/New_York")               # winter: UTC-5. The meeting began 10:00 local = 15:00Z
    time_mod = __import__("time")
    time_mod.tzset()
    try:
        assert ok("list_meetings", until="2026-12-07T14:00:00Z")["total"] == 2           # before it: not 10:00 local
        assert ok("list_meetings", since="2026-12-07T15:00:00Z", until="2026-12-07T15:30:00+00:00")["total"] == 1
        assert ok("list_meetings", since="2026-12-07T16:00:00+01:00", until="2026-12-07T10:30:00-05:00")["total"] == 1
        assert ok("list_meetings", since="2026-12-07T15:30:00Z", until="2026-12-07")["total"] == 0
    finally:
        monkeypatch.undo()
        time_mod.tzset()


# --- audit round 3 (11 Dec) ---------------------------------------------------------------------------------------

def _pages(tool, key, **args):
    """Every page of a paged tool, followed by next_offset: (all items, number of pages)."""
    items, offset, pages = [], 0, 0
    while offset is not None and pages < 200:
        got = ok(tool, offset=offset, **args)
        assert "trimmed" not in got, "a paged reply must be sized by its pages, not cut afterwards"
        assert len(call(tool, offset=offset, **args)["result"]["content"][0]["text"]) <= mm.MAX_REPLY
        items += got[key]
        offset = got["next_offset"]
        pages += 1
    return items, pages


def test_a_big_page_ends_where_next_offset_says(root):
    for i in range(100):
        _make(root, f"2026-11-{i // 10 + 1:02d} {i % 10:02d}.00 Crowd {i:03d}", f"Crowd {i:03d}", "2026-11-01T10:00:00",
              notes="crowd words", transcript=f"[0:01] **Sam:** crowd {i}\n",
              event={"attendees": [{"name": f"Person {j} of crowd {i} " + "x" * 60, "email": f"p{j}@example.com"}
                                   for j in range(25)]})
    names, pages = _pages("list_meetings", "meetings", limit=100)
    assert pages > 1 and len({m["id"] for m in names}) == len(names) == 103          # none dropped, none repeated
    found, pages = _pages("search_meetings", "meetings", query="crowd", limit=50)
    assert len({m["id"] for m in found}) == len(found) == ok("search_meetings", query="crowd")["total"] == 100
    first = ok("list_meetings", limit=100)
    assert first["next_offset"] == len(first["meetings"]) < first["total"]


def test_a_transcript_page_ends_where_next_offset_says(root):
    text = "".join(f"[{i // 60}:{i % 60:02d}] **Sam:** " + ("\x01" * 3000) + "\n" for i in range(40))
    folder = _make(root, "2026-12-10 10.00 Long", "Long", "2026-12-10T10:00:00", transcript=text)
    got, pages = _pages("get_transcript", "turns", id=folder.name, limit=500)
    assert pages > 1 and [t["start"] for t in got] == list(range(40))


def test_a_line_that_is_not_utf8_never_ends_the_server(root):
    raw = (b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n\xff\xfe broken \xc3\n{"jsonrpc":"2.0","id":2,"method":"ping"}\n')
    stdin = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8")                   # (strict, as Python gives a pipe)
    out = io.StringIO()
    mm.serve(stdin, out)
    replies = [json.loads(x) for x in out.getvalue().splitlines()]
    assert [r.get("id") for r in replies] == [1, None, 2] and replies[1]["error"]["code"] == -32700


def test_the_folder_mint_falls_back_to_is_the_one_read(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Documents" / "Mint" / "Meetings").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("MINT_MEETINGS_DIR", raising=False)
    settings = tmp_path / "settings.json"
    monkeypatch.setattr(mm, "_settings_file", lambda: settings)
    blocker = tmp_path / "a file"
    blocker.write_text("x")
    settings.write_text(json.dumps({"storage_folder": str(blocker / "Mint")}))      # can't be made: Mint falls back
    assert mm.meetings_root() == home / "Documents" / "Mint" / "Meetings"
    chosen = tmp_path / "Chosen"
    settings.write_text(json.dumps({"storage_folder": str(chosen)}))                # can be made: used
    assert mm.meetings_root() == chosen / "Meetings"
    (chosen / "Meetings").mkdir(parents=True)
    assert mm.meetings_root() == chosen / "Meetings"
    settings.write_text(json.dumps({"storage_folder": "~/Elsewhere"}))
    assert mm.meetings_root() == home / "Elsewhere" / "Meetings"
    settings.write_text("not json")
    assert mm.meetings_root() == home / "Documents" / "Mint" / "Meetings"
    assert not chosen.joinpath("x").exists()


# --- audit round 4 (11 Dec) ---------------------------------------------------------------------------------------

def test_a_long_meeting_is_read_in_pages_with_nothing_lost(root):
    notes = "".join(f"line {i} " + "é\"x" * 20 + "\n" for i in range(3000))              # ~ 200 KB, with escapes
    items = [{"id": f"i{i}", "text": f"Item {i} " + "w" * 880, "owner": "You", "status": "approved"} for i in range(300)]
    folder = _make(root, "2026-12-11 10.00 Long notes", "Long notes", "2026-12-11T10:00:00", notes=notes, items=items,
                   event={"attendees": [{"name": f"P{i}", "email": f"p{i}@example.com"} for i in range(150)]})
    def page(**args):
        reply = call("get_meeting", id=folder.name, **args)["result"]
        assert not reply["isError"] and len(reply["content"][0]["text"]) <= mm.MAX_REPLY
        got = json.loads(reply["content"][0]["text"])
        assert "trimmed" not in got
        return got

    got_notes, off, pages = "", 0, 0                                # the notes, page after page
    while off is not None and pages < 100:
        got = page(notes_offset=off)
        assert got["notes_offset"] == off
        got_notes += got["notes"]
        off, pages = got["next_notes_offset"], pages + 1
    assert pages > 2 and got_notes == notes and got["notes_chars"] == len(notes)
    got_items, off, pages = [], 0, 0                                # the action items, page after page
    while off is not None and pages < 100:
        got = page(items_offset=off)
        got_items += got["action_items"]
        off, pages = got["next_items_offset"], pages + 1
    assert pages > 2 and [i["text"].split()[1] for i in got_items] == [str(i) for i in range(300)] \
        and got["items_total"] == 300
    assert len(page()["attendees"]) == mm.MAX_PEOPLE
    assert call("get_meeting", id=folder.name, notes_offset=-5)["result"]["isError"] is False


def test_a_scan_that_stops_early_can_be_resumed(root, monkeypatch):
    monkeypatch.setattr(mm, "BUDGET", 0.0)
    for tool in ("list_meetings", "search_meetings"):
        got = ok(tool, query="acme")
        assert got["stopped_early"] is True and got.get("total") is None and got["resume_after"], tool


def test_a_transcript_line_starting_with_a_hash_is_kept():
    turns = mm.parse_transcript("# Title\n\nsome header\n[0:05] **Sam:** the numbers\n# of users is 5\n[0:09] **You:** ok\n")
    assert [t["text"] for t in turns] == ["the numbers # of users is 5", "ok"]


def test_the_folder_override_is_for_this_server_only():
    assert "only" in (mm.meetings_root.__doc__ or "").lower() and "never reads" in mm.meetings_root.__doc__.lower()


# --- audit round 5 (11 Dec) ---------------------------------------------------------------------------------------

def _many(root, count=30):
    for i in range(count):
        _make(root, f"2026-10-{i + 1:02d} 09.00 Sync {i:02d}", f"Sync {i:02d}", f"2026-10-{i + 1:02d}T09:00:00",
              notes="shared word" + (" rare" if i % 3 == 0 else ""), transcript=f"[0:01] **Sam:** shared {i}\n")


@pytest.mark.parametrize("tool,args", [("list_meetings", {}), ("list_meetings", {"query": "shared"}),
                                       ("search_meetings", {"query": "shared"}), ("search_meetings", {"query": "rare"})])
def test_cursors_walk_every_meeting_once_and_end(root, monkeypatch, tool, args):
    _many(root)
    monkeypatch.setattr(mm, "SCAN_LIMIT", 5)                       # five folders per call
    seen, cursor, calls = [], None, 0
    while calls < 50:
        got = ok(tool, **args, **({"resume_after": cursor} if cursor else {}), limit=100)
        seen += [m["id"] for m in got["meetings"]]
        calls += 1
        if got.get("stopped_early"):
            assert got.get("total") is None and got["resume_after"] and got["next_offset"] is None
            assert got["resume_after"] != cursor
            cursor = got["resume_after"]
        else:
            assert got.get("resume_after") is None and got["next_offset"] is None
            break
    assert len(seen) == len(set(seen)), "a meeting came twice"
    want = {"shared": 30, "rare": 10}.get(args.get("query"), 33)
    assert len(seen) == want and calls > 3
    assert call(tool, **args, resume_after=7)["result"]["isError"] is True


def test_a_small_limit_with_a_cursor_loses_nothing(root, monkeypatch):
    _many(root)
    monkeypatch.setattr(mm, "SCAN_LIMIT", 10)
    seen, cursor, offset, calls = [], None, 0, 0
    while calls < 80:
        args = {"resume_after": cursor} if cursor else {}
        got = ok("search_meetings", query="shared", limit=4, offset=offset, **args)
        seen += [m["id"] for m in got["meetings"]]
        calls += 1
        if got.get("stopped_early"):
            cursor, offset = got["resume_after"], 0
        elif got["next_offset"] is not None:
            offset = got["next_offset"]                      # the last stretch is paged by offset, with the same cursor
        else:
            break
    assert len(seen) == len(set(seen)) == 30


def test_more_than_the_scan_limit_is_reachable_and_nothing_is_hidden(root, monkeypatch):
    _many(root, 12)
    monkeypatch.setattr(mm, "SCAN_LIMIT", 5)
    got = ok("list_meetings", limit=100)
    assert got["stopped_early"] is True and len(got["meetings"]) == 5 and got["resume_after"] == got["meetings"][-1]["id"]


def test_numbers_that_are_not_finite_are_not_passed_on(root):
    folder = root / "2026-12-07 10.00 Budget review"
    (folder / "items.json").write_text('{"items": [{"text": "a", "at": NaN}, {"text": "b", "at": Infinity},'
                                       ' {"text": "c", "at": 12.5}]}')
    (folder / "meta.json").write_text('{"title": "T", "started": "2026-12-07T10:00:00", "seconds": Infinity}')
    reply = call("get_meeting", id=folder.name)["result"]["content"][0]["text"]

    def refuse(token):
        raise ValueError(token)
    got = json.loads(reply, parse_constant=refuse)
    assert [i["at"] for i in got["action_items"]] == [None, None, 12.5] and got["minutes"] == 0


def test_text_that_was_cut_off_is_flagged(root, monkeypatch):
    folder = root / "2026-12-07 10.00 Budget review"
    assert "files_truncated" not in ok("get_meeting", id=folder.name)
    monkeypatch.setattr(mm, "MAX_FILE", 200)
    assert ok("get_meeting", id=folder.name)["files_truncated"] is True
    assert ok("get_transcript", id=folder.name)["files_truncated"] is True
    assert ok("search_meetings", query="acme")["files_truncated"] is True
    assert ok("list_meetings", query="acme")["files_truncated"] is True


def test_odd_digits_are_not_numbers_and_errors_do_not_echo_internals(root, monkeypatch):
    meeting = "2026-12-07 10.00 Budget review"
    for bad in ("1:\u00b2", "\u0661:05", "1:2x"):
        reply = call("get_transcript", id=meeting, start=bad)["result"]
        assert reply["isError"] is True and "must be seconds or m:ss" in reply["content"][0]["text"], bad
    assert ok("get_transcript", id=meeting, start="0:30")["turns"][0]["time"] == "0:30"
    monkeypatch.setitem(mm.HANDLERS, "get_meeting", lambda **kw: (_ for _ in ()).throw(ValueError("/home/alex/secret.md")))
    text = call("get_meeting", id=meeting)["result"]["content"][0]["text"]
    assert "secret" not in text and "/home" not in text


# --- audit round 6 (11 Dec) ---------------------------------------------------------------------------------------

def test_heavy_metadata_never_leaves_notes_without_room(root):
    odd = "\x01" * 100                                          # 100 characters, 600 once escaped
    notes = "".join(f"note line {i} " + "é" * 30 + "\n" for i in range(4000))
    items = [{"id": f"i{i}", "text": "t" * 900 + str(i), "owner": odd, "due": odd, "status": odd} for i in range(60)]
    folder = _make(root, "2026-12-11 11.00 Heavy", "Heavy", "2026-12-11T11:00:00", notes=notes, items=items,
                   event={"title": odd * 3, "organizer": odd * 3,
                          "attendees": [{"name": odd, "email": odd} for _ in range(100)]})
    got_notes, off, pages = "", 0, 0
    while off is not None:
        assert pages < 100, "a cursor that never moves"
        reply = call("get_meeting", id=folder.name, notes_offset=off)["result"]
        text = reply["content"][0]["text"]
        assert not reply["isError"] and len(text) <= mm.MAX_REPLY
        got = json.loads(text)
        assert "trimmed" not in got
        assert got["notes"] or got["next_notes_offset"] is None, "an empty notes page with a cursor"
        assert got["next_notes_offset"] is None or got["next_notes_offset"] > off
        got_notes += got["notes"]
        off, pages = got["next_notes_offset"], pages + 1
    assert got_notes == notes
    first = ok("get_meeting", id=folder.name)
    assert len(first["notes"]) >= 1000 or first["next_notes_offset"] is None
    items_seen, off, pages = 0, 0, 0
    while off is not None:
        assert pages < 100
        got = ok("get_meeting", id=folder.name, items_offset=off)
        assert got["action_items"] or got["next_items_offset"] is None
        items_seen += len(got["action_items"])
        off, pages = got["next_items_offset"], pages + 1
    assert items_seen == 60
    assert len(json.dumps(first["attendees"], ensure_ascii=False)) <= 13000


def test_a_million_continuation_lines_parse_fast(root):
    import time as _time
    def body(n):
        return "[0:01] **Sam:** start\n" + "x\n" * n + "[0:02] **You:** next\n"

    def took(text, **kw):
        began = _time.monotonic()
        mm.parse_transcript(text, **kw)
        return _time.monotonic() - began

    # Linear, not quadratic: 10x the lines must cost about 10x, never ~100x (the old code: 28.8 s for a million).
    # A ratio, not a wall-clock limit, so a busy machine (parallel tests) cannot fail it.
    small, big = body(100_000), body(1_000_000)
    assert took(big) < 30 * max(took(small), 0.005)
    assert took(big, clip=100) < 30 * max(took(small, clip=100), 0.005)
    turns = mm.parse_transcript(big)
    assert len(turns) == 2 and turns[0]["text"].startswith("start x x") and turns[1]["text"] == "next"
    clipped = mm.parse_transcript(big, clip=100)
    assert clipped[0]["text"].endswith("[cut]") and len(clipped[0]["text"]) < 130
    _make(root, "2026-12-12 10.00 Huge", "Huge", "2026-12-12T10:00:00", transcript=big)
    began = _time.monotonic()
    assert ok("search_meetings", query="start x")["meetings"][0]["id"].endswith("Huge")
    assert _time.monotonic() - began < 30.0                 # bounded (was minutes); exact speed checked above


# --- audit round 7 (11 Dec) ---------------------------------------------------------------------------------------

def test_deeply_nested_json_is_just_bad_json(root, monkeypatch, tmp_path):
    deep = "[" * 3_000_000 + "]" * 3_000_000
    folder = root / "2026-12-07 10.00 Budget review"
    (folder / "meta.json").write_text(deep)
    (folder / "items.json").write_text(deep)
    other = _make(root, "2026-12-12 10.00 Fine", "Fine", "2026-12-12T10:00:00", notes="acme fine")
    got = ok("list_meetings")
    assert {m["id"] for m in got["meetings"]} >= {folder.name, other.name}
    assert any(m["title"] == "Budget review" for m in got["meetings"])                 # (the title from its folder name)
    assert ok("search_meetings", query="acme")["total"] == 2
    assert ok("get_meeting", id=folder.name)["action_items"][0]["text"].endswith("send invoice")      # notes' own lines
    settings = tmp_path / "settings.json"
    settings.write_text(deep)
    monkeypatch.delenv("MINT_MEETINGS_DIR", raising=False)
    monkeypatch.setattr(mm, "_settings_file", lambda: settings)
    assert mm.meetings_root().name == "Meetings"


def test_a_transcript_of_half_a_million_tiny_turns_is_not_held_in_memory(root):
    import tracemalloc
    text = "[0:01] **S:** ok\n" * 450_000
    folder = _make(root, "2026-12-13 10.00 Tiny", "Tiny", "2026-12-13T10:00:00", transcript=text)
    tracemalloc.start()
    try:
        got = ok("get_meeting", id=folder.name)
        found = ok("search_meetings", query="ok")
        page = ok("get_transcript", id=folder.name, offset=1000, limit=3)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert got["transcript"]["turns"] == 450_000 and got["transcript"]["minutes"] == 0.0
    assert found["meetings"][0]["id"] == folder.name and found["meetings"][0]["score"] == 450_000
    assert [t["text"] for t in found["meetings"][0]["matches"]] == ["ok"] * 3 and found["meetings"][0]["matches"][0]["time"] == "0:01"
    assert page["total_turns"] == 450_000 and page["offset"] == 1000 and len(page["turns"]) == 3
    assert peak < 90 * 1024 * 1024, peak // (1024 * 1024)


# --- audit round 8 (11 Dec) ---------------------------------------------------------------------------------------

def _bad_folders(root):
    """One folder per hostile shape, all next to the good Budget review of the fixture."""
    shapes = {
        "Huge seconds": ('{"title": "Huge seconds", "started": "2026-12-08T10:00:00", "seconds": ' + "9" * 400 + "}", None),
        "Huge at": ('{"title": "Huge at", "started": "2026-12-08T11:00:00"}', '{"items": [{"text": "t", "at": ' + "9" * 400 + "}]}"),
        "Nested": ("[" * 3_000_000 + "]" * 3_000_000, "[" * 3_000_000 + "]" * 3_000_000),
        "Binary": ("\x00\x01\xff garbage", "\xde\xad\xbe\xef"),
        "Wrong types": (json.dumps({"title": [1], "started": {"a": 1}, "seconds": {"x": 1}, "status": [],
                                    "event": {"attendees": [[], {"name": {"x": 1}, "email": 5}, None]}}),
                        json.dumps({"items": [{"text": "x", "at": "soon", "owner": {"a": 1}, "due": [1], "status": 3}]})),
    }
    for i, (name, (meta, items)) in enumerate(shapes.items()):
        folder = root / f"2026-12-08 {10 + i}.00 {name}"
        folder.mkdir()
        (folder / "meta.json").write_bytes(meta.encode("utf-8", "surrogateescape") if isinstance(meta, str) else meta)
        if items is not None:
            (folder / "items.json").write_bytes(items.encode("latin-1", "replace"))
        (folder / "notes.md").write_bytes(b"\xff\xfe acme notes \x00")
        (folder / "transcript.md").write_bytes(b"[0:01] **Sam:** acme \xff\xfe\n[x] junk")
    return list(shapes)


def test_a_bad_meeting_never_fails_the_others(root):
    names = _bad_folders(root)
    listed = ok("list_meetings", limit=100)
    assert "2026-12-07 10.00 Budget review" in {m["id"] for m in listed["meetings"]}
    assert listed["total"] == 3 + len(names) - listed.get("skipped", 0)
    found = ok("search_meetings", query="acme", limit=50)
    assert "2026-12-07 10.00 Budget review" in {m["id"] for m in found["meetings"]}
    for folder in sorted(p.name for p in root.iterdir()):
        for name, args in (("get_meeting", {"id": folder}), ("get_transcript", {"id": folder})):
            reply = call(name, **args)
            assert "result" in reply and len(reply["result"]["content"][0]["text"]) <= mm.MAX_REPLY, (name, folder)


def test_a_folder_that_fails_for_any_reason_is_skipped_and_counted(root, monkeypatch):
    real = mm._summary

    def sometimes(folder, meta):
        if folder.name.endswith("Standup"):
            raise RuntimeError("an unforeseen bug")
        return real(folder, meta)
    monkeypatch.setattr(mm, "_summary", sometimes)
    listed = ok("list_meetings", limit=100)
    assert [m["title"] for m in listed["meetings"]] == ["Budget review", "Interview"]
    assert listed["skipped"] == 1 and listed["total"] == 2 and "skipped" in listed["skipped_note"].lower()
    found = ok("search_meetings", query="acme")
    assert [m["title"] for m in found["meetings"]] == ["Budget review"] and found["skipped"] == 1
    both = ok("search_meetings", query="standup")
    assert both["skipped"] == 1 and both["meetings"] == []
    assert "skipped" not in ok("list_meetings", since="2026-12-07")                 # nothing failed there: no field


def test_huge_integers_are_not_numbers(root):
    assert mm._finite(10 ** 400) is False and mm._finite(10 ** 15) is False and mm._finite(float("inf")) is False
    assert mm._finite(5) is True and mm._finite(2.5) is True and mm._finite(True) is False and mm._finite("5") is False
    _bad_folders(root)
    got = ok("list_meetings", limit=100)
    assert "skipped" not in got                                    # these two are read as "no length", not failures
    assert {m["title"]: m["minutes"] for m in got["meetings"]}["Huge seconds"] == 0
    item = ok("get_meeting", id="2026-12-08 11.00 Huge at")["action_items"][0]
    assert item["at"] is None


def test_lines_are_read_lazily(root):
    import tracemalloc
    text = "[0:01] **S:** ok\n" + "xy\n" * 2_500_000
    assert [t["text"].count("xy") for t in mm.iter_turns(text)] == [2_500_000]
    assert [t["text"] for t in mm.iter_turns("[0:01] **A:** one\r\n[0:02] **B:** two\r\n\r\ncont\r\n")] == ["one", "two cont"]
    tracemalloc.start()
    try:
        total = sum(len(t["text"]) for t in mm.iter_turns(text, clip=100))
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert total > 0 and peak < 30 * 1024 * 1024, peak // (1024 * 1024)


def test_the_time_budget_is_also_kept_inside_a_folder(root, monkeypatch):
    for i in range(6):
        _make(root, f"2026-09-{i + 1:02d} 09.00 Long {i}", f"Long {i}", f"2026-09-{i + 1:02d}T09:00:00",
              transcript="[0:01] **Sam:** zebra\n" + "more words\n" * 60000)
    ticks = [0.0]

    def clock():
        ticks[0] += 1.0                                          # every look at the clock costs a "second"
        return ticks[0]
    monkeypatch.setattr(mm, "_now", clock)
    monkeypatch.setattr(mm, "BUDGET", 30.0)
    got = ok("search_meetings", query="zebra")
    assert got["stopped_early"] is True and 1 <= len(got["meetings"]) <= 2 and got["resume_after"]
    assert got["resume_after"] == got["meetings"][-1]["id"] or got["resume_after"] > "2026-09-01"
    # the one folder the cut fell inside is not half-read: the cursor sits before it, so it comes in the next call
    monkeypatch.setattr(mm, "_now", lambda: 0.0)
    again = ok("search_meetings", query="zebra", resume_after=got["resume_after"], limit=50)
    ids = [m["id"] for m in got["meetings"]] + [m["id"] for m in again["meetings"]]
    assert len(ids) == len(set(ids)) == 6
