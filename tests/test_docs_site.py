# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The site's docs pages and the page for a wrong address (guide/, built by guide/build.py)."""

import html
import re
from pathlib import Path

import pytest

GUIDE = Path(__file__).resolve().parent.parent / "guide"
DOCS = sorted((GUIDE / "docs").glob("*.html"))
PAGES = [GUIDE / "index.html", GUIDE / "docs.html", GUIDE / "404.html", *DOCS]


def title(page: Path) -> str:
    return html.unescape(re.search(r"<title>(.*?)</title>", page.read_text()).group(1))


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.stem)
def test_every_link_goes_to_a_page_and_a_place_on_it(page):
    # what a script builds or shows is not a link on the page
    text = re.sub(r"<script\b.*?</script>", "", page.read_text(), flags=re.S)
    for url in re.findall(r'\b(?:src|href|poster)="([^"]*)"', text):
        if re.match(r"[a-z]+:", url):
            continue
        path, _, anchor = html.unescape(url).partition("#")
        path = path.split("?")[0]
        file = page if not path else GUIDE / path[1:] if path.startswith("/") else (page.parent / path).resolve()
        if file.is_dir():
            file = file / "index.html" if (file / "index.html").is_file() else file.with_suffix(".html")
        file = file if file.is_file() else file.with_name(file.name + ".html")
        assert file.is_file(), url
        assert not anchor or f'id="{anchor}"' in file.read_text(), url


def test_a_wrong_address_has_its_own_page():
    """Without guide/404.html Cloudflare answers every wrong address with the front page and "all is well"."""
    page = (GUIDE / "404.html").read_text()
    assert '<meta name="robots" content="noindex">' in page and 'rel="canonical"' not in page
    assert "404" not in (GUIDE / "sitemap.xml").read_text()
    # it is shown at any depth (/docs/nope too), so nothing on it may depend on where it is
    for url in re.findall(r'\b(?:src|href|data-root)="([^"]*)"', page):
        assert re.match(r"/|#|[a-z]+:", url), url


def test_docs_titles_say_what_is_on_the_page_and_fit_a_search_result():
    titles = [title(p) for p in DOCS]
    assert len(DOCS) >= 12 and len(set(titles)) == len(titles)
    for t in titles:
        assert "Hey Mint" in t and 30 <= len(t) <= 65, t
