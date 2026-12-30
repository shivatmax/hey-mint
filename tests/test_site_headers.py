# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The website sends a Content-Security-Policy (guide/_headers, written by guide/build.py) that fits its pages: a script,
handler or picture it doesn't know would silently not work for visitors."""
import importlib.util
from pathlib import Path

import pytest

GUIDE = Path(__file__).resolve().parent.parent / "guide"


@pytest.fixture(scope="module")
def build():
    spec = importlib.util.spec_from_file_location("guide_build", GUIDE / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _pages() -> dict:
    files = [p for p in [*GUIDE.glob("*.html"), *(p for d in ("docs", "mint-apps", "compare") for p in (GUIDE / d).glob("*.html"))] if not p.name.startswith("google")]
    return {str(p.relative_to(GUIDE)): p.read_text() for p in files}


def test_the_headers_fit_the_pages_that_are_there(build):
    pages = _pages()
    assert len(pages) > 15
    assert (GUIDE / "_headers").read_text() == build.headers(pages), "run make guide"


def test_the_policy_is_strict_where_it_matters(build):
    text = (GUIDE / "_headers").read_text()
    policy = dict(part.split(" ", 1) for part in text.split("Content-Security-Policy: ")[1].split("\n")[0].split("; "))
    assert "unsafe" not in policy["script-src"] and "*" not in " ".join(policy.values())
    assert policy["default-src"] == "'self'" and policy["frame-ancestors"] == policy["object-src"] == "'none'"
    assert "Strict-Transport-Security: max-age=31536000" in text and "X-Frame-Options: DENY" in text
    assert max(map(len, text.splitlines())) < 2000              # Cloudflare ignores a longer line


@pytest.mark.parametrize("page", ['<button type="button" onclick="go()">x</button>',
                                  '<img alt="" src="https://tracker.example/x.png">',
                                  '<script src="https://cdn.example/x.js"></script>'])
def test_what_a_browser_would_refuse_stops_the_build(build, page):
    with pytest.raises(SystemExit):
        build.headers({"a.html": page})


def test_a_changed_inline_script_changes_the_policy(build):
    one, two = (build.headers({"a.html": f"<script>{code}</script>"}) for code in ("a()", "b()"))
    assert one != two and one.count("'sha256-") == 1
    assert "sha256" not in build.headers({"a.html": '<script type="application/ld+json">{}</script><script src="assets/a.js"></script>'})
