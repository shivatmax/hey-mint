# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The site's pages for what people search for (guide/<name>.html, built from guide/src/pages by guide/build.py)."""

import html
import json
import re
import sys
from pathlib import Path

import pytest

GUIDE = Path(__file__).resolve().parent.parent / "guide"
SOURCES = GUIDE / "src/pages"
NAMES = sorted(p.relative_to(SOURCES).with_suffix("").as_posix() for p in SOURCES.rglob("*.html"))
APPS = [n for n in NAMES if n.startswith("mint-apps/")]
TOP = [n for n in NAMES if "/" not in n]
SITE = "https://hey-mint.pages.dev/"


def text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def built(name: str) -> str:
    return (GUIDE / f"{name}.html").read_text()


def test_every_page_is_listed_in_the_sitemap_and_linked_from_a_page_above_it():
    assert len(TOP) >= 9 and len(APPS) >= 18 and len(NAMES) >= 51
    sitemap, front = (GUIDE / "sitemap.xml").read_text(), (GUIDE / "index.html").read_text()
    for name in NAMES:
        assert f"<loc>{SITE}{name}</loc>" in sitemap
        above = built(name.rpartition("/")[0]) if "/" in name else front
        assert f'href="{name}"' in above, name


def test_every_add_on_has_a_page_and_its_card_leads_there():
    front = (GUIDE / "index.html").read_text()
    cards = re.findall(r'<article class="ad"[^>]*>.*?<h3><a href="(mint-apps/[\w-]+)">(.*?)</a></h3>', front, re.S)
    assert len(cards) == len(re.findall(r'<article class="ad"', front)) and {c for c, _ in cards} <= set(APPS)
    for address, name in cards:
        crumb = json.loads(re.match(r"<!--(\{.*?\})-->", (SOURCES / f"{address}.html").read_text(), re.S).group(1))["crumb"]
        assert crumb == name


def test_every_page_has_a_share_picture_of_its_own():
    """Made by guide/make_share.py from the headline that is on the page now."""
    from PIL import Image
    sys.path.insert(0, str(GUIDE))
    try:
        import make_share
    finally:
        sys.path.remove(str(GUIDE))
    for name in NAMES:
        file = make_share.path(name)
        assert file.exists() and Image.open(file).size == (1200, 630), name
        assert make_share.current(name), f"{name}: run guide/make_share.py, then make guide"
        assert f'property="og:image" content="{SITE}assets/share/{file.name}"' in built(name)


def test_titles_and_descriptions_are_their_own():
    pages = [GUIDE / "index.html"] + [GUIDE / f"{n}.html" for n in NAMES]
    for pattern in (r"<title>(.*?)</title>", r'<meta name="description" content="(.*?)">', r"<h1>(.*?)</h1>"):
        found = [text(re.search(pattern, p.read_text(), re.S).group(1)) for p in pages]
        assert len(set(found)) == len(found)


@pytest.mark.parametrize("name", NAMES)
def test_the_built_page_is_the_source(name):
    """Someone changed guide/src/pages and forgot `make guide`."""
    page = text(built(name))
    source = (GUIDE / "src/pages" / f"{name}.html").read_text()
    meta = json.loads(re.match(r"<!--(\{.*?\})-->", source, re.S).group(1))
    for said in (meta["h1"], meta["lead"]):
        assert text(said) in page
    for piece in re.split(r"\{\{.*?\}\}", source[source.index("-->") + 3:], flags=re.S):
        piece = re.sub(r"^[^<]*>|<[^>]*$", "", piece)           # a tag the {{...}} was inside of
        assert text(piece) in page, piece[:80]


@pytest.mark.parametrize("name", NAMES)
def test_the_head_is_what_a_search_engine_needs(name):
    page = built(name)
    assert len(re.findall(r"<h1\b", page)) == 1
    assert f'<link rel="canonical" href="{SITE}{name}">' in page
    assert len(html.unescape(re.search(r"<title>(.*?)</title>", page).group(1))) <= 65
    assert 80 <= len(html.unescape(re.search(r'name="description" content="(.*?)"', page).group(1))) <= 180
    crumbs = 3 if "/" in name else 2
    blocks = {b["@type"]: b for b in map(json.loads, re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S))}
    assert blocks["BreadcrumbList"]["itemListElement"][-1]["item"] == SITE + name
    assert len(blocks["BreadcrumbList"]["itemListElement"]) == crumbs
    assert ("SoftwareApplication" in blocks) == name.startswith("mint-apps/")
    assert ("Article" in blocks) == name.startswith("whats-new/")
    asked = [text(q) for q in re.findall(r"<summary>(.*?)</summary>", page, re.S)]
    assert asked and [q["name"].strip() for q in blocks["FAQPage"]["mainEntity"]] == asked


@pytest.mark.parametrize("name", NAMES)
def test_links_and_files_exist(name):
    page = built(name)
    ids = re.findall(r'\bid="([^"]+)"', page)
    assert len(ids) == len(set(ids))
    for url in re.findall(r'\b(?:src|href|poster)="([^"]+)"', page):
        if re.match(r"[a-z]+:", url):
            continue
        path, _, anchor = url.split("?")[0].partition("#")
        if not path:
            assert anchor in ids, url
            continue
        file = (GUIDE / name).parent.joinpath(path).resolve()
        file = file / "index.html" if file == GUIDE else file if file.is_file() else file.with_name(file.name + ".html")
        assert file.is_file(), url
        assert not anchor or f'id="{anchor}"' in file.read_text(), url


def test_a_release_page_has_the_date_of_its_release():
    log = (GUIDE.parent / "CHANGELOG.md").read_text()
    for name in NAMES:
        if not name.startswith("whats-new/"):
            continue
        page = built(name)
        article = next(b for b in map(json.loads, re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)) if b["@type"] == "Article")
        assert article["image"] == f"{SITE}assets/share/{name.replace('/', '-')}.png"
        version = re.search(r"Hey Mint (\d+\.\d+)", text(re.search(r"<title>(.*?)</title>", page).group(1)))
        assert version is None or f"## {version.group(1)}.0 ({article['datePublished']})" in log, name


def test_whats_new_lists_the_releases_of_the_changelog():
    """Newest first, in step with CHANGELOG.md: scripts/release.sh rebuilds the site; after another change run `make guide`."""
    log = (GUIDE.parent / "CHANGELOG.md").read_text()
    with_points = [p for p in re.split(r"(?m)^## ", log) if re.match(r"\d+\.\d+\.0 \(", p) and re.search(r"(?m)^- \*\*", p)]
    page = built("whats-new")
    rows = re.findall(r'<li><b><a href="[^"]+/CHANGELOG\.md#([\d-]+)">([\d.]+)</a>', page)      # the notes: a release's own page comes later
    shown = [f"{number}.0" for _, number in rows]
    assert len(shown) == 12 and shown == [p.split(" ")[0] for p in with_points[:12]]
    assert [anchor for anchor, _ in rows] == [re.sub(r"[.()]", "", p.split("\n")[0]).replace(" ", "-") for p in with_points[:12]]
    rows = page[page.index('<ul class="pg-log">'):]
    assert not re.search(r"\*\*|`|\]\(", rows[:rows.index("</ul>")])


@pytest.mark.parametrize("name", [n for n in NAMES if n not in ("mint-apps", "local-voice-assistant", "compare") and not n.startswith(("features", "whats-new"))])
def test_comparisons_say_when_and_where_they_were_checked(name):
    page = built(name)
    note = re.search(r'<p class="src">(.*?)</p>', page, re.S).group(1)
    assert re.search(r"Checked on \d+ \w+ \d{4}", note) and "Not listed" in note
    assert re.search(r'href="https://(?!github\.com/shivatmax)', note)
    table = re.search(r"<table>.*?</table>", page, re.S).group()
    names = [text(h) for h in re.findall(r'<th scope="col"[^>]*>(.*?)</th>', table, re.S)][1:]
    for row in re.findall(r'<tr><th scope="row">.*?</tr>', table, re.S):
        assert re.findall(r'<td data-of="(.*?)"', row) == names, row      # phones show the name in each cell


def test_mint_apps_shows_the_add_ons_of_the_front_page():
    def cards(page):
        return {text(h) for h in re.findall(r'<article class="ad\b.*?<h3>(.*?)</h3>', page, re.S)}
    page = built("mint-apps")
    shown = cards(page)
    assert shown == {c for c in cards((GUIDE / "index.html").read_text()) if c.startswith("Mint ")}
    assert {text(r) for r in re.findall(r'<tr><th scope="row">(.*?)</th>', page)} == shown


def test_first_row_keeps_its_name_on_phones():
    """landing.css empties the first box's ::before for the notch corners; on phones that box shows the app's name."""
    css = (GUIDE / "assets/pages.css").read_text()
    rule = re.search(r"\.pg \.cmp tbody tr:first-child \.c1::before\{([^}]*)\}", css)
    assert rule and "content:attr(data-of)" in rule.group(1)


@pytest.mark.parametrize("name", ["index", *NAMES])
def test_the_install_buttons_have_somewhere_to_go_without_the_script(name):
    """assets/install.js copies the line; without it a button goes to #get, where the line is. Both have the same line."""
    page = built(name) if name != "index" else (GUIDE / "index.html").read_text()
    up = "../" * name.count("/")
    buttons = re.findall(r"<a [^>]*data-install[^>]*>", page)
    assert len(buttons) == 2 and all('href="#get"' in b for b in buttons)
    assert f'src="{up}assets/install.js"' in page
    script = (GUIDE / "assets/install.js").read_text()
    line = re.search(r"LINE = '(.*?)'", script).group(1)
    here = page[page.index('id="get"'):]
    assert line == "".join(html.unescape(re.sub(r"<[^>]+>", "", re.search(r"<code>(.*?)</code>", here, re.S).group(1))))
