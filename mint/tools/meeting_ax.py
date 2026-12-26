# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""meeting_ax: who is speaking in the native Zoom, Microsoft Teams and Webex apps, read from their windows through
macOS Accessibility, written to `active.jsonl` in the same format as `meeting_active` (Google Meet in Chrome).

After the call `meeting_speakers` lines the timeline up with the voices it found in the audio and a voice gets the
name of the tile that lit up while it spoke. Nothing is guessed here either: every rule below reads nothing when the
app shows something unexpected, so a changed app means "Others (n)", never a wrong name.

Cost and consent
- A PREVIEW, off by default (`meeting_speaker_timeline_apps`): it has not been tried on the real apps yet. With it off
  no reader starts and no call window is read. The one thing that still runs is putting back a Teams setting that an
  earlier preview run left on (only when a note of it exists, and only with the permission).
- Only while a call in one of these apps is being recorded.
- Needs the Accessibility permission Mint already uses for the screen operator. It is only looked at
  (`AXIsProcessTrusted`), never asked for: with no permission nothing starts and nothing is shown.
- One reading a second (more slowly when the app answers slowly), each with a time and element budget, read-only.
  The thread ends with the recording.
- Names stay in the meeting folder on this Mac, like the transcript.

The reading rules (tile words, languages) are adapted from yogurt (MIT), see THIRD_PARTY.md.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import unicodedata
from pathlib import Path

from mint.tools import meeting_active

log = logging.getLogger("mint.tools.meeting_ax")

EVERY = 1.0                 # seconds between readings
BUDGET_SECONDS = 0.8        # one reading stops walking an app's windows after this long (a partial reading beats none)
MAX_NODES = {"zoom": 1500, "teams": 4000, "webex": 3000}
MAX_DEPTH = {"zoom": 14, "teams": 40, "webex": 40}
MAX_WINDOWS = 4
FAILS_BEFORE_QUIET = 5      # readings that fail in a row before "nobody is speaking" is written
ASK_RETRY = 30.0            # seconds before Teams is asked for its tree again after a failed ask
GONE_AFTER = 30.0           # seconds without the app running before the reader stops by itself

BUNDLES = {
    "zoom": ("us.zoom.xos",),
    "teams": ("com.microsoft.teams2", "com.microsoft.teams"),
    "webex": ("com.cisco.webexmeetingsapp", "com.cisco.webex.meetings", "Cisco-Systems.Spark",
              "com.webex.meetingmanager"),
}
# Chromium-based Teams builds the page's tree only when an assistive app asks (what screen readers do).
ASK_TREE = {"com.microsoft.teams2", "com.microsoft.teams"}

# An AX element as the reader copies it: {"r": role, "s": subrole, "d": description, "t": title, "v": value,
# "i": identifier, "c": [DOM classes], "k": [children]}.
STATIC_TEXT = {"AXStaticText", "static", "label", "text", "paragraph", "heading", "caption"}
TAB_GROUP = {"AXTabGroup", "page tab"}
ROW = {"AXRow", "table row", "list item", "row"}
OUTLINE = {"AXOutline", "tree table", "table", "list", "list box", "outline", "tree", "AXTable"}


def _low(s: str) -> str:
    return unicodedata.normalize("NFKC", str(s)).casefold().strip()


def _uniq(xs) -> list[str]:
    seen: dict[str, str] = {}
    for x in xs:
        seen.setdefault(_low(x), x)
    return list(seen.values())


def _one(marks) -> tuple[str | None, bool]:
    """(the user's name, ambiguous) from every "this is me" mark in a reading. One name (however often it is marked)
    is the user; two different names mean a display name carrying a tag of its own, so nobody is known."""
    names = _uniq(marks)
    return (names[0], False) if len(names) == 1 else (None, bool(names))


def _walk(node: dict, fn, up=()) -> None:
    fn(node, up)
    for kid in node.get("k") or ():
        _walk(kid, fn, (*up, node))


def person(raw) -> str | None:
    """A person's name, or None when the text cannot be one (a sentence, a time, too long, no letters)."""
    if not isinstance(raw, str):
        return None
    name = " ".join(raw.split())
    if not 2 <= len(name) <= 60 or not re.search(r"[^\W\d_]", name):
        return None
    if any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in name):
        return None
    words = name.split(" ")
    if len(words) > 6:
        return None
    for w in words:
        if re.fullmatch(r"(?:(?:[^\W\d_]\.)+|(?:dr|prof|mr|mrs|ms|jr|sr|st)\.),?", w, re.I):
            continue
        if re.search(r"[.!?…:;]", re.sub(r"(?<=\w)\.(?=\w)", "", w)):
            return None
    return name


class Reading:
    """What a call app shows right now: who is speaking, who is in the call, and which of them is the user."""

    def __init__(self, speaking=(), participants=(), me=None, truncated: bool = False, ambiguous: bool = False) -> None:
        self.speaking, self.participants, self.me = _uniq(speaking), _uniq(participants), me
        self.truncated = truncated
        self.ambiguous = ambiguous              # two different names carried a "this is me" mark: nobody is known

    def __repr__(self) -> str:
        return f"Reading(speaking={self.speaking}, participants={self.participants}, me={self.me})"


# ---- Zoom (us.zoom.xos) -----------------------------------------------------------------------
# Each video tile is an AXTabGroup described "Name, Computer audio unmuted, Video off", with ", Active speaker" on
# the person talking (Zoom marks someone only with three or more people in the call). The Participants list, when
# open, is an outline of rows "Name (me)", "Name (Host)". The small floating window says "Talking: Name".
# Words by language: audio on, audio off, active speaker, talking label, participants list, "(me)".
_ZOOM = (
    ("Computer audio unmuted", "Computer audio muted", "Active speaker", "Talking:", "Participants list", "(me)"),
    ("Bei Computeraudio Stummschaltung deaktiviert", "Bei Computeraudio Stummschaltung aktiviert", "Aktiver Sprecher",
     "Sprechen:", "Teilnehmerliste", "(ich)"),
    ("Audio de la computadora no silenciado", "Audio de la computadora silenciado", "Orador activo", "Hablando:",
     "Lista de participantes", "(yo)"),
    ("Son de l'ordinateur rétabli", "Ordinateur mis en sourdine", "Intervenant actif", "La parole est à :",
     "Liste des participants", "(moi)"),
    ("Audio computer attivato", "Audio computer disattivato", "Oratore attivo", "Conversazione in corso:",
     "Elenco dei partecipanti", "(io)"),
    ("Áudio do computador ativado", "Áudio do computador desativado", "Orador ativo", "Falando:",
     "Lista de participantes", "(eu)"),
    ("Computeraudio ingeschakeld", "Computeraudio gedempt", "Actieve spreker", "Aan het spreken:", "Deelnemerslijst",
     "(ik)"),
    ("Datorljudet aktiverades", "Datorljudet inaktiverades", "Aktiv talare", "Talar:", "Deltagarlista", "(jag)"),
    ("ミュート解除されたコンピュータ オーディオ", "ミュートされたコンピュータ オーディオ", "アクティブ スピーカー", "発言中:",
     "参加者リスト", "（自分）"),
    ("电脑音频开启", "电脑音频静音", "当前演讲者", "正在发言：", "参会者列表", "（我）"),
)
_Z_AUDIO = {_low(w[i]) for w in _ZOOM for i in (0, 1)}
_Z_ACTIVE = {_low(w[2]) for w in _ZOOM}
_Z_TALKING = [unicodedata.normalize("NFKC", w[3]).rstrip(":： ").rstrip() for w in _ZOOM]
_Z_LISTS = {_low(w[4]) for w in _ZOOM}
_Z_SELF = {_low(w[5]).strip("()（）") for w in _ZOOM}
# A person who never joined audio ("No audio connected") or dialled in is still a tile.
_Z_AUDIO_ELSE = re.compile(r"^(no audio.*|telephone.*)$", re.I)
_Z_TAG = r"me|host|co-host|guest|interpreter|participant id: [^),]*|ich|yo|moi|io|eu|ik|jag|自分|我"
_Z_TAGS = re.compile(rf"\s*[(（]\s*(?:{_Z_TAG})(?:\s*[,，、]\s*(?:{_Z_TAG}))*\s*[)）]\s*$", re.I)
_Z_NOT_IN_CALL = re.compile(r"WAITINGLIST|_Group$")


def _zoom_tags(raw: str) -> list[str]:
    out, name = [], unicodedata.normalize("NFKC", raw).strip()
    while True:
        m = _Z_TAGS.search(name)
        if not m:
            return out
        out += [_low(x) for x in re.split(r"[,、，]", m.group(0).strip().strip("()（） "))]
        name = name[:m.start()]


def _zoom_clean(raw: str) -> str | None:
    name = unicodedata.normalize("NFKC", raw).strip()
    while _Z_TAGS.search(name):
        name = _Z_TAGS.sub("", name)
    return None if re.match(r"participants \(", name, re.I) else person(name)


def zoom_tile(description: str) -> tuple[str, bool] | None:
    """"Ana Ruiz, Computer audio unmuted, Video off, Active speaker" -> ("Ana Ruiz", True); None when it is no tile."""
    full = zoom_tile_full(description)
    return (full[0], full[1]) if full else None


def zoom_tile_full(description: str) -> tuple[str, bool, bool] | None:
    """(name, speaking, is the user's own tile): the tile of "Sam (me), Computer audio unmuted, ..." says so. The name is
    what comes before the first audio-state word; the rest, whatever it says, is status."""
    fields = re.split(r",\s*|、", unicodedata.normalize("NFKC", description or ""))
    state = next((i for i, f in enumerate(fields)
                  if i > 0 and (_low(f) in _Z_AUDIO or _Z_AUDIO_ELSE.match(_low(f)) or _low(f) in _Z_ACTIVE)), -1)
    if state < 1:
        return None
    before = ", ".join(fields[:state])
    name = _zoom_clean(before)
    mine = any(t in _Z_SELF for t in _zoom_tags(before))
    return (name, any(_low(f) in _Z_ACTIVE for f in fields[state:]), mine) if name else None


def _zoom_caption(n: dict) -> bool:
    return (n.get("r") == "caption" or bool(re.search(r"caption|transcript", n.get("i") or "", re.I))
            or bool(re.match(r"^(?:(?:closed|live|full) )?(?:captions?|transcript(?:ion)?)$",
                             n.get("d") or n.get("t") or "", re.I)))


def read_zoom(windows: list[dict]) -> Reading:
    speaking: list[str] = []
    participants: list[str] = []
    marks: list[str] = []

    def visit(n: dict, up) -> None:
        words = n.get("d") or n.get("t")
        if n.get("r") in TAB_GROUP and words:
            tile = zoom_tile_full(words)
            if tile:
                participants.append(tile[0])
                if tile[2]:
                    marks.append(tile[0])
                if tile[1]:
                    speaking.append(tile[0])
        if n.get("r") in STATIC_TEXT:                          # the floating window's "Talking: Name"
            for raw in (n.get("v"), n.get("t")):
                if not raw:
                    continue
                v = unicodedata.normalize("NFKC", raw)
                colon = v.find(":")
                if colon < 0 or v[:colon].rstrip() not in _Z_TALKING or _zoom_caption(n) or any(map(_zoom_caption, up)):
                    continue
                if _in_free_text(n, up):                     # a chat message or a list row is not the indicator
                    continue
                name = _zoom_clean(v[colon + 1:])
                if name:
                    speaking.append(name)
        if n.get("r") in ROW and any(a.get("r") in OUTLINE and _low(a.get("d") or a.get("t") or "") in _Z_LISTS
                                     for a in up):                                         # a participants row
            skip, text = [False], [None]

            def inner(x: dict, _up) -> None:
                if x.get("i") and _Z_NOT_IN_CALL.search(x["i"]):
                    skip[0] = True
                if text[0] is None and x.get("r") in STATIC_TEXT:
                    text[0] = x.get("v") or x.get("t")
            _walk(n, inner)
            if skip[0] or not text[0]:
                return
            name = _zoom_clean(text[0])
            if name:
                participants.append(name)
                if any(t in _Z_SELF for t in _zoom_tags(text[0])):
                    marks.append(name)

    for w in windows:
        _walk(w.get("tree") or {}, visit)
    me, amb = _one(marks)
    return Reading(speaking, participants, me, ambiguous=amb)


# ---- Microsoft Teams (new Teams com.microsoft.teams2, and classic) -----------------------------
# What the tree gives: a video tile is a menu item labelled "Name, <state words>, Context menu is available" holding a
# label with just the name; the person talking has a last child carrying the page class "vdi-frame-occlusion"; the
# People panel's rows read "Name, Role, Muted|Unmuted" and some builds label an element "Name, speaking". Meetings
# otherwise mark nobody, and then nobody is named (the "one unmuted person" guess is not made).
TEAMS_TALKING_CLASS = "vdi-frame-occlusion"
_T_SPEAKING = (
    re.compile(r"(.{2,60}?)(?:,\s*|\s+is\s+)(?:speaking|talking)", re.I),
    re.compile(r"(?:active speaker|now speaking|speaking now)[:,]?\s+(.{2,60})", re.I),
    re.compile(r"(.{2,60}?),\s*spricht(?:\s+gerade)?", re.I),
)
# Chat, captions and text boxes hold free text: nothing in them is read as a speaker.
_T_FREE = re.compile(r"caption|transcript|chat|message|subtitle|reply|compose|editor", re.I)
_T_INPUT = {"AXTextField", "AXTextArea", "text field", "text area", "entry", "AXComboBox"}
_NOT_NAMES = {"he", "she", "they", "it", "i", "we", "you", "me", "us", "someone", "somebody", "everyone", "everybody",
              "anyone", "nobody", "view", "settings", "setting", "chat", "mute", "unmute", "share", "sharing", "camera",
              "more", "leave", "participants", "apps", "record", "recording", "captions", "reactions", "layout", "devices",
              "notes", "whiteboard", "stop", "start", "join", "end", "call", "meeting", "gallery", "focus", "pin",
              "spotlight", "together", "raise", "hand", "menu", "options", "help", "close", "open", "show", "hide", "who", "this", "that", "there", "here", "speaker", "participant", "user", "guest",
              "host", "presenter", "attendee", "unknown", "caller", "people", "audio", "video", "mic", "microphone"}
# Words the call apps put on their own buttons and labels: a label with ANY of them is not a person ("Share Screen",
# "Gallery View", "Turn Off Camera"). Failing toward "not a name" costs a name, never gives a wrong one.
_UI_WORDS = {"view", "settings", "setting", "chat", "mute", "unmute", "share", "sharing", "screen", "camera", "more", "leave",
             "participants", "apps", "record", "recording", "captions", "caption", "reactions", "layout", "devices",
             "notes", "whiteboard", "stop", "start", "join", "end", "call", "meeting", "gallery", "focus", "pin",
             "spotlight", "together", "raise", "hand", "menu", "options", "help", "close", "open", "show", "hide",
             "all", "active", "speaker", "speakers", "speaking", "live", "audio", "video", "computer", "turn", "off",
             "on", "mic", "microphone", "present", "presenting", "invite", "copy", "link", "lobby", "waiting", "room",
             "breakout", "rooms", "poll", "polls", "react", "emoji", "effects", "background", "blur", "network"}
_T_STATUS = re.compile(r"^(?:muted|unmuted|mic(?:rophone)? (?:on|off)|video (?:is )?(?:on|off)|camera (?:is )?(?:on|off)|"
                       r"stummgeschaltet|nicht stummgeschaltet|stummschaltung aufgehoben)$", re.I)
_T_ROLE = re.compile(r"^(?:organizer|presenter|guest|external|co-?organizer|attendee|host|co-?host|interpreter)$", re.I)
_T_SAYS = re.compile(r"^(?:speaking|talking|active speaker|now speaking|spricht(?: gerade)?)$", re.I)
_T_SELF = "you|me|sie|du|ich"
_T_ME = re.compile(rf"^(.{{2,60}}?)\s*\((?:{_T_SELF})\)", re.I)
_T_MYSELF = re.compile(r"^myself video,\s*", re.I)
_T_HINT = re.compile(r"^(?:context menu is available|has context menu|kontextmenü ist verfügbar)$", re.I)
_T_BADGE = re.compile(r"^(?:[^,]*\b(?:network|connection)\b[^,]*|[^,]*\bindicator|(?:raised hand|hand raised|pinned|"
                      r"spotlighted))\s*(?:,\s*|$)", re.I)
_T_LIST = re.compile(r"^(?:meeting )?(?:participants|attendees|people|in (?:this|the) meeting)(?![^\W\d_])", re.I)
_T_TILE = {"menu item", "AXMenuItem"}
_T_BARS = {"tool bar", "menu bar", "title bar", "AXToolbar", "AXMenuBar"}
_T_POPUPS = "fluent-default-layer-host"
_ROSTER_ROW = {"tree item", "table row", "list item", "row", "AXRow"}


_LISTY = {"AXTable", "AXOutline", "AXList", "AXScrollArea", "AXRow", "AXCell", "table", "tree table", "list", "list box",
          "tree", "table row", "list item", "row", "scroll pane"}


def _in_free_text(n: dict, up) -> bool:
    """The element is in a chat, a caption, a text box or a scrolling list, where the words are what people typed."""
    return any(_T_FREE.search(_t_words(a)) or a.get("r") in _T_INPUT or a.get("r") in _LISTY for a in (n, *up))


def _t_words(n: dict) -> str:
    return " ".join(str(x) for x in (n.get("i"), n.get("d"), n.get("t")) if x)


def _proper_name(name: str) -> bool:
    """A label's name that looks like a person: letters, a few words, each starting with a capital (or a particle, or a
    script without capitals), and not a pronoun or a common word."""
    words = name.split()
    if not _name_like(name) or person(name) is None or _low(name) in _NOT_NAMES or len(words) > 5:
        return False
    if any(w.casefold().strip(".,:;()") in _UI_WORDS for w in words):
        return False
    return not (len(words) > 1 and any(w[0].islower() and w.casefold() not in _PARTICLES and w[0].upper() != w[0]
                                       for w in words)) and not (len(words) == 1 and name[0].islower() and name.upper() != name)


def _t_clean(s: str) -> str:
    s = re.sub(rf"\s*\((?:organizer|presenter|guest|external|{_T_SELF})\)", "", s, flags=re.I)
    return s.rstrip(",.:; ").strip()


def _name_like(s: str) -> bool:
    return 2 <= len(s) <= 60 and bool(re.search(r"[^\W\d_]", s)) and not re.search(r"[+\d]", s)


def _t_prefix_name(prefix: str) -> str:
    """The name in "Sam Lee, Attendee, Muted" (before ", speaking"): the role and state words are not part of it."""
    fields = re.split(r"\s*,\s*", prefix.strip())
    while len(fields) > 1 and (_T_STATUS.match(fields[-1]) or _T_ROLE.match(fields[-1])):
        fields.pop()
    return _t_clean(", ".join(fields))


def _t_persona(label: str) -> tuple[str, bool] | None:
    """"Dana Smith, Organizer, Unmuted" -> ("Dana Smith", False)"""
    fields = re.split(r"\s*,\s*", unicodedata.normalize("NFKC", label))
    state = next((i for i, f in enumerate(fields) if _T_STATUS.match(f)), -1)
    if state < 1:
        return None
    before = fields[:state]
    while len(before) > 1 and _T_ROLE.match(before[-1]):
        before.pop()
    name = _t_clean(", ".join(before))
    return (name, any(_T_SAYS.match(f) for f in fields)) if 2 <= len(name) <= 60 else None


def teams_tile(node: dict, in_stage: bool) -> tuple[str, bool, bool] | None:
    """A video tile's (name, speaking by its words, is me), or None when the menu item is not a tile. The name comes
    from the label inside the tile that the tile's own words start with (the same shape in every language); a tile
    with no such label is read only when its words end with Teams' context-menu hint."""
    full = unicodedata.normalize("NFKC", node.get("t") or node.get("d") or "").strip()
    myself = bool(_T_MYSELF.match(full))
    label = _T_MYSELF.sub("", full)
    while _T_BADGE.match(label):
        label = _T_BADGE.sub("", label, count=1)
    heads: list[str] = []
    inner: list[str] = []

    def collect(x: dict, _up) -> None:
        if x is node:
            return
        said = [unicodedata.normalize("NFKC", t).strip() for t in (x.get("d"), x.get("t"), x.get("v")) if t]
        inner.extend(said)
        if x.get("r") in STATIC_TEXT:
            heads.extend(said)
    _walk(node, collect)
    for head in heads:
        if not head or not label.startswith(head) or (head == label and not in_stage):
            continue
        rest = re.sub(r"^\s*\([^()]*\)(?=\s*,)", "", label[len(head):])
        run = rest.split(",")[0].strip()
        if rest and not rest.lstrip().startswith(",") and rest.strip() not in inner and run not in inner:
            continue
        name = _t_clean(head)
        if not _name_like(name):
            continue
        fields = [f for f in re.split(r"\s*,\s*", rest) if f]
        return name, any(_T_SAYS.match(f) for f in fields), myself or bool(_T_ME.match(head))
    fields = re.split(r"\s*,\s*", label)
    if any(h and label.startswith(h) for h in heads) or len(fields) < 3 or not _T_HINT.match(fields[-1]):
        return None
    name = _t_clean(fields[0])
    if not _name_like(name):
        return None
    return name, any(_T_SAYS.match(f) for f in fields[1:]), myself or bool(_T_ME.match(fields[0]))


def read_teams(windows: list[dict], my_names=()) -> Reading:
    speaking: list[str] = []
    participants: list[str] = []
    marks: list[str] = []
    mine = {_low(n) for n in my_names if n}
    for w in windows:
        tree = w.get("tree") or {}
        call = [False]
        _walk(tree, lambda n, _u: call.__setitem__(0, call[0] or n.get("i") == "hangup-button"))

        def visit(n: dict, up) -> None:
            if n.get("i") == _T_POPUPS or any(a.get("i") == _T_POPUPS for a in up):
                return
            if n.get("r") in _T_TILE:
                in_stage = call[0] and not any(a.get("r") in _T_BARS for a in up)
                tile = teams_tile(n, in_stage)
                if tile:
                    name, said, is_me = tile
                    last = (n.get("k") or [{}])[-1]
                    marked = TEAMS_TALKING_CLASS in (last.get("c") or ())
                    participants.append(name)
                    if is_me or same_person(name, my_names, loose=False):
                        marks.append(name)
                    elif said or marked:
                        speaking.append(name)
            in_roster = (n.get("r") in _ROSTER_ROW or any(a.get("r") in _ROSTER_ROW for a in up)) and any(
                a.get("r") in OUTLINE and _T_LIST.match((a.get("d") or a.get("t") or "").strip()) for a in up)
            free_text = any(_T_FREE.search(_t_words(a)) or a.get("r") in _T_INPUT for a in up) or n.get("r") in _T_INPUT
            for label in (n.get("d"), n.get("t"), n.get("v")):
                if not label:
                    continue
                label = unicodedata.normalize("NFKC", label)
                if not (in_roster or free_text or n.get("r") in _T_TILE):
                    # anywhere else only a label that says nothing but "Name, speaking" counts: a chat line, a caption
                    # or a sentence that happens to contain the words is never a speaker
                    for rx in _T_SPEAKING:
                        m = rx.fullmatch(label.strip())
                        name = _t_clean(m.group(1)) if m else ""
                        if name and _proper_name(name):
                            speaking.append(name)
                if in_roster:
                    p = _t_persona(label)
                    if p:
                        participants.append(p[0])
                        if p[1]:
                            speaking.append(p[0])
                    m = _T_ME.match(label)
                    if m:
                        who = _t_clean(m.group(1))
                        marks.append(who)
                        participants.append(who)
        _walk(tree, visit)
    own = set(mine)
    me, amb = _one(marks)
    if me:
        own.add(_low(me))
    return Reading([s for s in speaking if _low(s) not in own], participants, me, ambiguous=amb)


# ---- Webex desktop app ---------------------------------------------------------------------------
# The Participants outline holds rows described "Name, Host, speaking, me"; with the panel closed, the floating
# video tile says "Name, , , speaking, Video on" in that fixed English shape, and only that explicit mark is used.
_W_TILE = re.compile(r"^(.+?),\s*,\s*,\s*speaking,\s*Video (?:on|off),?$", re.I)
_W_ROSTER = re.compile(r"^participants(?:\s|$)", re.I)
_W_MARK = re.compile(r"^(?:host|presenter|me|muted|unmuted|speaking|using phone|unverified)$", re.I)


def _w_row_name(description: str) -> str | None:
    fields = [f for f in re.split(r"\s*[,،]\s*", unicodedata.normalize("NFKC", description)) if f]
    status = next((i for i, f in enumerate(fields) if i > 0 and _W_MARK.match(f)), -1)
    name = ", ".join(fields[:status]) if status > 0 else ""
    return name if name and not _W_MARK.match(name) else None


def read_webex(windows: list[dict], my_names=()) -> Reading:
    speaking: list[str] = []
    participants: list[str] = []
    marks: list[str] = []

    def visit(n: dict, up) -> None:
        if n.get("r") == "AXGroup" and n.get("t"):
            m = _W_TILE.match(unicodedata.normalize("NFKC", n["t"]).strip())
            if m and 2 <= len(m.group(1).strip()) <= 60:
                speaking.append(m.group(1).strip())
        if not any(a.get("r") == "AXOutline" and _W_ROSTER.match((a.get("d") or a.get("t") or "").strip()) for a in up):
            return
        found = {"name": _w_row_name(n["d"]) if n.get("r") == "AXRow" and n.get("d") else None}
        found["row"] = bool(found["name"])
        labels: list[str] = []

        def inner(x: dict, _u) -> None:
            if n.get("r") == "AXCell" and x.get("i") == "GenericParticipantListCellView":
                found["row"] = True
            labels.extend(t for t in (x.get("d"), x.get("t"), x.get("v")) if t)
            if not found["name"] and x.get("r") in STATIC_TEXT:
                found["name"] = x.get("v") or x.get("t")
        _walk(n, inner)
        if not found["row"] or not found["name"]:
            return
        name = unicodedata.normalize("NFKC", found["name"]).strip()
        if not 2 <= len(name) <= 60:
            return
        label = ", ".join(labels)
        participants.append(name)
        if re.search(r"(?:^|[,،]\s*)speaking(?:\s*[,،]|$)", label, re.I):
            speaking.append(name)
        if re.search(r"(?:^|[,،]\s*)me(?:\s*[,،]|$)", label, re.I):
            marks.append(name)

    for w in windows:
        _walk(w.get("tree") or {}, visit)
    me, amb = _one(marks)
    mine = {_low(n) for n in (me, *my_names) if n}
    return Reading([s for s in speaking if _low(s) not in mine], participants, me, ambiguous=amb)


def parse(kind: str, windows: list[dict], my_names=()) -> Reading:
    """What the app of this kind ("zoom", "teams", "webex") shows. An unknown kind reads nothing."""
    cut = any(w.get("truncated") for w in windows)
    if kind == "zoom":
        r = read_zoom(windows)
        mine = {_low(n) for n in (r.me, *my_names) if n}
        r = Reading([s for s in r.speaking if _low(s) not in mine], r.participants, r.me, ambiguous=r.ambiguous)
    elif kind == "teams":
        r = read_teams(windows, my_names)
    elif kind == "webex":
        r = read_webex(windows, my_names)
    else:
        r = Reading()
    r.truncated = cut
    return r


_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v", "phd", "md", "esq"}
_PARTICLES = {"de", "del", "della", "der", "den", "di", "da", "das", "do", "dos", "du", "la", "le", "van", "von", "ter",
              "ten", "y", "e", "bin", "binti", "al", "el", "ibn", "zu"}         # (one list: the name check and the gate)
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def _name_tokens(name: str, keep_suffixes: bool = False) -> list[str]:
    """A name as plain tokens: accents, case, punctuation, commas and suffixes (Jr, III) gone."""
    kept: list[str] = []
    base_latin = False
    for c in unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", str(name))):
        if unicodedata.combining(c):
            if base_latin:
                continue                      # an accent on a Latin letter ("é"): dropped; on other scripts it is kept
        else:
            base_latin = unicodedata.name(c, "").startswith("LATIN")
        kept.append(c)
    plain = unicodedata.normalize("NFKC", "".join(kept)).casefold()
    # words are runs of letters, marks and digits: a vowel sign or a tone mark (Thai, Hindi...) stays inside its word
    tokens = "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in plain).split()
    if keep_suffixes:
        return tokens
    while len(tokens) > 1 and tokens[-1] in _SUFFIXES:     # only a LAST word is a suffix ("Md Rahim" keeps its Md)
        tokens = tokens[:-1]
    return tokens


def _split_suffix(tokens: list[str]) -> tuple[list[str], tuple[str, ...]]:
    """(the name's words, its trailing suffix words): "alex morgan jr" -> (["alex", "morgan"], ("jr",))."""
    suffix: list[str] = []
    while len(tokens) > 1 and tokens[-1] in _SUFFIXES:
        suffix.insert(0, tokens[-1])
        tokens = tokens[:-1]
    return tokens, tuple(suffix)


def same_person(name: str, mine, loose: bool = True) -> bool:
    """Whether a tile's name is the user. The order of the words, commas ("Morgan, Alex"), accents, suffixes and extra
    middle names do not matter ("Alex J Morgan" is "Alex Morgan"); Chinese, Japanese and Korean names also match without
    their spaces. A single word matches when it is one of the user's names ("Alex"), and a name with an initial
    ("Alex M.") when the initial is the user's. Another person sharing only the first name ("Alex Chen") is not the user."""
    a = _name_tokens(name)
    if not a:
        return False
    for m in mine:
        b = _name_tokens(m)
        if not b:
            continue
        sa, sb = set(a), set(b)
        if loose:
            small, big = (sa, sb) if len(sa) <= len(sb) else (sb, sa)
            if len(small) >= 2 and small <= big:
                return True
        else:
            # the gate: the same words ("Sam Lee-Park" is not "Sam Lee"). A middle initial may differ; particles
            # (van, de...) must be the same on both sides, and a suffix (Jr, III) on one side only is another person.
            ca, sufa = _split_suffix(_name_tokens(name, True))
            cb, sufb = _split_suffix(_name_tokens(m, True))
            if sufa != sufb:
                continue
            ca, cb = {t for t in ca if len(t) > 1}, {t for t in cb if len(t) > 1}
            pa, pb = ca & _PARTICLES, cb & _PARTICLES
            if (pa or pb) and pa != pb:
                continue
            ra, rb = ca - pa, cb - pb
            if min(len(ra), len(rb)) < 2:           # a name made of particles ("Anh Le", "Van Nguyen"): all its words
                ra, rb = ca, cb
            if len(ra) >= 2 and ra == rb:
                return True
        if _CJK.search(name) and _CJK.search(m) and "".join(a) == "".join(b) and (loose or len("".join(a)) >= 2):
            return True
        if not loose:
            continue                          # the gate asks for a full name; the short forms only filter speakers
        if len(a) == 1 and len(a[0]) > 1 and a[0] in sb:
            return True
        if len(a) == 2 and sorted(map(len, a)) == [1, len(max(a, key=len))]:
            word, initial = (a[0], a[1]) if len(a[1]) == 1 else (a[1], a[0])
            if word in sb and any(t != word and t.startswith(initial) for t in b):
                return True
    return False


def start_recovery():
    """Once when Mint starts: if a Teams call left a note of the switches Mint turned on (Mint died, or Teams refused to
    undo them), undo them in a short daemon thread. Whatever the preview setting is now: a note can only exist if the
    preview was on once, and its switches must not stay on for good. Needs a note and (checked by recover_tree) the
    permission. Returns the thread, or None."""
    try:
        if not STATE_FILE.exists():
            return None
    except OSError:
        return None
    thread = threading.Thread(target=recover_tree, daemon=True, name="meeting-ax-recover")
    thread.start()
    return thread


def _account_full_name() -> str:
    """The Mac account's full name (a function of its own so tests never ask this Mac)."""
    import Foundation
    return str(Foundation.NSFullUserName() or "")


def own_names(prefs_name: str = "", account=None, meta: dict | None = None) -> list[str]:
    """What the user may be called in a call app: the name in Settings, the calendar event's own entry, and the Mac
    account's full name. Without any of them the speaker timeline is not written (nobody to tell the user from)."""
    names: list[str] = []
    for n in (prefs_name,):
        if n and n.strip():
            names.append(" ".join(n.split()))
    for p in ((meta or {}).get("event") or {}).get("attendees") or []:
        if isinstance(p, dict) and p.get("self"):
            name = " ".join(str(p.get("name") or "").split())
            if name and "@" not in name:
                names.append(name)
    try:
        if account is None:
            account = _account_full_name
        full = " ".join(str(account() or "").split())
        if full:
            names.append(full)
    except Exception:
        pass
    return _uniq(names)


def kind_for(call: dict) -> str:
    """"zoom", "teams" or "webex" for the call being recorded (its app is the name the user knows, "zoom.us"), else ""."""
    app = str((call or {}).get("app") or "").lower()
    if ":" in app:
        return ""                                          # a browser tab ("com.google.chrome:meet.google.com")
    if "zoom" in app:
        return "zoom"
    if "teams" in app:
        return "teams"
    if "webex" in app or "cisco" in app:
        return "webex"
    return ""


# ---- Reading the real windows (PyObjC; never runs in tests) ------------------------------------

def trusted() -> bool:
    """Whether Mint may read other apps' windows. Only looked at: never asks, so no prompt appears during a call."""
    try:
        import ApplicationServices
        return bool(ApplicationServices.AXIsProcessTrusted())
    except Exception:
        return False


_real_trusted = trusted          # (tests replace `trusted`; this keeps the real one reachable)


_KEYS = ["AXRole", "AXSubrole", "AXDescription", "AXTitle", "AXValue", "AXIdentifier", "AXDOMClassList", "AXChildren",
         "AXDOMIdentifier"]


class _Walker:
    """Copies an element and what is under it, read-only, bounded by depth, element count and a deadline."""

    def __init__(self, ax, limit: int, depth: int, seconds: float, zoom: bool) -> None:
        self.ax, self.left, self.depth, self.zoom = ax, limit, depth, zoom
        self.deadline = time.monotonic() + seconds

    def copy(self, element, depth: int = 0) -> dict:
        self.left -= 1
        if time.monotonic() > self.deadline:
            self.left = 0
        err, vals = self.ax.AXUIElementCopyMultipleAttributeValues(element, _KEYS, 0, None)
        vals = list(vals or []) if err == 0 else []

        def at(i):
            v = vals[i] if i < len(vals) else None
            return None if v is None or type(v).__name__.startswith("AXValue") else v

        def text(i):
            v = at(i)
            return str(v)[:300] if isinstance(v, str) and v else None
        role = text(0) or ""
        node: dict = {"r": role}
        for key, i in (("s", 1), ("d", 2), ("t", 3), ("i", 5)):
            if text(i):
                node[key] = text(i)
        if role not in ("AXTextField", "AXTextArea") and text(4):            # what someone types is never copied
            node["v"] = text(4)
        if "i" not in node and text(8):
            node["i"] = text(8)
        classes = at(6)
        if isinstance(classes, (list, tuple)) and classes:
            node["c"] = [str(c) for c in classes[:20]]
        if self.zoom and role == "AXTabGroup" and "," in node.get("d", ""):  # a Zoom tile says it all
            return node
        kids = at(7)
        if depth < self.depth and isinstance(kids, (list, tuple)) and kids:
            out = []
            for k in kids:
                if self.left <= 0:
                    break
                out.append(self.copy(k, depth + 1))
            node["k"] = out
        return node


def _running(kind: str):
    """(pid, bundle) of the running app for this kind, the frontmost first; None when it is not running."""
    import AppKit
    found = []
    for bundle in BUNDLES.get(kind, ()):
        for app in AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundle) or []:
            found.append((bool(app.isActive()), int(app.processIdentifier()), bundle))
    found.sort(key=lambda x: not x[0])
    return (found[0][1], found[0][2]) if found else None


def read_windows(kind: str) -> list[dict] | None:
    """The call app's windows as trees, or None when the app is not running. [] when it cannot be read right now.
    One bounded reading: at most MAX_NODES elements and BUDGET_SECONDS."""
    import ApplicationServices as ax
    target = _running(kind)
    if not target:
        return None
    pid, bundle = target
    app = ax.AXUIElementCreateApplication(pid)
    ax.AXUIElementSetMessagingTimeout(app, 0.3)
    err, wins = ax.AXUIElementCopyAttributeValue(app, "AXWindows", None)
    if err != 0 or not wins:
        return []
    walker = _Walker(ax, MAX_NODES.get(kind, 2000), MAX_DEPTH.get(kind, 30), BUDGET_SECONDS, kind == "zoom")
    out = []
    for w in list(wins)[:MAX_WINDOWS]:
        if walker.left <= 0:
            break
        item: dict = {"tree": walker.copy(w)}
        err, title = ax.AXUIElementCopyAttributeValue(w, "AXTitle", None)
        if err == 0 and title:
            item["title"] = str(title)[:200]
        out.append(item)
    if out and (walker.left <= 0 or len(out) < min(len(wins), MAX_WINDOWS)):
        out[0]["truncated"] = True              # the walk ran out of time or elements: a missing speaker proves nothing
    return out


_ASKS = ("AXManualAccessibility", "AXEnhancedUserInterface")
STATE_FILE = Path.home() / "Library" / "Application Support" / "Mint" / "teams-tree-ask.json"


_LOCK = threading.RLock()   # one at a time: asking Teams, saving/forgetting the note, recovering from it
_LIVE: set = set()          # the samplers of this process that are running: their Teams switches are in use


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except (OSError, ValueError, TypeError):
        return True                    # not ours to signal (or unclear): it is there, so leave its note alone
    return True


def _in_use(token: dict, skip=None) -> bool:
    """The note belongs to a call that is going on: a sampler of this process is running, a recording is in progress, or
    the Mint process that wrote the note (Lite and the full app are separate processes) is still alive."""
    if _LIVE - {skip}:
        return True
    try:
        from mint.tools import meetings
        if meetings.is_recording():
            return True
    except Exception:
        pass
    owner = token.get("owner")
    return bool(owner) and owner != os.getpid() and _alive(owner)


def _save_state(token) -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_name(STATE_FILE.name + ".tmp")
        tmp.write_text(json.dumps({**token, "owner": os.getpid()}))
        os.replace(tmp, STATE_FILE)                # whole or not at all
    except OSError:
        log.debug("teams-tree-ask.json", exc_info=True)


def _forget_state() -> None:
    try:
        STATE_FILE.unlink()
    except OSError:
        pass


def recover_tree(skip=None) -> None:
    """If Mint was stopped in the middle of a Teams call, the two switches it turned on are still on: put them back
    when that same Teams process (same pid) is still running. The note is forgotten when Teams is gone or is a new
    process (nothing to put back), when it is unreadable, or when every switch went back; if Teams refuses, it stays for
    the next try. Nothing is asked without the Accessibility permission. `skip` is the reader that calls this for
    itself (it does not count as a live call). The whole check-and-restore holds the lock that a starting call needs
    to ask Teams, and reads the note again inside it, so a call that starts meanwhile is never undone."""
    if not trusted():
        return
    with _LOCK:
        try:
            token = json.loads(STATE_FILE.read_text())
        except OSError:
            return
        except ValueError:
            _forget_state()
            return
        if isinstance(token, dict) and _in_use(token, skip):
            return                                  # a live call's switches: not now (the note stays for later)
        try:
            target = _running("teams")
            if not (isinstance(token, dict) and target and target[0] == token.get("pid")
                    and isinstance(token.get("changed"), dict)):
                _forget_state()
                return
            restore_tree({"pid": token["pid"],
                          "changed": {k: bool(v) for k, v in token["changed"].items() if k in _ASKS}})
        except Exception:
            log.debug("recovering Teams' tree switches", exc_info=True)


def _noted_changes(pid: int) -> dict:
    try:
        token = json.loads(STATE_FILE.read_text())
        if token.get("pid") == pid and isinstance(token.get("changed"), dict):
            return {k: bool(v) for k, v in token["changed"].items() if k in _ASKS}
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def ask_tree(kind: str):
    """Ask a Chromium-based Teams to build its page's tree, the way screen readers do, once for the whole call: the old
    values of both switches are read first, only a switch that is off is turned on (and only if the app accepts it),
    and the token returned says exactly what to put back. None when the app is not running or needs no asking."""
    if kind != "teams":
        return None
    try:
        with _LOCK:
            return _ask_tree_locked(kind)
    except Exception:
        log.debug("asking Teams for its tree", exc_info=True)
        return None


def _ask_tree_locked(kind: str):
    try:
        import ApplicationServices as ax
        target = _running(kind)
        if not target or target[1] not in ASK_TREE:
            return None
        app = ax.AXUIElementCreateApplication(target[0])
        ax.AXUIElementSetMessagingTimeout(app, 0.3)
        changed = _noted_changes(target[0])        # switches an earlier, unrecovered run turned on stay ours
        for attr in _ASKS:
            if attr in changed:
                continue
            err, old = ax.AXUIElementCopyAttributeValue(app, attr, None)
            if err == 0 and old is not None and bool(old):
                continue                                          # already on (the user's own): leave it alone
            if ax.AXUIElementSetAttributeValue(app, attr, True) == 0:
                changed[attr] = bool(old) if err == 0 and old is not None else False
        token = {"pid": target[0], "changed": changed}
        if changed:
            _save_state(token)                   # so a Mint that dies mid-call can put them back (recover_tree)
        return token
    except Exception:
        log.debug("asking Teams for its tree", exc_info=True)
        return None


def restore_tree(token) -> bool:
    """Put back exactly what ask_tree changed (nothing for a switch it did not touch). True when every switch went
    back (the note is forgotten then); False when Teams refused or could not be reached (the note stays)."""
    if not token or not token.get("changed"):
        return True
    try:
        import ApplicationServices as ax
        with _LOCK:
            app = ax.AXUIElementCreateApplication(token["pid"])
            ax.AXUIElementSetMessagingTimeout(app, 0.3)      # a hung Teams must not hold the call's end for seconds
            ok = True
            for attr, old in token["changed"].items():
                if ax.AXUIElementSetAttributeValue(app, attr, old) != 0:
                    ok = False
            if ok:
                _forget_state()
            return ok
    except Exception:
        log.debug("restoring Teams' tree switches", exc_info=True)
        return False


class Sampler:
    """Reads who is speaking in a native call app into active.jsonl until stop(), one line each time the set changes.
    `started` is time.time() when the recording's clock began. `read` (tests) replaces the way windows are read
    (`read(kind) -> windows, [] or None`)."""

    def __init__(self, folder, started: float, kind: str, read=None, my_names=(), clock=None, every: float = EVERY,
                 ask=None, restore=None, recover=None) -> None:
        self.folder, self.started, self.kind = Path(folder), float(started), kind
        self._read = read or read_windows
        self._ask, self._restore = ask or ask_tree, restore or restore_tree
        self._recover = recover or (lambda: recover_tree(skip=self))     # this reader itself is not "a live call"
        self._token = None
        self._asked = False
        self.my_names, self.every = tuple(my_names), every
        self._clock = clock or time.time
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last: tuple[str, ...] | None = None
        self.lines = 0
        self.fails = 0
        self.skips = 0
        self._gone_since: float | None = None
        self._now = time.monotonic
        self._ask_after = 0.0

    def start(self) -> None:
        _LIVE.add(self)
        self._thread = threading.Thread(target=self._run, daemon=True, name="meeting-ax")
        self._thread.start()

    def stop(self, wait: float = 3.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(wait)

    def _run(self) -> None:
        try:
            try:
                self._recover()            # on this thread, never on the recording's start
            except Exception:
                log.debug("recovering", exc_info=True)
            while not self._stop.is_set():
                began = time.monotonic()
                if not self.tick():
                    break
                took = time.monotonic() - began
                self._stop.wait(max(self.every, took * 2))      # a slow app is read less often
        except Exception:
            log.info("native speaker timeline stopped", exc_info=True)
        finally:
            self._finish()

    def tick(self) -> bool:
        """One reading. False when the reader should stop (the app has been gone for a while)."""
        if not self._asked and self._now() >= self._ask_after:
            try:
                self._token = self._ask(self.kind)
            except Exception:
                log.debug("asking for the tree", exc_info=True)
            self._asked = self._token is not None or self.kind != "teams"
            if not self._asked:
                self._ask_after = self._now() + ASK_RETRY       # not every second
        try:
            windows = self._read(self.kind)
        except Exception:
            log.debug("reading the call window", exc_info=True)
            windows = []
        if windows is None:
            now = time.monotonic()
            if self._gone_since is None:
                self._gone_since = now
            self._skipped()                                    # the last name must not stay lit while the app is gone
            return now - self._gone_since < GONE_AFTER
        self._gone_since = None
        if not windows:
            self.fails += 1
            if self.fails >= FAILS_BEFORE_QUIET:
                self._note(())
            return True
        self.fails = 0
        reading = parse(self.kind, windows, self.my_names)
        if self._stop.is_set():
            return False                                   # stop() came while the app was being read: write nothing
        mine = [n for n in (reading.me, *self.my_names) if n]
        # The same rule for every app: a reading says who speaks only when the user's own tile or row is positively in
        # it ("(me)", "(You)", "Myself video", or a participant that is the user by name). Otherwise the lit tile
        # could be the user under a nickname, so this reading says nothing.
        # Only a positive mark ("(me)") or a FULL name (two words or more) opens it: another "Alex" does not.
        if not reading.me and not any(same_person(p, mine, loose=False) for p in reading.participants):
            return self._skipped()
        if reading.ambiguous:
            return self._skipped()                         # two different names marked as "me": nobody is known
        if reading.truncated and not reading.speaking:
            return self._skipped()                         # a reading cut short by its budget is not "nobody"
        self.skips = 0
        self._note(tuple(sorted(n for n in reading.speaking if not same_person(n, mine))))
        return True

    def _skipped(self) -> bool:
        """A reading that says nothing (the user's tile is not in it, or it was cut short). Never writes a name; but
        after a few in a row the last speaker is cleared, so one name is not kept lit for the rest of the call."""
        self.skips += 1
        if self.skips >= FAILS_BEFORE_QUIET:
            self._note(())
        return True

    def _note(self, names: tuple[str, ...]) -> None:
        if names == self.last or (self.last is None and not names):
            return
        self.last = names
        row = {"t": round(self._clock() - self.started, 2),
               "names": [meeting_active.clean_name(n)[:40] for n in names[:6]]}
        try:
            meeting_active._append(self.folder, [row])
            self.lines += 1
        except OSError:
            log.debug("active.jsonl", exc_info=True)

    def _finish(self) -> None:
        _LIVE.discard(self)
        try:
            self._restore(self._token)
        except Exception:
            pass
        if self.lines:
            try:
                meeting_active._append(
                    self.folder, [{"t": round(self._clock() - self.started, 2), "names": [], "end": True}])
            except OSError:
                pass


def sampler_for(call: dict, folder, started: float, my_names=(), trusted_fn=None, read=None):
    """A Sampler for the call being recorded when it is Zoom, Teams or Webex and Mint may read windows; else None
    (no permission means nothing starts, quietly)."""
    kind = kind_for(call)
    if not kind or not (trusted_fn or trusted)():
        return None
    return Sampler(folder, started, kind, read=read, my_names=my_names)
