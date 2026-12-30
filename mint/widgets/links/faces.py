# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""How a quick link looks by itself: the app's icon, a symbol for a site Mint knows, the site's own picture, or its first letter.

A site's picture is asked for until it is there, from the site itself (the front page of the address the user typed, and the icon it names),
without cookies or anything about the user; it is kept as a small PNG. The option "Pictures from the websites" turns that off.
"""

from __future__ import annotations

import hashlib
import html.parser
import logging
import time
import urllib.parse
import urllib.request
from pathlib import Path

log = logging.getLogger("mint.widgets.links")

FOLDER = Path.home() / "Library" / "Caches" / "Mint" / "site-icons"
AGAIN = 6 * 3600.0                                  # s until a site that gave no picture is asked again
TIMEOUT, MOST_PAGE, MOST_ICON = 6.0, 400_000, 1_500_000
SMALLEST, KEPT = 32, 128                            # pixels: smaller looks poor on the card; how large it is kept
_tried: dict = {}                                   # host -> when it gave nothing

# host (and what is under it) -> (symbol, colour). Only where the site's own picture would be the wrong one (it leads to a sign-in page).
SITES = {"meet.google.com": ("video.fill", "green"), "docs.google.com/spreadsheets": ("tablecells.fill", "green"),
         "docs.google.com/presentation": ("rectangle.on.rectangle.angled", "amber"), "docs.google.com/forms": ("list.bullet.rectangle.fill", "purple"),
         "docs.google.com": ("doc.text.fill", "blue"), "sheets.google.com": ("tablecells.fill", "green"),
         "slides.google.com": ("rectangle.on.rectangle.angled", "amber"), "drive.google.com": ("externaldrive.fill", "blue"),
         "calendar.google.com": ("calendar", "blue"), "mail.google.com": ("envelope.fill", "red"), "photos.google.com": ("photo.fill", "orange"),
         "maps.google.com": ("map.fill", "green"), "keep.google.com": ("note.text", "amber"), "chat.google.com": ("bubble.left.fill", "green"),
         "zoom.us": ("video.fill", "blue"), "teams.microsoft.com": ("video.fill", "indigo"), "teams.live.com": ("video.fill", "indigo"),
         "outlook.office.com": ("envelope.fill", "blue"), "localhost": ("hammer.fill", "grey"), "127.0.0.1": ("hammer.fill", "grey")}
SCHEMES = {"mailto": ("envelope.fill", "blue"), "tel": ("phone.fill", "green"), "facetime": ("video.fill", "green"),
           "facetime-audio": ("phone.fill", "green"), "sms": ("bubble.left.fill", "green"), "zoommtg": ("video.fill", "blue"), "slack": ("number", "purple"), "shortcuts": ("bolt.fill", "pink")}
KINDS = {"file": ("folder.fill", "blue"), "ask": ("sparkles", "mint"), "shortcut": ("bolt.fill", "pink"), "app": ("app.fill", "grey"),
         "link": ("link", "teal")}
LETTERS = ("blue", "green", "orange", "pink", "purple", "indigo", "teal", "red", "amber")


def parts(what: str) -> tuple[str, str, str]:
    """(scheme, host without www, path) of a link as typed."""
    from mint.tools.quick_open import address
    try:
        found = urllib.parse.urlsplit(address(what))
        return found.scheme.lower(), (found.hostname or "").lower().removeprefix("www."), found.path
    except ValueError:
        return "", "", ""


def _known(host: str, path: str) -> tuple[str, str] | None:
    for key, face in SITES.items():
        place, _, under = key.partition("/")
        if (host == place or host.endswith("." + place)) and (path or "/").startswith("/" + under):
            return face
    return None


def look(one: dict, pictures: dict | None = None) -> dict:
    """{"symbol", "tint", "letter", "app", "path"} for the card. What the user picked wins; pictures: {host: a file}."""
    kind, own, tint = one["kind"], one["symbol"], one["tint"]
    face = {"symbol": "", "tint": tint, "letter": "", "app": "", "path": ""}
    if own:
        emoji = not own.isascii()
        return {**face, "letter" if emoji else "symbol": own, "tint": tint or "mint"}
    if kind == "app":
        return {**face, "app": one["what"]} if one["what"] else {**face, "symbol": KINDS[kind][0], "tint": tint or KINDS[kind][1]}
    if kind != "link":
        symbol, usual = KINDS[kind]
        if kind == "file" and Path(one["what"]).suffix:
            symbol = "doc.fill"
        return {**face, "symbol": symbol, "tint": tint or usual}
    scheme, host, path = parts(one["what"])
    known = _known(host, path) if scheme.startswith("http") else SCHEMES.get(scheme)
    if known:
        return {**face, "symbol": known[0], "tint": tint or known[1]}
    if host and scheme.startswith("http"):
        if (pictures or {}).get(host):
            return {**face, "path": pictures[host]}
        words = next((c for c in (one["title"] or host) if c.isalnum()), "")
        return {**face, "letter": words.upper(), "tint": tint or LETTERS[hashlib.sha1(host.encode()).digest()[0] % len(LETTERS)]}
    return {**face, "symbol": KINDS["link"][0], "tint": tint or KINDS["link"][1]}


# --- the site's own picture --------------------------------------------------------------------------------------------------

def _file(host: str) -> Path:
    return FOLDER / f"{hashlib.sha1(host.encode()).hexdigest()}.png"


def wants(one: dict) -> str:
    """The host whose picture this link would show ("" = it has another one)."""
    if one["kind"] != "link" or one["symbol"]:
        return ""
    scheme, host, path = parts(one["what"])
    return host if scheme.startswith("http") and host and _known(host, path) is None else ""


def kept(links: list[dict]) -> dict:
    """{host: file} of the pictures that are here already."""
    out = {}
    for host in {wants(one) for one in links} - {""}:
        path = _file(host)
        if path.exists():
            out[host] = str(path)
    return out


def missing(links: list[dict]) -> list[str]:
    """The sites to ask, each once."""
    now = time.monotonic()
    return [host for host in dict.fromkeys(wants(one) for one in links)
            if host and now - _tried.get(host, -1e9) > AGAIN and not _file(host).exists()]


class _Icons(html.parser.HTMLParser):
    """The icons a page names: [(how good, address)]."""

    def __init__(self) -> None:
        super().__init__()
        self.found: list = []

    def handle_starttag(self, tag, attrs):
        given = {k: v or "" for k, v in attrs}
        rel = given.get("rel", "").lower().split()
        if tag != "link" or not given.get("href") or given.get("type", "").endswith("svg+xml"):
            return
        sizes = [int(s.split("x")[0]) for s in given.get("sizes", "").lower().split() if s.split("x")[0].isdigit()]
        if any(r.startswith("apple-touch-icon") for r in rel):
            self.found.append((max(sizes or [180]) + 1000, given["href"]))
        elif "icon" in rel:
            self.found.append((min(max(sizes or [16]), 512), given["href"]))


def _get(url: str, most: int) -> tuple[bytes, str]:
    if not url.lower().startswith(("https://", "http://")):
        raise ValueError("not a web address")
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Macintosh) HeyMint", "Accept": "*/*"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:         # nosec: http(s) only, checked above
        data = answer.read(most + 1)
        return data[:most], str(answer.geturl())


def fetch(what: str) -> str:
    """The picture of this link's site, asked for now: its file, or "". Not on the main thread."""
    scheme, host, _ = parts(what)
    if not host or not scheme.startswith("http"):
        return ""
    try:
        from mint.tools.quick_open import address
        typed = urllib.parse.urlsplit(address(what))                    # (with its www: some answer only there)
        front = f"{scheme}://{typed.hostname}{f':{typed.port}' if typed.port else ''}/"
        try:
            page, front = _get(front, MOST_PAGE)
        except OSError:                             # (some do not answer us: their usual icon may still be there)
            page = b""
        found = _Icons()
        found.feed(page.decode("utf-8", "replace"))
        named = [href for _, href in sorted(found.found, key=lambda one: -one[0])][:3]
        for href in dict.fromkeys([*named, "/apple-touch-icon.png", "/favicon.ico"]):
            try:
                data, _ = _get(urllib.parse.urljoin(front, href), MOST_ICON)
            except (OSError, ValueError):
                continue
            small = _small(data)
            if small:
                FOLDER.mkdir(parents=True, exist_ok=True)
                path = _file(host)
                fresh = path.with_suffix(".new")
                fresh.write_bytes(small)
                fresh.replace(path)
                return str(path)
    except Exception:
        log.debug("no picture from a site", exc_info=True)
    _tried[host] = time.monotonic()
    return ""


def _small(data: bytes) -> bytes:
    """This picture as a PNG of KEPT pixels at most; b"" when it is none, or too small to look good."""
    import Foundation
    import Quartz

    from mint.core import pools
    with pools.pool():
        source = Quartz.CGImageSourceCreateWithData(Foundation.NSData.dataWithBytes_length_(data, len(data)), None)
        if source is None:
            return b""
        sizes = []
        for n in range(min(16, Quartz.CGImageSourceGetCount(source))):
            info = Quartz.CGImageSourceCopyPropertiesAtIndex(source, n, None) or {}
            w, h = (int(info.get(key) or 0) for key in (Quartz.kCGImagePropertyPixelWidth, Quartz.kCGImagePropertyPixelHeight))
            if min(w, h) >= SMALLEST and max(w, h) <= 1.3 * min(w, h) and max(w, h) <= 4096:
                sizes.append((w, n))
        if not sizes:
            return b""
        image = Quartz.CGImageSourceCreateThumbnailAtIndex(source, max(sizes)[1], {
            Quartz.kCGImageSourceCreateThumbnailFromImageAlways: True, Quartz.kCGImageSourceThumbnailMaxPixelSize: KEPT})
        if image is None:
            return b""
        out = Foundation.NSMutableData.data()
        target = Quartz.CGImageDestinationCreateWithData(out, "public.png", 1, None)
        Quartz.CGImageDestinationAddImage(target, image, None)
        return bytes(out) if Quartz.CGImageDestinationFinalize(target) else b""
