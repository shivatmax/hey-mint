# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Screenshots and the clipboard.

* screenshot - the whole screen, the front window or a named one (covered, in another Space or
  full screen: see "a named window" below), "this image"
  or any element named (found in the accessibility tree, e.g. the biggest
  picture on the page), an exact region or size, or a box the user drags.
  Saved where macOS saves screenshots (the Desktop unless changed), optionally
  resized to an exact size, and copied to the clipboard.
* clipboard - what is on it (text, an image, files), copy text / a file / an
  image / the path or address of "this", paste into the front app, clear, and
  a history of recent copies to bring one back.

The history (text, pictures, files; how long, how many and from which apps is chosen in
Settings: core/clip_rules.py) is kept on this Mac only, in
Application Support/Mint/clipboard (mode 700), so it survives a restart. Anything a
password manager marks as concealed, and text that looks like a password, key or card
number, is never kept there. Screenshots taken by Mint are numbered in it, so "paste the
last three screenshots into the chat" pastes them one after another.

Named clips: "pin this as the invoice template", then "paste the invoice template".
Secrets: "this is my OpenAI key" / "save this password as bank" puts what is on the
clipboard into the macOS Keychain (never a file, never the model); "copy my OpenAI key"
puts it back - hidden from clipboard managers, cleared after a minute. Mint never reads a
secret out and never pastes into a password field. Mint's own windows are excluded from
capture (see effects.SHARING), so the orb never appears in a screenshot.
"""

from __future__ import annotations

import datetime
import functools
import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path

from mint.core import clip_rules, pools

log = logging.getLogger("mint.clip")

# google.genai (the tool declarations) loads only when the declarations are built: Mint Lite uses this module for the
# clipboard history and must not carry it.
LITE = False                       # set by Mint Lite: it owns the watcher and the window; no Mint-only modules


def _genai():
    from google.genai import types
    return types


def _fn(name, description, properties, required=None):
    types = _genai()
    return types.FunctionDeclaration(
        name=name, description=description,
        parameters=types.Schema(type=types.Type.OBJECT,
                                properties={k: types.Schema(**v) for k, v in properties.items()},
                                required=required or []))


def _enum(values, description):
    return {"type": _genai().Type.STRING, "enum": list(values), "description": description}


def declarations() -> list:
    types = _genai()
    STRING, BOOLEAN, INTEGER = ({"type": types.Type.STRING}, {"type": types.Type.BOOLEAN},
                                {"type": types.Type.INTEGER})
    return [
        _fn("screenshot",
            "Take a screenshot and save it as a file (and copy it to the clipboard). what: screen (the whole "
            "display), window (one app window: target = the app, e.g. 'Google Chrome', 'Claude', 'iTerm', "
            "'Terminal', and/or title = words from that window's or browser tab's title; no target = the front "
            "window. Works even when the window is covered, in another Space/desktop or a full-screen app - "
            "never switch to it first), element "
            "('this image', 'the chart', 'the sidebar' - target describes it; with no target, the biggest "
            "picture in the front window), region (target = 'x,y,width,height' in screen points, or just "
            "`size` for a box of that size in the middle of the front window), or select (the user drags a box "
            "themselves). size='1280x720' resizes the result to exactly that many pixels (cropping evenly if "
            "the shape differs); size='800' makes it 800 wide. Use this, not look, when the user wants a "
            "screenshot.",
            {"what": _enum(("screen", "window", "element", "region", "select"), "what to capture"),
             "target": STRING,
             "title": {**STRING, "description": "for window: words from the window or tab title ('Slack', 'invoice')"},
             "size": {**STRING, "description": "optional output size: 'WIDTHxHEIGHT' or 'WIDTH'"},
             "copy": {**BOOLEAN, "description": "also put the image on the clipboard (default true)"},
             "save": {**BOOLEAN, "description": "save a file (default true)"},
             "name": {**STRING, "description": "optional file name"},
             "path": {**STRING, "description": "where to save when the user says: a folder ('~/Documents/shots') "
                                               "or a file path ending in .png/.jpg ('~/MintBench/x.png'); default: "
                                               "where macOS saves screenshots"},
             "format": _enum(("png", "jpg"), "default png")},
            ["what"]),
        _fn("clipboard",
            "Manage the clipboard. get (what is on it: text, an image, or files); copy (put `text` on it); "
            "copy_file (put the file at `path` on it, so pasting in Finder or a chat attaches the file); "
            "copy_image (the image file at `path`, as a picture); copy_path (copy the path of `path`; with no "
            "path: the file selected in Finder, else the address of the page open in the browser, else the "
            "file open in the front window); copy_selection (copy what is selected in the front app); paste "
            "(paste into the front app - first putting `text` on the clipboard if given); open (the clipboard "
            "window: everything copied and screenshotted, with filters and multi-select); history (recent "
            "copies, shown as a card; kind filters: text, image, screenshot, files); restore (put history item "
            "`index` back - 1 is the newest copy, so 'the one before the last two' is 3; call history first "
            "unless you already have the numbered list); to_file (write copied texts into a text file exactly as copied - `path`, the newest `count` or `indexes`, oldest first, "
            "added below what is there; use it instead of retyping them); save (save history item `index` or `indexes` "
            "(1 = newest) as files - text as a .txt named from its first words, a picture as .png, copied files as "
            "copies - in Downloads, or the folder `path` if the user named one); paste_many (paste several history items into the front "
            "app one after another: the last `count` of `kind`, e.g. the last 5 screenshots, or `indexes`); "
            "pin (keep what is on the clipboard, or history item `index`, under `label`); pins; paste_pin / "
            "copy_pin (`label`); unpin; "
            "save_secret (put what is ON THE CLIPBOARD NOW into the macOS Keychain as `label` - a password, API "
            "key or token; the value never reaches you); copy_secret (`label`: back on the clipboard, hidden, "
            "cleared after a minute); secrets (their names only); forget_secret; clear.",
            {"action": _enum(("get", "copy", "copy_file", "copy_image", "copy_path", "copy_selection", "paste", "to_file",
                              "save", "open", "history", "restore", "paste_many", "pin", "pins", "paste_pin", "copy_pin", "unpin",
                              "save_secret", "copy_secret", "secrets", "forget_secret", "clear"), "what to do"),
             "text": STRING, "path": STRING,
             "index": {**INTEGER, "description": "for restore / pin / save: the number from history (1 = newest)"},
             "count": {**INTEGER, "description": "for paste_many: how many (newest ones, pasted oldest first)"},
             "kind": _enum(("any", "text", "image", "screenshot", "files"), "for history / paste_many"),
             "indexes": {"type": types.Type.ARRAY, "items": types.Schema(type=types.Type.INTEGER),
                         "description": "for paste_many / save: history numbers"},
             "label": {**STRING, "description": "for pins and secrets: the name ('invoice template', 'OpenAI key')"}},
            ["action"]),
    ]


NAMES = ("screenshot", "clipboard")

PROMPT = """
# Screenshots and the clipboard
- "Take a screenshot" = screenshot, never look (look only shows YOU the screen). A window works even in
  another Space or full screen - don't switch to it first. Say where it was saved and that it is copied.
- "Copy X" = clipboard copy; history and restore for earlier copies (1 = the newest). Never paste into a
  password field. A key or password on the clipboard: save_secret label=...; copy_secret to use it. Never ask
  the user to say or type a secret, never repeat one. The how-to skill "Take a screenshot or use the
  clipboard" has the rest."""


# --- the pasteboard ---------------------------------------------------------------------------

_CONCEALED = {"org.nspasteboard.ConcealedType", "org.nspasteboard.TransientType",
              "org.nspasteboard.AutoGeneratedType", "com.agilebits.onepassword"}


def _guards():
    """The module with `_blocked`, `_SECRET_DIRS`, `_SECRET_NAMES` and `_password_field`: harness_tools in the full Mint
    (tests and tools patch its names), the light safe_paths in Mint Lite (which never loads the tools)."""
    if LITE:
        from mint.core import safe_paths
        return safe_paths
    from mint.tools import harness as harness_tools
    return harness_tools


def _board():
    import AppKit
    return AppKit.NSPasteboard.generalPasteboard()


def _types(board) -> list[str]:
    return [str(t) for t in (board.types() or [])]


def _files(board) -> list[str]:
    import AppKit
    urls = board.readObjectsForClasses_options_([AppKit.NSURL], {AppKit.NSPasteboardURLReadingFileURLsOnlyKey: True})
    return [str(u.path()) for u in (urls or [])]


def _image(board):
    import AppKit
    images = board.readObjectsForClasses_options_([AppKit.NSImage], None)
    return images[0] if images else None


def _secret(text: str) -> bool:
    from mint.core.safe_paths import has_secret
    return has_secret(text) or _password(text) or _token(text)


_SIGNS = set("!#$%^&*?~")
# What has a small letter, a capital, a digit and a sign too, but is no password. File and link endings are named one by one: any
# ending at all would let passwords with a full stop through.
_FILES = ("7z ai aac app avi bak bash bib bin bmp c cc cfg conf cpp cs css csv dart db deb diff dmg doc docm docx dotx eml env eps epub exe fig flac gif go "
          "gz h heic heif hpp htm html icns ico ics ini ipa ipynb iso jar java jpeg jpg js json jsonl jsx key kt log lua m m4a m4v markdown md "
          "mdx mkv mm mobi mov mp3 mp4 mpeg mpg msg numbers odp ods odt ogg otf pages patch pdf php pkg plist png potx ppt pptx ps1 psd py r rar raw "
          "rb rs rst rtf sass scss sh sketch sql sqlite sqlite3 srt svelte svg swift tar tex tgz tif tiff toml ts tsv tsx ttf txt vcf vtt vue "
          "wav webarchive webloc webm webp wma wmv woff woff2 xcodeproj xhtml xls xlsm xlsx xml xz yaml yml zip zsh").replace(" ", "|")
_SITES = "com|org|net|edu|gov|io|ai|co|app|dev|me|info|biz|page|site|blog|shop|store|tech|cloud|uk|us|eu|de|fr|in|jp|br|ca|au|nl|es|it|ch|se|pl"
_NO_PASSWORD = re.compile(
    rf".*\.(?i:{_FILES})~?"                                          # a file name: Q1&Q2-Results.xlsx
    rf"|(?:[\w-]+\.)+(?:{_SITES}|{_FILES})(?::\d+)?(?:\?[\w.-]+=.*|\#[\w-]+)|localhost(?::\d+)?[?#].*"     # a link without https://: example.com?id=Ab12
    r"|(?:mailto|tel|sms|magnet):.*|(?:[A-Za-z]:|\\|%\w+%)\\.*"      # ..., C:\Work\Alex2\R&D
    r"|[\w.-]+\?[\w.-]+=[\w.%+-]*|[?&]?[\w.-]+=[\w.%+-]*(?:&[\w.-]+=[\w.%+-]*)+"                # the end of a link: watch?v=Ab12, page=2&sortBy=Name
    r"|(?:[\w.-]|%[23][0-9A-F])+"                                    # words from a link: My%20File%202
    r"|[v^~=]*\d+(?:\.\d+)+(?:[-+~._#][0-9A-Za-z]+)*"                # a version: 1.2.3-Beta~4
    r"|[A-Za-z][\w.-]*[~!^]=\d+(?:\.\d+)+[\w.-]*"                    # a package: Flask~=2.0.1
    r"|=?(?:Sheet\d+!\$?[A-Z]{1,3}\$?\d+|\w+!\$[A-Z]{1,3}\$\d+)(?::\$?[A-Z]{1,3}\$?\d+)?"        # a cell: Sheet1!A1, Costs!$B$4
    r"|\w+!\$?[A-Z]{1,3}\$?\d+:\$?[A-Z]{1,3}\$?\d+|=[A-Za-z][\w.$!]*(?:[-+*^&][\w.$!]+)+"     # Data2!B2:C9, =Price*Qty2
    r"|(?i:issue|pr|order|invoice|room|ticket|task|bug|item|case|part|page|step)#\w+"            # Order#12345
    r"|(?:div|span|nav|section|main|header|footer|article|aside|form|input|button|img|table|ul|ol|li|a|p|h[1-6])#[\w-]+"   # nav#mainNav2
    r"|(?:US|CA|AU|NZ|HK|SG|C|A|S)\$\d[\d.]*(?i:k|m|bn|million|billion)?|\d+%[A-Za-z]+|(?:R&D|AT&T|Q&A)[\w-]*"   # US$5million, R&D-Budget2024
    r"|(?:[a-z_]\w*\.){2,}[A-Za-z_][\w$]*"                           # code: com.acme.shop.Order$Item2
    r"|\w+(?:::\w+)+[!&*?]?|[a-z_][\w$]*(?:\.[\w$]+)*(?:(?:\?\.|\?\?|!!?\.|&&|!==?)[A-Za-z_$][\w$]*(?:\.[\w$]+)*)+"        # user1?.homeCity
    r"|(?:#\w+)+|(\*\*?|~~)[\w.:-]+\1")                               # #Trip2024#Rome, **Step2**


def _unspaced(text: str) -> bool:
    """Chinese, Japanese, Thai...: a whole sentence there has no spaces, so it only looks like one word."""
    import unicodedata
    return any(unicodedata.category(c) == "Lo" for c in text if not c.isascii())


def _password(text: str) -> bool:
    """One short word with a small letter, a capital, a digit and a sign inside: how a password looks. The shape is
    the one Mint Drops hides (Words.looksSecret in mint-apps/drops/Sources/Board.swift); Drops saves nothing, so it makes no exceptions."""
    t = str(text or "").strip()
    if not 8 <= len(t) <= 64 or not _SIGNS.intersection(t[1:]) or any(c.isspace() or c in "()[]{}<>\"'`,;/" for c in t):
        return False
    if not (any(c.islower() for c in t) and any(c.isupper() for c in t) and any(c.isdigit() for c in t)):
        return False
    return not _unspaced(t) and not _NO_PASSWORD.fullmatch(t)


def _read_out(text: str) -> str | None:
    """The text as an answer may hold it (it goes to the AI, and into the chat history on disk): None when it is a password or key
    and little else; in a longer text only what looks like one is left out."""
    if "PRIVATE KEY" in text or _token(text) or len(text) < 500 and len(text.split()) <= 4 and _secret(text):
        return None
    return _redacted(text)


_LINK = re.compile(r"://|\]\(|^(?:[\w-]+\.)+[a-z]{2,}(?::\d+)?/", re.I)


def _random(word: str) -> bool:
    """Whether a word with a / in it is a key rather than a path, a branch or an address: letters and digits made by chance change
    their kind every other character, words and numbers do not ("Projects2026/AcmeLaunch" is 4 pieces in 22 characters)."""
    pieces = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", word)
    return len(pieces) >= 0.4 * sum(map(len, pieces)) or bool(_KEY_PREFIX.match(word))


def _redacted(text: str) -> str:
    """The text without the words that look like a password or key, without the rest of the line after "password:" and without the
    word after "token:". Links stay whole: the answer may be used to write the text anew."""
    from mint.core.safe_paths import SECRET_RE

    def word(found) -> str:
        w = found.group().strip(".,;:()[]<>\"'`")
        hide = _password(w) and not re.fullmatch(r"[A-Za-z]+\d[\d.]*\?", w) or not _LINK.search(w) and _token(w) and ("/" not in w or _random(w))       # (iPhone15? is a question)
        return "[hidden]" if hide else found.group()

    def key(found) -> str:
        return found.group() if found.group(1)[-1] in ":=" else "[hidden]"              # (the names before a value are done by then)
    text = re.sub(r"(?:password|passcode|passwd|(?<![A-Za-z])pass|pass(?=\s*=))[\"']?\s*[:=]\s*[^\n]*", "[hidden]", str(text), flags=re.I)
    text = re.sub(r"(?:api[_ -]?key|access[_-]?key|secret(?:[_-]?key)?|token)[\"']?\s*[:=]\s*(?:bearer\s+)?\S*", "[hidden]", text, flags=re.I)
    text = re.sub(rf"{SECRET_RE.pattern}\S*", key, text, flags=re.I)
    return re.sub(r"\S+", word, text)


def _said(entry: dict, name: str) -> str:
    """A clip's label or name as an answer says it. One made of the text's beginning is made again from the text without its
    passwords, or one that was cut in two would not look like one."""
    if entry.get("kind") == "text" and not entry.get("secret"):
        words = " ".join(str(entry.get("text") or "")[:400].split())
        if name and words.startswith(name):
            return _redacted(words)[:len(name)]
    return _redacted(name)


_KEY_PREFIX = re.compile(r"^(ghp_|gho_|ghs_|ghr_|github_pat_|xox[abpr]-|sk-|sk_live_|rk_live_|pk_live_|AKIA[0-9A-Z]{12}|"
                         r"ASIA[0-9A-Z]{12}|ya29\.|1//0|AMf-v|glpat-|npm_|pypi-|hf_|shpat_|SG\.|EAA)", re.I)


def _token(text: str) -> bool:
    """A copied key, token or password-like string on its own (an API key, an OAuth token, a base64 secret, a JWT,
    a private key): never kept. Ordinary words, names, links, paths, emails and hex ids (commits, UUIDs) are."""
    t = str(text or "").strip()
    if "-----BEGIN" in t and "PRIVATE KEY" in t:
        return True
    if not 20 <= len(t) <= 4096 or any(c.isspace() for c in t):
        return False
    if _KEY_PREFIX.match(t) and len(t) >= 24:
        return True
    if t.startswith(("http://", "https://", "/", "~", "www.", "file:")) or "@" in t or _unspaced(t):
        return False
    if re.fullmatch(r"[0-9a-fA-F-]+", t):
        return False                                    # a commit hash or a UUID
    if re.fullmatch(r"eyJ[\w-]+\.[\w-]+\.[\w-]+", t):
        return True                                     # a JWT
    if not any(c.isupper() for c in t) or re.search(r"\.[A-Za-z]{2,5}$", t):
        return False                                    # lowercase ids, file names
    import math
    from collections import Counter
    classes = sum((any(c.islower() for c in t), any(c.isupper() for c in t), any(c.isdigit() for c in t),
                   any(c in "+/=_-." for c in t)))
    counts = Counter(t)
    entropy = -sum(n / len(t) * math.log2(n / len(t)) for n in counts.values())
    return classes >= 3 and entropy >= 4.0 and sum(c.isdigit() for c in t) >= 2


# --- copied text for the AI, or for a file ------------------------------------------------------------

LEFT_OUT = "What looks like a password or key was left out; it says [hidden] there."
NOT_USED = "The clipboard holds what looks like a password or key, so Mint did not use it."

# A column's name that says passwords are under it: "Password", "Wi-Fi password", "userPassword", "API key (new)"...
_LABEL = re.compile(r"[\w .’'/&-]*?(?<!\d)(?:passwords?|(?<![a-z])pass words?|passcodes?|passphrases?|passwd|pwds?|(?:api|access|secret|private|license|wi-?fi|network|recovery)[ _-]?keys?"
                    r"|(?:client|app|api)[ _-]?secrets?|(?:access|auth|api|bearer|refresh)[ _-]?tokens?)\s*(?:\([^()]*\)|\d)?\s*:?", re.I)
# ... unless it is about something else: "Reset password", "Has password", "Then type your password".
_ABOUT = re.compile(r"\b(?:re-?set|forgot(?:ten)?|forget|changed?|changing|has|have|needs?|needed|requires?|required|no|not|show|hide|updated?|check|create|set|with|enter|"
                    r"save|share|find|fix|type|open|under|use|using|in|on|the|an?|and|or|to|of|for|is|are|manage|wrong|invalid|incorrect|bad|weak|max|min|age|lost|add|"
                    r"delete|remove|press|choose|click|select|go|see|then|by|without|via|about|if|when|own|every|each|there|copy|paste|grep|echo)\b", re.I)
# The names other columns have in a list of logins.
_FIELD = re.compile(r"(?:web ?)?site|url|link|address|host(?:name)?|server|domain|service|app|account|company|bank|(?:full |first |last )?name|title|user(?: ?name| ?id)?|log ?in"
                    r"|e-?mail(?: address)?|phone(?: number)?|mobile|notes?|comments?|port|role|town|city|type|environment|id|ssid|network|device|status|date|folder|location", re.I)
_ID = re.compile(r"(?:.*[\W_])?(?:id|ids|sku|hash|checksum|ref|reference)|.*[a-z]I[dD]s?", re.I)
# What stands under or beside such a name without being the password.
_NO_VALUE = re.compile(r"|[-–—•*.?:]+|\w|see .*|yes|no|y|n|true|false|none|null|n/?a|unknown|\[hidden\]|done|open|active|expired|revoked|to ?do|ok|required|optional|free|unlimited|string|text|varchar(?:\(\d+\))?"
                       r"|\d{1,3}|(?:(?:ctrl|alt|shift|cmd|option)[+-])+(?:[a-z]{1,9}|f?\d{1,2}|\W)|ctrl|alt|shift|cmd|[⌘⌥⇧⌃]\S*|\d+ ?(?:character|min|sec|second|minute|hour|day|week|month|year)s?|[$€£₹]?\d+[.,]\d+|(?:19|20)\d\d-\d\d-\d\d.*", re.I)
_MARKS = ("\t", "|", ";", ",")
_STRONG = re.compile(r"(?=.*\d)(?=.*[^\W\d])\S{7,}")          # one word with letters and numbers: "sunshine22"


def _bare(cell: str) -> str:
    return cell.strip(" \t\n\r\ufeff\u200b\u00a0").strip("*_`\"").strip()


def _label(cell: str) -> bool:
    cell = _bare(cell)
    if len(cell) > 80:
        return False
    cell = re.sub(r"^[^\w(]+|(?<=\w)\s*[.?]$|\s*(?:\([^()]*\)|\[[^\[\]]*\])$", "", cell)
    cell = re.sub(r"(?<=\w) (?:for [\w &.'’-]+|[-–/] [\w &.'’-]+|or pin)$|^the (?=\w)|^(?:sign|log)[ -]?(?:in|on) (?=\w)", "", cell, flags=re.I)        # "Password for VPN", "Sign-in password"
    return (len(cell) <= 60 and len(cell.split()) <= 5 and bool(_LABEL.fullmatch(cell)) and not _ABOUT.search(cell.replace("_", " "))
            and not _password(cell) and not _token(cell))


# The names other tables have.
_OTHER = re.compile(r"items?|price|cost|qty|quantity|amount|total|count|product|day|time|month|year|size|colou?r|order|weight|unit|task|owner|due", re.I)


def _title(row: list[str], width: int) -> bool:
    """Whether a line above a table's names is a title or a greeting rather than names or data: "Hi Sam, here are the logins"."""
    said = [cell.strip() for cell in row if cell.strip()]
    return len(said) != width or any(len(cell.split()) > 3 or cell[-1] in ".:!" for cell in said)


def _names(cell: str) -> bool:
    return _label(cell) or bool(_FIELD.fullmatch(_bare(cell).rstrip(":")))


def _clean_rows(rows: list[list[str]], loose: bool = False, starts: tuple = ()) -> list[list[str]]:
    """A copied table's cells without the passwords: what `_read_out` leaves out of any cell, and what is under a name such as "Password" in the
    first row (or beside it, in a list of names and values). `loose`: the cells were parted at ", ", so it may be ordinary sentences, and only a
    row of nothing but such names counts. `starts`: the rows after an empty line, where another table or an ordinary text may begin."""
    def clean(cell: str) -> str:
        if _label(cell) or re.fullmatch(r"[A-Za-z _-]+:", _bare(cell)):
            return cell
        if _password(_bare(cell)) and not _ORDINARY.fullmatch(_bare(cell)) or re.search(r"-----BEGIN[A-Z ]*PRIVATE KEY", cell):
            return "[hidden]"
        return _by_word(_apart(cell, _redacted))

    def value(cell: str, says: str) -> str:
        counted = re.search(r"(?:key|token)s\W*$", says, re.I) and re.fullmatch(r"[\d.]{1,6}[km]?(?: keys| tokens)?", _bare(cell), re.I)          # (API keys | 1204)
        return clean(cell) if counted or _NO_VALUE.fullmatch(_bare(cell)) else "[hidden]"

    if loose and len(rows[0]) >= 3 and all(len(row) == len(rows[0]) for row in rows) and all(len(cell.split()) <= 3 for cell in rows[0]) and (
            all(map(_names, rows[0])) or all(cell.strip()[:1].isupper() for cell in rows[0])):
        loose = False                                     # ("Site, Password, Owner", with as many cells in every row)
    if loose and all(len(row) == len(rows[0]) for row in rows) and any(_label(cell) and any(_STRONG.fullmatch(_bare(row[i])) for row in rows[1:]) for i, cell in enumerate(rows[0])):
        loose = False                                     # ("site, password, owner" over "acme, sunshine22, alex")
    top = next((n for n, row in enumerate(rows) if sum(bool(cell.strip()) for cell in row) >= 2), 0)           # (a title may stand above the names)
    first = rows[top] if rows else []
    said = [cell for cell in first if cell.strip()]
    # Names on the left and values on the right ("User | alex", "Password | sunshine22"), rather than names on top.
    beside = (not loose and len(first) == 2 and _names(first[0]) and not _names(first[1])
              and (len(rows) == 1 or sum(_names(row[0]) for row in rows[top:] if row) >= 2 or bool(_STRONG.fullmatch(_bare(first[1])))))
    counts = len(said) == 2 and any(_bare(cell).isdigit() for cell in said)                                                     # (Passwords | 12)

    def listed(n: int) -> bool:
        """Whether "Passwords" is a line of a checklist here ("Passwords | Sam", "Backups | Kim"), not the name of what is below."""
        row, below = rows[n], [line[0] for line in rows[n + 1:n + 40] if line and line[0].strip()]
        return (bool(row) and _label(row[0]) and bool(re.search(r"s\W*$", row[0])) and not any(map(_label, row[1:])) and not any(_names(cell) or _OTHER.fullmatch(_bare(cell)) for cell in row[1:])
                and all(re.fullmatch(r"[A-Z]?[a-z -]+", _bare(cell)) for cell in below))
    under = set() if beside or counts or loose and not all(map(_names, said)) or rows and listed(top) else {i for i, cell in enumerate(first) if _label(cell)}
    ids = {i for i, cell in enumerate(first) if _ID.fullmatch(_bare(cell))}
    out = []
    for n, row in enumerate(rows):
        said = [cell for cell in row if cell.strip()]
        if n > top and not beside and len(said) >= 2:
            plain = not loose and not any(ch.isdigit() for cell in said for ch in cell) and all(len(cell) <= 40 for cell in said)
            if any(map(_label, said)) and not listed(n) and (all(map(_names, said)) and (n in starts or not under) or plain and (n in starts or n == top + 1 and not under and _title(first, len(said)))):
                top, first, under, ids = n, row, {i for i, cell in enumerate(row) if _label(cell)}, set()          # (another table's names)
            elif n in starts and (len(row) != len(first) or len(rows) > n + 1 and n + 1 not in starts
                                  and all(_FIELD.fullmatch(_bare(cell)) or _OTHER.fullmatch(_bare(cell)) for cell in said)):
                under = set()
        new = [cell if n > top and i in ids and _token(cell) and not _KEY_PREFIX.match(cell.strip()) else clean(cell) for i, cell in enumerate(row)]
        ended = any(top < start <= n for start in starts)
        for i, cell in enumerate(row):
            if n > top and (i in under or i >= len(first) and len(first) - 1 in under):         # (longer than the names: a password with a comma in it)
                new[i] = clean(cell) if not any(c.isdigit() for c in cell) and (
                    ended and (" " in cell.strip() or not loose and cell[:1] == " ") or loose and len(first) == 2 and " " in cell.strip()) else value(cell, first[min(i, len(first) - 1)])
            elif i and _label(row[0]) and (beside or len(row) == 2 and _STRONG.fullmatch(_bare(cell))):          # (Password | sunshine22, on any line)
                new[i] = value(cell, row[0])
        if row and re.match(r"\W*pass(?:word|code|wd)\W*[:=]\s*\S", row[0], re.I):
            new = ["[hidden]" if cell.strip() else cell for cell in row]                         # "Password: a, b" is one password
        out.append(new)
    return out


def _clean_table(rows: list[list[str]], text: str) -> list[list[str]]:
    """The rows `text` was taken apart into (convert._split_table), without the passwords in them."""
    lines = text.strip("\n").splitlines()
    full = [n for n, line in enumerate(lines) if line.strip()]
    starts = [k for k in range(1, len(full)) if full[k] > full[k - 1] + 1] if len(full) == len(rows) else []
    return _clean_rows(rows, _loose(text), tuple(starts[:200]))


def _loose(text: str) -> bool:
    """Whether a text's cells are parted at ", " as in a sentence, rather than at tabs, bars or bare commas."""
    after = re.findall(r"[,;](.?)", text)
    return "\t" not in text and "|" not in text and 2 * after.count(" ") > len(after)


def _clean_lines(text: str) -> str:
    """A text without the passwords in the tables in it (and in one copied column under "Password"); every other line stays as it is."""
    import csv
    import io
    lines = text.split("\n")
    full = [n for n, line in enumerate(lines) if line.strip()]
    if len(full) > 1 and _label(lines[full[0]]):
        words = [_bare(lines[n]) for n in full[1:]]
        told = any(len(word.split()) > 4 or word[-1:] in tuple(".,:!?") and " " in word or re.search(r"\b(?:the|at|your|you|to|in|on|and|or|for|is)\b", word, re.I) for word in words)
        mixed = any(re.search(r"\d", word) for word in words if word.lower() != "1password")
        single = len(words) == 1 or 2 * sum(" " not in word for word in words) >= len(words)
        if not told and single and not (len(words) > 1 and all(map(_names, words))) and not any(mark in lines[n] for n in full for mark in _MARKS if mark != ",") and (mixed or not re.search(r"s\W*$", lines[full[0]])):
            for n in full[1:]:
                lines[n] = "[hidden]"
            return "\n".join(lines)

    def cells(line: str, mark: str) -> list[str]:
        if re.search(rf'(?:^|{re.escape(mark)})"', line):
            try:
                return next(csv.reader(io.StringIO(line, newline=""), delimiter=mark), [line])
            except csv.Error:
                pass
        return line.split(mark)

    def joined(row: list[str], mark: str, line: str) -> str:
        if not re.search(rf'(?:^|{re.escape(mark)})"', line):
            return mark.join(row)
        out = io.StringIO()
        csv.writer(out, delimiter=mark, lineterminator="").writerow(row)
        return out.getvalue()

    def records(mark: str) -> list[str]:
        """The lines, with a cell that goes over several lines (in quotes) in one piece."""
        out, n = [], 0
        while n < len(lines):
            piece, more = lines[n], 1
            if piece.count('"') % 2 and re.search(rf'(?:^|{re.escape(mark)})"', piece):
                while piece.count('"') % 2 and more < 60 and n + more < len(lines):
                    piece += "\n" + lines[n + more]
                    more += 1
                if piece.count('"') % 2:                  # (a quote that never ends)
                    piece, more = lines[n], 1
            out.append(piece)
            n += more
        return out

    for mark in _MARKS:
        if not any(mark in line for line in lines):
            continue
        lines, n = records(mark), 0
        while n < len(lines):
            inside = mark != "\t" and "\t" in lines[n] or mark != "|" and lines[n].lstrip().startswith("|")          # (of a cell of another table)
            head = cells(lines[n], mark) if mark in lines[n] and not inside and len(lines[n]) < 2000 else []
            said = [cell for cell in head if cell.strip()]
            above = False                                 # (a name in the middle of a table is no column's, unless the whole row is names)
            if n and mark in lines[n - 1]:
                before = cells(lines[n - 1], mark)
                titled = (n < 2 or mark not in lines[n - 2]) and _title(before, len(said))
                above = mark == "|" or len(before) == len(head) and not titled
            if not any(map(_label, head)) or above and not (len(said) == 2 and _label(head[0])) and not all(map(_names, said)):
                n += 1
                continue
            start = n                                     # ("User | alex" may stand above "Password | ...")
            while start and mark in lines[start - 1] and lines[start - 1].strip():
                start -= 1
            if any(map(_label, head[1:])) or len(said) > 2:
                start = n                                 # (names on top: what is above belongs to something else)
            end = n + 1
            while end < len(lines) and (mark in lines[end] or not lines[end].strip() and mark in next((line for line in lines[end:end + 20] if line.strip()), "")):
                end += 1
            block = [k for k in range(start, end) if lines[k].strip()]
            rows = [cells(lines[k], mark) for k in block]
            if mark == "|":
                rows = [row[1:-1] if len(row) > 2 and not row[0].strip() and not row[-1].strip() else row for row in rows]
            if len(rows) > 1 or mark == "\t":
                starts = tuple(i for i in range(1, len(block)) if block[i] > block[i - 1] + 1)
                new = _clean_rows(rows, _loose("\n".join(lines[start:block[starts[0]] if starts else end])), starts[:200])
                for k, was, now in zip(block, rows, new):
                    if was != now:
                        now = [cell if cell == old else old[:len(old) - len(old.lstrip())] + cell.strip() + old[len(old.rstrip()):] for cell, old in zip(now, was)]
                        lines[k] = f"|{'|'.join(now)}|" if mark == "|" and lines[k].strip().startswith("|") else joined(now, mark, lines[k])
            n = end
        lines = "\n".join(lines).split("\n")
    return "\n".join(lines)


# What has the look of a password in ordinary writing: "the iPhone15?", "#HappyNewYear2027!". ("Summer2026!" stays out: many passwords are like that.)
_ORDINARY = re.compile(r"[A-Za-z]+\d[\d.]*\?[.,]?|#(?:[A-Z][a-z]+){2,}(?:(?:19|20)\d\d)?[!?.,]*")


def _readable(word: str) -> bool:
    """Whether a long word is a name made of words and numbers ("Acme-Laptop-Sales-Q4-2026") rather than a key."""
    pieces = re.split(r"[-_]", word.strip(".,"))
    letters = sum(c.isalpha() for c in word)
    return (letters >= 6 and len(pieces) >= 3 and all(re.fullmatch(r"[A-Z]?[a-z]{1,11}|[A-Z]{1,5}|\d{1,6}|[A-Za-z]\d{1,5}|\d{1,2}[a-z]{1,2}\d{0,2}", piece) for piece in pieces)
            and 2 * sum(len(piece) for piece in pieces if re.fullmatch(r"[A-Z]?[a-z]{2,11}", piece)) >= letters and not _KEY_PREFIX.match(word))


# One cell or value of ordinary data: a name, an amount, a day, a version, an order ("KT-689"), an address, or a number set aside.
_DATUM = re.compile(r"|#?[A-Z]{1,6}(?:-?\d{1,8}){1,3}|[A-Z]{1,12}(?:[-_][A-Z]{1,12})*|[a-z]{1,20}\d{0,4}|[A-Za-z]?[a-z]{1,20}(?:(?:[-_.]?[A-Z]|[-_.])[a-z]{1,20}){0,4}[.!?]?"
                    r"|[-+]?[$€£₹]?\d{1,12}(?:\.\d{1,8}){0,3} ?(?:%|[A-Za-z]{1,3})?|\d{1,4}[-.]\d{1,2}[-.]\d{1,4}(?:T\d\d)?"
                    r"|[a-z]{1,20}(?:[._-][a-z]{1,20}){0,3}\d{0,4}@[a-z-]{1,30}(?:\.[a-z]{2,10}){1,3}|\ue000\d+\ue001")


def _is_data(word: str) -> bool:
    """Whether a word without spaces is a row of a table or a piece of JSON ("Toaster,KT-689,32,317.36", '{"total":45.5}'), and every value in it ordinary."""
    if not re.search(r'[,;|]|":', word) or "://" in word and "@" in word or re.search(r"pass|pwd|secret|token|key|auth|credential|\bpin\b|cvv", word, re.I):
        return False
    return all(_DATUM.fullmatch(piece) for piece in re.split(r"[,;|:/]", re.sub(r"[{}\[\]\"]", "", word)))


def _checks(digits: str) -> bool:
    """Whether a number's last digit is the check digit a card's has."""
    double = [int(d) * (1 + n % 2) for n, d in enumerate(reversed(digits))]
    return sum(d // 10 + d % 10 for d in double) % 10 == 0


def _by_word(text: str) -> str:
    """A text without the words that are a password or key alone. A word may be several cells: "Acme,Xk9#mQ2$vL7p"."""
    return re.sub(r"[^\s,;|]+", lambda found: "[hidden]" if _password(found.group()) and not _ORDINARY.fullmatch(found.group()) and not _is_data(found.group() + ",")
                  or _KEY_PREFIX.match(found.group()) and _token(found.group()) else found.group(), text)


def _apart(text: str, rule):
    """`rule` on a text whose long numbers (barcodes, orders: no card's), whose mentions of a "PRIVATE KEY" and whose instructions after
    "password:" are set aside meanwhile: here ordinary text has to come through as it is."""
    kept: list[str] = []

    def aside(found) -> str:
        kept.append(found.group())
        return f"\ue000{len(kept) - 1}\ue001"

    def number(found) -> str:
        pieces = re.findall(r"\d+", found.group())
        sizes = "".join(chr(96 + min(len(piece), 26)) for piece in pieces)               # (as letters: four digits are a d)
        sizes = re.sub(r"d{6,}", lambda row: "-" * len(row.group()), sizes)              # (a row of years or amounts)
        halves = ["".join(pieces[:4]), "".join(pieces[4:])]
        if sizes == "-" * 8 and all(half[0] in "23456" and _checks(half) for half in halves):                  # (two cards)
            return found.group()
        for card in re.finditer(r"(?=([opsn]|d{4}c?|dfe|dfd|hh))", sizes):                 # (how cards are written: 4111 1111 1111 1111, 3782 822463 10005)
            digits = "".join(pieces[card.start():card.start() + len(card.group(1).rstrip("c"))])
            if digits[0] in "234568" and _checks(digits):
                return found.group()
        return aside(found)

    def words(found) -> str:
        told = found.group(2).strip()
        plain = not any(re.search(r"\d", w) and re.search(r"[^\W\d]", w) or _SIGNS.intersection(w[1:]) for w in told.split())
        return aside(found) if plain and len(told.split()) >= 4 and re.search(r"\b(?:settings|menu|button|page|app|link|press|click|tap|join|account|window|screen|return|field)\b", told, re.I) else found.group()
    if "\ue000" in text:
        return rule(text)
    out = re.sub(r"(?<![\w-])(?:19|20)\d\d-\d\d-\d\d(?![\w-])", aside, text)
    out = re.sub(r"(?<!\w)[A-Z]{2}\d\d(?: \d{4}){3,7}(?: \d{1,3})?(?!\w)", aside, out)                  # (a bank account's number)
    out = re.sub(r"(?<![\w.])\d{1,6}\.\d{7,20}(?![\w.-])", aside, out)                       # (28.613895466932366: a place on a map)
    out = re.sub(r"(?<![^\W\ue000])(?<!sk-)(?<!pat-)(?<![A-Za-z_]\.)\d(?:[ -]?\d){12,}(?![\w]|-[A-Za-z_])", number, out)
    out = re.sub(r"(?<!\S)[#\w?!.,-]{6,80}(?!\S)", lambda found: aside(found) if _ORDINARY.fullmatch(found.group()) or _readable(found.group()) else found.group(), out)
    out = re.sub(r"\S{12,}", lambda found: aside(found) if _is_data(found.group()) else found.group(), out)
    out = re.sub(r"\bpass\s*[:=](?=\s*(?:\d{1,6}\b(?: marks\b|[^\n]{0,40}\bfail)|\d{1,3}(?![\w-])|(?:distinction|merit|yes|no|true|false)\b))", aside, out, flags=re.I)
    out = re.sub(r"(?<!client )(?<!api )(?<!app )\b(?:secret|token):(?=[ \t]+[a-z]+,?[ \t]+[a-z])", aside, out, flags=re.I)          # (The one secret: season with salt)
    out = re.sub(r"(?<!\S)[A-Za-z_.][A-Za-z_.(]*\([\d.]+,(?!\S)", aside, out)              # (code: rect(24, ...)
    if "BEGIN" not in out:
        out = re.sub(r"PRIVATE KEY", aside, out)
    out = re.sub(r"((?:password|passcode)[ \t]*:\s*)((?:then|open|go to|press|click|tap|choose|select|enter|type)\s[^\n]*)", words, out, flags=re.I)
    out = re.sub(r"\b(?:com|by|tres|sur|under|over)pass\s*[:=]|\bpass\s*[:=](?=\s*(?:[$€£₹]\d|\d+(?:\.\d+)? ?(?:ms|s|days?|hours?|rides?|%)(?!\w)))", aside, out, flags=re.I)
    out = re.sub(r"\b(?:boarding|season|gym|day|week|weekend|ski|bus|train|press|hall|visitor|event)[ -]pass\s*[:=]", aside, out, flags=re.I)
    out = re.sub(r"(?<!\w)\w{0,20}tokens?[\"']?\s*[:=]\s*\d{1,6}(?![\w-])", aside, out, flags=re.I)                  # (max_token: 4096)
    out = rule(out)
    while out and "\ue000" in out:                        # (one may hold another: a day in an instruction)
        out = re.sub("\ue000(\\d+)\ue001", lambda found: kept[int(found.group(1))], out)
    return out


def for_ai(text: str) -> str | None:
    """Copied text as the AI may have it, or None when it is a password or key and little else: what `_read_out` says, and without what is
    under "Password" in a table."""
    whole = str(text or "")
    if _ORDINARY.fullmatch(whole.strip()) and _password(whole.strip()) or _apart(whole, _read_out) is None:              # (alone, even "Summer2026?" is taken for a password)
        return None
    lines = re.sub(r"\r\n?", "\n", whole)                                  # (some apps end a line with \r)
    text = _by_word(_apart(_clean_lines(lines), _redacted))
    return whole if text == lines else text


def read_text() -> tuple[str, str]:
    """(the text on the clipboard as the AI may have it, "") or ("", why there is none)."""
    from mint.tools.everyday import BOARD_LOCK
    with BOARD_LOCK:
        board = _board()
        hidden = set(_types(board)) & _CONCEALED
        text = "" if hidden else str(board.stringForType_("public.utf8-plain-text") or "")
    if hidden:
        return "", "The clipboard holds a password or other hidden item, which Mint does not read."
    if not text.strip():
        return "", "The clipboard holds no text."
    safe = for_ai(text)
    return ("", NOT_USED) if safe is None else (safe, "")


def _describe(board) -> str:
    kinds = set(_types(board))
    if kinds & _CONCEALED:
        return "a password or other hidden item (Mint does not read it)"
    files = _files(board)
    if files:
        shown = ", ".join(_short(f) for f in files[:5])
        return f"{len(files)} file{'s' if len(files) > 1 else ''}: {shown}"
    text = board.stringForType_("public.utf8-plain-text")
    if text:
        text = str(text)
        shown = _read_out(text[:6000])
        if shown is None:
            return "something that looks like a password or key (Mint does not read it out; copying and pasting it works)"
        return f"text ({len(text)} characters): {shown[:1500]}" + (" …" if len(shown) > 1500 else "")
    image = _image(board)
    if image is not None:
        rep = image.representations()[0] if image.representations() else None
        size = f"{rep.pixelsWide()}x{rep.pixelsHigh()} " if rep else ""
        return f"an image ({size}pixels)"
    return "nothing" if not kinds else f"something Mint cannot read ({', '.join(sorted(kinds))[:120]})"


def _short(path: str) -> str:
    home = str(Path.home())
    return "~" + path[len(home):] if path.startswith(home) else path


# --- history ------------------------------------------------------------------------------------

# Newest first: {id, at, kind, text?, files?, image?, bytes? (the picture's), label, source?, app? + app_name? (where it was copied),
# rich? ({"rtf": name, "html": name}: the formatting, in files), long? (a long text's file; `text` is only its beginning then), chars?}
HISTORY: list[dict] = []
LONG = 4_000                       # characters: more than this is kept in a file of its own (the list is in memory, all day)
LONG_SHOWN = 2_000                 # ... with this much of it in the list
RICH_MOST = 1_000_000              # bytes of formatting: more is left out, the text alone is kept
STORE = Path.home() / "Library" / "Application Support" / "Mint" / "clipboard"
_watch_started = False
_loaded = False
_screenshot_count = {"n": 0}
VERSION = [0]                      # bumped on every change (the clipboard window redraws)
_own_counts: set[int] = set()      # pasteboard changes that were Mint putting a clip back: not new copies
_restored: set[int] = set()        # ... and of those, the ones with a clip of the history (not what was there before)
_restoring = [False]


def _store() -> Path:
    STORE.mkdir(parents=True, exist_ok=True)
    for name in ("images", "texts"):
        (STORE / name).mkdir(exist_ok=True)
    os.chmod(STORE, 0o700)
    return STORE


_hist_stamp = [None]                    # (mtime, size) of history.json as this process last read or wrote it
_known_ids: set = set()                 # the rows' ids in history.json as this process last read or wrote it
FRESH_PICTURE = 120                     # s: a picture this new may be the other process's, its row not written yet
_dropped: list[dict] = []               # rows someone deleted: their files go with the next save, however new
_rows_lock = threading.RLock()          # HISTORY is changed by the watcher, the window and Settings' questions


def _alone(work):
    """One change of the list at a time in this process (the file has a lock of its own, between the processes)."""
    @functools.wraps(work)
    def run(*args, **kwargs):
        with _rows_lock:
            return work(*args, **kwargs)
    return run


def _file_stamp():
    try:
        st = (_store() / "history.json").stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _read_rows() -> tuple[list, bool]:
    """The history on disk, without what is too old, a missing picture or a key kept before the check. -> (rows, whether
    the file held rows to drop)."""
    import json
    try:
        rows = json.loads((_store() / "history.json").read_text())
    except (OSError, ValueError):
        rows = []
    cutoff = clip_rules.oldest()

    def hidden(r) -> bool:                               # keys kept before the check (a long text was looked at whole)
        return r["kind"] == "text" and not r.get("long") and _secret(r.get("text", ""))
    kept = [r for r in rows if r.get("at", 0) >= cutoff and (r["kind"] != "image" or Path(r.get("image", "")).exists())
            and not hidden(r)]
    return kept, any(hidden(r) for r in rows)


@_alone
def _load() -> None:
    """The history saved by an earlier run (text, files, and pictures on disk) - and, once loaded, what another process
    (Mint Lite owns the watcher, the full Mint reads and edits the same file) wrote since: a change of the file is read
    again, so neither process works from a stale list or writes one over the other's."""
    global _loaded
    if _loaded:
        _sync()
        return
    _loaded = True
    HISTORY[:], purged = _read_rows()
    _known_ids.clear()
    _known_ids.update(r.get("id") for r in HISTORY)
    _screenshot_count["n"] = max([r.get("shot", 0) for r in HISTORY] + [0])
    _hist_stamp[0] = _file_stamp()
    if purged:
        _save()                                     # the file on disk loses them too


@_alone
def _sync() -> None:
    now = _file_stamp()
    if now is None or now == _hist_stamp[0]:
        return
    _hist_stamp[0] = now
    rows, _purged = _read_rows()
    _known_ids.clear()
    _known_ids.update(r.get("id") for r in rows)
    _drop_cleared()
    for secret in [h for h in HISTORY if h.get("secret")]:          # kept in memory only: they are not in the file
        at = next((i for i, r in enumerate(rows) if r.get("at", 0) < secret.get("at", 0)), len(rows))
        rows.insert(at, secret)
    if rows != HISTORY:
        HISTORY[:] = rows
        _screenshot_count["n"] = max([_screenshot_count["n"]] + [r.get("shot", 0) for r in HISTORY])
        VERSION[0] += 1


def _drop_cleared() -> None:
    """A copied key or token is in one process's memory only: "Clear" in the other one says so in a file."""
    try:
        since, until = map(float, (_store() / "cleared").read_text().split())
    except (OSError, ValueError):
        return
    HISTORY[:] = [h for h in HISTORY if not (h.get("secret") and since <= h.get("at", 0) <= until)]


def mask(text: str) -> str:
    """A key or token as the list shows it: its ends only. Nothing of a password: the ends would be most of it."""
    if _password(text):
        return "Secret"
    text = "".join(str(text).split())
    return f"Secret · {text[:4]}…{text[-4:]}" if len(text) > 12 else "Secret"


@_alone
def drop_old_secrets() -> bool:
    """Secrets copied more than clip_rules.secret_minutes() ago leave the list. True if any did."""
    cutoff = time.time() - clip_rules.secret_minutes() * 60
    old = [h for h in HISTORY if h.get("secret") and h.get("at", 0) < cutoff]
    for h in old:
        HISTORY.remove(h)
    if old:
        VERSION[0] += 1
    return bool(old)


@_alone
def expire() -> bool:
    """Mint Clipboard is off, so nothing writes the history any more: what is too old leaves the file (and its pictures) all the
    same. -> whether something is left."""
    _load()
    HISTORY[:] = [h for h in HISTORY if not h.get("secret")]
    _trim()
    _save()
    return bool(HISTORY)


def _picture_bytes(h: dict) -> int:
    if "bytes" not in h:
        try:
            h["bytes"] = os.path.getsize(h.get("image") or "")
        except OSError:
            return 0
    return int(h["bytes"])


def _over(rows: list, days: int | None = None, most: int | None = None, space: int | None = None) -> list:
    """The rows (newest first) that the rules - or these ones - don't keep: too old, too many, too much room for pictures."""
    cutoff = clip_rules.oldest() if days is None else time.time() - days * 86400 if days else float("-inf")
    most = clip_rules.most() if most is None else most
    space = clip_rules.space() if space is None else space
    gone, used, kept, full = [], 0, 0, False
    for h in rows:
        size = _picture_bytes(h) if h.get("kind") == "image" else 0
        full = full or bool(used and size and used + size > space)     # (the newest picture stays, however big)
        if h.get("at", 0) < cutoff or kept >= most or (size and full):
            gone.append(h)
            continue
        used, kept = used + size, kept + 1
    return gone


@_alone
def _trim() -> bool:
    over = _over(HISTORY)
    gone = {id(h) for h in over}
    if gone:
        _dropped.extend(over)
        HISTORY[:] = [h for h in HISTORY if id(h) not in gone]
    return bool(gone)


@_alone
def tidy() -> bool:
    """What the rules don't keep any more leaves the list and the disk: once an hour (the watcher), and when a rule changed."""
    _load()
    if not _over(HISTORY):
        return False
    _trim()
    _save()
    return True


def rule_changed(key: str) -> None:
    """A setting of Mint Clipboard changed (Mint Lite, or the full Mint when it is there alone): it counts now."""
    if key == "clipboard_paused_until":
        switched()
    elif key in ("clipboard_days", "clipboard_most", "clipboard_space"):
        def work() -> None:
            try:
                tidy()
            except Exception as error:
                log.warning("clipboard tidy: %s", error)
        threading.Thread(target=work, daemon=True, name="clipboard-tidy").start()
    VERSION[0] += 1                                     # (the window says other things now)


def would_go(days: int | None = None, most: int | None = None, space: int | None = None) -> int:
    """How many copies a stricter rule deletes (Settings asks first)."""
    _load()
    return len(_over(HISTORY, days, most, space))


def usage() -> tuple[int, int]:
    """(copies kept, bytes they use on this Mac)."""
    _load()
    used = 0
    for folder in ("images", "texts"):
        try:
            used += sum(entry.stat().st_size for entry in os.scandir(_store() / folder))
        except OSError:
            pass
    return sum(1 for h in HISTORY if not h.get("secret")), used


@_alone
def clear_since(since: float = 0.0) -> int:
    """Delete what was copied since then (0 = all of it). Pins stay."""
    _load()
    try:
        (_store() / "cleared").write_text(f"{since} {time.time()}")
    except OSError as error:
        log.info("clipboard history: %s", error)
    gone = delete([h["id"] for h in HISTORY if h.get("at", 0) >= since])
    if not since:
        from mint.tools import undo
        undo.forget("clipboard")                        # (what was on it before Mint changed it)
    return gone


@_alone
def forget_all() -> None:
    """Mint Clipboard was removed with its data: copies, pins, everything in its folder."""
    clear_since()
    _save_pins({})
    for folder in ("images", "texts"):
        for file in (_store() / folder).iterdir():
            file.unlink(missing_ok=True)
    VERSION[0] += 1


def _merged(disk: list) -> list:
    """This process's list with what the other process changed in the file since this one last read it: a row it added
    comes in, a row it deleted stays deleted; this process's own adds, deletes and moves stand. Newest first."""
    on_disk = {r.get("id") for r in disk}
    mine = {h.get("id") for h in HISTORY}
    rows = [h for h in HISTORY if h.get("secret") or h.get("id") not in _known_ids or h.get("id") in on_disk]
    rows += [r for r in disk if r.get("id") not in _known_ids and r.get("id") not in mine]
    rows.sort(key=lambda r: -r.get("at", 0))
    gone = {id(r) for r in _over(rows)}
    return [r for r in rows if id(r) not in gone]


def full_text(h: dict) -> str:
    """All of a text clip (the list has only the beginning of a long one)."""
    if h.get("long"):
        try:
            return (_store() / "texts" / Path(h["long"]).name).read_text(encoding="utf-8", errors="surrogatepass")
        except OSError:
            pass
    return str(h.get("text") or "")


def holds(h: dict, words: str) -> bool:
    """Is this (in lower case) in the text? A long one is looked through in its file."""
    if h.get("secret"):
        return False
    return words in str(h.get("text") or "").lower() or bool(h.get("long") and words in full_text(h).lower())


def length(h: dict) -> int:
    return int(h.get("chars") or len(h.get("text") or ""))


def _write(name: str, data: bytes) -> str:
    """A file in texts/ (named by what it holds: written once)."""
    path = _store() / "texts" / name
    if path.exists():
        os.utime(path)                               # (new again: _save leaves a fresh one alone)
    else:
        tmp = path.with_name(f"{name}.{os.getpid()}.tmp")
        tmp.write_bytes(data)
        os.chmod(tmp, 0o600)
        tmp.replace(path)
    return name


def _put_away(h: dict) -> None:
    """A long text goes to a file of its own, and its formatting."""
    import hashlib
    rich = h.pop("rich_data", None)
    text = h.get("text")
    if h.get("kind") != "text" or h.get("secret") or not text:
        return
    try:
        if rich:
            # (by what is in them: the same words can be copied with another link behind them, and a pin keeps its own)
            h["rich"] = {kind: _write(f"{hashlib.sha1(data).hexdigest()[:24]}.{kind}", data) for kind, data in sorted(rich.items())}
        if len(text) > LONG and not h.get("long"):
            h.update(long=_write(f"{_key_of(h)}.txt", text.encode("utf-8", "surrogatepass")), chars=len(text), text=text[:LONG_SHOWN])
    except OSError as error:                         # (no room: the text stays in the list as it is)
        log.info("clipboard text: %s", error)


def _files_of(h: dict) -> set:
    """The names in texts/ that belong to this one."""
    return {name for name in (h.get("long"), *_rich_names(h).values()) if name}


def _rich_names(h: dict) -> dict:
    return h["rich"] if isinstance(h.get("rich"), dict) else {}


@_alone
def _save() -> None:
    """Write the history - under a lock both processes take, through this process's own temp file, after folding in a
    change the other process wrote since this one read (so neither writes over the other's clip or delete)."""
    import fcntl
    import json
    VERSION[0] += 1
    try:
        for h in HISTORY:
            if len(h.get("text") or "") > LONG:      # (kept by an older Mint)
                _put_away(h)
        store = _store()
        with open(store / "history.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                if _file_stamp() not in (None, _hist_stamp[0]):
                    _drop_cleared()
                    HISTORY[:] = _merged(_read_rows()[0])
                rows = [r for r in HISTORY if not r.get("secret")]
                tmp = store / f"history.{os.getpid()}.tmp"
                tmp.write_text(json.dumps(rows, ensure_ascii=False))
                os.chmod(tmp, 0o600)
                tmp.replace(store / "history.json")
                _hist_stamp[0] = _file_stamp()
                _known_ids.clear()
                _known_ids.update(r.get("id") for r in rows)
                pins = _read_pins()
                rows = [*HISTORY, *(pins or {}).values()]
                keep = {r.get("image") for r in rows if r.get("image")}
                texts = set().union(*(_files_of(r) for r in rows))
                deleted = {r.get("image") for r in _dropped}, set().union(*(_files_of(r) for r in _dropped))
                young = time.time() - FRESH_PICTURE
                there = [*(store / "images").glob("*.png"), *(store / "texts").glob("*")] if pins is not None else []
                for old in there:                               # nothing points to these any more
                    try:
                        if str(old) not in keep and old.name not in texts and (
                                str(old) in deleted[0] or old.name in deleted[1] or old.stat().st_mtime < young):
                            old.unlink(missing_ok=True)
                    except OSError:
                        pass
                if pins is not None:
                    _dropped.clear()
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
    except OSError as error:
        log.info("clipboard history: %s", error)


def _png_name(data: bytes) -> str:
    import hashlib
    return f"{hashlib.sha1(data).hexdigest()[:16]}.png"


def _png_file(data: bytes) -> str:
    path = _store() / "images" / _png_name(data)
    if not path.exists():
        path.write_bytes(data)
        os.chmod(path, 0o600)
    return str(path)


def _snapshot(board) -> dict | None:
    kinds = set(_types(board))
    if not kinds or kinds & _CONCEALED:
        return None
    files = _files(board)
    if files:
        return {"kind": "files", "files": files, "label": ", ".join(Path(f).name for f in files[:3])}
    text = board.stringForType_("public.utf8-plain-text")
    if text:
        text = str(text)
        if _secret(text):
            # Copied on purpose (by the user, or by Mint when asked - seen 9 Oct: "copy the bot token", and the
            # clipboard window showed nothing). Kept in this run's list only, masked, never written to disk, and
            # dropped after a few minutes (clip_rules.secret_minutes).
            return {"kind": "text", "text": text, "label": mask(text), "secret": True}
        found = {"kind": "text", "text": text, "label": " ".join(text[:4000].split())[:80]}
        if clip_rules.formatted():
            rich = {kind: bytes(data) for kind, data in ((k, board.dataForType_(f"public.{k}")) for k in ("rtf", "html") if f"public.{k}" in kinds)
                    if data is not None}
            if rich and sum(map(len, rich.values())) <= RICH_MOST:
                found["rich_data"] = rich
        return found
    png, size = board.dataForType_("public.png"), "?"
    if png is not None:
        size = _png_size(bytes(png)[:32])
    else:
        # A TIFF-only copy (a screenshot to the clipboard, most apps): turned into PNG straight from its bytes. Going
        # through an NSImage (readObjectsForClasses + TIFFRepresentation) kept ~50 MB of decoded pixels per retina
        # picture that no autorelease pool gave back (7 Dec 2026: Mint Lite at 167 MB after an hour; 9 copies of a
        # picture grew a scratch process by 450 MB, and by 0 once read this way).
        tiff = board.dataForType_("public.tiff")
        rep = _bitmap_of(tiff) if tiff is not None else None
        if rep is not None:
            size = f"{rep.pixelsWide()}x{rep.pixelsHigh()}"
            png = rep.representationUsingType_properties_(4, None)    # 4 = PNG
    if png is not None:
        return {"kind": "image", "png": bytes(png), "label": f"image {size}"}
    return None


def _png_size(head: bytes) -> str:
    """"WxH" from a PNG's first bytes (the IHDR chunk), or "?"."""
    if len(head) >= 24 and head[:8] == b"\x89PNG\r\n\x1a\n":
        return f"{int.from_bytes(head[16:20], 'big')}x{int.from_bytes(head[20:24], 'big')}"
    return "?"


def _bitmap_of(data):
    import AppKit
    return AppKit.NSBitmapImageRep.imageRepWithData_(data)


def _bitmap(image):
    """The image as one bitmap (to turn a TIFF-only copy into PNG)."""
    import AppKit
    data = image.TIFFRepresentation()
    return AppKit.NSBitmapImageRep.imageRepWithData_(data) if data is not None else None


def content_key(entry: dict) -> str:
    """What a clip holds, as a short hash: the whole text (ends trimmed), the file list, or the picture's bytes
    (its file is already named by their hash). Two copies of the same thing have the same key; the title
    (first 80 characters) is not used, so two long texts that start alike stay two clips."""
    import hashlib
    if entry.get("image"):
        body = "image\0" + Path(entry["image"]).name
    elif entry.get("kind") == "files":
        body = "files\0" + "\n".join(entry.get("files") or [])
    else:
        body = "text\0" + full_text(entry).strip()
    return hashlib.blake2b(body.encode("utf-8", "surrogatepass"), digest_size=12).hexdigest()


def _key_of(h: dict) -> str:
    if not h.get("key"):
        h["key"] = content_key(h)                    # rows saved before keys were kept
    return h["key"]


def _wanted(entry: dict) -> bool:
    return clip_rules.keeping() and clip_rules.keeps(entry.get("kind")) and not (entry.get("secret") and not clip_rules.secret_minutes())


@_alone
def _remember(entry: dict) -> None:
    if not _wanted(entry):
        _pending_label.clear()                             # (what Mint itself puts there isn't kept either)
        return
    _load()
    import uuid
    entry["at"] = time.time()
    entry.setdefault("id", uuid.uuid4().hex[:10])
    entry.setdefault("source", "you")
    if entry.get("png") is not None:
        entry["bytes"] = len(entry["png"])
        entry["image"] = _png_file(entry.pop("png"))
    if _pending_label:
        entry.update(_pending_label)
        _pending_label.clear()
    key = entry["key"] = content_key(entry)
    same = [h for h in HISTORY if _key_of(h) == key]       # copied before: that row moves up, no second copy
    for h in same:
        if h.get("source") == "screenshot" and entry.get("source") != "screenshot":
            entry.update(source="screenshot", shot=h.get("shot"), label=h.get("label"))
            if h.get("file"):
                entry.setdefault("file", h["file"])
        elif (h.get("source") in ("mint", "phone") and entry.get("source") == "you"
              and time.time() - h.get("at", 0) < 15):
            entry.update(source=h["source"], label=h.get("label", entry.get("label")))   # the full Mint just noted it
        entry["id"] = h.get("id", entry["id"])
        HISTORY.remove(h)
    _put_away(entry)
    HISTORY.insert(0, entry)
    _trim()
    _save()


@_alone
def delete(ids: list[str]) -> int:
    """Remove clips from the history (the window's Delete)."""
    _load()
    return _drop([h for h in HISTORY if h.get("id") in set(ids)])


def _drop(rows: list) -> int:
    """These leave the list, and their files the disk."""
    gone = {id(h) for h in rows}
    _dropped.extend(rows)
    HISTORY[:] = [h for h in HISTORY if id(h) not in gone]
    _save()
    return len(rows)


@_alone
def to_top(clip_id: str) -> dict | None:
    """Copy from the clipboard window: the clip moves to the top of the history (as if just copied)."""
    _load()
    found = next((h for h in HISTORY if h.get("id") == clip_id), None)
    if found is None:
        return None
    HISTORY.remove(found)
    found["at"] = time.time()
    HISTORY.insert(0, found)
    _save()
    return found


def entry(clip_id: str) -> dict | None:
    _load()
    return next((h for h in HISTORY if h.get("id") == clip_id), None)


_pending_label: dict = {}


_folder_seen = {"since": time.time(), "names": set(), "checked": 0.0}


def _screenshots_since_now() -> None:
    """The ones taken while Mint Clipboard was off aren't kept."""
    _folder_seen["since"] = time.time()


def _copied_too(path: Path) -> bool:
    """Mint Shots (mint-apps/shots) put this picture, the same bytes, on the clipboard as well."""
    import ctypes
    size = ctypes.CDLL(None).getxattr
    size.restype, size.argtypes = ctypes.c_ssize_t, [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_int]
    return size(str(path).encode(), b"app.heymint.copied", None, 0, 0, 0) > 0


def _screenshots_saved() -> None:
    """Screenshots macOS saved as files (⇧⌘3, ⇧⌘4) go into the history too, as screenshots."""
    now = time.time()
    if now - _folder_seen["checked"] < 3.0:
        return
    _folder_seen["checked"] = now
    try:
        folder = _save_folder()
        # Listed only when it changed: a new file changes the folder's own time (a Desktop full of files was read
        # every 3 s all day; Dec 2026, battery).
        stamp = (str(folder), folder.stat().st_mtime_ns)
        if stamp == _folder_seen.get("stamp"):
            return
        _folder_seen["stamp"] = stamp
        shots = _folder_seen.setdefault("shots", {})        # the ones of Mint Shots: {name: when it was written}
        for path in folder.iterdir():
            name = path.name
            again = name in shots and path.stat().st_mtime_ns != shots[name]        # (drawn on since: another picture)
            if name in _folder_seen["names"] and not again or not name.lower().endswith((".png", ".jpg", ".jpeg", ".heic")):
                continue
            if not re.match(r"(Screenshot|Screen Shot|CleanShot|Shottr)", name):
                continue
            if path.stat().st_mtime < _folder_seen["since"]:
                _folder_seen["names"].add(name)
                continue
            _folder_seen["names"].add(name)
            both = _copied_too(path)
            if both:
                shots[name] = path.stat().st_mtime_ns
                data = path.read_bytes()            # as it is on the clipboard: _remember makes the two one row, a screenshot
            elif again:
                continue
            else:
                data = _as_png(path)
            _load()
            _screenshot_count["n"] += 1
            (_remember_shot if both else _remember)(
                {"kind": "image", "png": data, "source": "screenshot", "shot": _screenshot_count["n"],
                 "file": str(path), "label": f"screenshot {_screenshot_count['n']} · {name[:40]}"})
    except Exception as error:
        log.debug("screenshot folder: %s", error)


@_alone
def _remember_shot(entry: dict) -> None:
    """One that just came from the clipboard becomes a screenshot where it is in the list: something may have been copied since."""
    key = content_key({"image": _png_name(entry["png"])})
    there = next((h for h in HISTORY if _key_of(h) == key), None)
    if there is None or time.time() - there.get("at", 0) > 30:          # (or the same picture, from another day)
        return _remember(entry)
    there.update({what: entry[what] for what in ("source", "shot", "file", "label")})
    _save()


WATCH_EVERY = 1.0           # s between looks at the clipboard's change count
WATCH_LOW_POWER = 2.0       # ... in Low Power Mode
WATCH_IDLE_AFTER = 120.0    # no keyboard / mouse for this long: nobody is copying (only a sync from another device)
WATCH_IDLE_EVERY = 4.0      # ... a look every this many seconds - and at once on the next key or click (below)
WATCH_AWAY_MAX = 300.0      # nobody there: no look until someone is back (at most this long, should a wake be missed)

# The slow look can never miss a copy: while it is in force a key / click monitor is installed, and the first input ends
# the wait (a look at once, then the 1 s pace again, the monitor removed). No monitor (the permission is missing):
# the pace stays at 1 s.
_input_seen = threading.Event()
_monitor = {"handles": None, "failed": False, "asked": None}      # asked: what the main thread was last told to do


def _watch_pause() -> None:
    """Between two looks. Nobody there (the display asleep, the screen locked) nobody copies anything: no looks at
    all until someone is back, and then one at once - a copy made right after waking is caught by the change count,
    which counts every copy made meanwhile (Dec 2026, battery: a look a second all night)."""
    from mint.core import powerstate
    if powerstate.away():
        powerstate.wait_present(WATCH_AWAY_MAX)
        return
    every = WATCH_LOW_POWER if powerstate.low_power() else WATCH_EVERY
    if _input_idle() > WATCH_IDLE_AFTER and not _monitor["failed"]:
        if _monitor["handles"] is not None:
            if _input_seen.wait(max(every, WATCH_IDLE_EVERY)):     # the user is back: look now, then 1 s again
                _input_seen.clear()
            return
        _monitor_request(True)                  # installed on the main thread; this wait is the quick one
    elif _monitor["handles"] is not None or _monitor["asked"]:
        _monitor_request(False)
    powerstate.nap(every)


def _input_idle() -> float:
    """Seconds since the last key or mouse event (0.0 when that cannot be read: then it looks as often as ever)."""
    try:
        import Quartz
        return float(Quartz.CGEventSourceSecondsSinceLastEventType(Quartz.kCGEventSourceStateCombinedSessionState,
                                                                   Quartz.kCGAnyInputEventType))
    except Exception:
        return 0.0


def _on_input(event=None) -> None:
    """The global monitor's: it must return nothing (what it returns makes PyObjC raise, and the event leaks)."""
    _input_seen.set()


def _on_own_input(event):
    _input_seen.set()
    return event                                 # (a local monitor hands the event on)


def _monitor_request(on: bool) -> None:
    """Any thread: install / remove the input monitors (on the main thread: NSEvent's monitors belong there)."""
    if _monitor["asked"] is on:
        return
    _monitor["asked"] = on
    try:
        from PyObjCTools import AppHelper
        AppHelper.callAfter(_monitor_apply, on)
    except Exception:
        _monitor["failed"] = True
        log.debug("input monitor", exc_info=True)


def _nsevent():
    import AppKit
    return AppKit.NSEvent


def _monitor_apply(on: bool) -> None:
    """Main thread."""
    import AppKit
    NSEvent = _nsevent()
    if on == (_monitor["handles"] is not None):
        return
    if not on:
        for handle in _monitor["handles"] or ():
            NSEvent.removeMonitor_(handle)
        _monitor["handles"] = None
        return
    mask = (AppKit.NSEventMaskKeyDown | AppKit.NSEventMaskFlagsChanged | AppKit.NSEventMaskLeftMouseDown
            | AppKit.NSEventMaskRightMouseDown)
    try:
        outside = NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(mask, _on_input)
        inside = NSEvent.addLocalMonitorForEventsMatchingMask_handler_(mask, _on_own_input)
    except Exception:
        outside = inside = None
    if outside is None or inside is None:        # no permission to see other apps' input: never slow
        for handle in (outside, inside):
            if handle is not None:
                NSEvent.removeMonitor_(handle)
        _monitor["failed"] = True
        return
    _monitor["handles"] = (outside, inside)
    _input_seen.clear()


_watch_stop = threading.Event()
_watch_thread: threading.Thread | None = None
WATCH_LITE_LOOK = 15.0      # the full Mint, while Mint Lite keeps the history: a look at whether Lite is still there


def _lite_keeps_history() -> bool:
    """True in the full Mint while a live Mint Lite owns the clipboard (its watcher records; this one would only race)."""
    if LITE:
        return False
    try:
        from mint.app import lite_client
        return lite_client.owns("clipboard")
    except Exception:
        return False


_switched = threading.Event()
TIDY_EVERY = 3600.0         # s between two looks for what is too old


def switched() -> None:
    """Mint Clipboard was switched on or off (the full Mint; Mint Lite starts and stops its watcher), or a pause began or ended."""
    _switched.set()


def _front_now() -> tuple | None:
    """(bundle identifier, name) of the app in front; None for Mint itself or when macOS doesn't say."""
    import AppKit
    app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
    if app is None or not app.bundleIdentifier() or app.processIdentifier() in (os.getpid(), os.getppid()):
        return None
    return str(app.bundleIdentifier()), str(app.localizedName() or "")


def _copied_in(board, before: tuple | None, now: tuple | None) -> dict | None:
    """Which app this copy is from, as {app, app_name}; None = from one whose copies aren't kept. The clipboard says it itself
    (nspasteboard.org's source type) or it is the app in front - at this look or the last one: someone may copy and change the
    app within a second, so either being on the list is enough to leave it out."""
    said = str(board.stringForType_("org.nspasteboard.source") or "") if "org.nspasteboard.source" in _types(board) else ""
    skipped = clip_rules.skipped_apps()
    if skipped and {said, *(app[0] for app in (before, now) if app)} & set(skipped):
        return None
    app = next((a for a in (before, now) if a and a[0] == said), None) or (None if said else before or now)
    return {"app": app[0], "app_name": app[1]} if app else {"app": said} if said else {}


def _was_paused(now: bool | None = None) -> bool:
    """In a file too: a pause that ended, or Mint Clipboard switched on, while no Mint was running. What is on the clipboard then
    may be from before that."""
    file = STORE / "paused"
    try:
        if now:
            _store().joinpath(file.name).touch()
        elif now is not None:
            file.unlink(missing_ok=True)
    except OSError as error:
        log.debug("clipboard pause: %s", error)
    return file.exists()


def _not_kept(count: int | None = None, over: bool = False) -> int | None:
    """The clipboard's change count while something is on it that isn't kept: copied while Mint Clipboard was off, or in an app
    that is left out. In a file, for a Mint that is started again before anything else is copied; `over`: something else was (or the Mac was started
    again, and counts from the beginning)."""
    file = STORE / "not-kept"
    try:
        if over:
            file.unlink(missing_ok=True)
            return None
        if count is not None:
            _store().joinpath(file.name).write_text(str(int(count)))
            return count
        return int(file.read_text())
    except (OSError, ValueError):
        return None


def start_watching(was_off: bool = False) -> None:
    """Note each new clipboard content (once a second while someone is there), for history/restore - after `was_off` not
    what is on the clipboard already: that was copied while Mint Clipboard was switched off. Mint Lite owns this
    (LITE): the full Mint's watcher then only looks every WATCH_LITE_LOOK seconds whether Lite is still there, and takes
    the job over - the history file is shared - when it is not."""
    global _watch_started, _watch_thread, _watch_stop
    from mint.core import parts
    if _watch_started or (LITE and not parts.on("clipboard")):
        return
    _watch_started = True
    stop = _watch_stop = threading.Event()              # (its own: one that was told to stop and still naps stays stopped)

    def watch():
        last, looked, mint_used_it, off, not_kept = -1, time.time(), False, was_off or _was_paused(), _not_kept()
        front, tidied = None, time.monotonic()
        while not stop.is_set():
            if not clip_rules.keeping():                # switched off, or paused
                if not off or not _was_paused():
                    _was_paused(True)
                off, front = True, None
                _switched.wait(min(WATCH_LITE_LOOK, clip_rules.paused() or WATCH_LITE_LOOK))
                _switched.clear()                       # (at once when it is switched on: what is copied from then on is kept)
                continue
            if off:
                try:
                    with pools.pool():
                        off, not_kept, last = False, _board().changeCount(), -1
                    _not_kept(not_kept)
                    _was_paused(False)
                    _screenshots_since_now()
                except Exception as error:
                    log.debug("clipboard watch: %s", error)
                    stop.wait(1.0)
                    continue
            if _lite_keeps_history():
                last, not_kept = -1, _not_kept()        # Lite gone later: a fresh look at what is on the clipboard
                stop.wait(WATCH_LITE_LOOK)
                continue
            from mint.tools.everyday import BOARD_LOCK
            if LITE:
                # The full Mint borrows the clipboard (a paste, a restore, a copy it was asked for) under BOARD_LOCK; that
                # is marked in a file (lite_client.BoardLock). Whatever changed since the last look while it did is Mint's.
                from mint.app import lite_client
                busy, touched = lite_client.clipboard_activity()
                mint_used_it = mint_used_it or busy or touched >= looked - 0.2
                looked = time.time()
            if BOARD_LOCK.acquire(blocking=False):      # busy: someone is using the clipboard - next beat
                try:
                    with pools.pool():           # this thread has no pool: each look leaked what AppKit autoreleased
                        board = _board()
                        count = board.changeCount()
                        before, front = front, _front_now()
                        if mint_used_it and not (LITE and lite_client.clipboard_activity()[0]):
                            if not_kept is not None and last == not_kept != count:
                                not_kept = _not_kept(count)     # (Mint pasted something and put the same back)
                            last, mint_used_it = count, False
                        elif mint_used_it:
                            pass                            # Mint is still at it: look again in a moment
                        elif count != last:
                            last = count
                            own, skip = count in _own_counts, count == not_kept
                            entry = app = None
                            if not own and not skip:
                                app = _copied_in(board, before, front)
                                entry = _snapshot(board) if app is not None else None
                            if not skip:                # (left out: also by a Mint that is started again now)
                                if app is None and not own or entry and not _wanted(entry) or (
                                        own and count not in _restored and not_kept is not None):
                                    not_kept = _not_kept(count)
                                elif not_kept is not None:
                                    not_kept = _not_kept(over=True)
                            if entry:
                                _remember({**entry, **app})
                        _screenshots_saved()
                except Exception as error:
                    log.debug("clipboard watch: %s", error)
                finally:
                    BOARD_LOCK.release()
            if time.monotonic() - tidied > TIDY_EVERY:
                tidied = time.monotonic()
                try:
                    tidy()                              # what became too old goes, also while nothing is copied
                except Exception as error:
                    log.debug("clipboard tidy: %s", error)
            _watch_pause()
    thread = threading.Thread(target=watch, name="clipboard-watch", daemon=True)
    thread.start()                                      # (before stop_watching can see it: it joins)
    _watch_thread = thread


def stop_watching(wait: float = 3.0) -> None:
    """(Tests, and Lite on its way out.) The watcher's loop ends at its next look."""
    global _watch_started
    _watch_stop.set()
    switched()
    thread = _watch_thread
    if thread is not None and thread is not threading.current_thread():
        thread.join(wait)
    _watch_started = False


# --- clipboard actions ------------------------------------------------------------------------

def _front_app():
    import AppKit
    front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
    if front is not None and front.processIdentifier() in {os.getpid(), os.getppid()}:
        from mint.tools import extra as extra_tools
        target = extra_tools._target.get("app")
        if target is not None and not target.isTerminated():
            return target
    return front


def _osascript(script: str, timeout: float) -> tuple[bool, str]:
    """harness_tools' (tests and tools patch it); Mint Lite has no harness_tools, so it runs osascript itself."""
    if not LITE:
        from mint.tools.harness import _osascript as run
        return run(script, timeout)
    try:
        done = subprocess.run(["osascript", "-"], input=script, capture_output=True, text=True, timeout=timeout,
                              check=False)
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout:.0f}s"
    if done.returncode != 0:
        return False, (done.stderr or "").strip()
    return True, (done.stdout or "").rstrip("\n")


def _finder_selection() -> list[str]:
    ok, out = _osascript('tell application "Finder"\nset out to ""\nrepeat with i in (get selection)\n'
                         'set out to out & POSIX path of (i as alias) & linefeed\nend repeat\nreturn out\nend tell', 6)
    return [line for line in out.splitlines() if line.strip()] if ok else []


def _this_path() -> tuple[str, str]:
    """(text to copy, what it is) for "copy the path of this"."""
    front = _front_app()
    bundle = front.bundleIdentifier() if front is not None else ""
    if bundle == "com.apple.finder":
        chosen = _finder_selection()
        if chosen:
            return "\n".join(p.rstrip("/") if len(p) > 1 else p for p in chosen), \
                f"the path{'s' if len(chosen) > 1 else ''} of what is selected in Finder"
    from mint.tools.harness import _BROWSERS, _tab_info
    if bundle in _BROWSERS:
        url, title = _tab_info(front)
        if url:
            return url, f"the address of '{title or url}'"
    if front is not None:
        import ApplicationServices as AX

        from mint.screen.axkit import attr
        app = AX.AXUIElementCreateApplication(front.processIdentifier())
        window = attr(app, "AXFocusedWindow") or attr(app, "AXMainWindow")
        document = attr(window, "AXDocument") if window is not None else None
        if document:
            from urllib.parse import unquote, urlparse
            text = str(document)
            path = unquote(urlparse(text).path) if text.startswith("file://") else text
            return path, f"the path of the file open in {front.localizedName()}"
    chosen = _finder_selection()
    if chosen:
        return "\n".join(chosen), "the path of what is selected in Finder"
    return "", ""


def _note(selected: bool = False) -> None:
    """Record what Mint just put on the clipboard in the history (as Mint's). A clip being put back
    from the history is not recorded again: the history keeps its order, so numbers stay put. `selected`: the app in front
    copied it, so an app that is left out is left out here too."""
    from mint.tools.everyday import BOARD_LOCK
    with BOARD_LOCK:
        board = _board()
        if _restoring[0]:
            _own_counts.add(board.changeCount())
            _restored.add(board.changeCount())
            return
        if selected and clip_rules.skipped_apps() and _copied_in(board, None, _front_now()) is None:
            _own_counts.add(board.changeCount())
            _not_kept(board.changeCount())
            return
        entry = _snapshot(board)
        if entry:
            entry.setdefault("source", "mint")
            _remember(entry)


def _put_text(text: str, rich: dict | None = None) -> None:
    from mint.tools.everyday import BOARD_LOCK
    with BOARD_LOCK:
        board = _board()
        board.clearContents()
        board.setString_forType_(text, "public.utf8-plain-text")
        for kind, data in (rich or {}).items():
            from Foundation import NSData
            board.setData_forType_(NSData.dataWithBytes_length_(data, len(data)), f"public.{kind}")
        _note()


def _rich_of(h: dict) -> dict:
    """The formatting kept with a text: {"rtf": bytes, "html": bytes}."""
    found = {}
    for kind, name in _rich_names(h).items():
        try:
            found[kind] = (_store() / "texts" / Path(name).name).read_bytes()
        except OSError:
            pass
    return found


def _put_png(data: bytes, screenshot: str = "") -> None:
    """Put a picture on the clipboard. `screenshot` (what it shows) numbers it as a screenshot in the
    history, so it can be pasted back by number."""
    from mint.tools.everyday import BOARD_LOCK
    if screenshot:
        _load()
        _screenshot_count["n"] += 1
        n = _screenshot_count["n"]
        _pending_label.update(source="screenshot", shot=n,
                              label=f"screenshot {n} · {screenshot} · {time.strftime('%H:%M')}")
    with BOARD_LOCK:
        import AppKit
        from Foundation import NSData
        board = _board()
        board.clearContents()
        blob = NSData.dataWithBytes_length_(data, len(data))
        board.setData_forType_(blob, "public.png")
        image = AppKit.NSImage.alloc().initWithData_(blob)
        if image is not None and image.TIFFRepresentation() is not None:
            board.setData_forType_(image.TIFFRepresentation(), "public.tiff")   # for apps that only take TIFF
        _note()


def _put_files(paths: list[str]) -> None:
    from mint.tools.everyday import BOARD_LOCK
    with BOARD_LOCK:
        from Foundation import NSURL
        board = _board()
        board.clearContents()
        board.writeObjects_([NSURL.fileURLWithPath_(p) for p in paths])
        _note()


def _path_arg(raw: str) -> tuple[Path | None, str]:
    from mint.tools.harness import _resolve
    return _resolve(raw)


# Clipboard actions that replace what is on it: each can be undone (the old content goes back).
_CHANGES = {"copy", "copy_file", "copy_image", "copy_path", "copy_selection", "restore", "copy_pin", "clear"}


def clipboard(args: dict) -> str:
    start_watching()
    from mint.tools.everyday import BOARD_LOCK
    with BOARD_LOCK:
        action = str(args.get("action") or "get").lower()
        if action not in _CHANGES:
            return _clipboard(args)
        before = undo_snapshot()
        result = _clipboard(args)
        if not result.startswith(("FAILED", "REFUSED", "No ")):
            from mint.tools import undo
            undo.record("clipboard", f"the clipboard change ({action.replace('_', ' ')})",
                        {"kind": "clipboard", "was": before} if before else None,
                        "" if before else "what was on it before was a password, a hidden item or from an app that is left out, which Mint never keeps.")
        return result


def undo_snapshot() -> dict | None:
    """What is on the clipboard now, as data that can put it back; None for a hidden item or a secret."""
    from mint.tools.everyday import BOARD_LOCK
    with BOARD_LOCK:
        board = _board()
        if not _types(board):
            return {"type": "empty"}
        entry = _snapshot(board) if not clip_rules.skipped_apps() or _not_kept() != board.changeCount() else None
    if entry is None or entry.get("secret"):
        return None                     # a key or token is never kept for undo either
    if entry["kind"] == "image":
        from mint.tools import undo
        return {"type": "image", "image": undo.clip_image(entry["png"])}
    return {"type": entry["kind"], **({"text": entry["text"]} if entry["kind"] == "text" else {"files": entry["files"]})}


def undo_put(was: dict) -> str:
    """Put a snapshot back on the clipboard (not a new copy in the history)."""
    kind = was.get("type")
    _restoring[0] = True
    try:
        if kind == "text":
            _put_text(was["text"])
            text = " ".join(was["text"].split())
            return f"the clipboard holds \"{text[:50]}{'…' if len(text) > 50 else ''}\" again."
        if kind == "files":
            missing = [f for f in was["files"] if not Path(f).exists()]
            if missing:
                return f"FAILED: {Path(missing[0]).name}, which was on the clipboard, is gone."
            _put_files(was["files"])
            return f"the clipboard holds {', '.join(Path(f).name for f in was['files'][:3])} again."
        if kind == "image":
            if not Path(was["image"]).exists():
                return "FAILED: the picture that was on the clipboard is no longer kept."
            _put_png(Path(was["image"]).read_bytes())
            return "the picture is back on the clipboard."
        from mint.tools.everyday import BOARD_LOCK
        with BOARD_LOCK:
            _board().clearContents()
        return "the clipboard is empty again, as it was."
    finally:
        _restoring[0] = False


def _clipboard(args: dict) -> str:
    action = str(args.get("action") or "get").lower()
    if action in ("history", "restore", "open", "paste_many"):
        from mint.core import parts
        if not parts.on("clipboard"):
            return f"FAILED: {parts.off_words('clipboard')}"
    text = args.get("text")
    raw = str(args.get("path") or "").strip()

    if action == "get":
        return "The clipboard holds " + _describe(_board()) + "."

    if action == "copy":
        if text is None or str(text) == "":
            return "FAILED: put the text to copy in `text`."
        _put_text(str(text))
        return f"Copied {len(str(text))} characters to the clipboard."

    if action in {"copy_file", "copy_image"}:
        if not raw:
            chosen = _finder_selection()
            if not chosen:
                return f"FAILED: say which file (path), or select it in Finder first."
            paths = chosen
        else:
            path, why = _path_arg(raw)
            if path is None:
                return f"FAILED: {why}"
            paths = [str(path)]
        if action == "copy_file":
            _put_files(paths)
            names = ", ".join(Path(p).name for p in paths)
            return f"Copied {names} as {'files' if len(paths) > 1 else 'a file'} - paste in Finder, Mail or a chat to attach it."
        path = Path(paths[0])
        try:
            data = _as_png(path)
        except Exception as error:
            return f"FAILED: {path.name} is not an image Mint can read ({error})."
        _put_png(data)
        return f"Copied the picture in {path.name} to the clipboard."

    if action == "copy_path":
        if raw:
            path, why = _path_arg(raw)
            if path is None:
                return f"FAILED: {why}"
            copied, what = str(path), f"the path of {path.name}"
        else:
            copied, what = _this_path()
            if not copied:
                return ("FAILED: nothing to take a path from - select a file in Finder, or open the page or document "
                        "first, or give the path.")
        _put_text(copied)
        return f"Copied {what}: {copied}"

    if action == "copy_selection":
        from mint.tools.fastinput import press_key
        board = _board()
        before = board.changeCount()
        press_key("c", ["command"])
        for _ in range(12):
            time.sleep(0.1)
            if board.changeCount() != before:
                break
        if board.changeCount() == before:
            return "FAILED: nothing was copied - nothing may be selected in the front app."
        _note(selected=True)
        return "Copied the selection. The clipboard now holds " + _describe(board) + "."

    if action == "paste":
        from mint.tools.harness import _password_field
        if _password_field():
            return "REFUSED: the focused field is a password field. Mint never pastes into password fields."
        if text is not None and str(text) != "":
            _put_text(str(text))
        from mint.tools.fastinput import press_key
        board = _board()
        if not _types(board):
            return "FAILED: the clipboard is empty."
        front = _front_app()
        press_key("v", ["command"])
        where = front.localizedName() if front is not None else "the front app"
        return f"Pasted {_describe(board)[:120]} into {where}."

    if action == "history":
        _load()
        kind = str(args.get("kind") or "any")
        rows = [(i, h) for i, h in enumerate(HISTORY, 1) if _is_kind(h, kind)][:15]
        if not rows:
            return ("No clipboard history yet (hidden items and secrets are never kept)." if kind == "any"
                    else f"No {kind} in the clipboard history.")
        _history_card(rows, kind)
        return ("Recent copies, newest first (1 = the newest copy; shown on screen as a card):\n"
                + _history_lines(rows))

    if action == "restore":
        _load()
        index = int(args.get("index") or 0)
        if not 1 <= index <= len(HISTORY):
            return f"FAILED: history has {len(HISTORY)} items; give index 1-{len(HISTORY)}."
        chosen = HISTORY[index - 1]
        problem = _put_back(chosen)
        if problem:
            return problem
        # Say which item went back (not the newest), with its neighbours, so a wrong number shows at once.
        rows = list(enumerate(HISTORY, 1))[:max(5, index + 1)]
        return (f"Put back on the clipboard: #{index} {_said(chosen, chosen['label'])}. The history, newest first (the order "
                f"does not change):\n{_history_lines(rows, mark=index)}\nIf that is not the one the user meant, "
                "restore the right number.")

    if action == "open":
        from mint.ui import clipboard_window
        clipboard_window.open_anywhere()
        _load()
        rows = list(enumerate(HISTORY, 1))[:6]
        return ("Opened the clipboard window: everything copied (by the user or you), every screenshot, pinned clips; "
                "filters, multi-select, paste, copy, pin, delete, drag out."
                + (f" The newest copies (1 = the newest):\n{_history_lines(rows)}" if rows else ""))

    if action == "to_file":
        return _to_file(args)
    if action == "save":
        return _save_action(args)

    if action == "paste_many":
        return _paste_many(args)

    if action in ("pin", "pins", "paste_pin", "copy_pin", "unpin"):
        return _pin_action(action, args)

    if action in ("save_secret", "copy_secret", "secrets", "forget_secret"):
        return _secret_action(action, str(args.get("label") or "").strip())

    if action == "clear":
        _board().clearContents()
        return "Cleared the clipboard."

    return "FAILED: unknown clipboard action."


def _history_lines(rows: list, mark: int = 0) -> str:
    lines = []
    for i, h in rows:
        age = int(time.time() - h["at"])
        when = f"{age // 3600} h ago" if age >= 3600 else f"{age // 60} min ago" if age >= 60 else "just now"
        lines.append(f"{i}. [{h.get('source') or h['kind']}] {_said(h, h['label'])}  ({when})"
                     + ("  <- put back now" if i == mark else ""))
    return "\n".join(lines)


def _is_kind(h: dict, kind: str) -> bool:
    if kind in ("", "any"):
        return True
    if kind == "screenshot":
        return h.get("source") == "screenshot"
    return h["kind"] == kind


def _put_back(h: dict, plain: bool = False, change=None) -> str:
    """Put a history (or pinned) item back on the clipboard; "" or why not. The history keeps its order. `plain`: a text without
    the formatting that was kept with it; `change`: what to do to the text first (upper case ...)."""
    _restoring[0] = True
    try:
        if h["kind"] == "text" and change is not None:
            _put_text(change(full_text(h)))
        elif h["kind"] == "text":
            rich = {} if plain or not clip_rules.formatted() else _rich_of(h)
            _put_text(full_text(h), rich) if rich else _put_text(full_text(h))
        elif h["kind"] == "files":
            here = [p for p in h["files"] if os.path.lexists(p)]
            if not here:
                return "FAILED: that file is not there any more (moved, renamed or deleted)."
            _put_files(here)
        elif h.get("image") and Path(h["image"]).exists():
            _put_png(Path(h["image"]).read_bytes())
        else:
            return "FAILED: that picture is no longer kept."
    finally:
        _restoring[0] = False
    return ""


def _history_card(rows: list, kind: str) -> None:
    try:
        from mint.tools import cards
        items = []
        for i, h in rows[:7]:
            item = {"title": h["label"][:60], "trailing": f"#{i}"}
            if h.get("image"):
                item["path"] = h["image"]
                item["detail"] = "screenshot" if h.get("source") == "screenshot" else "picture"
            elif h["kind"] == "files":
                item["path"] = h["files"][0]
                item["detail"] = f"{len(h['files'])} file(s)"
            else:
                item.update(icon="text.alignleft", detail=f"{length(h)} characters")
            items.append(item)
        title = {"screenshot": "Screenshots", "image": "Pictures copied", "text": "Text copied",
                 "files": "Files copied"}.get(kind, "Clipboard")
        cards.show(title, subtitle="newest first · say “paste number 2”", items=items, icon="doc.on.clipboard.fill",
                   tint="teal", more=max(0, len(rows) - 7))
    except Exception:
        pass


def _to_file(args: dict) -> str:
    """Write copied texts into a file exactly as copied (the model retyping them changed "MintBench" to "Mint",
    bench hard-clip-three): the newest `count` (or `indexes`), oldest first, one per line, added below what is
    there."""
    _load()
    indexes = [int(i) for i in (args.get("indexes") or []) if str(i).lstrip("-").isdigit()]
    if indexes:
        picked = [HISTORY[i - 1] for i in indexes if 1 <= i <= len(HISTORY)]
    else:
        count = max(1, min(int(args.get("count") or 1), 20))
        picked = [h for h in HISTORY if h.get("kind") == "text"][:count]
        picked.reverse()                      # oldest first, the order they were copied in
    hidden = sum(1 for h in picked if h.get("secret"))
    picked = [h for h in picked if not h.get("secret")]
    if hidden and not picked:
        return "FAILED: passwords and keys are never written to a file - save_secret keeps one in the Keychain."
    texts = [full_text(h) for h in picked if h.get("kind") == "text" and h.get("text")]
    if not texts:
        return "FAILED: no copied text to write (pictures and files can't go into a text file)."
    path = str(args.get("path") or "")
    if not path:
        return "FAILED: to_file needs `path`."
    from mint.tools import harness as harness_tools
    result = harness_tools.write_file({"path": path, "content": "\n".join(texts) + "\n", "mode": "append"})
    return (f"{result} Wrote {len(texts)} copied item(s), exactly as copied, oldest first."
            + (f" Left out {hidden} that looks like a password or key: those are never written to a file." if hidden else ""))


def downloads() -> Path:
    return Path.home() / "Downloads"


def _name_from_text(text: str, words: int = 5, limit: int = 40) -> str:
    """A file name from the first few words of a text: "Meeting notes for Friday.txt"."""
    import unicodedata
    picked = []
    for word in text.split():                       # letters, marks (Hindi, Thai vowel signs), digits, ' - .
        word = "".join(ch for ch in word if unicodedata.category(ch)[0] in "LMN" or ch in "'’-.").strip(".-'’")
        if word:
            picked.append(word)
        if len(picked) == words:
            break
    name = " ".join(picked)[:limit].strip(" .-_'’")
    return name or "Clipboard text"


def _stamp(at: float) -> str:
    return time.strftime("%Y-%m-%d at %H.%M.%S", time.localtime(at or time.time()))


def _claim(folder: Path, name: str, is_dir: bool = False) -> Path:
    """A new file (or folder) called `name`, or "name 2", "name 3"..., made atomically so nothing that is
    there - or that another save makes at the same moment - is ever overwritten."""
    folder.mkdir(parents=True, exist_ok=True)
    stem, suffix = (name, "") if is_dir else (Path(name).stem, Path(name).suffix)
    for n in range(1, 100000):
        path = folder / (f"{stem}{suffix}" if n == 1 else f"{stem} {n}{suffix}")
        try:
            if is_dir:
                path.mkdir()
            else:
                os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
            return path
        except FileExistsError:
            continue
    raise OSError(f"no free name for {name}")


def _copy_refused(source: Path, folder: Path) -> str:
    """Why a copied file or folder is not saved as a copy, or ''."""
    harness_tools = _guards()
    if not source.name:
        return "a whole disk can't be saved as a copy"
    real, target = source.resolve(), folder.resolve()
    if real == Path.home().resolve() or real == target or real in target.parents:
        return f"{real.name or real} is too big a folder to copy"
    why = harness_tools._blocked(real)
    if why:
        return why
    if real.is_dir():
        if any(real in (Path.home().resolve() / secret).parents for secret in harness_tools._SECRET_DIRS):
            return f"{real.name} holds private keys or app data"
        count, size = 0, 0
        for base, dirs, files in os.walk(real):
            count += len(files)
            for f in files:
                try:
                    size += os.lstat(os.path.join(base, f)).st_size
                except OSError:
                    pass
            if count > FOLDER_FILES or size > FOLDER_BYTES:
                return f"{real.name} is too big a folder to copy (over {FOLDER_FILES} files or {FOLDER_BYTES >> 30} GB)"
    return ""


FOLDER_FILES, FOLDER_BYTES = 5000, 2 << 30          # a copied folder bigger than this is not copied


def _private_names(base: str, names: list[str]) -> set[str]:
    """For copytree: what in a copied folder is never copied - key, password and credentials files and the
    folders that hold them (.ssh, .aws...)."""
    harness_tools = _guards()
    hidden_dirs = {d for d in harness_tools._SECRET_DIRS if d.startswith(".") and "/" not in d}
    nested = [tuple(d.split("/")) for d in harness_tools._SECRET_DIRS if "/" in d]      # .config/gh, Library/...
    out = set()
    for n in names:
        parts = Path(base, n).parts
        if harness_tools._SECRET_NAMES.match(n) or n in hidden_dirs or any(parts[-len(d):] == d for d in nested):
            out.add(n)
    return out


def save_clip(h: dict, folder: Path | None = None) -> tuple[list[Path], str]:
    """Save one clip as file(s) in `folder` (Downloads by default): text as a .txt named from its first words,
    a picture as .png, copied files as copies. Never overwrites (" 2", " 3"...). ([saved paths], why not)."""
    import shutil
    folder = folder or downloads()
    if h.get("secret"):
        return [], "passwords and keys are never written to a file"
    if h.get("kind") == "text":
        text = full_text(h)
        if not any(ch.isprintable() and not ch.isspace() for ch in text):
            return [], "that text is blank"
        path = _claim(folder, f"{_name_from_text(_redacted(text[:400]))}.txt")
        try:
            path.write_text(text, encoding="utf-8", errors="replace")
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return [path], ""
    if h.get("kind") == "files":
        saved, problems = [], []
        for raw in h.get("files") or []:
            source = Path(str(raw or ""))
            why = _copy_refused(source, folder) if str(raw or "").strip() else "a file with no name"
            if not why and not source.exists():
                why = f"{source.name} no longer exists"
            if why:
                problems.append(why)
                continue
            path = None
            try:
                path = _claim(folder, source.name, is_dir=source.is_dir())
                if source.is_dir():
                    skipped = []

                    def ignore(base, names, skipped=skipped):
                        private = _private_names(base, names)
                        skipped += sorted(private)
                        return private
                    shutil.copytree(source, path, symlinks=True, dirs_exist_ok=True, ignore=ignore)
                    if skipped:
                        problems.append(f"left out of {source.name}: {', '.join(skipped[:3])}"
                                        + (f" and {len(skipped) - 3} more" if len(skipped) > 3 else "")
                                        + " (keys and passwords)")
                else:
                    if source.stat().st_size > shutil.disk_usage(folder).free - (256 << 20):
                        raise OSError(28, "not enough free space")
                    shutil.copy2(source, path)
            except Exception as error:
                if path is not None:
                    shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)
                problems.append(f"{source.name}: could not copy ({getattr(error, 'strerror', None) or error})")
                continue
            saved.append(path)
        return saved, "; ".join(problems)
    if h.get("image") and Path(h["image"]).exists():
        kind = "Screenshot" if h.get("source") == "screenshot" else "Picture"
        path = _claim(folder, f"{kind} {_stamp(h.get('at', 0))}.png")
        try:
            shutil.copyfile(h["image"], path)
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return [path], ""
    return [], "that picture is no longer kept"


def save_clips(clips: list[dict], folder: Path | None = None) -> tuple[list[Path], list[str]]:
    """Each clip on its own: one that can't be saved doesn't stop the rest."""
    saved, problems = [], []
    for h in clips:
        try:
            paths, why = save_clip(h, folder)
        except Exception as error:
            log.info("clipboard save: %s", error)
            paths, why = [], f"could not write there ({getattr(error, 'strerror', None) or error})"
        saved += paths
        if why:
            problems.append(why)
    return saved, problems


def _numbers(raw) -> list[int]:
    out = []
    for item in raw if isinstance(raw, list) else [raw]:
        try:
            out.append(int(str(item).strip()))
        except (TypeError, ValueError):
            continue
    return out


def _save_action(args: dict) -> str:
    """Voice: save history item(s) as files - Downloads unless the user named a folder."""
    _load()
    given = [args[k] for k in ("indexes", "index") if args.get(k) not in (None, "", [])]
    indexes = list(dict.fromkeys(_numbers(given[0]))) if given else [1]      # nothing said: the newest
    picked = [HISTORY[i - 1] for i in indexes if 1 <= i <= len(HISTORY)]
    if not picked:
        return "FAILED: nothing at that number in the clipboard history."
    folder = downloads()
    if str(args.get("path") or "").strip():
        from mint.tools import harness as harness_tools
        folder = Path(os.path.expanduser(str(args["path"]).strip()))
        folder = (folder if folder.is_absolute() else Path.home() / folder).resolve()   # "Documents/x": in home
        why = harness_tools._blocked(folder / "x", write=True)
        if why:
            return f"FAILED: {why}"
    saved, problems = save_clips(picked, folder)
    if not saved:
        return f"FAILED: {'; '.join(problems) or 'nothing saved'}."
    names = ", ".join(_short(str(p)) for p in saved[:5]) + (f" and {len(saved) - 5} more" if len(saved) > 5 else "")
    return f"Saved {names}." + (f" Not saved: {'; '.join(problems)}." if problems else "")


def _paste_many(args: dict) -> str:
    """Paste several history items one after another (e.g. the last five screenshots into a chat)."""
    from mint.tools.fastinput import press_key
    from mint.tools.harness import _password_field
    _load()
    if _password_field():
        return "REFUSED: the focused field is a password field."
    indexes = [int(i) for i in (args.get("indexes") or []) if str(i).lstrip("-").isdigit()]
    if indexes:
        picked = [HISTORY[i - 1] for i in indexes if 1 <= i <= len(HISTORY)]
    else:
        kind = str(args.get("kind") or "any")
        count = max(1, min(int(args.get("count") or 1), 20))
        picked = [h for h in HISTORY if _is_kind(h, kind)][:count]
        picked.reverse()                      # oldest first, the order they were taken in
    if not picked:
        return "Nothing in the clipboard history matches that."
    front = _front_app()
    from mint.tools.everyday import _board_items, _not_a_copy, _put_items
    board = _board()
    saved = _board_items(board)
    done = 0
    for h in picked:
        if _put_back(h):
            continue
        board.setString_forType_("", "org.nspasteboard.TransientType")      # there for this paste only: clipboard apps skip it
        press_key("v", ["command"])
        done += 1
        time.sleep(0.45 if h["kind"] == "image" else 0.2)   # let a chat take in each picture
    if saved and done:
        time.sleep(0.4)
        _put_items(board, saved)              # the user's own clipboard back, whatever kind it was
        _not_a_copy(board)
    where = front.localizedName() if front is not None else "the front app"
    return (f"Pasted {done} item(s) into {where}, oldest first: " + "; ".join(_said(h, h["label"])[:40] for h in picked)
            + ". Check the chat box before sending - Mint never sends by itself.")


# --- pinned clips -----------------------------------------------------------------------------

PINS_MOST = 100


def _read_pins() -> dict | None:
    """(None: there are some, but they can't be read.)"""
    import json
    try:
        pins = json.loads((_store() / "pins.json").read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    return pins if isinstance(pins, dict) else None


def _pins() -> dict:
    return _read_pins() or {}


def _save_pins(pins: dict) -> None:
    import json
    path = _store() / "pins.json"
    tmp = path.with_name(f"pins.{os.getpid()}.tmp")      # (whole or not at all: the other process may read it now)
    tmp.write_text(json.dumps(pins, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def _secret_pin(pin: dict) -> bool:
    return pin.get("kind") == "text" and _secret(full_text(pin))


def _pin_names(pins: dict) -> dict:
    """{key: the name an answer may say}. The window names a pin after its text, so a password pinned before Mint knew it for
    one has itself as its name: that one is "hidden password 1" (and can be unpinned as that)."""
    names, n = {}, 0
    for key, pin in pins.items():
        name = str(pin.get("name") or key)
        if _secret(name) or _secret_pin(pin) and " ".join(full_text(pin).split()).startswith(name):
            n += 1
            name = f"hidden password {n}"
        else:
            name = _said(pin, name)
            if name != pin.get("name") and name in names.values():
                name += f" ({sum(other.startswith(name) for other in names.values()) + 1})"              # two that differ only in what is hidden
        names[key] = name
    return names


def _pin_action(action: str, args: dict) -> str:
    _load()
    pins = _pins()
    label = str(args.get("label") or "").strip()
    key = label.lower()
    shown = _pin_names(pins)
    if action == "pins":
        if not pins:
            return "No pinned clips. Say 'pin this as …' to keep one."
        try:
            from mint.tools import cards
            cards.show("Pinned clips", len(pins), "pinned", icon="pin.fill", tint="orange",
                       items=[{"title": shown[k], "detail": "" if _secret_pin(p) else p["label"][:50], "path": p.get("image", ""),
                               "icon": "pin.fill"} for k, p in pins.items()])
        except Exception:
            pass
        return "Pinned: " + "; ".join(f"{shown[k]} ({p['kind']})" for k, p in pins.items())
    if not label:
        return "FAILED: give the pin a name (label)."
    if action == "pin":
        index = int(args.get("index") or 0)
        if index:
            if not 1 <= index <= len(HISTORY):
                return f"FAILED: history has {len(HISTORY)} items."
            entry = dict(HISTORY[index - 1])
        else:
            entry = _snapshot(_board())
            if entry is None:
                return "FAILED: the clipboard is empty, hidden (a password) or looks like a secret - use save_secret."
            if entry.get("png") is not None:
                entry["image"] = _png_file(entry.pop("png"))
        if entry.get("secret"):
            return "FAILED: that looks like a password or key, and pins are saved on disk - use save_secret to keep it."
        if key not in pins and len(pins) >= PINS_MOST:
            return f"FAILED: {PINS_MOST} clips are pinned already - unpin one first."
        entry.update(name=label, at=time.time())
        _put_away(entry)
        pins[key] = entry
        _save_pins(pins)
        return f"Pinned as '{label}': {_said(entry, entry['label'])[:60]}. Say 'paste {label}' any time."
    at = key if key in pins else next((k for k in pins if key == shown[k].lower()), None) or next((k for k in pins if key in k), None)
    if at is None:
        return f"No pinned clip called '{label}'. Pinned: {', '.join(shown.values()) or 'none'}."
    found, name = pins[at], shown[at]
    if action == "unpin":
        pins.pop(at)
        _save_pins(pins)
        left = [n for n in _pin_names(pins).values() if n.startswith("hidden password ")]
        return f"Unpinned '{name}'." + (f" Still pinned, numbered anew: {', '.join(left)}." if left and name.startswith("hidden password ") else "")
    problem = _put_back(found)
    if problem:
        return problem
    if action == "copy_pin":
        return f"'{name}' is on the clipboard."
    from mint.tools.fastinput import press_key
    from mint.tools.harness import _password_field
    if _password_field():
        return "REFUSED: the focused field is a password field."
    press_key("v", ["command"])
    return f"Pasted '{name}'."


# --- secrets (the macOS Keychain) -------------------------------------------------------------

KEYCHAIN = "Mint clipboard"


def _secret_names() -> list[str]:
    import json
    try:
        return json.loads((_store() / "secrets.json").read_text())
    except (OSError, ValueError):
        return []


SECRET_LIMIT = 1900                     # `security -i` reads lines of at most 4096 characters, the value as hex


def _keychain_add(label: str, value: str) -> bool:
    """Keep `value` under `label`; True only if the Keychain gives the same value back. Sent on stdin, never in the
    arguments. Not the `-w` prompt: it silently cuts a value off at 128 characters."""
    name = " ".join(label.split()).replace("\\", "\\\\").replace('"', '\\"')
    line = f'add-generic-password -U -s "{KEYCHAIN}" -a "{name}" -X {value.encode().hex()}\n'
    subprocess.run(["security", "-i"], input=line, capture_output=True, text=True, timeout=10)
    back = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN, "-a", " ".join(label.split()), "-w"],
                          capture_output=True, text=True, timeout=10)
    return back.returncode == 0 and back.stdout.rstrip("\n") == value


def _secret_action(action: str, label: str) -> str:
    """Secrets live in the Keychain only; their values never reach the model or a file."""
    names = _secret_names()
    if action == "secrets":
        return ("Saved secrets (names only): " + ", ".join(names)) if names else "No saved secrets."
    label = " ".join(label.split())
    if not label:
        return "FAILED: give the secret a name (label), e.g. 'OpenAI key'."
    import json
    if action == "save_secret":
        board = _board()
        value = str(board.stringForType_("public.utf8-plain-text") or "").strip()
        if not value:
            return "FAILED: there is no text on the clipboard - copy the password or key first, then ask again."
        # Anything else comes back from `security` as hex, so the paste would be wrong.
        if not (value.isascii() and value.isprintable()) or len(value) > SECRET_LIMIT:
            return ("FAILED: Mint can only keep one line of plain letters, digits and signs, up to "
                    f"{SECRET_LIMIT} characters. It is still on the clipboard.")
        if not _keychain_add(label, value):
            return "FAILED: the Keychain did not take it. It is still on the clipboard."
        if label not in names:
            names.append(label)
            (_store() / "secrets.json").write_text(json.dumps(names))
        # It was on the clipboard as plain text: take it out of the history too.
        with _rows_lock:
            _load()
            _drop([h for h in HISTORY if str(h.get("text", "")).strip() == value])
        board.clearContents()
        return (f"Saved '{label}' in the macOS Keychain and cleared it from the clipboard. Say 'copy my {label}' "
                "when you need it (do not repeat or describe the value).")
    match = next((n for n in names if n.lower() == label.lower()), None)
    if match is None:
        close = [n for n in names if label.lower() in n.lower()]
        if len(close) > 1:
            return f"FAILED: more than one saved secret matches '{label}': {', '.join(close)}. Which one?"
        match = close[0] if close else None
    if match is None:
        return f"No saved secret called '{label}'. Saved: {', '.join(names) or 'none'}."
    if action == "forget_secret":
        subprocess.run(["security", "delete-generic-password", "-s", KEYCHAIN, "-a", match], capture_output=True,
                       timeout=10)
        names.remove(match)
        (_store() / "secrets.json").write_text(json.dumps(names))
        return f"Forgot '{match}' (removed from the Keychain)."
    done = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN, "-a", match, "-w"],
                          capture_output=True, text=True, timeout=10)
    if done.returncode != 0:
        return f"FAILED: '{match}' is not in the Keychain any more."
    value = done.stdout.rstrip("\n")
    from mint.tools.everyday import BOARD_LOCK
    with BOARD_LOCK:
        board = _board()
        board.clearContents()
        board.setString_forType_(value, "public.utf8-plain-text")
        board.setString_forType_("", "org.nspasteboard.ConcealedType")   # clipboard managers skip it
        count = board.changeCount()

    def clear_later():
        with BOARD_LOCK:
            if _board().changeCount() == count:
                _board().clearContents()
    threading.Timer(60.0, clear_later).start()
    return (f"'{match}' is on the clipboard (hidden from clipboard history, cleared in a minute). Tell the user to "
            "paste it with ⌘V - never read it out.")


# --- screenshots ------------------------------------------------------------------------------

def _save_folder() -> Path:
    """Where macOS saves screenshots. Read in-process (CFPreferences): a `defaults` process every 3 s from the
    clipboard watcher cost battery all day (Dec 2026)."""
    where = ""
    try:
        import Foundation
        Foundation.CFPreferencesAppSynchronize("com.apple.screencapture")
        where = str(Foundation.CFPreferencesCopyAppValue("location", "com.apple.screencapture") or "").strip()
    except Exception:
        try:
            done = subprocess.run(["defaults", "read", "com.apple.screencapture", "location"], capture_output=True,
                                  text=True, timeout=3, check=False)
            where = done.stdout.strip() if done.returncode == 0 else ""
        except Exception:
            where = ""
    if where:
        folder = Path(os.path.expanduser(where))
        if folder.is_dir():
            return folder
    return Path.home() / "Desktop"


def _as_png(path: Path) -> bytes:
    from io import BytesIO

    from PIL import Image
    with Image.open(path) as image:
        out = BytesIO()
        image.save(out, "PNG")
        return out.getvalue()


def _front_window_info(app_name: str = ""):
    """(window id, (x, y, w, h), app name) of the front window, or of `app_name`'s. `app_name` may also be
    words from a window's title ("Poster": the browser window showing that page). A window on another
    Space is used when it is the one meant (screencapture -l takes it from there too)."""
    import Quartz
    front = _front_app()
    pid = None
    name = ""
    if app_name:
        import AppKit

        from mint.tools.appfinder import resolve
        resolved, _ = resolve(app_name)
        for app in AppKit.NSWorkspace.sharedWorkspace().runningApplications():
            if (app.localizedName() or "").lower() == (resolved or app_name).lower():
                pid, name = app.processIdentifier(), app.localizedName()
                break
    elif front is not None:
        pid, name = front.processIdentifier(), front.localizedName()
    options = Quartz.kCGWindowListExcludeDesktopElements
    on_screen = _windows(Quartz.CGWindowListCopyWindowInfo(options | Quartz.kCGWindowListOptionOnScreenOnly,
                                                           Quartz.kCGNullWindowID))
    everywhere = _windows(Quartz.CGWindowListCopyWindowInfo(options | Quartz.kCGWindowListOptionAll,
                                                            Quartz.kCGNullWindowID))
    if app_name and pid is None:
        # Not an app: words from a window title (on this Space first).
        front_pid = front.processIdentifier() if front is not None else None
        return _titled_window(on_screen, app_name, front_pid) or _titled_window(everywhere, app_name, front_pid)
    mine = [w for w in on_screen if w["pid"] == pid]
    # The window the app calls focused (its AX frame and title), not a bubble or popup listed first.
    try:
        import ApplicationServices as AX

        from mint.screen.axkit import attr, frame
        app = AX.AXUIElementCreateApplication(pid)
        window = attr(app, "AXFocusedWindow") or attr(app, "AXMainWindow")
        focused, title = frame(window), str(attr(window, "AXTitle") or "") if window is not None else ""
    except Exception:
        focused, title = None, ""

    def same_title(w) -> bool:
        # Chrome's AX title is "Page - Google Chrome - Profile", its window-list name just "Page".
        return bool(title and w["title"] and (title.startswith(w["title"]) or w["title"].startswith(title)))

    # Same title first: several browser windows often share one frame, and the focused one may be on
    # another Space, where the nearest on-screen frame would be a different window.
    pool = [w for w in mine if same_title(w)]
    if not pool and title:
        pool = [w for w in everywhere if w["pid"] == pid and same_title(w)]
    if not pool:
        pool = mine or [w for w in everywhere if w["pid"] == pid and w["title"]]
    if not pool:
        return None
    if focused:
        best = min(pool, key=lambda w: sum(abs(a - b) for a, b in zip(w["box"], focused)))
    else:
        best = max(pool, key=lambda w: w["box"][2] * w["box"][3])
    return best["id"], best["box"], name


def _windows(listed) -> list[dict]:
    """Ordinary windows (layer 0, not tiny, not Mint's own) from a CGWindowList, front to back."""
    out = []
    for window in listed or []:
        b = window.get("kCGWindowBounds") or {}
        if window.get("kCGWindowLayer", 0) != 0 or b.get("Width", 0) < 60 or b.get("Height", 0) < 60:
            continue
        if window.get("kCGWindowOwnerPID") == os.getpid():
            continue
        out.append({"id": int(window["kCGWindowNumber"]), "pid": window.get("kCGWindowOwnerPID"),
                    "box": (b["X"], b["Y"], b["Width"], b["Height"]),
                    "title": str(window.get("kCGWindowName") or ""),
                    "app": str(window.get("kCGWindowOwnerName") or "app")})
    return out


def _titled_window(windows: list[dict], title: str, front_pid):
    """(window id, box, app name) of the window whose title holds `title` (the front app's first, then the
    biggest), or None."""
    want = " ".join(title.lower().split())
    hits = [w for w in windows if want and want in " ".join(w["title"].lower().split())]
    if not hits:
        return None
    best = max(hits, key=lambda w: (w["pid"] == front_pid, w["box"][2] * w["box"][3]))
    return best["id"], best["box"], best["app"]


# --- a named window, on any Space ---------------------------------------------------------------
#
# Measured on macOS 27 (Sept 2026):
# * `screencapture -l` fails ("could not create image from window") for any window that is not on
#   the Space showing now.
# * ScreenCaptureKit (MintScreen shot) captures a window on another ordinary Space, live, but
#   fails (-3811) for a window in a full-screen Space that is not showing.
# * The window server's own image (CGWindowListCreateImage) works for both, live: a clock in a
#   test window read the right time in a hidden full-screen Space and on another desktop, and so
#   did a Chrome page. It is deprecated, so MintScreen, screencapture and - for a window the
#   user named - briefly switching to it and back are the fallbacks.
# * A full-screen Chrome draws its tab strip and toolbar as separate windows above the page:
#   full-width windows of the same app, in the same Space, just above it are captured with it.

_SKIP_WORDS = {"window", "windows", "the", "my", "a", "an", "of", "app", "application", "tab", "tabs", "page",
               "screen", "with", "showing", "shows", "that", "this", "in", "on", "for", "which", "is", "open",
               "opened", "called", "named", "titled", "title", "says", "screenshot", "current", "one", "full",
               "fullscreen", "browser", "from", "at", "and", "to", "its", "me", "please", "whole", "entire", "where"}
_APP_ALIASES = (("claude code", "claude"), ("visual studio code", "code"), ("vs code", "code"), ("vscode", "code"),
                ("iterm 2", "iterm2"), ("iterm", "iterm2"), ("chrome", "google chrome"),
                ("quicktime", "quicktime player"), ("mail app", "mail"), ("apple music", "music"))
_BROWSERS = ("Google Chrome", "Brave Browser", "Microsoft Edge", "Chromium", "Vivaldi", "Safari")
_cgs_calls: list = []


def _norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").lower()))


def _cgs():
    """(connection, CGSCopySpacesForWindows) - private, through ctypes - or None."""
    if not _cgs_calls:
        try:
            import ctypes
            cg = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
            cg.CGSMainConnectionID.restype = ctypes.c_int
            cg.CGSCopySpacesForWindows.restype = ctypes.c_void_p
            cg.CGSCopySpacesForWindows.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
            _cgs_calls.append((cg.CGSMainConnectionID(), cg.CGSCopySpacesForWindows))
        except Exception as error:
            log.info("CGS spaces: %s", error)
            _cgs_calls.append(None)
    return _cgs_calls[0]


def _cf_release(ref) -> None:
    import ctypes
    cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    cf.CFRelease(ref)


def _spaces_of(window_id: int) -> tuple:
    """The Spaces a window is in (empty: closed, hidden or minimized), or None if unknown."""
    calls = _cgs()
    if calls is None:
        return None
    try:
        import objc
        from Foundation import NSArray
        connection, copy = calls
        ref = copy(connection, 7, objc.pyobjc_id(NSArray.arrayWithArray_([window_id])))
        if not ref:
            return ()
        spaces = objc.objc_object(c_void_p=ref)        # retains it
        _cf_release(ref)
        return tuple(int(s) for s in spaces)
    except Exception as error:
        log.debug("spaces of %s: %s", window_id, error)
        return None


def _all_windows() -> list[dict]:
    """Every ordinary window on any Space, in the window server's front-to-back order: id, pid, app,
    title, box, on_screen, alpha, spaces. Windows in no Space (closed, hidden, minimized) are left out."""
    import Quartz
    listed = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionAll
                                               | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID)
    raw = {int(w["kCGWindowNumber"]): w for w in listed or []}
    out = []
    for w in _windows(listed):
        info = raw.get(w["id"], {})
        w["on_screen"] = bool(info.get("kCGWindowIsOnscreen"))
        w["alpha"] = float(info.get("kCGWindowAlpha", 1) or 0)
        w["spaces"] = _spaces_of(w["id"])
        if w["on_screen"] or w["spaces"] or w["spaces"] is None:
            out.append(w)
    return out


def _window_label(w: dict) -> str:
    return f"{w['app']} '{w['title'][:70]}'" if w["title"] else w["app"]


def _app_matches(query: str, apps: set[str]) -> tuple[set[str], str]:
    """(apps named in `query`, the query without their names). 'chrome' -> Google Chrome, 'claude code' -> Claude."""
    plain = f" {_norm(query)} "
    aliased = plain
    for alias, name in _APP_ALIASES:
        aliased = aliased.replace(f" {alias} ", f" {name} ")
    best, hits = 0, set()
    for app in apps:
        name = _norm(app)
        score = 0
        for q in (aliased, plain):
            if name and f" {name} " in q:
                score = max(score, len(name))
            # one distinctive word of the app's name: "chrome", "quicktime", "iterm"
            score = max([score] + [len(p) for p in name.split() if len(p) >= 4 and f" {p} " in q])
        if score > best:
            best, hits = score, {app}
        elif score and score == best:
            hits.add(app)
    rest = aliased
    for app in hits:
        for part in [_norm(app)] + _norm(app).split():
            rest = rest.replace(f" {part} ", " ")
    names = {_norm(app) for app in hits}
    for alias, name in _APP_ALIASES:    # "iterm" when the app calls itself iTerm (not iTerm2)
        if any(name.startswith(n) or n.startswith(name) for n in names):
            rest = rest.replace(f" {alias} ", " ")
    return hits, rest.strip()


def _title_score(words: list[str], title: str) -> float:
    have = _norm(title)
    if not words or not have:
        return 0.0
    phrase = " ".join(words)
    found = sum(1 for word in words if word in have)
    return found / len(words) + (0.5 if phrase in have else 0.0)


def _group(main: dict, windows: list[dict]) -> list[dict]:
    """`main` and the full-width windows of the same app in the same Space just above it (a full-screen
    Chrome's tab strip and toolbar), front first after `main`."""
    x, y, w, _ = main["box"]
    return [main] + [o for o in windows
            if o["id"] != main["id"] and o["pid"] == main["pid"] and o["spaces"] == main["spaces"]
            and o["alpha"] > 0.01 and abs(o["box"][0] - x) <= 2 and abs(o["box"][2] - w) <= 2
            and o["box"][1] < y and o["box"][1] >= y - 300]


def _browser_tabs(app: str) -> list[tuple[int, int, int, str, str]]:
    """(window index, tab index, active tab index, title, url) of every tab of a running browser."""
    if app == "Safari":
        script = ('set sep to character id 9\ntell application "Safari"\nset out to ""\nrepeat with wi from 1 to count windows\n'
                  'set w to window wi\ntry\nset active to index of current tab of w\n'
                  'repeat with ti from 1 to count tabs of w\nset t to tab ti of w\n'
                  'set out to out & wi & sep & ti & sep & active & sep & (name of t) & sep & (URL of t) & linefeed\n'
                  'end repeat\nend try\nend repeat\nreturn out\nend tell')
    else:
        script = (f'set sep to character id 9\ntell application "{app}"\nset out to ""\nrepeat with wi from 1 to count windows\n'
                  'set w to window wi\ntry\nset active to active tab index of w\n'
                  'repeat with ti from 1 to count tabs of w\nset t to tab ti of w\n'
                  'set out to out & wi & sep & ti & sep & active & sep & (title of t) & sep & (URL of t) & linefeed\n'
                  'end repeat\nend try\nend repeat\nreturn out\nend tell')
    try:
        done = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=6, check=False)
    except Exception:
        return []
    rows = []
    for line in done.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 5 and parts[0].isdigit() and parts[1].isdigit() and parts[2].isdigit():
            rows.append((int(parts[0]), int(parts[1]), int(parts[2]), parts[3], parts[4]))
    return rows


def _set_tab(app: str, window: int, tab: int) -> None:
    if app == "Safari":
        script = f'tell application "Safari" to set current tab of window {window} to tab {tab} of window {window}'
    else:
        script = f'tell application "{app}" to set active tab index of window {window} to {tab}'
    subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=6, check=False)


def _find_tab(words: list[str], browsers: list[str]):
    """The best browser tab for `words` (title, then address): (app, window, tab, active, title) or None."""
    best, found = 0.0, None
    for app in browsers:
        for window, tab, active, title, url in _browser_tabs(app):
            score = max(_title_score(words, title), 0.9 * _title_score(words, url.replace("/", " ")))
            if score > best:
                best, found = score, (app, window, tab, active, title)
    return found if best >= 0.5 else None


def _pick_window(target: str, title: str = "") -> dict:
    """The window meant by `target` (an app, words from a title, or both) and `title`:
    {"window", "group", "note"} or {"choices": [...]} or {"error": ...}; "tab" when a browser tab
    must be brought forward first (then put back)."""
    windows = [w for w in _all_windows() if w["alpha"] > 0.01]
    apps = {w["app"] for w in windows}
    named, rest = _app_matches(target, apps)
    if not named and target:
        # An app the finder knows by another name ("iterm" -> iTerm2 is covered above; "code" -> Code).
        try:
            from mint.tools.appfinder import resolve
            resolved, how = resolve(target)
            if resolved and not how.startswith("closest") and resolved in apps:
                named, rest = {resolved}, ""
        except Exception:
            pass
    words = [w for w in (_norm(title) or rest).split() if w not in _SKIP_WORDS and (len(w) > 1 or w.isdigit())]
    pool = [w for w in windows if w["app"] in named] if named else windows
    running_browsers = [b for b in _BROWSERS if b in apps]
    note = ""

    def front_of(app_windows: list[dict]) -> dict:
        """The app's own idea of its main window (its focused one), else the front-most, biggest."""
        try:
            import ApplicationServices as AX

            from mint.screen.axkit import attr
            element = AX.AXUIElementCreateApplication(app_windows[0]["pid"])
            focused = attr(element, "AXFocusedWindow") or attr(element, "AXMainWindow")
            ax_title = str(attr(focused, "AXTitle") or "") if focused is not None else ""
        except Exception:
            ax_title = ""
        titled = [w for w in app_windows if w["title"]]
        if ax_title:
            same = [w for w in titled if ax_title.startswith(w["title"]) or w["title"].startswith(ax_title)]
            if same:
                return same[0]
        on_screen = [w for w in titled if w["on_screen"]]
        return (on_screen or titled or app_windows)[0]

    if words:
        scored = sorted(((_title_score(words, w["title"]), i, w) for i, w in enumerate(pool)),
                        key=lambda s: (-s[0], s[1]))
        top = [s for s in scored if s[0] >= 0.5 and s[0] == scored[0][0]] if scored else []
        if not top:
            browsers = [b for b in running_browsers if not named or b in named]
            tab = _find_tab(words, browsers) if browsers else None
            if tab:
                return {"tab": tab}
            if not named:
                listed = "; ".join(_window_label(w) for w in windows[:12] if w["title"])
                try:
                    from mint.tools.appfinder import resolve
                    resolved, how = resolve(target) if target else (None, "")
                except Exception:
                    resolved, how = None, ""
                if resolved and not how.startswith("closest") and not title:
                    return {"error": f"{resolved} has no open window (is it running?). Windows open: {listed}"}
                return {"error": f"no window or tab matches '{target or title}'. Windows open: {listed}"}
            if title:
                listed = "; ".join(_window_label(w) for w in pool[:12] if w["title"])
                return {"error": f"no {'/'.join(sorted(named))} window or tab has '{title}' in its title. Its "
                                 f"windows: {listed or 'none with a title'}"}
            note = f" (no {'/'.join(sorted(named))} window has '{' '.join(words)}' in its title - took its main one)"
            words = []
        else:
            distinct = {w["title"] for _, _, w in top}
            if len(distinct) > 1:
                return {"choices": [w for _, _, w in top]}
            chosen = top[0][2]
    if not words:
        if not pool:
            return {"error": "no window of the front app" if not target else
                    f"no window of {'/'.join(sorted(named)) or target} is open"}
        if len(named) > 1:
            return {"choices": [front_of([w for w in pool if w["app"] == app]) for app in sorted(named)]}
        if not named:
            front = _front_app()
            mine = [w for w in pool if front is not None and w["pid"] == front.processIdentifier()]
            if not mine:
                return {"error": "no window of the front app"}
            pool = mine
        chosen = front_of(pool)
        others = [w for w in pool if w["title"] and w["title"] != chosen["title"]
                  and w["box"][2] >= 200 and w["box"][3] >= 150]
        if others:
            note += (f" ({chosen['app']} has {len(others) + 1} windows; the others: "
                     + "; ".join(f"'{w['title'][:50]}'" for w in others[:5]) + ")")
    return {"window": chosen, "group": _group(chosen, windows), "note": note}


def _blank(image) -> bool:
    """A picture of nothing: fully transparent, black, or one flat colour (a page a hidden window never
    painted comes out as its bare background)."""
    small = image.convert("RGBA").resize((96, 96))
    if small.getchannel("A").getextrema()[1] < 8:
        return True
    rgb = small.convert("RGB")
    if max(hi for _, hi in rgb.getextrema()) < 10:
        return True
    from PIL import ImageStat
    return max(ImageStat.Stat(rgb).stddev) < 1.5


def _write_cgimage(image, path: Path, fmt: str) -> bool:
    import AppKit
    rep = AppKit.NSBitmapImageRep.alloc().initWithCGImage_(image)
    kind = AppKit.NSBitmapImageFileTypeJPEG if fmt == "jpg" else AppKit.NSBitmapImageFileTypePNG
    props = {AppKit.NSImageCompressionFactor: 0.9} if fmt == "jpg" else {}
    data = rep.representationUsingType_properties_(kind, props)
    return bool(data) and bool(data.writeToFile_atomically_(str(path), True))


def _cg_window_image(ids: list[int], path: Path, fmt: str) -> str:
    """The window server's picture of the windows `ids` (front first), composited: '' or why not."""
    try:
        import Quartz
        make = getattr(Quartz, "CGWindowListCreateImageFromArray", None)
        if make is None:
            return "CGWindowListCreateImageFromArray is gone"
        image = make(Quartz.CGRectNull, ids, Quartz.kCGWindowImageBoundsIgnoreFraming
                     | Quartz.kCGWindowImageBestResolution)
        if image is None or Quartz.CGImageGetWidth(image) < 2:
            return "the window server gave no image"
        return "" if _write_cgimage(image, path, fmt) else "could not write the file"
    except Exception as error:
        return f"window server: {error}"


def _helper_shot(ids: list[int], path: Path) -> str:
    """ScreenCaptureKit through MintScreen shot: '' or why not."""
    try:
        from mint.tools.screenrec import helper_path
        binary = helper_path()
    except Exception:
        binary = None
    if binary is None:
        return "MintScreen is not installed"
    command = [str(binary), "shot", "--out", str(path)]
    for window_id in ids:
        command += ["--window-id", str(window_id)]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL,
                              check=False)
    except subprocess.TimeoutExpired:
        return "MintScreen timed out"
    if done.returncode == 0 and path.exists() and path.stat().st_size:
        return ""
    lines = (done.stdout or "").strip().splitlines()
    return lines[-1][:200] if lines else (done.stderr or "MintScreen failed").strip()[:200]


def _main_part_blank(path: Path, group: list[dict]) -> bool:
    """Whether the main window's part of the picture (the first of `group`, composited at the windows'
    screen positions) shows nothing - the toolbar strips above it do not count."""
    from PIL import Image
    try:
        with Image.open(path) as image:
            image.load()
            boxes = [w["box"] for w in group]
            left, top = min(b[0] for b in boxes), min(b[1] for b in boxes)
            right = max(b[0] + b[2] for b in boxes)
            k = image.width / max(1.0, right - left)
            x, y, w, h = group[0]["box"]
            part = image.crop((round((x - left) * k), round((y - top) * k),
                               round((x - left + w) * k), round((y - top + h) * k)))
            return _blank(part)
    except Exception:
        return True


def _capture_windows(group: list[dict], path: Path, fmt: str) -> tuple[bool, str, bool]:
    """Capture group[0] (with the rest composited): (saved, how or what failed, the main part is blank).
    A blank picture is kept only if no route gives a better one."""
    ids = [w["id"] for w in group]
    tried, blank_copy = [], path.with_name(path.name + ".blank")
    for how in ("window server", "ScreenCaptureKit", "screencapture"):
        path.unlink(missing_ok=True)
        if how == "window server":
            why = _cg_window_image(ids, path, fmt)
        elif how == "ScreenCaptureKit":
            why = _helper_shot(ids, path)
        else:
            if len(ids) > 1 and not blank_copy.exists():
                continue            # a lone page without its toolbar only as a last resort
            done = subprocess.run(["screencapture", "-x", "-o", "-t", fmt, "-l", str(ids[0]), str(path)],
                                  capture_output=True, text=True, timeout=20, check=False)
            why = "" if path.exists() and path.stat().st_size else (done.stderr or "failed").strip()[:120]
        if not why and _main_part_blank(path, group if how != "screencapture" else group[:1]):
            if not blank_copy.exists():
                path.replace(blank_copy)
            why = "the window came out empty (not drawn)"
        if not why:
            blank_copy.unlink(missing_ok=True)
            return True, how, False
        tried.append(f"{how}: {why}")
        log.info("window shot %s: %s", how, why)
    path.unlink(missing_ok=True)
    if blank_copy.exists():
        blank_copy.replace(path)
        return True, "; ".join(tried), True
    return False, "; ".join(tried), False


def _visit_and_capture(window: dict, path: Path, fmt: str) -> tuple[bool, str, bool]:
    """For a window the user named that came out empty or not at all: bring it forward (switching to
    its Space), capture it, and go back to the app that was in front."""
    import AppKit
    import Quartz
    previous = _front_app()
    app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(window["pid"])
    if app is None:
        return False, "the app quit", False
    try:
        import ApplicationServices as AX

        from mint.screen.axkit import attr
        from mint.tools.agentapps import _window as ax_window
        AX.AXUIElementSetAttributeValue(AX.AXUIElementCreateApplication(window["pid"]), "AXFrontmost", True)
        element = ax_window(window["pid"], window["title"]) if window["title"] else None
        if element is not None:
            if attr(element, "AXMinimized"):
                AX.AXUIElementSetAttributeValue(element, "AXMinimized", False)
            AX.AXUIElementPerformAction(element, "AXRaise")
    except Exception as error:
        log.info("raise %s: %s", window["id"], error)
    app.activateWithOptions_(0)
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        shown = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID)
        if any(int(w["kCGWindowNumber"]) == window["id"] for w in shown or []):
            break
        time.sleep(0.1)
    try:
        for wait in (0.8, 1.2):                 # the Space slide, then the page paints
            time.sleep(wait)
            ok, how, blank = _capture_windows(_group(window, _all_windows()), path, fmt)
            if ok and not blank:
                break
    finally:
        if previous is not None and previous.processIdentifier() != window["pid"]:
            previous.activateWithOptions_(0)
    return ok, how + " (after switching to it and back)", blank


def _shoot_window(target: str, title: str, path: Path, fmt: str) -> tuple[str, str, tuple | None]:
    """(error or '', what was captured, its box) for what=window."""
    picked = _pick_window(target, title)
    if "error" in picked:
        return ("FAILED: " + picked["error"] + ". Give the app (target) and/or words from the window or tab title "
                "(title)."), "", None
    if "choices" in picked:
        lines = "; ".join(f"{_window_label(w)}" + ("" if w["on_screen"] else " (another Space)")
                          for w in picked["choices"][:8])
        return (f"AMBIGUOUS: several windows match - {lines}. Ask the user which one, then call again with "
                "target = the app and title = words from that window's title. Nothing was captured."), "", None
    if "tab" not in picked:
        return _shoot_picked(picked, path, fmt, visit=bool(target or title))
    app, window_index, tab_index, active, tab_title = picked["tab"]
    restore = None
    if tab_index != active:
        _set_tab(app, window_index, tab_index)
        restore = (app, window_index, active)
    try:
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            windows = _all_windows()
            hits = [w for w in windows if w["app"] == app and w["title"]
                    and (tab_title.startswith(w["title"]) or w["title"].startswith(tab_title))]
            if hits:
                if restore:
                    time.sleep(0.5)             # the page paints (if its window is showing)
                note = " (its tab was brought to the front for the picture, then put back)" if restore else ""
                return _shoot_picked({"window": hits[0], "group": _group(hits[0], windows), "note": note},
                                     path, fmt, visit=True)
            time.sleep(0.15)
        return f"FAILED: could not find the {app} window showing '{tab_title[:60]}'.", "", None
    finally:
        if restore:
            _set_tab(*restore)


def _shoot_picked(picked: dict, path: Path, fmt: str, visit: bool) -> tuple[str, str, tuple | None]:
    window = picked["window"]
    ok, how, blank = _capture_windows(picked["group"], path, fmt)
    if (not ok or blank) and visit and not window["on_screen"]:
        ok2, how2, blank2 = _visit_and_capture(window, path.with_name("visit-" + path.name), fmt)
        if ok2 and (not blank2 or not ok):
            path.unlink(missing_ok=True)
            path.with_name("visit-" + path.name).replace(path)
            ok, how, blank = ok2, how2, blank2
        else:
            path.with_name("visit-" + path.name).unlink(missing_ok=True)
    if not ok:
        return (f"FAILED: could not capture {_window_label(window)} ({how}). Mint may need Screen Recording "
                "permission (System Settings > Privacy & Security > Screen & System Audio Recording)."), "", None
    where = "" if window["on_screen"] else ", which is in another Space"
    empty = " - it came out empty: the app is not drawing that window right now" if blank else ""
    described = f"the {_window_label(window)} window{where}{picked.get('note', '')}{empty}"
    return "", described, (window["box"] if window["on_screen"] else None)


def _display_of(point) -> int:
    """screencapture's -D number (1-based, CGGetActiveDisplayList order) of the display holding `point`."""
    import Quartz
    err, ids, count = Quartz.CGGetActiveDisplayList(16, None, None)
    for i, display in enumerate(ids[:count] if ids else []):
        r = Quartz.CGDisplayBounds(display)
        if r.origin.x <= point[0] < r.origin.x + r.size.width and r.origin.y <= point[1] < r.origin.y + r.size.height:
            return i + 1
    return 1


def _element_box(target: str):
    """(x, y, w, h, label) of the element `target` names in the front window; with no target, the
    biggest picture. Uses the accessibility tree (web pages included)."""
    from mint.tools.harness import _attr, _frame, _front, _label, _search, _walk_limited
    front, app, window = _front()
    if window is None:
        return None
    from mint.screen.axkit import unlock
    try:
        unlock(front)
    except Exception:
        pass
    win = _frame(window)
    want = (target or "").lower().strip()
    picture_words = {"image", "picture", "photo", "pic", "img", "screenshot", "chart", "graph", "diagram", "figure",
                     "logo", "icon", "thumbnail", "this", "that", "the"}
    generic = not want or set(re.findall(r"[a-z]+", want)) <= picture_words

    def visible(box):
        if not box or box[2] < 24 or box[3] < 24:
            return None
        if not win:
            return box
        x0, y0 = max(box[0], win[0]), max(box[1], win[1])
        x1, y1 = min(box[0] + box[2], win[0] + win[2]), min(box[1] + box[3], win[1] + win[3])
        return (x0, y0, x1 - x0, y1 - y0) if x1 - x0 > 24 and y1 - y0 > 24 else None

    candidates = []
    if generic:
        kinds = {"AXImage"}
        if want and set(re.findall(r"[a-z]+", want)) & {"chart", "graph", "diagram", "figure"}:
            kinds |= {"AXGroup"}
        for node in _walk_limited(window, 6000):
            if _attr(node, "AXRole") in {"AXImage"} or (
                    "AXGroup" in kinds and "chart" in str(_attr(node, "AXRoleDescription") or "").lower()):
                box = visible(_frame(node))
                if box:
                    candidates.append((box[2] * box[3], box, _label(node) or "image"))
        # A web page's <canvas> or <video> counts as a picture too.
        for node in _walk_limited(window, 6000):
            if str(_attr(node, "AXRoleDescription") or "").lower() in {"canvas", "video"}:
                box = visible(_frame(node))
                if box:
                    candidates.append((box[2] * box[3], box, str(_attr(node, "AXRoleDescription"))))
    else:
        hits = _search(window, target, limit=30) or []
        if not hits:
            from mint.tools.harness import _walk_find
            hits = _walk_find(window, target, limit=5000, seconds=2.0)
        for node in hits:
            box = visible(_frame(node))
            if box:
                label = _label(node)
                exact = label.lower().strip() == want
                candidates.append(((2 if exact else 1) * 1e9 + box[2] * box[3], box, label or target))
    if not candidates:
        return None
    _, box, label = max(candidates, key=lambda c: c[0])
    return (*box, label)


def _resize(path: Path, size: str) -> str:
    """Resize the saved picture: 'WxH' exactly (cropping evenly if the shape differs) or 'W' keeping shape."""
    from PIL import Image
    match = re.fullmatch(r"\s*(\d{2,5})\s*(?:[x×*,\s]\s*(\d{2,5}))?\s*(?:px)?\s*", size or "")
    if not match:
        return f" (size '{size}' not understood - use like 1280x720 or 800)"
    w = int(match.group(1))
    h = int(match.group(2)) if match.group(2) else None
    with Image.open(path) as image:
        image.load()
        src_w, src_h = image.size
        if h is None:
            h = max(1, round(src_h * w / src_w))
            out = image.resize((w, h), Image.LANCZOS)
        else:
            scale = max(w / src_w, h / src_h)          # cover, then crop the middle
            big = image.resize((max(w, round(src_w * scale)), max(h, round(src_h * scale))), Image.LANCZOS)
            left, top = (big.width - w) // 2, (big.height - h) // 2
            out = big.crop((left, top, left + w, top + h))
        out.save(path)
    return ""


def screenshot(args: dict) -> str:
    what = str(args.get("what") or "screen").lower()
    target = str(args.get("target") or "").strip()
    size = str(args.get("size") or "").strip()
    fmt = "jpg" if str(args.get("format") or "").lower() in {"jpg", "jpeg"} else "png"
    from mint.core import prefs
    where = str(prefs.get("screenshot_to") or "both")      # "clipboard", "file" or "both"
    copy = args["copy"] if isinstance(args.get("copy"), bool) else where in ("both", "clipboard")
    save = args["save"] if isinstance(args.get("save"), bool) else where in ("both", "file")
    stamp = datetime.datetime.now().strftime("%Y-%m-%d at %H.%M.%S")
    name = str(args.get("name") or "").strip()
    raw = str(args.get("path") or "").strip()
    if not raw and (name.startswith("~") or "/" in name):
        raw, name = name, ""                # "~/MintBench/x.png" given as the name: a path, not a file name
    folder = _save_folder() if save else Path("/tmp")
    if raw:
        given = Path(os.path.expanduser(raw))
        if not given.is_absolute():
            given = _save_folder() / given
        if raw.endswith("/") or given.is_dir() or not given.suffix:
            folder = given
        else:
            folder, name = given.parent, given.name
        if Path(name).suffix.lower() in (".jpg", ".jpeg", ".png") and not args.get("format"):
            fmt = "png" if Path(name).suffix.lower() == ".png" else "jpg"
        from mint.tools.harness import _blocked
        why = _blocked(folder / (name or "x.png"), write=True)
        if why:
            return f"FAILED: {why}"
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            return f"FAILED: cannot make the folder {_short(str(folder))}: {error.strerror or error}"
        save = args["save"] if isinstance(args.get("save"), bool) else True    # a place was asked for
    name = re.sub(r"[/:]", "-", name) if name else f"Mint Screenshot {stamp}"
    if Path(name).suffix.lower() not in ("." + fmt, ".jpeg" if fmt == "jpg" else ".png"):
        name += "." + fmt
    path = folder / name
    number = 2
    while path.exists():                    # "name (2).png", like Finder
        path = folder / f"{Path(name).stem} ({number}){Path(name).suffix}"
        number += 1

    command = ["screencapture", "-x", "-t", fmt]
    described, box = "", None
    if what == "window":
        error, described, box = _shoot_window(target, str(args.get("title") or "").strip(), path, fmt)
        if error:
            return error
        command = []
    elif what == "element":
        found = _element_box(target)
        if found is None:
            return (f"FAILED: could not find {target or 'a picture'} in the front window. Try what=window, or "
                    "what=select to let the user drag a box.")
        x, y, w, h, label = found
        box = (x, y, w, h)
        command += ["-R", f"{x:.0f},{y:.0f},{w:.0f},{h:.0f}"]
        described = f"'{label[:60]}'"
    elif what == "region":
        numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", target)]
        if len(numbers) >= 4:
            box = tuple(numbers[:4])
        else:
            sized = re.fullmatch(r"\s*(\d{2,5})\s*[x×*,\s]\s*(\d{2,5})\s*", size or target)
            if not sized:
                return "FAILED: give the region as target='x,y,width,height', or a size like '800x600'."
            w, h = int(sized.group(1)), int(sized.group(2))
            info = _front_window_info()
            if info:
                cx, cy = info[1][0] + info[1][2] / 2, info[1][1] + info[1][3] / 2
            else:
                import AppKit
                frame = AppKit.NSScreen.mainScreen().frame()
                cx, cy = frame.size.width / 2, frame.size.height / 2
            # A size is in pixels; screen points are half that on a Retina display.
            import AppKit
            scale = AppKit.NSScreen.mainScreen().backingScaleFactor() or 1
            bw, bh = w / scale, h / scale
            screen = AppKit.NSScreen.screens()[0].frame()
            left = min(max(0.0, cx - bw / 2), max(0.0, screen.size.width - bw))
            top = min(max(0.0, cy - bh / 2), max(0.0, screen.size.height - bh))
            box = (left, top, bw, bh)
            if not re.fullmatch(r"\s*\d+\s*", size or "x"):
                size = f"{w}x{h}"
        command += ["-R", ",".join(f"{v:.0f}" for v in box)]
        described = "the region " + "x".join(f"{v:.0f}" for v in box[2:]) + f" at {box[0]:.0f},{box[1]:.0f}"
    elif what == "select":
        command += ["-i"]
        described = "the area you selected"
    else:
        info = _front_window_info()
        display = _display_of((info[1][0] + info[1][2] / 2, info[1][1] + info[1][3] / 2)) if info else 1
        command += ["-D", str(display)]
        described = "the whole screen" if display == 1 else f"display {display}"
    try:
        done = subprocess.run(command + [str(path)], capture_output=True, text=True,
                              timeout=90 if what == "select" else 20, check=False) if command else None
    except subprocess.TimeoutExpired:
        return "FAILED: the screenshot timed out (no area was selected)."
    if not path.exists() or path.stat().st_size == 0:
        if what == "select":
            return "No screenshot: the selection was cancelled."
        detail = (done.stderr or "").strip()[:200] if done is not None else ""
        return (f"FAILED: macOS did not take the screenshot{': ' + detail if detail else ''}. Mint may need Screen "
                "Recording permission (System Settings > Privacy & Security > Screen & System Audio Recording).")
    note = _resize(path, size) if size else ""
    from PIL import Image
    with Image.open(path) as image:
        pixels = f"{image.width}x{image.height}"
    if copy:
        _put_png(_as_png(path), screenshot=str(described)[:40])
    if box:
        try:
            from mint.ui.effects import fx
            fx.highlight(*box, seconds=0.9)
        except Exception:
            pass
    parts = [f"Took a screenshot of {described} ({pixels} pixels){note}."]
    if save:
        parts.append(f"Saved as {_short(str(path))}.")
    else:
        path.unlink(missing_ok=True)
    if copy:
        parts.append(f"It is on the clipboard, ready to paste (screenshot {_screenshot_count['n']} in the history).")
    return " ".join(parts)


HANDLERS = {"screenshot": screenshot, "clipboard": clipboard}
