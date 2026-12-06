# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""4 Dec: "open YouTube and search ..." worked, yet Mint showed it as an error - the how-to notes appended to the
result say "never repeat a call that failed", and the failure check read them too."""
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's session imports macOS frameworks")

try:
    from mint.app import session, telegram
except ImportError:
    from mint import session, telegram

OPENED = """Opened https://www.youtube.com/results?search_query=latest+Mark+Ai+video in a new Google Chrome tab (the Mac's default browser).
[Context for this request]
Picked for this request - run these with use_tool(name, args=JSON object):
## web, browser and websites
The web:
- Facts, news, prices: web_search, then read_url on the best result - no browser unless the user wants to see it. Answer in a few sentences and say where it came from.
- Anything on a site taking more than one click (search, forms, dates, filters, opening results) is ONE web_goal call with the whole goal and what counts as done - fast, in its own tab. mode window when the user wants to watch, chrome for their own accounts. If web_goal says the user must click something in Chrome, tell them in plain words - it carries on by itself.
- The tab in front of the user: the browser tool (read, find, click / fill / select by visible text, tabs, g…
- web_search: Search the web and get titles, links and snippets - for facts, news, prices, docs, anything current. Much faster than opening a browser. Follow up with read_url to read a result.
  args: {"type":"object","properties":{"query":{"type":"string"},"max_results":{"type":"integer"}},"required":["query"]}
## videos
Video editing: "cut the first 10 seconds", "trim it to 0:30-1:45", "speed it up", "make it vertical for Reels", "add captions", "remove the silent parts", "mute it", "extract the audio", "compress it under 25 MB", "make a GIF of 0:10-0:15", "join these clips", "add this music quietly underneath", "rotate it", "export at 720p" -> edit_video with the user's words as `instruction` (no source = the video just edited, else the one selected in Finder, else the newest one; music or other clips go in `extra`). The original is never changed; the result is saved next to it and checked (QA) - tell the user the QA line. video_info = a video's length, size and resolution.
Videos: to watch, summarise, transcribe or answer anything abou…
- video_info: A video's length, resolution, shape, frame rate, sound and file size.
  args: {"type":"object","properties":{"source":{"type":"string","description":"file path or name; empty = the video in front / just edited"}}}
## clicking and app windows
Clicking and typing in an app's window, in this order:
1. ui_act: picks the control you describe in plain words ("Create project button in the dialog", "Project name field") and reports what changed; action=type clicks the field and types; action=dismiss closes a menu, popup or dialog (some ignore Escape). One control per call. Unsure what is there: ui_elements.
2. click_text, when ui_act can't find it (text with no control behind it).
3. look + click_at only for things with no control or text; name the target (x, y is a hint). Never click_at a button ui_elements lists.
When ui_elements lists nothing (Telegram, games, some Qt apps), go straight to click_text with the words you see and read_window to read. To find something in an app: click its search box, type_text the words ONCE without Return, then click_text the result. Never type the same words twice or repeat a call that failed - change the tool or the target. Stay in the app you work in: if another app or Mi…
- ui_elements: List the controls in the front window right now (each with an id like s12:7, role, label and where it is; says if a dialog is open). Use it when you are unsure what is on screen or what to call a control - it is exact, unlike a screenshot.
  args: {"type":"object","properties":{"since":{"type":"string","description":"Optional: a snapshot id from an earlier list of the same window (like s12) - only what changed since (+ new, ~ changed, - gone)."}}}
- list_open: What is open right now: the app in front, and every Chrome window with its profile and tabs (* = the selected tab). Check this BEFORE opening something - it may already be open, and reusing it is what a person would do.
  args: {"type":"object","properties":{}}
- open_folder: Instantly open a folder in Finder.
  args: {"type":"object","properties":{"name":{"type":"string","description":"Folder name such as 'Downloads', or a full path."}},"required":["name"]}
Also: browser, web_goal, read_url, open_chrome, edit_video, watch_video, download_video, drag, wait_until_done, scroll_to, menu, quit_app, verify_state (find_tools with the name for its arguments).
[Now in front: Google Chrome]
[The user's words for this, newest last - they override your plan: “Open YouTube and search the latest Mark AI video.”]
"""


def test_a_working_step_with_notes_after_it_is_not_a_failure():
    assert "failed" in OPENED.lower()                       # the notes do say it
    assert not session._looks_failed(OPENED)
    assert not telegram._looks_failed(OPENED)


def test_real_failures_still_show():
    for result in ("FAILED: no such tab", "Could not open the page (timed out)",
                   "NOT DONE: the user must sign in\n[Context for this request]\nall good"):
        assert session._looks_failed(result) and telegram._looks_failed(result)


def test_own_result_keeps_only_the_tools_words():
    assert session.own_result(OPENED).startswith("Opened https://www.youtube.com/results")
    assert "[Context for this request]" not in session.own_result(OPENED)
