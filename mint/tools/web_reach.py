# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Pages Mint reads by itself come from the internet, not from this Mac or the home network.

A page can talk a model into reading "http://127.0.0.1:8080/" or a router's page, or send it there with a redirect, and what
stands there is nobody else's business. So every address on the way is looked up first, and the one that answered is checked
again (a name can be looked up twice with two answers). An address the user named themselves ("what does localhost:3000
say") is read."""

from __future__ import annotations

import ipaddress
import re
import socket
import urllib.parse
import urllib.request

MOST_HOPS = 10


class Inside(Exception):
    """The address is on this Mac or its network."""


def _say(host: str) -> str:
    return (f"NOT DONE: {host} is on this Mac or its own network, not on the internet, and the user didn't name it. Mint only reads "
            f"such an address when they say it themselves, for example \"read the page on {host}\". Tell them that.")


def _private(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    ip = getattr(ip, "ipv4_mapped", None) or getattr(ip, "sixtofour", None) or ip
    return not ip.is_global or ip.is_multicast


_PLACEHOLDER = ipaddress.ip_network("198.18.0.0/15")       # what some VPNs and proxies answer for every name on the internet


def _stands_in(host: str, address: str) -> bool:
    """A proxy's stand-in address for a name (never for that address itself)."""
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        return ipaddress.ip_address(address.split("%", 1)[0]) in _PLACEHOLDER


def inside(host: str) -> str:
    """The address this name leads to when that is on this Mac or its network, or '' (also for a name nobody knows: reading it
    fails by itself)."""
    host = str(host or "").strip("[]").rstrip(".")
    if not host:
        return "no address"
    try:
        found = {row[4][0] for row in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        return ""
    return next((address for address in sorted(found) if _private(address) and not _stands_in(host, address)), "")


def named(url: str) -> bool:
    """Did the user say this very address (its host, and its port when it has one)?"""
    from mint.app import live
    parts = urllib.parse.urlsplit(url)
    try:
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        return False
    words = live.authority().lower()
    if host in ("localhost", "127.0.0.1", "::1"):                # (said aloud: "localhost port 3000", "local host 3000")
        said = re.search(rf"\blocal ?host(?: on)?(?: port)? {port}(?!\d)" if port else r"\blocal ?host\b(?! (?:on |port )*\d)", words)
        if said or (port and re.search(rf"\blocalhost:{port}(?!\d)", words)):
            return True
    if host and "." not in host and ":" not in host:             # (a word like any other, "my printer", unless it is said as an address)
        end = rf"(?::| on port | port ){port}(?!\d)" if port else r"/"
        page = rf"(?<![\w.-]){re.escape(host)} slash\b|\b(?:page|site|website|dashboard) (?:on|of|at|from) (?:my |the )?{re.escape(host)}(?![\w-]|\.\w)"
        return bool(re.search(rf"(?<![\w.-]){re.escape(host)}{end}", words) or not port and re.search(page, words) or not port and re.search(rf"//{re.escape(host)}(?![\w:-]|\.\w)", words))
    return bool(host) and bool(re.search(rf"(?<![\w.-]){re.escape(host)}" + (rf":{port}(?!\d)" if port else r"(?![\w-]|\.\w)"), words))


def check(url: str) -> None:
    """Raises Inside when this address leads to this Mac or its network."""
    parts = urllib.parse.urlsplit(str(url))
    if parts.scheme.lower() not in ("http", "https"):
        raise Inside(f"NOT DONE: Mint reads web pages (http and https) there, not {parts.scheme}: addresses.")
    if inside(parts.hostname or ""):
        raise Inside(_say(parts.netloc.rpartition("@")[2] or str(url)[:80]))      # (with its port: named() wants that too)


def get(url: str, **options):
    """httpx.get for an address that a model or a page chose; follows redirects, each checked by itself. Raises Inside."""
    import httpx

    def before(request) -> None:
        if not named(str(request.url)):
            check(str(request.url))

    def after(response) -> None:
        stream = response.extensions.get("network_stream")
        peer = stream.get_extra_info("server_addr") if stream is not None else None
        # (a proxy may well be on this Mac)
        if peer and _private(str(peer[0])) and not _stands_in(response.request.url.host, str(peer[0])) and not urllib.request.getproxies() and not named(str(response.request.url)):
            raise Inside(_say(response.request.url.host))
    with httpx.Client(follow_redirects=True, max_redirects=MOST_HOPS, event_hooks={"request": [before], "response": [after]},
                      timeout=options.pop("timeout", 25)) as client:
        return client.get(url, **options)


class _Checked(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        check(newurl)
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def urlopen(request: urllib.request.Request, timeout: float = 20):
    """urllib's urlopen for such an address. Raises Inside."""
    check(request.full_url)
    return urllib.request.build_opener(_Checked).open(request, timeout=timeout)
