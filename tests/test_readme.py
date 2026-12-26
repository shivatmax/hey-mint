# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors
"""The README is the front page: everything it points to in this repository must be in the repository.

The setup prompt for coding agents once named a file that .gitignore kept out, so everyone who pasted it got a 404."""
import posixpath
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OURS = ("https://raw.githubusercontent.com/shivatmax/hey-mint/main/",
        "https://github.com/shivatmax/hey-mint/blob/main/", "https://github.com/shivatmax/hey-mint/tree/main/")


def _links(name: str, text: str) -> list[str]:
    """What the file at `name` points to in this repository, as paths from its top."""
    found = re.findall(r"\]\(([^)\s]+)[^)]*\)", text) + re.findall(r'(?:src|href)="([^"]+)"', text)
    for start in OURS:                                      # written out in a command or a prompt, too
        found += [url.rstrip(".,") for url in re.findall(re.escape(start) + r"[^\s)\"'`|]+", text)]
    inside = []
    for link in found:
        for start in OURS:
            if link.startswith(start):
                inside.append(link.removeprefix(start))
        if not re.match(r"[a-z]+:", link):
            path, _, anchor = link.partition("#")
            path = posixpath.normpath(posixpath.join(posixpath.dirname(name), path)) if path else name
            inside.append(f"{path}#{anchor}" if anchor else path)
    return inside


def _anchors(text: str) -> set[str]:
    prose = re.sub(r"```.*?```", "", text, flags=re.S)
    return {re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")
            for title in re.findall(r"^#{1,6} (.+)$", prose, re.M)}


@pytest.mark.parametrize("name", ["README.md", "llms.txt", "SECURITY.md", "CONTRIBUTING.md", "docs/agent-setup/SKILL.md"])
def test_every_link_into_the_repository_leads_somewhere(name):
    if not (ROOT / ".git").exists() or not shutil.which("git"):
        pytest.skip("not a git checkout")
    listed = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                            capture_output=True, text=True, check=True)
    files = set(listed.stdout.splitlines())             # what git keeps, not what happens to lie in this folder
    folders = {str(up) for file in files for up in Path(file).parents}
    text = (ROOT / name).read_text(encoding="utf-8")
    links = _links(name, text)
    assert links
    wrong = []
    for link in links:
        path, _, anchor = link.partition("#")
        if path not in files and path.rstrip("/") not in folders:
            wrong.append(link)
        elif anchor and path.endswith(".md"):
            if anchor not in _anchors((ROOT / path).read_text(encoding="utf-8")):
                wrong.append(link)
    assert not wrong
