# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The site's landing page (guide/index.html, built from guide/src/index.html by guide/build.py)."""

import html
import json
import re
from pathlib import Path

from mint.core.parts import OPTIONAL

GUIDE = Path(__file__).resolve().parent.parent / "guide"
PAGE = (GUIDE / "index.html").read_text()
SOURCE = (GUIDE / "src/index.html").read_text()
SCRIPT = (GUIDE / "assets/landing.js").read_text()
IDS = re.findall(r'\bid="([^"]+)"', PAGE)

ORB = {"orb", "face", "eyes", "eye", "mouth", "cheek", "l", "r", "brows", "shades", "hand"}


def text(fragment: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", fragment))


def test_the_built_page_is_the_source():
    """Someone changed guide/src and forgot `make guide`."""
    built = " ".join(text(PAGE).split())
    sections = re.findall(r"<section.*?</section>", SOURCE, re.S)
    assert len(sections) >= 9
    for section in sections:
        assert " ".join(text(re.sub(r"\{\{.*?\}\}", " ", section)).split()) in built, section[:60]


def test_ids_are_unique_and_links_inside_the_page_land():
    assert len(IDS) == len(set(IDS))
    for target in re.findall(r'href="#([\w-]+)"', PAGE):
        assert target in IDS, target
    for target in re.findall(r'(?:for|aria-controls|aria-labelledby)="([^"]+)"', PAGE):
        assert target in IDS, target


def test_every_file_and_docs_link_exists():
    urls = re.findall(r'\b(?:src|href|poster)="([^"#][^"]*)"', PAGE)
    for url in urls:
        if re.match(r"[a-z]+:", url) or url == "./":
            continue
        path, _, anchor = url.split("?")[0].partition("#")
        file = GUIDE / path if (GUIDE / path).is_file() else GUIDE / (path + ".html")
        assert file.is_file(), url
        if anchor:
            assert f'id="{anchor}"' in file.read_text(), url


def test_the_script_finds_what_it_looks_for():
    """landing.js reads these at start: one missing hook would stop the whole script."""
    for hook in set(re.findall(r"\$\$?\('\[(data-[\w-]+)[\]=]", SCRIPT)) - {"data-again"}:       # made by the script
        assert re.search(rf"\s{hook}[\s=>]", PAGE), hook
    for name in set(re.findall(r"at_\('([.#][\w-]+)", SCRIPT)):
        attr = "id" if name[0] == "#" else "class"
        assert re.search(rf'{attr}="[^"]*(?<![\w-]){name[1:]}(?![\w-])', PAGE), name


def test_the_comparison_lists_what_mint_does():
    table = re.search(r'<div class="cmp".*?</table>', PAGE, re.S).group()
    rows = re.findall(r"<tr>(.*?)</tr>", table.split("<tbody>")[1], re.S)
    assert len(rows) >= 15
    for row in rows:
        cells = re.findall(r"<td.*?</td>", row, re.S)
        assert len(cells) == 4, row
        assert text(cells[0]).strip() not in ("No", "Not listed"), row
    note = text(re.search(r'<p class="src">.*?</p>', PAGE, re.S).group())
    assert "Not listed" in note and re.search(r"Checked on \d+ \w+ \d{4}", note)       # what it means, and how old it is


def test_questions_are_in_the_structured_data():
    blocks = [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', PAGE, re.S)]
    faq = next(b for b in blocks if b.get("@type") == "FAQPage")
    asked = [text(q).strip() for q in re.findall(r"<summary>(.*?)</summary>", PAGE, re.S)]
    assert [q["name"].strip() for q in faq["mainEntity"]] == asked


def test_content_does_not_need_the_script():
    """`js` is what hides things until they arrive; it goes away again when landing.js didn't run."""
    assert "window.PageMint||d.classList.remove('js')" in PAGE
    assert "window.PageMint =" in SCRIPT
    css = (GUIDE / "assets/landing.css").read_text()
    for rule in re.findall(r"([^{}]*\[data-in[^{}]*)\{[^}]*opacity:0", css):
        assert ".js" in rule, rule


def test_scenes_keep_their_styles_to_themselves():
    """A short class name in a tile once restyled the chat box and a heading elsewhere on the page."""
    scenes = re.findall(r'<a class="t [^>]*data-scene="(\d+)".*?</a>', PAGE, re.S)
    assert len(scenes) >= 9
    for tile in re.finditer(r'<a class="t [^>]*data-scene="(\d+)">(.*?)<span class="cap">', PAGE, re.S):
        steps, scene = int(tile.group(1)), tile.group(2)
        assert not re.search(r'data-(?:hi|step|stage)[=\s>]', scene)                # read elsewhere by landing.js
        for names in re.findall(r'class="([^"]*)"', re.sub(r"<svg.*?</svg>", "", scene, flags=re.S)):
            assert all(n == "sc" or n.startswith("sc-") or n in ORB for n in names.split()), names
        for step in re.findall(r'data-(?:s|until)="(\d+)"', scene):
            assert int(step) <= steps, tile.group(0)[:80]


def test_it_says_what_is_free():
    hero = text(re.search(r'<section class="hero".*?</section>', PAGE, re.S).group())
    assert "free Gemini API key" in hero and "no key at all" in hero
    assert "always Gemini" not in PAGE                     # it also runs on open models on the Mac
    assert "https://aistudio.google.com/apikey" in PAGE


def test_the_page_understands_whole_words():
    """The first pattern that fits wins, as in understand(): "send" is not "end", and "copy" alone copies nothing."""
    rules = re.findall(r"^    \[/(.+?)/, (.*)$", SCRIPT, re.M)
    assert len(rules) > 20

    def answer(request: str) -> str:
        return next((act for rx, act in rules if re.search(rx, request)), "")

    assert "All the way down" not in answer("send an email to sam")
    assert "All the way down" in answer("go to the end")
    assert "t-clip" in answer("does it remember what i copy? the clipboard")
    assert "I copied the line" in answer("copy the install command")
    assert "free Gemini API key" in answer("how much is it")
    assert "no key" in answer("does it work offline") and "no key" in answer("can i use a local model")
    for request in ("open my desktop", "what happens tonight"):
        assert answer(request) == "", request
    assert "theme('dark')" in answer("lights off") and "theme('dark')" in answer("dark mode")
    assert "Going up" in answer("go to the top")


def test_the_docs_link_to_places_on_the_page():
    for page in GUIDE.glob("*.html"):
        for target in re.findall(r'href="\./#([\w-]+)"', page.read_text()):
            assert target in IDS, f"{page.name}: {target}"


def test_connectors_shown_are_connectors():
    from mint.tools import hub
    known = {s.id for s in hub.SERVICES} | {"googledrive"}
    shown = re.findall(r'src="assets/brands/([\w-]+)\.svg"', PAGE)
    assert len(shown) == 8 and set(shown) <= known, set(shown) - known


def test_the_safety_tiles_name_what_leaves_without_connecting_anything():
    """PRIVACY.md: web searches, weather, news and update checks happen with nothing connected."""
    tile = SOURCE.split("What leaves your Mac.")[1].split("</p>")[0].lower()
    for word in ("web searches", "weather", "headlines", "update checks", "codex"):
        assert word in tile, word
    assert "email control" in SOURCE.split("Email stays a draft.")[1].split("</p>")[0].lower()


def test_only_add_ons_people_can_install_are_shown():
    """The front page and the README name add-ons: the ones in mint-apps, and the two that come with the download."""
    real = {json.loads(p.read_text())["name"] for p in (GUIDE.parent / "mint-apps").glob("*/app.json")} | set(OPTIONAL.values())
    page = {text(n).strip() for n in re.findall(r'<article class="ad(?! ad-make)[^"]*".*?<h3>(.*?)</h3>', PAGE, re.S)}
    table = (GUIDE.parent / "README.md").read_text().split("## Add-ons", 1)[1].split("\n## ", 1)[0]
    readme = set(re.findall(r"^\| \*\*(.+?)\*\*", table, re.M))
    assert page == readme and page and page <= real


def test_the_maker_is_the_same_in_the_footer_and_for_search_engines():
    app = next(d for d in map(json.loads, re.findall(r'<script type="application/ld\+json">(.*?)</script>', PAGE, re.S))
               if d["@type"] == "SoftwareApplication")
    assert set(re.findall(r'<a rel="me author" href="([^"]+)"', PAGE)) == set(app["author"]["sameAs"])
    assert len(app["author"]["sameAs"]) == 3
