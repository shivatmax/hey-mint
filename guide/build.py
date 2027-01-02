# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Build the guide: guide/src/index.html -> guide/index.html, and the docs:
guide/src/docs.html + guide/src/docs/*.html -> guide/docs.html (the overview) and one page per
docs group, guide/docs/<slug>.html. Also the search index (assets/docs-index.js), the sitemap,
robots.txt, _redirects (the old one-page-per-topic addresses point into the docs), _headers (what a page may load and
run; Cloudflare sends it with every page) and 404.html (without that file Cloudflare answers every wrong address with
the front page, which a search engine takes for copies of it).

Each top-level source page starts with a JSON comment: <!--{"title": ..., "description": ..., "hello": ...}-->
Shortcuts inside pages:
  {{video NAME | caption}}     a looping clip from media/NAME.mp4 (poster media/NAME.jpg)
  {{video NAME 360 | caption}} the same, shown at most 360 px wide
  {{shot NAME 300 | caption}}  a still picture from media/fa/NAME-light.webp and NAME-dark.webp (shown by the visitor's theme)
  {{orb}}                      the orb's face (eyes, mouth, cheeks, brows, shades, hands)
  {{voices}} {{tools}}         the 30 voices and the tool table, from the code and docs/usage.md
  {{setting KEY | what it does}}   a settings.json row; the default comes from mint/core/prefs.py DEFAULTS
  {{env NAME | what it does}}      an environment-variable row; the default comes from the code when it is a literal
  {{download}} {{repo}} {{agent_speed}}
  {{yes}}                      a tick and "Yes", in a comparison table
  {{addons}}                   the add-on cards of the landing page
  {{pic peek}}                 the drawing on that Mint app's card, large
  {{pals peek quit windows}}   the cards of those Mint apps
  {{steps Mint Peek | ...}}    how to get that app, in three steps; the text is the third one
  {{releases 12}}              the newest releases that brought something new, from CHANGELOG.md
The pages people reach from a search (guide/src/pages/*.html -> guide/<name>.html) say their headline, lead and hero
colour in the JSON comment too; SEARCH_PAGES below is their order.
Docs sections are <section id=... data-group="Group">. Each group is one page (DOC_PAGES below says its
address, title and blurb, in reading order); a new group gets a page of its own automatically. Links
between sections are written as href="#id" (or "docs#id" on the landing page) and point at the right
page in the built site.
"""
import base64
import hashlib
import html
import json
import re
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

SITE = "https://hey-mint.pages.dev/"          # Cloudflare Pages (clean URLs: /docs, /docs/start)
REPO = "https://github.com/shivatmax/hey-mint"
DOWNLOAD = REPO + "/releases/latest"
NAME = "Hey Mint"
OG_ALT = ("“Your notch woke up”, written in a giant black notch on mint green, with Hey Mint's round face peeking out "
          "below it and four coloured tabs hanging beside it.")
# The docs pages, in reading order: data-group -> (address under docs/, title, blurb, sections shown first).
DOC_PAGES = [
    ("Start", "start", "Get started",
     "Install Hey Mint, talk to it, read the orb, try notch mode, and learn the shortcuts and dictation.", ()),
    ("Using Hey Mint", "using", "Using Hey Mint",
     "Apps, clicking and typing, files, the browser, the clipboard, meeting notes, videos, documents, pictures, "
     "music, the Apple apps, automations and more.", ()),
    ("From anywhere", "remote", "From anywhere",
     "Use your Mac from anywhere: your own Telegram bot, a Google Meet that shares your screen, or plain email.", ()),
    ("Agents", "agents", "Agents",
     "Background agents for big jobs, the critters that show them, several jobs at once, Claude Code and Codex in "
     "the notch, and the ChatGPT and Claude apps.", ("agents", "critters", "parallel", "claude-mode", "agent-checks", "agent-apps")),
    ("Learning", "learning", "Memory and learning",
     "What Hey Mint remembers about you, the journal of what happened when, the skills it learns, and teaching it a task "
     "by showing it once.", ("memory", "history", "skills", "teach")),
    ("Personality", "personality", "Personality and voices",
     "Give Hey Mint a personality in one line, see its expressions and tricks, and pick one of 30 voices.", ()),
    ("Your voice", "voice", "Your voice",
     "The wake word, training Hey Mint on your voice, and the voice lock that keeps other voices out.", ()),
    ("Safety", "safety", "Safety and privacy",
     "The guard that asks before anything is deleted or changed, why pages and emails can't give Hey Mint orders, undo, "
     "and what stays on your Mac.", ()),
    ("Settings", "settings", "Settings and updates",
     "Every page of Settings, and how Hey Mint updates itself safely.", ()),
    ("Configuration", "configuration", "Configuration",
     "Every setting with its default and what it does, the files Hey Mint keeps them in, and the environment variables "
     "for keys and models.", ()),
    ("Troubleshooting", "troubleshooting", "Troubleshooting",
     "Fixes for common problems, where the log and your files are, and how to report a bug.", ("help", "logs", "report")),
    ("Architecture", "architecture", "Architecture",
     "How Hey Mint is built: the big picture, the packages, how a request flows, the helper apps, safety by "
     "construction, and every tool.", ("arch-overview", "arch-packages", "arch-flow", "arch-helpers", "arch-safety", "tools")),
]
# What a search result calls each docs page (its <title>); a page that isn't here is "<title> · Hey Mint docs".
DOC_TITLES = {
    "start": "Install Hey Mint, the voice assistant for Mac · Docs",
    "using": "Control Mac apps, files and the web by voice · Hey Mint docs",
    "remote": "Control your Mac from your phone with Telegram · Hey Mint docs",
    "agents": "AI agents and Claude Code in the Mac notch · Hey Mint docs",
    "learning": "A Mac assistant that remembers and learns · Hey Mint docs",
    "personality": "Personality and 30 voices for your Mac assistant · Hey Mint",
    "voice": "Wake word and voice lock on the Mac · Hey Mint docs",
    "safety": "Safety and privacy: what stays on your Mac · Hey Mint docs",
    "settings": "Hey Mint settings and updates, page by page · Docs",
    "configuration": "Configuration: every Hey Mint setting and its default",
    "troubleshooting": "Hey Mint not working? Fixes for common problems",
    "architecture": "How Hey Mint works: the architecture of a Mac voice agent",
}
# The pages for what people search for: guide/src/pages/<name>.html -> /<name>. The first ones are in every footer.
SEARCH_PAGES = ("skydive-alternative", "local-voice-assistant", "wispr-flow-alternative", "granola-alternative", "notch-app", "mint-apps",
                "compare", "features", "whats-new")
# One page per Mint app (/mint-apps/<name>), linked from its card on the front page and on /mint-apps, ...
APP_PAGES = ("face-id", "peek", "quit", "windows", "switches", "widgets", "compress", "video", "studio", "drops", "shots", "touch",
             "clean", "sketch", "sound", "keyboard", "ports", "clipboard", "files")
# ... and one per app people ask about most (/compare/<name>), linked from /compare.
COMPARE_PAGES = ("superwhisper", "macwhisper", "otter", "raycast", "siri", "notchnook", "alcove", "alfred", "apple-dictation",
                 "voiceink", "fathom", "chatgpt")
# What Hey Mint does (/features/<name>, linked from /features), when no page above is about it already.
FEATURE_PAGES = ("voice-control", "from-your-phone", "coding-agents", "automations", "teach", "your-notch", "documents")
# The big releases and the launch (/whats-new/<name>, linked from /whats-new); each has a "date" in its comment.
# Only for a release that has something to show: /whats-new lists the others by itself, from CHANGELOG.md.
NEWS_PAGES = ("launch", "search-everything", "drop-to-open", "runs-on-your-mac", "studio-shots-sketch-sound")
FOUND_PAGES = SEARCH_PAGES + tuple(f"mint-apps/{n}" for n in APP_PAGES) + tuple(f"compare/{n}" for n in COMPARE_PAGES)
FOUND_PAGES += tuple(f"features/{n}" for n in FEATURE_PAGES) + tuple(f"whats-new/{n}" for n in NEWS_PAGES)
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
START = "pick a free Gemini key or “Run on this Mac”"      # (a page may have its own "need" and "start")
# Who makes it: the same addresses in the footer (rel="me") and in the data search engines read.
MAKER = {"@type": "Person", "name": "Shiv Awasthi", "url": "https://github.com/shivatmax",
         "sameAs": ["https://github.com/shivatmax", "https://www.linkedin.com/in/shivawasthi/", "https://x.com/ShivAwasthi007"]}
NEED = "Free, with a free Gemini API key or no key at all."
# Old addresses (one page per topic) -> the section that content lives in now.
MOVED = {"talking": "talking", "orb": "orb", "doing": "doing", "showing": "showing", "personality": "personality",
         "agents": "agents", "learning": "memory", "voice": "voice", "settings": "settings", "reference": "help"}

ORB = ('<span class="face"><span class="eyes"><span class="eye"></span><span class="eye"></span></span>'
       '<span class="mouth"></span><span class="cheek l"></span><span class="cheek r"></span>'
       '<span class="brows"></span><span class="shades"></span></span>'
       '<span class="hand l"></span><span class="hand r"></span>')


def voices():
    from mint.tools.extra import VOICES
    from mint.voice.voices import GENDER
    return "".join(f"<span>{v} <i>{html.escape(GENDER.get(v, ''))} · {html.escape(d)}</i></span>" for v, d in VOICES.items())


def tools():
    rows = []
    for line in (ROOT / "docs" / "usage.md").read_text().splitlines():
        m = re.match(r"\| `(\w+)` \| ([^|]*) \| (.*) \|$", line)
        if m:
            name, _args, what = m.groups()
            rows.append(f"<tr><td><code>{name}</code></td><td>{html.escape(what.strip()).replace('`', '')}</td></tr>")
    return "\n".join(rows)


# ---------- the configuration page: settings.json and the environment, checked against the code ----------

DOCUMENTED_SETTINGS = set()


def pref_defaults() -> dict:
    from mint.core.prefs import DEFAULTS
    return DEFAULTS


def shown(value) -> str:
    """A default as the configuration table shows it."""
    if value is True:
        return "on"
    if value is False:
        return "off"
    if value is None or value == "" or value == []:
        return "<i>empty</i>"
    if isinstance(value, list):
        items = ", ".join(f"<code>{html.escape(str(v))}</code>" for v in value[:3])
        return items + (f" and {len(value) - 3} more" if len(value) > 3 else "")
    return f"<code>{html.escape(str(value))}</code>"


def setting(m):
    key, what = m.group(1), m.group(2).strip()
    value, found = pref_defaults(), True
    for part in key.split("."):
        if isinstance(value, dict) and part in value:
            value = value[part]
        else:
            found = False
    if not found:
        print(f"  warning: {{{{setting {key}}}}} is not in mint/core/prefs.py DEFAULTS (default shown as empty)")
        value = None
    DOCUMENTED_SETTINGS.add(key.split(".")[0])
    return (f'<tr id="set-{key.replace(".", "-").replace("_", "-")}"><td><code>{key}</code></td>'
            f'<td>{shown(value)}</td><td>{what}</td></tr>')


_SOURCE = []


def code_text() -> str:
    if not _SOURCE:
        _SOURCE.append("\n".join(p.read_text(errors="ignore") for p in sorted((ROOT / "mint").rglob("*.py"))))
    return _SOURCE[0]


def env(m):
    name, what = m.group(1), m.group(2).strip()
    text = code_text()
    if name not in text:
        print(f"  warning: {{{{env {name}}}}}: no file in mint/ mentions it any more")
    d = re.search(r"""(?:environ\.get|getenv)\(\s*["']%s["']\s*,\s*["']([^"']+)["']""" % name, text)
    default = f"<code>{html.escape(d.group(1))}</code>" if d else "<i>not set</i>"
    return f'<tr id="env-{name.lower().replace("_", "-")}"><td><code>{name}</code></td><td>{default}</td><td>{what}</td></tr>'


def media(name):
    poster = HERE / "media" / f"{name}.jpg"
    assert (HERE / "media" / f"{name}.mp4").exists() and poster.exists(), f"missing media/{name}"
    return Image.open(poster).size


def video(m):
    name, width, cap = m.group(1), m.group(2), (m.group(3) or "").strip()
    w, h = media(name)
    shown_w = int(width) if width else round(w * 0.75)          # about 1.5 pixels per point: sharp on Retina
    label = html.escape(re.sub("<[^>]+>", "", cap) or name)
    tag = (f'<div class="frame" style="--w:{shown_w}px"><video src="media/{name}.mp4" poster="media/{name}.jpg" '
           f'width="{w}" height="{h}" style="--ar:{w}/{h}" preload="none" muted loop playsinline aria-label="{label}"></video></div>')
    return f'<figure class="clip">{tag}<figcaption>{cap}</figcaption></figure>' if cap else tag


def shot(m):
    name, width, cap = m.group(1), m.group(2), (m.group(3) or "").strip()
    sizes = {}
    for theme in ("light", "dark"):
        f = HERE / "media" / "fa" / f"{name}-{theme}.webp"
        assert f.exists(), f"missing media/fa/{name}-{theme}.webp"
        sizes[theme] = Image.open(f).size
    w, h = sizes["light"]
    label = html.escape(re.sub("<[^>]+>", "", cap) or name)
    tag = (f'<div class="frame" style="--w:{int(width) if width else round(w / 2)}px"><picture>'
           f'<source srcset="media/fa/{name}-dark.webp" media="(prefers-color-scheme: dark)">'
           f'<img src="media/fa/{name}-light.webp" width="{w}" height="{h}" loading="lazy" alt="{label}"></picture></div>')
    return f'<figure class="clip">{tag}<figcaption>{cap}</figcaption></figure>' if cap else tag


YES = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 10.5l4 4L16.5 6"/></svg>Yes'


def addons() -> str:
    """The landing page's cards of the add-ons you can install, without "Make your own"."""
    page = (HERE / "src" / "index.html").read_text()
    cards = [c for c in re.findall(r'<article class="ad\b.*?</article>', page, re.S) if "ad-make" not in c]
    return '<div class="ad-grid">' + "\n".join(cards) + "</div>"


def card_of(name: str) -> str:
    """The front page's card of one Mint app."""
    page = (HERE / "src" / "index.html").read_text()
    found = [c for c in re.findall(r'<article class="ad\b.*?</article>', page, re.S) if f'href="mint-apps/{name}"' in c]
    if len(found) != 1:
        raise SystemExit(f"the front page has no card that links to mint-apps/{name}")
    return found[0]


def pic(m) -> str:
    """{{pic NAME}}: that card's drawing, large."""
    drawing = re.search(r'<div class="ad-pic.*?(?=\s*<h3)', card_of(m.group(1)), re.S).group(0)
    return f'<div class="pg-pic">{drawing}</div>'


def pals(m) -> str:
    """{{pals NAME NAME NAME}}: the cards of apps that go well with this one."""
    return '<div class="ad-grid">' + "\n".join(card_of(n) for n in m.group(1).split()) + "</div>"


def steps(m) -> str:
    """{{steps Mint Peek | the third step}}: how to get one Mint app, the same three steps on every app's page."""
    name, use = m.group(1).strip(), m.group(2).strip()
    return ('<section class="pg-row" id="how"><div class="wrap pg-steps"><h2>Three steps, no account.</h2><ol>'
            '<li><b>Get Hey Mint</b>Paste one line into Terminal, or run <code>brew install --cask shivatmax/tap/hey-mint</code>.</li>'
            f'<li><b>Add {name}</b>Settings ▸ Mint apps ▸ Get more ▸ Install. Or say “install {name}”.</li>'
            f'<li><b>Use it</b>{use}</li></ol></div></section>')


def releases(m) -> str:
    """{{releases 12}}: the newest releases with something new in them (x.y.0), from CHANGELOG.md, each with its first points."""
    rows = []
    for part in re.split(r"(?m)^## (?=\d)", (ROOT / "CHANGELOG.md").read_text())[1:]:
        head = re.match(r"(\d+\.\d+)\.0 \((\d{4})-(\d\d)-(\d\d)\)", part)
        points = [" ".join(p.split()) for p in re.findall(r"^- \*\*(.+?)\*\*", part, re.M | re.S)][:3]
        if not head or not points:
            continue
        number, year, month, day = head.groups()
        says = " ".join(p.rstrip(":,") + ("" if p[-1] in ".!?" else ".") for p in points)
        says = re.sub(r"\[([^\]]*)\]\([^)]*\)|[*`]", lambda x: x.group(1) or "", says)
        rows.append(f'<li><b><a href="{REPO}/blob/main/CHANGELOG.md#{number.replace(".", "")}0-{year}-{month}-{day}">{number}</a></b><span>{int(day)} {MONTHS[int(month) - 1]} {year}</span>'
                    f"<p>{html.escape(says)}</p></li>")
    return ('<section class="pg-row"><div class="wrap"><div class="cmp-head"><h2>Release by release.</h2></div><ul class="pg-log">'
            + "\n".join(rows[:int(m.group(1))]) + "</ul></div></section>")


def expand(text):
    text = re.sub(r"\{\{releases (\d+)\}\}", releases, text)
    text = re.sub(r"\{\{steps ([^|}]+)\|(.*?)\}\}", steps, text, flags=re.S)
    text = re.sub(r"\{\{pic ([\w-]+)\}\}", pic, text)
    text = re.sub(r"\{\{pals ([\w -]+)\}\}", pals, text)
    if "{{addons}}" in text:
        text = text.replace("{{addons}}", addons())
    text = text.replace("{{yes}}", YES)
    speed = json.loads((HERE / "media" / "agent.json").read_text()).get("speed", 2)
    for key, value in (("orb", ORB), ("download", DOWNLOAD), ("repo", REPO), ("agent_speed", str(speed))):
        text = text.replace("{{" + key + "}}", value)
    text = re.sub(r"\{\{video ([\w-]+)(?: (\d+))?\s*(?:\|(.*?))?\}\}", video, text, flags=re.S)
    text = re.sub(r"\{\{shot ([\w-]+)(?: (\d+))?\s*(?:\|(.*?))?\}\}", shot, text, flags=re.S)
    text = re.sub(r"\{\{setting ([\w.]+)\s*\|(.*?)\}\}", setting, text, flags=re.S)
    text = re.sub(r"\{\{env ([A-Z0-9_]+)\s*\|(.*?)\}\}", env, text, flags=re.S)
    if "{{voices}}" in text:
        text = text.replace("{{voices}}", voices())
    if "{{tools}}" in text:
        text = text.replace("{{tools}}", tools())
    return text


HEAD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{full_title}</title><meta name="description" content="{desc}">
<link rel="canonical" href="{url}"><meta name="theme-color" content="#F3F6FB" media="(prefers-color-scheme: light)"><meta name="theme-color" content="#0D1219" media="(prefers-color-scheme: dark)">
<link rel="icon" href="{root}assets/favicon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="{root}assets/og.png">
<meta property="og:type" content="website"><meta property="og:site_name" content="Hey Mint">
<meta property="og:title" content="{full_title}"><meta property="og:description" content="{desc}">
<meta property="og:url" content="{url}"><meta property="og:image" content="{site}assets/og.png">
<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{og_alt}">
<meta name="author" content="Shiv Awasthi"><meta name="twitter:creator" content="@ShivAwasthi007">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{full_title}">
<meta name="twitter:description" content="{desc}"><meta name="twitter:image" content="{site}assets/og.png">
<meta name="twitter:image:alt" content="{og_alt}">
{jsonld}
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,400;12..96,600;12..96,800&family=Atkinson+Hyperlegible:ital,wght@0,400;0,700;1,400&family=JetBrains+Mono:wght@400;600;700&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{root}assets/guide.css"><link rel="stylesheet" href="{root}assets/mint.css"></head>
<body data-hello="{hello}" data-page="{page}" data-doc="{doc}" data-root="{root}">
<header class="top"><div class="top-in"><a class="brand" href="{home}"><span class="dot"></span>Hey Mint</a>
<nav aria-label="Site"><a href="{root}docs"{docs_on}>Docs</a><a href="{repo}">GitHub</a><a class="btn primary small" href="{root}docs/start">Install</a></nav></div></header>
"""

TAIL = """<footer><span>Hey Mint · open-source voice assistant for macOS · GPL-3.0</span><span class="grow"></span>
<a href="{root}docs">Docs</a><a href="{repo}">GitHub</a><a href="{repo}/releases">Releases</a><a href="{repo}/blob/main/docs/development.md">Contribute</a></footer>
<div class="bubble" id="bubble" role="status" aria-live="polite"></div>
<div class="buddy" aria-hidden="true"><div class="body"><button class="orb" tabindex="-1" aria-label="The page's Hey Mint. Poke it.">{orb}</button></div></div>
{extra}<script src="{root}assets/guide.js"></script><script src="{root}assets/critters.js"></script>
</body></html>"""

# The landing page has its own look (assets/landing.css, assets/landing.js; see docs/landing-design.md).
LANDING_HEAD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<script>(function(d){{var t;try{{t=localStorage.getItem('mint-theme')}}catch(e){{}}d.classList.add('js');
if(t)d.dataset.theme=t;addEventListener('load',function(){{window.PageMint||d.classList.remove('js')}})}})(document.documentElement)</script>
<title>{full_title}</title><meta name="description" content="{desc}">
<link rel="canonical" href="{url}"><meta name="theme-color" content="#000000">
<link rel="icon" href="assets/favicon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="assets/og.png">
<meta property="og:type" content="website"><meta property="og:site_name" content="Hey Mint">
<meta property="og:title" content="{full_title}"><meta property="og:description" content="{desc}">
<meta property="og:url" content="{url}"><meta property="og:image" content="{site}assets/og.png">
<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{og_alt}">
<meta name="author" content="Shiv Awasthi"><meta name="twitter:creator" content="@ShivAwasthi007">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{full_title}">
<meta name="twitter:description" content="{desc}"><meta name="twitter:image" content="{site}assets/og.png">
<meta name="twitter:image:alt" content="{og_alt}">
{jsonld}
<link rel="preload" href="assets/fonts/schibsted-grotesk.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="assets/mint.css"><link rel="stylesheet" href="assets/landing.css">
<noscript><style>[data-copy]{{display:none}}</style></noscript></head>
<body>
<a class="skip" href="#main">Skip to the page</a>
<header class="bezel"><div class="bezel-in"><a class="brand" href="./">Hey Mint</a>
<nav aria-label="Site"><a href="#notch">Notch</a><a href="#hands">Hands</a><a href="#crew">Crew</a><a href="#add-ons">Add-ons</a><a href="#compare">Compare</a><a href="docs">Docs</a></nav>
<span class="gap"></span>
<a class="b-star" href="{repo}" data-star><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.2l3 6.300 6.900.9-5.100 4.800 1.300 6.800L12 17.700 5.900 21l1.300-6.800L2.100 9.400l6.900-.9z"/></svg><span>Star on GitHub</span></a>
<a class="b-get" href="#get" data-install><span>Install<i> on your Mac</i></span></a></div></header>
<div class="lip island" data-island="lip"><svg class="shape" aria-hidden="true"><path/></svg>
<div class="pane lip-closed" data-name="closed"><button type="button" data-open><span class="orb-slot" data-slot="lip"></span><span>Ask this page</span></button></div>
<div class="pane lip-open" data-name="open"><span class="orb-slot" data-slot="talk"></span><p class="reply" data-reply aria-live="polite">What should I do?</p>
<div class="yesno" data-yesno hidden><button type="button" data-yes>Yes, go</button><button type="button" data-no>No</button></div>
<form class="ask" data-ask autocomplete="off"><label class="vh" for="ask-lip">Ask this page to do something</label>
<input id="ask-lip" type="text" name="q" placeholder="compare, show numbers, lights off" enterkeyhint="go" autocapitalize="off" spellcheck="false"><button type="submit">Do it</button></form></div></div>
<main id="main">
"""

LANDING_TAIL = """</main>
<footer class="end"><div class="wrap">
<div class="mark" aria-label="Hey Mint" role="img">{letters}</div>
<div class="end-grid"><ul><li><a href="docs/start">Install</a></li><li><a href="docs">Docs</a></li><li><a href="whats-new">What's new</a></li></ul>
<ul><li><a href="{repo}">GitHub</a></li><li><a href="{repo}/issues">Report a problem</a></li><li><a href="{repo}/blob/main/CONTRIBUTING.md">Contribute</a></li></ul>
<ul><li><a href="docs/safety">Safety and privacy</a></li><li><a href="{repo}/blob/main/LICENSE">GPL-3.0 licence</a></li><li><a href="https://youtu.be/dmxK-wFhuow">Launch film</a></li></ul>
<ul>{more}</ul>
<p>The notch in Hey Mint grew out of <a href="https://github.com/TheBoredTeam/boring.notch">Boring Notch</a>, also GPL-3.0. Thank you. Skydive, ChatGPT, Claude, Gemini and the other names belong to their owners, who have nothing to do with this page.</p></div>
<p class="seen"><a href="https://www.opensourcealternatives.to"><img src="https://www.opensourcealternatives.to/badge-osa.svg" alt="As seen on Open Source Alternatives" width="378" height="28" loading="lazy"></a>
<a href="https://macappindex.com/apps/hey-mint?ref=badge" target="_blank" title="Hey Mint on Mac App Index"><img class="b-index" src="https://macappindex.com/apps/hey-mint/badge.svg?theme=dark&amp;height=40" alt="Hey Mint on Mac App Index" width="160" height="40" loading="lazy"></a>
<a href="https://www.trymacapps.com" target="_blank" rel="noopener"><img class="b-try" src="https://www.trymacapps.com/badge-dark.png" alt="Featured on TryMacApps" width="120" height="40" loading="lazy"></a></p>
<p class="maker">Made by Shiv Awasthi <a rel="me author" href="https://www.linkedin.com/in/shivawasthi/" aria-label="Shiv Awasthi on LinkedIn">LinkedIn</a> <a rel="me author" href="https://github.com/shivatmax" aria-label="Shiv Awasthi on GitHub">GitHub</a> <a rel="me author" href="https://x.com/ShivAwasthi007" aria-label="Shiv Awasthi on X">X</a></p>
<p class="copy">© 2026 shivatmax and the Hey Mint contributors</p></div></footer>
<dialog class="cinema" data-cinema aria-label="The launch film"><button type="button" data-close>Close</button><video controls playsinline preload="none" poster="media/film.jpg" src="media/film.mp4?v=4"></video></dialog>
<script src="assets/install.js"></script><script src="assets/landing.js"></script><script src="assets/critters.js"></script>
</body></html>"""

# The search pages: the landing page's look and head, without its script (nothing on them needs it).
PAGE_HEAD = (LANDING_HEAD[:LANDING_HEAD.index("<script>")]
             + """<script>(function(d){{try{{var t=localStorage.getItem('mint-theme');if(t)d.dataset.theme=t}}catch(e){{}}}})(document.documentElement)</script>
"""
             + LANDING_HEAD[LANDING_HEAD.index("<title>"):LANDING_HEAD.index("</head>")]
             + """<link rel="stylesheet" href="assets/pages.css"></head>
<body class="pg">
<a class="skip" href="#main">Skip to the page</a>
<header class="bezel"><div class="bezel-in"><a class="brand" href="./">Hey Mint</a>
<nav aria-label="Site"><a href="features">Features</a><a href="mint-apps">Mint apps</a><a href="compare">Compare</a><a href="docs">Docs</a></nav>
<span class="gap"></span>
<a class="b-get" href="#get" data-install><span>Install<i> on your Mac</i></span></a></div></header>
<main id="main">
<section class="pg-hero f-{field}"><div class="hero-notch island"><h1>{h1}</h1><p class="lead">{lead}</p>
<p class="pg-line">Install it: paste this into Terminal</p>
<div class="cmd"><code>curl -fsSL https://hey-mint.pages.dev/<wbr><span class="nb">install.sh | bash</span></code><button type="button" data-copy>Copy</button></div>
<div class="pg-get"><a class="btn dark" href="{download}" data-download>Or download it</a><a class="btn dark" href="{repo}">See the code</a></div>
<p class="pg-need">{need} macOS 14.2+, Apple silicon.</p>
<div class="orb-slot"><span class="orb" aria-hidden="true">{orb}</span></div></div></section>
""")
PAGE_TAIL = """<section class="start" id="get"><div class="start-notch island"><div class="start-in">
<div class="start-text"><h2>Say hey.</h2><p class="lead">Paste this line into Terminal, {start}, say “Hey Mint”.</p>
<div class="cmd"><code>curl -fsSL https://hey-mint.pages.dev/<wbr><span class="nb">install.sh | bash</span></code><button type="button" data-copy>Copy</button></div>
<p class="line">Rather download it? Drag it to Applications. The first time, macOS wants one extra yes: <b>Open Anyway</b> in Privacy &amp; Security.</p></div>
<div class="pg-end"><a class="btn" href="#get" data-install>Install on your Mac</a><a class="btn dark" href="docs/start">Read how to install it</a></div></div></div></section>
""" + LANDING_TAIL[:LANDING_TAIL.index("<dialog")] + """<script src="assets/install.js"></script><script src="assets/pages.js"></script>
</body></html>"""

SECTION = re.compile(r'<section id="([\w-]+)" data-group="([^"]+)">\s*<h2>(.*?)</h2>(.*?)</section>', re.S)


def plain(fragment: str) -> str:
    return html.unescape(re.sub("<[^>]+>", "", fragment)).strip()


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def ld(data: dict) -> str:
    return '<script type="application/ld+json">' + json.dumps(data, ensure_ascii=False) + "</script>"


def source(path: Path) -> tuple[dict, str]:
    """A page source: its JSON comment, and the rest."""
    raw = path.read_text()
    m = re.match(r"\s*<!--(\{.*?\})-->", raw, re.S)
    return json.loads(m.group(1)), raw[m.end():]


def faq_ld(body: str) -> str:
    """The questions on a page (<summary> and the <p> after it) as FAQPage data."""
    asked = re.findall(r"<summary>(.*?)</summary>\s*<p>(.*?)</p>", body, re.S)
    return "\n" + ld({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": plain(q), "acceptedAnswer": {"@type": "Answer", "text": plain(a)}} for q, a in asked]})


def name_cells(body: str) -> str:
    """Each cell of a comparison says whose it is (data-of), for phones, where the table's head is out of sight."""
    def table(m):
        names = [plain(h) for h in re.findall(r"<th scope=\"col\"[^>]*>(.*?)</th>", m.group(0), re.S)][1:]

        def row(r):
            mine = iter(names)
            return re.sub(r"<td\b", lambda _: f'<td data-of="{html.escape(next(mine))}"', r.group(0))
        return re.sub(r"<tr><th scope=\"row\">.*?</tr>", row, m.group(0), flags=re.S)
    return re.sub(r"<table>.*?</table>", table, body, flags=re.S)


def crumbs(*items) -> str:
    return ld({"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": name, "item": url} for i, (name, url) in enumerate(items)]})


def relink(text: str, depth: int, here: str | None, where: dict, hashes: bool = False) -> str:
    """Make a page's links work from where it is built: guide/ (depth 0) or guide/docs/ (depth 1).
    href="docs#id" (and, on docs pages or with `hashes`, href="#id") go to the page that has that section now."""
    up = "../" * depth

    def nest(m):
        attr, url = m.group(1), m.group(2)
        if not depth or re.match(r"[a-zA-Z][\w+.-]*:|#|/|\{", url):
            return m.group(0)
        return f'{attr}="{up}{url[2:] if url.startswith("./") else url}"'

    def anchor(m):
        target = m.group(2)
        page = where.get(target)
        if page is None:
            print(f"  warning: a link points at #{target}, which no docs section has")
            return m.group(0)
        if depth:
            return f'href="{"" if page == here else page}#{target}"'
        return f'href="docs/{page}#{target}"'

    text = re.sub(r'\b(href|src|srcset|poster)="([^"]*)"', nest, text)
    text = re.sub(r'href="(%sdocs)#([\w-]+)"' % re.escape(up), anchor, text)
    if depth or hashes:
        text = re.sub(r'href="(#)([\w-]+)"', lambda m: m.group(0) if where.get(m.group(2)) == here else anchor(m), text)
    return text


def deeper(page: str) -> str:
    """A whole page written for guide/, made to work one folder down (guide/mint-apps/, guide/compare/)."""
    def up(m):
        attr, url = m.group(1), m.group(2)
        if re.match(r"[a-zA-Z][\w+.-]*:|#|/", url):
            return m.group(0)
        return f'{attr}="../{url[2:] if url.startswith("./") else url}"'
    scripts = re.split(r"(<script\b[^>]*>.*?</script>)", page, flags=re.S)
    return "".join(part if i % 2 and " src=" not in part[:part.index(">")] else re.sub(r'\b(href|src|srcset|poster)="([^"]*)"', up, part)
                   for i, part in enumerate(scripts))


def side(pages, here: str | None, root: str, sections=()) -> str:
    """The docs menu: search, every page (this one marked), and this page's sections."""
    cur = ' class="cur" aria-current="page"'
    links = [f'<a href="{root}docs"{cur if here is None else ""}>Overview</a>']
    for p in pages:
        links.append(f'<a href="{"" if root else "docs/"}{p["slug"]}"{cur if p["slug"] == here else ""}>'
                     f'{html.escape(p["title"])}</a>')
    out = (f'<aside class="side"><input type="search" id="find" placeholder="Search the docs" aria-label="Search the docs" '
           f'autocomplete="off"><div class="hits" id="hits"></div><nav class="pages" aria-label="Docs pages"><h4>Docs</h4>'
           + "".join(links) + "</nav>")
    if sections:
        out += ('<details class="onpage" open><summary>On this page</summary><nav aria-label="Sections on this page">'
                + "".join(f'<a href="#{sid}">{title}</a>' for sid, title, _ in sections) + "</nav></details>")
    return out + "</aside>"


def pager(prev, nxt) -> str:
    def one(cls, label, p):
        if not p:
            return "<span></span>"
        return f'<a class="{cls}" href="{p[0]}"><small>{label}</small><span>{html.escape(p[1])}</span></a>'
    return f'<nav class="pager" aria-label="Previous and next page">{one("prev", "Previous", prev)}{one("next", "Next", nxt)}</nav>'


def read_docs():
    """The overview's head (everything before the first section) and every docs page with its sections."""
    sources = [HERE / "src" / "docs.html"] + sorted((HERE / "src" / "docs").glob("*.html"))
    raw = sources[0].read_text()
    m = re.match(r"\s*<!--(\{.*?\})-->", raw, re.S)
    meta = json.loads(m.group(1))
    text = expand(raw[m.end():])
    head = text[:text.index("<section")] if "<section" in text else text
    for extra in sources[1:]:
        text += "\n" + expand(extra.read_text())
    known = {group: i for i, (group, *_rest) in enumerate(DOC_PAGES)}
    pages = [{"group": g, "slug": s, "title": t, "blurb": b, "first": f, "sections": []} for g, s, t, b, f in DOC_PAGES]
    for sm in SECTION.finditer(text):
        sid, group, title = sm.group(1), sm.group(2), sm.group(3).strip()
        if group not in known:                                   # a new group: a page of its own, at the end
            print(f"  note: docs group {group!r} is not in DOC_PAGES; it gets docs/{slugify(group)}")
            known[group] = len(pages)
            pages.append({"group": group, "slug": slugify(group), "title": group, "blurb": "", "first": (), "sections": []})
        pages[known[group]]["sections"].append((sid, title, sm.group(0)))
    pages = [p for p in pages if p["sections"]]
    for p in pages:
        first = [s for f in p["first"] for s in p["sections"] if s[0] == f]
        p["sections"] = first + [s for s in p["sections"] if s not in first]
    return meta, head, pages


# Where a page may load each kind of thing from, besides this site. A new badge or service needs its address here:
# the build stops when a page loads something else, because the visitor's browser would refuse it.
ALLOWED = {
    "script-src": ("https://static.cloudflareinsights.com",),            # Cloudflare adds its visit counter to every page
    "style-src": ("'unsafe-inline'", "https://fonts.googleapis.com"),    # (style="..." is all over the pages)
    "font-src": ("https://fonts.gstatic.com",),
    "img-src": ("data:", "https://www.opensourcealternatives.to", "https://macappindex.com", "https://www.trymacapps.com"),
    "media-src": (),
    "connect-src": ("https://api.github.com", "https://cloudflareinsights.com"),     # the newest version; the visit counter
}
INLINE_SCRIPT = re.compile(r"<script\b(?![^>]*\bsrc=)(?![^>]*application/ld\+json)[^>]*>(.*?)</script>", re.S | re.I)
HANDLER = re.compile(r"<[a-z][^<>]*?\s(on[a-z]+)\s*=", re.I)
LOADED = re.compile(r'<(script|img|video|source|iframe)\b[^>]*?\s(?:src|poster)="(https?://[^/"]+)', re.I)


def headers(pages: dict) -> str:
    """The _headers file for these pages (name -> html): only the scripts that are in them now can run, by their sha256."""
    hashes = set()
    for name, page in pages.items():
        for code in INLINE_SCRIPT.findall(page):
            hashes.add("'sha256-" + base64.b64encode(hashlib.sha256(code.encode()).digest()).decode() + "'")
        rest = INLINE_SCRIPT.sub("", page)
        if found := HANDLER.search(rest):
            raise SystemExit(f"{name}: {found[1]}= in a tag would not run (the site's Content-Security-Policy): use a script")
        for tag, address in LOADED.findall(rest):
            kind = {"script": "script-src", "img": "img-src"}.get(tag.lower(), "media-src")
            if address not in ALLOWED[kind] and address + "/" != SITE:
                raise SystemExit(f"{name}: a visitor's browser would not load {address} (add it to ALLOWED, {kind})")
    parts = ["default-src 'self'"]
    for kind, more in ALLOWED.items():
        parts.append(" ".join((kind, "'self'", *more, *(sorted(hashes) if kind == "script-src" else ()))))
    parts += ["object-src 'none'", "base-uri 'none'", "form-action 'self'", "frame-ancestors 'none'"]
    policy = "Content-Security-Policy: " + "; ".join(parts)
    if len(policy) > 1900:                                       # Cloudflare ignores a line over 2,000 characters
        raise SystemExit("the Content-Security-Policy is too long: move an inline script into assets/")
    return "\n  ".join(("/*", policy, "X-Frame-Options: DENY",
                        "Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()",
                        "Strict-Transport-Security: max-age=31536000")) + "\n"


def main():
    written = []
    docs_meta, docs_head, pages = read_docs()
    where = {}                                                   # every id inside a docs section -> its page
    for p in pages:
        for sid, _title, block in p["sections"]:
            for i in re.findall(r'\bid="([\w-]+)"', block):
                if i in where and where[i] != p["slug"]:
                    print(f"  warning: id {i!r} is on two docs pages ({where[i]}, {p['slug']})")
                where.setdefault(i, p["slug"])

    def write(rel, *, full_title, desc, url, jsonld, hello, page, doc, depth, body, extra="", root=None):
        root = "../" * depth if root is None else root
        out = HEAD.format(full_title=html.escape(full_title), desc=html.escape(desc), url=url, site=SITE, jsonld=jsonld,
                          og_alt=html.escape(OG_ALT), hello=html.escape(hello), page=page, doc=doc, root=root,
                          home=root or "./", repo=REPO, download=DOWNLOAD, docs_on=' class="on"' if page == "docs" else "")
        if url is None:                                          # not a page of its own: nothing for a search engine
            out = re.sub(r'<link rel="canonical"[^>]*>', '<meta name="robots" content="noindex">', out)
            out = re.sub(r'<meta property="og:url"[^>]*>', "", out)
        out += body + TAIL.format(orb=ORB, repo=REPO, extra=extra, root=root)
        path = HERE / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(out)
        written.append(rel)

    # ---- the landing page ----
    def letter(i, ch):
        return f'<span style="--i:{i}" class="k{i}"><b>{ch}</b></span>'
    letters = "".join(letter(i, ch) for i, ch in enumerate("HeyMint"))
    found = {slug: source(HERE / "src" / "pages" / f"{slug}.html") for slug in FOUND_PAGES}
    more = "".join(f'<li><a href="{slug}">{html.escape(found[slug][0]["crumb"])}</a></li>' for slug in SEARCH_PAGES if slug != "whats-new")
    meta, raw = source(HERE / "src" / "index.html")
    body = expand(raw)
    desc = meta["description"]
    jsonld = ld({"@context": "https://schema.org", "@type": "SoftwareApplication", "name": NAME,
                 "alternateName": ["Hey Mint for Mac", "Hey Mint assistant"], "operatingSystem": "macOS",
                 "applicationCategory": "UtilitiesApplication", "description": desc, "url": SITE,
                 "downloadUrl": DOWNLOAD, "image": SITE + "assets/og.png",
                 "license": "https://www.gnu.org/licenses/gpl-3.0.html", "codeRepository": REPO,
                 "author": MAKER, "sameAs": [REPO, "https://www.producthunt.com/products/hey-mint"],
                 "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
                 "keywords": "open-source Skydive alternative, voice agent, macOS, notch app, computer use, AI agent, dictation, "
                             "meeting notes, Gemini Live, local AI, local LLM, on-device voice assistant, no API key, open source"})
    jsonld += faq_ld(body)
    page = LANDING_HEAD.format(full_title=html.escape(meta["full_title"]), desc=html.escape(desc), url=SITE, site=SITE,
                               jsonld=jsonld, og_alt=html.escape(OG_ALT), repo=REPO, download=DOWNLOAD)
    page += relink(body, 0, None, where)
    page += LANDING_TAIL.format(repo=REPO, letters=letters, more=more)
    (HERE / "index.html").write_text(page)
    written.append("index.html")

    # ---- the pages people reach from a search ----
    for slug, (meta, raw) in found.items():
        body, url = name_cells(expand(raw)), SITE + slug
        parent = slug.rpartition("/")[0]
        trail = [(NAME, SITE)] + ([(found[parent][0]["crumb"], SITE + parent)] if parent else []) + [(meta["crumb"], url)]
        about = crumbs(*trail) + faq_ld(body)
        if parent == "mint-apps":
            about += "\n" + ld({"@context": "https://schema.org", "@type": "SoftwareApplication", "name": meta["crumb"],
                                "operatingSystem": "macOS 14.2 or later", "applicationCategory": "UtilitiesApplication",
                                "description": meta["description"], "url": url, "downloadUrl": DOWNLOAD, "author": MAKER,
                                "license": "https://www.gnu.org/licenses/gpl-3.0.html", "isPartOf": {"@type": "SoftwareApplication",
                                "name": NAME, "url": SITE, "operatingSystem": "macOS", "applicationCategory": "UtilitiesApplication",
                                "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}},
                                "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}})
        if "date" in meta:                                       # a release or the launch
            about += "\n" + ld({"@context": "https://schema.org", "@type": "Article", "headline": meta["h1"], "description": meta["description"],
                                "datePublished": meta["date"], "author": MAKER, "mainEntityOfPage": url,
                                "image": f"{SITE}assets/share/{slug.replace('/', '-')}.png"})
        page = PAGE_HEAD.format(
            full_title=html.escape(meta["full_title"]), desc=html.escape(meta["description"]), url=url, site=SITE,
            jsonld=about, og_alt=html.escape(OG_ALT), repo=REPO,
            download=DOWNLOAD, field=meta["field"], h1=html.escape(meta["h1"]), lead=html.escape(meta["lead"]), orb=ORB,
            need=meta.get("need", NEED))
        page += relink(body, 0, None, where)
        page += PAGE_TAIL.format(start=meta.get("start", START), repo=REPO, download=DOWNLOAD, letters=letters, more=more)
        share = HERE / "assets" / "share" / f"{slug.replace('/', '-')}.png"       # its own share picture (make_share.py)
        if share.exists():
            page = page.replace(f"{SITE}assets/og.png", f"{SITE}assets/share/{share.name}")
            page = page.replace(html.escape(OG_ALT), html.escape(f"“{meta['h1']}”, written in a black notch, with Hey Mint's round face below it."))
        if parent:
            page = deeper(page)
        (HERE / parent).mkdir(exist_ok=True)
        (HERE / f"{slug}.html").write_text(page)
        written.append(f"{slug}.html")

    # ---- the search index: every page, section, example, and named row (settings, variables, tools) ----
    index = []
    for p in pages:
        index.append({"t": p["title"], "p": p["slug"], "k": "page"})
        for sid, title, block in p["sections"]:
            name = plain(title)
            index.append({"t": name, "h": sid, "p": p["slug"], "k": "section", "w": p["title"]})
            for h3 in re.findall(r"<h3[^>]*>(.*?)</h3>", block, re.S):
                index.append({"t": plain(h3), "h": sid, "p": p["slug"], "w": name, "k": "part"})
            for q in re.findall(r"<q[^>]*>(.*?)</q>", block, re.S):
                index.append({"t": plain(q), "h": sid, "p": p["slug"], "w": name})
            for rid, key in re.findall(r'<tr(?: id="([\w-]+)")?><td><code>([^<]+)</code>', block):
                index.append({"t": plain(key), "h": rid or sid, "p": p["slug"], "w": name, "k": "key"})
    (HERE / "assets" / "docs-index.js").write_text(
        "/* Built by guide/build.py: everything the docs search can find. */\nwindow.MINT_INDEX="
        + json.dumps(index, ensure_ascii=False, separators=(",", ":")) + ";\n")
    search = '<script src="{root}assets/docs-index.js"></script>\n'

    # ---- the overview: docs.html (old #anchors are sent on to their page) ----
    cards = "".join(
        f'<div class="doc-card"><h3><a href="docs/{p["slug"]}">{html.escape(p["title"])}</a></h3>'
        f'<p>{html.escape(p["blurb"])}</p><p class="secs">'
        + " · ".join(f'<a href="docs/{p["slug"]}#{sid}">{title}</a>' for sid, title, _ in p["sections"])
        + "</p></div>" for p in pages)
    overview = (f'<div class="docs">{side(pages, None, "")}<article>{relink(docs_head, 0, None, where, hashes=True)}'
                f'<div class="doc-cards">{cards}</div>'
                f'{pager(None, ("docs/" + pages[0]["slug"], pages[0]["title"]))}</article></div>')
    moved = ("<script>(function(){var m=" + json.dumps(where, separators=(",", ":")) + ";function go(){var h="
             "decodeURIComponent(location.hash.slice(1));if(m[h])location.replace('docs/'+m[h]+'#'+h)}go();"
             "addEventListener('hashchange',go)})()</script>")
    write("docs.html", full_title=docs_meta.get("full_title") or "Docs · Hey Mint", desc=docs_meta["description"],
          url=SITE + "docs", jsonld=crumbs((NAME, SITE), ("Docs", SITE + "docs")) + "\n" + moved,
          hello=docs_meta.get("hello", ""), page="docs", doc="", depth=0, body=overview, extra=search.format(root=""))

    # ---- one page per group ----
    keep = set()
    for i, p in enumerate(pages):
        prev = ("../docs", "Overview") if i == 0 else (pages[i - 1]["slug"], pages[i - 1]["title"])
        nxt = (pages[i + 1]["slug"], pages[i + 1]["title"]) if i + 1 < len(pages) else None
        head = (f'<div class="doc-head"><div class="eyebrow">Docs · {i + 1} of {len(pages)}</div>'
                f'<h1>{html.escape(p["title"])}</h1>' + (f'<p>{html.escape(p["blurb"])}</p>' if p["blurb"] else "") + "</div>")
        sections = "\n\n".join(block for _sid, _title, block in p["sections"])
        body = (f'<div class="docs">{side(pages, p["slug"], "../", p["sections"])}<article>{head}'
                f'{relink(sections, 1, p["slug"], where)}{pager(prev, nxt)}</article></div>')
        url = f'{SITE}docs/{p["slug"]}'
        desc = p["blurb"] or f'{p["title"]}: part of the Hey Mint docs.'
        write(f'docs/{p["slug"]}.html', full_title=DOC_TITLES.get(p["slug"], f'{p["title"]} · Hey Mint docs'), desc=desc, url=url,
              jsonld=crumbs((NAME, SITE), ("Docs", SITE + "docs"), (p["title"], url)),
              hello=docs_meta.get("hello", ""), page="docs", doc=p["slug"], depth=1, body=body,
              extra=search.format(root="../"))
        keep.add(f'{p["slug"]}.html')
    for old in (HERE / "docs").glob("*.html"):                    # pages of groups that no longer exist
        if old.name not in keep:
            old.unlink()

    # ---- the page for a wrong address, shown at any depth: its links start at the top of the site ----
    links = "".join(f'<li><a href="/{to}">{html.escape(name)}</a></li>' for to, name in
                    [("", "The front page"), ("docs/start", "Install Hey Mint"), ("docs", "All the docs"), ("mint-apps", "Mint apps"), ("compare", "Hey Mint next to other apps")])
    write("404.html", full_title="Page not found · Hey Mint", desc="This address isn't on the Hey Mint site.", url=None, jsonld="",
          hello="I looked everywhere. No such page.", page="404", doc="", depth=0, root="/",
          body=f'<main class="lost"><h1>This page isn’t here.</h1><p>The address may be old or have a typo. Try one of these:</p>'
               f'<ul>{links}</ul></main>')

    unlisted = sorted(set(pref_defaults()) - DOCUMENTED_SETTINGS)
    if unlisted:
        print(f"  note: settings not on the Configuration page yet: {', '.join(unlisted)}")

    # The one-line installer (curl -fsSL hey-mint.pages.dev/install.sh | bash) is served from the site.
    for candidate in (HERE.parent / "packaging" / "install.sh", HERE.parent.parent / "publish" / "overlay" / "packaging" / "install.sh"):
        if candidate.exists():
            (HERE / "install.sh").write_text(candidate.read_text())
            break
    today = __import__("datetime").date.today().isoformat()
    addresses = [SITE] + [SITE + slug for slug in FOUND_PAGES] + [SITE + "docs"] + [f'{SITE}docs/{p["slug"]}' for p in pages]
    urls = "".join(f"<url><loc>{u}</loc><lastmod>{today}</lastmod></url>" for u in addresses)
    (HERE / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                      + urls + "</urlset>\n")
    (HERE / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {SITE}sitemap.xml\n")
    (HERE / "_redirects").write_text("".join(f"/{old} /docs/{where[new]}#{new} 301\n/{old}.html /docs/{where[new]}#{new} 301\n"
                                             for old, new in MOVED.items()))
    (HERE / "_headers").write_text(headers({name: (HERE / name).read_text() for name in written}))
    print(f"built {len(written)} pages ({', '.join(written)}); {len(index)} docs entries indexed; "
          f"{len(MOVED)} old addresses redirected")


if __name__ == "__main__":
    main()
