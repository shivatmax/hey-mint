# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint apps as Mac apps: an icon in Applications that opens one of them, for Spotlight, the Dock and the desktop.

It is a small app of its own ("Mint Studio.app": a picture and MintOpener, launcher/opener) that asks Mint Lite to open the
Mint app and ends, so it takes no memory. Off until somebody wants it: Settings ▸ Mint apps ▸ the app ▸ "Show as a Mac app".
Which Mint apps offer it, and what a click opens, is theirs to say: `mac_app` in app.json (mint-apps/README.md), or in
core/own_apps.py for the ones that come with Mint.

What is there is what is on the disk, not a setting: an icon that somebody threw away is off. Only icons that Mint made (they
have MintApp in their Info.plist) are ever counted or removed. Nothing here draws: the picture comes from ui/mac_icons.py."""

from __future__ import annotations

import logging
import os
import plistlib
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from xml.parsers.expat import ExpatError

log = logging.getLogger("mint.tools.mac_apps")

MARK = "MintApp"                                         # in Info.plist: which Mint app it opens
BUNDLE = "io.github.shivatmax.heymint.open."             # + the id
PROGRAM = "MintOpener"
errors: dict[str, str] = {}                              # id -> why the last try failed, in plain words
_over: dict[str, object] = {}                            # id -> is that over by now? (asked with: has it an icon?)
_lock = threading.Lock()


class Refused(RuntimeError):
    """str() is the reason in plain words; `at`: what is in the way."""

    def __init__(self, why: str, at: Path | None = None) -> None:
        super().__init__(why)
        self.at = at


# --- which ones --------------------------------------------------------------------------------------------------------------

def offered() -> dict[str, str]:
    """{id: name} of what is on this Mac and can have an icon."""
    from mint.core import own_apps, parts
    from mint.tools import mint_apps
    own = {key: app.name for key, app in own_apps.APPS.items() if app.mac_app and parts.has(key)}
    return {**own, **{ident: app.name for ident, app in mint_apps.installed().items() if mint_apps.mac_app(app)}}


def shown() -> dict[str, str]:
    """The same, and what has an icon although it no longer offers one: Settings can take that away."""
    from mint.core import own_apps, parts
    from mint.tools import mint_apps
    names, every = offered(), {key: app.name for key, app in own_apps.APPS.items() if parts.has(key)}
    every.update({ident: app.name for ident, app in mint_apps.installed().items()})
    return {ident: name for ident, name in every.items() if ident in names or where(ident, name) is not None}


# --- where they are ------------------------------------------------------------------------------------------------------------

def folders() -> list[Path]:
    """Where an icon can go, the best first: Applications, or the user's own (somebody who isn't an administrator)."""
    base = os.environ.get("MINT_MAC_APPS_DIR")
    if base:
        return [Path(base)]
    return [place for place in (Path("/Applications"), Path.home() / "Applications")
            if place != Path("/Applications") or os.access(place, os.W_OK)]


def opens(bundle: Path) -> str:
    """The Mint app that an icon opens ("" = it isn't one that Mint made)."""
    try:
        with open(bundle / "Contents" / "Info.plist", "rb") as file:
            info = plistlib.load(file)
        ident = info.get(MARK)
        return ident if isinstance(ident, str) and info.get("CFBundleIdentifier") == BUNDLE + ident else ""
    except (OSError, ValueError, AttributeError, LookupError, ExpatError):   # (plistlib's own InvalidFileException is a ValueError)
        return ""


def _file(name: str) -> str:
    return (re.sub(r"[/:\\]", " ", name).strip(" .") or "Mint app") + ".app"


def _known(ident: str) -> Path | None:
    if os.environ.get("MINT_MAC_APPS_DIR"):
        return None
    from AppKit import NSWorkspace
    url = NSWorkspace.sharedWorkspace().URLForApplicationWithBundleIdentifier_(BUNDLE + ident)
    return Path(str(url.path())) if url is not None else None


def _moved(ident: str) -> Path | None:
    """macOS knows where it went, when somebody gave it another name or folder. Not one in the Trash or half made (a folder
    with a dot), nor a copy where Mint can't take it away (a disk image, a backup): the switch would stay on for ever."""
    at = _known(ident)
    if at is None or any(part.startswith(".") for part in at.parts) or not os.access(at.parent, os.W_OK):
        return None
    return at


def where(ident: str, name: str) -> Path | None:
    """Its icon on this Mac, or None."""
    for bundle in (*(place / _file(name) for place in folders()), _moved(ident)):
        if bundle is not None and opens(bundle) == ident:
            return bundle
    return None


# --- making and removing one ----------------------------------------------------------------------------------------------------

def program() -> Path | None:
    """MintOpener in the Hey Mint that runs (None: a Mint from its sources, or an older app)."""
    from mint.app import updater
    app = updater.running_app()
    path = app / "Contents" / "MacOS" / PROGRAM if app is not None else None
    return path if path is not None and path.is_file() else None


def possible() -> bool:
    return program() is not None


def failed(ident: str, why: str, over=lambda there: there) -> None:
    """Making its icon failed (removing it, or something was in the way: `over` says when that no longer counts)."""
    _over[ident] = over                          # (first: a page may ask at any moment)
    errors[ident] = why


def trouble(ident: str, there: bool) -> str:
    """Why the last try failed, as long as that is still so (somebody did what it says: nothing more to tell). `there`: it has an icon."""
    why = errors.get(ident, "")
    if why and _over.get(ident, lambda there: there)(there):
        errors.pop(ident, None)
        return ""
    return why


def _here(ident: str) -> bool:
    """Is the Mint app still on this Mac, and staying?"""
    from mint.core import own_apps, parts
    from mint.tools import mint_apps
    if ident in own_apps.APPS:
        return parts.has(ident)
    return mint_apps.get(ident) is not None and not mint_apps.going(ident)


def _build(at: Path, ident: str, name: str, picture: bytes, opener: Path) -> None:
    contents = at / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Resources").mkdir()
    shutil.copyfile(opener, contents / "MacOS" / PROGRAM)
    os.chmod(contents / "MacOS" / PROGRAM, 0o755)
    (contents / "Resources" / "Icon.icns").write_bytes(picture)
    (contents / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": BUNDLE + ident, "CFBundleName": name, "CFBundleDisplayName": name, "CFBundleExecutable": PROGRAM,
        "CFBundleIconFile": "Icon", "CFBundlePackageType": "APPL", "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1",
        "LSArchitecturePriority": ["arm64"], "LSMinimumSystemVersion": "14.2", "LSUIElement": True, "NSHighResolutionCapable": True,
        MARK: ident}))
    # Made on this Mac, for this Mac: it needs no certificate, only a signature that fits what is in it.
    done = subprocess.run(["codesign", "--force", "--sign", "-", str(at)], capture_output=True, text=True, timeout=60,
                          stdin=subprocess.DEVNULL)
    if done.returncode:
        log.warning("signing %s: %s", at.name, done.stderr.strip()[-300:])
        raise Refused("macOS couldn't finish it. Try again")


def add(ident: str, name: str, picture: bytes) -> Path:
    """Put its icon in Applications. A thread's work. `picture`: an .icns. -> where it is; Refused says why not."""
    try:
        with _lock:                              # (who removes the app says so first, and then waits here to remove its icon)
            done = _add(ident, name, picture) if _here(ident) else None
        errors.pop(ident, None)
    except Refused as error:
        at = error.at
        failed(ident, str(error), lambda there: there or at is not None and not os.path.lexists(at))
        raise
    except (OSError, subprocess.SubprocessError) as error:
        log.warning("an icon for %s", ident, exc_info=True)
        why = "macOS didn't let Mint put it in Applications"
        failed(ident, why)
        raise Refused(why) from error
    if done is None:
        raise Refused(f"{name} is no longer on this Mac")
    return done


def _add(ident: str, name: str, picture: bytes) -> Path:
    have, opener = where(ident, name), program()
    if have is not None:
        return have
    if opener is None:
        raise Refused("Update Hey Mint first")
    trouble: OSError | None = None
    for place in folders():
        target = place / _file(name)
        if os.path.lexists(target):
            raise Refused(f"There is another {target.name[:-4]} in Applications", target)
        try:
            place.mkdir(parents=True, exist_ok=True)
            work = Path(tempfile.mkdtemp(prefix=".mint-", dir=place))        # (beside its place: it appears there in one step)
        except OSError as error:
            trouble = error
            continue
        try:
            _build(work / target.name, ident, name, picture, opener)
            os.rename(work / target.name, target)
            return target
        finally:
            shutil.rmtree(work, ignore_errors=True)
    raise trouble or OSError("no folder for it")


def remove(ident: str, name: str) -> None:
    """Take its icon away (nothing but one that Mint made). Refused: macOS didn't let it."""
    with _lock:
        for _ in range(4):                       # (somebody may have made a copy of it)
            bundle = where(ident, name)
            if bundle is None:
                break
            try:                                 # (out of sight in one step, so that no half of it is ever left there)
                work = Path(tempfile.mkdtemp(prefix=".mint-", dir=bundle.parent))
                try:
                    os.rename(bundle, work / bundle.name)
                finally:
                    shutil.rmtree(work, ignore_errors=True)
            except OSError as error:
                log.info("removing %s: %s", bundle, error)
                why = "macOS didn't let Mint remove it. Drag it to the Trash"
                failed(ident, why, lambda there: not there)
                raise Refused(why) from error
        errors.pop(ident, None)


def forget(ident: str, name: str) -> None:
    """The Mint app itself is being removed: its icon would open nothing."""
    try:
        remove(ident, name)
    except Refused as error:
        log.info("the icon of %s stays: %s", ident, error)
    errors.pop(ident, None)
