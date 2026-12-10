# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""meeting_active: who is speaking, according to the call window itself (Google Meet in the user's own Chrome).

While Mint records a Google Meet call it can read which participant's tile shows the "speaking" indicator, and write
one line to `active.jsonl` in the meeting folder each time that changes: {"t": seconds from the recording's start,
"names": [who is speaking]}. After the call `meeting_speakers` lines this up with the voices it found in the call audio,
and a voice gets the name of the tile that lit up while it spoke. Nothing is guessed: if the indicator is missing or
mixed up, the two do not line up and no name is given.

Cost and consent
- Only while a Meet call is being recorded, and only when Chrome is already allowed to be controlled by Mint (the
  bridge holds the connection the user allowed). It never makes Chrome ask "Allow remote debugging?" for this; with no
  connection there is simply no timeline.
- Event-driven inside the page: a 500 ms check that only writes when the set of speakers changes. Mint reads what
  piled up every few seconds with one call (about 0.2 a second). When the recording ends the page script is removed.
- Names stay in the meeting folder on this Mac, like the transcript.
Zoom and Teams are not read (no stable, cheap way to read their active speaker).
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path

log = logging.getLogger("mint.tools.meeting_active")

FILE = "active.jsonl"
POLL = 4.0                  # seconds between reads of what the page noted (one CDP call each)
RECHECK = 20.0                # seconds between checks that the tab read is still this call
RETRY = 20.0                # seconds between tries to find and attach to the call's tab
MEET_URL = re.compile(r"^https://meet\.google\.com/[a-z]{3,4}-[a-z]{3,4}-[a-z]{3,4}", re.I)

# Runs in the call's page. Participant tiles carry data-participant-id; the speaking indicator is an animated element
# inside the tile (the bars) - found by its running CSS animation, not by a class name that Meet renames. The user's
# own tile ("You") is skipped: the microphone track already is the user.
SCRIPT = r"""(() => {
  if (window.__mintSpk) return 1;
  const log = []; window.__mintSpk = log; let last = null;
  window.__mintSpkDrain = Date.now();
  const nameOf = (t) => {
    let s = '';
    const c = t.querySelector('[data-self-name]'); if (c) s = c.textContent || '';
    if (!s) { const n = t.querySelector('.notranslate'); if (n) s = n.textContent || ''; }
    if (!s) s = t.getAttribute('aria-label') || '';
    return s.replace(/\s+/g, ' ').trim().slice(0, 60);
  };
  const speaking = (t) => {
    for (const el of t.querySelectorAll('*')) {
      const tag = el.tagName;
      if (tag === 'VIDEO' || tag === 'IMG' || tag === 'CANVAS') continue;
      const a = getComputedStyle(el).animationName;
      if (a && a !== 'none') return true;
    }
    return false;
  };
  const sample = () => {
    if (Date.now() - window.__mintSpkDrain > 30000) {      // Mint is gone: stop on our own
      clearInterval(window.__mintSpkTimer); delete window.__mintSpk; return;
    }
    const now = [];
    for (const t of document.querySelectorAll('[data-participant-id]')) {
      const n = nameOf(t);
      if (!n || /\(you\)$/i.test(n) || /^you$/i.test(n)) continue;
      if (speaking(t)) now.push(n);
    }
    now.sort();
    const key = now.join('|');
    if (key !== last) { last = key; log.push([Date.now(), now]); if (log.length > 5000) log.splice(0, 1000); }
  };
  window.__mintSpkTimer = setInterval(sample, 500);
  return 1;
})()"""
DRAIN = "(() => { const l = window.__mintSpk; window.__mintSpkDrain = Date.now(); return l ? JSON.stringify(l.splice(0)) : null; })()"
REMOVE = "(() => { clearInterval(window.__mintSpkTimer); delete window.__mintSpk; delete window.__mintSpkDrain; return 1; })()"


_STATE = re.compile(r"\s*(?:[,(\-\u2013\u2014]\s*|\bis\s+)(?:\(?(?:muted|unmuted|presenting|pinned|speaking|host|"
                    r"co-?host|you|raised hand|hand raised|camera off)\)?\s*)+\)?\s*$", re.I)


def clean_name(raw: str) -> str:
    """A tile's name without the state words some labels add ("Jo Park (muted)", "Jo Park, presenting")."""
    name = " ".join(str(raw or "").split())
    while True:
        shorter = _STATE.sub("", name).strip()
        if shorter == name or not shorter:
            return name
        name = shorter


def path(folder) -> Path:
    return Path(folder) / FILE


def read(folder) -> list[tuple[float, float, frozenset[str]]]:
    """active.jsonl -> [(start, end, {names speaking})] in recording seconds: each line holds until the next one (the
    last until an "end" line, or 5 s). [] when there is no file."""
    try:
        lines = [json.loads(x) for x in path(folder).read_text().splitlines() if x.strip()]
    except (OSError, ValueError):
        return []
    points = sorted((float(x["t"]), [clean_name(n) for n in x.get("names") or [] if clean_name(n)], bool(x.get("end")))
                    for x in lines if isinstance(x, dict) and "t" in x)
    out = []
    for k, (t, names, _end) in enumerate(points):
        if not names:
            continue
        stop = points[k + 1][0] if k + 1 < len(points) else t + 5.0
        if stop > t:
            out.append((t, stop, frozenset(names)))
    return out


def _append(folder, rows) -> None:
    if not rows:
        return
    fd = os.open(str(path(folder)), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a") as handle:
        for row in rows:
            handle.write(json.dumps(row) + "\n")


def _code(url: str) -> str:
    m = MEET_URL.match(str(url or ""))
    return m.group(0).lower().rsplit("/", 1)[-1] if m else ""


def pick_page(pages, hint_title: str = "", hint_url: str = ""):
    """The Meet tab that is this call: its meeting code is the hint's, or its title is the call's title; the only Meet
    tab when there is one. None when several are open and nothing says which (a wrong call's names are worse than none)."""
    meet = [p for p in pages if p.get("type") == "page" and MEET_URL.match(str(p.get("url") or ""))]
    code = _code(hint_url)
    if code:
        same = [p for p in meet if _code(p["url"]) == code]
        if len(same) == 1:
            return same[0]
    title = " ".join(str(hint_title or "").split()).casefold()
    if title:
        same = [p for p in meet if " ".join(str(p.get("title") or "").split()).casefold() == title]
        if len(same) == 1:
            return same[0]
    return meet[0] if len(meet) == 1 else None


def hint_for(tabs, known_urls=()) -> tuple[str, str]:
    """(url, title) of the tab that is this call, or ("", "") when that is not certain: the only Meet tab open, or the
    one whose meeting code is a code known for the recording (the calendar event's link). `tabs`: [(url, title)]."""
    meet = [(u, t) for u, t in tabs if MEET_URL.match(str(u or ""))]
    codes = {_code(u) for u in known_urls if _code(u)}
    if len(meet) == 1 and (not codes or _code(meet[0][0]) in codes):
        return meet[0]
    same = [(u, t) for u, t in meet if _code(u) in codes]
    return same[0] if len(same) == 1 else ("", "")


def _attach(hint_url: str = "", hint_title: str = ""):
    """(browser, tab) for the call's tab in the user's Chrome, without ever making Chrome ask for permission; None
    when that is not possible now."""
    from mint.tools import cdp
    if cdp.needs_allow():
        return None
    browser = cdp.get("chrome")
    infos = browser.call("Target.getTargets").get("targetInfos", [])
    pick = pick_page(infos, hint_title, hint_url)
    if pick is None:
        return None
    session = browser.call("Target.attachToTarget", {"targetId": pick["targetId"], "flatten": True})["sessionId"]
    return browser, cdp.Tab(browser, pick["targetId"], session)


class Sampler:
    """Reads the speaking indicator of a Meet call into active.jsonl until stop(). `started` is time.time() when the
    recording's clock began; `attach` (tests) replaces the way the tab is found."""

    def __init__(self, folder, started: float, hint_url: str = "", attach=None, hint_title: str = "") -> None:
        self.folder, self.started, self.hint, self.hint_title = Path(folder), float(started), hint_url, hint_title
        self.target = None
        self._attach = attach or _attach
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.tab = None
        self.browser = None
        self.lines = 0

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True, name="meeting-active")
        self._thread.start()

    def stop(self, wait: float = 3.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(wait)

    def _run(self) -> None:
        try:
            checked = time.monotonic()
            while not self._stop.is_set():
                if self.tab is not None and time.monotonic() - checked >= RECHECK:
                    checked = time.monotonic()
                    if not self.still_the_call():
                        self.poll()
                        self._drop()                            # another call's tab, or this one ended
                if self.tab is None:
                    self._connect()
                    if self.tab is None:
                        self._stop.wait(RETRY)
                        continue
                if not self.poll():
                    self._drop()
                self._stop.wait(POLL)
        except Exception:
            log.info("speaker timeline stopped", exc_info=True)
        finally:
            self._finish()

    def _connect(self) -> None:
        try:
            found = self._attach(self.hint, self.hint_title)
            if not found:
                return
            self.browser, tab = found
            self.target = getattr(tab, "target", None)
            tab.call("Runtime.evaluate", {"expression": SCRIPT, "returnByValue": True}, timeout=5)
            self.tab = tab
        except Exception:
            log.debug("no call tab to read", exc_info=True)
            self.tab = None

    def still_the_call(self) -> bool:
        """The tab being read is still the one tab that is this call (tabs open and close, a second call starts)."""
        try:
            infos = self.browser.call("Target.getTargets").get("targetInfos", [])
        except Exception:
            return False
        pick = pick_page(infos, self.hint_title, self.hint)
        return pick is not None and pick["targetId"] == self.target

    def poll(self) -> bool:
        """Read what the page noted since last time and write it down. False when the page is gone."""
        try:
            answer = self.tab.call("Runtime.evaluate", {"expression": DRAIN, "returnByValue": True}, timeout=5)
            value = (answer.get("result") or {}).get("value")
        except Exception:
            return False
        if value is None:
            return False                                    # the page was reloaded: its script is gone
        rows = []
        for ms, names in json.loads(value):
            rows.append({"t": round(float(ms) / 1000 - self.started, 2), "names": [str(n)[:40] for n in names[:6]]})
        try:
            _append(self.folder, rows)
            self.lines += len(rows)
        except OSError:
            log.debug("active.jsonl", exc_info=True)
        return True

    def _drop(self) -> None:
        tab, self.tab = self.tab, None
        try:
            if tab is not None:
                self.browser.call("Target.detachFromTarget", {"sessionId": tab.session})
        except Exception:
            pass

    def _finish(self) -> None:
        if self.tab is not None:
            self.poll()
            try:
                self.tab.call("Runtime.evaluate", {"expression": REMOVE, "returnByValue": True}, timeout=3)
            except Exception:
                pass
        self._drop()
        if self.lines:
            try:
                _append(self.folder, [{"t": round(time.time() - self.started, 2), "names": [], "end": True}])
            except OSError:
                pass


def wanted(call: dict) -> bool:
    """True when the call being recorded is a Google Meet call in Chrome (the call's app key is "<browser>:<site>")."""
    key = str((call or {}).get("app") or "").lower()
    return key.startswith("com.google.chrome:") and "meet.google.com" in key
