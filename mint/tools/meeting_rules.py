# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Auto-record rules per app / site: "auto record all Slack calls", "never record WhatsApp", "ask me for Teams",
"record every standup".

Modes (what Mint does when a call of that kind starts):
  auto   start recording by itself        ask    offer it (today's behaviour)        never  do nothing

How a mode is chosen, `decide(key, event)`:
  1. a calendar-event rule (the event's title has the words) - `meeting_event_rules`
  2. the rule of the app / site the call is on - `meeting_rules`  (key_for() gives the key)
  3. no explicit rule: the old global switches. `meeting_auto_record` True -> auto; else `meeting_offer` False ->
     never (the user turned offers off, so nothing is offered or recorded); else ask.
  An EXPLICIT rule always wins over the old switches, so "ask me for Teams" holds even with auto-record on.
  Consent safety: an "auto" for an event with people outside the organisation (event["external"]) becomes "ask"
  while `meeting_external_ask` (default True) is on.

Also here: the ignore list (apps that are "not a meeting"), the audit log of what Mint did and why, and the
one-line consent note.

New prefs (read with fallbacks, no DEFAULTS entry needed): meeting_rules {key: mode}, meeting_event_rules
[{"match","mode"}], meeting_external_ask True, meeting_ignored_apps [], meeting_consent_note False.
"""

from __future__ import annotations

import difflib
import json
import logging
import os
import re
import threading
import time
from urllib.parse import urlparse

try:
    from mint.core import prefs
except ImportError:  # pragma: no cover - flat layout
    from mint.core import prefs

log = logging.getLogger("mint.tools.meeting_rules")

SUPPORT = os.path.expanduser("~/Library/Application Support/Mint")
AUDIT_FILE = "meetings-audit.jsonl"
AUDIT_MAX = 2000

MODES = ("auto", "ask", "never")
MODE_WORDS = {"auto": "recorded automatically", "ask": "offered (you are asked first)", "never": "never recorded"}

# key -> label, in the order Settings shows them.
KNOWN = {
    "slack": "Slack huddles", "teams": "Microsoft Teams", "google_meet": "Google Meet", "zoom": "Zoom",
    "whatsapp": "WhatsApp", "facetime": "FaceTime", "discord": "Discord", "webex": "Webex",
    "telegram": "Telegram", "skype": "Skype", "gotomeeting": "GoTo Meeting", "ringcentral": "RingCentral",
    "around": "Around", "tuple": "Tuple", "jitsi": "Jitsi", "whereby": "Whereby",
    "other_app": "Any other app", "other_site": "Any other website",
}
GENERIC = ("other_app", "other_site")

# App names / bundle ids (lower case, substring) per key. Short words are matched as whole words instead.
_APP_SUBSTR = (
    ("slack", "slack"), ("teams", "microsoft.teams"), ("teams", "microsoft teams"), ("zoom", "zoom"),
    ("facetime", "facetime"), ("facetime", "avconferenced"), ("whatsapp", "whatsapp"), ("discord", "discord"),
    ("webex", "webex"), ("webex", "cisco-systems.spark"), ("telegram", "telegram"), ("skype", "skype"),
    ("gotomeeting", "gotomeeting"), ("gotomeeting", "goto meeting"), ("ringcentral", "ringcentral"),
    ("jitsi", "jitsi"), ("whereby", "whereby"), ("google_meet", "google meet"), ("google_meet", "googlemeet"),
    ("google_meet", "kjgfgldnnfoeklkmfkjfagphfepbbdan"),
)
_APP_WORDS = (("teams", "teams"), ("around", "around"), ("tuple", "tuple"), ("google_meet", "gmeet"),
              ("webex", "spark"))

# URL host (and path) patterns.
_URL_RULES = (
    ("google_meet", r"(^|\.)meet\.google\.com$", ""), ("teams", r"(^|\.)teams\.(microsoft|live)\.com$", ""),
    ("zoom", r"(^|\.)zoom\.us$", ""), ("slack", r"(^|\.)slack\.com$", ""), ("whereby", r"(^|\.)whereby\.com$", ""),
    ("jitsi", r"(^|\.)(meet\.jit\.si|jitsi\.[a-z.]+)$", ""), ("webex", r"(^|\.)webex\.com$", ""),
    ("discord", r"(^|\.)discord(app)?\.com$", ""), ("gotomeeting", r"(^|\.)gotomeet(ing)?\.com$", ""),
    ("ringcentral", r"(^|\.)ringcentral\.com$", ""), ("around", r"(^|\.)around\.co$", ""),
    ("whatsapp", r"(^|\.)web\.whatsapp\.com$", ""), ("telegram", r"(^|\.)(web\.)?telegram\.org$", ""),
    ("skype", r"(^|\.)(web\.)?skype\.com$", ""),
)

# Words people say -> key (lower case). "all calls" etc. are handled separately.
ALIASES = {
    "slack": "slack", "slack huddle": "slack", "slack huddles": "slack", "huddle": "slack", "huddles": "slack",
    "teams": "teams", "team": "teams", "microsoft teams": "teams", "ms teams": "teams", "msteams": "teams",
    "google meet": "google_meet", "gmeet": "google_meet", "g meet": "google_meet", "meet": "google_meet",
    "meets": "google_meet", "google meets": "google_meet", "hangouts": "google_meet",
    "zoom": "zoom", "zoom calls": "zoom", "whatsapp": "whatsapp", "whats app": "whatsapp", "wa": "whatsapp",
    "facetime": "facetime", "face time": "facetime", "discord": "discord", "webex": "webex",
    "cisco webex": "webex", "telegram": "telegram", "skype": "skype", "gotomeeting": "gotomeeting",
    "goto meeting": "gotomeeting", "go to meeting": "gotomeeting", "goto": "gotomeeting",
    "ringcentral": "ringcentral", "ring central": "ringcentral", "around": "around", "tuple": "tuple",
    "jitsi": "jitsi", "jitsi meet": "jitsi", "whereby": "whereby",
    "other app": "other_app", "other apps": "other_app", "any other app": "other_app", "any other apps": "other_app",
    "other site": "other_site", "other sites": "other_site", "any other site": "other_site",
    "other website": "other_site", "other websites": "other_site", "any other website": "other_site",
    "browser": "other_site", "browser calls": "other_site", "websites": "other_site",
}
ALL_WORDS = {"all", "all calls", "all call", "all meetings", "all meeting", "everything", "every call",
             "every meeting", "all apps", "all of them", "any call", "any meeting", "all my calls",
             "all my meetings", "everywhere"}

_MODE_WORDS = {
    "auto": "auto", "always": "auto", "always record": "auto", "record": "auto", "automatic": "auto",
    "automatically": "auto", "yes": "auto", "on": "auto",
    "ask": "ask", "offer": "ask", "prompt": "ask", "ask me": "ask", "ask first": "ask", "default": "ask",
    "never": "never", "no": "never", "off": "never", "dont": "never", "don't": "never", "do not": "never",
    "stop": "never", "none": "never", "skip": "never", "never record": "never",
}

# Whole words (names and the parts of bundle ids) that mean "a browser". Never prefixes: Dialpad is not Dia.
BROWSERS = ("chrome", "safari", "firefox", "arc", "brave", "edge", "opera", "vivaldi", "chromium", "dia",
            "orion", "duckduckgo", "webkit", "thebrowser", "edgemac", "microsoftedge", "chromecanary")
_BROWSER_PARTS = ("chrome", "safari", "firefox")  # distinctive enough to match inside a longer name

# Labels are ASCII (punycode labels start xn--); the last one is letters or a punycode TLD (.xn--p1ai = .rf).
_DOMAIN = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,24}|xn--[a-z0-9-]{2,59})$")
_lock = threading.RLock()


# --- helpers ------------------------------------------------------------------------------------------------

def _norm(text) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def _rules() -> dict:
    raw = prefs.get("meeting_rules")
    if not isinstance(raw, dict):
        return {}
    return {str(k): v for k, v in raw.items() if v in MODES}


def _save_rules(rules: dict) -> None:
    prefs.set("meeting_rules", dict(rules))


def _event_rules() -> list[dict]:
    raw = prefs.get("meeting_event_rules")
    out = []
    for r in raw if isinstance(raw, list) else []:
        if isinstance(r, dict) and str(r.get("match") or "").strip() and r.get("mode") in MODES:
            out.append({"match": str(r["match"]).strip(), "mode": r["mode"]})
    return out


def label(key: str) -> str:
    if key.startswith("site:"):
        return _unicode_host(key[5:])
    return KNOWN.get(key, key)


def custom_sites() -> list[str]:
    """Domains the user added a rule for."""
    return sorted(k[5:] for k in _rules() if k.startswith("site:"))


def host_of(text: str) -> str:
    """The lower-case host of a URL or a bare domain ("" when it is neither)."""
    raw = str(text or "").strip().lower()
    if not raw:
        return ""
    parsed = urlparse(raw if "://" in raw else "//" + raw)
    try:
        host = (parsed.hostname or "").strip(".")
    except ValueError:
        return ""
    if host and not host.isascii():  # an internationalised name (пример.рф) -> punycode, how it is stored
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            return ""
    return host


def _unicode_host(host: str) -> str:
    """The readable form of a stored (punycode) domain."""
    if "xn--" not in host:
        return host
    try:
        return host.encode("ascii").decode("idna")
    except UnicodeError:
        return host


def _is_domain(host: str) -> bool:
    return bool(_DOMAIN.match(host))


def _site_key_for_host(host: str) -> str:
    best = ""
    for domain in custom_sites():  # the most specific (longest) rule wins
        if (host == domain or host.endswith("." + domain)) and len(domain) > len(best):
            best = domain
    return "site:" + best if best else ""


# --- key_for ------------------------------------------------------------------------------------------------

def _key_for_url(url: str) -> str:
    host = host_of(url)
    if not host:
        return ""
    for key, pattern, _ in _URL_RULES:
        if re.search(pattern, host):
            return key
    return ""


def _key_for_app(name: str) -> str:
    low = _norm(name)
    if not low:
        return ""
    if is_browser(low):
        return ""
    for key, part in _APP_SUBSTR:
        if part in low:
            return key
    words = set(re.split(r"[^a-z0-9]+", low))
    for key, word in _APP_WORDS:
        if word in words:
            return key
    return ""


def is_browser(app: str) -> bool:
    low = _norm(app)
    if not low:
        return False
    return bool(set(re.split(r"[^a-z0-9]+", low)) & set(BROWSERS)) or any(p in low for p in _BROWSER_PARTS)


def key_for(caller_app_name: str | None, tab_url: str | None = None) -> str:
    """The rule key of a call: from the tab's URL first (a browser tab), then the app's name or bundle id.
    A known app/site -> its key; a site the user added a rule for -> "site:<domain>"; a browser on some other
    site -> "other_site"; any other app -> "other_app"."""
    url = str(tab_url or "").strip()
    if url:
        found = _key_for_url(url)
        if found:
            return found
        host = host_of(url)
        custom = _site_key_for_host(host)
        if custom:
            return custom
    app = _key_for_app(caller_app_name or "")
    if app:
        return app
    if url or is_browser(caller_app_name or ""):
        return "other_site"
    # meetings.meeting_caller names a browser call by its site ("Google Meet", "Teams", "Slack huddle").
    return "other_app"


# --- decide -------------------------------------------------------------------------------------------------

def default_mode(key: str = "") -> str:
    """What a key with no explicit rule does: the old global switches."""
    if prefs.get("meeting_auto_record"):
        return "auto"
    if prefs.get("meeting_offer") is False:
        return "never"
    return "ask"


def event_rule_for(event: dict | None) -> dict | None:
    title = str((event or {}).get("title") or "")
    if not title:
        return None
    best = None
    for rule in _event_rules():  # every match counts; the most restrictive wins (never > ask > auto)
        if re.search(r"(?<!\w)" + re.escape(rule["match"]) + r"(?!\w)", title, re.IGNORECASE):
            if best is None or MODES.index(rule["mode"]) > MODES.index(best["mode"]):
                best = rule
    return best


def decide(key: str, event: dict | None = None) -> str:
    """"auto" | "ask" | "never": event rule > app/site rule > default; an auto with external people becomes ask."""
    rule = event_rule_for(event)
    mode = rule["mode"] if rule else _rules().get(key) or default_mode(key)
    if mode == "auto" and event and event.get("external") and prefs.get("meeting_external_ask") is not False:
        return "ask"
    return mode


def decide_for(app: str | None, url: str | None = None, event: dict | None = None) -> tuple[str, str]:
    """The same for an app name + tab URL: (key, mode). An ignored app is never recorded or offered."""
    if is_ignored(app or ""):
        return key_for(app, url), "never"
    key = key_for(app, url)
    return key, decide(key, event)


def explain(key: str, event: dict | None = None) -> str:
    """One plain line for the log / pill: why this mode."""
    rule = event_rule_for(event)
    mode = decide(key, event)
    if rule:
        why = f'the event title has "{rule["match"]}"'
    elif key in _rules():
        why = f"your rule for {label(key)}"
    else:
        why = "the default"
    if mode == "ask" and rule and rule["mode"] == "auto" or (
            mode == "ask" and not rule and _rules().get(key, default_mode(key)) == "auto"):
        why += "; asking because other people from outside are on it"
    return f"{mode} ({why})"


# --- rules: set / forget / list -----------------------------------------------------------------------------

def parse_mode(words: str) -> str:
    low = _norm(words).strip(".!")
    if low in _MODE_WORDS:
        return _MODE_WORDS[low]
    if low in MODES:
        return low
    return ""


def _split_targets(words: str) -> list[str]:
    parts = re.split(r"\s*(?:,|;|&|\band\b|\bor\b|\+)\s*", _norm(words))
    return [re.sub(r"^(?:my|the|all|every|any)\s+(?=\S)", "", p).strip(" .") if p not in ALL_WORDS else p
            for p in parts if p.strip(" .")]


def resolve(target_words: str) -> tuple[list[str], list[str]]:
    """Plain words -> (keys, unknown words). "Slack, teams" -> slack+teams; "all calls" -> every known key."""
    keys: list[str] = []
    unknown: list[str] = []

    def add(k):
        if k not in keys:
            keys.append(k)

    whole = _norm(target_words).strip(" .")
    if whole in ALL_WORDS:
        for k in KNOWN:
            add(k)
        for site in custom_sites():
            add("site:" + site)
        return keys, unknown
    for part in _split_targets(target_words):
        if part in ALL_WORDS:
            for k in KNOWN:
                add(k)
            for site in custom_sites():
                add("site:" + site)
            continue
        found = _resolve_one(part)
        if found:
            add(found)
        else:
            unknown.append(part)
    return keys, unknown


def _resolve_one(word: str) -> str:
    w = _norm(word).strip(" .")
    w = re.sub(r"^(?:record(?:ing)?|on|in|for|my|the)\s+", "", w)
    for candidate in (w, re.sub(r"\s+(?:calls?|meetings?|app)$", "", w), re.sub(r"^(?:all|every|any)\s+", "", w)):
        if candidate in ALIASES:
            return ALIASES[candidate]
    if w in KNOWN:
        return w
    if w.startswith("site:"):
        host = host_of(w[5:])
        return "site:" + host if _is_domain(host) else ""
    host = host_of(w) if ("." in w and " " not in w) else ""
    if host and _is_domain(host):
        # A subdomain is its own rule unless the user named the parent; key_for picks the most specific at call time.
        return _key_for_url(host) or "site:" + host
    app = _key_for_app(w)
    return app


def suggestions(word: str) -> list[str]:
    pool = sorted({*ALIASES, *(label(k).lower() for k in KNOWN)})
    return [s for s in difflib.get_close_matches(_norm(word), pool, n=3, cutoff=0.5)]


def set_rule(target_words: str, mode: str) -> str:
    """"Slack" + "auto" -> DONE: ... . Words that match nothing -> FAILED with suggestions; nothing is changed."""
    m = parse_mode(mode)
    if not m:
        return f"FAILED: '{mode}' is not a mode. Use always record (auto), ask, or never. Nothing was changed."
    keys, unknown = resolve(target_words)
    if unknown or not keys:
        bad = unknown or [str(target_words)]
        hints = []
        for word in bad:
            near = suggestions(word)
            hints.append(f"'{word}'" + (f" (did you mean {', '.join(near)}?)" if near else ""))
        return ("FAILED: I don't know which app or site " + "; ".join(hints) + ". Name an app (Slack, Teams, Zoom, "
                "Google Meet, WhatsApp, FaceTime, Discord...), a site like meet.example.com, or say 'all calls'. "
                "Nothing was changed.")
    with _lock:
        rules = _rules()
        for k in keys:
            rules[k] = m
        _save_rules(rules)
    for k in keys:
        audit("rule_set", k, "", m)
    names = _names(keys)
    text = f"DONE: {names} {'are' if len(keys) > 1 else 'is'} now {MODE_WORDS[m]}."
    if m == "auto" and prefs.get("meeting_external_ask") is not False:
        text += " If other people from outside your company are on the event, Mint still asks first."
    return text


def _names(keys: list[str]) -> str:
    if len(keys) >= len(KNOWN):
        return "All calls"
    names = [label(k) + (" calls" if k in ("zoom", "teams", "google_meet", "webex", "facetime", "whatsapp",
                                           "discord", "skype", "telegram") else "") for k in keys]
    return ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else names[0]


def forget_rule(target_words: str) -> str:
    """Drop the explicit rule (back to the default), or an event rule whose words match."""
    keys, unknown = resolve(target_words)
    with _lock:
        rules = _rules()
        gone = [k for k in keys if k in rules]
        for k in gone:
            del rules[k]
        if gone:
            _save_rules(rules)
        events = _event_rules()
        want = _norm(target_words)
        kept = [r for r in events if _norm(r["match"]) != want]
        if len(kept) != len(events):
            prefs.set("meeting_event_rules", kept)
            return f'DONE: removed the rule for events with "{target_words}" in the title.'
    for k in gone:
        audit("rule_forget", k, "", "")
    if gone:
        return f"DONE: {_names(gone)} back to the default ({default_mode()})."
    if keys and not unknown:
        return f"NOT DONE: there was no rule of your own for {_names(keys)}."
    return f"FAILED: no rule found for '{target_words}'. Say 'list my recording rules' to see them."


def add_event_rule(match: str, mode: str) -> str:
    m = parse_mode(mode)
    text = str(match or "").strip()
    if not m:
        return f"FAILED: '{mode}' is not a mode. Use always record (auto), ask, or never."
    if len(text) < 2:
        return "FAILED: say which words the event title has, e.g. standup."
    with _lock:
        rules = [r for r in _event_rules() if _norm(r["match"]) != _norm(text)]
        rules.append({"match": text, "mode": m})
        prefs.set("meeting_event_rules", rules)
    audit("event_rule_set", "", text, m)
    extra = (" With people from outside on the event Mint still asks first."
             if m == "auto" and prefs.get("meeting_external_ask") is not False else "")
    return f'DONE: events with "{text}" in the title are now {MODE_WORDS[m]}.' + extra


def rules_text() -> str:
    rules = _rules()
    lines = []
    for k in [*KNOWN, *("site:" + d for d in custom_sites())]:
        mode = rules.get(k)
        lines.append(f"- {label(k)}: {mode or default_mode(k) + ' (default)'}")
    ev = _event_rules()
    if ev:
        lines.append("Events: " + "; ".join(f'"{r["match"]}" -> {r["mode"]}' for r in ev))
    ignored = ignored_apps()
    if ignored:
        lines.append("Not a meeting: " + ", ".join(ignored))
    lines.append("Asks first when outside people are on the event: "
                 + ("yes" if prefs.get("meeting_external_ask") is not False else "no"))
    return "Recording rules (auto = records by itself, ask = offers, never = nothing):\n" + "\n".join(lines)


# --- ignore list --------------------------------------------------------------------------------------------

def ignored_apps() -> list[str]:
    raw = prefs.get("meeting_ignored_apps")
    return [str(a) for a in raw if str(a).strip()] if isinstance(raw, list) else []


def _call_word(name: str) -> bool:
    """True when `name` is, or contains as a whole word, anything that names a call app: a key, label or alias
    (huddle, meet, google meet, zoom meeting...), or that resolve() / _key_for_app() map to a call key."""
    low = _norm(name)
    if not low:
        return False
    if resolve(low)[0] or _key_for_app(low):
        return True
    for word in {*ALIASES, *KNOWN, *(_norm(v) for v in KNOWN.values())}:
        if word in GENERIC or ALIASES.get(word) in GENERIC:
            continue
        if re.search(r"(?<![a-z0-9])" + re.escape(_norm(word).replace("_", " ")) + r"(?![a-z0-9])", low):
            return True
    return False


def is_ignored(app: str) -> bool:
    low = _norm(app)
    if not low:
        return False
    if _key_for_app(low) or _call_word(low):  # a known call is never "not a meeting"
        return False
    for entry in ignored_apps():
        e = _norm(entry)
        if e and _call_word(e):  # an entry stored before it was refused must not silence calls either
            continue
        if e and re.search(r"(?<![a-z0-9])" + re.escape(e) + r"(?![a-z0-9])", low):
            return True
    return False


def ignore(app: str) -> str:
    """"Slack's mic use is not a meeting" - refused for browsers and call apps: one false alarm must not silence
    real calls. Use a never rule for those."""
    name = _norm(app)
    if len(name) < 2:
        return "FAILED: which app is not a meeting?"
    if is_browser(name):
        return ("NOT DONE: a browser holds the mic on every web call, so ignoring it would silence real meetings. "
                "Name the site instead (a never rule for it), e.g. meeting_rules set target=that site mode=never.")
    key = _key_for_app(name)
    if not key and _call_word(name):
        return ("NOT DONE: that name matches a call app or word Mint listens for; ignoring it would hide real "
                "calls. To stop recording them, set its rule to never instead.")
    if key:
        return (f"NOT DONE: {label(key)} is one of the call apps Mint listens for; ignoring it would hide real "
                f"calls. To stop recording them, set its rule to never instead.")
    with _lock:
        have = ignored_apps()
        if name in [_norm(a) for a in have]:
            return f"DONE: {app} was already not counted as a meeting."
        prefs.set("meeting_ignored_apps", [*have, name])
    audit("ignore", "", name, "never")
    return f"DONE: {app} will no longer be offered or recorded as a meeting."


def unignore(app: str) -> str:
    name = _norm(app)
    with _lock:
        have = ignored_apps()
        kept = [a for a in have if _norm(a) != name]
        if len(kept) == len(have):
            return f"NOT DONE: {app} was not on the not-a-meeting list."
        prefs.set("meeting_ignored_apps", kept)
    audit("unignore", "", name, "")
    return f"DONE: {app} can be offered as a meeting again."


# --- audit log ----------------------------------------------------------------------------------------------

def audit_path() -> str:
    return os.path.join(SUPPORT, AUDIT_FILE)


def audit(event_type: str, key: str = "", title: str = "", mode: str = "") -> None:
    """Append one JSON line (what Mint did and why). Never raises; the file is 0600 and keeps the last 2000."""
    entry = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "type": str(event_type), "key": str(key or ""),
             "title": str(title or "")[:200], "mode": str(mode or "")}
    path = audit_path()
    try:
        with _lock:
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            os.chmod(path, 0o600)
            with open(path, encoding="utf-8") as f:
                lines = f.readlines()
            if len(lines) > AUDIT_MAX:
                tmp = path + ".tmp"
                tfd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(tfd, "w", encoding="utf-8") as f:
                    f.writelines(lines[-AUDIT_MAX:])
                os.replace(tmp, path)
    except OSError as error:
        log.info("audit: %s", error)


def recent_audit(n: int = 20) -> list[dict]:
    """The last `n` entries, newest first."""
    try:
        with open(audit_path(), encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
        if len(out) >= max(1, int(n)):
            break
    return out


def audit_text(n: int = 15) -> str:
    rows = recent_audit(n)
    if not rows:
        return "Nothing in the recording log yet."
    lines = []
    for r in rows:
        what = label(r["key"]) if r.get("key") else ""
        lines.append(" ".join(p for p in (r.get("t", ""), r.get("type", ""), what, r.get("mode", ""),
                                          f'"{r["title"]}"' if r.get("title") else "") if p))
    return "Recording log, newest first:\n" + "\n".join(lines)


# --- consent ------------------------------------------------------------------------------------------------

def consent_line() -> str:
    """A short sentence to say or paste in the call chat."""
    name = str(prefs.get("assistant_name") or "").strip() or "Mint"
    return f"{name} is taking notes for me on this call."


def consent_note_wanted() -> bool:
    return bool(prefs.get("meeting_consent_note"))


# --- tool ---------------------------------------------------------------------------------------------------

PROMPT = """Recording rules per app: "auto record all Slack calls" -> meeting_rules action=set target=Slack \
mode=auto; "never record WhatsApp" -> action=set target=WhatsApp mode=never; "ask me for Teams" -> action=set \
target=Teams mode=ask; "record all my calls" -> target="all calls"; a site -> target=meet.example.com. "Record every \
standup" -> action=event_rule match=standup mode=auto (the words in the event's title). "Go back to asking for \
Slack" -> action=forget target=Slack. "What are my recording rules?" -> action=list. "Why did it record that?" / \
"show the recording log" -> action=audit. "X is not a meeting" -> action=ignore app=X (refused for browsers and call \
apps: tell the user to use mode=never for those); action=unignore to undo. Say what the tool answered; when the \
event has people from outside, auto still asks first - tell them that if they ask."""


def declarations():
    from google.genai import types
    S = types.Type.STRING
    return [types.FunctionDeclaration(
        name="meeting_rules",
        description=("Per-app rules for recording calls: auto (record by itself), ask (offer), never. set: one "
                     "app or site, several, or 'all calls'. event_rule: record calendar events whose title has "
                     "some words (standup). forget, list, ignore/unignore (an app that is not a meeting), audit "
                     "(the log of what was recorded and why)."),
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "action": types.Schema(type=S, enum=["set", "forget", "list", "ignore", "unignore", "event_rule",
                                                  "audit"]),
            "target": types.Schema(type=S, description="set/forget: app or site words: Slack, Google Meet, "
                                                       "'teams, zoom', meet.example.com, 'all calls'"),
            "mode": types.Schema(type=S, description="auto (always record) | ask | never"),
            "match": types.Schema(type=S, description="event_rule: words in the event title, e.g. standup"),
            "app": types.Schema(type=S, description="ignore/unignore: the app's name")},
            required=["action"]))]


def tool(args: dict) -> str:
    action = str(args.get("action") or "list").lower()
    try:
        if action == "set":
            return set_rule(str(args.get("target") or ""), str(args.get("mode") or ""))
        if action == "forget":
            return forget_rule(str(args.get("target") or ""))
        if action == "event_rule":
            return add_event_rule(str(args.get("match") or ""), str(args.get("mode") or ""))
        if action == "ignore":
            return ignore(str(args.get("app") or args.get("target") or ""))
        if action == "unignore":
            return unignore(str(args.get("app") or args.get("target") or ""))
        if action == "audit":
            return audit_text()
        if action == "list":
            return rules_text()
    except Exception as error:  # a rule must never crash the tool loop
        log.warning("meeting_rules %s: %s", action, error, exc_info=True)
        return f"FAILED: {error}. Nothing was changed."
    return f"FAILED: unknown action '{action}'. Use set, forget, list, ignore, unignore, event_rule or audit."


HANDLERS = {"meeting_rules": tool}
