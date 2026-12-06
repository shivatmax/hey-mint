# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Add-ons Mint fetches the first time they are needed, so the app itself stays small.

Video downloads are the one add-on: yt-dlp, a JavaScript engine for YouTube's player (Deno), ffmpeg and the
libraries yt-dlp uses for encrypted streams and picky sites - about 75 MB to download, 160 MB on disk, which was
a quarter of the app, for something many people never ask for. The first "download this video" (or "watch this video" from a
link) says in plain words that a one-time add-on is being fetched, installs it with pip, then carries on; after
that it is there for good (and comes back the same way if it is ever deleted).

Where: ~/Library/Application Support/Hey Mint/extras/py3.12/video - Mint's own folder, one per Python version
(the libraries are built for it). The app's Python is signed and read-only, so nothing is written inside the app;
the folder goes at the end of sys.path, so the app's own copies of shared libraries (requests, certifi...) win.
pip: Mint's Python if it has it (a developer setup), else the pip wheel Python itself ships (ensurepip/_bundled),
run straight from the wheel, as ensurepip does.
"""

from __future__ import annotations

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


VIDEO = Pack("video", "the video add-on",
             ("yt-dlp[default,deno,curl-cffi]>=2026.8.19",   # + yt-dlp-ejs, pycryptodomex (AES HLS), Deno, curl_cffi
              "imageio-ffmpeg>=0.6"),                         # a static ffmpeg: joins picture + sound, HLS to .mp4
             ("yt_dlp", "imageio_ffmpeg", "deno"), 75, 160)
PACKS = {VIDEO.name: VIDEO}

_lock = threading.Lock()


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


def ensure(pack: Pack, say=None) -> bool:
    """Make sure the add-on is there: fetch it the first time. `say(text)` is told what is happening, in words
    for the user. -> True if it was just installed. Raises Unavailable (with the reason) if it can't be."""
    if ready(pack):
        return False
    with _lock:                                    # two downloads asked for at once: one install
        if ready(pack):
            return False
        if say:
            say(f"Getting {pack.label} (one time, about {pack.size_mb} megabytes)")
        started = time.time()
        install(pack)
        activate(pack)
        if not ready(pack):
            raise Unavailable(f"{pack.label} was fetched but doesn't load; ask again to fetch it once more")
        log.info("installed %s in %.0f s", pack.name, time.time() - started)
    return True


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
                "--timeout", "30", *pack.specs]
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
    (work / ".complete").write_text(json.dumps({"specs": list(pack.specs), "at": time.time(),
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
