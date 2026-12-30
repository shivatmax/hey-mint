# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Plain http is for this Mac alone: an address that only looks like it is refused before anything is sent."""
import subprocess

import pytest

from mint.tools import mcp_client

LOOKALIKES = ["http://localhost.evil.example/mcp", "http://127.0.0.1.evil.example/", "http://localhost@evil.example/",
              "http://127.0.0.1:80@evil.example/", "http://evil.example\\@localhost/", "http://localhostx/",
              "http://[::1].evil.example/", "http://[::1", "http://evil.example/", "http://", "ftp://localhost/"]


@pytest.mark.parametrize("url", LOOKALIKES)
def test_an_address_that_only_looks_local_is_refused(monkeypatch, url):
    def never(*a, **k):
        raise AssertionError("it went out")
    monkeypatch.setattr(mcp_client, "_opener", type("O", (), {"open": staticmethod(never)}))
    monkeypatch.setattr(subprocess, "run", never)
    with pytest.raises(mcp_client.McpError, match="refusing"):
        mcp_client.request("GET", url)
    with pytest.raises(mcp_client.McpError, match="refusing"):
        mcp_client._open_browser(url)


@pytest.mark.parametrize("url", ["http://localhost:8123/mcp", "http://127.0.0.1/x", "http://[::1]:9/", "HTTP://LOCALHOST/",
                                 "https://mcp.example.com/mcp"])
def test_this_mac_and_https_are_fine(monkeypatch, url):
    class Resp:
        status, headers = 200, {}

        def read(self, n):
            return b"ok"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(mcp_client, "_opener", type("O", (), {"open": staticmethod(lambda *a, **k: Resp())}))
    assert mcp_client.request("GET", url).status == 200
