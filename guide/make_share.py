# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The picture people see when they share one of the search pages: guide/assets/share/<name>.png, 1200 by 630.
The page's headline in the notch, on the page's colour, with the drawing of its Mint app when it has one.
Run after a new page or headline: python guide/make_share.py, then `make guide`. Needs Google Chrome; `--all` redraws every one."""
import hashlib
import html
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, PngImagePlugin

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
OUT = build.HERE / "assets" / "share"
STYLE = """*{transition:none!important;animation:none!important}
html,body{margin:0;width:1200px;height:630px;overflow:hidden}
body{background:var(--field-FIELD);font-family:var(--sans)}
.n{position:absolute;left:60px;right:60px;top:0;height:470px;background:#000;color:#fff;border-radius:0 0 64px 64px;display:grid;align-items:center;padding:24px 64px 34px;box-sizing:border-box}
.n.two{grid-template-columns:1fr 400px;gap:44px}
.n h1{margin:0;font-size:SIZEpx;line-height:.95;letter-spacing:-.05em;font-weight:800;text-wrap:balance}
.n>div:first-child>p{margin:26px 0 0;font-size:28px;white-space:nowrap;font-weight:600;color:#B4C0C6;letter-spacing:-.02em}
.n:not(.two){text-align:center}
.n .pg-pic{border-radius:0 0 34px 34px}.n .pg-pic{container-type:normal}.n .pg-pic .ad-pic{zoom:1.35;height:230px}
.o{position:absolute;left:0;right:0;top:392px;display:grid;place-items:center}.o .orb{display:block;box-shadow:none}
.n.two+.o{right:auto;left:124px;top:436px}.n.two+.o .orb{--s:150px}
"""


def markup(slug: str) -> str:
    meta, _body = build.source(build.HERE / "src" / "pages" / f"{slug}.html")
    folder, _, name = slug.rpartition("/")
    drawing = build.expand("{{pic %s}}" % name) if folder == "mint-apps" and name not in ("clipboard", "files") else ""
    say = f'{meta["crumb"]} · free and open source' if folder == "mint-apps" else "Hey Mint · free and open source"
    size = (88 if len(meta["h1"]) < 24 else 76 if len(meta["h1"]) < 34 else 66) if drawing else (118 if len(meta["h1"]) < 34 else 96)
    return (f'<!doctype html><html lang="en"><meta charset="utf-8"><base href="{build.HERE.as_uri()}/">'
            '<link rel="stylesheet" href="assets/mint.css"><link rel="stylesheet" href="assets/landing.css"><link rel="stylesheet" href="assets/pages.css">'
            f'<style>{STYLE.replace("FIELD", meta["field"]).replace("SIZE", str(size))}</style><body class="pg">'
            f'<div class="n{" two" if drawing else ""}"><div><h1>{html.escape(meta["h1"])}</h1><p>{html.escape(say)}</p></div>{drawing}</div>'
            f'<div class="o"><span class="orb happy">{build.ORB}</span></div></body></html>')


def mark(slug: str) -> str:
    """What the picture was made from, kept in the file: the same mark means it is still right."""
    return hashlib.sha256(markup(slug).replace(build.HERE.as_uri(), "").encode()).hexdigest()[:16]


def path(slug: str) -> Path:
    return OUT / f"{slug.replace('/', '-')}.png"


def current(slug: str) -> bool:
    return path(slug).exists() and Image.open(path(slug)).info.get("made-from") == mark(slug)


def draw(slug: str) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        page, shot = Path(tmp) / "share.html", Path(tmp) / "share.png"
        page.write_text(markup(slug))
        subprocess.run([CHROME, "--headless=new", f"--user-data-dir={tmp}/profile", "--use-mock-keychain", "--no-first-run", "--hide-scrollbars",
                        "--allow-file-access-from-files", "--window-size=1200,630", "--virtual-time-budget=4000", f"--screenshot={shot}", page.as_uri()],
                       check=True, capture_output=True, timeout=60)
        info = PngImagePlugin.PngInfo()
        info.add_text("made-from", mark(slug))
        # 128 colours: flat fields need no more, and the file stays small
        picture = Image.open(shot).convert("RGB")
        assert picture.size == (1200, 630), picture.size
        picture.quantize(128, dither=Image.Dither.NONE).save(path(slug), optimize=True, pnginfo=info)
    return slug


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    todo = [s for s in build.FOUND_PAGES if "--all" in sys.argv or not current(s)]
    with ThreadPoolExecutor(3) as pool:
        for slug in pool.map(draw, todo):
            print("drew", slug)
    keep = {path(s) for s in build.FOUND_PAGES}
    for old in OUT.glob("*.png"):
        if old not in keep:
            old.unlink()


if __name__ == "__main__":
    main()
