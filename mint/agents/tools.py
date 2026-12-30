# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What sub-agents can do. Each tool is a JSON schema plus a plain function
returning a string (never raising for an expected failure).

Files are confined to the agent's workspace, except the finished result at the
destination the user named (see deliver.py). `ask_user` and `report_progress`
are handled by the runtime (they talk to Mint, not to the world).
"""

from __future__ import annotations

import html
import json
import os
import re
import signal
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko) "
      "Version/17.0 Safari/605.1.15")

SCHEMAS = {
    "web_search": {
        "description": "Search the web. Returns titles, URLs and snippets. Then open the best with fetch_url.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"}, "max_results": {"type": "integer", "description": "1-10, default 6"}},
            "required": ["query"]}},
    "fetch_url": {
        "description": "Read a web page as plain text (first ~8000 characters by default).",
        "parameters": {"type": "object", "properties": {
            "url": {"type": "string"}, "max_chars": {"type": "integer"}}, "required": ["url"]}},
    "watch_video": {
        "description": ("Watch a video (YouTube, X, Vimeo, Loom, TikTok link or a file path) fast: returns what it "
                        "is, key moments with timestamps, its look and feel, the answer to `question`, and the "
                        "timestamped transcript. Cite times as m:ss."),
        "parameters": {"type": "object", "properties": {
            "source": {"type": "string"}, "question": {"type": "string"}}, "required": ["source"]}},
    "write_file": {
        "description": ("Write a text file in your workspace (creates folders; overwrites). When your task names "
                        "a DESTINATION outside the workspace, write the finished deliverable there with its full "
                        "path."),
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": ("Relative path in your workspace, e.g. 'report.md' or "
                                                       "'env/grid.py'; or the full path of your DESTINATION")},
            "content": {"type": "string"}}, "required": ["path", "content"]}},
    "read_file": {
        "description": "Read a text file from your workspace.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    "list_files": {
        "description": "List the files in your workspace.",
        "parameters": {"type": "object", "properties": {}}},
    "create_pdf": {
        "description": "Render a PDF from Markdown-ish text (headings with #, bullets). Returns the path.",
        "parameters": {"type": "object", "properties": {
            "title": {"type": "string"}, "content": {"type": "string"}}, "required": ["title", "content"]}},
    "classify": {
        "description": "Pick which of several options best fits a question, with a confidence (fast classifier).",
        "parameters": {"type": "object", "properties": {
            "question": {"type": "string"}, "options": {"type": "array", "items": {"type": "string"}}},
            "required": ["question", "options"]}},
    "run_command": {
        "description": "Run a shell command in your workspace (60 s limit). Only for building/testing your files.",
        "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}},
    "ask_user": {
        "description": ("Ask the user a question through Mint and wait for the answer. Only when you truly "
                        "cannot proceed well without it; one clear question."),
        "parameters": {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]}},
    "report_progress": {
        "description": "Tell Mint (and the user) briefly what you are doing now. Use at milestones, not every step.",
        "parameters": {"type": "object", "properties": {"message": {"type": "string"}}, "required": ["message"]}},
}


def _agent_name() -> str:
    import threading
    name = threading.current_thread().name
    return "A helper agent" if not name or name.startswith(("asyncio", "Thread", "ThreadPool")) else name


def schemas(names: list[str]) -> list[dict]:
    return [{"name": n, **SCHEMAS[n]} for n in names if n in SCHEMAS]


# --- implementations ----------------------------------------------------------------

def _real(raw: str) -> Path | None:
    """A full path the model gave (~/... or /Users/...), or None for a workspace-relative one.
    ('/report.md' still means the workspace, as it always did.)"""
    text = raw.strip()
    if text.startswith("~"):
        return Path(os.path.expanduser(text))
    home = str(Path.home())
    if text == home or text.startswith(home + "/") or text.startswith("/Volumes/"):
        return Path(text)
    return None


def _inside(workspace: Path, relative: str) -> Path:
    full = _real(relative)
    target = (full if full is not None else workspace / relative.lstrip("/")).resolve()
    if workspace.resolve() not in (target, *target.parents):
        raise ValueError("outside the workspace")
    return target


def _write(args: dict, workspace: Path, destination) -> str:
    raw, content = str(args["path"]), str(args.get("content", ""))
    full = _real(raw)
    if full is not None and destination is not None and destination.covers(full):
        from mint.agents import deliver
        said = deliver.put(full, content)
        if said.startswith("Wrote"):
            destination.written.append(full)
        return said
    try:
        path = _inside(workspace, raw)
    except ValueError:
        where = (f" The user's destination is {destination}; write there with its full path, or use a path "
                 "relative to your workspace." if destination is not None else
                 " Use a path relative to your workspace; tell Mint in your answer if the user wanted it "
                 "elsewhere.")
        return f"write_file failed: {raw} is outside your workspace ({workspace}).{where}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return f"Wrote {path} ({len(content)} characters)."


def run(name: str, args: dict, workspace: Path, team_root: Path | None = None, destination=None) -> str:
    """`team_root`: the mission folder - read_file and list_files may look anywhere
    in it (teammates' files); writing stays inside the agent's own workspace, except
    the finished result at `destination` (a deliver.Destination the user named)."""
    readable = team_root if team_root is not None and (workspace.resolve() == team_root.resolve()
                                                         or team_root.resolve() in workspace.resolve().parents) \
        else workspace
    try:
        if name == "web_search":
            return web_search(str(args.get("query", "")), int(args.get("max_results") or 6))
        if name == "fetch_url":
            return fetch_url(str(args.get("url", "")), int(args.get("max_chars") or 8000))
        if name == "watch_video":
            from mint.tools import video
            return video.watch_for_agent(str(args.get("source", "")), str(args.get("question", "")), workspace)
        if name == "write_file":
            path = str(args.get("path") or "")
            if os.path.isabs(os.path.expanduser(path)):
                from mint.core import guard  # writing over an existing file outside the workspace: ask
                refused = guard.check_sync("write_file", {"path": path, "mode": "overwrite"}, _agent_name())
                if refused:
                    return refused
            return _write(args, workspace, destination)
        if name == "read_file":
            try:
                path = _inside(workspace, str(args["path"]))
            except ValueError:
                path = _inside(readable, str(args["path"]))
            if not path.exists() and readable is not workspace:
                path = _inside(readable, str(args["path"]))
            if not path.exists():
                return f"No such file: {args['path']}"
            text = path.read_text(errors="replace")
            return text[:20000] + ("\n…(truncated)" if len(text) > 20000 else "")
        if name == "list_files":
            files = [str(p.relative_to(workspace)) for p in sorted(workspace.rglob("*")) if p.is_file()]
            listing = "\n".join(files[:300]) or "(your workspace is empty)"
            if readable is not workspace:
                team_files = [str(p.relative_to(readable)) for p in sorted(readable.rglob("*"))
                              if p.is_file() and workspace.resolve() not in p.resolve().parents]
                if team_files:
                    listing += ("\n\nMission folder (teammates' files, readable; paths from the mission root):\n"
                                + "\n".join(team_files[:200]))
            return listing
        if name == "create_pdf":
            from mint.tools import documents
            return documents.create_pdf(str(args.get("title", "Document")), str(args.get("content", "")),
                                        open_after=False)
        if name == "classify":
            from mint.core import jev
            options = [str(o) for o in args.get("options") or []]
            pick = jev.choose(str(args.get("question", "")), {str(i): o for i, o in enumerate(options)})
            if pick is None:
                return "The classifier is unreachable right now."
            if pick.id is None:
                return f"None of the options fits (confidence {pick.confidence:.2f})."
            return f"{options[int(pick.id)]} (confidence {pick.confidence:.2f})"
        if name == "run_command":
            from mint.core import guard
            why, kind = guard.shell_danger(str(args.get("command") or ""), strict=True)
            if why and guard.wanted(guard.Danger(kind, "x")):
                lines = [ln for ln in str(args["command"]).splitlines()[:8]]
                if not guard.ask(guard.Danger(kind, f"run a command that {why}", lines, mono=True), _agent_name()):
                    return "NOT RUN: the user didn't allow this command. Nothing was changed; don't try another way."
            done = _shell(str(args["command"]), workspace)
            out = (done.stdout + ("\n" + done.stderr if done.stderr else ""))[-6000:]
            return f"exit {done.returncode}\n{out}"
    except subprocess.TimeoutExpired:
        return "The command took longer than 60 s and was stopped."
    except Exception as error:
        return f"{name} failed: {str(error)[:300]}"
    return f"Unknown tool {name}."


def _shell(command: str, workspace, timeout: float = 60) -> subprocess.CompletedProcess:
    """A shell command in its own process group, so a timeout stops everything it started, not only the shell."""
    with subprocess.Popen(command, shell=True, cwd=workspace, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, errors="replace", start_new_session=True) as proc:
        try:
            out, err = proc.communicate(timeout=timeout)
        except BaseException:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            raise
    return subprocess.CompletedProcess(command, proc.returncode, out, err)


DDG_GAP = 1.0              # seconds between two DuckDuckGo requests from this process
DDG_BACKOFF = 600.0        # after a 403 / 202 / 429 (a block): no DuckDuckGo requests for this long
_ddg_lock = threading.Lock()
_ddg_state = {"last": 0.0, "blocked_until": 0.0}


def ddg_blocked() -> float:
    """Seconds left of the back-off after DuckDuckGo blocked this Mac (0 = may search)."""
    return max(0.0, _ddg_state["blocked_until"] - time.monotonic())


def _ddg_block() -> None:
    _ddg_state["blocked_until"] = time.monotonic() + DDG_BACKOFF


def _ddg_wait() -> None:
    """One request at a time, at least DDG_GAP apart (bursts got this Mac blocked, 7 Dec); during a back-off the
    search fails at once so the caller goes to the next source instead of hammering."""
    with _ddg_lock:
        left = ddg_blocked()
        if left > 0:
            raise RuntimeError(f"the search engine blocked this Mac (bot check); not asking again for {left:.0f} s")
        pause = _ddg_state["last"] + DDG_GAP - time.monotonic()
        if pause > 0:
            time.sleep(pause)
        _ddg_state["last"] = time.monotonic()


def web_search(query: str, max_results: int = 6) -> str:
    import httpx

    max_results = max(1, min(10, max_results))
    if os.environ.get("EXA_API_KEY"):
        response = httpx.post("https://api.exa.ai/search", timeout=30,
                              headers={"x-api-key": os.environ["EXA_API_KEY"]},
                              json={"query": query, "numResults": max_results,
                                    "contents": {"text": {"maxCharacters": 600}}})
        response.raise_for_status()
        rows = [(r.get("title", ""), r.get("url", ""), (r.get("text") or "")[:400])
                for r in response.json().get("results", [])]
        return _format(rows, "Exa")
    if os.environ.get("TAVILY_API_KEY"):
        response = httpx.post("https://api.tavily.com/search", timeout=30,
                              json={"api_key": os.environ["TAVILY_API_KEY"], "query": query,
                                    "max_results": max_results, "include_answer": True})
        response.raise_for_status()
        data = response.json()
        rows = [(r.get("title", ""), r.get("url", ""), (r.get("content") or "")[:400]) for r in data.get("results", [])]
        answer = data.get("answer")
        return (f"Answer: {answer}\n\n" if answer else "") + _format(rows, "Tavily")
    # No key: DuckDuckGo's HTML page, then its lite page. (5 Dec: the HTML page answered with a bot check - HTTP
    # 202, no results - so web_search said "No results" for everything; the lite page worked. Bing was tried and
    # dropped: for a client like this it ignores the query and returns unrelated, even explicit, sites.)
    problems = []
    _ddg_wait()
    for search in (_ddg_html, _ddg_lite):
        try:
            rows = search(query, max_results)
        except Exception as error:
            problems.append(f"{search.__name__.strip('_')}: {str(error)[:80]}")
            status = getattr(getattr(error, "response", None), "status_code", None)
            if status in (403, 429) or "HTTP 202" in str(error):       # the status, never digits in the query
                _ddg_block()
                break                          # blocked: the other page will be too
            continue
        if rows:
            return _format(rows[:max_results], "DuckDuckGo")
    if problems:
        # An engine failed: "nothing exists" would be wrong - the search itself didn't work.
        raise RuntimeError("the search engine did not answer (" + "; ".join(problems) + ") - try again shortly")
    return _format([], "DuckDuckGo")


def _get(url: str, **kwargs):
    import httpx
    method = httpx.post if "data" in kwargs else httpx.get
    response = method(url, timeout=15, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.8"},
                      follow_redirects=True, **kwargs)
    response.raise_for_status()
    if response.status_code == 202:
        # DuckDuckGo's bot check comes back as 202 with a page of no results: the search did not run.
        raise RuntimeError("blocked by a bot check (HTTP 202)")
    return response.text


def _answered(text: str, marker: str) -> None:
    """A results page with no results and no "No results" note is not an answer (a bot check, a changed page)."""
    if marker not in text and not re.search(r"No\s+(more\s+)?results", text, re.I):
        raise RuntimeError("the page had no results in it (a bot check or a changed page)")


def _ddg_html(query: str, limit: int) -> list:
    text = _get("https://html.duckduckgo.com/html/", params={"q": query})
    _answered(text, "result__a")
    rows = []
    for match in re.finditer(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>(.*?)'
                             r'(?:<a[^>]+class="result__snippet"[^>]*>(.*?)</a>)', text, re.S):
        href, title, _, snippet = match.groups()
        href = _ddg_target(href)
        if "duckduckgo.com/y.js" in href or not href.startswith("http"):        # ads, odd links
            continue
        rows.append((_strip(title), href, _strip(snippet or "")))
        if len(rows) >= limit:
            break
    return rows


def _ddg_lite(query: str, limit: int) -> list:
    text = _get("https://lite.duckduckgo.com/lite/", data={"q": query})
    _answered(text, "result-link")
    rows = []
    for match in re.finditer(r"<a[^>]+href=\"([^\"]+)\"[^>]*class='result-link'[^>]*>(.*?)</a>(.*?)"
                             r"(?:class='result-snippet'[^>]*>(.*?)</td>|(?=class='result-link')|$)", text, re.S):
        href, title, _, snippet = match.groups()
        href = _ddg_target(href)
        if "duckduckgo.com/y.js" in href or not href.startswith("http"):
            continue
        rows.append((_strip(title), href, " ".join(_strip(snippet or "").split())))
        if len(rows) >= limit:
            break
    return rows


def _ddg_target(href: str) -> str:
    href = html.unescape(href)
    if "uddg=" in href:              # parse_qs decodes it once - decoding again would break %26, %20...
        href = urllib.parse.parse_qs(urllib.parse.urlparse(href).query).get("uddg", [href])[0]
    return "https:" + href if href.startswith("//") else href


def _format(rows, source) -> str:
    if not rows:
        return f"No results ({source})."
    return f"Results ({source}):\n" + "\n".join(f"{i}. {t}\n   {u}\n   {s}" for i, (t, u, s) in enumerate(rows, 1))


def _strip(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def fetch_url(url: str, max_chars: int = 8000) -> str:
    import httpx

    from mint.tools import web_reach
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    try:
        response = web_reach.get(url, timeout=25, headers={"User-Agent": UA})
    except web_reach.Inside as error:
        return str(error)
    if response.status_code >= 400:
        return f"HTTP {response.status_code} for {url}"
    kind = response.headers.get("content-type", "")
    if "html" not in kind and "text" not in kind and "json" not in kind:
        return f"{url} is {kind or 'not text'}; cannot read it as text."
    body, links = response.text, []
    if "html" in kind:
        links = _menu_links(response.text, str(getattr(response, "url", "") or url))
        body = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header)[^>]*>.*?</\1>", " ", body)
        title = re.search(r"(?is)<title[^>]*>(.*?)</title>", response.text)
        body = re.sub(r"(?i)<br\s*/?>|</p>|</h[1-6]>|</li>|</div>", "\n", body)
        body = html.unescape(re.sub(r"<[^>]+>", " ", body))
        body = re.sub(r"[ \t\r\f\v]+", " ", body)
        body = re.sub(r"\n\s*\n+", "\n\n", body).strip()
        if title:
            body = f"# {_strip(title.group(1))}\n\n{body}"
    max_chars = max(500, min(max_chars, 30000))
    # The footer and menu links are inside the same limit: a fifth of it, or whatever the page leaves unused.
    room, kept = max(max_chars // 5, max_chars - len(body)), []
    for line in links:
        if len(line) + 1 <= room:
            kept.append(line)
            room -= len(line) + 1
    tail = "\n\nLinks in the page's footer and menus:\n" + "\n".join(kept) if kept else ""
    max_chars -= len(tail)
    return f"{url}\n\n{body[:max_chars]}" + ("\n…(truncated)" if len(body) > max_chars else "") + tail


def _menu_links(page: str, base: str) -> list[str]:
    """"text -> address" for the links in the footer, menus and header, which fetch_url leaves out of the text
    (where a return policy or a contact page usually is). Footer first."""
    page = re.sub(r"(?is)<!--.*?-->|<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", page)
    rows, seen = [], set()
    for region in ("footer", "nav", "header"):
        for part in re.findall(rf"(?is)<{region}\b[^>]*>(.*?)</{region}>", page):
            for attrs, inner in re.findall(r"(?is)<a\b([^>]*)>(.*?)</a>", part):
                href = re.search(r"""(?is)\bhref\s*=\s*(["'])(.*?)\1""", attrs)
                named = re.search(r"""(?is)\b(?:aria-label|title)\s*=\s*(["'])(.*?)\1""", attrs)
                text = " ".join(_strip(inner).split()) or (html.unescape(named.group(2)) if named else "")
                target = html.unescape(href.group(2)).strip() if href else ""
                if not text or not target or target.startswith(("#", "javascript:", "data:")):
                    continue
                target = urllib.parse.urljoin(base, target)
                if target not in seen and target.startswith(("http://", "https://", "mailto:", "tel:")):
                    seen.add(target)
                    rows.append(f"{text[:80]} -> {target[:300]}")
    return rows


def describe_args(name: str, args: dict) -> str:
    """A short phrase for the HUD: 'searching "…"', 'writing report.md'."""
    if name == "web_search":
        return f"searching “{str(args.get('query', ''))[:40]}”"
    if name == "fetch_url":
        host = urllib.parse.urlparse(str(args.get("url", ""))).netloc or str(args.get("url", ""))[:30]
        return f"reading {host.removeprefix('www.')}"
    if name == "write_file":
        return f"writing {str(args.get('path', ''))[:40]}"
    if name == "read_file":
        return f"reading {str(args.get('path', ''))[:40]}"
    if name == "create_pdf":
        return "making a PDF"
    if name == "watch_video":
        return "watching a video"
    if name == "run_command":
        return f"running {str(args.get('command', ''))[:30]}"
    return name.replace("_", " ")


def safe_json(value) -> str:
    try:
        return json.dumps(value)[:200]
    except Exception:
        return str(value)[:200]
