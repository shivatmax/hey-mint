# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Tool calls that used to fail for no good reason (Dec 4-5 logs): a use_tool call cut off mid-JSON or with no
name, a tool refused until its how-to was read, "arrange my desktop" turned into a broken AppleScript and handed
back to the user, a blind window capture, and giving up after one failed try."""
import json
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's tools import macOS frameworks")

try:
    from mint.app import session
    from mint.screen import capture
    from mint.tools import diet as tool_diet
    from mint.tools import registry as tools
    from mint.tools import router, tidy
except ImportError:
    from mint import capture, router, session, tidy, tool_diet, tools


@pytest.fixture(autouse=True)
def _diet_on():
    tool_diet.reset()
    tool_diet._on = True
    yield
    tool_diet.reset()


@pytest.fixture(scope="module")
def full():
    return tools.tools()


# --- use_tool arguments ------------------------------------------------------------------------------------------

def test_cut_off_arguments_are_closed_and_read_only_when_asked():
    assert tool_diet.lenient_object('{"query":"top open source') is None          # by default: refused
    L = lambda text: tool_diet.lenient_object(text, finish=True)  # noqa: E731
    assert L('{"max_results":5,"query":"top open source voice assistant GitHub') == {
        "max_results": 5, "query": "top open source voice assistant GitHub"}
    assert L('{"query":"what\'s new in python') == {"query": "what's new in python"}
    assert L('{"url":"https://exam') is None                 # a cut url/path/id is never finished
    assert L('{"path":"/tmp/Documents/rep') is None
    assert L('{"a":[1,2') is None                            # cut after a bare number: maybe 20, not 2
    assert L('{"query":"a","max_results":1') is None
    assert L('{"a":["x","y"') == {"a": ["x", "y"]}
    assert L('{"a":1,') == {"a": 1}
    assert L('{"a":') is None                        # a name with no value is not guessed
    assert L('{"a":"b"}') == {"a": "b"}


def test_use_tool_with_cut_off_args_runs(full):
    tool_diet.live_tools(full)
    tool_diet.find("search the web")
    name, args, problem = tool_diet.unwrap(
        "use_tool", {"name": "web_search", "args": '{"max_results":5,"query":"open source voice assistants'})
    assert problem == "" and name == "web_search" and args["query"] == "open source voice assistants"


def test_cut_off_arguments_never_run_a_tool_that_changes_or_sends(full):
    tool_diet.live_tools(full)
    for inner, raw in (("compose_email", '{"to":"boss@example.com","subject":"Hi","body":"I quit effective imm'),
                       ("file_action", '{"action":"trash","path":"/tmp/Documents/rep')):
        name, _, problem = tool_diet.unwrap("use_tool", {"name": inner, "args": raw})
        assert name == "use_tool" and "not valid JSON" in problem, inner


def test_no_name_never_guesses_a_tool_that_changes_things(full):
    tool_diet.live_tools(full)
    tool_diet.find("delete a skill")
    for raw in ({"name": "weekly report"}, {"name": "Safari"}, {"path": "/tmp/x"}):
        name, _, problem = tool_diet.unwrap("use_tool", {"args": json.dumps(raw)})
        assert name == "use_tool" and "needs `name`" in problem, raw


def test_a_new_session_forgets_the_tools_offered_lately(full):
    tool_diet.live_tools(full)
    tool_diet.find("search the web")
    assert tool_diet._recent
    tool_diet.live_tools(full)
    assert tool_diet._recent == []


def test_use_tool_with_no_name_runs_the_tool_its_arguments_fit(full):
    tool_diet.live_tools(full)
    tool_diet.find("search the web")
    raw = json.dumps({"max_results": 5, "query": "most popular open source voice assistant"})
    name, args, problem = tool_diet.unwrap("use_tool", {"args": raw})
    assert problem == "" and name == "web_search" and args["max_results"] == 5


def test_use_tool_with_no_name_and_no_fitting_tool_still_says_what_is_missing(full):
    tool_diet.live_tools(full)
    name, _, problem = tool_diet.unwrap("use_tool", {"args": json.dumps({"zzz_not_an_argument": 1})})
    assert name == "use_tool" and "needs `name`" in problem
    assert tool_diet.unwrap("use_tool", {})[2]


def test_a_tool_called_without_find_tools_runs_and_its_how_to_comes_with_the_result(full):
    tool_diet.live_tools(full)
    name, args, problem = tool_diet.unwrap("use_tool", {"name": "tidy", "args": {"action": "arrange"}})
    assert problem == "" and name == "tidy" and args == {"action": "arrange"}
    result = tool_diet.fit("tidy", "DONE: lined up the icons.")
    assert result.startswith("DONE") and "How tidy is used" in result
    assert tool_diet.fit("tidy", "DONE again.") == "DONE again."          # only once


def test_recording_a_call_still_reads_its_rules_first(full):
    tool_diet.live_tools(full)
    call = {"name": "meeting", "args": json.dumps({"action": "start"})}
    name, _, problem = tool_diet.unwrap("use_tool", call)
    assert name == "use_tool" and problem.startswith("NOT RUN yet")
    assert tool_diet.unwrap("use_tool", call)[0] == "meeting"


# --- arranging the desktop -----------------------------------------------------------------------------------------

class _Ran:
    def __init__(self, code=0, err=""):
        self.calls, self.code, self.err = [], code, err

    def __call__(self, argv, **kwargs):
        if "repeat with i in" in argv[-1]:           # the Desktop icons' saved places (tidy.read_desktop): not counted
            return subprocess.CompletedProcess(argv, 0, "ARR\tnot arranged\nICON\tNotes.app\t100\t100\n", "")
        self.calls.append(argv)
        return subprocess.CompletedProcess(argv, self.code, "", self.err)


@pytest.fixture(autouse=True)
def _snapshots_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(tidy, "JOURNALS", tmp_path / "tidy")


def test_arrange_desktop_uses_finders_real_command(monkeypatch):
    ran = _Ran()
    monkeypatch.setattr(subprocess, "run", ran)
    result = tidy.tool({"action": "arrange"})
    script = ran.calls[0][-1]
    assert "clean up window of desktop by kind" in script and "arrangement" not in script
    assert result.startswith("DONE") and "Desktop" in result
    tidy.tool({"action": "arrange", "folder": "~/Desktop", "by": "date", "keep": True})
    script = ran.calls[1][-1]
    assert "clean up window of desktop by modification date" in script
    assert "set arrangement of icon view options of window of desktop to arranged by modification date" in script


def test_arrange_a_folder_opens_its_window(monkeypatch, tmp_path):
    ran = _Ran()
    monkeypatch.setattr(subprocess, "run", ran)
    folder = tmp_path / 'my "odd" folder'
    folder.mkdir()
    assert tidy.tool({"action": "arrange", "folder": str(folder), "by": "size"}).startswith("DONE")
    script = ran.calls[0][-1]
    assert 'POSIX file "' in script and '\\"odd\\"' in script and "clean up w by kind" in script
    assert script.count("close w") == 2 and "set current view of w to was" in script     # window closed, view back
    assert "arrangement" not in script


def test_arrange_keeps_the_exact_folder_name(monkeypatch, tmp_path):
    ran = _Ran()
    monkeypatch.setattr(subprocess, "run", ran)
    (tmp_path / "a  b").mkdir()
    (tmp_path / "a b").mkdir()
    tidy.tool({"action": "arrange", "folder": str(tmp_path / "a  b")})
    assert f'POSIX file "{tmp_path}/a  b"' in ran.calls[0][-1]
    assert tidy.tool({"action": "arrange", "folder": str(tmp_path / "a   b")}).startswith("FAILED")


@pytest.mark.parametrize("by, order, said", [("date created", "creation date", "date created"),
                                             ("date added", "modification date", "date modified"),
                                             ("name", "name", "name"), ("size", "kind", "kind")])
def test_arrange_reports_the_order_it_used(monkeypatch, by, order, said):
    ran = _Ran()
    monkeypatch.setattr(subprocess, "run", ran)
    result = tidy.tool({"action": "arrange", "by": by})
    assert f"by {order}" in ran.calls[0][-1] and f"by {said}" in result


def test_arrange_reports_failures_honestly(monkeypatch):
    monkeypatch.setattr(subprocess, "run", _Ran(1, "execution error: Not authorized to send Apple events (-1743)"))
    assert tidy.tool({"action": "arrange"}).startswith("NEEDS PERMISSION")
    monkeypatch.setattr(subprocess, "run", _Ran(1, "boom"))
    assert tidy.tool({"action": "arrange"}).startswith("FAILED") and "Nothing was changed" in tidy.tool(
        {"action": "arrange"})
    assert tidy.tool({"action": "arrange", "folder": "/no/such/folder"}).startswith("FAILED")


def test_arranging_the_desktop_reaches_the_tidy_tools():
    said = ("So, I want you to arrange rearrange properly my all the apps and folders in my desktop. "
            "So, it should view pretty organized.")
    assert router.by_words(said)[0] == "tidying and merging folders"


# --- not giving up after one try ----------------------------------------------------------------------------------

class _Owner:
    _asked_at = 1.0


def test_first_failed_script_points_to_find_tools_once_a_request():
    owner = _Owner()
    first = session._other_way(owner, "run_applescript", "FAILED: Finder got an error (-1708)")
    assert "find_tools" in first and "Don't hand the job" in first
    assert session._other_way(owner, "run_applescript", "FAILED: again") == ""
    owner._asked_at = 2.0
    assert session._other_way(owner, "run_shell", "FAILED: nothing") != ""
    assert session._other_way(_Owner(), "find_files", "FAILED: no such file") == ""   # ordinary misses: no push
    assert session._other_way(_Owner(), "click_text", "FAILED: x") == ""       # the screen ladder handles those
    assert session._other_way(_Owner(), "run_applescript", "Done.") == ""


# --- seeing a window whose picture can't be taken ------------------------------------------------------------------

def test_window_capture_falls_back_to_the_screen_only_when_nothing_covers_it(monkeypatch):
    monkeypatch.setattr(capture, "window_bounds", lambda wid: (10, 10, 200, 100))
    for broken in ("_cg", "_sck", "_screencapture"):
        monkeypatch.setattr(capture, broken, lambda *a, **k: None)
    monkeypatch.setattr(capture.time, "sleep", lambda s: None)
    monkeypatch.setattr(capture, "_region", lambda b: {"image": object(), "bounds": b, "method": "region",
                                                        "window_id": None, "scale": 2.0})
    monkeypatch.setattr(capture, "_on_top", lambda wid, b: True)
    shot = capture.window(4787)
    assert shot["method"] == "region" and shot["window_id"] == 4787
    monkeypatch.setattr(capture, "_on_top", lambda wid, b: False)
    with pytest.raises(capture.CaptureError):
        capture.window(4787)


def test_capture_counts_overlays_as_covering(monkeypatch):
    import Quartz
    rows = [{"kCGWindowNumber": 1, "kCGWindowLayer": 25, "kCGWindowOwnerPID": 9, "kCGWindowAlpha": 1,
             "kCGWindowBounds": {"X": 0, "Y": 0, "Width": 2000, "Height": 30}},          # status icons: ignored
            {"kCGWindowNumber": 2, "kCGWindowLayer": 101, "kCGWindowOwnerPID": 8, "kCGWindowAlpha": 1,
             "kCGWindowBounds": {"X": 50, "Y": 50, "Width": 40, "Height": 40}},          # an orb over it
            {"kCGWindowNumber": 7, "kCGWindowLayer": 0, "kCGWindowOwnerPID": 5, "kCGWindowAlpha": 1,
             "kCGWindowBounds": {"X": 10, "Y": 10, "Width": 200, "Height": 100}}]
    monkeypatch.setattr(Quartz, "CGWindowListCopyWindowInfo", lambda *a: rows)
    assert capture._on_top(7, (10, 10, 200, 100)) is False
    rows[1]["kCGWindowBounds"] = {"X": 900, "Y": 900, "Width": 40, "Height": 40}
    assert capture._on_top(7, (10, 10, 200, 100)) is True


# --- web search without a key -------------------------------------------------------------------------------------

LITE = """<tr><td><a rel="nofollow" href="https://www.python.org/downloads/release/python-3140/" class='result-link'>Python
Release 3.14.0</a></td></tr><tr><td>&nbsp;</td><td class='result-snippet'><b>Release</b> date: Oct. 7, 2025</td></tr>
<tr><td><a rel="nofollow" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fpeps.python.org%2Fpep-0745%2F&amp;rut=x"
class='result-link'>PEP 745</a></td></tr><tr><td class='result-snippet'>Schedule</td></tr>"""

def test_web_search_falls_back_when_duckduckgo_blocks(monkeypatch):
    from mint.agents import tools as agent_tools
    pages = {"html.duckduckgo.com": "<html>bot check</html>", "lite.duckduckgo.com": LITE}
    monkeypatch.setattr(agent_tools, "_get", lambda url, **k: next(v for h, v in pages.items() if h in url))
    out = agent_tools.web_search("python 3.14 release", 5)
    assert out.startswith("Results (DuckDuckGo)") and "python-3140" in out and "https://peps.python.org/pep-0745/" in out
    assert "Release date: Oct. 7, 2025" in out
    pages = {"html.duckduckgo.com": "<p>No  results.</p>", "lite.duckduckgo.com": "No results."}
    assert agent_tools.web_search("example", 5).startswith("No results")      # a real "nothing found"
    pages = {"html.duckduckgo.com": "<html>bots use DuckDuckGo too</html>", "lite.duckduckgo.com": "<html></html>"}
    with pytest.raises(RuntimeError, match="did not answer"):                  # blocked, not "nothing exists"
        agent_tools.web_search("example", 5)


def test_web_search_says_why_when_every_engine_fails(monkeypatch):
    from mint.agents import tools as agent_tools

    def down(url, **k):
        raise OSError("network is down")
    monkeypatch.setattr(agent_tools, "_get", down)
    with pytest.raises(RuntimeError, match="network is down"):
        agent_tools.web_search("anything", 3)
    monkeypatch.setattr(agent_tools, "_get", lambda url, **k: "No results.")
    assert agent_tools.web_search("anything", 3).startswith("No results")

    def half(url, **k):                 # the bot-check page, then the lite page down: not "nothing exists"
        if "lite" in url:
            raise OSError("timed out")
        return "<html>bot check</html>"
    monkeypatch.setattr(agent_tools, "_get", half)
    with pytest.raises(RuntimeError, match="did not answer"):
        agent_tools.web_search("anything", 3)


def test_result_links_are_decoded_once_and_the_last_lite_result_is_kept(monkeypatch):
    from mint.agents import tools as agent_tools
    target = agent_tools._ddg_target("//duckduckgo.com/l/?uddg=https%3A%2F%2Fex.com%2Fs%3Fq%3Da%2526b%26x%3D1&rut=z")
    assert target == "https://ex.com/s?q=a%26b&x=1"
    page = ("<a rel=\"nofollow\" href=\"https://a.example/\" class='result-link'>A</a></td></tr>"
            "<tr><td class='result-snippet'>first</td></tr>"
            "<a rel=\"nofollow\" href=\"https://b.example/\" class='result-link'>B</a></td></tr>")
    monkeypatch.setattr(agent_tools, "_get", lambda url, **k: page)
    rows = agent_tools._ddg_lite("x", 5)
    assert [r[1] for r in rows] == ["https://a.example/", "https://b.example/"]
