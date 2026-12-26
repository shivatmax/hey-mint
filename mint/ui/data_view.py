# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The answer panel: what Mint found in an app, as a clean page. The model writes plain Markdown; this file
draws it the same way every time - no layouts made up per answer.

    show({"title": "In progress", "app": "Linear", "markdown": "...", "domains": ["linear.app"]})

Markdown that is understood: # headings, paragraphs, **bold**, *italic*, `code` (drawn as a pill, coloured by
what it says: In Progress blue, Done green, Blocked/Overdue/Urgent red, High orange, In Review/QA purple), lists
(- or 1.), > quotes, --- rules, | tables |, ``` code blocks ```, [links](https://...).

Safe by construction: every character from the model is escaped before any markup is added (the model read
outside data); there is no script anywhere and the page may load nothing (Content-Security-Policy
default-src 'none'); a link becomes clickable only if it is plain ASCII http(s) to one of the app's own sites
(`domains`), anything else stays text. The panel is a WKWebView from the system WebKit (NSBundle by path - no
extra package) with JavaScript off; a clicked link opens in the browser and any other navigation is refused.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
import threading
from pathlib import Path
from urllib.parse import urlsplit

log = logging.getLogger("mint.ui.data_view")

SUPPORT = Path.home() / "Library" / "Application Support" / "Mint"
LAST_FILE = SUPPORT / "views" / "last.json"
MAX_MARKDOWN = 40_000
_last: dict | None = None
_lock = threading.Lock()


# --- the view ----------------------------------------------------------------------------------------------------

def _url(value) -> str:
    value = str(value or "").strip()
    # ASCII only (no look-alike hosts), no backslash (browsers read it as "/", Python's urlsplit doesn't:
    # "https://evil\\@app.com" would open evil), no user@ part, no [ ], no spaces or control characters.
    if (not value.isascii() or not re.match(r"^https?://[^\s<>\"'\\@\[\]\x00-\x1f\x7f]+$", value)
            or len(value) >= 2000):
        return ""
    return value


def allowed_link(url: str, domains) -> str:
    """The link if it may be clicked: a safe URL on one of `domains` (or a subdomain); else ''."""
    url = _url(url)
    if not url:
        return ""
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""
    return url if host and any(host == d or host.endswith("." + d) for d in domains or ()) else ""


def clean(view) -> dict | None:
    if not isinstance(view, dict):
        return None
    markdown = str(view.get("markdown") or "").replace("\r", "")[:MAX_MARKDOWN].strip()
    if not markdown:
        return None
    title = " ".join(str(view.get("title") or "").split())[:100] or "What Mint found"
    domains = [str(d).lower().strip() for d in (view.get("domains") or []) if str(d).strip()][:20]
    return {"title": title, "app": " ".join(str(view.get("app") or "").split())[:40], "markdown": markdown,
            "domains": domains}


# --- Markdown -> HTML (everything escaped first) -----------------------------------------------------------------

TONES = (("red", ("blocked", "overdue", "urgent", "failed", "canceled", "cancelled", "error", "bug", "late")),
         ("green", ("done", "completed", "complete", "merged", "shipped", "closed", "resolved", "released")),
         ("purple", ("review", "qa", "testing", "peer-review")),
         ("orange", ("high", "due today", "due soon", "waiting", "pending", "medium")),
         ("blue", ("in progress", "started", "active", "doing", "open")),
         ("gray", ("todo", "to do", "backlog", "low", "triage", "unstarted", "none")))


def tone(text: str) -> str:
    low = text.lower()
    for name, words in TONES:
        if any(re.search(rf"(^|[^a-z]){re.escape(w)}([^a-z]|$)", low) for w in words):
            return name
    return "plain"


def _inline(raw: str, domains) -> str:
    keep: list[str] = []

    def hold(fragment: str) -> str:
        keep.append(fragment)
        return f"\x00{len(keep) - 1}\x00"
    text = raw.replace("\x00", "")
    # code spans first (their insides are never markup), as pills
    text = re.sub(r"`([^`\n]{1,120})`",
                  lambda m: hold(f'<span class="pill {tone(m.group(1))}">{html.escape(m.group(1))}</span>'), text)

    def expand(text_: str) -> str:              # held fragments are already safe HTML
        for _ in range(4):
            if "\x00" not in text_:
                break
            text_ = re.sub(r"\x00(\d+)\x00", lambda m: keep[int(m.group(1))], text_)
        return text_

    def link(m):
        label, url = m.group(1), allowed_link(m.group(2), domains)
        inner = expand(html.escape(label))     # a `pill` inside the label keeps its text
        return hold(f'<a href="{html.escape(url, quote=True)}">{inner}</a>' if url else inner)
    text = re.sub(r"\[([^\]\n]{1,300})\]\(([^)\s]{1,2000})\)", link, text)
    text = html.escape(text, quote=True)
    text = re.sub(r"\*\*([^*\n]{1,400}?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<![*\w])\*([^*\n]{1,400}?)\*(?![*\w])", r"<i>\1</i>", text)
    text = re.sub(r"(?<![\w])_([^_\n]{1,400}?)_(?![\w])", r"<i>\1</i>", text)
    return expand(text)


def _cells(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|"):
        line = line[:-1]
    return [c.strip() for c in line.split("|")]


def markdown_html(md: str, domains=()) -> str:
    lines = md.split("\n")
    out: list[str] = []
    i = 0
    para: list[str] = []
    lists: list[str] = []                       # open list tags

    def flush_para():
        if para:
            out.append("<p>" + "<br>".join(_inline(p, domains) for p in para) + "</p>")
            para.clear()

    def close_lists():
        while lists:
            out.append(f"</{lists.pop()}>")

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            flush_para(), close_lists()
            body = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                body.append(lines[i])
                i += 1
            out.append(f"<pre>{html.escape(chr(10).join(body))}</pre>")
            i += 1
            continue
        if not stripped:
            flush_para(), close_lists()
            i += 1
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            flush_para(), close_lists()
            level = min(len(heading.group(1)) + 1, 4)      # the page's own title is the h1
            out.append(f"<h{level}>{_inline(heading.group(2), domains)}</h{level}>")
            i += 1
            continue
        if re.match(r"^(-{3,}|\*{3,}|_{3,})$", stripped):
            flush_para(), close_lists()
            out.append("<hr>")
            i += 1
            continue
        if "|" in stripped and i + 1 < len(lines) and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
            flush_para(), close_lists()
            head = _cells(stripped)
            rows = []
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_cells(lines[i]))
                i += 1
            table = "<table><tr>" + "".join(f"<th>{_inline(c, domains)}</th>" for c in head) + "</tr>"
            for r in rows[:300]:
                cells = []
                for c in r[:len(head) or None]:
                    short = ' class="short"' if len(c) <= 18 else ""      # dates and tags stay on one line
                    cells.append(f"<td{short}>{_inline(c, domains)}</td>")
                table += "<tr>" + "".join(cells) + "</tr>"
            out.append(f'<div class="tablewrap">{table}</table></div>')
            continue
        item = re.match(r"^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$", line)
        if item:
            flush_para()
            kind = "ol" if item.group(2)[0].isdigit() else "ul"
            depth = 2 if len(item.group(1).replace("\t", "  ")) >= 2 else 1
            while len(lists) > depth or (len(lists) == depth and lists[-1] != kind):
                out.append(f"</{lists.pop()}>")
            while len(lists) < depth:
                out.append(f"<{kind}>")
                lists.append(kind)
            out.append(f"<li>{_inline(item.group(3), domains)}</li>")
            i += 1
            continue
        if stripped.startswith(">"):
            flush_para(), close_lists()
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].strip())
                i += 1
            out.append("<blockquote>" + "<br>".join(_inline(q, domains) for q in quote) + "</blockquote>")
            continue
        close_lists()
        para.append(stripped)
        i += 1
    flush_para()
    close_lists()
    return "\n".join(out)


CSS = """
:root{--bg:#f7f7f8;--card:#fff;--fg:#17181c;--muted:#6b7280;--line:#e5e7eb;--soft:#f0f1f3;--accent:#10b981}
@media (prefers-color-scheme:dark){:root{--bg:#18191c;--card:#202125;--fg:#ececef;--muted:#9aa1ad;--line:#2f3137;
--soft:#2a2b30;--accent:#34d399}}
*{box-sizing:border-box}html,body{margin:0;background:var(--bg);color:var(--fg);
font:14.5px/1.55 -apple-system,BlinkMacSystemFont,"SF Pro Text",sans-serif;-webkit-font-smoothing:antialiased}
main{max-width:860px;margin:0 auto;padding:34px 30px 40px}
.app{font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--accent)}
h1{font-size:25px;line-height:1.2;margin:4px 0 18px;letter-spacing:-.015em}
h2{font-size:17px;margin:26px 0 10px}h3{font-size:15px;margin:20px 0 8px}h4{font-size:13px;margin:16px 0 6px;
color:var(--muted);text-transform:uppercase;letter-spacing:.05em}
p{margin:0 0 12px}b{font-weight:650}
ul,ol{margin:0 0 14px;padding-left:22px}li{margin:5px 0}li::marker{color:var(--muted)}
blockquote{margin:0 0 14px;padding:10px 14px;border-left:3px solid var(--accent);background:var(--card);
border-radius:0 10px 10px 0;color:var(--fg)}
hr{border:0;border-top:1px solid var(--line);margin:22px 0}
a{color:#3b82f6;text-decoration:none}a:hover{text-decoration:underline}
pre{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px;overflow:auto;
font:12.5px/1.45 ui-monospace,Menlo,monospace}
.tablewrap{overflow-x:auto;margin:0 0 16px;border:1px solid var(--line);border-radius:12px;background:var(--card)}
table{border-collapse:collapse;width:100%;font-size:13.5px}th{text-align:left;font-size:11.5px;font-weight:650;
color:var(--muted);text-transform:uppercase;letter-spacing:.04em;padding:9px 12px;border-bottom:1px solid var(--line)}
td{padding:9px 12px;border-top:1px solid var(--line);vertical-align:top}td.short{white-space:nowrap}tr:nth-child(2) td{border-top:0}
.pill{display:inline-block;font-size:11.5px;font-weight:650;line-height:1.5;padding:1px 8px;border-radius:999px;
background:var(--soft);color:var(--muted);white-space:nowrap}
.pill.blue{background:rgba(59,130,246,.15);color:#3b82f6}.pill.green{background:rgba(16,185,129,.15);color:#10b981}
.pill.red{background:rgba(239,68,68,.15);color:#ef4444}.pill.orange{background:rgba(245,158,11,.17);color:#d97706}
.pill.purple{background:rgba(139,92,246,.15);color:#8b5cf6}.pill.gray{background:var(--soft);color:var(--muted)}
.pill.plain{font:12px ui-monospace,Menlo,monospace;color:var(--fg)}
"""


def render(view: dict) -> str:
    """The page for a clean() view. No script anywhere; the policy forbids loading anything."""
    return ("<!doctype html><html><head><meta charset='utf-8'>"
            "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; style-src 'unsafe-inline'\">"
            f"<style>{CSS}</style></head><body><main>"
            + (f'<div class="app">{html.escape(view["app"])}</div>' if view.get("app") else "")
            + f"<h1>{html.escape(view['title'])}</h1>"
            + markdown_html(view["markdown"], view.get("domains") or ()) + "</main></body></html>")


# --- the panel ---------------------------------------------------------------------------------------------------

_panel = None
_web = None
_nav = None


_described = False


def _describe_handler() -> None:
    """Tell PyObjC the shape of WebKit's decisionHandler block. Always, before the delegate class exists - not
    only when this file loads WebKit: inside Mint something else has loaded it already, the block was then a bare
    pointer, calling it raised, and the exception inside WebKit's callback aborted Mint (4 Dec, signal 6)."""
    global _described
    if _described:
        return
    import objc
    objc.registerMetaDataForSelector(
        b"NSObject", b"webView:decidePolicyForNavigationAction:decisionHandler:",
        {"arguments": {4: {"callable": {"retval": {"type": b"v"},
                                        "arguments": {0: {"type": b"^v"}, 1: {"type": b"q"}}}}}})
    _described = True


def _webkit():
    import objc
    _describe_handler()
    try:
        return objc.lookUpClass("WKWebView"), objc.lookUpClass("WKWebViewConfiguration")
    except objc.nosuchclass_error:
        from Foundation import NSBundle  # NSBundle, not objc's bundle loader (it wraps every class)
        NSBundle.bundleWithPath_("/System/Library/Frameworks/WebKit.framework").load()
        return objc.lookUpClass("WKWebView"), objc.lookUpClass("WKWebViewConfiguration")


def opens(url: str, navigation_type: int) -> str:
    """What a navigation does: 'browser' (a clicked http(s) link), 'load' (our own page), 'refuse'."""
    if navigation_type == 0:                       # WKNavigationTypeLinkActivated
        return "browser" if _url(url) else "refuse"
    return "load" if url in ("", "about:blank") or url.startswith("about:") else "refuse"


def _delegate():
    global _nav
    if _nav is not None:
        return _nav
    _describe_handler()
    from Foundation import NSObject

    class MintViewNav(NSObject):
        def webView_decidePolicyForNavigationAction_decisionHandler_(self, web, action, handler):
            try:
                url = str(action.request().URL().absoluteString() or "")
                what = opens(url, int(action.navigationType()))
            except Exception:
                what = "refuse"
            try:                                 # nothing may escape into WebKit: an exception there aborts Mint
                if what == "browser":
                    from AppKit import NSWorkspace
                    from Foundation import NSURL
                    NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(url))
                handler(1 if what == "load" else 0)
            except Exception:
                log.exception("data view navigation")

        def panelWillClose_(self, note):
            _let_go(note.object())

    _nav = MintViewNav.alloc().init()
    return _nav


def _let_go(panel) -> None:
    """Closed: the web view goes too. Kept, it left WebKit's display clock running, ~100 wake-ups a second for as long
    as Mint ran (22 Dec 2026). "Show it again" builds a new one."""
    global _panel, _web
    if panel is not _panel:
        return
    web, _panel, _web = _web, None, None
    from Foundation import NSNotificationCenter
    NSNotificationCenter.defaultCenter().removeObserver_name_object_(_delegate(), None, panel)
    if web is not None:
        web.stopLoading()
        web.setNavigationDelegate_(None)
        panel.setContentView_(None)


def _present(view: dict) -> None:
    """Main thread."""
    global _panel, _web
    from AppKit import (
        NSApp,
        NSBackingStoreBuffered,
        NSPanel,
        NSScreen,
        NSWindowStyleMaskClosable,
        NSWindowStyleMaskFullSizeContentView,
        NSWindowStyleMaskMiniaturizable,
        NSWindowStyleMaskResizable,
        NSWindowStyleMaskTitled,
        NSWindowWillCloseNotification,
    )
    from Foundation import NSMakeRect, NSNotificationCenter
    WKWebView, WKWebViewConfiguration = _webkit()
    if _panel is None:
        frame = NSScreen.mainScreen().visibleFrame()
        w, h = min(820, frame.size.width - 80), min(700, frame.size.height - 80)
        rect = NSMakeRect(frame.origin.x + (frame.size.width - w) / 2, frame.origin.y + (frame.size.height - h) / 2,
                          w, h)
        style = (NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
                 | NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskFullSizeContentView)
        _panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(rect, style, NSBackingStoreBuffered,
                                                                              False)
        _panel.setTitlebarAppearsTransparent_(True)
        _panel.setReleasedWhenClosed_(False)
        _panel.setFloatingPanel_(False)
        _panel.setHidesOnDeactivate_(False)
        _panel.setMinSize_((420, 320))
        _panel.setFrameAutosaveName_("MintDataView")
        config = WKWebViewConfiguration.alloc().init()
        try:
            config.defaultWebpagePreferences().setAllowsContentJavaScript_(False)
        except Exception:
            log.debug("javascript switch", exc_info=True)
        _web = WKWebView.alloc().initWithFrame_configuration_(_panel.contentView().bounds(), config)
        _web.setAutoresizingMask_(18)              # width + height
        _web.setNavigationDelegate_(_delegate())
        _panel.setContentView_(_web)
        NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            _delegate(), "panelWillClose:", NSWindowWillCloseNotification, _panel)
    _panel.setTitle_(view["title"])
    _web.loadHTMLString_baseURL_(render(view), None)
    _panel.makeKeyAndOrderFront_(None)
    NSApp.activateIgnoringOtherApps_(True)


def show(raw) -> bool:
    """Show a view (from any thread). False when there was nothing to show."""
    global _last
    view = clean(raw)
    if view is None:
        return False
    with _lock:
        _last = view
    try:                                         # what an app holds: readable by this user only
        LAST_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(LAST_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(view, ensure_ascii=False))
    except OSError:
        pass
    try:
        from PyObjCTools import AppHelper
        AppHelper.callAfter(_safe_present, view)
    except Exception:
        log.exception("data view")
        return False
    return True


def _safe_present(view: dict) -> None:
    try:
        _present(view)
    except Exception:
        log.exception("data view panel")


def last() -> dict | None:
    with _lock:
        if _last is not None:
            return _last
    try:
        return clean(json.loads(LAST_FILE.read_text()))
    except (OSError, ValueError):
        return None


def show_again() -> str:
    view = last()
    if view is None:
        return "There is no view to show again yet."
    show(view)
    return f"Showing “{view['title']}” again."
