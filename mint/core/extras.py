# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Add-ons Mint fetches the first time they are needed, so the app itself stays small.

Three add-ons. Video downloads: yt-dlp, a JavaScript engine for YouTube's player (Deno), ffmpeg and the
libraries yt-dlp uses for encrypted streams and picky sites - about 75 MB to download, 160 MB on disk, which was
a quarter of the app, for something many people never ask for. The first "download this video" (or "watch this video" from a
link) says in plain words that a one-time add-on is being fetched, installs it with pip, then carries on; after
that it is there for good (and comes back the same way if it is ever deleted). pip takes only the exact files listed,
with their sha256, in video-addon.lock.txt beside this module; when a new version of Mint lists others (yt-dlp has to
keep up with the sites), the next download fetches those first.

The Claude add-on: the `anthropic` library (37 MB on disk), only for people who use their own Anthropic key. One
pinned wheel, checked against its sha256 by pip. The voice lock's speaker model (campplus.onnx, 28 MB), only for
people who train their voice or have Mint learn voices in meetings: one file, pinned by size and sha256, from the
same places packaging/build_app.sh checks on every build. It goes where it always was, Mint's models/ folder, which
an app update does not clear (launcher/ear/Packaged.swift replaces only the files the app itself ships) - so people
who already had it keep it. When one of the last two is needed and missing (a new Mac, a deleted folder, the update
that took the library out of the app), fetch_in_background gets it and keeps trying, quietly, while offline.

Where (the pip add-ons): ~/Library/Application Support/Hey Mint/extras/py3.12/video - Mint's own folder, one per Python version
(the libraries are built for it). The app's Python is signed and read-only, so nothing is written inside the app;
the folder goes at the end of sys.path, so the app's own copies of shared libraries (requests, certifi...) win.
pip: Mint's Python if it has it (a developer setup), else the pip wheel Python itself ships (ensurepip/_bundled),
run straight from the wheel, as ensurepip does.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import importlib
import importlib.util
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from mint.core import config

log = logging.getLogger("mint.core.extras")

INSTALL_TIMEOUT = 15 * 60          # seconds; a slow connection gets this long for the whole add-on


@dataclass(frozen=True)
class Pack:
    name: str                      # its folder
    label: str                     # what the user hears: "the video add-on"
    specs: tuple[str, ...]         # what pip installs
    modules: tuple[str, ...]       # all importable = it is there
    size_mb: int                   # roughly, to download (said before fetching it)
    disk_mb: int                   # roughly, once installed
    pinned: bool = False           # one exact wheel, without its dependencies (the app has them); a new pin refetches
    lock: str = ""                 # a file beside this one: the exact versions and sha256s pip may install (made from
                                   # specs by scripts/lock_deps.sh); a new list refetches

    @property
    def lock_file(self) -> Path:
        return Path(__file__).with_name(self.lock)

    def marks(self) -> dict:
        """What an installed copy is compared with: the same marks, nothing to fetch."""
        found: dict = {"specs": list(self.specs)}
        if self.lock:
            try:
                found["lock"] = _sha256(self.lock_file)
            except OSError:
                found["lock"] = ""
        return found


@dataclass(frozen=True)
class Download:
    """One file, pinned by size and sha256. `where` is relative to Mint's own folder (config.PROJECT_ROOT)."""
    name: str
    label: str
    urls: tuple[str, ...]          # tried in order; the same checksum either way
    sha256: str
    size: int                      # bytes
    where: str

    @property
    def path(self) -> Path:
        return config.PROJECT_ROOT / self.where

    @property
    def size_mb(self) -> int:
        return round(self.size / 1_000_000)


VIDEO = Pack("video", "the video add-on",
             ("yt-dlp[default,deno,curl-cffi]>=2026.8.19",   # + yt-dlp-ejs, pycryptodomex (AES HLS), Deno, curl_cffi
              "imageio-ffmpeg>=0.6"),                         # a static ffmpeg: joins picture + sound, HLS to .mp4
             ("yt_dlp", "imageio_ffmpeg", "deno"), 75, 160, lock="video-addon.lock.txt")
# The wheel's address and sha256 from https://pypi.org/pypi/anthropic/<version>/json. Move both together;
# packaging/build_app.sh installs it with the app's own Python on every build.
CLAUDE_SDK = Pack("claude", "the Claude add-on",
                  ("anthropic @ https://files.pythonhosted.org/packages/7a/01/b28eea28d50f296d48c7e93dafc6df221248efc"
                   "22c5876fd867b623f1888/anthropic-2.24.0-py3-none-any.whl"
                   "#sha256=41f9a0a83715a6eb117717a4050ea7f81e20a9699413bc57de7787f68101425e",),
                  ("anthropic",), 3, 40, pinned=True)
PACKS = {VIDEO.name: VIDEO, CLAUDE_SDK.name: CLAUDE_SDK}

# The voice lock's speaker model: our own copy first (the upstream file was replaced in Dec 2026 with a different
# one), then upstream in case it is ever put back.
VOICE_MODEL = Download(
    "voice_model", "the voice lock's model",
    ("https://github.com/shivatmax/hey-mint/releases/download/models-v1/campplus.onnx",
     "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
     "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"),
    "aa3cfc16963a10586a9393f5035d6d6b57e98d358b347f80c2a30bf4f00ceba2", 28281164, "models/campplus.onnx")

RETRY_AFTER = (60, 300, 900, 1800)          # seconds between background tries while offline; then every 30 min

_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()
errors: dict[str, str] = {}                 # name -> why the last try failed, in plain words ("" / absent: fine)
_pending: dict[str, object] = {}            # name -> Pack or Download the background thread still has to get
_listeners: list = []                       # called with the name once a background fetch succeeds
_wake = threading.Event()
_thread: threading.Thread | None = None


@contextlib.contextmanager
def _locked(name: str, folder: Path):
    """One fetch of an add-on at a time, across threads and Mint's processes (the meeting worker is its own)."""
    with _guard:
        lock = _locks.setdefault(name, threading.Lock())
    with lock:
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / f".{name}.lock", "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield


class Unavailable(RuntimeError):
    """The add-on isn't there and couldn't be fetched; str() is the reason in plain words."""


def root() -> Path:
    base = os.environ.get("MINT_EXTRAS_DIR")
    folder = Path(base) if base else Path.home() / "Library" / "Application Support" / "Hey Mint" / "extras"
    return folder / f"py{sys.version_info.major}.{sys.version_info.minor}"


def folder(pack: Pack) -> Path:
    return root() / pack.name


def activate(pack: Pack | None = None) -> None:
    """Put the installed add-on(s) on sys.path (after everything else). Cheap; safe to call before every use."""
    for p in [pack] if pack else PACKS.values():
        path = folder(p)
        if str(path) not in sys.path and (path / ".complete").is_file():
            sys.path.append(str(path))
            importlib.invalidate_caches()


def ready(pack: Pack) -> bool:
    """Everything the add-on brings can be imported (from Mint's own Python or the add-on's folder)."""
    activate(pack)
    try:
        return all(importlib.util.find_spec(name) is not None for name in pack.modules)
    except (ImportError, ValueError):
        return False


def outdated(pack: Pack) -> bool:
    """An add-on fetched for another version of Mint (its pin, or its list of files, moved since)."""
    if not (pack.pinned or pack.lock):
        return False
    if pack.lock and any(name in sys.modules for name in pack.modules):
        return False                               # in use right now: half of the old and half of the new would mix
    try:
        have = json.loads((folder(pack) / ".complete").read_text())
        return any(have.get(key) != value for key, value in pack.marks().items())
    except (OSError, ValueError, AttributeError):
        return False                               # not ours to judge (a developer's own install), or not there


def ensure(pack: Pack, say=None) -> bool:
    """Make sure the add-on is there: fetch it the first time. `say(text)` is told what is happening, in words
    for the user. -> True if it was just installed. Raises Unavailable (with the reason) if it can't be."""
    if ready(pack) and not outdated(pack):
        return False
    with _locked(pack.name, root()):               # two downloads asked for at once: one install
        if ready(pack) and not outdated(pack):
            return False
        if say:
            say(f"Updating {pack.label} (about {pack.size_mb} megabytes)" if ready(pack) else
                f"Getting {pack.label} (one time, about {pack.size_mb} megabytes)")
        started = time.time()
        try:
            install(pack)
        except Unavailable as error:
            errors[pack.name] = str(error)
            if ready(pack):                        # an older pinned copy: better than none until we're online
                return False
            raise
        activate(pack)
        if not ready(pack):
            raise Unavailable(f"{pack.label} was fetched but doesn't load; ask again to fetch it once more")
        errors.pop(pack.name, None)
        log.info("installed %s in %.0f s", pack.name, time.time() - started)
    return True


def have(item: Download) -> bool:
    """The file is there, whole. (Only its size is looked at: hashing 28 MB at every look would be waste, and a
    download only gets its name after its checksum matched.)"""
    try:
        return item.path.stat().st_size == item.size
    except OSError:
        return False


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _stream(url: str, part: Path, size: int) -> None:
    """Add what is missing of `url` to `part` (resuming where an earlier try stopped, if the server can)."""
    import httpx
    start = part.stat().st_size if part.exists() else 0
    if start >= size:
        start = 0
    headers = {"Range": f"bytes={start}-"} if start else {}
    with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=30.0) as response:
        response.raise_for_status()
        resumed = response.status_code == 206
        written = start if resumed else 0
        with open(part, "ab" if resumed else "wb") as handle:
            for block in response.iter_bytes():
                written += len(block)
                if written > size:                 # not the file we pinned: don't fill the disk with it
                    raise ValueError("the download is bigger than it should be")
                handle.write(block)


def fetch(item: Download, say=None) -> bool:
    """Make sure the file is there: download it to "<name>.part", check its sha256, then move it into place in one
    step (never a half file under its own name). -> True if it was just fetched. Raises Unavailable."""
    if have(item):
        return False
    target = item.path
    with _locked(item.name, target.parent):
        if have(item):
            return False
        free = shutil.disk_usage(target.parent).free
        if free < item.size + 200_000_000:
            errors[item.name] = why = (f"there isn't enough free disk space for {item.label} (it needs about "
                                       f"{item.size_mb} MB)")
            raise Unavailable(why)
        if say:
            say(f"Getting {item.label} (one time, about {item.size_mb} megabytes)")
        part = target.with_name(target.name + ".part")
        for url in item.urls:
            try:
                if not (part.exists() and part.stat().st_size == item.size):
                    _stream(url, part, item.size)
            except ValueError as error:
                log.warning("%s from %s: %s", item.name, url, error)
                part.unlink(missing_ok=True)
                continue
            except Exception as error:             # offline, or this source is gone: what arrived is kept
                log.info("%s from %s: %s", item.name, url, error)
                continue
            if part.stat().st_size < item.size:    # cut short: resume it next time
                continue
            if _sha256(part) != item.sha256:
                log.warning("%s from %s failed its checksum", item.name, url)
                part.unlink(missing_ok=True)
                continue
            os.replace(part, target)
            errors.pop(item.name, None)
            log.info("fetched %s", item.name)
            return True
        errors[item.name] = why = (f"couldn't download {item.label} (about {item.size_mb} MB) - is the Mac "
                                   "online? Mint tries again by itself")
        raise Unavailable(why)


def _present(item) -> bool:
    if isinstance(item, Download):
        return have(item)
    return ready(item) and not outdated(item)


def on_fetched(callback) -> None:
    """`callback(name)` after a background fetch succeeds (on the fetching thread)."""
    if callback not in _listeners:
        _listeners.append(callback)


def fetch_in_background(*items) -> None:
    """Get these quietly, and keep trying while offline. Returns at once; does nothing for what is already there
    or already being fetched. No thread and no timer exist unless something is missing."""
    global _thread
    missing = [item for item in items if not _present(item)]
    if not missing:
        return
    with _guard:
        new = [item for item in missing if item.name not in _pending]
        if not new:
            return
        _pending.update({item.name: item for item in new})
        _wake.set()                                # something new: don't sit out an old retry wait
        if _thread is None:
            _thread = threading.Thread(target=_background, name="addon-fetch", daemon=True)
            _thread.start()


def _background() -> None:
    global _thread
    failures = 0
    while True:
        _wake.clear()
        with _guard:
            items = list(_pending.values())
        for item in items:
            try:
                if isinstance(item, Download):
                    fetch(item)
                else:
                    ensure(item)
                if not _present(item):             # an old pinned copy still standing in
                    continue
            except Exception as error:
                if not isinstance(error, Unavailable):
                    log.warning("fetching %s", item.name, exc_info=True)
                errors[item.name] = str(error)
                continue
            with _guard:
                _pending.pop(item.name, None)
            for callback in list(_listeners):
                try:
                    callback(item.name)
                except Exception:
                    log.warning("after fetching %s", item.name, exc_info=True)
        with _guard:
            if not _pending:
                _thread = None
                return
        failures = 0 if _wake.is_set() else failures + 1
        _wake.wait(RETRY_AFTER[min(max(failures, 1), len(RETRY_AFTER)) - 1])


def needed() -> list:
    """What this user already relies on: the voice model if a voice was trained (or learned in meetings), the
    Claude add-on if there is an Anthropic key."""
    from mint.agents import catalog
    wanted = []
    if any((config.PROJECT_ROOT / name).exists() for name in ("voiceprint.json", "voiceprint-plain.json")):
        wanted.append(VOICE_MODEL)
    if catalog.key("anthropic"):
        wanted.append(CLAUDE_SDK)
    return wanted


def install(pack: Pack) -> Path:
    """pip install the add-on into a folder beside its final place, then move it there in one step (so a half
    install is never used). -> its folder."""
    target = folder(pack)
    target.parent.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(target.parent).free
    if free < (pack.disk_mb * 2 + 500) * 1_000_000:          # room for it, the download, and some to spare
        raise Unavailable(f"there isn't enough free disk space for {pack.label} (it needs about "
                          f"{pack.disk_mb} MB, and {free // 1_000_000} MB is free)")
    work = target.parent / f".{pack.name}-partial"
    shutil.rmtree(work, ignore_errors=True)
    command, env = _pip(pack)
    command += ["install", "--target", str(work), "--only-binary=:all:", "--no-cache-dir", "--quiet",
                "--disable-pip-version-check", "--no-input", "--no-warn-script-location", "--retries", "3",
                "--timeout", "30", *(["--no-deps", "--no-compile"] if pack.pinned else [])]
    if pack.lock:                                  # only these files, whatever PyPI (or a pip.conf) offers
        if not pack.lock_file.is_file():
            raise Unavailable(f"Mint's list of files for {pack.label} is missing; reinstall Mint")
        command += ["--no-deps", "--require-hashes", "-r", str(pack.lock_file)]
    else:
        command += pack.specs
    log.info("fetching %s: %s", pack.name, " ".join(command))
    try:
        done = subprocess.run(command, env=env, capture_output=True, text=True, timeout=INSTALL_TIMEOUT,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        shutil.rmtree(work, ignore_errors=True)
        raise Unavailable(f"getting {pack.label} took too long; check the internet connection and ask again")
    except OSError as error:
        shutil.rmtree(work, ignore_errors=True)
        raise Unavailable(f"couldn't start the installer for {pack.label} ({error})")
    if done.returncode != 0:
        shutil.rmtree(work, ignore_errors=True)
        detail = (done.stderr or done.stdout or "").strip()
        log.warning("pip for %s failed (%s): %s", pack.name, done.returncode, detail[-2000:])
        raise Unavailable(_why(pack, detail))
    (work / ".complete").write_text(json.dumps({**pack.marks(), "at": time.time(),
                                                "python": sys.version.split()[0]}))
    if target.exists():                            # a broken copy from before
        shutil.rmtree(target, ignore_errors=True)
    os.replace(work, target)
    return target


def _pip(pack: Pack) -> tuple[list[str], dict]:
    env = dict(os.environ, PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_NO_INPUT="1")
    if importlib.util.find_spec("pip") is not None:
        return [sys.executable, "-m", "pip"], env
    wheel = bundled_pip()
    if wheel is None:
        raise Unavailable(f"Mint's Python has no way to install {pack.label}; reinstall Mint")
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(wheel), env.get("PYTHONPATH", "")) if p)
    return [sys.executable, "-m", "pip"], env


def bundled_pip() -> Path | None:
    """The pip wheel that comes with Python (ensurepip/_bundled), or None."""
    try:
        spec = importlib.util.find_spec("ensurepip")
    except (ImportError, ValueError):
        return None
    if spec is None or not spec.origin:
        return None
    wheels = sorted(Path(spec.origin).parent.glob("_bundled/pip-*.whl"))
    return wheels[-1] if wheels else None


def _why(pack: Pack, detail: str) -> str:
    low = detail.lower()
    offline = ("connection", "network", "resolve", "nodename", "servname", "timed out", "timeout", "ssl",
               "max retries", "unreachable", "no matching distribution", "could not find a version")
    if any(word in low for word in offline):
        return (f"couldn't download {pack.label} (about {pack.size_mb} MB) - is the Mac online? "
                "Ask again once it is")
    last = next((line.strip() for line in reversed(detail.splitlines()) if line.strip()), "")
    return f"couldn't install {pack.label}" + (f" ({last[:200]})" if last else "")
