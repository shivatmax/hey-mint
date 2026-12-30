# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint apps that are added when wanted: what there is, putting one on this Mac, taking it off, its settings.

An app is a small program of its own (mint-apps/<id> in the repository: app.json and Swift sources; mint-apps/README.md is
the guide for making one). GitHub builds the reviewed ones, signs them with the certificate Mint's releases have, and
publishes them with a list (index.json) on the release named mint-apps. Nothing else can be installed: not from a link, not
from a folder. Settings ▸ Mint apps shows the list; Install downloads one app, compares its sha256 with the list and its
signature with Mint's own, and puts it in Mint's folder. Mint Lite starts it and keeps it running (app/lite_apps.py).

New versions of the ones that are here go in by themselves, as Mint's own do and from the same loop (app/updater.py ▸
keep_up): the list is asked for twice a day, and an app is replaced only while nobody is at the Mac and it isn't at work.
Settings ▸ Mint apps ▸ "Update apps automatically" is for all of them; each one's page has a switch of its own.

What is chosen (on or off, its options, its shortcuts) is one setting, "mint_apps": {id: {"on", "version", "auto", "set": {key:
value}}}: only what differs from the app's own defaults. Nothing here imports AppKit.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import threading
import time
import zipfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from mint.core import config, prefs

log = logging.getLogger("mint.tools.mint_apps")

API = 1                                      # what Mint and an app say to each other (mint-apps/README.md)
RELEASE = "https://github.com/shivatmax/hey-mint/releases/download/mint-apps/"
SIGNED_AS = "io.github.shivatmax.heymint.app."           # + the app's id
NEEDS = {"accessibility": "Move, close and bring forward your windows", "screen": "Take pictures of your windows",
         "calendar": "Show your events and birthdays",
         "camera": "Use the camera. macOS asks for it in this app's own name, once"}
KINDS = {"windows": "Windows & desktop", "files": "Files & clipboard", "voice": "Voice & calls", "pictures": "Pictures & video",
         "sound": "Sound & music", "write": "Writing & text", "focus": "Focus & time", "mac": "Mac controls",
         "dev": "For developers", "fun": "Just for fun"}     # what an app is for: the categories, in this order (one without an app doesn't show)
FILE_KINDS = {                               # "files": the kinds of file that have a word; others are said by their ending (".mkv")
    "video": ("mp4", "mov", "m4v"), "picture": ("png", "jpg", "jpeg", "heic", "heif", "tif", "tiff", "gif", "webp", "bmp", "avif"),
    "sound": ("mp3", "m4a", "wav", "aif", "aiff", "aac", "caf", "flac"),
    "archive": ("zip", "7z", "rar", "tar", "tgz", "tbz", "tbz2", "txz", "gz", "bz2", "xz", "lzma", "cab", "lha", "lzh"),
    "folder": (), "any": ()}
FILES_MOST = 500                             # files an app is given at once
FEATURED_MOST = 12                           # apps in the list's "featured"
NEW_DAYS = 45                                # an app that came to the list this lately is new
ONCE_USED = ("calendar",)                    # only parts of an app need it: asked for when the app says it misses it
LOOK_AGAIN = 20.0                            # s; after a try that failed
ITS_OWN = ("camera",)                        # the app has this permission itself, not Mint: the app says when it misses it
LOOK_EVERY = 60.0                            # s; the list is asked for again when the page opens, at most this often
AUTO = "mint_apps_auto_update"               # the setting: new versions go in by themselves
KEEP_UP_EVERY = 12 * 3600.0                  # s; how old the list may be, for that
KEEP_UP_AGAIN = (3600.0, 4 * 3600.0, KEEP_UP_EVERY)      # s; after one time that failed, two, more
MAX_ZIP, MAX_DISK = 60_000_000, 200_000_000
OWN_PAGES = {"windows", "switches", "files", "speech", "clipboard", "meetings", "dictation"}
_ID = re.compile(r"[a-z][a-z0-9]{1,23}")
_KEY = re.compile(r"[a-z][a-z0-9_]{0,31}")
_VERSION = re.compile(r"\d{1,4}\.\d{1,4}(\.\d{1,4})?")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_ENDING = re.compile(r"(\.[a-z0-9]{1,12}){1,2}")
_PART = re.compile(r"\.\d{3}\Z")
_BUNDLE = re.compile(r"[A-Za-z0-9._-]{1,155}")
APPS_MOST = 200                              # apps in one list

errors: dict[str, str] = {}                  # id -> why the last try failed, in plain words
working: dict[str, str] = {}                 # id -> what is being done to it now ("Installing…")
_going: set[str] = set()                     # being removed: not counted any more, though its folder is still there
_lock = threading.RLock()                    # the setting: read, change, write
_folder_locks: dict[str, threading.Lock] = {}
_looked = [-1e9]                             # when the list was last asked for
_failed = [-1e9]                             # when it last didn't come
_again_at: dict[str, tuple] = {}             # keep_up: {id ("" = the list): (what failed, how often, not before)}
_swept = [False]                             # keep_up has looked for leftovers
_index_seen: dict = {}                       # the list as read from its file: {"at": mtime, "apps": {...}}


class Refused(RuntimeError):
    """str() is the reason in plain words."""


class NotNow(Refused):
    """Nobody asked for it, and somebody is back at the Mac: nothing failed, it goes in another time."""


@dataclass(frozen=True)
class Row:
    """One option on the app's page."""
    key: str
    kind: str                                # switch | choice | shortcut | button | apps
    title: str
    default: object
    hint: str = ""
    options: tuple = ()                      # choice: ((value, what it says), ...)
    command: str = ""                        # shortcut: the command its keys give; button: what a click gives
    label: str = ""                          # button: the word on it


@dataclass(frozen=True)
class Part:
    """A button or a switch on the app's widget."""
    key: str                                 # the command, or the switch's row
    title: str
    symbol: str
    switch: bool = False


@dataclass(frozen=True)
class Files:
    """Files the app takes when they are dragged to the notch: one tile there."""
    key: str                                 # comes back in its open(files, as: key)
    title: str
    types: tuple                             # of FILE_KINDS, or endings such as ".mkv"
    symbol: str = ""                         # "" = the app's own
    most: int = 100


@dataclass(frozen=True)
class App:
    id: str
    name: str
    version: str
    about: str                               # one line, on its tile
    symbol: str
    tint: tuple
    author: str
    text: str = ""                           # a few sentences, on its page
    privacy: str = ""
    credits: str = ""
    features: tuple = ()
    needs: tuple = ()
    sections: tuple = ()                     # ((title, note, (Row, ...)), ...)
    commands: tuple = ()                     # ((key, title), ...)
    widget: tuple = ()                       # what is on its widget in the notch: (Part, ...)
    run: str = ""
    mint: str = "0"                          # the oldest Mint it works with
    macos: str = "14.2"
    api: int = API
    folder: Path | None = None               # where it is on this Mac
    file: str = ""                           # in the list: the download
    sha256: str = ""
    size: int = 0
    words: str = field(default="", compare=False)
    kind: str = ""                           # one of KINDS ("" = it doesn't say, or one that a newer Mint knows)
    takes: tuple = ()                        # ((command, the words it takes by voice), ...)
    voice: bool = False                      # it is told how loud Mint speaks, and may change it
    mac_app: str | None = None               # what its icon in Applications opens: a command, "settings" (its page), "" = it has none, None = it doesn't say
    added: str = ""                          # in the list: the day it came there, 2026-12-30
    files: tuple = ()                        # what it takes from the notch: (Files, ...); the first that fits is offered

    @property
    def rows(self) -> tuple:
        return tuple(row for _, _, rows in self.sections for row in rows)

    @property
    def program(self) -> Path | None:
        return self.folder / "Contents" / "MacOS" / self.run if self.folder else None


# --- what an app says about itself ------------------------------------------------------------------------------------------

def _text(data: dict, key: str, most: int, need: bool = True) -> str:
    value = data.get(key, "")
    if not isinstance(value, str) or (need and not value.strip()) or len(value) > most:
        raise ValueError(f"{key} must be text of at most {most} characters")
    if any(ord(c) < 32 for c in value):
        raise ValueError(f"{key} must be one line")
    return value.strip()


def _list(data: dict, key: str, most: int) -> list:
    value = data.get(key) or []
    if not isinstance(value, list) or len(value) > most:
        raise ValueError(f"{key} must be a list of at most {most}")
    return value


def _row(data, commands) -> Row:
    if not isinstance(data, dict):
        raise ValueError("a row of settings must be an object")
    key, kind = data.get("key"), data.get("type")
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        raise ValueError(f"settings key {key!r}: small letters, digits and _")
    title, hint, default = _text(data, "title", 60), _text(data, "hint", 200, need=False), data.get("default")
    if kind == "switch":
        if not isinstance(default, bool):
            raise ValueError(f"{key}: a switch's default is true or false")
        return Row(key, kind, title, default, hint)
    if kind == "choice":
        options = tuple((str(o[0]), str(o[1])) for o in _list(data, "options", 12) if isinstance(o, list) and len(o) == 2)
        if len(options) < 2 or default not in [value for value, _ in options]:
            raise ValueError(f"{key}: a choice needs two options or more, [value, words] each, and one of them as its default")
        return Row(key, kind, title, default, hint, options)
    if kind == "shortcut":
        from mint.core import hotkeys
        if data.get("command") not in commands:
            raise ValueError(f"{key}: a shortcut names one of the app's commands")
        if default != "" and (not isinstance(default, str) or not hotkeys.parse(default) or "+" not in default):
            raise ValueError(f"{key}: the default is keys such as option+tab, or nothing")
        return Row(key, kind, title, default, hint, command=data["command"])
    if kind == "button":
        if data.get("command") not in commands:
            raise ValueError(f"{key}: a button names one of the app's commands")
        return Row(key, kind, title, None, hint, command=data["command"], label=_text(data, "label", 16))
    if kind == "apps":
        default = _list(data, "default", APPS_MOST)
        if not all(isinstance(b, str) and _BUNDLE.fullmatch(b) for b in default):
            raise ValueError(f"{key}: apps are bundle identifiers, such as com.apple.TextEdit")
        return Row(key, kind, title, tuple(dict.fromkeys(default)), hint)
    raise ValueError(f"{key}: type is switch, choice, shortcut, button or apps")


def _part_of_widget(item, commands, switches) -> Part:
    if not isinstance(item, dict) or ("command" in item) == ("switch" in item):
        raise ValueError("widget: each names a command or a switch")
    switch = "switch" in item
    key = item["switch" if switch else "command"]
    if key not in (switches if switch else commands):
        raise ValueError(f"widget: there is no {'switch' if switch else 'command'} {key!r}")
    return Part(key, _text(item, "title", 14), _text(item, "symbol", 60), switch)


def _files(item) -> Files:
    if not isinstance(item, dict) or not isinstance(item.get("key"), str) or not _KEY.fullmatch(item["key"]):
        raise ValueError("files: each has a key, a title and types")
    types = tuple(_list(item, "types", 40))
    if not types or not all(isinstance(t, str) and (t in FILE_KINDS or _ENDING.fullmatch(t)) for t in types):
        raise ValueError(f"files: types are {', '.join(FILE_KINDS)}, or endings such as .mkv (small letters)")
    most = item.get("most", 100)
    if type(most) is not int or not 1 <= most <= FILES_MOST:
        raise ValueError(f"files: most is a number from 1 to {FILES_MOST}")
    return Files(item["key"], _text(item, "title", 14), types, _text(item, "symbol", 60, need=False), most)


def _mac_app(data: dict, commands: list) -> str | None:
    if "mac_app" not in data:
        return None
    value = data["mac_app"]
    if value is False:
        return ""
    if not isinstance(value, str) or value not in (*commands, "settings"):
        raise ValueError('mac_app: one of its commands (without words to say), "settings" for its page, or false')
    return value


def parse(data, folder: Path | None = None) -> App:
    """app.json (or its copy in the list) as an App. ValueError says what is wrong with it."""
    if not isinstance(data, dict):
        raise ValueError("app.json must be an object")
    ident = data.get("id")
    if not isinstance(ident, str) or not _ID.fullmatch(ident) or ident in OWN_PAGES:
        raise ValueError("id: 2 to 24 small letters and digits, not the name of one of Mint's own apps")
    version, mint, macos = data.get("version"), data.get("mint", "0.0"), data.get("macos", "14.2")
    for name, value in (("version", version), ("mint", mint), ("macos", macos)):
        if not isinstance(value, str) or not _VERSION.fullmatch(value):
            raise ValueError(f"{name}: a version such as 1.0.0")
    api = data.get("api")
    if not isinstance(api, int) or isinstance(api, bool) or api < 1:
        raise ValueError("api: 1")
    tint = data.get("tint")
    if not isinstance(tint, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", tint):
        raise ValueError("tint: a colour such as #19B88C")
    needs = tuple(_list(data, "needs", len(NEEDS)))
    if any(not isinstance(kind, str) or kind not in NEEDS for kind in needs):
        raise ValueError(f"needs: only {', '.join(NEEDS)}")
    run = data.get("run")
    if not isinstance(run, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{1,31}", run):
        raise ValueError("run: the program's name, letters and digits")
    commands, takes = [], []
    for item in _list(data, "commands", 20):
        if not isinstance(item, dict) or not isinstance(item.get("key"), str) or not _KEY.fullmatch(item["key"]):
            raise ValueError("commands: each has a key and a title")
        commands.append((item["key"], _text(item, "title", 60)))
        if "takes" in item:
            takes.append((item["key"], _text(item, "takes", 120)))
    names = [key for key, _ in commands]
    sections = []
    for part in _list(data, "settings", 12):
        if not isinstance(part, dict):
            raise ValueError("settings: a list of sections, each with a title and rows")
        sections.append((_text(part, "title", 40), _text(part, "note", 240, need=False),
                         tuple(_row(row, names) for row in _list(part, "rows", 20))))
    keys = [row.key for _, _, rows in sections for row in rows]
    if len(set(keys)) != len(keys) or len(set(names)) != len(names):
        raise ValueError("two settings or two commands have the same key")
    switches = [row.key for _, _, rows in sections for row in rows if row.kind == "switch"]
    widget = tuple(_part_of_widget(item, names, switches) for item in _list(data, "widget", 8))
    if len({(part.key, part.switch) for part in widget}) != len(widget):
        raise ValueError("widget: the same thing twice")
    files = tuple(map(_files, _list(data, "files", 6)))
    if len({one.key for one in files}) != len(files):
        raise ValueError("files: the same key twice")
    features = tuple(str(line)[:120] for line in _list(data, "features", 12))
    size, sha256, file = data.get("size", 0), data.get("sha256", ""), data.get("file", "")
    return App(ident, _text(data, "name", 24), version, _text(data, "about", 48), _text(data, "symbol", 60),
               tuple(int(tint[n:n + 2], 16) / 255 for n in (1, 3, 5)), _text(data, "author", 60),
               _text(data, "text", 600, need=False), _text(data, "privacy", 240, need=False),
               _text(data, "credits", 240, need=False), features, needs, tuple(sections), tuple(commands), widget, run, mint, macos,
               api, folder, file if isinstance(file, str) else "", sha256 if isinstance(sha256, str) else "",
               size if isinstance(size, int) and not isinstance(size, bool) else 0,
               _text(data, "words", 240, need=False), data["kind"] if data.get("kind") in tuple(KINDS) else "",
               tuple(takes), data.get("voice") is True, _mac_app(data, [key for key in names if key not in dict(takes)]),
               day if isinstance(day := data.get("added"), str) and _DAY.fullmatch(day) else "", files)


def _maker_tries(app: App) -> bool:
    """Its maker's own build (scripts/mint_apps.py try)."""
    return app.folder is not None and _chosen().get(app.id, {}).get("trying") is True


def why_not(app: App) -> str:
    """Why it can't run here ("" = it can)."""
    from mint import __version__
    from mint.app.updater import parse_version
    trying = _maker_tries(app)
    if app.api > API or (parse_version(app.mint) > parse_version(__version__) and not trying):
        return "Update Mint first"
    if parse_version(app.macos) > parse_version(platform.mac_ver()[0] or "99"):
        return f"Needs macOS {app.macos}"
    return ""


# --- what is on this Mac ----------------------------------------------------------------------------------------------------

def folder() -> Path:
    base = os.environ.get("MINT_APPS_DIR")
    return Path(base) if base else config.PROJECT_ROOT / "installed-apps"


def _read(place: Path) -> App | None:
    """The app in installed-apps/<id>, or None if there is none (or a damaged one)."""
    for manifest in sorted(place.glob("*.app/Contents/Resources/app.json")):
        try:
            app = parse(json.loads(manifest.read_text(encoding="utf-8")), manifest.parents[2])
            if app.id == place.name and app.program.is_file():
                return app
        except (OSError, ValueError) as error:
            log.warning("the app in %s can't be read: %s", place, error)
    return None


def installed() -> dict[str, App]:
    try:
        places = sorted(p for p in folder().iterdir() if _ID.fullmatch(p.name) and p.is_dir())
    except OSError:
        return {}
    return {app.id: app for app in (_read(place) for place in places if place.name not in _going) if app is not None}


def get(ident: str) -> App | None:
    return _read(folder() / ident) if isinstance(ident, str) and _ID.fullmatch(ident) else None


def _fits(path: str, types: tuple) -> bool:
    if "any" in types:
        return True
    name = os.path.basename(path).lower()
    end = os.path.splitext(name)[1]
    first = _PART.sub(".001", name)                       # (".7z.001" is said for every part: .7z.002, .7z.003 …)
    if any(kind.startswith(".") and (name.endswith(kind) or first.endswith(kind)) and name != kind for kind in types):
        return True
    if any(end[1:] in FILE_KINDS.get(kind, ()) for kind in types):
        return not os.path.isdir(path)
    return "folder" in types and end != ".app" and os.path.isdir(path)


def takes_files(app: App, paths: list[str]) -> Files | None:
    """What the app offers for all of these files together; None: nothing. Looks at their names only."""
    return next((one for one in app.files if 0 < len(paths) <= one.most and all(_fits(path, one.types) for path in paths)), None)


# --- the list of what there is ------------------------------------------------------------------------------------------------

def _index_file() -> Path:
    return folder() / "index.json"


def _meant_for_later(item) -> App | None:
    """An app for a newer Mint may say things this one can't read. It still shows, with "Update Mint first" (why_not)."""
    from mint import __version__
    from mint.app.updater import newer
    if not isinstance(item, dict) or not newer(str(item.get("mint")), __version__):
        return None
    try:
        return parse(item)
    except ValueError:
        return parse({key: value for key, value in item.items() if key not in ("needs", "settings", "mac_app", "files")})


def _parse_index(raw: bytes) -> dict[str, App]:
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("apps"), list):
        raise ValueError("not a list of apps")
    apps = {}
    for item in data["apps"][:200]:
        try:
            app = _meant_for_later(item) or parse(item)
            if not (re.fullmatch(r"[0-9a-f]{64}", app.sha256) and 0 < app.size <= MAX_ZIP
                    and re.fullmatch(r"[A-Za-z0-9._-]+\.zip", app.file)):
                raise ValueError("no download")
            apps[app.id] = app
        except ValueError as error:              # (one for a newer Mint: the others still show)
            log.info("an app in the list was left out: %s", error)
    return apps


def _parse_featured(raw: bytes) -> tuple:
    """The ids the list puts first (Mint's own may be among them). A list that says something else has none."""
    ids = json.loads(raw).get("featured")
    return tuple(dict.fromkeys(i for i in ids if isinstance(i, str) and _ID.fullmatch(i)))[:FEATURED_MOST] if isinstance(ids, list) else ()


def _last_list() -> dict:
    """The list as last fetched (from its file: no network): {"apps", "featured"}."""
    try:
        path = _index_file()
        at = path.stat().st_mtime_ns
        if _index_seen.get("at") != (str(path), at):
            raw = path.read_bytes()
            _index_seen.update(apps=_parse_index(raw), featured=_parse_featured(raw), at=(str(path), at))
        return _index_seen
    except (OSError, ValueError):
        return {"apps": {}, "featured": ()}


def catalogue() -> dict[str, App]:
    return dict(_last_list()["apps"])


def featured() -> tuple:
    """Ids, the first one first."""
    return _last_list()["featured"]


def is_new(app: App, today: date | None = None) -> bool:
    try:
        return ((today or date.today()) - date.fromisoformat(app.added)).days < NEW_DAYS
    except ValueError:                           # (it doesn't say)
        return False


def look(every: float = LOOK_EVERY) -> bool:
    """Ask for the list if it wasn't lately (a thread's work: it waits for the network). -> it is different now."""
    if time.monotonic() - _looked[0] < every or time.monotonic() - _failed[0] < min(every, LOOK_AGAIN):
        return False
    _looked[0] = time.monotonic()
    from mint.app import updater
    try:
        raw = updater._get(RELEASE + "index.json")
        fresh = _parse_index(raw), _parse_featured(raw)
    except Exception as error:                   # offline, or nothing published yet: the list of last time stands
        log.info("the list of Mint apps: %s", error)
        _looked[0], _failed[0] = -1e9, time.monotonic()
        return False
    before = catalogue(), featured()
    path = _index_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".index.{os.getpid()}.{threading.get_ident()}")
    part.write_bytes(raw)
    os.replace(part, path)
    return fresh != before


def kind_of(ident: str) -> str:
    """Its category. The list knows it for one that was installed before apps said it, and may move the version that is here to another."""
    here, listed = get(ident), catalogue().get(ident)
    return category(here, listed) if here is not None else listed.kind if listed is not None else ""


def category(here: App, listed: App | None) -> str:
    """Of the one on this Mac. (A category this Mint doesn't know is "" in the list: that says nothing.)"""
    if listed is not None and listed.kind and (not here.kind or listed.version == here.version and not _maker_tries(here)):
        return listed.kind
    return here.kind


def mac_app(app: App) -> str:
    """What its icon in Applications opens (tools/mac_apps.py), "" = it has none. The list knows it for one that was installed before
    apps said it, and may say it anew for the version that is here."""
    says, listed = app.mac_app, catalogue().get(app.id)
    if listed is not None and listed.mac_app is not None and (says is None or listed.version == app.version and not _maker_tries(app)):
        says = listed.mac_app
    if not says:
        return ""
    return says if says in dict(app.commands) else "settings"


def no_answer() -> bool:
    """The last try to get the list failed (and none is on its way)."""
    return _failed[0] > _looked[0]


def more() -> list[App]:
    """In the list and not on this Mac."""
    have = installed()
    return [app for ident, app in sorted(catalogue().items(), key=lambda item: item[1].name) if ident not in have]


def update_for(app: App) -> App | None:
    from mint.app.updater import newer
    fresh = catalogue().get(app.id)
    return fresh if fresh is not None and newer(fresh.version, app.version) and not why_not(fresh) else None


# --- keeping them up to date ----------------------------------------------------------------------------------------------------

def auto(ident: str = "") -> bool:
    """Do new versions go in by themselves? (`ident`: of this one)"""
    return prefs.get(AUTO) is not False and (not ident or _chosen().get(ident, {}).get("auto") is not False)


def set_auto(ident: str, on: bool) -> None:
    _change(ident, auto=bool(on))


def _wait(key: str, what: str) -> bool:
    """It failed lately, with the same thing: not yet."""
    failed, _times, until = _again_at.get(key, ("", 0, 0.0))
    return failed == what and time.monotonic() < until


def _failed_now(key: str, what: str) -> None:
    failed, times, _until = _again_at.get(key, ("", 0, 0.0))
    times = times + 1 if failed == what else 1
    _again_at[key] = (what, times, time.monotonic() + KEEP_UP_AGAIN[min(times, len(KEEP_UP_AGAIN)) - 1])


def _list_is_old() -> bool:
    try:
        return not 0 <= time.time() - _index_file().stat().st_mtime < KEEP_UP_EVERY       # (every fetch writes it)
    except OSError:
        return True


def _at_work(ident: str) -> bool:
    """Has it started a program of its own that still runs (packing a big file)? Then a new version waits. When Mint
    Lite can't say, it waits too; no Mint Lite, no app that runs."""
    from mint.app import lite_client
    lite = lite_client.request("mint_apps", 2.0)
    if not lite.get("ok"):
        return lite_client.read_owner() is not None
    pid = ((lite.get("apps") or {}).get(ident) or {}).get("pid")
    if not pid:
        return False
    try:
        return subprocess.run(["pgrep", "-P", str(int(pid))], capture_output=True, timeout=10,
                              stdin=subprocess.DEVNULL).returncode != 1
    except (OSError, subprocess.SubprocessError):
        return True


LEFT = 3600.0                                    # s: nothing is unpacked and checked for that long


def _old(place: Path) -> bool:
    try:
        return abs(time.time() - place.stat().st_mtime) > LEFT
    except OSError:
        return False


def keep_up(away) -> list[str]:
    """New versions, by themselves: called once a minute by the thread that updates Mint (app/updater.py). `away()`: nobody is at
    the Mac and nothing is recorded. -> what was updated. One that wants a permission the version here doesn't is left for the
    Update button."""
    if not _swept[0]:                            # what a Mint that ended in the middle left (only this thread writes there)
        _swept[0] = True
        for left in folder().glob(".*-next"):
            if _old(left):                       # (a new one: Settings in another process is installing it right now)
                shutil.rmtree(left, ignore_errors=True)
    if not prefs.get("mint_apps") or not auto():
        return []
    here = {ident: app for ident, app in installed().items() if ident in _chosen() and auto(ident)}      # (not a half-removed one)
    if not here:
        return []
    if _list_is_old() and not _wait("", "list"):
        try:
            look(0.0)
        except OSError as error:                 # it came and couldn't be kept (a full disk)
            log.info("the list of Mint apps: %s", error)
        _failed_now("", "list") if _list_is_old() else _again_at.pop("", None)
    done = []
    for ident, app in here.items():
        fresh = update_for(app)
        if fresh is None or ident in working or set(fresh.needs) - set(app.needs) or _wait(ident, fresh.sha256):
            continue

        def still(ident=ident) -> bool:          # (asked again when the download is here: that takes a while)
            prefs.check_file()                   # (removed or switched off in another process meanwhile)
            return ident in _chosen() and ident not in _going and auto(ident) and away() and not (is_on(ident) and _at_work(ident))
        if not still():
            continue
        try:
            _update(ident, fresh, still)
            _again_at.pop(ident, None)
            done.append(ident)
        except NotNow:
            pass
        except Refused as error:
            log.info("%s %s didn't go in by itself: %s", ident, fresh.version, error)
            _failed_now(ident, fresh.sha256)
            if ident in _going or ident not in _chosen():
                errors.pop(ident, None)          # removed meanwhile: it isn't one that couldn't be installed
    return done


# --- what the user chose -------------------------------------------------------------------------------------------------------

def _clean(value) -> dict:
    return {k: dict(v) for k, v in value.items() if isinstance(v, dict)} if isinstance(value, dict) else {}


def _chosen() -> dict:
    return _clean(prefs.get("mint_apps"))


def _change(ident: str, **changes) -> None:
    def changed(value) -> dict:
        every = _clean(value)
        return {**every, ident: {**every.get(ident, {}), **changes}}
    with _lock:
        prefs.update("mint_apps", changed)


def is_on(ident: str) -> bool:
    return _chosen().get(ident, {}).get("on") is True


def turn(ident: str, on: bool) -> None:
    _change(ident, on=bool(on))


def value(app: App, key: str):
    """An option as chosen, or its default (also when what is stored is no longer possible)."""
    row = next(row for row in app.rows if row.key == key)
    chosen = _chosen().get(app.id, {}).get("set")
    have = chosen.get(key, row.default) if isinstance(chosen, dict) else row.default
    if row.kind == "switch":
        return have if isinstance(have, bool) else row.default
    if row.kind == "choice":
        return have if have in [v for v, _ in row.options] else row.default
    if row.kind == "apps":
        have = have if isinstance(have, (list, tuple)) else row.default
        return list(dict.fromkeys(b for b in have if isinstance(b, str) and _BUNDLE.fullmatch(b)))[:APPS_MOST]
    return have if isinstance(have, str) else row.default


def _is_default(row: Row, new) -> bool:
    if row.kind == "apps":                       # (in any order)
        return isinstance(new, (list, tuple)) and len(new) == len(row.default) and all(b in new for b in row.default)
    return new == row.default


def set_value(app: App, key: str, new) -> None:
    from mint.core import hotkeys
    row = next(row for row in app.rows if row.key == key)
    with _lock:
        chosen = _chosen().get(app.id, {}).get("set")
        chosen = dict(chosen) if isinstance(chosen, dict) else {}
        if row.kind == "shortcut" and new:       # a shortcut has one job
            for other in app.rows:
                if other.kind == "shortcut" and other.key != key and hotkeys.parse(value(app, other.key)) == hotkeys.parse(new):
                    chosen[other.key] = ""
        chosen[key] = new
        _change(app.id, set={k: v for k, v in chosen.items() if any(r.key == k and not _is_default(r, v) for r in app.rows)})


def values(app: App) -> dict:
    """What the app is told: its switches, choices and lists of apps."""
    return {row.key: value(app, row.key) for row in app.rows if row.kind not in ("shortcut", "button")}


def shortcuts(app: App) -> dict[str, tuple[str, str]]:
    """{option: (command, keys)} of the shortcuts that are set."""
    return {row.key: (row.command, value(app, row.key)) for row in app.rows if row.kind == "shortcut" and value(app, row.key)}


# --- putting one on this Mac, and taking it off ---------------------------------------------------------------------------------

def _one_at_a_time(ident: str) -> threading.Lock:
    with _lock:
        return _folder_locks.setdefault(ident, threading.Lock())


def _unpack(archive: Path, into: Path) -> Path:
    """The .app of the download. Nothing may land outside `into`, and it can't be a disk filler."""
    with zipfile.ZipFile(archive) as pack:
        names = pack.namelist()
        tops = {name.split("/", 1)[0] for name in names}
        if len(tops) != 1 or not next(iter(tops)).endswith(".app") or \
                any(name.startswith("/") or ".." in name.split("/") or "\\" in name for name in names):
            raise Refused("the download isn't a Mint app")
        if sum(item.file_size for item in pack.infolist()) > MAX_DISK or \
                any((item.external_attr >> 16) & 0o170000 == 0o120000 for item in pack.infolist()):
            raise Refused("the download isn't a Mint app")
    done = subprocess.run(["ditto", "-x", "-k", "--noqtn", str(archive), str(into)], capture_output=True, timeout=120,
                          stdin=subprocess.DEVNULL)
    if done.returncode:
        raise Refused("the download couldn't be unpacked")
    return into / next(iter(tops))


def check(bundle: Path, wanted: App) -> App:
    """It is the app the list promised, whole, and signed by who signed this Mint. -> as an App; Refused otherwise."""
    from mint.app import updater
    sealed = subprocess.run(["codesign", "--verify", "--deep", "--strict", str(bundle)], capture_output=True, text=True,
                            timeout=120, stdin=subprocess.DEVNULL)
    if sealed.returncode:
        raise Refused("its signature is broken")
    try:
        app = parse(json.loads((bundle / "Contents" / "Resources" / "app.json").read_text(encoding="utf-8")), bundle)
    except (OSError, ValueError):
        raise Refused("it doesn't say what it is") from None
    if (app.id, app.version) != (wanted.id, wanted.version) or not app.program.is_file():
        raise Refused("it isn't the app that was asked for")
    if set(app.needs) - set(wanted.needs):
        raise Refused("it wants more permissions than the list says")
    mine = updater.running_app()
    mine = updater.signer(mine) if mine is not None else {"adhoc": True}
    if mine["adhoc"] and not mine.get("known", True):
        raise Refused("Mint's own signature can't be read just now")
    if not mine["adhoc"]:                        # (a Mint built by its user has no certificate to compare with)
        theirs = updater.signer(bundle)
        if theirs["adhoc"] or not theirs["leaf"] or theirs["leaf"] != mine["leaf"]:
            raise Refused("it isn't signed by who signed Mint")
        if updater._info(bundle).get("CFBundleIdentifier") != SIGNED_AS + app.id:
            raise Refused("it isn't the app that was asked for")
    return app


def put(bundle: Path, app: App) -> App:
    """Move a checked .app into its place (the old one goes; its data stays). -> the app as installed."""
    from mint.app import updater
    place = folder() / app.id
    place.mkdir(parents=True, exist_ok=True)
    old, there = place / ".old", list(place.glob("*.app"))
    shutil.rmtree(old, ignore_errors=True)
    if there == [place / bundle.name] and not updater.exchange(bundle, there[0]):
        shutil.rmtree(bundle, ignore_errors=True)        # (one step: Mint ending in the middle leaves one of the two)
    else:
        old.mkdir()
        for before in there:
            os.rename(before, old / before.name)
        try:
            os.rename(bundle, place / bundle.name)
        except OSError:
            for before in old.iterdir():
                os.rename(before, place / before.name)
            raise
        shutil.rmtree(old, ignore_errors=True)
    done = _read(place)
    if done is None:
        raise Refused("it couldn't be put in Mint's folder")
    return done


def _bring(app: App, work: Path) -> Path:
    """The .app of one of the list, downloaded into `work` and checked."""
    from mint.core import extras
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    item = extras.Download(f"mint-app-{work.name}", app.name, (RELEASE + app.file,), app.sha256, app.size, str(work / app.file))
    try:
        extras.fetch(item)
    except extras.Unavailable as error:
        extras.errors.pop(item.name, None)
        raise Refused("there isn't enough free disk space" if "disk space" in str(error)
                      else "the download didn't work. Is the Mac online?") from error
    return check(_unpack(item.path, work / "app"), app).folder


@contextlib.contextmanager
def _trying(ident: str, work: Path):
    """What goes wrong is kept for its page; nothing is left over."""
    try:
        yield
        errors.pop(ident, None)
    except NotNow:
        raise
    except Refused as error:
        errors[ident] = str(error)
        raise
    except (OSError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
        log.warning("installing %s", ident, exc_info=True)
        errors[ident] = "something went wrong; try again"
        raise Refused(errors[ident]) from error
    finally:
        shutil.rmtree(work, ignore_errors=True)


def install(ident: str) -> App:
    """Download, check and switch on (or update) one app of the list. A thread's work. Refused says why not."""
    from mint.app import updater
    was_here = get(ident)
    with _one_at_a_time(ident):
        app, have = catalogue().get(ident), get(ident)
        if have is not None and was_here is not None and have.version != was_here.version:
            return have                          # Update was pressed while it went in by itself: that was it
        if have is not None and (app is None or why_not(app) or not updater.newer(app.version, have.version)):
            if why_not(have):
                raise Refused(why_not(have))
            turn(ident, True)                    # nothing newer that works here: the one that is here will do
            return have
        if app is None:
            raise Refused("there is no such app")
        if why_not(app):
            raise Refused(why_not(app))
        working[ident] = "Updating…" if have else "Installing…"
        work = folder() / f".{ident}-new"
        try:
            with _trying(ident, work):
                done = put(_bring(app, work), app)
                _change(ident, version=done.version, trying=False,
                        on=_chosen().get(ident, {}).get("on", True) if have else True)
            log.info("installed %s %s", ident, done.version)
            return done
        finally:
            working.pop(ident, None)


def _update(ident: str, fresh: App, still) -> None:
    """Nobody asked for this one (keep_up): it only replaces what is there, and leaves it on or off. While it downloads the app
    can be updated, removed or switched like any time; what is so when the download is here counts. NotNow, Refused."""
    from mint.app import updater
    work = folder() / f".{ident}-next"
    with _trying(ident, work):
        ready = _bring(fresh, work)
        with _one_at_a_time(ident):
            have = get(ident)
            if have is None or why_not(fresh) or set(fresh.needs) - set(have.needs) or not updater.newer(fresh.version, have.version):
                raise NotNow("there is nothing to update")
            if not still():
                raise NotNow("somebody is at the Mac")
            working[ident] = "Updating…"
            try:
                done = put(ready, fresh)
                _change(ident, version=done.version, trying=False)
            finally:
                working.pop(ident, None)
    log.info("%s is %s now, by itself", ident, done.version)


def remove(ident: str) -> None:
    """Off this Mac, with its settings and its data. (Mint Lite stops the program when the setting goes.)"""
    if not _ID.fullmatch(ident or ""):
        return
    _going.add(ident)                            # (first: it is gone from the page at once, and a new version stops coming)
    try:
        with _one_at_a_time(ident):
            _remove(ident)
    finally:
        _going.discard(ident)


def going(ident: str) -> bool:
    """Is it being removed now?"""
    return ident in _going


def _remove(ident: str) -> None:
    with _lock:
        prefs.update("mint_apps", lambda value: {k: v for k, v in _clean(value).items() if k != ident})
    errors.pop(ident, None)
    from mint.app import lite_client
    from mint.tools import mac_apps
    here = get(ident)
    known = here or catalogue().get(ident)       # (a damaged one can't say its name)
    mac_apps.forget(ident, known.name if known is not None else f"Mint {ident.title()}")
    for _ in range(35):                      # its program ends first, so that it doesn't write into a folder that goes
        lite = lite_client.request("mint_apps", 1.0)
        now = (lite.get("apps") or {}).get(ident) or {}
        if not lite.get("ok") or not (now.get("pid") or now.get("ending")):
            break
        time.sleep(0.15)
    for place in (folder() / ident, folder() / f".{ident}-new"):
        if place.exists():
            shutil.rmtree(place, ignore_errors=True)


def data_folder(ident: str) -> Path:
    """Where the app keeps what it wants to remember; it goes when the app is removed."""
    path = folder() / ident / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


# --- by voice ---------------------------------------------------------------------------------------------------------------------

def _asked(words: str) -> list[str]:
    return [w for w in re.sub(r"[^a-z0-9 ]", " ", (words or "").lower()).split() if w not in ("mint", "app", "the", "my", "a")]


def _own(words: str) -> str:
    """One of the apps that are part of Mint: "Mint Windows", "clipboard" ("" = none of them)."""
    from mint.core import own_settings, parts
    said = " ".join(_asked(words))
    for key, pref in parts.SWITCHED.items():             # ("meeting notes", "clipboard history")
        if said in own_settings.ALSO[pref]:
            return key
    name = said.replace(" ", "")
    return name if name in OWN_PAGES else name + "s" if name + "s" in OWN_PAGES else ""


def _part(key: str, action: str) -> str:
    """The voice, about one of Mint's own (core/parts.py)."""
    from mint.core import parts
    key = "speech" if key == "dictation" else key
    title = parts.title(key)
    if key in parts.SWITCHED:
        return _own_part(key, title, action)
    if action in ("install", "on"):
        if parts.has(key):
            return f"{title} is already installed."
        parts.add(key)
        return f"{title} is installed. " + ("Its shortcuts are in Settings ▸ Mint apps ▸ Mint Windows." if key == "windows" else
                                            "Its switches are in the open notch." if prefs.get("notch_mode") else
                                            "Its switches show once Mint lives in the notch (Settings ▸ Mint apps ▸ Mint Switches).")
    if action in ("remove", "off"):
        if not parts.has(key):
            return f"{title} isn't installed."
        if not parts.remove(key):
            return f"FAILED: {title} wasn't removed: macOS didn't let its own window dragging be put back. Try again in a moment."
        return f"{title} is removed. What was chosen in it is kept: installing it again brings it back."
    return f"FAILED: {title} can be installed or removed here. To move a window or switch something, use the other controls."


def _own_part(key: str, title: str, action: str) -> str:
    """The four that are there from the start: they can be switched off too, and what they keep needs the user's own words."""
    from mint.core import own_apps, own_settings, parts
    setting = next(s for s in own_settings.SWITCHES if s.key == parts.SWITCHED[key])
    if action == "install":
        if parts.has(key):
            return f"{title} is already installed" + ("." if parts.on(key) else ", but switched off.")
        if setting.level == own_settings.WORDS and not own_settings.asked_to_install(setting, own_settings.user_words()):
            return (f"NOT DONE: {title} is installed only when the user asks in their own words ('install {title}'), or in Settings ▸ "
                    "Mint apps ▸ Get apps. Ask them; don't do it for them.")
        parts.add(key)
        return f"{title} is installed and on. Its options are in Settings ▸ Mint apps ▸ {title}."
    if not parts.has(key):
        return f"{title} isn't installed. (install puts it back.)" if action != "remove" else f"{title} isn't installed."
    if action in ("on", "off"):
        return own_settings.change(setting, action)
    if action == "remove":
        parts.remove(key)
        return f"{title} is removed. {own_apps.APPS[key].stays} Install puts it back at once."
    return f"FAILED: {title} can be installed, removed, or switched on and off here. To use it, use the other controls."


def find(words: str, by_name: bool = False) -> App | None:
    """The app meant by "Mint Peek", "peek" or (unless `by_name`) "the window previews": on this Mac or in the list."""
    asked = _asked(words)
    if _own(words):
        return None
    every = {**catalogue(), **installed()}
    for app in every.values():
        if "".join(asked) in (app.id, re.sub(r"[^a-z0-9]", "", app.name.lower().replace("mint", ""))):
            return app
    if by_name:
        return None
    scores = {app.id: sum(any(have == w or (len(w) > 3 and have.startswith(w)) for have in app.words.lower().split()) for w in asked)
              for app in every.values()}
    best = max(scores, key=scores.get, default=None)
    return every[best] if best is not None and asked and scores[best] == len(asked) else None


def _can(app: App) -> str:
    takes = dict(app.takes)
    return "; ".join(f"{key} ({title}{': ' + takes[key] if key in takes else ''})" for key, title in app.commands)


def control(action: str, words: str = "") -> str:
    """What was done or why not, for the voice. `action`: list, install, remove, on, off, or one of the app's commands, with
    the words it takes after it ("set Spotify 30")."""
    spoken = (action or "").strip()
    action = spoken.lower()
    if action == "list":
        look(60.0)
        lines = [f"{app.name}: installed, {'on' if is_on(app.id) else 'off'}. {app.about}. It can do: "
                 + (_can(app) or "nothing by voice") for app in installed().values()]
        lines += [f"{app.name}: can be installed. {app.about}." for app in more()]
        from mint.core import parts
        def state(key: str) -> str:
            return "can be installed" if not parts.has(key) else "installed" + (", but off" if not parts.on(key) else "")
        return "\n".join([f"{title}: {state(key)}." for key, title in {**parts.NAMES, **parts.OPTIONAL}.items()]
                         + lines)
    if _own(words):
        return _part(_own(words), action)
    by_name = action in ("on", "off", "remove")      # (never the wrong one because of a word that fits)
    if action == "install" or find(words, by_name) is None:
        look(60.0)
    app = find(words, by_name)
    if app is None:
        return f"FAILED: there is no Mint app called “{words[:40]}”. Settings ▸ Mint apps shows what there is."
    here = get(app.id)
    if action == "install":
        if here is not None and update_for(here) is None and is_on(app.id):
            return f"{app.name} is already installed and on."
        try:
            done = install(app.id)
        except Refused as error:
            return f"FAILED: {app.name} wasn't installed: {str(error).rstrip('.')}."
        turn(app.id, True)
        return f"{done.name} is installed and on. {done.text}"
    if here is None:
        return f"FAILED: {app.name} isn't installed. It can be: ask to install it, or use Settings ▸ Mint apps."
    if action == "remove":
        remove(app.id)
        return f"{app.name} is off this Mac."
    from mint.app import lite_client
    if action in ("on", "off"):
        turn(app.id, action == "on")
        if action == "on":
            if why_not(here):
                return f"FAILED: {app.name} can't run here: {why_not(here)}."
            lite_client.request("mint_app_again", 2.0, id=app.id)        # (one that was left off after it kept stopping)
        return f"{app.name} is {action}."
    titles = {**{title.lower(): key for key, title in here.commands}, **{key: key for key, _ in here.commands}}
    takes, (first, _, rest) = dict(here.takes), spoken.partition(" ")
    if action not in titles and takes and rest.strip():
        key = first.lower() if first.lower() in takes else next(iter(takes))         # ("mute Spotify": all of it)
        answer = lite_client.request("mint_app", 4.0, id=app.id, do=key, words=rest.strip() if first.lower() in takes else spoken)
        return str(answer.get("text") or "") if answer.get("ok") and answer.get("text") else \
            f"FAILED: {app.name}: {answer.get('error') or 'Mint’s helper is not running'}."
    if action not in titles:
        return f"FAILED: {app.name} can do: " + (_can(here) or "nothing by voice") + "."
    if titles[action] in takes:
        return f"FAILED: {titles[action]} needs {takes[titles[action]]}."
    answer = lite_client.request("mint_app", 3.0, id=app.id, do=titles[action])
    return f"{dict(here.commands)[titles[action]]}: done." if answer.get("ok") else \
        f"FAILED: {app.name}: {answer.get('error') or 'Mint’s helper is not running'}."
